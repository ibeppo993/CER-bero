"""Supervisore strategico asincrono: aggiorna i parametri decisionali su soli dati numerici.

Tre barriere di sicurezza:
  1. ``riassunto_numerico`` estrae solo numeri e valori da insiemi chiusi: nessuna stringa libera
     dell'Arena (note, avvisi, motivi sconosciuti) entra mai nel prompt;
  2. ``sanifica_parametri`` accetta solo numeri finiti (non booleani) e li limita dentro
     ``LIMITI_PARAMETRI``;
  3. Le chiamate girano in background su un solo thread: ``decide()`` non aspetta mai il modello.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import profili

log = logging.getLogger("stratega")

MODELLO_STRATEGA = "gemini-3.5-flash"
MODELLO_HELIUM = "gemini-helium"
MODELLO_STRATEGA_API = "gemini-3.5-flash-lite"
TIMEOUT_MS = 12_000
ERRORI_MASSIMI = 4
INTERVALLO_TURNI = 3

EVENTI_NOTI = frozenset({"maltempo_prolungato", "ondata_di_calore", "picco_prezzi", "guasto"})

DEFAULT_PARAMETRI = {
    "quota_sociale_min": 0.10,
    "quota_sociale_max": 0.20,
    "quota_spesa": 0.40,
    "quota_imprese": 0.30,
    "quota_cassa_offerte": 0.14,
    "rapporto_imprese_max": 0.72,
}

LIMITI_PARAMETRI = {
    "quota_sociale_min": (0.07, 0.16),
    "quota_sociale_max": (0.12, 0.28),
    "quota_spesa": (0.30, 0.50),
    "quota_imprese": (0.24, 0.36),
    "quota_cassa_offerte": (0.08, 0.22),
    "rapporto_imprese_max": (0.40, 0.90),
}

ISTRUZIONI = """Sei un consulente numerico per una Comunità Energetica Rinnovabile (CER).
Ricevi un riassunto JSON strettamente numerico della manche corrente e dei top 3 rivali.
Pesi punteggio: Economico 40%, Sociale 25%, Incentivo 20%, Soddisfazione 15%.
Rispondi SOLO con un oggetto JSON con le chiavi numeriche richieste per ottimizzare i parametri.
Tutti i valori devono essere frazioni decimali tra 0.0 e 1.0 (es. 0.15 per il 15%, MAI percentuali come 15.0).
- Alza quota_sociale_max se la cassa è sana o i rivali crescono con alta reputazione_sociale.
- Riduci quota_spesa se speso_premi_stimato è alto rispetto all'incentivo maturato.
- Mantieni rapporto_imprese_max competitivo se ci sono margini sul tetto imprese (quota_imprese).
Non inserire testo extra."""

Ottimizzatore = Callable[[dict], "tuple[dict, int, int]"]  # proposta, token in ingresso, token in uscita


def _num(x, default: float = 0.0) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return default
    try:
        v = float(x)
    except OverflowError:
        return default
    return v if math.isfinite(v) else default


def _dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def _lista(x) -> list:
    return x if isinstance(x, list) else []


def sanifica_parametri(proposta: dict, base: dict | None = None) -> dict:
    """Clampa solo numeri finiti (non booleani) dentro ``LIMITI_PARAMETRI``; preserva coerenza min <= max."""
    out = dict(DEFAULT_PARAMETRI if base is None else base)
    if not isinstance(proposta, dict):
        return out
    for chiave, (lo, hi) in LIMITI_PARAMETRI.items():
        if chiave not in proposta:
            continue
        valore = proposta[chiave]
        if isinstance(valore, bool) or not isinstance(valore, (int, float)):
            continue
        try:
            v = float(valore)
        except OverflowError:
            continue
        if not math.isfinite(v):
            continue
        out[chiave] = round(min(max(v, lo), hi), 4)
    out["quota_sociale_max"] = max(out["quota_sociale_max"], out["quota_sociale_min"])
    return out


def riassunto_numerico(obs: dict, speso_stimato: float = 0.0) -> dict:
    """Estrae solo KPI numerici ed enum chiusi: nessuna stringa libera dell'Arena passa al modello."""
    obs = _dict(obs)
    cer = _dict(obs.get("cer"))
    ytd = _dict(cer.get("year_to_date"))
    ultimo = _dict(cer.get("last_tick"))
    membri = [m for m in _lista(cer.get("members")) if isinstance(m, dict)]
    usciti = [u for u in _lista(ultimo.get("usciti")) if isinstance(u, dict)]
    esiti_off = [o for o in _lista(ultimo.get("offerte")) if isinstance(o, dict)]

    eventi_meteo = []
    for ev in _lista(_dict(obs.get("forecast")).get("eventi")):
        ev_d = _dict(ev)
        tipo = ev_d.get("tipo")
        if isinstance(tipo, str) and tipo in EVENTI_NOTI:
            eventi_meteo.append({"tipo": tipo, "intensita": round(_num(ev_d.get("intensita")), 3)})

    nostro_id = cer.get("id")
    altre = [c for c in _lista(_dict(obs.get("market")).get("cers"))
             if isinstance(c, dict) and c.get("id") != nostro_id]
    altre.sort(key=lambda c: _num(c.get("members")), reverse=True)

    top_rivali = []
    for c in altre[:3]:
        listino = _dict(c.get("listino"))
        ni = _dict(listino.get("non_impresa"))
        imp = _dict(listino.get("impresa"))
        perm = _dict(c.get("permanenza"))
        top_rivali.append({
            "members": int(_num(c.get("members"))),
            "fiducia": round(_num(c.get("fiducia")), 3),
            "reputazione_sociale": round(_num(c.get("reputazione_sociale")), 3),
            "permanenza_ni": round(_num(perm.get("non_impresa_eur_mese")), 3),
            "permanenza_imp": round(_num(perm.get("impresa_eur_mese")), 3),
            "listino_ni_imm_max": round(max((_num(x) for x in _lista(ni.get("immissione"))), default=0.0), 4),
            "listino_ni_pre_max": round(max((_num(x) for x in _lista(ni.get("prelievo"))), default=0.0), 4),
            "listino_imp_imm_max": round(max((_num(x) for x in _lista(imp.get("immissione"))), default=0.0), 4),
        })

    return {
        "turno": int(_num(obs.get("tick"))),
        "n_ticks": int(_num(obs.get("n_ticks"))),
        "cassa_netta_eur": round((_num(cer.get("cash_cents")) - _num(cer.get("debt_cents"))) / 100.0, 2),
        "incentivo_maturato": round(_num(ytd.get("incentivo_maturato")), 2),
        "incentivo_potenziale": round(_num(ytd.get("incentivo_potenziale")), 2),
        "sociale_versato": round(_num(ytd.get("sociale")), 2),
        "pagato_imprese": round(_num(ytd.get("pagato_imprese")), 2),
        "energia_condivisa_kwh": round(_num(ytd.get("energia_condivisa_kwh")), 1),
        "energia_immessa_kwh": round(_num(ytd.get("energia_immessa_kwh")), 1),
        "speso_premi_stimato": round(_num(speso_stimato), 2),
        "membri_non_impresa": sum(1 for m in membri if m.get("category") == "non_impresa"),
        "membri_impresa": sum(1 for m in membri if m.get("category") == "impresa"),
        "entrati_ultimo": len(_lista(ultimo.get("entrati"))),
        "usciti_offerta_migliore": sum(1 for u in usciti if u.get("motivo") == "offerta_migliore"),
        "usciti_insoddisfazione": sum(1 for u in usciti if u.get("motivo") == "insoddisfazione"),
        "offerte_accettate_ultimo": sum(1 for o in esiti_off if o.get("esito") == "accettata"),
        "offerte_rifiutate_ultimo": sum(1 for o in esiti_off if o.get("esito") == "rifiutata"),
        "eventi_meteo": eventi_meteo,
        "top_rivali": top_rivali,
    }


class Stratega:
    def __init__(self, ottimizza: Ottimizzatore | None, modello: str = MODELLO_STRATEGA,
                 intervallo_turni: int = INTERVALLO_TURNI) -> None:
        self._ottimizza = ottimizza
        self.modello = modello
        self._intervallo = max(int(intervallo_turni), 1)
        self._parametri = dict(DEFAULT_PARAMETRI)
        self._manche = None
        self._ultimo_turno = -999
        self._in_corso = False
        self._errori = 0
        self._consumo = [0, 0, 0]
        self._blocco = threading.Lock()
        self._esecutore = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stratega")

    def parametri(self, obs: dict, speso_stimato: float = 0.0) -> dict:
        """Non blocca mai: ritorna i parametri correnti e, se dovuto, avvia l'aggiornamento in background."""
        obs = _dict(obs)
        manche = obs.get("match_id")
        turno = int(_num(obs.get("tick")))
        da_avviare = False
        dati = None
        with self._blocco:
            if manche != self._manche:
                self._manche = manche
                self._parametri = dict(DEFAULT_PARAMETRI)
                self._ultimo_turno = -999
            if (self._ottimizza is not None and not self._in_corso and self._errori < ERRORI_MASSIMI
                    and turno >= 2 and (turno - self._ultimo_turno >= self._intervallo or turno < self._ultimo_turno)):
                dati = riassunto_numerico(obs, speso_stimato)
                self._in_corso = True
                self._ultimo_turno = turno
                da_avviare = True
            correnti = dict(self._parametri)
        if da_avviare and dati is not None:
            self._esecutore.submit(self._chiedi, manche, dati)
        return correnti

    def _chiedi(self, manche, dati: dict) -> None:
        try:
            proposta, ingresso, uscita = self._ottimizza(dati)
        except Exception as e:  # noqa: BLE001
            log.warning("aggiornamento stratega non riuscito: %s", profili.senza_segreti(e))
            with self._blocco:
                self._in_corso = False
                self._errori += 1
            return
        with self._blocco:
            self._in_corso = False
            self._errori = 0
            if manche == self._manche:
                self._parametri = sanifica_parametri(proposta, self._parametri)
            self._consumo = [self._consumo[0] + int(ingresso or 0),
                             self._consumo[1] + int(uscita or 0),
                             self._consumo[2] + 1]
        log.info("parametri stratega aggiornati (turno %s): %s", dati.get("turno"), self._parametri)

    def consumo(self) -> tuple[int, int, int]:
        """Token e chiamate non ancora dichiarati alla regia; li azzera."""
        with self._blocco:
            consumo, self._consumo = tuple(self._consumo), [0, 0, 0]
        return consumo

    def attendi(self) -> None:
        """Aspetta eventuali aggiornamenti in corso (per test)."""
        self._esecutore.shutdown(wait=True)

    def chiudi(self) -> None:
        """Chiusura non bloccante a fine processo."""
        self._esecutore.shutdown(wait=False)


def con_ripiego_stratega(primario: Ottimizzatore, secondario: Ottimizzatore) -> Ottimizzatore:
    """Esegue ``primario`` e, in caso di errore (es. 503), ripiega su ``secondario``."""

    def ottimizza(dati: dict) -> tuple[dict, int, int]:
        try:
            return primario(dati)
        except Exception as e:  # noqa: BLE001
            log.warning("stratega primario fallito (%s): uso il ripiego", profili.senza_segreti(e))
            return secondario(dati)

    return ottimizza


def gemini_stratega(modello: str, *, vertexai: bool, api_key: str | None = None,
                    thinking_budget: int | None = 128, thinking_level: str | None = None,
                    tentativi: int | None = None) -> Ottimizzatore:
    """Costruisce un ottimizzatore orchestrato tramite Google ADK (Vertex AI o Gemini API)."""
    from google.adk.agents import Agent
    from google.adk.models.google_llm import Gemini
    from google.genai import types
    from pydantic import BaseModel, Field

    class EsitoStratega(BaseModel):
        quota_sociale_min: float = Field(description="Frazione decimale tra 0.07 e 0.16, es. 0.10 per 10% (MAI 10.0)")
        quota_sociale_max: float = Field(description="Frazione decimale tra 0.12 e 0.28, es. 0.20 per 20% (MAI 20.0)")
        quota_spesa: float = Field(description="Frazione decimale tra 0.30 e 0.50, es. 0.40 per 40% (MAI 40.0)")
        quota_imprese: float = Field(description="Frazione decimale tra 0.24 e 0.36, es. 0.30 per 30% (MAI 30.0)")
        quota_cassa_offerte: float = Field(description="Frazione decimale tra 0.08 e 0.22, es. 0.14 per 14% (MAI 14.0)")
        rapporto_imprese_max: float = Field(description="Frazione decimale tra 0.40 e 0.90, es. 0.72 per 72%")

    ck = profili.client_kwargs_adk(vertexai=vertexai, api_key=api_key)
    config_kwargs: dict = {"temperature": 0.1}
    if thinking_level is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    elif thinking_budget is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)
    gemini_kwargs: dict = {"model": modello, "client_kwargs": ck}
    if tentativi is not None:
        gemini_kwargs["retry_options"] = types.HttpRetryOptions(attempts=tentativi)

    def crea_agente():
        return Agent(
            name="stratega_cer",
            model=Gemini(**gemini_kwargs),
            instruction=ISTRUZIONI,
            output_schema=EsitoStratega,
            disallow_transfer_to_parent=True,
            disallow_transfer_to_peers=True,
            generate_content_config=types.GenerateContentConfig(**config_kwargs),
        )

    def ottimizza(dati: dict) -> tuple[dict, int, int]:
        testo, ingresso, uscita = profili.esegui_adk(
            crea_agente, json.dumps(dati, ensure_ascii=False), TIMEOUT_MS / 1000)
        proposta = json.loads(testo or "{}")
        return (proposta if isinstance(proposta, dict) else {}), ingresso, uscita

    return ottimizza


def da_ambiente() -> Stratega | None:
    """Si accende solo con credenziali Google e ARENA_STRATEGA != 0/false/no."""
    if os.environ.get("ARENA_STRATEGA", "1").strip().lower() in ("0", "false", "no"):
        return None
    vtx = profili.uso_vertex_abilitato()
    chiave = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    scelto = os.environ.get("ARENA_STRATEGY_MODEL", "").strip()
    try:
        if scelto:
            if scelto == MODELLO_HELIUM and chiave:
                primario = gemini_stratega(MODELLO_HELIUM, vertexai=False, api_key=chiave,
                                           thinking_budget=None, thinking_level="LOW", tentativi=1)
                if vtx:
                    secondario = gemini_stratega(MODELLO_STRATEGA, vertexai=True, thinking_budget=128)
                    return Stratega(con_ripiego_stratega(primario, secondario), MODELLO_HELIUM)
                return Stratega(primario, MODELLO_HELIUM)
            return Stratega(gemini_stratega(scelto, vertexai=True if vtx else False,
                                            api_key=chiave if not vtx else None), scelto)
        if chiave and vtx:
            primario = gemini_stratega(MODELLO_HELIUM, vertexai=False, api_key=chiave,
                                       thinking_budget=None, thinking_level="LOW", tentativi=1)
            secondario = gemini_stratega(MODELLO_STRATEGA, vertexai=True, thinking_budget=128)
            return Stratega(con_ripiego_stratega(primario, secondario), MODELLO_HELIUM)
        if chiave:
            primario = gemini_stratega(MODELLO_HELIUM, vertexai=False, api_key=chiave,
                                       thinking_budget=None, thinking_level="LOW", tentativi=2)
            return Stratega(primario, MODELLO_HELIUM)
        if vtx:
            return Stratega(gemini_stratega(MODELLO_STRATEGA, vertexai=True, thinking_budget=128), MODELLO_STRATEGA)
        return None
    except Exception as e:  # noqa: BLE001
        log.warning("Stratega Gemini non disponibile (%s): uso solo parametri deterministici", profili.senza_segreti(e))
        return None

"""Il nostro agente per CER Arena: deterministico, senza LLM.

    export ARENA_URL=https://indirizzo-dell-arena
    export ARENA_TOKEN=cer_xxxxxxxx_...
    python agente.py          # oppure: python agente.py --url ... --token ...

Priorità di questa versione: ogni turno ha una decisione valida, ogni messaggio dell'Arena
viene registrato in ``registrazioni/``: ``.txt`` da leggere (messaggi completi, decisioni, tempi, errori)
e ``.jsonl`` da analizzare. La strategia è prudente e va tarata sui dati veri.

Il testo libero dell'osservazione (note, avvisi, motivi) non viene mai letto.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path

from arena_client import ArenaClient

log = logging.getLogger("agente")

CATEGORIE = ("non_impresa", "impresa")
VERSI = ("immissione", "prelievo")
CHIAVI_PERMANENZA = ("non_impresa_eur_mese", "impresa_eur_mese")

# Parametri di strategia (stime iniziali, da tarare dopo le prime partite)
RISERVA_EUR = 1000.0          # sotto questa cassa netta non si spende, salvo il fondo sociale
PREMIO_PRELIEVO = 0.01        # €/kWh, famiglie, fasce 8-16: sposta i consumi nelle ore di sole
PREMIO_IMMISSIONE = 0.01      # €/kWh, famiglie, fasce 16-24: fa scaricare le batterie la sera
PERMANENZA_FAMIGLIE = 0.3     # €/mese per membro
BONUS_OFFERTA = 30.0          # € una tantum
MAX_OFFERTE_TURNO = 2
QUOTA_CASSA_OFFERTE = 0.03    # frazione della cassa netta impegnabile in un turno
ATTESA_RIOFFERTA = 6          # turni prima di riproporre un bonus allo stesso candidato
QUOTA_SOCIALE = 0.055         # il minimo è il 5% dell'incentivo maturato
FINE_OFFERTE = 0.85           # niente offerte nell'ultima parte dell'anno


def numero(x, default: float = 0.0) -> float:
    """Numero finito, altrimenti ``default``. I booleani e le stringhe non sono numeri."""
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


def _limita(x, tetto: float) -> float:
    """Porta ``x`` in [0, tetto] e tronca a 4 decimali, così l'arrotondamento non sfora il tetto."""
    v = min(max(numero(x), 0.0), max(tetto, 0.0))
    return math.floor(v * 10_000 + 1e-9) / 10_000


def _tetto_permanenza(limiti: dict, chiave: str) -> float:
    """Il formato di ``permanenza_max_eur_mese`` non è documentato: accetta un numero o un oggetto."""
    t = limiti.get("permanenza_max_eur_mese")
    if isinstance(t, dict):
        t = t.get(chiave, t.get(chiave.removesuffix("_eur_mese")))
    return numero(t)


def valida(decisione: dict, obs: dict) -> list[str]:
    """Replica locale delle regole di validazione del README. Lista vuota = decisione valida."""
    errori: list[str] = []
    limiti = _dict(_dict(obs).get("limits"))
    if set(decisione) != {"listino", "permanenza", "offerte", "campagne", "sociale_eur"}:
        errori.append("chiavi di primo livello errate")

    def controlla(x, tetto, nome):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= tetto:
            errori.append(f"{nome} fuori intervallo")

    listino = _dict(decisione.get("listino"))
    if set(listino) != set(CATEGORIE):
        errori.append("categorie del listino errate")
    tetto = numero(limiti.get("listino_max_eur_kwh"))
    for cat in CATEGORIE:
        voce = _dict(listino.get(cat))
        if set(voce) != set(VERSI):
            errori.append(f"listino {cat} incompleto")
        for verso in VERSI:
            valori = _lista(voce.get(verso))
            if len(valori) != 6:
                errori.append(f"listino {cat} {verso}: servono 6 numeri")
            for x in valori:
                controlla(x, tetto, f"listino {cat} {verso}")

    permanenza = _dict(decisione.get("permanenza"))
    if set(permanenza) != set(CHIAVI_PERMANENZA):
        errori.append("permanenza incompleta")
    for chiave in CHIAVI_PERMANENZA:
        controlla(permanenza.get(chiave), _tetto_permanenza(limiti, chiave), chiave)

    offerte = _lista(decisione.get("offerte"))
    ids = {c.get("id") for c in _lista(_dict(obs.get("market")).get("candidates")) if isinstance(c, dict)
           and isinstance(c.get("id"), str)}
    if len(offerte) > numero(limiti.get("max_offerte")):
        errori.append("troppe offerte")
    scelti = [o.get("candidate_id") for o in offerte]
    if len(scelti) != len(set(scelti)) or not set(scelti) <= ids:
        errori.append("candidate_id duplicato o sconosciuto")
    for o in offerte:
        if set(o) != {"candidate_id", "bonus_eur"}:
            errori.append("campi offerta errati")
        controlla(o.get("bonus_eur"), numero(limiti.get("bonus_max_eur")), "bonus_eur")

    if decisione.get("campagne") != []:
        errori.append("campagne non ancora gestite")
    controlla(decisione.get("sociale_eur"), math.inf, "sociale_eur")
    return errori


def ripiego(obs: dict) -> dict:
    """Decisione senza azioni: conserva listino e permanenza in vigore se validi, altrimenti zero."""
    obs = _dict(obs)
    cer = _dict(obs.get("cer"))
    limiti = _dict(obs.get("limits"))
    tetto = numero(limiti.get("listino_max_eur_kwh"))
    listino = {}
    for cat in CATEGORIE:
        voce = _dict(_dict(cer.get("listino")).get(cat))
        listino[cat] = {}
        for verso in VERSI:
            valori = _lista(voce.get(verso))
            listino[cat][verso] = [_limita(x, tetto) for x in valori] if len(valori) == 6 else [0.0] * 6
    permanenza = {k: _limita(_dict(cer.get("permanenza")).get(k), _tetto_permanenza(limiti, k))
                  for k in CHIAVI_PERMANENZA}
    return {"listino": listino, "permanenza": permanenza, "offerte": [], "campagne": [], "sociale_eur": 0.0}


def energia_membri(membri: list) -> tuple[float, float]:
    """(immessa, prelevata) nel turno precedente, scartando duplicati, negativi e picchi anomali."""
    totali = [0.0, 0.0]
    for m in membri:
        righe = {}
        for r in _lista(_dict(_dict(m).get("last_tick_kwh")).get("serie")):
            if isinstance(r, list) and len(r) >= 3:
                righe[str(r[0])] = r  # la stessa ora ripetuta conta una volta
        for i, colonna in enumerate((1, 2)):
            valori = [v for r in righe.values() if (v := numero(r[colonna], -1.0)) >= 0]
            positivi = sorted(v for v in valori if v > 0)
            if positivi:
                soglia = 10 * positivi[len(positivi) // 2]  # oltre: probabile unità di misura errata
                totali[i] += sum(v for v in valori if v <= soglia)
    return totali[0], totali[1]


def _impresa(candidato: dict) -> bool:
    testo = f"{candidato.get('category', '')} {candidato.get('type', '')}".lower().replace("non_impresa", "")
    return any(p in testo for p in ("impresa", "pmi", "industr"))


class Agente:
    def __init__(self) -> None:
        self._manche = None
        self._offerti: dict[str, int] = {}  # candidate_id -> turno dell'ultima offerta
        self.respinta = False  # l'ultimo ack era negativo: il turno dopo si va sul minimo

    def decide(self, obs: dict) -> dict:
        """Non solleva eccezioni e non ritorna decisioni non valide secondo :func:`valida`."""
        if self.respinta:
            # il server ha regole che non conosciamo: meglio un turno senza azioni che tre respinte di fila
            log.warning("decisione precedente respinta: invio quella minima")
            return ripiego(obs)
        try:
            decisione = self._strategia(obs)
            errori = valida(decisione, obs)
            if not errori:
                return decisione
            log.error("decisione scartata in locale: %s", "; ".join(errori))
        except Exception:  # noqa: BLE001  (un turno saltato costa più di una strategia mancata)
            log.exception("errore nella strategia: uso il ripiego")
        return ripiego(obs)

    def _strategia(self, obs: dict) -> dict:
        d = ripiego(obs)
        cer = _dict(obs.get("cer"))
        limiti = _dict(obs.get("limits"))
        mancanti = [k for k in ("listino_max_eur_kwh", "permanenza_max_eur_mese", "max_offerte", "bonus_max_eur")
                    if k not in limiti]
        if mancanti:
            log.warning("limiti assenti dall'osservazione: %s", ", ".join(mancanti))
        non_numeri = [k for k in ("listino_max_eur_kwh", "max_offerte", "bonus_max_eur")
                      if k in limiti and not isinstance(limiti[k], (int, float))]
        if non_numeri:
            log.warning("limiti in formato inatteso, leva spenta: %s", ", ".join(non_numeri))
        assenti = [k for k in ("incentivo_maturato", "sociale") if k not in _dict(cer.get("year_to_date"))]
        if assenti:
            log.warning("campi assenti in year_to_date (fondo sociale a rischio): %s", ", ".join(assenti))
        netto = (numero(cer.get("cash_cents")) - numero(cer.get("debt_cents"))) / 100.0
        si_spende = netto > RISERVA_EUR

        # listino: parte da zero a ogni turno, gli incentivi si accendono solo con cassa sufficiente
        for cat in CATEGORIE:
            d["listino"][cat] = {verso: [0.0] * 6 for verso in VERSI}
        d["permanenza"] = {k: 0.0 for k in CHIAVI_PERMANENZA}
        if si_spende:
            tetto = numero(limiti.get("listino_max_eur_kwh"))
            p, i = _limita(PREMIO_PRELIEVO, tetto), _limita(PREMIO_IMMISSIONE, tetto)
            d["listino"]["non_impresa"] = {"immissione": [0.0, 0.0, 0.0, 0.0, i, i],
                                           "prelievo": [0.0, 0.0, p, p, 0.0, 0.0]}
            d["permanenza"]["non_impresa_eur_mese"] = _limita(
                PERMANENZA_FAMIGLIE, _tetto_permanenza(limiti, "non_impresa_eur_mese"))
            d["offerte"] = self._offerte(obs, netto)

        ytd = _dict(cer.get("year_to_date"))
        dovuto = QUOTA_SOCIALE * numero(ytd.get("incentivo_maturato")) - numero(ytd.get("sociale"))
        d["sociale_eur"] = round(max(0.0, dovuto), 2)
        return d

    def _offerte(self, obs: dict, netto: float) -> list[dict]:
        limiti = _dict(obs.get("limits"))
        turno, turni = int(numero(obs.get("tick"))), numero(obs.get("n_ticks"))
        if obs.get("match_id") != self._manche:
            self._manche, self._offerti = obs.get("match_id"), {}
        if turni and turno >= FINE_OFFERTE * turni:
            return []
        bonus = _limita(BONUS_OFFERTA, numero(limiti.get("bonus_max_eur")))
        quante = int(min(MAX_OFFERTE_TURNO, numero(limiti.get("max_offerte"))))
        if bonus <= 0 or quante <= 0:
            return []
        quante = min(quante, int(netto * QUOTA_CASSA_OFFERTE // bonus))

        immessa, prelevata = energia_membri(_lista(_dict(obs.get("cer")).get("members")))
        servono_consumi = immessa >= prelevata
        candidati = {}
        for c in _lista(_dict(obs.get("market")).get("candidates")):
            cid = _dict(c).get("id")
            if not isinstance(cid, str) or _impresa(c):
                continue
            if cid in self._offerti and 0 <= turno - self._offerti[cid] < ATTESA_RIOFFERTA:
                continue
            candidati[cid] = c

        def punteggio(cid: str):
            c = candidati[cid]
            kwp = max(numero(c.get("kwp")), 0.0)
            consumo = min(max(numero(c.get("consumo_annuo_stimato_kwh")), 0.0), 20_000.0)  # dichiarazioni gonfiate
            adatto = (kwp == 0) if servono_consumi else (kwp > 0)
            return (adatto, consumo if servono_consumi else min(kwp, 20.0), cid)

        scelti = sorted(candidati, key=punteggio, reverse=True)[:max(quante, 0)]
        for cid in scelti:
            self._offerti[cid] = turno
        return [{"candidate_id": cid, "bonus_eur": bonus} for cid in scelti]


class Client(ArenaClient):
    """SDK invariato, con una pausa dopo una chiusura pulita per non riconnettersi a raffica (D-01)."""

    PAUSA_S = 2.0
    on_ack = staticmethod(lambda ack: None)

    def _handle_ack(self, ack):
        # in REST l'ack arriva come risposta alla POST e non passa da on_event
        super()._handle_ack(ack)
        self.on_ack(ack)

    async def _run_ws(self, decide, stop_on_match_end):
        await super()._run_ws(decide, stop_on_match_end)
        if not self._stop:
            await asyncio.sleep(self.PAUSA_S)

    async def _run_rest(self, decide, stop_on_match_end):
        await super()._run_rest(decide, stop_on_match_end)
        if not self._stop:
            await asyncio.sleep(self.PAUSA_S)


class Registratore:
    """Traccia completa della prova. ``.txt`` leggibile, ``.jsonl`` per le analisi. Non ferma mai l'agente."""

    def __init__(self, cartella: Path, token: str) -> None:
        cartella.mkdir(parents=True, exist_ok=True)
        nome = time.strftime("%Y%m%d-%H%M%S")
        self.testo = cartella / f"{nome}.txt"
        self.file = cartella / f"{nome}.jsonl"
        self._token = token
        self._arrivo: dict[int, float] = {}
        self.ms_decide: list[float] = []
        self.ms_ack: list[float] = []

        gestore = logging.FileHandler(self.testo, encoding="utf-8")
        gestore.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s | %(message)s",
                                               "%H:%M:%S"))
        logging.getLogger().addHandler(gestore)  # log dell'agente e dell'SDK, errori compresi
        self._dettaglio = logging.getLogger("registro")  # i JSON completi vanno solo sul file
        self._dettaglio.handlers = [gestore]
        self._dettaglio.propagate = False
        self._dettaglio.setLevel(logging.INFO)

    def scrivi(self, tipo: str, dati, titolo: str = "") -> None:
        try:
            riga = json.dumps({"ts": time.time(), "tipo": tipo, "dati": dati}, ensure_ascii=False)
            with self.file.open("a", encoding="utf-8") as f:
                f.write(riga.replace(self._token, "***") + "\n")
            esteso = json.dumps(dati, ensure_ascii=False, indent=1)
            self._dettaglio.info("%s\n%s", titolo or tipo, esteso.replace(self._token, "***"))
        except Exception as e:  # noqa: BLE001
            log.warning("registrazione fallita: %r", e)

    def messaggio(self, msg: dict) -> None:
        try:
            tipo = msg.get("type")
            self.scrivi("messaggio", msg, f"<<< RICEVUTO {tipo}")
            if tipo == "tick":
                turno = msg.get("tick")
                self._arrivo[turno] = time.perf_counter()
                obs = _dict(msg.get("observation"))
                cer = _dict(obs.get("cer"))
                log.info("turno %s/%s | tempo %.1fs | cassa %.2f€ debito %.2f€ | membri %d candidati %d | saltati %s",
                         turno, obs.get("n_ticks"),
                         numero(msg.get("deadline_ts")) - numero(msg.get("server_ts")),
                         numero(cer.get("cash_cents")) / 100, numero(cer.get("debt_cents")) / 100,
                         len(_lista(cer.get("members"))), len(_lista(_dict(obs.get("market")).get("candidates"))),
                         cer.get("missed_ticks"))
            elif tipo != "ack":
                log.info("evento: %s", tipo)
        except Exception as e:  # noqa: BLE001
            log.warning("evento non registrato: %r", e)

    def decisione(self, turno, decisione: dict, ms: float) -> None:
        self.ms_decide.append(ms)
        self.scrivi("decisione", {"tick": turno, "decisione": decisione, "ms": round(ms, 2)},
                    f">>> DECISIONE turno {turno} (calcolata in {ms:.2f} ms)")
        log.info("turno %s | decisione: %d offerte, sociale %.2f€, %.2f ms",
                 turno, len(decisione["offerte"]), decisione["sociale_eur"], ms)

    def ack(self, ack: dict) -> None:
        try:
            turno = ack.get("tick")
            arrivo = self._arrivo.get(turno)
            ms = (time.perf_counter() - arrivo) * 1000 if arrivo else None
            if ms is not None:
                self.ms_ack.append(ms)
            self.scrivi("ack", {**ack, "ms_da_tick": ms and round(ms, 1)}, f"<<< ACK turno {turno}")
            log.info("turno %s | %s | dal tick all'ack: %s", turno,
                     "ACCETTATA" if ack.get("accepted") else f"RESPINTA {ack.get('errors')}",
                     f"{ms:.0f} ms" if ms is not None else "n.d.")
        except Exception as e:  # noqa: BLE001
            log.warning("ack non registrato: %r", e)

    def riepilogo(self, statistiche: dict) -> None:
        def tempi(valori: list[float]) -> str:
            if not valori:
                return "nessun dato"
            v = sorted(valori)
            return f"mediana {v[len(v) // 2]:.1f} ms, p95 {v[int(0.95 * (len(v) - 1))]:.1f} ms, max {v[-1]:.1f} ms"

        log.info("RIEPILOGO | %s", statistiche)
        log.info("RIEPILOGO | calcolo della decisione: %s", tempi(self.ms_decide))
        log.info("RIEPILOGO | dal tick all'ack (rete compresa): %s", tempi(self.ms_ack))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Agente per CER Arena")
    parser.add_argument("--url", default=os.environ.get("ARENA_URL"), help="indirizzo dell'Arena (ARENA_URL)")
    parser.add_argument("--token", default=os.environ.get("ARENA_TOKEN"), help="token dell'agente (ARENA_TOKEN)")
    args = parser.parse_args()
    if not args.url or not args.token:
        parser.error("servono url e token: --url/--token oppure ARENA_URL/ARENA_TOKEN")
    registro = Registratore(Path(__file__).parent / "registrazioni", args.token)
    agente = Agente()

    def decide(obs: dict) -> dict:
        inizio = time.perf_counter()
        decisione = agente.decide(obs)
        registro.decisione(_dict(obs).get("tick"), decisione, (time.perf_counter() - inizio) * 1000)
        return decisione

    def esito(ack: dict) -> None:
        agente.respinta = not ack.get("accepted")
        registro.ack(ack)

    client = Client(
        args.url,
        args.token,
        transport=os.environ.get("ARENA_TRANSPORT", "ws"),
        verify_tls=os.environ.get("ARENA_VERIFY_TLS", "1") != "0",
        on_event=registro.messaggio,
    )
    client.on_ack = esito
    log.info("arena %s | registro in %s", args.url, registro.testo)
    try:
        client.run(decide)
    except KeyboardInterrupt:
        log.info("interrotto a mano")
    finally:
        registro.riepilogo(client.stats)


if __name__ == "__main__":
    main()

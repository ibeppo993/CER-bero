"""Il nostro agente per CER Arena: le spese le decide codice deterministico.

    export ARENA_URL=https://indirizzo-dell-arena
    export ARENA_TOKEN=cer_xxxxxxxx_...
    python agente.py          # oppure: python agente.py --url ... --token ...

Priorità di questa versione: ogni turno ha una decisione valida, ogni messaggio dell'Arena
viene registrato in ``registrazioni/``: ``.txt`` da leggere (messaggi completi, decisioni, tempi, errori)
e ``.jsonl`` da analizzare. La strategia è prudente e va tarata sui dati veri.
Con le credenziali Google, Gemini legge le note dei candidati per capire quando consumano (vedi profili.py).

Avvisi e motivi non vengono mai letti; le note arrivano solo al classificatore di profili.py.
"""
from __future__ import annotations

import copy
import argparse
import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path

import profili
import stratega
from arena_client import ArenaClient

log = logging.getLogger("agente")

CATEGORIE = ("non_impresa", "impresa")
VERSI = ("immissione", "prelievo")
CHIAVI_PERMANENZA = ("non_impresa_eur_mese", "impresa_eur_mese")

# Parametri di strategia: stime da tarare. Le fonti sono in docs/strategia.md
RISERVA_EUR = 1000.0             # sotto questa cassa netta non si fanno offerte
# listino per fascia (minimo, massimo) in €/kWh: parte dal minimo, sale su deficit e cala di un gradino su surplus opposto
FASCE_ORARIE = ((0, 4), (4, 8), (8, 12), (12, 16), (16, 20), (20, 24))
INTERVALLI_LISTINO = {
    "immissione": ((0.0, 0.0), (0.0, 0.0), (0.010, 0.046), (0.008, 0.038), (0.022, 0.070), (0.035, 0.095)),
    "prelievo": ((0.0, 0.0), (0.0, 0.0), (0.005, 0.041), (0.005, 0.050), (0.0, 0.018), (0.0, 0.0)),
}
INTERVALLI_PERMANENZA = {"non_impresa": (0.8, 1.25), "impresa": (0.4, 0.64)}  # €/mese per membro
GRADINI = 3                      # rialzi/ribassi per percorrere l'intervallo
SQUILIBRIO = 1.2                 # oltre questo rapporto fra immessa e prelevata la fascia è sbilanciata
SOGLIA_TAGLIO_LISTINO = 0.85     # la somma del listino non cala oltre il 15% in un turno (protezione fiducia)
QUOTA_SPESA = 0.40               # oltre questa parte dell'incentivo maturato/atteso non si rialza
INCENTIVO_ATTESO = 8000.0        # € l'anno, finché non c'è incentivo maturato
FIDO_DEFAULT_EUR = 7500.0        # fallback se limits.fido_eur è assente o null
BONUS = {"famiglia_consumatrice": (60.0, 100.0), "famiglia_prosumer": (75.0, 120.0),  # € (primo, massimo)
         "pmi_consumatrice": (120.0, 250.0), "pmi_prosumer": (120.0, 220.0),
         "produttore_immissione_totale": (130.0, 220.0), "piccola_industria": (150.0, 300.0)}
RIALZO_BONUS = 1.25              # dopo ogni rifiuto dello stesso candidato
MAX_OFFERTE_TURNO = 12
MAX_IMPRESE_TURNO = 8
QUOTA_CASSA_OFFERTE = 0.14       # frazione della cassa netta impegnabile in un turno
ATTESA_RIOFFERTA = 2             # turni prima di riproporre un bonus allo stesso candidato
TASSO_ACCETTAZIONE_PRODUTTORI = 0.50  # peso per non saturare mancante su un solo produttore grande
QUOTA_IMPRESE = 0.30             # premi e bonus alle imprese, sull'incentivo annuo previsto (tetto vero non noto)
RAPPORTO_IMPRESE_MIN = 0.25      # scala minima continua sul listino imprese finché c'è spazio sul tetto
RAPPORTO_IMPRESE_MAX = 0.72      # scala massima rispetto al listino famiglie
QUOTA_SOCIALE = 0.10             # minimo base; il minimo legale è il 5%
QUOTA_SOCIALE_MAX = 0.20         # target quando la cassa netta è comoda
RISERVA_SOCIALE_EUR = 2500.0     # oltre questa cassa netta la quota sociale cresce verso QUOTA_SOCIALE_MAX
FASCIA_SOCIALE_EUR = 4000.0      # ampiezza della rampa da QUOTA_SOCIALE a QUOTA_SOCIALE_MAX
FINE_OFFERTE = 0.85              # niente offerte nell'ultima parte dell'anno
RISERVA_CAMPAGNE_EUR = 1500.0    # sotto questa cassa netta non si fanno campagne
QUOTA_CASSA_CAMPAGNE = 0.12      # frazione della cassa sopra RISERVA_EUR impegnabile in campagne
FINE_CAMPAGNE = 0.85             # niente campagne nell'ultima parte dell'anno
PUNTATA_TETTO = 4.5              # tetto interno di autoregolazione della puntata (€/contatto)
PASSO_PUNTATA_SU = 0.5           # rialzo se si vincono meno del 60% dei contatti disponibili
PASSO_PUNTATA_GIU = 0.25         # ribasso verso la base se si vince oltre il 90%
PUNTATA_BASE = {
    "famiglia_consumatrice": 2.2,
    "famiglia_prosumer": 2.6,
    "pmi_consumatrice": 3.0,
    "pmi_prosumer": 2.8,
    "piccola_industria": 3.5,
    "produttore_immissione_totale": 3.0,
}
TIPI_IMPRESA = ("pmi_consumatrice", "pmi_prosumer", "piccola_industria")
RESA_KWH_KWP = 1108              # produzione annua per kWp, dalla curva di addestramento
QUOTA_IMMESSA_PROSUMER = 0.6     # parte della produzione che un prosumer non consuma (stima)
GIORNI_TURNO = 25                # se manca il numero di turni della manche
# kWh/kWp di ogni mese, dalla curva di addestramento: la stagione per prevedere l'incentivo
SOLE_MESI = (20.6, 30.7, 97.7, 88.4, 138.4, 140.1, 191.1, 162.6, 112.4, 64.4, 38.3, 23.6)
GIORNI_MESI = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# quanto pesa il consumo dichiarato secondo il profilo letto nella nota (stime)
PESO_PROFILO = {"giorno": 1.3, "continuo": 1.2, "sera": 0.5}

# la piccola industria ha anche fotovoltaico, ma nella prova consumava molto più di quanto producesse
CONSUMATORI = ("famiglia_consumatrice", "pmi_consumatrice", "piccola_industria")
PRODUTTORI = ("famiglia_prosumer", "pmi_prosumer", "produttore_immissione_totale")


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
    if any(not isinstance(o, dict) for o in offerte):
        errori.append("campi offerta errati")
    else:
        scelti = [o.get("candidate_id") for o in offerte]
        if any(not isinstance(cid, str) for cid in scelti) or len(scelti) != len(set(scelti)) or not set(scelti) <= ids:
            errori.append("candidate_id duplicato o sconosciuto")
        for o in offerte:
            if set(o) != {"candidate_id", "bonus_eur"}:
                errori.append("campi offerta errati")
            controlla(o.get("bonus_eur"), numero(limiti.get("bonus_max_eur")), "bonus_eur")

    campagne = decisione.get("campagne")
    if not isinstance(campagne, list):
        errori.append("campagne non valida")
    elif campagne:
        tipi_ammessi = {t for t in _lista(limiti.get("tipi_candidato")) if isinstance(t, str)}
        max_cont = numero(limiti.get("max_contatti"), -1.0)
        p_min = numero(limiti.get("puntata_min_eur"), math.inf)
        p_max = numero(limiti.get("puntata_max_eur"), -math.inf)
        if any(not isinstance(c, dict) for c in campagne):
            errori.append("campi campagna errati")
        else:
            tipi = [c.get("tipo") for c in campagne]
            if any(not isinstance(t, str) for t in tipi) or len(tipi) != len(set(tipi)) or not set(tipi) <= tipi_ammessi:
                errori.append("tipo campagna duplicato o sconosciuto")
            for c in campagne:
                if set(c) != {"tipo", "contatti", "puntata_eur"}:
                    errori.append("campi campagna errati")
                cont = c.get("contatti")
                if isinstance(cont, bool) or not isinstance(cont, int) or not 1 <= cont <= max_cont:
                    errori.append("contatti fuori intervallo")
                punt = c.get("puntata_eur")
                if (isinstance(punt, bool) or not isinstance(punt, (int, float))
                        or not math.isfinite(punt) or not p_min <= punt <= p_max):
                    errori.append("puntata_eur fuori intervallo")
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


def righe_pulite(membro: dict) -> list[tuple[str, float, float]]:
    """(ora, immessa, prelevata) del turno precedente, senza duplicati, negativi e picchi anomali."""
    righe = {}
    for r in _lista(_dict(_dict(membro).get("last_tick_kwh")).get("serie")):
        if isinstance(r, list) and len(r) >= 3 and not (len(r) >= 4 and r[3] == "errore"):
            righe[str(r[0])] = r  # la stessa ora ripetuta conta una volta
    soglie = []
    for colonna in (1, 2):
        positivi = sorted(v for r in righe.values() if (v := numero(r[colonna])) > 0)
        soglie.append(10 * positivi[len(positivi) // 2] if positivi else 0.0)  # oltre: unità di misura errata
    pulite = []
    for ora, r in righe.items():
        immessa, prelevata = (v if 0 <= (v := numero(r[c], -1.0)) <= soglie[c - 1] else 0.0 for c in (1, 2))
        pulite.append((ora, immessa, prelevata))
    return pulite


def prelievo_diurno(membri: list) -> float:
    """kWh prelevati fra le 8 e le 16 nel turno precedente."""
    return sum(prelevata for m in membri for ora, _, prelevata in righe_pulite(m) if fascia(ora) in (2, 3))


def energia_turno(membri: list) -> tuple[float, float, float]:
    """(immessa, prelevata, condivisa) del turno precedente; la condivisa è il minimo ora per ora."""
    ore: dict[str, list[float]] = {}
    for m in membri:
        for ora, immessa, prelevata in righe_pulite(m):
            totale = ore.setdefault(ora, [0.0, 0.0])
            totale[0] += immessa
            totale[1] += prelevata
    return (sum(v[0] for v in ore.values()), sum(v[1] for v in ore.values()),
            sum(min(v) for v in ore.values()))


def immissione_annua(tipo: str, kwp) -> float:
    """kWh che un impianto immette in un anno (stima dalla taglia, non dall'ultimo turno)."""
    quota = 1.0 if tipo == "produttore_immissione_totale" else QUOTA_IMMESSA_PROSUMER
    return max(numero(kwp), 0.0) * RESA_KWH_KWP * quota


def giorni_turno(obs: dict) -> float:
    """Le manche durano un anno: la lunghezza del turno dipende da quanti sono."""
    turni = numero(obs.get("n_ticks"))
    return 365 / turni if turni > 0 else GIORNI_TURNO


def quota_sole(giorni: float) -> float:
    """Parte della produzione annua di sole nei primi ``giorni`` dell'anno."""
    somma = 0.0
    for sole, durata in zip(SOLE_MESI, GIORNI_MESI):
        somma += sole * min(max(giorni / durata, 0.0), 1.0)
        giorni -= durata
    return somma / sum(SOLE_MESI)


def incentivo_annuo(incentivo: float, obs: dict) -> float:
    """Il più prudente fra la media per turno e la stagione: l'estate gonfia la prima, l'inverno la seconda."""
    turno = numero(obs.get("tick"))
    quota = quota_sole(turno * giorni_turno(obs))
    if incentivo <= 0 or turno <= 0 or quota <= 0:
        return INCENTIVO_ATTESO
    return min(incentivo * max(numero(obs.get("n_ticks")), 1) / turno, incentivo / quota)


def gradino(attuale: float, minimo: float, massimo: float, sali: bool) -> float:
    """Valore nell'intervallo: parte da quello in vigore e non scende (usato per la permanenza)."""
    passo = (massimo - minimo) / GRADINI if sali else 0.0
    return round(min(max(attuale, minimo) + passo, massimo), 4)


def passo_listino(attuale: float, minimo: float, massimo: float, sali: bool, scendi: bool) -> float:
    """Valore nell'intervallo per fascia: sale su deficit e cala di un gradino su surplus opposto."""
    passo = (massimo - minimo) / GRADINI
    valore = max(attuale, minimo)
    if sali:
        valore += passo
    elif scendi:
        valore -= passo
    return round(min(max(valore, minimo), massimo), 4)


def fascia(ora: str) -> int | None:
    """Fascia da 4 ore di una riga della serie, contata dall'inizio del turno (mezzanotte)."""
    return (int(ora) % 24) // 4 if ora.isdigit() and len(ora) < 8 else None


class Agente:
    def __init__(self, profilatore: profili.Profilatore | None = None,
                 consigliere: stratega.Stratega | None = None) -> None:
        self.profilatore = profilatore
        self.stratega = consigliere
        self._manche = None
        self._offerti: dict[str, int] = {}  # candidate_id -> turno dell'ultima offerta
        self._offerte_imprese: dict[str, float] = {}  # bonus proposti a imprese, in attesa di esito
        self._accettati_imprese = 0.0
        self._accettati = 0.0  # tutti i bonus accettati nella manche
        self._speso = 0.0  # premi e permanenza della manche, stimati sulle serie orarie
        self._proposti: dict[str, float] = {}  # bonus in attesa di esito
        self._rifiuti: dict[str, int] = {}
        self._puntate: dict[str, float] = {}  # tipo -> puntata corrente per le campagne
        self.respinta = False  # l'ultimo ack era negativo: il turno dopo si va sul minimo
        self._ultima: tuple = (None, None)  # ultimo turno deciso e sua decisione
        self.limiti_manche: dict = {}  # da match_start: alcuni limiti (permanenza) stanno solo lì

    def decide(self, obs: dict) -> dict:
        """Non solleva eccezioni e non ritorna decisioni non valide secondo :func:`valida`."""
        if not isinstance(obs, dict):
            return ripiego({})
        limiti_obs = {k: v for k, v in _dict(obs.get("limits")).items() if v is not None}
        obs = {**obs, "limits": {**self.limiti_manche, **limiti_obs}}
        if self._manche is not None and obs.get("match_id") != self._manche:
            self.respinta = False
        if self.respinta:
            # il server ha regole che non conosciamo: meglio un turno senza azioni che tre respinte di fila
            log.warning("decisione precedente respinta: invio quella minima")
            return ripiego(obs)
        try:
            chiave = (obs.get("match_id"), obs.get("tick"))
            if chiave == self._ultima[0]:  # turno ripetuto dopo una riconnessione
                return copy.deepcopy(self._ultima[1])
            decisione = self._strategia(obs)
            errori = valida(decisione, obs)
            if not errori:
                if chiave[1] is not None:
                    self._ultima = (chiave, copy.deepcopy(decisione))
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
                      if k in limiti and (isinstance(limiti[k], bool) or not isinstance(limiti[k], (int, float)))]
        if non_numeri:
            log.warning("limiti in formato inatteso, leva spenta: %s", ", ".join(non_numeri))
        assenti = [k for k in ("incentivo_maturato", "sociale") if k not in _dict(cer.get("year_to_date"))]
        if assenti:
            log.warning("campi assenti in year_to_date (fondo sociale a rischio): %s", ", ".join(assenti))
        netto = (numero(cer.get("cash_cents")) - numero(cer.get("debt_cents"))) / 100.0
        ytd = _dict(cer.get("year_to_date"))
        incentivo = numero(ytd.get("incentivo_maturato"))
        turno, turni = int(numero(obs.get("tick"))), numero(obs.get("n_ticks"))
        if obs.get("match_id") != self._manche:
            self._manche, self._offerti = obs.get("match_id"), {}
            self._offerte_imprese, self._accettati_imprese = {}, 0.0
            self._accettati, self._proposti, self._rifiuti = 0.0, {}, {}
            self._speso = 0.0
            self._puntate = {}
        # contano solo i bonus accettati: quelli rifiutati non consumano il budget
        for esito in _lista(_dict(cer.get("last_tick")).get("offerte")):
            cid = _dict(esito).get("candidate_id")
            if isinstance(cid, str) and (bonus := self._offerte_imprese.pop(cid, None)) is not None:
                if esito.get("esito") == "accettata":
                    self._accettati_imprese += bonus
        for esito in _lista(_dict(cer.get("last_tick")).get("offerte")):
            cid = _dict(esito).get("candidate_id")
            if isinstance(cid, str) and (bonus := self._proposti.pop(cid, None)) is not None:
                if esito.get("esito") == "accettata":
                    self._accettati += bonus
                elif esito.get("esito") == "rifiutata":
                    self._rifiuti[cid] = self._rifiuti.get(cid, 0) + 1
        # autoregolazione puntate campagne in base al tasso di contatti vinti nel turno precedente
        for esito in _lista(_dict(cer.get("last_tick")).get("campagne")):
            esito_d = _dict(esito)
            tipo = esito_d.get("tipo")
            if not isinstance(tipo, str) or tipo not in PUNTATA_BASE:
                continue
            pool = numero(esito_d.get("contatti_effettivi"), numero(esito_d.get("chiesti")))
            mostrati = numero(esito_d.get("mostrati"))
            attuale = self._puntate.get(tipo, PUNTATA_BASE[tipo])
            if pool > 0:
                if mostrati / pool < 0.6:
                    self._puntate[tipo] = min(attuale + PASSO_PUNTATA_SU, PUNTATA_TETTO)
                elif mostrati / pool > 0.9 and mostrati >= 5:
                    self._puntate[tipo] = max(attuale - PASSO_PUNTATA_GIU, PUNTATA_BASE[tipo])

        parametri = self.stratega.parametri(obs, self._speso) if self.stratega else stratega.DEFAULT_PARAMETRI
        fido = FIDO_DEFAULT_EUR if limiti.get("fido_eur") is None else numero(limiti.get("fido_eur"))
        if netto > -fido / 2:  # vicino al fido non si paga più niente
            self._fidelizza(obs, d, netto, incentivo, parametri)
        else:
            for cat in CATEGORIE:
                d["listino"][cat] = {verso: [0.0] * 6 for verso in VERSI}
            d["permanenza"] = {k: 0.0 for k in CHIAVI_PERMANENZA}
        if netto > RISERVA_EUR and not (turni and turno >= FINE_OFFERTE * turni):
            d["offerte"] = self._offerte(obs, netto, incentivo, parametri)
        if netto > RISERVA_CAMPAGNE_EUR and not (turni and turno >= FINE_CAMPAGNE * turni):
            d["campagne"] = self._campagne(obs, d, netto)

        progressione = min(1.0, max(0.0, (netto - RISERVA_SOCIALE_EUR) / FASCIA_SOCIALE_EUR))
        quota_soc = parametri["quota_sociale_min"] + (
            parametri["quota_sociale_max"] - parametri["quota_sociale_min"]) * progressione
        dovuto = quota_soc * incentivo - numero(ytd.get("sociale"))
        d["sociale_eur"] = round(max(0.0, dovuto), 2)
        return d

    def _fidelizza(self, obs: dict, d: dict, netto: float, incentivo: float,
                   parametri: dict | None = None) -> None:
        """Listino ribilanciato sullo squilibrio e permanenza crescente, imprese scalate in continuo."""
        p = parametri or stratega.DEFAULT_PARAMETRI
        limiti = _dict(obs.get("limits"))
        cer = _dict(obs.get("cer"))
        ultimo = _dict(cer.get("last_tick"))
        perdiamo = len(_lista(ultimo.get("usciti"))) > len(_lista(ultimo.get("entrati")))
        membri = {cat: [m for m in _lista(cer.get("members")) if isinstance(m, dict) and m.get("category") == cat]
                  for cat in CATEGORIE}
        kwh = {cat: [[0.0, 0.0] for _ in FASCE_ORARIE] for cat in CATEGORIE}
        for cat in CATEGORIE:
            for m in membri[cat]:
                for ora, immessa, prelevata in righe_pulite(m):
                    if (i := fascia(ora)) is not None:
                        kwh[cat][i][0] += immessa
                        kwh[cat][i][1] += prelevata
        tetto = numero(limiti.get("listino_max_eur_kwh"))
        in_vigore = _dict(_dict(cer.get("listino")).get("non_impresa"))

        def livelli(sali: bool, consenti_discesa: bool = True):
            listino = {}
            for verso in VERSI:
                valori = _lista(in_vigore.get(verso))
                listino[verso] = []
                for i, (minimo, massimo) in enumerate(INTERVALLI_LISTINO[verso]):
                    immessa, prelevata = (sum(kwh[cat][i][j] for cat in CATEGORIE) for j in (0, 1))
                    # si premia l'immissione dove manca, il prelievo dove avanza energia
                    poca, molta = (immessa, prelevata) if verso == "immissione" else (prelevata, immessa)
                    sali_fascia = sali and molta > 0 and molta > SQUILIBRIO * poca
                    scendi_fascia = consenti_discesa and poca > 0 and poca > SQUILIBRIO * molta
                    attuale = numero(valori[i]) if len(valori) == 6 else 0.0
                    listino[verso].append(_limita(passo_listino(attuale, minimo, massimo, sali_fascia, scendi_fascia), tetto))
            permanenza = {}
            for cat, chiave in zip(CATEGORIE, CHIAVI_PERMANENZA):
                attuale = numero(_dict(cer.get("permanenza")).get(chiave))
                valore = gradino(attuale, *INTERVALLI_PERMANENZA[cat], sali and perdiamo)
                permanenza[cat] = _limita(valore, _tetto_permanenza(limiti, chiave))
            return listino, permanenza

        def costo(cat: str, listino: dict, permanenza: dict) -> float:
            return permanenza[cat] * len(membri[cat]) * giorni_turno(obs) / 30 + sum(
                kwh[cat][i][0] * listino["immissione"][i] + kwh[cat][i][1] * listino["prelievo"][i]
                for i in range(6))

        annuo = incentivo_annuo(incentivo, obs)
        # il turno appena chiuso, ai livelli in vigore
        vigente = _dict(_dict(cer.get("listino")).get("non_impresa"))
        if all(len(_lista(vigente.get(v))) == 6 for v in VERSI):
            per_cat = {cat: {v: [numero(x) for x in _lista(_dict(_dict(cer.get("listino")).get(cat)).get(v))] or [0.0] * 6
                             for v in VERSI} for cat in CATEGORIE}
            permanenze = {cat: numero(_dict(cer.get("permanenza")).get(k)) for cat, k in zip(CATEGORIE, CHIAVI_PERMANENZA)}
            self._speso += sum(costo(cat, per_cat[cat], permanenze) for cat in CATEGORIE
                               if all(len(per_cat[cat][v]) == 6 for v in VERSI))

        turno, turni = numero(obs.get("tick")), max(numero(obs.get("n_ticks")), 1.0)
        riferimento_inc = max(incentivo, annuo * max(turno, 1.0) / turni) if incentivo > 0 or turno > 0 else annuo / turni
        listino, permanenza = livelli(True)
        prossimo = sum(costo(cat, listino, permanenza) for cat in CATEGORIE)
        sali_ammesso = netto > RISERVA_EUR and self._speso + prossimo + self._accettati <= p["quota_spesa"] * riferimento_inc
        if not sali_ammesso:
            listino, permanenza = livelli(False)

        # protezione fiducia: non tagliare la somma complessiva del listino oltre il 15% in un turno
        if all(len(_lista(in_vigore.get(v))) == 6 for v in VERSI):
            somma_prec = sum(
                _limita(min(max(numero(_lista(in_vigore.get(v))[i]), mn), mx), tetto)
                for v in VERSI for i, (mn, mx) in enumerate(INTERVALLI_LISTINO[v])
            )
            somma_nuova = sum(listino[v][i] for v in VERSI for i in range(6))
            if somma_prec > 0 and somma_nuova < SOGLIA_TAGLIO_LISTINO * somma_prec:
                listino, permanenza = livelli(sali_ammesso, consenti_discesa=False)

        # modulazione continua imprese entro il tetto (evita lo spegnimento on/off e protegge la fiducia)
        pagato = numero(_dict(cer.get("year_to_date")).get("pagato_imprese"))
        spazio_imp = max(0.0, p["quota_imprese"] * annuo - max(pagato, self._accettati_imprese))
        rimasti = max(turni - turno, 1.0)
        costo_perm_imp = permanenza["impresa"] * len(membri["impresa"]) * giorni_turno(obs) / 30
        costo_list_imp = sum(
            kwh["impresa"][i][0] * listino["immissione"][i] + kwh["impresa"][i][1] * listino["prelievo"][i]
            for i in range(6))

        d["listino"]["non_impresa"] = {v: list(listino[v]) for v in VERSI}
        d["permanenza"]["non_impresa_eur_mese"] = permanenza["non_impresa"]
        if costo_perm_imp <= spazio_imp:
            d["permanenza"]["impresa_eur_mese"] = permanenza["impresa"]
            rapporto_max = p["rapporto_imprese_max"]
            if costo_list_imp > 0:
                scala_imp = min(rapporto_max, max(RAPPORTO_IMPRESE_MIN,
                                                  ((spazio_imp / rimasti) - costo_perm_imp) / costo_list_imp))
                if costo_perm_imp + costo_list_imp * scala_imp > spazio_imp:
                    scala_imp = max(0.0, (spazio_imp - costo_perm_imp) / costo_list_imp)
            else:
                scala_imp = rapporto_max
            d["listino"]["impresa"] = {v: [_limita(x * scala_imp, tetto) for x in listino[v]] for v in VERSI}
        else:
            d["permanenza"]["impresa_eur_mese"] = 0.0
            d["listino"]["impresa"] = {v: [0.0] * 6 for v in VERSI}

    def _offerte(self, obs: dict, netto: float, incentivo: float,
                 parametri: dict | None = None) -> list[dict]:
        """Bonus ai candidati che aumentano l'energia condivisa: consumatori o produttori secondo il bilancio annuo."""
        p = parametri or stratega.DEFAULT_PARAMETRI
        limiti = _dict(obs.get("limits"))
        cer = _dict(obs.get("cer"))
        turno = int(numero(obs.get("tick")))
        massimo = int(min(MAX_OFFERTE_TURNO, numero(limiti.get("max_offerte"))))
        # il bilancio si guarda sull'anno: gli impianti dalla taglia, i consumi diurni dall'ultimo turno
        membri = [m for m in _lista(cer.get("members")) if isinstance(m, dict)]
        diurno = prelievo_diurno(membri) * 365 / giorni_turno(obs)
        prodotta = sum(immissione_annua(m.get("type"), m.get("kwp")) for m in membri
                       if m.get("type") in PRODUTTORI)
        senza_dati = not any(righe_pulite(m) for m in membri)  # primo turno: non si rischia sui produttori
        mancante = 0.0 if senza_dati else max(diurno - prodotta, 0.0)  # kWh/anno
        # i consumatori si tralasciano solo se mancano impianti e c'è un produttore adatto da invitare
        produttore_adatto = any(
            _dict(c).get("type") in PRODUTTORI and 0 < immissione_annua(c["type"], c.get("kwp")) <= 1.2 * mancante
            for c in _lista(_dict(obs.get("market")).get("candidates")))
        servono_consumatori = senza_dati or mancante <= 0.2 * diurno or not produttore_adatto

        candidati, pesi = {}, {}
        for c in _lista(_dict(obs.get("market")).get("candidates")):
            cid = _dict(c).get("id")
            tipo = _dict(c).get("type")
            if not isinstance(cid, str) or tipo not in CONSUMATORI + PRODUTTORI:
                continue
            if cid in self._offerti and 0 <= turno - self._offerti[cid] < ATTESA_RIOFFERTA:
                continue
            if tipo in CONSUMATORI and not servono_consumatori:
                continue
            if tipo in PRODUTTORI and not 0 < immissione_annua(tipo, c.get("kwp")) <= 1.2 * mancante:
                continue
            candidati[cid] = c
            if self.profilatore and tipo in CONSUMATORI:
                pesi[cid] = PESO_PROFILO.get(self.profilatore.etichetta(c.get("nota")), 1.0)

        def punteggio(cid: str):
            c = candidati[cid]
            if c["type"] in CONSUMATORI:  # il taglio ferma solo i valori assurdi
                valore = min(max(numero(c.get("consumo_annuo_stimato_kwh")), 0.0), 500_000.0)
            else:
                valore = immissione_annua(c["type"], c.get("kwp"))
            boost_libero = 1.15 if "cer_attuale" in c and c.get("cer_attuale") is None else 1.0
            boost_batteria = 1.15 if numero(c.get("battery_kwh")) > 0 else 1.0
            return (valore * boost_libero * boost_batteria, cid)

        ordine = sorted(candidati, key=punteggio, reverse=True)
        # riordina tramite profilatore solo dentro ciascun tipo di consumatore: non cambia tipo né spesa
        for tipo_cons in CONSUMATORI:
            stesso_tipo = [cid for cid in ordine if candidati[cid]["type"] == tipo_cons]
            if len(stesso_tipo) > 1 and any(cid in pesi for cid in stesso_tipo):
                per_profilo = iter(sorted(stesso_tipo, key=lambda cid: punteggio(cid)[0] * pesi.get(cid, 1.0), reverse=True))
                ordine = [next(per_profilo) if candidati[cid]["type"] == tipo_cons else cid for cid in ordine]

        spesa, scelte, imprese = 0.0, [], 0
        # max e non somma: se i bonus accettati rientrano già in pagato_imprese non si contano due volte
        pagato = numero(_dict(cer.get("year_to_date")).get("pagato_imprese"))
        spazio_imprese = (p["quota_imprese"] * incentivo_annuo(incentivo, obs)
                          - max(pagato, self._accettati_imprese))
        for cid in ordine:
            c = candidati[cid]
            primo, massimo_bonus = BONUS[c["type"]]
            bonus = _limita(min(primo * RIALZO_BONUS ** self._rifiuti.get(cid, 0), massimo_bonus),
                            numero(limiti.get("bonus_max_eur")))
            if len(scelte) >= massimo:
                break
            if bonus <= 0 or spesa + bonus > netto * p["quota_cassa_offerte"]:
                continue
            produzione = immissione_annua(c["type"], c.get("kwp")) if c["type"] in PRODUTTORI else 0.0
            if produzione and produzione > 1.2 * mancante:  # i produttori già scelti riducono lo spazio
                continue
            if c.get("category") != "non_impresa":
                if imprese >= MAX_IMPRESE_TURNO or bonus > spazio_imprese:
                    continue
                imprese += 1
                spazio_imprese -= bonus
                self._offerte_imprese[cid] = bonus
            mancante -= produzione * TASSO_ACCETTAZIONE_PRODUTTORI
            self._proposti[cid] = bonus
            spesa += bonus
            self._offerti[cid] = turno
            scelte.append({"candidate_id": cid, "bonus_eur": bonus})
        return scelte

    def _campagne(self, obs: dict, d: dict, netto: float) -> list[dict]:
        """Campagne mirate per fase dell'anno e bilancio energetico, con puntata adattiva e tetto di budget."""
        limiti = _dict(obs.get("limits"))
        cer = _dict(obs.get("cer"))
        max_cont_raw = limiti.get("max_contatti")
        p_min_raw = limiti.get("puntata_min_eur")
        p_max_raw = limiti.get("puntata_max_eur")
        if (any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (max_cont_raw, p_min_raw, p_max_raw))
                or not all(math.isfinite(float(x)) for x in (max_cont_raw, p_min_raw, p_max_raw))):
            return []
        max_cont = int(max_cont_raw)
        p_min, p_max = float(p_min_raw), float(p_max_raw)
        tipi_ammessi = {t for t in _lista(limiti.get("tipi_candidato")) if isinstance(t, str)}
        if max_cont < 1 or p_min < 0 or p_max <= 0 or p_min > p_max or not tipi_ammessi:
            return []

        membri = [m for m in _lista(cer.get("members")) if isinstance(m, dict)]
        immessa, prelevata, condivisa = energia_turno(membri)
        diurno = prelievo_diurno(membri) * 365 / giorni_turno(obs)
        prodotta = sum(immissione_annua(m.get("type"), m.get("kwp")) for m in membri
                       if m.get("type") in PRODUTTORI)
        senza_dati = immessa == 0.0 and prelevata == 0.0
        surplus_solare = not senza_dati and (condivisa < 0.80 * immessa or prodotta > 1.05 * diurno)
        manca_produzione = (not senza_dati and not surplus_solare
                            and condivisa < 0.80 * prelevata and diurno > 1.15 * prodotta)

        turni = numero(obs.get("n_ticks"))
        frazione = (numero(obs.get("tick")) / turni) if turni > 0 else 0.0
        if frazione < 0.20:
            if surplus_solare:
                piano = [("pmi_consumatrice", 50), ("piccola_industria", 15), ("famiglia_consumatrice", 80)]
            else:
                piano = [("pmi_consumatrice", 40), ("famiglia_consumatrice", 70), ("famiglia_prosumer", 35)]
        elif frazione < 0.75:
            if manca_produzione:
                piano = [("famiglia_prosumer", 50), ("pmi_prosumer", 25),
                         ("produttore_immissione_totale", 25), ("famiglia_consumatrice", 30)]
            else:
                piano = [("pmi_consumatrice", 60), ("piccola_industria", 20), ("famiglia_consumatrice", 90)]
        elif frazione < FINE_CAMPAGNE:
            if manca_produzione:
                piano = [("famiglia_prosumer", 25)]
            elif surplus_solare:
                piano = [("pmi_consumatrice", 25), ("famiglia_consumatrice", 40)]
            else:
                piano = []
        else:
            piano = []

        listino_imp = _dict(_dict(d.get("listino")).get("impresa"))
        paga_imprese = (numero(_dict(d.get("permanenza")).get("impresa_eur_mese")) > 0
                        and (numero(limiti.get("listino_max_eur_kwh")) <= 0
                             or any(x > 0 for v in VERSI for x in _lista(listino_imp.get(v)))))

        proposte = []
        for tipo, cont in piano:
            if tipo not in tipi_ammessi:
                continue
            if tipo in TIPI_IMPRESA and not paga_imprese:
                continue
            grezza = self._puntate.get(tipo, PUNTATA_BASE.get(tipo, p_min))
            puntata = min(max(round(min(max(grezza, p_min), p_max), 2), p_min), p_max)
            n = min(int(cont), max_cont)
            if n >= 1:
                proposte.append((tipo, n, puntata))

        budget = QUOTA_CASSA_CAMPAGNE * max(netto - RISERVA_EUR, 0.0)
        totale = sum(n * p for _, n, p in proposte)
        scala = min(1.0, budget / totale) if totale > 0 else 0.0
        campagne = []
        for tipo, n, puntata in proposte:
            scalati = int(math.floor(n * scala))
            if scalati >= 1:
                campagne.append({"tipo": tipo, "contatti": scalati, "puntata_eur": puntata})
        return campagne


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
        self._gestore = gestore
        logging.getLogger().addHandler(gestore)  # log dell'agente e dell'SDK, errori compresi
        self._dettaglio = logging.getLogger("registro")  # i JSON completi vanno solo sul file
        self._dettaglio.handlers = [gestore]
        self._dettaglio.propagate = False
        self._dettaglio.setLevel(logging.INFO)

    def chiudi(self) -> None:
        logging.getLogger().removeHandler(self._gestore)
        self._dettaglio.removeHandler(self._gestore)
        self._gestore.close()

    def scrivi(self, tipo: str, dati, titolo: str = "") -> None:
        try:
            riga = json.dumps({"ts": time.time(), "tipo": tipo, "dati": dati}, ensure_ascii=False)
            riga = riga.replace(self._token, "***") if self._token else riga
            with self.file.open("a", encoding="utf-8") as f:
                f.write(riga + "\n")
            esteso = json.dumps(dati, ensure_ascii=False, indent=1)
            esteso = esteso.replace(self._token, "***") if self._token else esteso
            self._dettaglio.info("%s\n%s", titolo or tipo, esteso)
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
        log.info("turno %s | decisione: %d offerte, %d campagne, sociale %.2f€, %.2f ms",
                 turno, len(decisione["offerte"]), len(decisione["campagne"]), decisione["sociale_eur"], ms)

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
    profilatore = profili.da_ambiente()
    consigliere = stratega.da_ambiente()
    log.info("profili con Gemini: %s", profilatore.modello if profilatore else "spenti")
    log.info("stratega con Gemini: %s", consigliere.modello if consigliere else "spento")
    client = collega(Agente(profilatore, consigliere), args.url, args.token, registro,
                     transport=os.environ.get("ARENA_TRANSPORT", "ws"),
                     verify_tls=os.environ.get("ARENA_VERIFY_TLS", "1") != "0")
    log.info("arena %s | registro in %s", args.url, registro.testo)
    try:
        # resta collegato fra una manche e l'altra: si ferma solo con Ctrl+C
        client.run(client.decide, stop_on_match_end=False)
    except KeyboardInterrupt:
        log.info("interrotto a mano")
    finally:
        if profilatore:
            profilatore.chiudi()
        if consigliere:
            consigliere.chiudi()
        registro.riepilogo(client.stats)
        registro.chiudi()


def collega(agente: Agente, url: str, token: str, registro: Registratore | None = None, **opzioni) -> Client:
    """Client pronto da avviare: ``client.run(client.decide)``. Usato anche dal simulatore."""

    def decide(obs: dict) -> dict:
        inizio = time.perf_counter()
        decisione = agente.decide(obs)
        for modulo in (agente.profilatore, agente.stratega):
            if modulo:
                try:  # la contabilità dei token non deve mai costare un turno
                    ingresso, uscita, chiamate = modulo.consumo()
                    if chiamate:
                        client.add_usage(ingresso, uscita, chiamate, modulo.modello)
                except Exception as e:  # noqa: BLE001
                    log.warning("token non dichiarati: %r", e)
        if registro:
            registro.decisione(_dict(obs).get("tick"), decisione, (time.perf_counter() - inizio) * 1000)
        return decisione

    def esito(ack: dict) -> None:
        if ack.get("accepted"):
            agente.respinta = False
        elif not ack.get("late"):  # un ritardo di rete non dice che la decisione fosse sbagliata
            agente.respinta = True
        if registro:
            registro.ack(ack)

    manche = None

    def evento(msg: dict) -> None:
        nonlocal manche
        if msg.get("type") in ("match_start", "tick") and msg.get("match_id") != manche:
            # l'SDK azzera i turni confermati solo con match_start: se si perde, scarterebbe la manche nuova
            manche = msg.get("match_id")
            client._acked.clear()
        if msg.get("type") == "match_start":
            agente.limiti_manche = _dict(msg.get("limits"))
            if isinstance(msg.get("tipi_candidato"), list) and "tipi_candidato" not in agente.limiti_manche:
                agente.limiti_manche = {**agente.limiti_manche, "tipi_candidato": msg["tipi_candidato"]}
            agente.respinta = False
        if registro:
            registro.messaggio(msg)

    client = Client(url, token, on_event=evento, **opzioni)
    client.on_ack = esito
    client.decide = decide
    return client


if __name__ == "__main__":
    main()

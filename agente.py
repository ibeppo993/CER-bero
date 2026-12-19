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
from datetime import date
from pathlib import Path

import profili
from arena_client import ArenaClient

log = logging.getLogger("agente")

CATEGORIE = ("non_impresa", "impresa")
VERSI = ("immissione", "prelievo")
CHIAVI_PERMANENZA = ("non_impresa_eur_mese", "impresa_eur_mese")

# Parametri di strategia: stime da tarare. Le fonti sono in docs/strategia.md
RISERVA_EUR = 1000.0             # sotto questa cassa netta non si fanno offerte
# listino per fascia (minimo, massimo) in €/kWh: si parte dal minimo, si sale a gradini e non si scende
FASCE_ORARIE = ((0, 4), (4, 8), (8, 12), (12, 16), (16, 20), (20, 24))
INTERVALLI_LISTINO = {
    "immissione": ((0.012, 0.035), (0.012, 0.035), (0.0, 0.01), (0.0, 0.01), (0.012, 0.04), (0.02, 0.055)),
    "prelievo": ((0.0, 0.0), (0.0, 0.0), (0.012, 0.045), (0.012, 0.045), (0.006, 0.02), (0.0, 0.0)),
}
INTERVALLI_PERMANENZA = {"non_impresa": (0.4, 1.0), "impresa": (0.3, 0.5)}  # €/mese per membro
GRADINI = 4                      # rialzi per andare dal minimo al massimo
SQUILIBRIO = 1.2                 # oltre questo rapporto fra immessa e prelevata la fascia è sbilanciata
QUOTA_SPESA = 0.30               # oltre questa parte dell'incentivo già maturato non si rialza
INCENTIVO_ATTESO = 8000.0        # € l'anno, finché non c'è incentivo maturato
BONUS = {"famiglia_consumatrice": (50.0, 80.0), "famiglia_prosumer": (60.0, 80.0),  # € (primo, massimo)
         "pmi_consumatrice": (120.0, 250.0), "pmi_prosumer": (100.0, 200.0),
         "produttore_immissione_totale": (100.0, 150.0), "piccola_industria": (150.0, 300.0)}
RIALZO_BONUS = 1.25              # dopo ogni rifiuto dello stesso candidato
MAX_OFFERTE_TURNO = 10
MAX_IMPRESE_TURNO = 6
QUOTA_CASSA_OFFERTE = 0.10       # frazione della cassa netta impegnabile in un turno
ATTESA_RIOFFERTA = 3             # turni prima di riproporre un bonus allo stesso candidato
QUOTA_IMPRESE = 0.30             # premi e bonus alle imprese, sull'incentivo annuo previsto (tetto vero non noto)
QUOTA_SOCIALE = 0.12             # il minimo è il 5%; il valore ottimo non è noto
QUOTA_SOCIALE_MIN = 0.06         # con la cassa sotto la riserva
MARGINE_TETTO_IMPRESE = 0.8      # si usa solo questa parte del tetto, che è stimato
PESO_LIBERO = 3.0                # un candidato senza CER vale di più: accetta molto più spesso
FORBICE_BONUS = (0.75, 1.5)      # il primo bonus segue l'energia del candidato rispetto ai suoi simili
FINE_OFFERTE = 0.85              # niente offerte nell'ultima parte dell'anno
RESA_KWH_KWP = 1108              # produzione annua per kWp, dalla curva di addestramento
QUOTA_IMMESSA_PROSUMER = 0.6     # parte della produzione che un prosumer non consuma (stima)
GIORNI_TURNO = 25                # se manca il numero di turni della manche
# kWh/kWp di ogni mese, dalla curva di addestramento: la stagione per prevedere l'incentivo
SOLE_MESI = (20.6, 30.7, 97.7, 88.4, 138.4, 140.1, 191.1, 162.6, 112.4, 64.4, 38.3, 23.6)
GIORNI_MESI = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# campagne nelle festività; il costo vero non è documentato, quindi si conta il peggiore (contatti × puntata)
CAMPAGNA_CONTATTI = 10           # per tipo e per festività
CAMPAGNA_PUNTATA_EUR = 2.0
CAMPAGNE_MAX_EUR = 1200.0        # in tutta la manche: 10 festività, 6 tipi, 20 € ciascuno
CAMPAGNE_RISERVA_EUR = 2000.0    # sotto questa cassa netta niente campagne

FESTIVITA_FISSE = ((1, 1), (1, 6), (4, 25), (5, 1), (6, 2), (8, 15), (11, 1), (12, 8), (12, 25))  # più Pasqua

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


def valida_campagne(campagne, limiti: dict) -> list[str]:
    """Regole del regolamento: al più una per tipo, tipo ammesso, contatti e puntata entro i limiti."""
    if not isinstance(campagne, list):
        return ["campagne non è una lista"]
    tipi, errori = [], []
    for c in campagne:
        if not isinstance(c, dict) or set(c) != {"tipo", "contatti", "puntata_eur"}:
            return ["campi campagna errati"]
        tipi.append(c["tipo"])
        contatti, puntata = c["contatti"], numero(c["puntata_eur"], -1.0)
        if c["tipo"] not in _lista(limiti.get("tipi_candidato")):
            errori.append("tipo di campagna sconosciuto")
        if type(contatti) is not int or not 1 <= contatti <= numero(limiti.get("max_contatti")):
            errori.append("contatti fuori intervallo")
        if not 0 < numero(limiti.get("puntata_min_eur")) <= puntata <= numero(limiti.get("puntata_max_eur")):
            errori.append("puntata fuori intervallo")
    if len(tipi) != len(set(map(str, tipi))):
        errori.append("più campagne per lo stesso tipo")
    return errori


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

    errori += valida_campagne(decisione.get("campagne"), limiti)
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
        if isinstance(r, list) and len(r) >= 3:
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


def sole_per_fascia(obs: dict) -> list[float]:
    """Indice solare medio al giorno nelle 6 fasce, dalle previsioni del turno che inizia (maltempo compreso)."""
    giorni = [g for g in _lista(_dict(obs.get("forecast")).get("indice_solare")) if len(_lista(g)) == 24]
    if not giorni:
        return []
    return [sum(numero(g[h]) for g in giorni for h in range(da, a)) / len(giorni) for da, a in FASCE_ORARIE]


def pasqua(anno: int) -> date:
    """Domenica di Pasqua nel calendario gregoriano."""
    a, (b, c) = anno % 19, divmod(anno, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    mese, giorno = divmod(h + l - 7 * ((a + 11 * h + 22 * l) // 451) + 114, 31)
    return date(anno, mese, giorno + 1)


def festivita_nel_turno(obs: dict) -> int:
    """Quante festività italiane cadono fra ``tick_start`` e ``tick_end`` (Pasqua e Natale valgono una)."""
    try:
        inizio = date.fromisoformat(str(obs.get("tick_start"))[:10])
        fine = date.fromisoformat(str(obs.get("tick_end"))[:10])
    except ValueError:
        return 0
    feste = [date(anno, mese, giorno) for anno in range(inizio.year, min(fine.year, inizio.year + 1) + 1)
             for mese, giorno in FESTIVITA_FISSE]
    feste += [pasqua(anno) for anno in {inizio.year, fine.year}]
    return sum(inizio <= festa <= fine for festa in feste)


def gradino(attuale: float, minimo: float, massimo: float, sali: bool) -> float:
    """Valore nell'intervallo: parte da quello in vigore e non scende."""
    passo = (massimo - minimo) / GRADINI if sali else 0.0
    return round(min(max(attuale, minimo) + passo, massimo), 4)


def fascia(ora: str) -> int | None:
    """Fascia da 4 ore di una riga della serie, contata dall'inizio del turno (mezzanotte)."""
    return (int(ora) % 24) // 4 if ora.isdigit() and len(ora) < 8 else None


class Agente:
    def __init__(self, profilatore: profili.Profilatore | None = None) -> None:
        self.profilatore = profilatore
        self._manche = None
        self._offerti: dict[str, int] = {}  # candidate_id -> turno dell'ultima offerta
        self._offerte_imprese: dict[str, float] = {}  # bonus proposti a imprese, in attesa di esito
        self._accettati_imprese = 0.0
        self._accettati = 0.0  # tutti i bonus accettati nella manche
        self._speso = 0.0  # premi e permanenza della manche, stimati sulle serie orarie
        self._proposti: dict[str, float] = {}  # bonus in attesa di esito
        self._rifiuti: dict[str, int] = {}
        self.respinta = False  # l'ultimo ack era negativo: il turno dopo si va sul minimo
        self._ultima: tuple = (None, None)  # ultimo turno deciso e sua decisione
        self._sole: tuple = (None, [])  # (turno, indice solare per fascia) dell'ultima previsione vista
        self._fattore = 1.0  # riduzione dei premi alle imprese: una volta scesa non risale
        self._campagne_eur = 0.0  # spesa massima già impegnata in campagne nella manche
        self._residuo_imprese = 0.0
        self.campagne_ammesse = True  # spente se l'Arena respinge una decisione che ne conteneva
        self._inviate = False
        self.limiti_manche: dict = {}  # da match_start: alcuni limiti (permanenza) stanno solo lì

    def decide(self, obs: dict) -> dict:
        """Non solleva eccezioni e non ritorna decisioni non valide secondo :func:`valida`."""
        if isinstance(obs, dict):
            obs = {**obs, "limits": {**self.limiti_manche, **_dict(obs.get("limits"))}}
            if "permanenza_max_eur_mese" not in obs["limits"]:
                # sta solo in match_start: dopo un riavvio a metà manche si conserva il contributo in vigore
                vigente = _dict(_dict(obs.get("cer")).get("permanenza"))
                obs["limits"]["permanenza_max_eur_mese"] = {
                    k: max(numero(vigente.get(k)), INTERVALLI_PERMANENZA[cat][0])
                    for cat, k in zip(CATEGORIE, CHIAVI_PERMANENZA)}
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
            if errori and decisione["campagne"]:  # si rinuncia alle campagne, non a tutto il turno
                log.error("campagne scartate in locale: %s", "; ".join(errori))
                decisione["campagne"] = []
                errori = valida(decisione, obs)
            if not errori:
                self._inviate = bool(decisione["campagne"])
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
                      if k in limiti and not isinstance(limiti[k], (int, float))]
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
            self._speso, self._sole, self._fattore = 0.0, (None, []), 1.0
            self._campagne_eur = 0.0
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

        fido = numero(limiti.get("fido_eur"))
        if netto > -fido / 2:  # vicino al fido non si paga più niente
            self._fidelizza(obs, d, netto, incentivo)
        else:
            for cat in CATEGORIE:
                d["listino"][cat] = {verso: [0.0] * 6 for verso in VERSI}
            d["permanenza"] = {k: 0.0 for k in CHIAVI_PERMANENZA}
        if netto > RISERVA_EUR and not (turni and turno >= FINE_OFFERTE * turni):
            d["offerte"] = self._offerte(obs, netto, incentivo)

        d["campagne"] = self._campagne(obs, netto)
        quota = QUOTA_SOCIALE if netto > RISERVA_EUR else QUOTA_SOCIALE_MIN
        # all'ultimo turno il maturato non comprende ancora il periodo che si sta per giocare
        base = incentivo * turni / turno if turni and turno >= turni - 1 > 0 else incentivo
        dovuto = quota * base - numero(ytd.get("sociale"))
        d["sociale_eur"] = round(max(0.0, dovuto), 2)
        return d

    def _campagne(self, obs: dict, netto: float) -> list[dict]:
        """Nei turni con una festività, una campagna per ogni tipo di utente, entro un tetto di spesa fisso."""
        limiti = _dict(obs.get("limits"))
        feste = festivita_nel_turno(obs)
        if not self.campagne_ammesse or netto <= CAMPAGNE_RISERVA_EUR or not feste:
            return []
        puntata = min(max(CAMPAGNA_PUNTATA_EUR, numero(limiti.get("puntata_min_eur"))),
                      numero(limiti.get("puntata_max_eur")))
        contatti = int(min(CAMPAGNA_CONTATTI * feste, numero(limiti.get("max_contatti"))))
        campagne = []
        for tipo in dict.fromkeys(t for t in _lista(limiti.get("tipi_candidato")) if isinstance(t, str)):
            campagna = {"tipo": tipo, "contatti": contatti, "puntata_eur": puntata}
            costo = contatti * puntata
            if valida_campagne([campagna], limiti) or self._campagne_eur + costo > CAMPAGNE_MAX_EUR:
                continue
            self._campagne_eur += costo
            campagne.append(campagna)
        return campagne

    def rifiutata(self) -> None:
        """L'Arena ha respinto l'ultima decisione: minimo al turno dopo, e niente più campagne se ne aveva."""
        self.respinta = True
        if self._inviate:
            self.campagne_ammesse = False

    def nuova_manche(self, limiti: dict) -> None:
        self.limiti_manche, self.respinta, self.campagne_ammesse, self._inviate = limiti, False, True, False

    def _fidelizza(self, obs: dict, d: dict, netto: float, incentivo: float) -> None:
        """Listino e permanenza dentro i loro intervalli: si sale dove serve, se il budget lo consente."""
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

        # quanto sole in più o in meno del turno appena chiuso: l'immissione si guarda in avanti
        sole, turno_prima = sole_per_fascia(obs), self._sole[0]
        prima = self._sole[1] if turno_prima == numero(obs.get("tick")) - 1 else []
        meteo = [min(max(s / p, 0.5), 2.0) if p > 0.01 else 1.0 for s, p in zip(sole, prima)] or [1.0] * 6
        self._sole = (numero(obs.get("tick")), sole)

        def livelli(sali: bool):
            listino = {}
            for verso in VERSI:
                valori = _lista(in_vigore.get(verso))
                listino[verso] = []
                for i, (minimo, massimo) in enumerate(INTERVALLI_LISTINO[verso]):
                    immessa, prelevata = (sum(kwh[cat][i][j] for cat in CATEGORIE) for j in (0, 1))
                    immessa *= meteo[i] if i < len(meteo) else 1.0
                    # si premia l'immissione dove manca, il prelievo dove avanza energia
                    poca, molta = (immessa, prelevata) if verso == "immissione" else (prelevata, immessa)
                    serve = sali and poca > 0 and molta > SQUILIBRIO * poca
                    attuale = numero(valori[i]) if len(valori) == 6 else 0.0
                    listino[verso].append(_limita(gradino(attuale, minimo, massimo, serve), tetto))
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
        # il turno appena chiuso, ai livelli in vigore; il freno guarda ciò che è già successo, non le previsioni
        vigente = _dict(_dict(cer.get("listino")).get("non_impresa"))
        if all(len(_lista(vigente.get(v))) == 6 for v in VERSI):
            per_cat = {cat: {v: [numero(x) for x in _lista(_dict(_dict(cer.get("listino")).get(cat)).get(v))] or [0.0] * 6
                             for v in VERSI} for cat in CATEGORIE}
            permanenze = {cat: numero(_dict(cer.get("permanenza")).get(k)) for cat, k in zip(CATEGORIE, CHIAVI_PERMANENZA)}
            self._speso += sum(costo(cat, per_cat[cat], permanenze) for cat in CATEGORIE
                               if all(len(per_cat[cat][v]) == 6 for v in VERSI))
        listino, permanenza = livelli(True)
        prossimo = sum(costo(cat, listino, permanenza) for cat in CATEGORIE)
        if netto <= RISERVA_EUR or self._speso + prossimo + self._accettati > QUOTA_SPESA * incentivo:
            listino, permanenza = livelli(False)  # niente rialzi, ma nemmeno tagli

        # oltre il tetto i premi alle imprese si restituiscono raddoppiati: si riducono per arrivare a fine anno
        pagato = numero(_dict(cer.get("year_to_date")).get("pagato_imprese"))
        tetto_imprese = MARGINE_TETTO_IMPRESE * QUOTA_IMPRESE * annuo
        usato = pagato + self._accettati_imprese  # nel dubbio che il pagato non comprenda i bonus, si sommano
        spazio = tetto_imprese - usato
        servono = costo("impresa", listino, permanenza) * max(numero(obs.get("n_ticks")) - numero(obs.get("tick")), 1)
        fattore = min(max(spazio / servono, 0.0), 1.0) if servono > 0 else float(spazio > 0)
        # finché si è usata meno di metà del tetto non si taglia: a inizio anno la previsione oscilla
        if usato > tetto_imprese / 2:
            self._fattore = min(self._fattore, fattore)
        self._residuo_imprese = servono * self._fattore  # listino e permanenza da pagare fino a fine anno
        for cat, chiave in zip(CATEGORIE, CHIAVI_PERMANENZA):
            f = 1.0 if cat == "non_impresa" else self._fattore
            d["listino"][cat] = {v: [_limita(x * f, tetto) for x in listino[v]] for v in VERSI}
            d["permanenza"][chiave] = _limita(permanenza[cat] * f, permanenza[cat])

    def _offerte(self, obs: dict, netto: float, incentivo: float) -> list[dict]:
        """Bonus ai candidati che aumentano l'energia condivisa: consumatori o produttori secondo il bilancio annuo."""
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
            if tipo == "piccola_industria" and c.get("cer_attuale"):
                continue  # nella Manche 01 rifiutate tutte, e occupavano posti e budget
            if tipo in CONSUMATORI and not servono_consumatori:
                continue
            if tipo in PRODUTTORI and not 0 < immissione_annua(tipo, c.get("kwp")) <= 1.2 * mancante:
                continue
            candidati[cid] = c
            if self.profilatore and tipo == "famiglia_consumatrice":
                pesi[cid] = PESO_PROFILO.get(self.profilatore.etichetta(c.get("nota")), 1.0)

        def energia(c: dict) -> float:
            if c["type"] in CONSUMATORI:  # il taglio ferma solo i valori assurdi
                return min(max(numero(c.get("consumo_annuo_stimato_kwh")), 0.0), 500_000.0)
            return immissione_annua(c["type"], c.get("kwp"))

        def punteggio(cid: str):
            c = candidati[cid]
            return (energia(c) * (1.0 if c.get("cer_attuale") else PESO_LIBERO), cid)

        simili: dict[str, list[float]] = {}
        for c in _lista(_dict(obs.get("market")).get("candidates")):
            if _dict(c).get("type") in BONUS:
                simili.setdefault(c["type"], []).append(energia(c))
        mediane = {tipo: sorted(v)[len(v) // 2] for tipo, v in simili.items()}

        ordine = sorted(candidati, key=punteggio, reverse=True)
        famiglie = [cid for cid in ordine if candidati[cid]["type"] == "famiglia_consumatrice"]
        per_profilo = iter(sorted(famiglie, key=lambda cid: punteggio(cid)[0] * pesi.get(cid, 1.0), reverse=True))
        ordine = [next(per_profilo) if candidati[cid]["type"] == "famiglia_consumatrice" else cid for cid in ordine]

        spesa, scelte, imprese = 0.0, [], 0
        # max e non somma: se i bonus accettati rientrano già in pagato_imprese non si contano due volte
        pagato = numero(_dict(cer.get("year_to_date")).get("pagato_imprese"))
        spazio_imprese = (MARGINE_TETTO_IMPRESE * QUOTA_IMPRESE * incentivo_annuo(incentivo, obs)
                          - pagato - self._accettati_imprese - self._residuo_imprese)
        for cid in ordine:
            c = candidati[cid]
            primo, massimo_bonus = BONUS[c["type"]]
            mediana = mediane.get(c["type"], 0.0)
            taglia = min(max(energia(c) / mediana, FORBICE_BONUS[0]), FORBICE_BONUS[1]) if mediana > 0 else 1.0
            bonus = _limita(min(primo * taglia * RIALZO_BONUS ** self._rifiuti.get(cid, 0), massimo_bonus),
                            numero(limiti.get("bonus_max_eur")))
            if len(scelte) >= massimo:
                break
            if bonus <= 0 or spesa + bonus > netto * QUOTA_CASSA_OFFERTE:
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
            mancante -= produzione
            self._proposti[cid] = bonus
            spesa += bonus
            self._offerti[cid] = turno
            scelte.append({"candidate_id": cid, "bonus_eur": bonus})
        return scelte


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
    profilatore = profili.da_ambiente()
    log.info("profili con Gemini: %s", profilatore.modello if profilatore else "spenti")
    client = collega(Agente(profilatore), args.url, args.token, registro,
                     transport=os.environ.get("ARENA_TRANSPORT", "ws"),
                     verify_tls=os.environ.get("ARENA_VERIFY_TLS", "1") != "0")
    log.info("arena %s | registro in %s", args.url, registro.testo)
    try:
        # resta collegato fra una manche e l'altra: si ferma solo con Ctrl+C
        client.run(client.decide, stop_on_match_end=False)
    except KeyboardInterrupt:
        log.info("interrotto a mano")
    finally:
        registro.riepilogo(client.stats)


def collega(agente: Agente, url: str, token: str, registro: Registratore | None = None, **opzioni) -> Client:
    """Client pronto da avviare: ``client.run(client.decide)``. Usato anche dal simulatore."""

    def decide(obs: dict) -> dict:
        inizio = time.perf_counter()
        decisione = agente.decide(obs)
        if agente.profilatore:
            try:  # la contabilità dei token non deve mai costare un turno
                ingresso, uscita, chiamate = agente.profilatore.consumo()
                if chiamate:
                    client.add_usage(ingresso, uscita, chiamate, agente.profilatore.modello)
                    voce = {"tick": _dict(obs).get("tick"), "input_tokens": ingresso, "output_tokens": uscita,
                            "calls": chiamate, "model": agente.profilatore.modello}
                    log.info("token dichiarati | ingresso %d uscita %d chiamate %d", ingresso, uscita, chiamate)
                    if registro:
                        registro.scrivi("token", voce, ">>> TOKEN dichiarati con la prossima decisione")
            except Exception as e:  # noqa: BLE001
                log.warning("token non dichiarati: %r", e)
        if registro:
            registro.decisione(_dict(obs).get("tick"), decisione, (time.perf_counter() - inizio) * 1000)
        return decisione

    def esito(ack: dict) -> None:
        if ack.get("accepted"):
            agente.respinta = False
        elif not ack.get("late"):  # un ritardo di rete non dice che la decisione fosse sbagliata
            agente.rifiutata()
        if registro:
            registro.ack(ack)

    manche = None

    def evento(msg: dict) -> None:
        nonlocal manche
        if msg.get("type") in ("match_start", "tick") and msg.get("match_id") != manche:
            # l'SDK azzera i turni confermati solo con match_start: se si perde, scarterebbe la manche nuova
            manche = msg.get("match_id")
            client._acked.clear()
            agente.nuova_manche({})
        if msg.get("type") == "match_start":
            agente.nuova_manche(_dict(msg.get("limits")))
        if registro:
            registro.messaggio(msg)

    client = Client(url, token, on_event=evento, **opzioni)
    client.on_ack = esito
    client.decide = decide
    return client


if __name__ == "__main__":
    main()

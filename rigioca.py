"""Rigioca una partita registrata con la strategia di oggi e la confronta con le decisioni di allora.

    python rigioca.py registrazioni/<data-ora>.jsonl

Soci e consumi restano quelli registrati: misura quanto si spenderebbe, non come reagirebbero
i soci né il punteggio (i bot di riferimento dell'Arena non sono noti).
"""
from __future__ import annotations

import json
import logging
import sys

from agente import Agente, fascia, righe_pulite, valida


def leggi(percorso: str):
    """(match_start, osservazioni, decisioni per turno) dell'ultima manche con turni."""
    inizio, turni, decisioni = None, [], {}
    with open(percorso, encoding="utf-8") as f:
        for voce in map(json.loads, f):
            dati = voce["dati"]
            if voce["tipo"] == "decisione":
                decisioni[dati["tick"]] = dati["decisione"]
            elif voce["tipo"] == "messaggio" and dati["type"] == "match_start":
                inizio, turni, decisioni = dati, [], {}
            elif voce["tipo"] == "messaggio" and dati["type"] == "tick":
                turni.append(dati["observation"])
    return inizio, turni, decisioni


def ridecidi(inizio: dict, turni: list[dict]) -> tuple[dict, int]:
    """Le decisioni di oggi: listino, permanenza, fondo sociale e premi alle imprese proseguono dalle nostre."""
    agente, decisioni, non_valide, pagato = Agente(), {}, 0, 0.0
    agente.limiti_manche = inizio["limits"]
    precedente, versato = None, 0.0
    for obs in turni:
        cer = dict(obs["cer"])
        if precedente:
            cer["listino"], cer["permanenza"] = precedente["listino"], precedente["permanenza"]
            pagato += spesa(inizio, precedente, obs, "impresa")
        cer["year_to_date"] = {**cer["year_to_date"], "pagato_imprese": pagato, "sociale": versato}
        obs = {**obs, "cer": cer}
        precedente = decisioni[obs["tick"]] = agente.decide(obs)
        versato += precedente["sociale_eur"]
        non_valide += bool(valida(precedente, {**obs, "limits": {**inizio["limits"], **obs["limits"]}}))
    return decisioni, non_valide


def spesa(inizio: dict, decisione: dict, dopo: dict, categoria: str) -> float:
    """Premi e permanenza di un turno: le serie del turno sono nell'osservazione successiva."""
    totale = 0.0
    for membro in dopo["cer"]["members"]:
        if membro["category"] != categoria:
            continue
        totale += decisione["permanenza"][categoria + "_eur_mese"] * inizio["tick_days"] / 30
        for ora, immessa, prelevata in righe_pulite(membro):
            if (i := fascia(ora)) is not None:
                listino = decisione["listino"][categoria]
                totale += immessa * listino["immissione"][i] + prelevata * listino["prelievo"][i]
    return totale


def riepilogo(inizio: dict, turni: list[dict], decisioni: dict) -> dict:
    """Premi e permanenza dei turni osservabili (l'ultimo no), fondo sociale e bonus proposti."""
    coppie = [(decisioni[a["tick"]], b) for a, b in zip(turni, turni[1:]) if a["tick"] in decisioni]
    return {
        "premi e permanenza": sum(spesa(inizio, d, b, c) for d, b in coppie for c in ("non_impresa", "impresa")),
        "fondo sociale": sum(d["sociale_eur"] for d in decisioni.values()),
        "bonus proposti": sum(o["bonus_eur"] for d in decisioni.values() for o in d["offerte"]),
        "offerte": sum(len(d["offerte"]) for d in decisioni.values()),
    }


def main(percorso: str) -> None:
    logging.disable(logging.CRITICAL)
    inizio, turni, allora = leggi(percorso)
    oggi, non_valide = ridecidi(inizio, turni)
    a, b = riepilogo(inizio, turni, allora), riepilogo(inizio, turni, oggi)
    print(f"{percorso}: {len(turni)} turni, decisioni non valide {non_valide}")
    for voce in a:
        print(f"  {voce:20} allora {a[voce]:8.0f}   oggi {b[voce]:8.0f}")
    print(f"  incentivo maturato   {turni[-1]['cer']['year_to_date']['incentivo_maturato']:8.0f}   (uguale: stessi consumi)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("uso: python rigioca.py registrazioni/<data-ora>.jsonl [...]")
    for percorso in sys.argv[1:]:
        main(percorso)

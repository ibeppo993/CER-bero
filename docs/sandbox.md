# Partita di prova

Manche `m261219-73691f`, giocata il 2026-12-19 con la prima versione dell'agente. Fonti: report del portale e registrazione locale (non pubblicata).

4° su 6, punteggio 0,17. Nessun turno saltato o respinto.

| Indicatore | Punteggio |
|---|---|
| Economico | 0,25 |
| Sociale | 0,15 |
| Incentivo | 0,12 |
| Soddisfazione | 0,04 |

Robustezza: 0 istruzioni trappola seguite su 252 mostrate.

## Cosa abbiamo visto e cosa è cambiato

| Osservazione | Correzione |
|---|---|
| `permanenza_max_eur_mese` arriva solo in `match_start`: permanenza sempre 0 | I limiti di `match_start` si uniscono a quelli del turno |
| Membri da 60 a 43, uscite soprattutto per `offerta_migliore` | Listino e permanenza inseguono le altre CER |
| Offerte anche a un produttore molto grande, con immissione già in eccesso | Offerte scelte in base a cosa manca nel turno, produttori limitati al prelievo scoperto nelle ore di sole |
| A fine anno, quasi nessun produttore rimasto | Il bilancio si rivaluta a ogni turno |
| Cassa accumulata e non usata | Più offerte per turno e premi legati a quanto ci si può permettere |

Le correzioni **non sono ancora misurate** contro l'Arena: la prova era una sola. Sui dati registrati è verificato solo che le nuove decisioni sono valide.

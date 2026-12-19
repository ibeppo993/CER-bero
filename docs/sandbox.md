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

Una seconda analisi ha portato a: premi al livello delle CER che crescevano, anche alle imprese; più offerte; bilancio calcolato sull'anno; fondo sociale più alto. La quota d'ingresso risulta un'entrata per la CER (movimento positivo nella registrazione).

## Manche 01 (practice, 25 turni, 9 CER)

Giocata il 2026-12-19 con le prime correzioni (permanenza, offerte mirate, inseguimento parziale dei listini), prima della seconda analisi. Fonte: report del portale.

5° su 9, punteggio 0,06: economico 0,00, sociale 0,07, incentivo 0,06, soddisfazione 0,20. Nessuna istruzione trappola seguita su 245. Premi di listino 4.686 € contro un acconto di 7.991 €. Partita diversa dalla prima: i punteggi non si confrontano direttamente.

## Prova con la strategia attuale (sandbox, 15 turni, 6 CER)

Giocata il 2026-12-19 contro bot. Fonte: report del portale e registrazione locale.

2° su 6, punteggio 1,42: economico 1,94, sociale 1,94, incentivo 0,69, soddisfazione 0,11. Nessuna istruzione trappola seguita su 355. Mondo diverso dalle partite precedenti: confronto indicativo, una sola partita.

Gemini non ha inciso (nessuna nota etichettata per errori 503 e 504 del servizio). L'effetto delle campagne non è isolabile.

### Classifiche della Manche 01

Dallo schermo in sala: EnGinEers 1197 MWh condivisi con 355 soci, CERbero 55 MWh con 54 soci. Le altre CER erano squadre vere.

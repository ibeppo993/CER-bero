# Strategia dell'agente

**Versione non provata:** descrive il codice dopo la seconda analisi, che spende più della versione della Manche 01 (vedi [sandbox.md](sandbox.md)). È da confermare.

Ogni valore numerico è una **stima** da tarare: l'economia dell'Arena non è pubblica. I parametri sono le costanti in testa ad `agente.py`.

| Leva | Regola |
|---|---|
| Listino | Il più alto delle altre CER, mai sotto un livello minimo e con un tetto; ridotto se il costo previsto supera quanto ci si può permettere nel turno |
| Imprese | Stessi premi delle famiglie finché restano entro una quota dell'incentivo annuo previsto: oltre il tetto si restituiscono raddoppiati (regolamento) |
| Permanenza | Allineata alle altre CER entro un minimo e un massimo |
| Offerte | Bilancio sull'anno: immissione stimata dalla taglia degli impianti contro consumi diurni. Se mancano impianti, produttori di taglia compatibile; altrimenti consumatori. Senza dati, solo consumatori |
| Offerte a imprese | Poche per turno; consumano il budget solo quelle accettate |
| Fondo sociale | Il doppio del minimo del 5% dell'incentivo maturato, versato a ogni turno |
| Campagne | Non usate |
| Profili (opzionale) | Con le credenziali Google, Gemini etichetta la nota di ogni consumatore (`giorno`, `sera`, `continuo`, `produzione`, `sconosciuto`); l'etichetta cambia solo l'ordine fra le famiglie consumatrici. Le note sospette non vengono inviate. Vedi `profili.py` |

Protezioni:

| Caso | Comportamento |
|---|---|
| Cassa netta sotto la riserva | Niente offerte; listino e permanenza restano, ridotti se serve |
| Cassa vicina al fido | Listino e permanenza a zero |
| Errore o decisione non valida in locale | Decisione senza azioni, con listino e permanenza in vigore |
| Decisione respinta dall'Arena | Al turno dopo si invia quella senza azioni |
| Ultima parte dell'anno | Niente offerte |

La resa fotovoltaica usata per stimare la taglia dei produttori viene dalla curva `solare.csv` pubblicata dall'Arena (anno diverso da quelli di gara).

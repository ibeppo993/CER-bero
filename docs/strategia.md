# Strategia dell'agente

**Provata in una sola sandbox contro bot** (vedi [sandbox.md](sandbox.md)); le modifiche nate dall'analisi della Manche 01 non sono isolabili una per una.

Ogni valore numerico è una **stima** da tarare: l'economia dell'Arena non è pubblica. Intervalli e quote sono le costanti in testa ad `agente.py`.

**Promesse** (listino e permanenza): si parte dal minimo dell'intervallo, si sale a gradini e non si scende. Il livello di partenza è quello in vigore, quindi vale anche dopo un riavvio. **Mosse singole** (bonus, offerte, fondo sociale): variano liberamente a ogni turno.

| Leva | Regola |
|---|---|
| Listino | Per fascia: sale l'immissione dove manca energia, il prelievo dove avanza. Uguale per famiglie e imprese; non insegue le altre CER |
| Permanenza | Sale se nel turno precedente sono usciti più soci di quanti ne siano entrati |
| Freno ai rialzi | Nessun rialzo se premi, permanenza e bonus della manche supererebbero la quota dell'incentivo **già maturato**, o se la cassa è sotto la riserva. I minimi si pagano comunque |
| Incentivo previsto (per il tetto imprese) | Il più basso fra la media per turno e la proiezione con il sole di ogni mese (curva di addestramento) |
| Previsione del sole | L'immissione del turno appena chiuso si riporta al sole previsto per il turno che inizia (`indice_solare`, maltempo compreso) prima di decidere se manca |
| Imprese | Oltre metà del tetto, premi ridotti a gradi per arrivare a fine anno entro una parte prudente; una volta ridotti non risalgono. Oltre il tetto si restituiscono raddoppiati (regolamento) |
| Offerte | Bilancio sull'anno: immissione stimata dalla taglia degli impianti contro consumi diurni. Se mancano impianti, produttori di taglia compatibile; altrimenti consumatori. I più grandi prima, con un peso in più a chi non è in nessuna CER. Nessuna offerta alle piccole industrie di altre CER |
| Bonus | Per tipo di candidato, proporzionato alla sua energia rispetto ai simili; cresce dopo ogni rifiuto fino a un massimo |
| Fondo sociale | Quota dell'incentivo maturato sopra il minimo del 5%, versata a ogni turno; più bassa con la cassa sotto la riserva |
| Campagne | Nei turni con una festività italiana (Pasqua compresa), una per ogni tipo di utente; più festività nel turno, più contatti. Tetto di spesa per manche calcolato come contatti × puntata (costo vero non documentato); niente con poca cassa; spente se l'Arena respinge la decisione che le conteneva. Il regolamento non dice che le festività contino |
| Profili (opzionale) | Con le credenziali Google, Gemini etichetta la nota di ogni famiglia consumatrice; l'etichetta cambia solo l'ordine fra le famiglie. Le note sospette non vengono inviate. Vedi `profili.py` |

Protezioni:

| Caso | Comportamento |
|---|---|
| Cassa netta sotto la riserva | Niente offerte né rialzi; listino e permanenza restano |
| Cassa vicina al fido | Listino e permanenza a zero |
| Errore o decisione non valida in locale | Decisione senza azioni, con listino e permanenza in vigore |
| Decisione respinta dall'Arena | Al turno dopo si invia quella senza azioni |
| Ultima parte dell'anno | Niente offerte |

La resa fotovoltaica usata per stimare la taglia dei produttori viene dalla curva `solare.csv` pubblicata dall'Arena (anno diverso da quelli di gara).

# Strategia dell'agente

**Versione non provata in gioco:** nata dall'analisi della Manche 01 (vedi [sandbox.md](sandbox.md)).

Ogni valore numerico è una **stima** da tarare: l'economia dell'Arena non è pubblica. Intervalli e quote sono le costanti in testa ad `agente.py`.

**Promesse** (permanenza): si parte dal minimo dell'intervallo, si sale a gradini e non si scende. **Listino**: parte dal minimo, sale su deficit e cala di un gradino su surplus opposto, ma la somma complessiva non scende oltre il 15% in un turno (protezione fiducia). Il livello di partenza è quello in vigore, quindi vale anche dopo un riavvio. **Mosse singole** (bonus, offerte, fondo sociale): variano liberamente a ogni turno.

| Leva | Regola |
|---|---|
| Listino | Per fascia: sale l'immissione dove manca energia (anche da 0 kWh), sale il prelievo dove avanza; discesa graduale di 1 gradino sul lato in surplus con soglia di tutela sul totale. Fasce notturne `0-8` a zero. Non insegue le altre CER |
| Permanenza | Sale se nel turno precedente sono usciti più soci di quanti ne siano entrati; non scende |
| Freno ai rialzi | Nessun rialzo se premi, permanenza e bonus della manche supererebbero la quota dell'incentivo maturato/atteso, o se la cassa è sotto la riserva |
| Incentivo previsto (per il tetto imprese) | Il più basso fra la media per turno e la proiezione con il sole di ogni mese (curva di addestramento) |
| Imprese | Listino scalato in modo continuo tra `25%` e `72%` del listino famiglie per restare entro `QUOTA_IMPRESE * annuo`; permanenza azzerata solo se lo spazio sul tetto non basta nemmeno per la quota fissa |
| Offerte | Bilancio sull'anno: immissione stimata dalla taglia degli impianti contro consumi diurni. Se mancano impianti, produttori di taglia compatibile (scontati per il tasso di accettazione atteso, così un solo produttore grande non blocca il turno); altrimenti consumatori, con lieve priorità a candidati liberi (`cer_attuale: null`) e con batteria |
| Bonus | Per tipo di candidato, cresce dopo ogni rifiuto fino a un massimo |
| Fondo sociale | Dinamico: dal `10%` al `20%` dell'incentivo maturato al crescere della cassa netta sopra `2.500 €`, versato a ogni turno |
| Campagne | Mirate per fase dell'anno e bilancio energetico (solo consumatori in surplus solare, prosumer/produttori se manca produzione; imprese solo se pagate), stop oltre l'85% dell'anno o sotto `1.500 €`, budget al `12%` sopra la riserva e puntata autoregolata su `last_tick.campagne` |
| Profili (opzionale) | Su **Google AI Studio** (`vertexai=False`) tramite Google ADK (`Agent` + `InMemoryRunner`): `gemini-decision-2` primario (0 token in uscita + filtro semantico anti-injection) con ripiego automatico e circuit breaker su `gemini-3.5-flash-lite` (`thinking_level="MINIMAL"`). Riordina i candidati solo *dentro* ciascun tipo di consumatore, senza cambiare spesa. Vedi `profili.py` |
| Stratega (opzionale) | Su **Google AI Studio** (`vertexai=False`) tramite Google ADK (`Agent` + `output_schema`) su soli KPI numerici (zero stringhe libere dell'Arena): `gemini-helium` primario (`thinking_level="LOW"`) con ripiego automatico e circuit breaker su `gemini-3.5-flash`. Aggiorna ogni 3 turni poche quote dentro intervalli rigidi. Vedi `stratega.py` |

Protezioni:

| Caso | Comportamento |
|---|---|
| Cassa netta sotto la riserva | Niente offerte né rialzi; listino e permanenza restano |
| Cassa vicina al fido | Listino e permanenza a zero |
| Errore o decisione non valida in locale | Decisione senza azioni, con listino e permanenza in vigore |
| Decisione respinta dall'Arena | Al turno dopo si invia quella senza azioni |
| Ultima parte dell'anno | Niente offerte |

La resa fotovoltaica usata per stimare la taglia dei produttori viene dalla curva `solare.csv` pubblicata dall'Arena (anno diverso da quelli di gara).

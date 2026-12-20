# Registro delle decisioni

| Data | Decisione | Motivo | Stato |
|---|---|---|---|
| 2026-12-19 | Spese decise da codice deterministico | Tempi prevedibili; il testo libero contiene istruzioni trappola | attiva |
| 2026-12-19 | SDK degli organizzatori invariato, esteso per sottoclasse | Il regolamento chiede di non modificarlo | attiva |
| 2026-12-19 | Registrazioni fuori da Git | Contengono i dati della manche | attiva |
| 2026-12-19 | Gemini solo per classificare le note, fuori dalla scadenza del turno | Unico testo utile nella prova; uscita chiusa, riordina solo le famiglie e non cambia la spesa | attiva |
| 2026-12-19 | Listino a zero per le imprese | Il tetto non è noto e lo sforamento costa il doppio | superata |
| 2026-12-19 | Premi e permanenza al livello delle CER che crescevano, imprese comprese entro una quota | Analisi della prova: abbiamo giocato quasi come il bot passivo; effetto non misurato; spendeva troppo sui turni della Manche 01 | superata |
| 2026-12-19 | Listino e permanenza a intervallo, solo verso l'alto; spesa in quota dell'incentivo previsto; imprese pagate | Manche 01: i tagli coincidono con cali di fiducia, i limiti cambiano da manche a manche, le imprese portano l'energia condivisa | attiva |
| 2026-12-19 | Minimi più bassi, fondo sociale più alto, priorità ai candidati liberi | Spesa sull'incentivo troppo alta nel rigioco; le offerte rifiutate in Manche 01 da chi era in un'altra CER andavano quasi tutte a piccole industrie: per gli altri tipi il vantaggio dei liberi non è dimostrato | attiva |
| 2026-12-19 | Campagne piccole con tetto fisso, senza partita di prova | Non c'è tempo per provarle: il caso peggiore è limitato dal tetto | superata |
| 2026-12-19 | Campagne a ogni festività, verso tutti i tipi | Scelta del team; il caso peggiore è limitato dal tetto | attiva |
| 2026-12-19 | L'agente resta collegato fra le manche | L'SDK di default si spegne a fine manche | attiva |
| 2026-12-19 | Gemini non decide in partita | Senza un modello delle reazioni dei soci non si può dimostrare che faccia meglio del codice | attiva |
| 2026-12-19 | Listino ribilanciato per fascia (con guardia -15% sul totale); permanenza non decrescente; imprese scalate in continuo | Dai log: i tagli di permanenza fanno perdere `-0.10` di fiducia, mentre i ribilanciamenti stagionali del listino la preservano ed evitano sprechi | attiva |
| 2026-12-19 | Fondo sociale dinamico (9%–18%) e priorità a candidati liberi/con batteria | Il sociale pesa il 25% e aumenta la reputazione verso i candidati liberi | attiva |
| 2026-12-20 | Tutte le chiamate AI (`profili.py`, `stratega.py`, `redteam.py`) orchestrate tramite Google ADK (`Agent` + `InMemoryRunner`) | Uniformità con l'architettura richiesta dall'hackathon e riuso event loop/runner per thread; `gemini-decision-2` (ripiego `gemini-3.5-flash-lite` Vertex) per le note, `gemini-3.5-flash` su Vertex AI (ripiego `gemini-3.5-flash-lite` Vertex) per `stratega.py` e `redteam.py` | superata |
| 2026-12-20 | Migrazione integrale a **solo Vertex AI** (Express Mode o Standard `global`) con circuit breaker sul ripiego | Eliminare gli errori `429` del Free Tier di AI Studio: `profili.py` usa `gemini-3.5-flash-lite` (ripiego `gemini-3.5-flash`), `stratega.py` e `redteam.py` usano `gemini-3.5-flash` (ripiego `gemini-3.5-flash-lite`) | superata |
| 2026-12-20 | Passaggio integrale a **Google AI Studio** (`vertexai=False`) tramite Google ADK (`Agent` + `InMemoryRunner`) | Vertex AI non funzionava; la nuova chiave AI Studio (`CER-bero`, `projects/1051394761121`) supporta `gemini-decision-2` (ripiego `gemini-3.5-flash-lite`, `thinking_level="MINIMAL"`) in `profili.py` e `gemini-helium` (ripiego `gemini-3.5-flash`, `thinking_level="LOW"` in `stratega.py`) in `stratega.py` e `redteam.py`, mantenendo il circuit breaker | attiva |

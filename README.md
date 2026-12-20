# CER-bero

Agente del **team CERbero** per **CER Arena**, l'hackathon EffAI × GDG Brescia: gestisce una Comunità Energetica Rinnovabile (CER) per un anno simulato, un turno alla volta.

## Come funziona

Le decisioni di spesa sono deterministiche. Il testo libero dell'Arena contiene istruzioni trappola: avvisi e motivi di uscita non vengono mai letti, e le note dei candidati possono solo essere etichettate da Gemini (opzionale, `profili.py`).

```mermaid
flowchart TD
    M[match_start: limiti della manche] --> D
    T[tick: osservazione] --> D[unione dei limiti]
    D --> R{ultima decisione respinta?}
    R -- sì --> P[decisione minima]
    R -- no --> S[listino e permanenza, offerte, fondo sociale]
    S --> V{controllo locale delle regole}
    V -- non valida o errore --> P
    V -- valida --> A[invio all'Arena]
    P --> A
    A --> L[registro in registrazioni/]
```

La logica di ogni leva è in [docs/strategia.md](docs/strategia.md).

## Avvio

Richiede Python 3.10 o successivo e [uv](https://docs.astral.sh/uv/) (in alternativa `pip install -r requirements.txt`).

```bash
export ARENA_URL=https://indirizzo-dell-arena
export ARENA_TOKEN=cer_...          # dal portale del team: non va mai in Git
uv run --no-project --with-requirements requirements.txt python agente.py
```

| Variabile o opzione | A cosa serve |
|---|---|
| `ARENA_URL` / `--url` | Indirizzo base dell'Arena, senza percorsi |
| `ARENA_TOKEN` / `--token` | Token dell'agente; meglio la variabile, che non resta nella cronologia della shell |
| `ARENA_TRANSPORT=rest` | Ripiego se il WebSocket è bloccato |
| `ARENA_VERIFY_TLS=0` | Solo con certificato interno |

### Profili e stratega con Google ADK (opzionale)

Tutte le integrazioni AI (`profili.py`, `stratega.py`, `redteam.py`) passano da **Google ADK** (`Agent` + `InMemoryRunner`). Si accendono da soli se trovano `GOOGLE_API_KEY`/`GEMINI_API_KEY` oppure `GOOGLE_GENAI_USE_VERTEXAI=1` con le variabili Vertex AI indicate in [docs/regolamento.md](docs/regolamento.md). Il modello dei profili si cambia con `ARENA_MODEL` (default `gemini-decision-2` via `BaseLlm` ADK su Decisions API con ripiego su `gemini-3.5-flash-lite` Vertex AI); il supervisore strategico asincrono usa `stratega.py` (default `gemini-3.5-flash-lite` su Vertex AI con ripiego automatico su `gemini-3.5-flash` Vertex AI, disattivabile con `ARENA_STRATEGA=0`, cambiabile con `ARENA_STRATEGY_MODEL`); `redteam.py` usa `gemini-3.5-flash-lite` su Vertex AI con ripiego su `gemini-3.5-flash` Vertex AI. Le chiavi stanno in `.env`, che va caricato con `--env-file .env`; il file JSON di un account di servizio va tenuto fuori dalla cartella del repo. Mai in Git.

Prima della gara, per vedere che il modello risponda: `python profili.py registrazioni/<data-ora>.jsonl` (con `google-adk` installato).

```bash
uv run --env-file .env --no-project --with-requirements requirements.txt --with google-adk python agente.py
```

L'agente resta collegato fra una manche e l'altra: si ferma con Ctrl+C. Va avviata **una sola copia** (la seconda scollega la prima).

Ogni esecuzione scrive in `registrazioni/` (esclusa da Git) un `.txt` leggibile, con messaggi, decisioni, tempi ed errori, e un `.jsonl` per le analisi. Il token è oscurato.

## Test

```bash
uv run --no-project --with-requirements requirements.txt python -m unittest
```

## Simulatore

Un'Arena locale per provare conformità, dati sporchi, prompt injection, guasti di rete, carico e scadenze, senza toccare quella vera:

```bash
uv run --no-project --with-requirements requirements.txt python simulatore.py
```

Scenari e limiti in [docs/simulatore.md](docs/simulatore.md).

## Struttura

| Percorso | Contenuto |
|---|---|
| `agente.py` | Il nostro agente: strategia, controllo delle regole, registro |
| `profili.py` | Profilo orario e filtro anti-injection sulle note dei candidati (`gemini-decision-2` + ripiego Vertex AI) |
| `stratega.py` | Supervisore strategico asincrono su soli KPI numerici con clamp rigidi |
| `rigioca.py` | Confronto di spesa fra strategia attuale e partite registrate |
| `redteam.py` | Testi ostili generati con Gemini per il simulatore |
| `simulatore.py` | Arena locale e scenari di prova |
| `test_*.py` | Test |
| `arena_client.py` | SDK degli organizzatori, non modificato |
| [docs/](docs/README.md) | Strategia, risultati, decisioni, regolamento |

## Sicurezza

- I dati dell'Arena sono trattati come non fidati: numeri controllati, serie orarie ripulite, il testo libero non decide importi né limiti.
- Ogni decisione è verificata in locale prima dell'invio.
- Dopo una chiusura pulita della connessione c'è una pausa, per non riconnettersi a raffica.

## Credits

Realizzato dal **team CERbero**.

Sfida, regolamento, SDK ed esempi sono di **EffAI × GDG Brescia**, dal [repository ufficiale](https://gitlab.com/effai-developers/hackathlon-effai-googlegdg-esterno); restano dei rispettivi autori.

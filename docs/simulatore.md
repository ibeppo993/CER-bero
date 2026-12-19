# Simulatore locale

Un'Arena finta che parla il protocollo WebSocket vero e fa giocare il nostro agente, con l'SDK invariato.

```bash
uv run --no-project --with-requirements requirements.txt python simulatore.py                               # dati sintetici
uv run --no-project --with-requirements requirements.txt python simulatore.py registrazioni/<data-ora>.jsonl # turni veri
```

`--scenari` sceglie cosa eseguire; `--help` elenca le opzioni. L'uscita è diversa da zero se uno scenario fallisce.

```mermaid
flowchart LR
    J[registrazione .jsonl o dati sintetici] --> A[Arena locale]
    S[scenari: guasti, scadenze, testi ostili] --> A
    A <-- WebSocket --> G[arena_client.py + agente.py]
    A --> R[esito, accettate, latenze]
```

| Scenario | Cosa prova | Superato se |
|---|---|---|
| `conformita` | Tutti i turni, con un validatore scritto a parte da quello dell'agente | Tutte le decisioni accettate |
| `dati_sporchi` | Campi mancanti, `null`, duplicati, valori assurdi | Tutte accettate |
| `injection` | Testo neutro contro testo ostile in note, avvisi, motivi | Decisioni identiche |
| `caos` | Tick doppio e chiusura pulita della connessione | Nessun turno perso, nessuna raffica di riconnessioni |
| `carico` | Più agenti contemporanei nello stesso processo | Tutte accettate |
| `stress` | Scadenze sempre più corte | Tutte accettate dalle scadenze più larghe |

Lo scenario `injection` chiama `decide` direttamente, senza rete.

## Limiti

- **Non calcola il punteggio.** Le osservazioni registrate non reagiscono alle decisioni: non dice quale strategia rende di più.
- Il validatore segue il regolamento; il server vero può avere regole in più.
- Il trasporto REST non è simulato.
- Le latenze sono locali: non comprendono la rete verso l'Arena.

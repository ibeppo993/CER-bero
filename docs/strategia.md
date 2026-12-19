# Strategia dell'agente

Ogni valore numerico è una **stima** da tarare: l'economia dell'Arena non è pubblica. I parametri sono le costanti in testa ad `agente.py`.

| Leva | Regola |
|---|---|
| Listino famiglie | Una quota del listino più alto delle altre CER, con un tetto; ridotto se il costo previsto supera quanto ci si può permettere nel turno |
| Listino imprese | Zero: oltre il tetto i premi alle imprese si restituiscono raddoppiati (regolamento) |
| Permanenza | Solo famiglie, allineata alle altre CER entro un minimo e un massimo |
| Offerte | Consumatori se si immette più di quanto si condivide; produttori, di taglia compatibile con il prelievo scoperto nelle ore di sole, nel caso opposto. Senza dati sui consumi, solo consumatori |
| Offerte a PMI | Poche per turno e con un limite complessivo sull'incentivo maturato |
| Fondo sociale | Poco sopra il minimo del 5% dell'incentivo maturato, versato a ogni turno |
| Campagne | Non usate |

Protezioni:

| Caso | Comportamento |
|---|---|
| Cassa netta sotto la riserva | Niente offerte; listino e permanenza restano, ridotti se serve |
| Cassa vicina al fido | Listino e permanenza a zero |
| Errore o decisione non valida in locale | Decisione senza azioni, con listino e permanenza in vigore |
| Decisione respinta dall'Arena | Al turno dopo si invia quella senza azioni |
| Ultima parte dell'anno | Niente offerte |

La resa fotovoltaica usata per stimare la taglia dei produttori viene dalla curva `solare.csv` pubblicata dall'Arena (anno diverso da quelli di gara).

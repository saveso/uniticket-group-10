# Estensione per Chrome (prototipo)

Porta l'assistente nell'**uniTicket originale**, senza installare niente sul server: mostra la chat nella pagina, trova la
richiesta adatta, legge il modulo aperto e lo compila con quello che scrive l'utente. Non è un prodotto ufficiale e **non invia mai la richiesta**: lo
fa l'utente.

## Provarla

Serve l'immagine `uniticket-uniticket` dello stack (`docker compose build`) e il `.env` della cartella principale.

```bash
docker compose --env-file .env -f extension/dev/docker-compose.yml up -d --build
(cd widget && npm ci) && cd extension && npm ci && npm run build
```

1. In Chrome apri `chrome://extensions`, accendi **Modalità sviluppatore**, premi **Carica estensione non pacchettizzata**
   e scegli `extension/dist`.
2. Apri `http://localhost:8100`, entra con un utente di prova e scrivi nella chat cosa ti serve.

Per cercare i moduli serve Ollama sul PC con `snowflake-arctic-embed2`, come per lo stack (`EMBED_BASE_URL` per un altro
indirizzo).

Per spegnere: `docker compose -f extension/dev/docker-compose.yml down` (con `-v` cancella anche i dati di prova).

Gli indirizzi dell'agente e dei siti stanno in `config.json`; dopo una modifica rifai la build.

### Sul sito vero

`npm run build:unical` legge `config.unical.json` e fa `extension/dist-unical`, che parte solo su `https://ticket.unical.it`.
L'agente resta quello sul PC, quindi l'ambiente di prova va acceso. Le due estensioni possono stare insieme in Chrome.

Lì nome, cognome, email e messaggi sono quelli veri e arrivano al modello scelto nel `.env`; una richiesta inviata arriva
all'ufficio.

## Come funziona

| File | Cosa fa |
|---|---|
| `src/content.ts` | parte in ogni pagina di uniTicket, se l'utente è entrato, e mostra il widget |
| `src/schema.ts` | ricava i campi del modulo dall'HTML (etichetta, tipo, obbligo, opzioni, limiti, valore) |
| `src/page.ts` | trova il modulo aperto, mette i segni che il widget si aspetta, legge nome ed email da *Account* |
| `src/catalog.ts` | legge le richieste che l'utente può aprire dalle pagine *Nuova richiesta*, e le descrizioni dalle API |
| `src/server.ts` | risponde al widget al posto del nostro Django e aggiunge a ogni messaggio modulo, catalogo e utente |
| `src/agent.ts`, `src/background.ts` | portano i messaggi all'agente attraverso il service worker |
| `src/widget.ts` | l'unico punto che usa `../widget`: per staccare l'estensione dal repo si cambia solo questo |

Dal lato dell'agente c'è un ingresso a parte, `/extension/conversation`, **spento** se `EXTENSION_ENABLED` non è `1`. Usa
`app/client/page.py`, che risponde con il modulo e il catalogo mandati dalla pagina invece di chiamare uniTicket, e
`app/client/page_search.py`, che cerca nel catalogo con lo stesso modello di embedding di uniTicket.

Il catalogo costa una pagina per struttura (una cinquantina, più una trentina di chiamate alle API), quattro alla volta: si
legge quando l'utente apre la chat e resta nel browser per un giorno. Se le API sono spente ci sono solo i nomi, e mancano
le richieste aperte a tutti, che uniTicket non mette negli elenchi.

## Dati

- Il cookie di uniTicket e il token CSRF restano nel browser.
- All'agente, e quindi ai fornitori dei modelli, vanno i messaggi, il modulo aperto con i valori scritti, nome, cognome ed
  email. Il codice fiscale del profilo non si legge: se serve, l'assistente lo chiede.
- Nel browser restano il numero dell'ultima conversazione, per riprenderla entro 12 ore, e il catalogo. Sono legati a nome
  ed email: chi entra dopo con un altro utente non li vede.

## Limiti

- Non legge le richieste già inviate: l'assistente rimanda alla Dashboard.
- Documenti allegati alla chat e memoria dei dati non ci sono ancora: i loro pulsanti sono nascosti.
- Il controllo finale è fatto con i vincoli scritti nella pagina; uniTicket ricontrolla tutto all'invio.
- L'ingresso dell'agente non ha un accesso: prima di metterlo su un server ne serve uno.
- Se uniTicket cambia l'HTML dei moduli, `src/schema.ts` va aggiornato.

## Test

`npm test` prova la lettura della pagina e le risposte al widget; l'ingresso dell'agente è in `agent/tests/test_extension.py`.

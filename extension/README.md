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

Lì i dati sono quelli veri: vedi [Dati](#dati) per cosa arriva al modello scelto nel `.env`. Una richiesta inviata arriva
all'ufficio.

## Come funziona

| File | Cosa fa |
|---|---|
| `src/content.ts` | parte in ogni pagina di uniTicket, se l'utente è entrato, e mostra il widget |
| `src/schema.ts` | ricava i campi del modulo dall'HTML (etichetta, tipo, obbligo, opzioni, limiti, valore) |
| `src/page.ts` | trova il modulo aperto, mette i segni che il widget si aspetta, legge i dati dell'utente da *Account* |
| `src/catalog.ts` | legge le richieste che l'utente può aprire dalle pagine *Nuova richiesta*, e le descrizioni dalle API |
| `src/server.ts` | risponde al widget al posto del nostro Django e aggiunge a ogni messaggio modulo, catalogo e utente |
| `src/file.ts` | tiene da parte il file mandato in chat, perché uniTicket ricarica la pagina quando si apre un modulo |
| `src/memory.ts` | i dati che l'utente chiede di ricordare, con le regole di `uniticket/extensions/assistant/memory.py` |
| `src/tickets.ts` | legge le richieste già inviate dalle pagine dell'utente, senza cambiare niente |
| `src/questions.ts` | toglie dalla risposta dell'agente le domande alla pagina, a cui risponde `src/server.ts` |
| `src/agent.ts`, `src/background.ts` | portano i messaggi all'agente attraverso il service worker |
| `src/widget.ts` | l'unico punto che usa `../widget`: per staccare l'estensione dal repo si cambia solo questo |

Dal lato dell'agente c'è un ingresso a parte, `/extension/conversation`, **spento** se `EXTENSION_ENABLED` non è `1`. Usa
`app/client/page.py`, che risponde con il modulo e il catalogo mandati dalla pagina invece di chiamare uniTicket, e
`app/client/page_search.py`, che cerca nel catalogo con lo stesso modello di embedding di uniTicket.

I documenti allegati alla chat (PDF e foto, fino a 10 MB) li legge `/extension/document` con lo stesso codice del nostro
Django, `uniticket/extensions/assistant/document.py`: per questo l'immagine dell'agente ha un target a parte, `extension`,
con Tesseract. Una scansione può chiedere più di 30 secondi, e Chrome spegnerebbe il service worker: mentre legge, l'agente
manda degli spazi.

Le richieste già inviate si leggono solo quando servono: l'agente mette una domanda nella risposta che sta mandando
(`app/client/page_questions.py`), l'estensione legge le pagine con la sessione dell'utente e risponde a
`/extension/answer/<id>`. Per l'elenco sono due chiamate: quella della tabella in Dashboard e *Messaggi*. Per una richiesta è la
sua pagina, più quella dei messaggi **solo se sono già stati letti**: aprirla segna come lette le risposte dell'ufficio. L'API
di uniTicket non si usa: il dettaglio va in errore se ci sono messaggi, e `/api/ticket/close/<codice>/` chiude una richiesta anche
con una GET.

Il catalogo costa una pagina per struttura (una cinquantina, più una trentina di chiamate alle API), quattro alla volta: si
legge quando l'utente apre la chat e resta nel browser per un giorno. Se le API sono spente ci sono solo i nomi, e mancano
le richieste aperte a tutti, che uniTicket non mette negli elenchi.

## Dati

- Il cookie di uniTicket e il token CSRF restano nel browser.
- L'agente salva le conversazioni sul PC, nel volume `uniticket-estensione_agent-data`, con i dati veri dell'utente, e le cancella
  dopo 30 giorni senza uso (`CONVERSATION_DAYS`). `down -v` le cancella subito.
- All'agente vanno i messaggi, i documenti allegati, il modulo aperto con i valori scritti, e dalla pagina *Account* nome,
  cognome, email, matricola e codice fiscale, da cui si ricavano nascita e sesso: gli stessi dati che manda il nostro Django.
- Ai fornitori dei modelli vanno i messaggi, il testo dei documenti e il modulo, con dei segnaposto al posto dei dati
  dell'utente (`agent/app/privacy.py`) e di IBAN, codici fiscali, email, telefoni, numeri di documento e matricole di chiunque
  (`agent/app/recognize.py`). Salute, indirizzi e nomi di altre persone, se l'utente li scrive, vanno in chiaro. Il file non ci va mai: si legge nell'agente e si butta.
- Se l'utente chiede delle sue richieste, all'agente e al modello ne vanno oggetto, descrizione, stato e messaggi. Dalla pagina
  non si prendono nome, email e codice fiscale, né i nomi di chi ci lavora.
- I dati da ricordare si salvano solo nel browser, separati per persona, e solo dopo un sì; spegnere la memoria li cancella, e
  dopo un anno senza uso si cancellano da soli. All'agente vanno con ogni messaggio; al modello indirizzo, corso e gli altri
  dati che non dicono chi è l'utente vanno in chiaro, matricola, codice fiscale, data di nascita, cellulare ed email no.
- Il file dell'ultimo documento mandato resta nella memoria di Chrome finché il browser è aperto, per poterlo allegare al
  modulo: vale solo per quella persona e quella conversazione.
- Nel browser restano il numero dell'ultima conversazione, per riprenderla entro 30 giorni, e il catalogo. Sono legati a nome
  ed email: chi entra dopo con un altro utente non li vede.

## Limiti

- La matricola si riconosce dal nome della riga in *Account* ("matricola", "dipendente", "utente"…), che sceglie chi configura
  uniTicket: se è un altro, l'assistente la chiede.
- Una risposta dell'ufficio non ancora letta non si apre: l'assistente dice che c'è e dà il link.
- Le richieste inviate si leggono dall'HTML in italiano: se uniTicket lo cambia, `src/tickets.ts` va aggiornato.
- La memoria sta nel browser: su un altro computer non c'è, e chi usa lo stesso profilo di Chrome può leggerla dal disco.
- Un file oltre i 7 MB circa si legge, ma dopo un cambio di pagina non si può più allegare da soli: lo sceglie l'utente.
- Il controllo finale è fatto con i vincoli scritti nella pagina; uniTicket ricontrolla tutto all'invio.
- L'ingresso dell'agente non ha un accesso: prima di metterlo su un server ne serve uno.
- Se uniTicket cambia l'HTML dei moduli, `src/schema.ts` va aggiornato.

## Test

`npm test` prova la lettura della pagina e le risposte al widget; l'ingresso dell'agente è in `agent/tests/test_extension.py`.

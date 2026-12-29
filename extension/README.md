# Estensione per Chrome (prototipo)

Porta l'assistente nell'**uniTicket originale**, senza installare niente sul server: mostra la chat nella pagina, trova la
richiesta adatta, legge il modulo aperto e lo compila con quello che scrive l'utente. Non è un prodotto ufficiale e **non invia mai la richiesta**: lo
fa l'utente.

## Installarla

L'estensione da sola non basta: le risposte le prepara l'agente, che gira con Docker sul tuo PC. Le chiavi e i costi sono tuoi:
un messaggio costa circa 0,1-0,2 centesimi.

### Cosa serve

- Google Chrome, Git e Docker con Compose v2 (2.24 o più recente).
- [Ollama](https://ollama.com) acceso sul PC, con il modello che serve a cercare i moduli:

  ```bash
  ollama pull snowflake-arctic-embed2
  ```

  Su Linux c'è [un passo in più](../README.md#chiavi-e-ollama).

- Un file `.env` nella cartella principale della repo, con le **tue** chiavi. Git lo ignora: non condividerlo.

  ```bash
  LLM_API_KEY=...                        # https://openrouter.ai, il modello della chat
  JEV_API_KEY=...                        # TypeSafe, il modello che sceglie il modulo
  JEV_BASE_URL=https://api.typesafe.ai
  JEV_MODEL=jev-latest
  TAVILY_API_KEY=...                     # facoltativa: la ricerca sui siti dell'ateneo
  ```

  Le altre impostazioni sono nel [README principale](../README.md#configurazione). `OUTPUT_GUARD` qui è spento: acceso
  aggiunge una chiamata a Jev, a pagamento, per ogni risposta, che arriva tutta insieme e più tardi.

### Avvio

```bash
git clone https://github.com/saveso/uniticket-group-10
cd uniticket-group-10
docker compose -f docker-compose.extension.yml up -d --build
```

Il comando accende l'agente e costruisce l'estensione nella cartella `extension/dist`. Poi, **solo la prima volta**:

1. In Chrome apri `chrome://extensions` e accendi **Modalità sviluppatore**, in alto a destra.
2. Premi **Carica estensione non pacchettizzata** e scegli la cartella `extension/dist`.
3. Entra su https://ticket.unical.it: il bottone **Assistente** è in basso a destra.

Questo passo va fatto a mano: Chrome non lascia installare un'estensione da un comando. Resta installata anche dopo un riavvio,
ma la cartella non va spostata né cancellata.

Una richiesta inviata arriva davvero all'ufficio: per provare, compila il modulo e non premere invia.

| Per… | Comando |
|---|---|
| aggiornare | `git pull`, di nuovo il comando di avvio, poi ⟳ sull'estensione in `chrome://extensions` e ricarica la pagina |
| spegnere l'agente | `docker compose -f docker-compose.extension.yml down` |
| cancellare anche le conversazioni | lo stesso con `down -v` |

Se la chat si apre ma non risponde, l'agente è spento o manca una chiave:
`docker compose -f docker-compose.extension.yml logs agent`. Cosa vogliono dire i log è nel
[README principale](../README.md#chiavi-e-ollama).

### Copia di prova

Per sviluppare c'è anche l'uniTicket originale in locale, con dati finti. Serve l'immagine del progetto:

```bash
git submodule update --init --recursive && docker compose build uniticket
docker compose -f docker-compose.extension.yml --profile prova up -d --build
```

Risponde su http://localhost:8100, e l'estensione da caricare è `extension/dist-prova`. Le due estensioni possono stare insieme in
Chrome. Per spegnerla ci vuole ancora `--profile prova`.

Per costruire l'estensione senza Docker: `(cd widget && npm ci) && cd extension && npm ci && npm run build` (o
`npm run build:prova` per la copia di prova). Gli indirizzi dell'agente e dei siti stanno in `config.json` e `config.prova.json`.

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
manda degli spazi. Lo stesso nella chat, se il modello è lento: ogni 10 secondi di silenzio parte un commento, che il widget salta.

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
  (`agent/app/recognize.py`). Se un campo chiede l'email istituzionale, si dice se quella dell'utente lo è, non qual è. Salute, indirizzi e nomi di altre persone, se l'utente li scrive, vanno in chiaro. Il file non ci va mai: si legge nell'agente e si butta.
- Se l'utente chiede delle sue richieste, all'agente e al modello ne vanno oggetto, descrizione, stato e messaggi. Dalla pagina
  non si prendono nome, email e codice fiscale, né i nomi di chi ci lavora.
- I dati da ricordare si salvano solo nel browser, separati per persona, e solo dopo un sì; spegnere la memoria li cancella, e
  dopo un anno senza uso si cancellano da soli. All'agente vanno con ogni messaggio; al modello indirizzo, corso e gli altri
  dati che non dicono chi è l'utente vanno in chiaro, matricola, codice fiscale, data di nascita, cellulare ed email no.
- Il file dell'ultimo documento mandato resta nella memoria di Chrome finché il browser è aperto, per poterlo allegare al
  modulo: vale solo per quella persona e quella conversazione.
- Nel browser restano il numero dell'ultima conversazione, per riprenderla entro 30 giorni, e il catalogo. Sono legati a nome
  ed email: chi entra dopo con un altro utente non li vede. Se la pagina Account non dice chi è l'utente, la chat risponde ma non
  si salva niente, nemmeno la memoria.

## Limiti

- La matricola si riconosce dal nome della riga in *Account* ("matricola", "dipendente", "utente"…), che sceglie chi configura
  uniTicket: se è un altro, l'assistente la chiede.
- Una risposta dell'ufficio non ancora letta non si apre: l'assistente dice che c'è e dà il link.
- Le richieste inviate si leggono dall'HTML in italiano: se uniTicket lo cambia, `src/tickets.ts` va aggiornato.
- La memoria sta nel browser: su un altro computer non c'è, e chi usa lo stesso profilo di Chrome può leggerla dal disco.
- Un file oltre i 7 MB circa si legge, ma dopo un cambio di pagina non si può più allegare da soli: lo sceglie l'utente.
- In una tabella l'assistente scrive fino a 10 righe, aprendole con il pulsante della pagina. Non ne toglie: togliendone una,
  uniTicket svuota quelle sotto. Gli allegati nelle righe li aggiunge l'utente.
- Il controllo finale è fatto con i vincoli scritti nella pagina; uniTicket ricontrolla tutto all'invio.
- L'ingresso dell'agente non ha un accesso: prima di metterlo su un server ne serve uno.
- Se uniTicket cambia l'HTML dei moduli, `src/schema.ts` va aggiornato.

## Test

`npm test` prova la lettura della pagina e le risposte al widget; l'ingresso dell'agente è in `agent/tests/test_extension.py`.

# UniTicket assistant

L'assistente virtuale di [uniTicket](https://github.com/UniversitaDellaCalabria/uniTicket): trova la richiesta
giusta tra le tipologie dell'ateneo, compila il modulo insieme all'utente e può prendere i dati da un documento.

> [!WARNING]
> Questo progetto è stato in gran parte "vibecodato": la maggior parte del codice è stata scritta con un assistente di intelligenza artificiale. Prima di usarlo o di riprenderne dei pezzi, leggilo e provalo con attenzione.

Questo repository è un fork di
[Agile-Software-Development-2026-2027/uniticket-group-10](https://github.com/Agile-Software-Development-2026-2027/uniticket-group-10),
il repository del team, e va avanti per conto suo: le modifiche vanno direttamente su `main`, senza pull request, e
le regole di lavoro del team (revisioni, Jira, formato delle pull request) qui non valgono.

```mermaid
flowchart LR
    subgraph progetto["Progetto completo: localhost:8000"]
        W1["Widget della chat"] --> D["uniTicket con le nostre<br/>estensioni Django"]
        D <--> Q[("Qdrant:<br/>ricerca delle tipologie")]
    end
    subgraph estensione["Estensione per Chrome: ticket.unical.it"]
        W2["Lo stesso widget"] --> E["Estensione: legge e<br/>compila la pagina"]
    end
    D -->|"messaggio, modulo,<br/>dati dell'utente"| A["Agente<br/>(FastAPI e LangGraph)"]
    E -->|"messaggio, modulo e dati<br/>letti dalla pagina"| A
    A -->|"dati personali<br/>nascosti"| M["Modelli: chat<br/>(OpenRouter o Ollama) e Jev"]
```

Le risposte fanno la strada inversa: l'agente rimette i dati veri, e il widget mostra il testo e riempie i campi. La
richiesta la invia sempre l'utente.

## Cosa fa

- **Trova la richiesta giusta.** Cerca tra le tipologie di richiesta con una ricerca semantica, e Jev sceglie tra
  quelle trovate. Quando la domanda non basta, l'assistente chiede.
- **Compila il modulo.** Riempie i campi nella pagina mentre si parla, anche tutti in un solo messaggio, e controlla i
  valori con le regole del modulo.
- **Parte da un documento.** Chi ha già un modulo o una lettera ma non sa quale richiesta gli serve può allegarlo
  all'inizio della chat: l'assistente cerca la richiesta adatta e poi lo usa per compilarla.
- **Legge un documento.** Dal widget si può dare un PDF, una scansione (fino a 5 pagine) o una foto JPEG o PNG: le
  scansioni e le foto le legge Tesseract. L'assistente prende i dati che servono e chiede di controllarli.
- **Allega il documento.** Se il documento è il file che il modulo chiede, lo mette nel campo allegato. Se uniTicket
  rimanda indietro il modulo con degli errori, i file tornano nei loro campi.
- **Ricorda i dati dell'utente**, se l'utente lo chiede: cellulare, email personale, indirizzo, corso, dipartimento,
  carriera precedente, matricola, codice fiscale, data e luogo di nascita, struttura e qualifica, per compilare più in
  fretta i moduli dopo. È spenta finché l'utente non dice di sì; dalle impostazioni
  della chat (⚙) si vedono i dati ricordati, si cancellano uno per uno o tutti, e la si spegne.
- **Dice a che punto sono le richieste già inviate**: lo stato, le risposte dell'ufficio e, se sono chiuse, il motivo. Le
  legge soltanto: per rispondere all'ufficio o chiuderne una si va nella pagina della richiesta.
- **Riprende la conversazione** dopo aver ricaricato la pagina. Una conversazione non usata da 30 giorni si cancella.
- **Cerca sui siti dell'ateneo**, se è configurato Tavily.
- **Controlla i messaggi** in entrata e in uscita con un guardrail (Jev).
- **Nasconde i dati personali ai modelli** (vedi [Privacy](#privacy)).

## Privacy

Il modello della chat e Jev possono essere servizi esterni. L'agente sostituisce i dati personali con dei segnaposto, come
`{{EMAIL}}`, prima di mandare loro i messaggi, i documenti e il modulo, e rimette quelli veri nei campi e nella risposta.

> [!IMPORTANT]
> C'è un'eccezione: con `OUTPUT_GUARD` su `block` (il default) o `log`, Jev giudica le risposte dell'assistente con i dati veri
> che contengono. Se Jev è un servizio esterno, metti `OUTPUT_GUARD=off` nel `.env`. Nell'estensione è già spento.

- **Nascosti, dell'utente:** nome e cognome, email, matricola, codice fiscale, data di nascita e cellulare, e i campi delicati
  che scrive a mano nel modulo.
- **Nascosti, di chiunque:** IBAN, codici fiscali, email, telefoni, numeri di documento, e le matricole precedute dalla parola
  "matricola". Si riconoscono dalla forma, in chat e nei documenti: uno scritto in modo insolito può sfuggire.
- **In chiaro:** il resto di quello che l'utente scrive o allega, come salute, ISEE, indirizzi e nomi di altre persone, e in
  chat il proprio nome o cognome scritto da solo. Quando si compila un modulo anche il luogo di nascita e il sesso.

Le conversazioni salvate contengono i dati veri e restano sul computer dove gira l'agente. Il codice è in
[`agent/app/privacy.py`](agent/app/privacy.py) e [`agent/app/recognize.py`](agent/app/recognize.py); i dati che usa
l'estensione sono nella [sua guida](extension/README.md#dati).

## Struttura

| Cartella | Cosa contiene |
|---|---|
| `agent/` | L'agente: FastAPI e LangGraph, esposto con AG-UI su `/conversation`. Si raggiunge solo dalla rete Docker interna, passando da uniTicket. |
| `widget/` | Il widget della chat (React, assistant-ui), compilato negli static di uniTicket. |
| `extension/` | L'assistente come estensione di Chrome, per usarlo sull'uniTicket originale. |
| `uniticket/` | uniTicket (il sottomodulo `uniticket/upstream`), la sua configurazione e le nostre estensioni Django: API per l'assistente, lettura dei documenti, indicizzazione delle tipologie. |
| `scripts/` | `setup_unical_tunnel.py`, per usare l'Ollama dell'università. |

I servizi di `docker-compose.yml`:

| Servizio | Dove | A cosa serve |
|---|---|---|
| `uniticket` | http://localhost:8000 | uniTicket con il widget |
| `agent` | solo nella rete interna, porta 8001 | l'agente |
| `qdrant` | http://localhost:6333 | i vettori delle tipologie, per la ricerca |
| `ollama-tunnel` | — | il tunnel SSH verso l'Ollama dell'università, solo con il profilo `unical` |

## Due modi di usarlo

| | Comando | Dove si usa |
|---|---|---|
| **Progetto completo** | `docker compose up --build` | http://localhost:8000, il nostro uniTicket con l'assistente dentro |
| **Estensione per Chrome** | `docker compose -f docker-compose.extension.yml up -d --build` | https://ticket.unical.it, senza cambiare niente sul server |

Sono separati, con porte e dati diversi, e possono stare accesi insieme. Per l'estensione segui la sua
[guida](extension/README.md#installarla); il resto di questa pagina è sul progetto completo.

## Avvio locale

### Cosa serve

- Docker con Compose v2, e Git.
- [Ollama](https://ollama.com) sul computer, con il modello degli embedding. uniTicket lo usa per indicizzare le
  tipologie e per cercarle:

  ```bash
  ollama pull snowflake-arctic-embed2
  ```

- Un modello per la chat: OpenRouter (vedi [Configurazione](#configurazione)), oppure Ollama sul computer o quello
  dell'università.
- Jev, il modello che sceglie la tipologia e fa da guardrail: su Ollama oppure su TypeSafe.

### Avvio

Clona la repo con i suoi sottomoduli e avvia tutto:

```bash
git clone --recurse-submodules https://github.com/saveso/uniticket-group-10
cd uniticket-group-10
docker compose up --build
```

Se hai già clonato la repo senza `--recurse-submodules`, prima di avviare Docker inizializza i sottomoduli:

```bash
git submodule update --init --recursive
```

Il compose compila il widget e avvia uniTicket, l'agente e Qdrant. uniTicket risponde su http://localhost:8000.
Per fermare tutto:

```bash
docker compose down
```

I dati restano nei volumi di Docker: il database e gli allegati di uniTicket, le conversazioni e l'indice della
ricerca. `docker compose down -v` li cancella. I dati iniziali (`uniticket/dumps/local_conf.json`) si caricano solo con
il database vuoto; per ricaricarli, sovrascrivendo le modifiche alle tipologie e agli utenti di prova:

```bash
docker compose exec uniticket python manage.py loaddata /dumps/local_conf.json
```

## Configurazione

Le impostazioni vanno nel file `.env` nella root, che git ignora: è lì che stanno le chiavi.

### Modello della chat su OpenRouter

Con una chiave di [OpenRouter](https://openrouter.ai) nel `.env` l'agente usa OpenRouter al posto di Ollama:

```bash
LLM_API_KEY=sk-or-v1-...
```

Di default usa `qwen/qwen4-35b-a3b`, servito sempre da Alibaba, senza ripiegare su altri provider e solo tramite
provider che non tengono i dati: così le risposte restano confrontabili. OpenRouter si paga a token. Senza
`LLM_API_KEY` l'agente usa Ollama, come prima.

### Ollama dell'università

> [!NOTE]
> Dal 18 dicembre 2026 il server rifiuta la nostra chiave: l'accesso potrebbe non funzionare più. In quel caso usa OpenRouter o
> l'Ollama del computer.

Di default l'agente usa l'Ollama del computer (`host.docker.internal:11434`). Per usare quello dell'università,
con Docker acceso, lancia una volta:

```bash
python scripts/setup_unical_tunnel.py
```

Lo script chiede utente@IP e porta del server (te li passa il team), crea una chiave SSH per il tuo computer nel
volume `ollama-tunnel-ssh` e la autorizza sul server: la password dell'account la chiede solo la prima volta e non
la salva. Poi scrive il `.env` e controlla che Ollama risponda. Da lì basta `docker compose up --build`: il tunnel
parte con il progetto e si riavvia da solo quando cade. Su Windows lancialo da PowerShell. Dopo
`docker compose down -v` la chiave non c'è più: rilancia lo script, che sostituisce sul server la chiave vecchia del
tuo computer.

### Tutte le variabili

| Variabile | Default | A cosa serve |
|---|---|---|
| `LLM_API_KEY` | vuota | Chiave di OpenRouter, o di un'altra API compatibile con OpenAI. Se c'è, la chat usa questa API e non Ollama. |
| `LLM_MODEL` | `qwen/qwen4-35b-a3b` | Il modello della chat sull'API. |
| `LLM_PROVIDER` | `alibaba` | Il provider fissato su OpenRouter. |
| `LLM_BASE_URL` | OpenRouter | L'indirizzo di un'altra API compatibile con OpenAI. |
| `LLM_REASONING` | quello del provider | Quanto ragiona il modello: `none`, `low`, `high`… |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | L'Ollama dell'agente, quando non c'è `LLM_API_KEY`. |
| `OLLAMA_MODEL` | `qwen3.8:27b-mlx` | Il modello della chat su Ollama. |
| `JEV_BASE_URL` | `http://host.docker.internal:11434` | Dove gira Jev: Ollama, oppure TypeSafe (`https://api.typesafe.ai`). |
| `JEV_MODEL` | `autotrust-jev:35b` | Il modello di Jev (`jev-latest` su TypeSafe). |
| `JEV_API_KEY` | vuota | La chiave di TypeSafe. |
| `JEV_MAX_CANDIDATES` | `16` | Quante opzioni può avere una scelta di Jev, contando "nessuna" e "richiesta vaga": 16 per `autotrust-jev`. |
| `JEV_TIMEOUT` | `60` | Secondi di attesa per la scelta di Jev. |
| `GUARD_TIMEOUT` | `10` | Secondi di attesa per il guardrail. |
| `INPUT_GUARD`, `OUTPUT_GUARD` | `block` | `block` ferma i messaggi che il guardrail non fa passare, `log` scrive solo il verdetto, `off` non chiama Jev: ogni giudizio è una chiamata, a pagamento su TypeSafe. |
| `CONVERSATION_DAYS` | `30` | Dopo quanti giorni senza uso si cancella una conversazione. |
| `EMBED_BASE_URL` | l'Ollama del computer | Solo per l'estensione: dove gira `snowflake-arctic-embed2`, per la ricerca. |
| `TAVILY_API_KEY` | vuota | La ricerca sui siti dell'ateneo. Senza chiave, o se la ricerca non risponde, l'assistente lo dice e non risponde a memoria. |

## Test

```bash
make test-django                   # i test di uniTicket, nel container (ricostruisce l'immagine)
make test-agent                    # i test dell'agente: serve un ambiente Python con agent/requirements-dev.txt
cd widget && npm ci && npm test    # build, controllo dei tipi e test del widget
cd extension && npm ci && npm test # i test dell'estensione: serve anche npm ci in widget/
```

## Documentazione

- [L'estensione per Chrome](extension/README.md)
- [L'agente](agent/README.md) e il suo [grafo](agent/docs/GRAPH_FLOW.md)
- [uniTicket e le estensioni](uniticket/README.md)
- [Lo schema dei moduli](uniticket/docs/FORM_SCHEMA.md)
- [L'indicizzazione delle tipologie con Ollama e Qdrant](uniticket/docs/FLUSSO_TICKET_CATEGORY.md)

## Hook di Git (facoltativi)

Gli hook in `.githooks/` sono spenti finché non li attivi. Prima di ogni commit lanciano i test Docker di uniTicket,
anche quando cambia solo la documentazione, e controllano che il messaggio segua
[Conventional Commits](https://www.conventionalcommits.org/) (`feat: …`, `fix(api): …`, al massimo 72 caratteri).
Servono Git, Python 3, Docker Compose v2 e `make` nel `PATH`. Per attivarli, una volta per ogni clone:

```bash
git config core.hooksPath .githooks
```

Git salva gli hook come eseguibili. Se su Linux o macOS Git dice che un hook non è eseguibile, rimetti il permesso:

```bash
chmod +x .githooks/commit-msg .githooks/pre-commit
```

## CI

I workflow in `.github/workflows` vengono dal repository del team: `ci.yml` costruisce l'immagine di uniTicket e ne
lancia i test a ogni push su `main`. In questo fork GitHub
Actions non è attivo e i workflow non sono mai partiti: i test si lanciano in locale (vedi [Test](#test)).

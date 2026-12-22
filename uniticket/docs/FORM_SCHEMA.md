# Schema del form — SCRUM-94

`build_form_schema()` in `extensions/assistant/form_schema.py` riusa il `serialize_form()` originale di UniTicket per descrivere il form di una tipologia di richiesta. Il nostro codice adatta il risultato al JSON concordato e aggiunge i vincoli mancanti. Non salva richieste e non valida le risposte.

```python
form = module.get_form(show_conditions=True, current_user=user)
schema = build_form_schema(form, category_id=module.ticket_category_id, module_id=module.pk)
```

Il flusso è: `TicketCategoryModule.get_form()` → `serialize_form()` di UniTicket → nostro adattamento → JSON.

`serialize_fields()` passa al serializer originale una copia del form e dei campi, senza CAPTCHA, con etichette e valori iniziali già risolti da Django. `serialize_field()` usa ID, etichetta, obbligatorietà, valore iniziale e stato disabilitato restituiti da UniTicket; aggiunge i vincoli ed esclude HTML e messaggi destinati alla grafica.

Le opzioni vengono riusate quando disponibili. Per radio button, widget personalizzati e gruppi non gestiti dal serializer, Django REST Framework le ricava dal campo. Manteniamo la traduzione dei tipi perché il serializer originale si basa sui widget; aggiungiamo anche le colonne delle tabelle e le regole tra sotto-campi. Il codice originale di UniTicket non viene modificato.

Le tabelle di configurazione sono in `schema_field_config.py` (tipi dei campi, campi esclusi, limiti) e `schema_validator_config.py` (validator e controlli interni del form builder).

## Endpoint

```http
GET /api/assistant/categories/42/form-schema/
```

`42` è il `TicketCategory.id`, non l'ID di una richiesta compilata.
La vista è `CategoryFormSchemaView` in `extensions/assistant/form_schema_api.py`.
La risposta include i campi obbligatori e opzionali, i tipi, i vincoli e i valori iniziali del modulo attivo.

```text
Richiesta autenticata
    ↓
available_categories(user, category_id=category_id)
    ↓ categoria ammessa dagli stessi filtri della chat
Modulo attivo → get_form(show_conditions=True, current_user=user)
    ↓
build_form_schema() → risposta JSON
```

La vista usa sessione e token originali, come catalogo e ricerca. `available_categories()` può filtrare un solo ID prima di verificare `allowed_to_user()`: non carica l'intero catalogo. I controlli vengono ripetuti a ogni richiesta, anche se la categoria era già stata suggerita dalla chat.

| Risposta | Significato |
|---|---|
| `200` | Schema del modulo attivo |
| `401` | Autenticazione assente o non valida |
| `404` | ID non valido, categoria non accessibile nella chat o modulo attivo assente |
| `409` | Più moduli attivi: non è possibile scegliere un modulo univoco |

Si applicano i criteri di lettura del catalogo. I limiti per creare una richiesta restano nella logica originale di UniTicket. La vista aggiunge allo schema `name` e `structure_name`, il nome della tipologia e la struttura che la offre: dicono all'agente quale modulo è aperto. Questo endpoint non crea ticket e non aggiunge regole di validazione dei campi.

## Formato

```json
{"category_id": 42, "module_id": 15, "name": "Assistenza Wi-Fi", "structure_name": "Area ICT", "fields": [
  {"id": "codice", "label": "Codice", "type": "text", "required": true, "initial_value": null,
   "constraints": {"max_length": 7, "validators": [
     {"name": "RegexValidator", "message": "Inserisci un valore valido.", "pattern": "^[A-Z]+$",
      "flags": 0, "inverse_match": false},
     {"name": "MaxLengthValidator", "message": "...", "limit_value": 7}]}}
]}
```

Un campo disabilitato ha anche `disabled: true`. Una tabella ha tipo `array` e un elenco `fields` con le colonne. I campi composti mantengono gli ID dei sotto-campi creati da UniTicket. I CAPTCHA sono esclusi.

Gli allegati hanno tipo `file`: l'agente dice all'utente quali caricare. L'unico file che può mettere lui è il documento che l'utente ha dato in chat (`attach_document`, vedi [GRAPH_FLOW.md](../../agent/docs/GRAPH_FLOW.md)).

## Vincoli

| Campo | Chiavi in `constraints`, quando presenti |
|---|---|
| Tutti | `validators`: nome, messaggio e parametri di ogni validator Django |
| Testo, email, URL, IP | `min_length`, `max_length` (il limite più severo tra campo e validator) |
| Numeri | `min_value`, `max_value`, `max_digits`, `decimal_places`, `step_size` |
| Date e orari | `input_formats` |
| Scelte | `choices` (`value`, `label`), `max_choices` se maggiore di zero |
| Checkbox obbligatoria | `must_be_true` |
| Password | `pattern` |
| IP con subnet, MAC, numeri positivi, password | `custom_rule`: controllo scritto in `raise_error()` del form builder |
| Data iniziale/finale | `less_than_or_equal_to_field`: ID della data finale |
| Protocollo | `not_empty`, `max_date` (data corrente) |
| Tabella | `min_rows`, `max_rows`, `max_submitted_rows` |

Un tipo di campo non riconosciuto genera `NotImplementedError`, invece di una descrizione inventata.

## Test

I test dello schema verificano la chiamata al vero serializer UniTicket, l'assenza di modifiche al form ricevuto e il mantenimento del JSON concordato. Cinque test API in `extensions/chatbot_tests/test_form_schema_api.py` coprono il JSON restituito (tipi, obbligatorietà, vincoli, scelte e valori iniziali), il percorso autenticato, i filtri del catalogo, gli ID invalidi e i moduli attivi. Usano soltanto il database temporaneo dei test e sono già inclusi nella CI.

```sh
docker compose run --build --rm -T --no-deps uniticket python manage.py test chatbot_tests.test_form_schema chatbot_tests.test_form_schema_api --settings=ticket_events.test_settings --noinput
```

## Tool dell'agente — SCRUM-97

```text
L'agente ha bisogno dei campi di una categoria individuata
→ get_form_schema(ticket_id), registrato in agent/app/tools/triage.py
→ UniTicketClient.get_form_schema(ticket_id)
→ GET /api/assistant/categories/{ticket_id}/form-schema/ con la sessione dell'utente
→ endpoint esistente: permessi e costruzione dello schema
→ FormSchema → JSON strutturato restituito al modello
```

`ticket_id` è l'ID della TicketCategory. Il client e i tipi `FormSchema`/`FormField` sono in `agent/app/client/`: conservano campi, tipi, obbligatorietà, vincoli, scelte, valori iniziali e sotto-campi senza aggiungere validazioni dei valori compilati.

Il client rifiuta ID non interi positivi e risposte appartenenti a un'altra categoria. Il tool gestisce gli errori HTTP con `error` e `status`; restituisce `503` per problemi di connessione e `502` per JSON non valido. Non inventa un form vuoto in caso di errore.

Il tool è disponibile al modello quando servono informazioni sui campi, anche prima di proporre una categoria. Il click sulla scheda mantiene soltanto l'apertura originale del modulo: non recupera lo schema. Non sono stati aggiunti prompt, middleware, guardrail, messaggi automatici o trasferimenti dello schema dal widget alla conversazione.

I test essenziali sono in `agent/tests/test_form_schema.py`: client HTTP, sessione, risposta strutturata, ID invalidi, errori API, tool registrato e schede precedenti. Si eseguono con `make test-agent` e sono inclusi nella CI esistente. `make test-django` verifica l'endpoint e i permessi senza modelli esterni.

Per isolare la prova del tool dalla ricerca, aprire una chat nuova su `http://localhost:8000` e chiedere, senza cliccare schede: «Ho già scelto la categoria 352, Richiesta di modifica dati anagrafici su ESSE3. Consulta lo schema e dimmi quali campi sono obbligatori e quali regole hanno». L'ID è un dato tecnico della prova, non un nuovo elemento mostrato nelle schede.

Per vedere l'esecuzione tecnica: aprire gli strumenti sviluppatore del browser, scheda Rete, e la richiesta `/api/assistant`. Nella risposta/EventStream cercare `TOOL_CALL_START` con `toolCallName: get_form_schema`; il `TOOL_CALL_RESULT` con lo stesso `toolCallId` contiene solo `true`, perché il JSON dello schema non lo mandiamo al browser (per il JSON ci sono i test in `agent/tests/test_form_schema.py`). La GET all'endpoint parte dal client Python. Questo controllo non richiede di chiedere al modello di stampare il JSON in chat e non aggiunge guardrail.

Verifica reale sulla versione finale: con una categoria già nota dal catalogo, Qwen ha scelto `get_form_schema(ticket_id=352)`; il tool ha chiamato il client e ricevuto lo schema del modulo 209. Il JSON completo è stato confrontato con una seconda lettura dell'endpoint ed è risultato uguale. Non è stata usata una chiamata al click né modificato il prompt. Nella prova libera precedente il piccolo modello locale aveva scelto una struttura errata nella ricerca: la selezione del servizio resta distinta dalla verifica del collegamento SCRUM-97.

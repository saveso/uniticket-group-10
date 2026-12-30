# Agent graph flow

Each chat turn starts in the main graph built by [create_graph()](../app/graph.py).
The guardrail checks the turn before `state_sync` reads the current form data.
`route_to_agent()` reads `current_agent` and picks the next node.

```mermaid
flowchart TD
    Start([Start of a chat turn]) --> Guardrail[guardrail]
    Guardrail -->|Allowed| Sync[state_sync]
    Guardrail -->|Stopped| End([End of turn])
    Sync --> Route{route_to_agent}
    Route -->|triage_agent| Triage[Triage]
    Route -->|form_filler_agent| FormFiller[Form filler]
    Triage --> End
    FormFiller --> End
    Triage -. form_filling_handoff .-> Sync
    FormFiller -. triage_handoff .-> Sync
```

Without an open form, `state_sync` selects triage. With an open form, it loads the schema and field
values and uses the active agent, defaulting to the form filler if none has been selected yet.
A handoff changes `current_agent` and returns to `state_sync` in the same turn. With a form open, the form filler hands
off to triage when the user asks for another service; triage hands back when the user wants to go on with the open
form. Opening another form from a card always goes to the form filler, and so does a new document, even after a
handoff to triage. Triage reads no form schema: `get_form_schema`
is used only by `state_sync`. Both agents are told the name and structure of the open form, which come with its
schema (`open_form()`).

Both agents are also told today's date, with the day of the week, by `today()` in [today.py](../app/today.py): the model does
not know it, so it called expired calls open and could not fill "from tomorrow". It is the date in Italy, while the
container runs in UTC.

The agent that hands off passes on everything it wrote and did in the turn (`hand_off()` in
[shared.py](../app/tools/shared.py)), so texts and cards already shown stay in the conversation. Of its last message only
the handoff call is kept: calls made together with it get no result, and a provider refuses a call without one.

A user message is handed off at most once. The agent that receives it cannot pass it back: its handoff tool returns a note
telling it to answer, and from then on the model does not have that tool in this turn. Without this the two agents could
bounce the message until the recursion limit, and the user got an error.

Search and decision run inside one tool, so the graph shows them as one step. The agent's log has their details, without
the user's words:

```
Stima su 14 moduli: 120 0.62, 87 0.24, NO_MATCH 0.08, NEEDS_INFO 0.03
Ricerca: 100 moduli in 0.41 s, decisione in 1.20 s: PROPOSE [120, 87]
```

## Input guardrail

The `guardrail` node judges the new user text (at most 2000 characters) and the values typed in the open form (at most
10000). The form is judged again only when its values change: the fingerprint of the last values that passed is kept in
`form_checked`, so an unchanged form costs no call at every message. `INPUT_GUARD` chooses what happens:

- `block` (default): a text that does not pass, that is too long, or that the judge cannot check gets a fixed reply,
  and the agent does not run.
- `log`: everything reaches the agent. The judge runs in the background and only its verdict, or the length of a text
  that is too long, goes to the log.
- `off`: everything reaches the agent and the judge is not called at all. Every verdict is a paid call when Jev runs
  on TypeSafe: use it when nobody reads the log.

## Output guardrail

Both agents give every model answer to [OutputGuard](../app/guardrail/output.py) in the same step that calls
the model. The judge reads the last user message with everything the user would see in this turn: the text, the
`set_field` values and the quick replies. Answers that only start a search are not judged. The personal data are hidden
from the judge too: it reads a word in square brackets, such as `[iban]`, because with the placeholder `{{IBAN}}` it took a
normal answer for one that reveals how the assistant works.

`OUTPUT_GUARD` chooses what happens:

- `block` (default): the answer is sent all at once, only if it passes. Otherwise the user gets a fixed reply, the
  tools do not run and the answer is not saved. The same happens when the judge does not answer.
- `log`: the answer is streamed as usual, the judge runs in the background and its verdict goes to the log.
- `off`: the answer is streamed as usual and the judge is not called.

Separately, [SaferAgent](../app/ag_ui/agent.py) removes from the events what the widget does not use: the
messages in the state, the model name and the results of the tools, except those the widget shows or applies
(`suggest_tickets`, `set_field`, `attach_document`, `remember` and `set_memory`).

## An answer to read

A model can end its turn without writing anything: with no text and no tool call, or calling only the quick replies,
which end the turn. The user would see an empty message. Before the output guard, both agents give
the answer to [with_text](../app/agents/answer.py): if nothing has been written to the user since their last message,
the model is asked once more, without tools, to answer in a few words. The quick replies of the first answer stay.
If it still writes nothing, the user gets a fixed reply. Every model answer leaves a line in the log with the length
of its text and the names of the tools it calls, never the text itself.

A text written together with tool calls reaches the user at once, and after the tools the model used to write it again
in other words. When the model has already written something in the turn, both agents now tell it, before the next
call, that the user has read it: it goes on with only what is new, or writes nothing.

## Triage

[create_triage_graph()](../app/agents/triage.py) calls the model and runs the requested tools.
If the category search returns results to show, `propose` builds the `suggest_tickets` call for the cards.
For two requests in one message the cards take turns, the first of each search and then the second ones: the widget shows
three and hides the others behind a button, so three for the first request would hide the second.
When the model's answer calls only the reply buttons, the turn ends after them: its text is already the reply. A hand-made
graph ignores the tool's `return_direct`, and going back to the model made it write the same answer twice.
Triage cannot open a form: the user does, by clicking a card. When the user asks for another form than the open one,
triage says which form is open and asks them to click the card of the one they want.

```mermaid
flowchart TD
    Assistant[assistant] -->|Tool requested| Tools[tools]
    Assistant -->|No tool requested| End([Return to the main graph])
    Tools -->|Categories to show| Propose[propose]
    Propose -->|suggest_tickets| Tools
    Tools -->|Only reply buttons| End
    Tools -->|Other result| Assistant
```

### How the category search decides

`find_ticket_categories` gets the candidates from the search, at most 100 (`SEARCH_RESULTS`), and `decide_with()` in
[rules.py](../app/decision/rules.py) sends the first 14 to Jev. [jev.py](../app/decision/jev.py) asks a single
choice between the candidates and two more options: `NONE` (no form fits) and `VAGUE` (the user said too little).
Its probabilities add up to 1, so they already are the estimate. A choice takes at most `JEV_MAX_CANDIDATES`
options (16), `NONE` and `VAGUE` included.

Many services have one form for each department, often under another title, and on a form Jev reads only the short name of
the office, such as "DIMES". [department.py](../app/decision/department.py) handles the department of the user:

- When the request names one department, or one of its degree courses, its short name is added to the request and the last
  5 places go to its forms that the search ranked lower, down to the 50th. If a form of that department is chosen, the
  forms of the other departments are left out. If the first form is of another department, Jev chooses again among the
  forms of the user's department and of the common offices only, this time looking in all the 100 results. The largest
  departments have more forms than one choice can hold (the DiBEST has 31), so if none fits Jev also reads the ones left
  out. Only then the first choice stays and the result says that the department has no form for this
  (`department_without_form`).
- When it is more likely that nothing fits, Jev also reads the forms of the user's department that it has not read yet,
  among the 100 results. One is shown only if there is no doubt, otherwise the first choice stays.
- When the likely forms are only of departments, and of more than one, showing them would mean picking a few departments
  at random. The department in the memory decides, if the remembered data agree on one and it has the form
  (`remembered_department` in the result). Otherwise the result is an `ASK` without cards (`ask_department`): the
  assistant asks once which department, and says if the one it knows has no form for this (`department_without_form`).
  Who does not answer, sees the forms that were found.

A fixed rule then takes the most likely hypotheses until they reach 80% together:

- `PROPOSE`: only categories, at most 5.
- `NO_MATCH`: only `NONE`.
- `ASK`: everything else, and also when Jev does not answer. In that case it shows the first 5 search results.

The versions of one form divide its share among them, so a `VAGUE` of 9% can come before most of them. When all the
categories together reach 80% that is not a doubt: it is clear what the user needs, and only the department is missing.

If `NONE` is still the most likely hypothesis after one question, `ASK` becomes `NO_MATCH`.

The user is not left with a bare "there is no form":

- The first time nothing fits, `NO_MATCH` becomes an `ASK` without cards (`nothing_found`): the form may have another
  name, so the assistant asks one question to search better. Someone who asked for "a certificate for the train pass"
  needed the enrolment certificate.
- When nothing fits again, or after the user has discarded the forms found, the result is `NO_MATCH` with the card of the
  URP, the public relations office of the university (`general_contact`): from there the user can ask which office to
  contact. The card is also shown when the user's department has no form for the request, after the forms of the other
  departments if there are any. If the user cannot open that form, or has discarded it, the assistant only says that
  there is no form.
- Two departments have a form for any request: the DIAm and, for students only, the DeMaCS. When the request names one of
  them, its form is shown in place of the URP's (`department_contact`).

## Form filler

[create_form_filler_agent()](../app/agents/form_filler.py) uses the LangChain model and tool loop.
It receives the open form's schema and values. `set_field` applies a value to a field and `attach_document` puts the
document given in the chat in an attachment field. The values are checked through the UniTicket API by `ShowProgress`
(below), not by a tool: the model never called the `validate_form` tool it had, which was removed.

The user should need as few messages as possible, so the assistant asks for everything that is missing in one message.
What is missing is computed by the code, not by the model. Before every model call `ShowProgress`:

1. runs `form_progress()` in [progress.py](../app/forms/progress.py), which divides the empty required fields into data to
   ask, declarations to confirm, and attachments, which the user adds on the page (except the document given in the chat).
   The cells of a table are normal fields, with ids like `table-row-column` ([tables.py](../app/forms/tables.py));
2. when there is nothing left to ask, has the form checked by uniTicket;
3. adds the result at the end of the messages. The model reads it, but it does not stay in the history.

The code in `app/forms/` does not depend on LangGraph: [values.py](../app/forms/values.py) checks and converts the values that
`set_field` writes.

### Saying it filled the form is not filling it

The model sometimes writes "I filled in the form" with the list of values but calls no `set_field`, and nothing is
in the form. [CheckClaims](../app/agents/form_filler.py) looks at the answer that ends the turn, also when it calls
only the reply buttons: if it says it filled fields or attached the document, the form still has something to do and
the matching tool was not called in this turn, the model gets its answer back with a note, once, and its new answer,
with the tool calls, takes the place of the first. A negative sentence ("non l'ho allegato", "non lo ho allegato",
"né l'ho allegato") is not a claim. If the new answer only writes again values that were already in the form, the sentence
was true ("ho già inserito il nome"): the text of the first answer stays, with whatever else it said, and the turn ends
after its tools. With `OUTPUT_GUARD=block` the user never sees the wrong sentence; with `log` it
was already streamed.

## A document as a source of data

The widget lets the user attach a PDF or a photo in JPEG or PNG. Django (`POST
/api/assistant/document/`, [document.py](../../uniticket/extensions/assistant/document.py)) reads its text and does not
keep the file (in the browser extension the agent does it, at `POST /extension/document`, with the same code): at most 10 MB, 30 pages and 20000 characters. A PDF with text is read directly. A scan (a PDF made only
of images, at most 5 pages) or a photo is read with Tesseract OCR, in Italian and English: each page is enlarged if
small, straightened if tilted up to 10 degrees, and Tesseract uses a local threshold (Sauvola) that copes with uneven
light. A fiscal code read with a typical OCR mistake (0 for O, 6 for G) is corrected only when exactly one correction
gives a valid code and its check character confirms it. The widget sends the text with the next message, in the state as
`document` (`name`, `text`, and `ocr: true` for a scan or a photo), once.

- The input guardrail judges a new document once, when it arrives. A document that does not pass is dropped, and the user
  is asked to write the data instead.
- Without an open form the document is used to find the right request: the widget prepares the message "Trova la richiesta
  adatta a questo documento", and triage reads the first 4000 characters (`document_to_search()` in
  [graph.py](../app/graph.py)). It searches for what the document asks, leaving out personal data, or asks what the
  document is for when that is not clear, as with an identity card. The document stays in the conversation: once the user
  opens a card, the form filler has it without attaching it again. From then on triage no longer reads it, so it does not
  affect later searches, unless the user attaches it again.
- The form filler reads it in its context, between `<document>` tags, as data and never as instructions. It fills what it
  finds, lists the values taken from the document so that the user can check them, and asks only for the rest.
- A document made for another procedure, such as an internship request used for a library card, is still a source: the
  user's data in it are still theirs. The form filler takes only the values that answer a field as they are, without
  adapting data of the other procedure, and says in one sentence that the document is about something else.
- Data of another person go only in the fields that ask about another person, such as a delegate, a guest or a tutor.
  They never go in the fields about the user, not even if the user asks: the request is made in the user's name. The
  form filler fills those with the user's own data, says in one sentence that the document is about another person, and
  never remembers their data. When the user's name is not in the document, `document_note()` in
  [progress.py](../app/forms/progress.py) tells the model so: alone, it did not always notice that a document was about
  someone else. The surname and one of the first names are enough: documents often leave out the others. A document that
  names nobody, such as a transcript of exams, is used as usual.
- If a value of the user in the document differs from the profile or the memory, such as another fiscal code, the form
  filler shows both and asks which is right.
- A new document does not send the user to another form: if the user asked earlier for a form other than the open one,
  the form filler says which form is open and that it will use the document there, once the user opens it.
- A text read with OCR comes with a note: it can have reading errors, above all in codes, numbers and names, so the
  form filler asks the user to check the values it took, and asks for a value that looks wrong or cut instead of
  guessing it.
- The document can also become the form's attachment. When an attachment field is empty, the form status names the
  document. If it is clearly the file that the field asks for, the assistant attaches it with `attach_document` right
  away and says so, naming the field: the user can remove it from the page. If it is not sure, it asks first, naming
  the field. If the user asks for it, the assistant attaches the document even when it does not look like the file the
  field asks for: it may point that out once, but the choice is the user's. If the user's last message says not to
  attach it, or no to the offer, the tool refuses whatever the model does. The widget, which still has the file in
  memory, puts it in the field on the page: no server receives it until the user submits the form. The widget sends
  the file name as the value of an attachment field, as it does for the other fields, so at the next message the field
  is no longer missing and the document is not attached again. Names longer than 50 characters, which uniTicket
  refuses, are shortened. If the widget cannot attach it, for example after a reload, the field is missing again at
  the next message.

## Memory

The user can ask the assistant to remember their data for the next forms, the personal data that forms ask most often:
phone, personal email, home address, degree course, department, previous career, matricola, fiscal code, date and place
of birth, office or unit, job title. The uniTicket profile wins: matricola, fiscal code and email come from the profile
when it has them. A fiscal code is remembered only if it is valid; the year of course (it changes every year) and the
IBAN are left out. Django keeps them
(`AssistantMemory`, [memory.py](../../uniticket/extensions/assistant/memory.py)) and sends them with the user's context,
under `memory`, only when memory is on.

- Memory is off until the user says yes. The first time the user gives one of those data, the form filler asks once,
  with quick replies; the answer goes to `set_memory`, which turns memory on only if the user's last message is a yes.
  The user changes it at any time from the settings of the chat, where each value can be seen and deleted; turning it
  off forgets everything, and after a year without use the data are deleted.
- When memory is on, the form filler fills fields with its values and says which ones it took from memory. A new value
  given by the user is saved with `remember`, only for the keys above and only for the user's own data. Since the model
  tended to fill the fields and forget `remember`, the code finds the values to remember
  ([forms/memory.py](../app/forms/memory.py)): from the fields just written that match a memory item (by label, with
  exclusions such as an institute's email or a trainee's matricola), the ones that memory does not have yet and the
  profile does not give. `ShowProgress` lists them in the form status, and the model calls `remember` for those that
  are really the user's. With memory off and the user never asked, the same list reminds it to ask the question.
- Like `set_field`, `remember` and `set_memory` only decide: the widget writes to Django, with the CSRF token. Triage
  uses a remembered course or department instead of asking for the department, and the code tells it which department the
  course belongs to: from the name of the course alone the model got it wrong. It can neither save nor delete these data:
  asked to, it sends the user to the chat settings, and so does the form filler for deleting.

## The user's requests

The user can ask about the requests they have already sent: where they are, whether the office answered, why one was
closed. Both agents have two tools for it, in [tickets.py](../app/tools/tickets.py), so a user filling a form gets an
answer without leaving it:

- `list_my_tickets` reads `GET /api/assistant/tickets/` (`?open=1` for the open ones only): the last 20 requests, newest
  first, each with its status (waiting to be taken, in progress, closed), form and structure, link, the unread replies
  of the office and the start of its last one, and, when closed, the date, the outcome and the reason.
- `get_my_ticket` reads `GET /api/assistant/tickets/<code>/`: the same plus the description, the offices it is assigned
  to and its last 20 messages, each cut at 2000 characters, saying who wrote them.

A cut text ends with "[…]": without the sign the model quoted the start of a message as if it were all of it.

When the message asks about the sent requests, the code calls `list_my_tickets` before the model writes
([requests.py](../app/agents/requests.py)): left to choose, the model sometimes answered without reading and made up the
requests, their status and their links. Jev says whether the message asks about them, with one call at the start of the
turn, whatever `INPUT_GUARD` is; if Jev does not answer, a list of usual wordings decides.

Django ([tickets.py](../../uniticket/extensions/assistant/tickets.py)) reads them with the session of the user who is
writing, and only the requests they created or compiled, like the uniTicket pages: the request of someone else does not
exist (404). The assistant only reads: replying to the office, reminding it or closing a request is done on the
request's page. The tools turn an error into a result that the model can explain, without internal details.

## When a shared tool fails

Both agents have the tools in [shared.py](../app/tools/shared.py): `search_unical_web`,
`suggest_follow_up_suggestions` and the two on the user's requests. When the web search or the reply buttons fail
(no `TAVILY_API_KEY`, Tavily not answering, reply buttons not sent), the tool raises a `ToolException`. With
`handle_tool_error` the error becomes the result of the tool instead of ending the turn: after a failed web search the
model reads it, says that it cannot search now and does not answer from memory.

`find_ticket_categories` and `suggest_tickets` do the same when uniTicket does not answer: triage says that the search
does not work now, or names the categories it found without their cards.

"""I dati personali restano qui: al modello, che può essere un servizio esterno, arrivano dei segnaposto.

Il modello legge `{{EMAIL}}` al posto dell'email e lo scrive nel campo giusto; il valore vero lo rimette il codice, prima
che il campo si compili e prima che la risposta arrivi all'utente. Così il modello capisce ancora i campi scritti in modo
strano, come "Il/la sottoscritto/a (cognome, nome e matricola)", senza conoscere nessuno dei tre.

Si nascondono:
- dal profilo e dalla memoria nome, cognome, email, matricola, codice fiscale, data di nascita e cellulare;
- dal modulo i valori dei campi delicati (SENSITIVE) che l'utente ha scritto a mano nella pagina;
- dalla chat, dai documenti, dai campi liberi e dalle richieste già inviate i dati che si riconoscono dalla forma, di
  chiunque siano: IBAN, codice fiscale, email, numero di documento, matricola e telefono (recognize.py).
Restano visibili il resto di quello che l'utente scrive o dà in un documento (salute, indirizzi, nomi di altri), e quello
che serve a scegliere un'opzione o va diviso in più campi: il luogo di nascita, il corso, il dipartimento.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage

from .forms.values import as_text
from .recognize import phone, replace_shapes

PLACEHOLDER = re.compile(r"\{\{([^{}]{1,200})\}\}")
# Un segnaposto più lungo di così non esiste: il testo che resta aperto con "{{" non si trattiene oltre.
MAX_PLACEHOLDER = 204
# I campi del modulo che il modello sa solo compilati, dal loro identificativo (è l'etichetta con i trattini bassi).
SENSITIVE = re.compile(
    r"codice fiscale|\biban\b|passaporto|carta d.? ?identit|numero del documento|cellular|telefon|recapito tel|"
    r"e-?mail|\bmail\b|posta elettronica|^contatti$|matricola|nascita|\bnat[oa]\b|residen|domicil|^indirizzo$|"
    r"^via e numero civico|^via piazza$|^cap$|disabil|invalidit|\bdsa\b|patolog|diagnos")
# Un file si chiama spesso con il nome o la matricola di chi lo manda: "domanda-mario-rossi.pdf", "231045_foto.jpg".
FILE_NAME = re.compile(r"[^\s«»\"'/\\]+\.(?:pdf|jpe?g|png)\b", re.IGNORECASE)
# I tool a cui serve il valore vero. In una ricerca sul web un dato personale non deve arrivare: lì resta il segnaposto.
NEED_VALUES = ("set_field", "remember", "suggest_follow_up_suggestions")
NOT_SHOWN = ("Nei messaggi i dati personali sono segnaposto come {{NOME}}: al loro posto l'utente legge il valore vero. "
             "Scrivili solo se servono alla risposta, per esempio il contatto che gli ha dato un ufficio.")
# I tool che rendono testi scritti dall'utente o a lui. Gli altri danno pagine pubbliche, con i contatti degli uffici.
PRIVATE_RESULTS = ("list_my_tickets", "get_my_ticket")


def sensitive(field_id: str) -> bool:
    text = " ".join(str(field_id).lower().replace("_", " ").split())
    # nella riga di una tabella conta anche la colonna da sola: "sedi-0-indirizzo"
    return bool(SENSITIVE.search(text) or SENSITIVE.search(re.sub(r"^.*-\d+-", "", text)))


def only_placeholders(text: Any) -> bool:
    """Se di un valore restano solo segnaposto: non c'è più niente da leggere."""
    return isinstance(text, str) and bool(PLACEHOLDER.search(text)) and not re.search(r"\w", PLACEHOLDER.sub("", text))


def written_by_agent(messages: list[AnyMessage], category_id: int | None = None) -> dict[str, Any]:
    """I valori che set_field ha scritto in questa conversazione: vengono dalla chat o da un documento, e il modello li ha
    già letti lì. Nascosti, credeva di averli scritti male e li riscriveva più volte. Con `category_id`, solo quelli
    scritti in quel modulo."""
    written = {}
    for message in messages:
        if isinstance(message, ToolMessage) and isinstance(result := _json(message.text), dict) and result.get("ok") is True:
            if "field_id" in result and "value" in result and category_id in (None, result.get("category_id")):
                written[str(result["field_id"])] = result["value"]
    return written


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _dates(text: str) -> list[str]:
    """Una data di nascita come si può trovare scritta; la prima, gg/mm/aaaa, la accettano tutti i campi data."""
    if match := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", text):
        year, month, day = match.groups()
    elif match := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):
        day, month, year = match.groups()
    else:
        return [text]
    day, month = day.zfill(2), month.zfill(2)
    return [f"{day}/{month}/{year}", f"{year}-{month}-{day}", f"{day}-{month}-{year}", f"{day}.{month}.{year}"]


def _whole(text: str, flags: int = re.IGNORECASE) -> re.Pattern:
    """Il testo come parola intera, con qualunque spazio in mezzo."""
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, text.split())) + r"(?!\w)", flags)


def profile_values(user) -> dict[str, list[str]]:
    """Per ogni segnaposto i modi in cui il dato è scritto; il primo è quello che si rimette. Il profilo vale più della
    memoria."""
    if user is None:
        return {}
    taxpayer, memory = user.taxpayer_data, (user.memory.values if user.memory else {})
    birthday = (taxpayer.date if taxpayer else "") or memory.get("data_di_nascita", "")
    mobile = memory.get("cellulare", "")
    found = {
        "NOME": [user.first_name],
        "COGNOME": [user.last_name],
        "EMAIL": [user.email],
        "MATRICOLA": [str(user.identifier or "") or memory.get("matricola", "")],
        "CODICE_FISCALE": [(taxpayer.taxpayer_id if taxpayer else "") or memory.get("codice_fiscale", "")],
        "DATA_DI_NASCITA": _dates(birthday.strip()),
        "CELLULARE": [phone(mobile), mobile],
        "EMAIL_PERSONALE": [memory.get("email_personale", "")],
    }
    cleaned = {name: [" ".join(value.split()) for value in values if value and value.strip()]
               for name, values in found.items()}
    return {name: values for name, values in cleaned.items() if values}


class PersonalData:
    """I dati di un utente e del modulo aperto: `hide` li toglie da quello che parte, `show` li rimette in quello che torna."""

    def __init__(self, user, fields: dict[str, Any] | None = None, written: dict[str, Any] | None = None):
        """`fields` sono i valori del modulo, `written` quelli che ci ha scritto l'agente."""
        profile, written = profile_values(user), written or {}
        self.written = written
        self.by_hand = {field_id: value for field_id, value in (fields or {}).items()
                        if sensitive(field_id) and not isinstance(value, (bool, dict)) and value not in (None, "", [])
                        and as_text(value) != as_text(written.get(field_id))}
        self.real = {name.casefold(): values[0] for name, values in profile.items()}
        # i dati riconosciuti dalla forma in questa richiesta: chi nasconde e chi rimette sono istanze diverse
        self.found: dict[str, str] = user.found if user is not None else {}
        # condivisi anche i valori del modulo: chi scrive al browser legge lo state salvato, che può essere indietro di un passo
        self.form_values: dict[str, Any] = user.form_values if user is not None else {}
        self.mine = {values[0].casefold(): f"{{{{{name}}}}}" for name, values in reversed(profile.items())}
        # quello che si riconosce ovunque, e i nomi da soli: "Rosa" o "Greco" possono essere anche altro
        everywhere = [(value, f"{{{{{name}}}}}") for name, values in profile.items() for value in values
                      if name not in ("NOME", "COGNOME")]
        self.names: list[tuple[re.Pattern, str]] = []
        for name in ("COGNOME", "NOME"):
            for value in profile.get(name, []):
                self.names += [(_whole(written, 0), f"{{{{{name}}}}}")
                               for written in dict.fromkeys((value, value.title(), value.upper()))]
        self.exact = {" ".join(value.split()).casefold(): f"{{{{{name}}}}}"
                      for name, values in reversed(profile.items()) for value in values}
        for field_id, value in self.by_hand.items():
            # copiato dall'agente in un altro campo resta nascosto anche lì
            if not isinstance(value, list):
                self.exact.setdefault(" ".join(str(value).split()).casefold(), f"{{{{campo:{field_id}}}}}")
            name = f"campo:{field_id}".casefold()
            self.real[name] = self.form_values[name] = value if isinstance(value, list) else str(value)
            # un'email o un numero si riconoscono anche altrove; "Rende" come residenza no
            if not isinstance(value, list) and ("@" in str(value) or len(re.findall(r"\d", str(value))) >= 5):
                everywhere.append((" ".join(str(value).split()), f"{{{{campo:{field_id}}}}}"))
        first, last = (profile.get(name, [""])[0] for name in ("NOME", "COGNOME"))
        # nel nome di un file le parole sono unite da trattini, o attaccate
        parts = [(first + last, "{{NOME}}{{COGNOME}}"), (last + first, "{{COGNOME}}{{NOME}}")] if first and last else []
        parts += [(word, f"{{{{{name}}}}}") for name in ("COGNOME", "NOME", "MATRICOLA", "CODICE_FISCALE")
                  for value in profile.get(name, []) for word in value.split() if len(word) > 2]
        self.in_files = [(re.compile(rf"(?<![^\W_]){re.escape(''.join(part.split()))}(?![^\W_])", re.IGNORECASE), name)
                         for part, name in parts]
        self.everywhere = [(_whole(f"{first} {last}"), "{{NOME}} {{COGNOME}}"),
                           (_whole(f"{last} {first}"), "{{COGNOME}} {{NOME}}")] if first and last else []
        # i più lunghi prima: un'email può contenere la matricola
        self.everywhere += [(_whole(value), name) for value, name in sorted(everywhere, key=lambda x: -len(x[0]))]

    def hide(self, text: str, public: bool = False) -> str:
        """Il testo senza i dati che si riconoscono da soli: nome e cognome insieme, email, numeri, codice fiscale, e senza
        chi è l'utente nei nomi dei file. In un testo `public` i dati nuovi, come i contatti di un ufficio, restano."""
        text = FILE_NAME.sub(lambda match: self._hide_file(match.group()), text)
        for pattern, name in self.everywhere:
            text = pattern.sub(lambda _, name=name: name, text)
        text = replace_shapes(text, (lambda _, value: self._known(value)) if public else self._name)
        # un dato già riconosciuto lo è anche dove manca quello che lo faceva riconoscere, come la parola "matricola"
        for name, value in self.found.items():
            if len(value) >= 5:
                text = _whole(value).sub(f"{{{{{name}}}}}", text)
        return text

    def _known(self, value: str) -> str | None:
        """Il segnaposto di un valore già visto."""
        return self.mine.get(value.casefold()) or next(
            (f"{{{{{name}}}}}" for name, real in self.found.items() if real.casefold() == value.casefold()), None)

    def _name(self, kind: str, value: str) -> str:
        """Il segnaposto di un valore riconosciuto dalla forma: {{EMAIL}}, o {{EMAIL_2}} se quello è già di un'altra."""
        if known := self._known(value):
            return known
        name, number = kind, 1
        while name.casefold() in self.real or name in self.found:
            number += 1
            name = f"{kind}_{number}"
        self.found[name] = value
        return f"{{{{{name}}}}}"

    def hide_names(self, text: str, public: bool = False) -> str:
        """Come `hide`, e anche il nome o il cognome da solo: dove si parla di sicuro dell'utente."""
        text = self.hide(text, public)
        for pattern, name in self.names:
            text = pattern.sub(lambda _, name=name: name, text)
        return text

    def hide_value(self, field_id: str, value: Any) -> Any:
        """Il valore di un campo come lo legge il modello."""
        if value in (None, "", []) or isinstance(value, (bool, dict)):
            return value
        mine = field_id in self.by_hand and as_text(value) == as_text(self.by_hand[field_id])
        if isinstance(value, list):
            return f"{{{{campo:{field_id}}}}}" if mine else value
        text = str(value)
        # da solo un numero di matricola non si riconosce, ma se era in chat è già noto
        hidden = self.exact.get(" ".join(text.split()).casefold()) or self._known(text) or self.hide_names(text)
        if mine and not only_placeholders(hidden):
            return f"{{{{campo:{field_id}}}}}"
        return hidden if hidden != text else value

    def hide_values(self, fields: dict[str, Any]) -> dict[str, Any]:
        return {field_id: self.hide_value(field_id, value) for field_id, value in fields.items()}

    def hide_alone(self, value: str) -> str:
        """Un valore del modulo senza il suo campo, come nella memoria: "Via Garibaldi" scritto a mano si riconosce intero,
        o dentro l'indirizzo completo."""
        if known := self.exact.get(" ".join(value.split()).casefold()):
            return known
        texts = {str(text): field_id for field_id, text in self.by_hand.items() if not isinstance(text, list)}
        for text in sorted(texts, key=len, reverse=True):
            value = _whole(text).sub(f"{{{{campo:{texts[text]}}}}}", value)
        return self.hide_names(value)

    def hide_schema(self, schema: dict[str, Any] | None) -> dict[str, Any] | None:
        """Lo schema con i valori iniziali come il modello legge quelli del modulo. Nell'estensione del browser sono quelli che i
        campi hanno adesso nella pagina, anche scritti a mano. Delle tabelle, che non compila, i valori non li legge."""
        if not schema or "fields" not in schema:
            return schema
        fields = []
        for field in schema["fields"]:
            if value := field.get("initial_value"):
                field_id = str(field.get("id"))
                hidden = self.hide_value(field_id, value)
                if hidden == value and sensitive(field_id) and as_text(value) != as_text(self.written.get(field_id)):
                    hidden = None  # non è il valore che c'è nello stato del modulo: nel dubbio non parte
                field = {**field, "initial_value": hidden}
            if field.get("fields"):
                field = {**field, "fields": [{**column, "initial_value": None} if column.get("initial_value") else column
                                             for column in field["fields"]]}
            fields.append(field)
        return {**schema, "fields": fields}

    def hide_messages(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        """Copie dei messaggi da mandare al modello: nella conversazione i valori restano quelli veri."""
        return [self._hide_message(message) for message in messages]

    def show(self, value: Any) -> Any:
        """Rimette i valori veri. Un segnaposto che non esiste resta com'è: set_field lo rifiuta."""
        if isinstance(value, list):
            return [self.show(item) for item in value]
        if isinstance(value, dict):
            return {key: self.show(item) for key, item in value.items()}
        if not isinstance(value, str):
            return value
        if (whole := PLACEHOLDER.fullmatch(value.strip())) and isinstance(self._real(whole), list):
            return self._real(whole)
        return PLACEHOLDER.sub(lambda match: self._written(self._real(match), match.group()), value)

    def show_message(self, answer: AIMessage) -> AIMessage:
        """La risposta del modello con i valori veri, nel testo e nei tool a cui servono."""
        calls = [{**call, "args": self.show(call["args"])} if call["name"] in NEED_VALUES else call
                 for call in answer.tool_calls]
        return answer.model_copy(update={"content": _each_text(answer.content, self.show), "tool_calls": calls})

    def _hide_file(self, file_name: str) -> str:
        for pattern, name in self.in_files:
            file_name = pattern.sub(lambda _, name=name: name, file_name)
        return file_name

    def _real(self, match: re.Match) -> Any:
        name = match.group(1).strip()
        return self.real.get(name.casefold(), self.found.get(name.upper(), self.form_values.get(name.casefold())))

    @staticmethod
    def _written(real: Any, otherwise: str) -> str:
        if real is None:
            return otherwise
        return ", ".join(map(str, real)) if isinstance(real, list) else real

    def _hide_message(self, message: AnyMessage) -> AnyMessage:
        if isinstance(message, ToolMessage):
            public = message.name not in PRIVATE_RESULTS
            return message.model_copy(update={"content": _each_text(
                message.content, lambda text: self._hide_result(text, public))})
        if not isinstance(message, AIMessage):
            # le istruzioni e lo schema del modulo sono testi nostri o di uniTicket, non dell'utente
            public = isinstance(message, SystemMessage)
            return message.model_copy(update={"content": _each_text(message.content, lambda text: self.hide(text, public))})
        calls = [{**call, "args": self._hide_args(call)} for call in message.tool_calls]
        return message.model_copy(update={
            "content": _each_text(message.content, lambda text: self.hide_names(text, public=True)), "tool_calls": calls})

    def _hide_args(self, call: dict) -> dict:
        args = call["args"]
        if call["name"] == "set_field" and "value" in args:
            return {**args, "value": self.hide_value(str(args.get("field_id")), args["value"])}
        if call["name"] == "remember" and isinstance(args.get("value"), str):
            return {**args, "value": self.hide_alone(args["value"])}
        if call["name"] == "suggest_follow_up_suggestions":
            return self._hide_all(args)
        return args

    def _hide_all(self, value: Any) -> Any:
        """Come `show` al contrario: ogni testo dentro liste e dizionari, come nei pulsanti di risposta."""
        if isinstance(value, list):
            return [self._hide_all(item) for item in value]
        if isinstance(value, dict):
            return {key: self._hide_all(item) for key, item in value.items()}
        return self.hide_names(value, public=True) if isinstance(value, str) else value

    def _hide_result(self, text: str, public: bool) -> str:
        """Il risultato di un tool. Quello di set_field dice il campo: il suo valore si nasconde come nel modulo, anche
        dentro il messaggio d'errore. Quello di remember dice il dato (`key`), non il campo."""
        result = _json(text)
        if isinstance(result, dict) and "key" in result and isinstance(result.get("value"), str):
            text = json.dumps({**result, "value": self.hide_alone(result["value"])}, ensure_ascii=False)
        if not isinstance(result, dict) or "field_id" not in result:
            return self.hide(text, public)
        for key in ("value", "current_value"):
            real = result.get(key)
            hidden = self.hide_value(str(result["field_id"]), real)
            if hidden != real:
                result = {name: hidden if name == key else item.replace(str(real), str(hidden))
                          if name in ("error", "warning") and isinstance(item, str) else item
                          for name, item in result.items()}
        return self.hide(json.dumps(result, ensure_ascii=False))


def _each_text(content: Any, change: Callable[[str], str]) -> Any:
    """Il contenuto di un messaggio, che è un testo o una lista di blocchi, con ogni testo cambiato."""
    if isinstance(content, str):
        return change(content)
    return [change(block) if isinstance(block, str)
            else {**block, "text": change(block["text"])} if isinstance(block, dict) and isinstance(block.get("text"), str)
            else block for block in content]


def split_open(text: str) -> tuple[str, str]:
    """Il testo che si può già mostrare e il pezzo da tenere, perché può essere l'inizio di un segnaposto."""
    start = text.rfind("{{")
    if start >= 0 and "}}" not in text[start:] and len(text) - start <= MAX_PLACEHOLDER:
        return text[:start], text[start:]
    # l'ultima graffa può essere la prima di due, o la prima delle due che chiudono (già presa sopra)
    return (text[:-1], "{") if text.endswith("{") else (text, "")

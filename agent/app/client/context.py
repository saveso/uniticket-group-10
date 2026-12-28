import json
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr
from pydantic.json_schema import SkipJsonSchema
from .api import UniTicketAPI
from ..agents.departments import departments_in
from ..privacy import profile_values

class TaxpayerData(BaseModel):
    model_config = ConfigDict(frozen=True)
    taxpayer_id: str = Field(description="The user's Italian tax code (codice fiscale)")
    date: str = Field(description="Date of birth")
    gender: Literal["male", "female"]
    province: str = Field(description="Birth province (provincia di nascita) abbreviation, or EE for a birthplace outside Italy.")
    city: str | None = Field(description="Municipality of birth (comune di nascita); null for a birthplace outside Italy.")
    country: str = Field(description="Country of birth")


class MemoryContext(BaseModel):
    model_config = ConfigDict(frozen=True)
    enabled: bool = False
    asked: bool = False
    values: dict[str, str] = Field(default_factory=dict)


# I dati ricordati da cui si ricava il dipartimento dell'utente.
DEPARTMENT_MEMORY = ("corso", "dipartimento", "struttura_di_afferenza")
# I dati ricordati che aiutano a trovare un modulo e non dicono chi è l'utente.
SEARCH_MEMORY = (*DEPARTMENT_MEMORY, "qualifica")


class UserContext(BaseModel):
    model_config = ConfigDict(frozen=True)
    first_name: str
    last_name: str
    email: str
    identifier: int | None = Field(description="University registration number (matricola) of the student or employee; null when unavailable.")
    is_employee: bool = Field(description="Whether the user is a university employee.")
    taxpayer_data: TaxpayerData | None = Field(default=None, description="Personal and birth information decoded from the user's Italian tax code.")
    memory: MemoryContext | None = Field(default=None, description=(
        "The assistant's memory: `enabled` says whether the user turned it on, `asked` whether the user was already "
        "asked about it, `values` the data the user asked to remember for the next forms (only when it is on): "
        "cellulare (phone), email_personale (personal email), indirizzo (home address), corso (degree course), "
        "dipartimento (department), carriera_precedente (previous career), matricola, codice_fiscale, data_di_nascita, "
        "luogo_di_nascita, struttura_di_afferenza (staff office or unit), qualifica (job title or role)."))
    # I dati riconosciuti nei testi di questa richiesta e il loro segnaposto (privacy.py): l'utente si crea a ogni messaggio.
    _found: dict[str, str] = PrivateAttr(default_factory=dict)
    # I valori del modulo nascosti al modello in questa richiesta, per rimetterli nella risposta.
    _form_values: dict[str, Any] = PrivateAttr(default_factory=dict)

    @property
    def found(self) -> dict[str, str]:
        return self._found

    @property
    def form_values(self) -> dict[str, Any]:
        return self._form_values

    @property
    def departments(self) -> list[str]:
        """I dipartimenti nei dati ricordati, più d'uno se non vanno d'accordo: "LM Scienze Storiche", "Dipartimento di Fisica"."""
        remembered = self.memory.values if self.memory else {}
        return departments_in(", ".join(remembered.get(key, "") for key in DEPARTMENT_MEMORY))

    def for_search(self) -> str:
        """Quello che il triage sa dell'utente: niente che dica chi è, perché per trovare un modulo non serve e il modello
        può essere un servizio esterno. Il profilo lo riceve solo chi compila il modulo (`as_context`)."""
        remembered = self.memory.values if self.memory else {}
        # se corso e dipartimento non vanno d'accordo non si sa quale vale: meglio chiederlo che cercare con uno a caso
        useful = SEARCH_MEMORY if len(self.departments) < 2 else [key for key in SEARCH_MEMORY if key not in DEPARTMENT_MEMORY]
        memory = {key: remembered[key] for key in useful if key in remembered}
        if len(self.departments) == 1:
            # dal solo corso il modello può sbagliare dipartimento: "Ingegneria Informatica (DeMaCS)"
            memory["dipartimento"] = self.departments[0]
        return json.dumps({"is_employee": self.is_employee, "memory": memory}, ensure_ascii=False)

    def as_context(self) -> str:
        """Il profilo per chi compila il modulo, con i segnaposto al posto dei dati che dicono chi è (privacy.py)."""
        data = with_placeholders(self)
        return json.dumps({
            name: {
                "value": value,
                "description": type(self).model_fields[name].description, # <-- Description will be passed to the agent, to help him understand che .... sono sti campi.
            } if type(self).model_fields[name].description is not None else value
            for name, value in data.items()
        }, ensure_ascii=False, indent=2)


def with_placeholders(user: UserContext) -> dict:
    data, hidden = user.model_dump(mode="json"), {name: f"{{{{{name}}}}}" for name in profile_values(user)}
    memory = (data["memory"] or {}).get("values") or {}
    for part, key, name in (
        (data, "first_name", "NOME"), (data, "last_name", "COGNOME"), (data, "email", "EMAIL"),
        (data, "identifier", "MATRICOLA"), (data["taxpayer_data"] or {}, "taxpayer_id", "CODICE_FISCALE"),
        (data["taxpayer_data"] or {}, "date", "DATA_DI_NASCITA"), (memory, "matricola", "MATRICOLA"),
        (memory, "codice_fiscale", "CODICE_FISCALE"), (memory, "data_di_nascita", "DATA_DI_NASCITA"),
        (memory, "cellulare", "CELLULARE"), (memory, "email_personale", "EMAIL_PERSONALE")):
        if part.get(key):  # un dato che manca resta vuoto: il modello lo deve chiedere
            part[key] = hidden.get(name, "")
    return data


class ConversationContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True, validate_default=True)

    uniticket: SkipJsonSchema[UniTicketAPI] # Il client serve a runtime, ma non è rappresentabile nello schema JSON per LangGraph.
    user: UserContext
    category_id: int | None = None
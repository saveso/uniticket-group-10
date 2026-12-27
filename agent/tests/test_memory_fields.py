from app.client.context import MemoryContext, TaxpayerData, UserContext
from app.forms.memory import memory_key, memory_note, to_remember

import pytest


@pytest.mark.parametrize("label, key", [
    ("Cellulare", "cellulare"), ("Recapito telefonico", "cellulare"),
    ("E-mail", "email_personale"), ("Email personale", "email_personale"),
    ("Indirizzo email istituzionale", None), ("E-mail istituto", None),
    ("Iscritto/a al corso di laurea:", "corso"), ("Corso di studio di appartenenza", "corso"),
    ("Corso di studio e ateneo precedente carriera", "carriera_precedente"), ("Anno di corso", None),
    ("Dipartimento", "dipartimento"), ("Dipartimento di afferenza", "struttura_di_afferenza"),
    ("Al direttore del dipartimento", None),
    ("Matricola", "matricola"), ("Matricola del tirocinante", None),
    ("Codice fiscale", "codice_fiscale"), ("Codice fiscale istituto", None),
    ("Data di nascita", "data_di_nascita"), ("Luogo e provincia di nascita", "luogo_di_nascita"),
    ("Indirizzo di residenza", "indirizzo"), ("Residente in", "indirizzo"), ("Provincia di residenza", None),
    ("Qualifica richiedente", "qualifica"), ("Oggetto", None),
])
def test_which_memory_item_a_field_asks_for(label, key):
    assert memory_key({"id": "x", "label": label}) == key


@pytest.mark.parametrize("label, value, key", [
    ("Struttura di appartenenza", "Dipartimento di Matematica e Informatica", "dipartimento"),
    ("Struttura di appartenenza", "Area Risorse Umane", None), ("Struttura di appartenenza", "", None),
    ("Cell / Tel / Email", "347 1234567", None), ("Telefono / email", "347 1234567", "cellulare"),
    ("Cell / Tel / Email", "mario@example.com", "email_personale"),
])
def test_when_the_name_of_the_field_is_not_enough_the_value_decides(label, value, key):
    assert memory_key({"id": "x", "label": label}, value) == key


def test_a_department_chosen_from_a_list_of_structures_is_remembered():
    """Come nel modulo del wifi, dove l'opzione inizia con un a capo e il telefono sta in un campo anche per l'email."""
    schema = {"fields": [{"id": "struttura_di_appartenenza", "label": "Struttura di appartenenza"},
                         {"id": "cell___tel___email", "label": "Cell / Tel / Email"}]}
    values = {"struttura_di_appartenenza": "\r\nDipartimento di Fisica", "cell___tel___email": "347 1234567"}

    assert to_remember(schema, values, user(MemoryContext(enabled=True, asked=True))) == [
        ("dipartimento", "Dipartimento di Fisica", "Struttura di appartenenza")]


SCHEMA = {"fields": [
    {"id": "codice_fiscale", "label": "Codice Fiscale"},
    {"id": "iscritto_al_corso", "label": "Iscritto al corso di laurea in"},
    {"id": "carriera", "label": "Corso di studio e ateneo precedente carriera"},
    {"id": "cellulare", "label": "Cellulare"},
    {"id": "email", "label": "Indirizzo e-mail"},
    {"id": "privacy", "label": "Dichiaro di aver letto"},
]}
# come nel test dal vivo: codice fiscale sbagliato, corso e carriera nuovi, cellulare già in memoria
VALUES = {"codice_fiscale": "RMNRDRR2132EC52T", "iscritto_al_corso": "Informatica",
          "carriera": "Laurea in informatica, Università della Calabria", "cellulare": "347 1234567",
          "email": "mario.rossi@unical.it", "privacy": True}


def user(memory, taxpayer=None):
    return UserContext(first_name="mario", last_name="rossi", email="mario.rossi@unical.it", identifier=None,
                       is_employee=False, taxpayer_data=taxpayer, memory=memory)


def test_memory_on_lists_the_new_data_of_the_form_and_nothing_else():
    memory = MemoryContext(enabled=True, asked=True, values={"cellulare": "3471234567"})

    assert to_remember(SCHEMA, VALUES, user(memory)) == [
        ("corso", "Informatica", "Iscritto al corso di laurea in"),
        ("carriera_precedente", "Laurea in informatica, Università della Calabria",
         "Corso di studio e ateneo precedente carriera"),
        # il cellulare con lo spazio è diverso da quello in memoria: si aggiorna
        ("cellulare", "347 1234567", "Cellulare"),
    ]
    note = memory_note(SCHEMA, VALUES, user(memory), {})
    assert "Call remember now" in note and "corso = Informatica" in note
    # già ricordati in questo turno: non si chiedono più
    assert [key for key, _, _ in to_remember(SCHEMA, VALUES, user(memory), {"corso": ["Informatica"], "cellulare": ["347"]})] == [
        "carriera_precedente"]


def test_a_piece_of_the_remembered_address_does_not_replace_it():
    # il modulo 73 chiede comune, provincia, CAP e via in campi separati: "Residente in" ha solo il comune
    schema = {"fields": [{"id": "residente_in", "label": "Residente in"}]}
    memory = MemoryContext(enabled=True, asked=True, values={"indirizzo": "Via Pietro Bucci 12, 87036 Rende (CS)"})
    assert to_remember(schema, {"residente_in": "Rende"}, user(memory)) == []
    # un indirizzo davvero nuovo si propone ancora
    assert to_remember(schema, {"residente_in": "Via Roma 5, Cosenza"}, user(memory)) == [
        ("indirizzo", "Via Roma 5, Cosenza", "Residente in")]


def test_a_valid_fiscal_code_is_listed_unless_the_profile_has_one():
    values = {**VALUES, "codice_fiscale": "rssmra02b14d086u"}
    memory = MemoryContext(enabled=True, asked=True)
    assert ("codice_fiscale", "RSSMRA02B14D086U", "Codice Fiscale") in to_remember(SCHEMA, values, user(memory))
    taxpayer = TaxpayerData(taxpayer_id="RSSMRA80A01H501U", date="1980-01-01", gender="male", province="RM",
                            city="Roma", country="Italia")
    assert "codice_fiscale" not in [key for key, _, _ in to_remember(SCHEMA, values, user(memory, taxpayer))]


def test_with_memory_off_the_question_is_asked_once_and_then_never():
    never_asked = memory_note(SCHEMA, VALUES, user(MemoryContext()), {})
    assert "never asked" in never_asked and "Sì, ricordali" in never_asked
    assert memory_note(SCHEMA, VALUES, user(MemoryContext(asked=True)), {}) == ""
    assert memory_note(SCHEMA, VALUES, user(None), {}) == ""


@pytest.mark.parametrize("labels, values, address", [
    # gli altri pezzi sono i campi subito dopo: la provincia di nascita, che sta prima, non c'entra
    (("Provincia", "Residente in", "Provincia di residenza", "CAP", "Via e Numero civico", "Cellulare"),
     ("RM", "Rende", "CS", 87036, "Via Popilia 12", "3471234567"), "Rende, CS, 87036, Via Popilia 12"),
    (("Indirizzo di residenza", "CAP", "Città", "Provincia"), ("Via Popilia 12", "87036", "", "CS"),
     "Via Popilia 12, 87036, CS"),
    # già scritti nel campo dell'indirizzo
    (("Indirizzo di residenza", "CAP", "Città"), ("Via Popilia 12, 87036 Rende (CS)", "87036", "Rende"),
     "Via Popilia 12, 87036 Rende (CS)"),
    (("Indirizzo di residenza", "Importo totale", "Città"), ("Via Popilia 12", "345,60", "Roma"), "Via Popilia 12"),
])
def test_the_address_to_remember_has_all_its_parts(labels, values, address):
    schema = {"fields": [{"id": str(n), "label": label, "type": "text"} for n, label in enumerate(labels)]}
    form = {str(n): value for n, value in enumerate(values)}
    note = memory_note(schema, form, user(MemoryContext(enabled=True, asked=True)), {})
    assert f"- indirizzo = {address} (field" in note
    # ricordato intero, non si propone di nuovo
    memory = MemoryContext(enabled=True, asked=True, values={"indirizzo": address, "cellulare": "3471234567"})
    assert memory_note(schema, form, user(memory), {}) == ""

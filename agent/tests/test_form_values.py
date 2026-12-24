"""I valori dei campi si provano da soli: i casi attraverso set_field sono in test_tools.py."""

import subprocess
import sys
from pathlib import Path

import pytest

from app.client.api import FormField
from app.forms.values import as_text, canonical_values, field_value, is_empty


def field(kind, **constraints):
    return FormField(id="campo", label="Campo", type=kind, required=True, constraints=constraints, initial_value=None)


def test_a_value_is_converted_to_what_the_browser_reads():
    date = field("date", input_formats=["%d/%m/%Y", "%Y-%m-%d"])
    choice = field("choice", choices=[{"value": " didattica", "label": "Didattica"}])

    assert field_value(date, "07/01/2027") == ("2027-01-07", None)
    assert field_value(choice, "didattica") == (" didattica", None)


@pytest.mark.parametrize("written", ["Area Impianti", "\r\nArea Impianti", "\\r\\nArea Impianti", "\\\\r\\\\nArea Impianti"])
def test_an_option_that_starts_with_a_line_break_is_recognised_however_the_model_writes_it(written):
    office = field("choice", choices=[{"value": "\r\nArea Impianti", "label": "\r\nArea Impianti"}, {"value": "Area Ricerca", "label": ""}])

    assert field_value(office, written) == ("\r\nArea Impianti", None)


def test_a_list_written_as_text_is_read_as_a_list():
    system = field("multiple_choice", choices=[{"value": " notebook", "label": ""}, {"value": "Mac OS", "label": ""}])

    assert field_value(system, '["notebook", "Mac OS"]') == ([" notebook", "Mac OS"], None)
    assert field_value(system, '["Amiga"]')[1]["allowed_values"]
    assert field_value(system, '[Mac OS')[1]["allowed_values"]


def test_a_value_the_form_cannot_take_comes_back_with_an_error():
    value, error = field_value(field("integer"), "tre")

    assert value == "tre"
    assert "numero intero" in error["error"]


@pytest.mark.parametrize("kind, reason", [("file", "allegato"), ("array", "tabella")])
def test_what_the_widget_cannot_write_is_left_to_the_user(kind, reason):
    _, error = field_value(field(kind), "qualcosa")

    assert reason in error["error"]


@pytest.mark.parametrize("value, empty", [(None, True), ("", True), ([], True), (False, True), (0, False), ("no", False)])
def test_only_a_field_without_an_answer_is_empty(value, empty):
    assert is_empty(value) is empty


def test_values_are_compared_as_the_browser_sends_them_back():
    assert as_text(True) == as_text("true")
    assert as_text([2, 1]) == as_text(["1", "2"])


def test_the_form_logic_does_not_need_langgraph():
    code = "import sys, app.forms.progress, app.forms.values; print([name for name in sys.modules if name.startswith('lang')])"
    agent = Path(__file__).resolve().parents[1]

    result = subprocess.run([sys.executable, "-c", code], cwd=agent, capture_output=True, text=True, check=True)

    assert result.stdout.strip() == "[]"


def test_canonical_values_write_the_options_as_the_schema_does():
    """Come nel modulo "Richiesta certificati - DISU": la pagina rimanda "\\n", lo schema e uniTicket hanno "\\r\\n"."""
    schema = {"fields": [
        {"id": "certificati:", "type": "multiple_choice", "constraints": {"choices": [
            {"value": "DECADENZA"}, {"value": "\r\nDECADENZA CON ANNI ACCADEMICI ED ESAMI"}]}},
        {"id": "ore", "type": "choice", "constraints": {"choices": [{"value": 9}, {"value": 10}]}},
        {"id": "nome", "type": "text", "constraints": {}},
    ]}
    values = {"certificati:": ["\nDECADENZA CON ANNI ACCADEMICI ED ESAMI", "DECADENZA"], "ore": "9",
              "nome": "\nMario", "altro": "x"}

    assert canonical_values(schema, values) == {
        "certificati:": ["\r\nDECADENZA CON ANNI ACCADEMICI ED ESAMI", "DECADENZA"],
        "ore": "9",
        "nome": "\nMario",
        "altro": "x",
    }

"""La memoria dell'assistente: spenta finché l'utente non la accende, visibile, cancellabile, solo dati previsti."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.middleware.csrf import CSRF_ALLOWED_CHARS
from django.test import TestCase, override_settings
from django.utils import timezone
from django.utils.crypto import get_random_string
from rest_framework.test import APIClient

from assistant.context import get_user_context
from assistant.memory import memory_context
from assistant.models import AssistantMemory


@override_settings(ROOT_URLCONF="assistant.urls")
class MemoryTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.user, self.other = users.create_user(username="mario"), users.create_user(username="lucia")
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        # come il widget, che lo prende dalla pagina: il token CSRF va mandato a ogni scrittura
        token = get_random_string(32, allowed_chars=CSRF_ALLOWED_CHARS)
        self.client.cookies[settings.CSRF_COOKIE_NAME] = token
        self.csrf = {"HTTP_X_CSRFTOKEN": token}

    def post(self, url, data):
        return self.client.post(url, data, format="json", **self.csrf)

    def test_memory_starts_off_and_nothing_can_be_remembered(self):
        self.assertEqual(self.client.get("/api/assistant/memory/").data, {"enabled": False, "asked": False, "values": []})

        response = self.post("/api/assistant/memory/values/", {"key": "cellulare", "value": "3471234567"})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(AssistantMemory.objects.get(user=self.user).values, {})

    def test_once_on_the_data_are_remembered_and_shown_with_their_name(self):
        self.assertTrue(self.post("/api/assistant/memory/", {"enabled": True}).data["enabled"])

        self.post("/api/assistant/memory/values/", {"key": "cellulare", "value": " 3471234567 "})
        response = self.post("/api/assistant/memory/values/", {"key": "corso", "value": "Informatica"})

        self.assertEqual(response.data, {"enabled": True, "asked": True, "values": [
            {"key": "cellulare", "label": "Numero di cellulare", "value": "3471234567"},
            {"key": "corso", "label": "Corso di studio", "value": "Informatica"},
        ]})

    def test_only_the_expected_data_and_not_too_long(self):
        self.post("/api/assistant/memory/", {"enabled": True})
        for data in ({"key": "password", "value": "x"}, {"key": "cellulare", "value": "1" * 301},
                     {"key": "cellulare", "value": "   "}):
            with self.subTest(data=data):
                self.assertEqual(self.post("/api/assistant/memory/values/", data).status_code, 400)

    def test_the_other_personal_data_too_and_the_fiscal_code_only_if_valid(self):
        self.post("/api/assistant/memory/", {"enabled": True})
        self.post("/api/assistant/memory/values/", {"key": "email_personale", "value": "mario.rossi@gmail.com"})
        response = self.post("/api/assistant/memory/values/", {"key": "codice_fiscale", "value": " rssmra02b14 d086u "})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([(item["key"], item["value"]) for item in response.data["values"]],
                         [("email_personale", "mario.rossi@gmail.com"), ("codice_fiscale", "RSSMRA02B14D086U")])
        wrong = self.post("/api/assistant/memory/values/", {"key": "codice_fiscale", "value": "RSSMRA02B14D086X"})
        self.assertEqual(wrong.status_code, 400)

    def test_turning_it_off_forgets_everything(self):
        self.post("/api/assistant/memory/", {"enabled": True})
        self.post("/api/assistant/memory/values/", {"key": "cellulare", "value": "3471234567"})

        response = self.post("/api/assistant/memory/", {"enabled": False})

        self.assertEqual(response.data, {"enabled": False, "asked": True, "values": []})

    def test_one_value_or_all_of_them_can_be_forgotten(self):
        self.post("/api/assistant/memory/", {"enabled": True})
        self.post("/api/assistant/memory/values/", {"key": "cellulare", "value": "3471234567"})
        self.post("/api/assistant/memory/values/", {"key": "corso", "value": "Informatica"})

        response = self.client.delete("/api/assistant/memory/values/cellulare/", **self.csrf)
        self.assertEqual([item["key"] for item in response.data["values"]], ["corso"])

        response = self.client.delete("/api/assistant/memory/", **self.csrf)
        self.assertEqual(response.data, {"enabled": True, "asked": True, "values": []})

    def test_writing_without_the_csrf_token_is_refused(self):
        self.assertEqual(self.client.post("/api/assistant/memory/", {"enabled": True}, format="json").status_code, 403)

    def test_each_user_sees_only_their_memory(self):
        AssistantMemory.objects.create(user=self.other, enabled=True, asked=True, values={"cellulare": "3330000000"})

        self.assertEqual(self.client.get("/api/assistant/memory/").data["values"], [])

    def test_after_a_year_without_use_the_data_are_deleted(self):
        AssistantMemory.objects.create(user=self.user, enabled=True, asked=True, values={"corso": "Informatica"},
                                       used_at=timezone.now() - timedelta(days=366))

        self.assertEqual(self.client.get("/api/assistant/memory/").data["values"], [])
        self.assertTrue(AssistantMemory.objects.get(user=self.user).enabled)

    def test_the_agent_receives_the_data_only_when_memory_is_on(self):
        AssistantMemory.objects.create(user=self.user, enabled=False, asked=True, values={"corso": "Informatica"})
        self.assertEqual(memory_context(self.user), {"enabled": False, "asked": True, "values": {}})

        AssistantMemory.objects.filter(user=self.user).update(enabled=True)
        request = type("Request", (), {"user": self.user})()
        self.assertEqual(get_user_context(request)["memory"],
                         {"enabled": True, "asked": True, "values": {"corso": "Informatica"}})

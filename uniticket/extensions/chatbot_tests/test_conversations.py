"""Riprendere l'ultima conversazione e rileggerne i messaggi; le conversazioni vecchie si cancellano."""

from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from assistant.models import AssistantThread

from .base import ProxyTestCase

AGENT_URL = "http://agent:8001/conversation"


@override_settings(ROOT_URLCONF="assistant.urls", ASSISTANT_AGENT_URL=AGENT_URL, ASSISTANT_CONVERSATION_DAYS=30)
class ConversationTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.user, self.other = users.create_user(username="mario"), users.create_user(username="lucia")
        self.client = APIClient()
        self.client.force_login(self.user)
        self.requests, self.agent_answer = [], httpx.Response(200, json={"messages": []})
        client_class = httpx.Client

        def create_client(**kwargs):
            return client_class(transport=httpx.MockTransport(self.handle_request), **kwargs)

        patcher = patch("assistant.thread.httpx.Client", side_effect=create_client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def handle_request(self, request):
        self.requests.append(request)
        return self.agent_answer

    def thread(self, user=None, days_ago=0):
        thread = AssistantThread.objects.create(user=user or self.user)
        AssistantThread.objects.filter(pk=thread.pk).update(updated_at=timezone.now() - timedelta(days=days_ago))
        return thread

    def test_the_most_recently_used_conversation_is_resumed(self):
        self.thread(days_ago=3)
        recent = self.thread(days_ago=1)
        self.thread(user=self.other)

        response = self.client.get("/api/assistant/thread/current/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"thread_id": str(recent.id)})

    def test_without_a_recent_conversation_there_is_nothing_to_resume(self):
        self.thread(user=self.other)

        response = self.client.get("/api/assistant/thread/current/")

        self.assertEqual(response.status_code, 404)

    def test_conversations_not_used_for_30_days_are_deleted(self):
        old, kept = self.thread(days_ago=31), self.thread(days_ago=29)
        someone_else = self.thread(user=self.other, days_ago=40)

        response = self.client.get("/api/assistant/thread/current/")

        self.assertEqual(response.data, {"thread_id": str(kept.id)})
        self.assertFalse(AssistantThread.objects.filter(pk=old.pk).exists())
        # quelle degli altri si cancellano quando tornano loro
        self.assertTrue(AssistantThread.objects.filter(pk=someone_else.pk).exists())

    def test_a_new_conversation_also_deletes_the_old_ones(self):
        old = self.thread(days_ago=31)

        response = self.client.post("/api/assistant/thread/new/")

        self.assertEqual(response.status_code, 201)
        self.assertFalse(AssistantThread.objects.filter(pk=old.pk).exists())

    def test_the_messages_are_read_from_the_agent_and_only_well_formed_ones_pass(self):
        thread = self.thread()
        card = {"type": "tool", "id": "c1", "name": "suggest_tickets", "result": '{"tickets": []}'}
        self.agent_answer = httpx.Response(200, json={"messages": [
            {"id": "u1", "role": "user", "text": "Vorrei il certificato"},
            {"id": "a1", "role": "assistant", "parts": [
                card, {"type": "text", "text": "Ciao Mario!"},
                {"type": "tool", "id": "c2", "name": "set_field", "result": {"non": "una stringa"}},
                {"type": "immagine", "url": "x"},
            ]},
            {"id": "a2", "role": "assistant", "parts": [{"type": "altro"}]},
            {"id": "s1", "role": "system", "text": "istruzioni"},
            {"role": "user", "text": "senza id"},
        ]})

        response = self.client.get(f"/api/assistant/thread/{thread.id}/messages/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"messages": [
            {"id": "u1", "role": "user", "text": "Vorrei il certificato"},
            {"id": "a1", "role": "assistant", "parts": [card, {"type": "text", "text": "Ciao Mario!"}]},
        ]})
        self.assertEqual(str(self.requests[0].url), f"{AGENT_URL}/{thread.id}/messages")

    def test_someone_elses_conversation_cannot_be_read(self):
        for thread_id in (self.thread(user=self.other).id, uuid4()):
            with self.subTest(thread_id=thread_id):
                response = self.client.get(f"/api/assistant/thread/{thread_id}/messages/")
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.requests, [])

    def test_an_agent_that_does_not_answer_well_gives_an_error_without_details(self):
        thread = self.thread()
        for answer, expected in ((httpx.Response(500, text="traceback segreto"), 502),
                                 (httpx.Response(200, text="non json"), 502),
                                 (httpx.Response(200, json={"altro": 1}), 502)):
            with self.subTest(expected=expected, body=answer.text[:20]):
                self.agent_answer = answer
                response = self.client.get(f"/api/assistant/thread/{thread.id}/messages/")
                self.assertEqual(response.status_code, expected)
                self.assertNotIn("segreto", response.content.decode())
        with patch.object(self, "handle_request", side_effect=httpx.ConnectError("offline")):
            self.assertEqual(self.client.get(f"/api/assistant/thread/{thread.id}/messages/").status_code, 503)


class ProxyTouchTests(ProxyTestCase):
    def test_each_message_marks_the_conversation_as_used(self):
        AssistantThread.objects.filter(pk=self.thread.pk).update(updated_at=timezone.now() - timedelta(days=10))

        self.assertEqual(self.post().status_code, 200)

        self.thread.refresh_from_db()
        self.assertLess(timezone.now() - self.thread.updated_at, timedelta(minutes=1))

"""Le conversazioni con l'assistente: crearne una, riprendere l'ultima, rileggerne i messaggi.

Ogni conversazione ha un proprietario: solo lui la riprende e ne rilegge i messaggi, che l'agente tiene salvati.
Una conversazione non usata da CONVERSATION_DAYS giorni (30 di default) si cancella, come fa l'agente con i suoi messaggi.
"""

import logging
import os
from datetime import timedelta

import httpx
from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AssistantThread

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 30
ROLES = ("user", "assistant")


def conversation_days() -> int:
    """Dopo quanti giorni senza uso una conversazione si cancella."""
    raw = getattr(settings, "ASSISTANT_CONVERSATION_DAYS", None) or os.environ.get("CONVERSATION_DAYS") or DEFAULT_DAYS
    return max(1, int(raw))


def recent_threads(user):
    """Le conversazioni dell'utente dalla più recente; quelle non usate da troppo tempo si cancellano qui."""
    cutoff = timezone.now() - timedelta(days=conversation_days())
    AssistantThread.objects.filter(user=user, updated_at__lt=cutoff).delete()
    return AssistantThread.objects.filter(user=user).order_by("-updated_at")


class CreateThreadView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        recent_threads(request.user)
        thread = AssistantThread.objects.create(
            user=request.user,
        )

        return Response(
            {"thread_id": str(thread.id)},
            status=status.HTTP_201_CREATED,
        )


class CurrentThreadView(APIView):
    """L'ultima conversazione dell'utente, se è recente: il widget la riprende invece di aprirne una nuova."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        thread = recent_threads(request.user).first()
        if thread is None:
            return Response({"detail": "No recent conversation"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"thread_id": str(thread.id)})


def shown_part(part) -> dict | None:
    """Un pezzo di un turno dell'assistente, se è ben fatto: un testo, oppure la card di un tool con il suo risultato."""
    if not isinstance(part, dict):
        return None
    if part.get("type") == "text" and isinstance(part.get("text"), str):
        return {"type": "text", "text": part["text"]}
    if part.get("type") == "tool" and all(isinstance(part.get(key), str) for key in ("id", "name", "result")):
        return {"type": "tool", "id": part["id"], "name": part["name"], "result": part["result"]}
    return None


def shown_messages(data) -> list[dict]:
    """I messaggi come li manda l'agente, solo quelli ben fatti.

    Dell'utente l'id e il testo; di un turno dell'assistente l'id e i suoi pezzi, testi e card dei tool.
    """
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list):
        raise ValueError("risposta dell'agente senza messaggi")
    shown = []
    for item in messages:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item.get("role") not in ROLES:
            continue
        if item["role"] == "user" and isinstance(item.get("text"), str):
            shown.append({"id": item["id"], "role": "user", "text": item["text"]})
        elif item["role"] == "assistant" and isinstance(item.get("parts"), list):
            parts = [part for part in map(shown_part, item["parts"]) if part]
            if parts:
                shown.append({"id": item["id"], "role": "assistant", "parts": parts})
    return shown


class ThreadMessagesView(APIView):
    """I messaggi di una conversazione dell'utente, letti dall'agente: il widget li mostra quando la riprende."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, thread_id):
        if not AssistantThread.objects.filter(id=thread_id, user=request.user).exists():
            raise PermissionDenied("Thread not found or access denied")
        url = f"{settings.ASSISTANT_AGENT_URL.rstrip('/')}/{thread_id}/messages"
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0), follow_redirects=False) as client:
                upstream = client.get(url, cookies={settings.SESSION_COOKIE_NAME: request.session.session_key})
        except httpx.RequestError:
            logger.exception("Agent messages request failed (thread_id=%s)", thread_id)
            return Response({"detail": "Agent unavailable"}, status=503)
        try:
            if upstream.status_code != 200:
                raise ValueError(f"status {upstream.status_code}")
            messages = shown_messages(upstream.json())
        except ValueError:
            logger.error("Agent messages rejected (thread_id=%s, status=%s)", thread_id, upstream.status_code)
            return Response({"detail": "Invalid agent response"}, status=502)
        return Response({"messages": messages})

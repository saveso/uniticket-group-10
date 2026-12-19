import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class AssistantThread(models.Model):
    """Associate an assistant conversation with its owner.

    Django creates the conversation ID and checks ownership before forwarding
    requests to the agent. Messages and agent state are stored separately.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_threads",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # l'ultimo messaggio: il widget riprende la conversazione più recente, e dopo 30 giorni senza uso si cancella
    updated_at = models.DateTimeField(default=timezone.now, db_index=True)


class AssistantMemory(models.Model):
    """I dati che l'utente ha chiesto all'assistente di ricordare per i prossimi moduli.

    Spenta finché l'utente non dice di sì; spegnerla cancella tutto. `values` ha solo le chiavi di memory.KEYS.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_memory",
    )
    enabled = models.BooleanField(default=False)
    # la domanda in chat ("vuoi che ricordi i tuoi dati?") è già stata fatta: non si ripete
    asked = models.BooleanField(default=False)
    values = models.JSONField(default=dict, blank=True)
    # l'ultima volta che i dati sono serviti: dopo un anno senza uso si cancellano
    used_at = models.DateTimeField(default=timezone.now)

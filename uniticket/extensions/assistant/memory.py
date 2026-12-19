"""La memoria dell'assistente: i dati che l'utente gli chiede di ricordare per i prossimi moduli.

Solo i dati personali dell'utente che i moduli chiedono spesso (KEYS), mai testi di documenti né dati di altri. È spenta finché l'utente non dice di sì, nella chat o nelle impostazioni del widget; spegnerla cancella
tutto. I dati si vedono e si cancellano uno per uno dalle impostazioni, e dopo un anno senza uso si cancellano da soli.

Chi scrive è sempre il browser, con il token CSRF: anche quando l'assistente decide di ricordare un dato, lo salva il
widget, come fa con i valori dei campi. L'agente li riceve con il contesto dell'utente.
"""

from datetime import timedelta

from codicefiscale import codicefiscale
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AssistantMemory

# Le chiavi che si possono ricordare, con il nome che vede l'utente: i dati personali che i moduli chiedono più spesso
# (contati sui campi dei moduli attivi, 19/12). Matricola, codice fiscale ed email istituzionale li ha già il profilo di
# uniTicket, che vale sempre di più: la memoria li copre solo per chi non li ha. Restano fuori l'anno di corso, che
# cambia ogni anno, e l'IBAN, dato finanziario chiesto da pochissimi moduli.
KEYS = {
    "cellulare": "Numero di cellulare",
    "email_personale": "Email personale",
    "indirizzo": "Indirizzo di residenza",
    "corso": "Corso di studio",
    "dipartimento": "Dipartimento",
    "carriera_precedente": "Carriera precedente (corso e ateneo)",
    "matricola": "Matricola",
    "codice_fiscale": "Codice fiscale",
    "data_di_nascita": "Data di nascita",
    "luogo_di_nascita": "Luogo di nascita",
    "struttura_di_afferenza": "Struttura o ufficio di afferenza",
    "qualifica": "Qualifica o ruolo",
}
MAX_VALUE = 300
RETENTION = timedelta(days=365)
# ogni quanto si segna che la memoria è stata usata: non a ogni messaggio
TOUCH_EVERY = timedelta(days=1)


def memory_of(user) -> AssistantMemory:
    """La memoria dell'utente; se non è servita da un anno i suoi dati si cancellano qui."""
    memory, _ = AssistantMemory.objects.get_or_create(user=user)
    if memory.values and timezone.now() - memory.used_at > RETENTION:
        memory.values = {}
        memory.save(update_fields=["values"])
    return memory


def memory_context(user) -> dict:
    """Quello che l'agente sa della memoria: se è accesa, se ha già chiesto, e i dati se è accesa."""
    memory = memory_of(user)
    now = timezone.now()
    if memory.enabled and memory.values and now - memory.used_at > TOUCH_EVERY:
        memory.used_at = now
        memory.save(update_fields=["used_at"])
    return {
        "enabled": memory.enabled,
        "asked": memory.asked,
        "values": {key: value for key, value in memory.values.items() if key in KEYS} if memory.enabled else {},
    }


def memory_view(memory: AssistantMemory) -> dict:
    """La memoria come la mostrano le impostazioni del widget."""
    return {
        "enabled": memory.enabled,
        "asked": memory.asked,
        "values": [{"key": key, "label": KEYS[key], "value": memory.values[key]}
                   for key in KEYS if key in memory.values],
    }


class SwitchSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class ValueSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=list(KEYS))
    value = serializers.CharField(max_length=MAX_VALUE, trim_whitespace=True)

    def validate(self, data):
        # un codice fiscale sbagliato finirebbe in tutti i moduli dopo: si ricorda solo se è valido
        if data["key"] == "codice_fiscale":
            code = "".join(data["value"].split()).upper()
            if not codicefiscale.is_valid(code):
                raise serializers.ValidationError({"value": "Codice fiscale non valido."})
            data["value"] = code
        return data


class MemoryView(APIView):
    """GET: la memoria dell'utente. POST {"enabled"}: accenderla o spegnerla. DELETE: dimenticare tutto."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(memory_view(memory_of(request.user)))

    def post(self, request):
        body = SwitchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        memory = memory_of(request.user)
        memory.enabled, memory.asked = body.validated_data["enabled"], True
        if not memory.enabled:
            memory.values = {}  # spegnerla vuol dire dimenticare
        memory.used_at = timezone.now()
        memory.save()
        return Response(memory_view(memory))

    def delete(self, request):
        memory = memory_of(request.user)
        memory.values = {}
        memory.save(update_fields=["values"])
        return Response(memory_view(memory))


class MemoryValueView(APIView):
    """POST {"key", "value"}: ricordare un dato, solo a memoria accesa. DELETE /<key>/: dimenticarlo."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        body = ValueSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        memory = memory_of(request.user)
        if not memory.enabled:
            return Response({"detail": "La memoria è spenta."}, status=status.HTTP_409_CONFLICT)
        memory.values = {**memory.values, body.validated_data["key"]: body.validated_data["value"]}
        memory.used_at = timezone.now()
        memory.save(update_fields=["values", "used_at"])
        return Response(memory_view(memory))

    def delete(self, request, key):
        memory = memory_of(request.user)
        if key in memory.values:
            memory.values = {name: value for name, value in memory.values.items() if name != key}
            memory.save(update_fields=["values"])
        return Response(memory_view(memory))

"""Il testo di un documento che l'utente dà all'assistente per compilare un modulo.

Il file si legge e si butta: non si salva da nessuna parte e non diventa un allegato del ticket. Torna solo il
testo, che il widget manda all'agente come dato del modulo, non come messaggio. Per ora solo PDF con testo:
una scansione non ha testo da estrarre (servirebbe l'OCR).
"""

import logging
import re

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 30
# Oltre questa lunghezza il testo non entra bene nel contesto del modello, e il guardrail lo legge male.
MAX_CHARS = 20000
# Meno di così è una scansione o un PDF fatto solo di immagini.
MIN_CHARS = 20
MAX_NAME = 120


def clean(text: str) -> str:
    """Il testo senza righe vuote ripetute e spazi in fondo alle righe."""
    lines = [line.rstrip() for line in text.replace("\r", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def problem(status: int, detail: str) -> Response:
    return Response({"detail": detail}, status=status)


class DocumentTextView(APIView):
    """`POST /api/assistant/document/` con il campo `file`: risponde con nome, pagine e testo del PDF."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            return problem(400, "Nessun file ricevuto.")
        if upload.size > MAX_BYTES:
            return problem(413, "Il file è troppo grande: al massimo 10 MB.")
        if upload.read(5) != b"%PDF-":
            return problem(415, "Per ora posso leggere solo documenti PDF.")
        upload.seek(0)
        try:
            reader = PdfReader(upload)
            if reader.is_encrypted and not reader.decrypt(""):
                return problem(422, "Il PDF è protetto da password: non posso leggerlo.")
            if len(reader.pages) > MAX_PAGES:
                return problem(413, f"Il PDF ha troppe pagine: al massimo {MAX_PAGES}.")
            text = clean("\n\n".join(page.extract_text() or "" for page in reader.pages))
        except (PdfReadError, ValueError, KeyError, TypeError):
            logger.warning("PDF non leggibile (utente %s)", request.user.pk, exc_info=True)
            return problem(422, "Non riesco a leggere questo PDF.")
        if len(text) < MIN_CHARS:
            return problem(422, "Il PDF non contiene testo, forse è una scansione: per ora leggo solo PDF con testo.")
        if len(text) > MAX_CHARS:
            return problem(413, "Il documento è troppo lungo: usa un PDF più breve o solo le pagine che servono.")
        name = " ".join(str(upload.name).split())[:MAX_NAME]
        return Response({"name": name, "pages": len(reader.pages), "text": text})

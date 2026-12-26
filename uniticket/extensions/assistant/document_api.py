import logging

from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .document import MAX_BYTES, Unreadable, read_upload

logger = logging.getLogger(__name__)


class DocumentTextView(APIView):
    """`POST /api/assistant/document/` con il campo `file`: risponde con nome, pagine, testo e se è servito l'OCR."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"detail": "Nessun file ricevuto."}, status=400)
        try:
            return Response(read_upload(str(upload.name), upload.read(MAX_BYTES + 1)))
        except Unreadable as error:
            if error.status == 422:
                logger.info("Documento non letto (utente %s): %s", request.user.pk, error.detail)
            return Response({"detail": error.detail}, status=error.status)

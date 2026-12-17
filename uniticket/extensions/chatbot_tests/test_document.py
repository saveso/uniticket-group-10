"""Testo dei documenti: il PDF si legge e non si salva, e torna solo il testo."""

import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from pypdf import PdfReader, PdfWriter
from rest_framework.test import APIClient
from weasyprint import HTML

from assistant import document

URL = "/api/assistant/document/"
CONTRACT = "Contratto di assegno di ricerca. Titolare: prof. Aldo Ferri. Dal 07/01/2027 al 31/12/2027."


def pdf(html: str, pages: int = 1) -> bytes:
    return HTML(string="".join(f"<p style=\"page-break-after: always\">{html}</p>" for _ in range(pages))).write_pdf()


def scan() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (400, 400), "white").save(buffer, "PDF")
    return buffer.getvalue()


def locked() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(CONTRACT))))
    writer.encrypt("segreta")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@override_settings(ROOT_URLCONF="assistant.urls")
class DocumentTextTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="document-user")
        self.client = APIClient()
        self.client.force_login(self.user)

    def send(self, content: bytes, name="contratto.pdf", client=None):
        upload = SimpleUploadedFile(name, content, content_type="application/pdf")
        return (client or self.client).post(URL, {"file": upload}, format="multipart")

    def test_the_text_of_a_pdf_comes_back_with_its_name_and_pages(self):
        response = self.send(pdf(CONTRACT), name="  contratto   firmato.pdf ")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["name"], "contratto firmato.pdf")
        self.assertEqual(response.json()["pages"], 1)
        self.assertIn("Titolare: prof. Aldo Ferri", response.json()["text"])

    def test_only_logged_in_users_can_send_a_document(self):
        response = self.send(pdf(CONTRACT), client=APIClient())

        self.assertIn(response.status_code, (401, 403))

    def test_the_browser_must_send_the_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.user)

        response = self.send(pdf(CONTRACT), client=client)

        self.assertEqual(response.status_code, 403)

    def test_a_file_that_is_not_a_pdf_is_refused_even_with_a_pdf_name(self):
        response = self.send(b"Titolare: prof. Aldo Ferri", name="contratto.pdf")

        self.assertEqual(response.status_code, 415)

    def test_a_scan_without_text_says_so(self):
        response = self.send(scan())

        self.assertEqual(response.status_code, 422)
        self.assertIn("scansione", response.json()["detail"])

    def test_a_pdf_with_a_password_says_so(self):
        response = self.send(locked())

        self.assertEqual(response.status_code, 422)
        self.assertIn("password", response.json()["detail"])

    def test_a_broken_pdf_is_refused_without_an_error_page(self):
        response = self.send(b"%PDF-1.7 rotto")

        self.assertEqual(response.status_code, 422)

    def test_too_many_pages_or_too_much_text_are_refused(self):
        pages = self.send(pdf(CONTRACT, pages=document.MAX_PAGES + 1))
        long = self.send(pdf("parola " * (document.MAX_CHARS // 6)))

        self.assertEqual(pages.status_code, 413)
        self.assertEqual(long.status_code, 413)

    def test_a_request_without_a_file_is_refused(self):
        response = self.client.post(URL, {}, format="multipart")

        self.assertEqual(response.status_code, 400)

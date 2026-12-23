"""Testo dei documenti: il PDF si legge e non si salva, e torna solo il testo. Scansioni e foto passano dall'OCR."""

import base64
import io
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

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


def pictures(html: str, pages: int = 1, dpi: int = 200) -> list[Image.Image]:
    """Le pagine di un PDF con testo come immagini: quello che darebbe uno scanner."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "documento.pdf"
        source.write_bytes(pdf(html, pages))
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(source), str(Path(folder) / "p")], check=True)
        return [Image.open(page).convert("RGB") for page in sorted(Path(folder).glob("p-*.png"))]


def scanned(html: str, pages: int = 1) -> bytes:
    """Un PDF fatto solo di immagini, senza testo."""
    images = pictures(html, pages)
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=200)
    return buffer.getvalue()


def stamped(content: bytes, stamp: str) -> bytes:
    """Il PDF con una riga di testo sopra ogni pagina, come il timbro del protocollo."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(content)))
    over = PdfReader(io.BytesIO(pdf(stamp))).pages[0]
    for page in writer.pages:
        page.merge_page(over)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def photo(html: str, kind: str = "JPEG", width: int | None = None, exif_turned: bool = False, tilt: float = 0) -> bytes:
    """Una foto del documento. Con exif_turned è salvata di lato, con l'EXIF che dice di girarla, come fanno i telefoni."""
    image = pictures(html)[0]
    if width:
        image = image.resize((width, round(image.height * width / image.width)))
    if tilt:
        image = image.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True, fillcolor="white")
    exif = Image.Exif()
    if exif_turned:
        image = image.rotate(90, expand=True)
        exif[0x0112] = 6  # Orientation: da girare di 90 gradi in senso orario
    buffer = io.BytesIO()
    image.save(buffer, kind, exif=exif)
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

    def test_a_file_that_is_not_a_pdf_or_a_photo_is_refused_whatever_its_name(self):
        response = self.send(b"Titolare: prof. Aldo Ferri", name="contratto.pdf")

        self.assertEqual(response.status_code, 415)

    def test_a_pdf_with_text_is_read_without_ocr(self):
        self.assertIs(self.send(pdf(CONTRACT)).json()["ocr"], False)

    def test_a_scanned_pdf_is_read_with_ocr(self):
        response = self.send(scanned(CONTRACT, pages=2), name="contratto-scansionato.pdf")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((response.json()["pages"], response.json()["ocr"]), (2, True))
        self.assertIn("prof. Aldo Ferri", response.json()["text"])
        self.assertEqual(response.json()["text"].count("07/01/2027"), 2)

    def test_a_scan_with_a_typed_stamp_is_read_with_ocr_and_keeps_the_stamp(self):
        response = self.send(stamped(scanned(f"<br><br><br>{CONTRACT}"), "Prot. n. 0012345 del 12/03/2026"))

        self.assertIs(response.json()["ocr"], True)
        self.assertIn("Prot. n. 0012345 del 12/03/2026", response.json()["text"])
        self.assertIn("prof. Aldo Ferri", response.json()["text"])

    def test_only_the_scanned_pages_of_a_mixed_pdf_go_through_ocr(self):
        writer = PdfWriter()
        for content in (pdf("Lettera di accompagnamento. " * 20), scanned(CONTRACT)):
            writer.append(io.BytesIO(content))
        buffer = io.BytesIO()
        writer.write(buffer)

        with mock.patch.object(document, "tesseract", return_value="testo della scansione") as ocr:
            text = self.send(buffer.getvalue()).json()["text"]

        ocr.assert_called_once()
        self.assertLess(text.index("Lettera di accompagnamento"), text.index("testo della scansione"))

    def test_a_pdf_with_text_is_never_refused_because_of_its_images(self):
        # slide con uno sfondo: sembrano scansioni con un timbro, ma il testo c'è già
        pages = document.MAX_OCR_PAGES + 2
        slides = stamped(scanned("sfondo", pages), "Obiettivi del corso")
        cases = {
            "troppe pagine": ({"return_value": "ocr"}, 2),
            "ocr non riuscito": ({"side_effect": document.Unreadable(503, "manca tesseract")}, pages),
        }
        for name, (ocr, not_read) in cases.items():
            with self.subTest(name), mock.patch.object(document, "tesseract", **ocr):
                response = self.send(slides)

                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["text"].count("Obiettivi del corso"), pages)
                self.assertEqual(response.json()["text"].count(document.NOT_READ), not_read)

    def test_a_short_letter_with_a_logo_is_not_a_scan(self):
        logo = io.BytesIO()
        Image.new("RGB", (1500, 1500), "navy").save(logo, "PNG")
        source = "data:image/png;base64," + base64.b64encode(logo.getvalue()).decode()

        self.assertIs(self.send(pdf(f'<img src="{source}" style="width: 150px"> {CONTRACT}')).json()["ocr"], False)

    def test_a_phone_photo_saved_as_a_huge_pdf_page_is_read(self):
        # molte app salvano la foto con un punto per pixel: a 300 punti per pollice sarebbero 200 milioni di pixel
        photo_page = io.BytesIO()
        pictures(CONTRACT, dpi=350)[0].save(photo_page, "PDF", resolution=72)

        response = self.send(photo_page.getvalue())

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("prof. Aldo Ferri", response.json()["text"])

    def test_a_photo_in_jpeg_or_png_is_read_with_ocr(self):
        for kind, name in (("JPEG", "contratto.jpg"), ("PNG", "contratto.png")):
            response = self.send(photo(CONTRACT, kind), name=name)

            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual((response.json()["name"], response.json()["pages"], response.json()["ocr"]), (name, 1, True))
            self.assertIn("prof. Aldo Ferri", response.json()["text"])

    def test_a_photo_taken_sideways_is_turned_as_the_phone_says_before_reading_it(self):
        response = self.send(photo(CONTRACT, exif_turned=True), name="contratto.jpg")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("prof. Aldo Ferri", response.json()["text"])

    def test_a_tilted_photo_is_straightened_before_reading_it(self):
        tilted = Image.open(io.BytesIO(photo(CONTRACT, tilt=4))).convert("L")

        self.assertEqual(document.skew(tilted), -4)
        self.assertEqual(document.skew(Image.open(io.BytesIO(photo(CONTRACT))).convert("L")), 0)
        response = self.send(photo(CONTRACT, tilt=4), name="contratto.jpg")
        self.assertIn("prof. Aldo Ferri", response.json()["text"])

    def test_a_small_picture_is_enlarged_before_reading_it(self):
        small = photo(CONTRACT, "PNG", width=900)

        with mock.patch.object(document, "tesseract", wraps=document.tesseract) as ocr:
            response = self.send(small, name="contratto.png")

        self.assertEqual(response.status_code, 200, response.content)
        read = Image.open(io.BytesIO(ocr.call_args.args[0]))
        self.assertEqual(max(read.size), document.MIN_IMAGE_SIDE)
        self.assertIn("Aldo Ferri", response.json()["text"])

    def test_a_scan_or_a_photo_without_text_says_so(self):
        blank = io.BytesIO()
        Image.new("RGB", (1200, 1600), "white").save(blank, "JPEG")

        for content in (scan(), blank.getvalue()):
            response = self.send(content)

            self.assertEqual(response.status_code, 422)
            self.assertIn("scansione o foto", response.json()["detail"])

    def test_a_long_scan_is_refused_before_reading_it(self):
        with mock.patch.object(document, "tesseract") as ocr:
            response = self.send(scanned(CONTRACT, pages=document.MAX_OCR_PAGES + 1))

        self.assertEqual(response.status_code, 413)
        self.assertIn("scansione", response.json()["detail"])
        ocr.assert_not_called()

    def test_a_broken_picture_is_refused_without_an_error_page(self):
        response = self.send(b"\x89PNG\r\n\x1a\n rotta", name="foto.png")

        self.assertEqual(response.status_code, 422)

    def test_without_tesseract_scans_are_refused_and_pdfs_with_text_still_work(self):
        # subprocess.run è lo stesso per tutti: le immagini di prova si fanno prima
        picture, text = photo(CONTRACT), pdf(CONTRACT)
        with mock.patch.object(document.subprocess, "run", side_effect=FileNotFoundError("tesseract")):
            refused = self.send(picture, name="contratto.jpg")
            read = self.send(text)

        self.assertEqual(refused.status_code, 503)
        self.assertIn("PDF con testo", refused.json()["detail"])
        self.assertEqual(read.status_code, 200)

    def test_a_scan_that_takes_too_long_is_given_up(self):
        picture = photo(CONTRACT)
        with mock.patch.object(document.subprocess, "run", side_effect=subprocess.TimeoutExpired("tesseract", 60)):
            response = self.send(picture, name="contratto.jpg")

        self.assertEqual(response.status_code, 422)
        self.assertIn("troppo tempo", response.json()["detail"])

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


class FiscalCodeTests(TestCase):
    def test_a_fiscal_code_misread_by_ocr_is_fixed_only_when_one_fix_is_valid(self):
        for read, fixed in (
            ("FRRGLIO3D58D086O", "FRRGLI03D58D086O"),  # O al posto di 0
            ("FRRGLI03D58D0860", "FRRGLI03D58D086O"),  # il carattere di controllo letto come 0
            ("PLLMRC01D186317W", "PLLMRC01D18G317W"),  # 6 al posto di G
            ("RSSMRA02B14D086U", "RSSMRA02B14D086U"),  # già valido: resta com'è
        ):
            self.assertEqual(document.fix_fiscal_code(read), fixed)

    def test_a_fiscal_code_with_too_many_doubts_is_left_as_read(self):
        for read in (
            "FRRGLIOSDS8D0860",  # due dubbi, tra cui il carattere di controllo: niente lo verificherebbe
            "FRRGLI03D58D086K",  # tutti i caratteri del tipo giusto, ma il controllo non torna: non si indovina
            "ABCDEFGHIJKLMNOP",  # non è un codice fiscale
            "0123456789012345",
        ):
            self.assertEqual(document.fix_fiscal_code(read), read)

    def test_only_text_read_with_ocr_is_corrected(self):
        misread = "codice fiscale FRRGLI03D58D0860, nata a Cosenza"
        with mock.patch.object(document, "scan_text", return_value=misread):
            scanned_text, _, _ = document.read(scanned("x"))

        self.assertIn("FRRGLI03D58D0860", document.read(pdf(misread))[0])
        self.assertIn("FRRGLI03D58D086O", scanned_text)

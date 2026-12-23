"""Il testo di un documento che l'utente dà all'assistente per trovare la richiesta adatta o compilare un modulo.

Il file si legge e si butta: non si salva da nessuna parte e non diventa un allegato del ticket. Torna solo il
testo, che il widget manda all'agente come dato, non come messaggio.

Un PDF con testo si legge direttamente. Una scansione (una pagina fatta di un'immagine, anche con un timbro di
protocollo scritto sopra come testo) o una foto in JPEG o PNG si legge con l'OCR di Tesseract, in italiano e in inglese: in quel caso la risposta lo dice (`ocr: true`), perché il
testo può avere errori di lettura. Prima della lettura ogni pagina si ingrandisce se è piccola e si raddrizza se è
storta; Tesseract usa una soglia locale (Sauvola), che regge la luce non uniforme delle foto. Un codice fiscale letto
con un errore tipico dell'OCR si corregge, ma solo quando la correzione è sicura.
"""

import io
import itertools
import logging
import re
import subprocess
import tempfile
from pathlib import Path

from codicefiscale import codicefiscale
from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError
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
# Su una pagina coperta da un'immagine, meno testo di così è un timbro di protocollo o il nome dell'app dello scanner.
STAMP_CHARS = 300
# Lo legge il modello, al posto di quello che l'OCR non ha letto in un PDF che ha anche del testo.
NOT_READ = "[Pagina con un'immagine non letta: qui può mancare del testo]"
MAX_NAME = 120

# L'OCR prende qualche secondo a pagina: una scansione più lunga di così la si scrive, o si mandano solo le pagine utili.
MAX_OCR_PAGES = 5
OCR_LANGUAGES = "ita+eng"
# 300 punti per pollice: la risoluzione per cui Tesseract è fatto.
OCR_DPI = 300
# Il lato lungo di un A3 a quella risoluzione, in pixel. Molte app salvano una foto come una pagina larga un metro: a 300
# punti per pollice sarebbe enorme, quindi una pagina più grande di un A3 si legge a una risoluzione più bassa.
MAX_PAGE_SIDE = 4961
OCR_SECONDS = 60
# Una foto più piccola di così ha lettere troppo piccole per Tesseract: si ingrandisce. Più grande di così si rifiuta.
MIN_IMAGE_SIDE = 2000
MAX_IMAGE_PIXELS = 50_000_000
# Una foto storta fino a 10 gradi si raddrizza, a mezzo grado.
MAX_SKEW = 10

# Codice fiscale: lettere ai posti 1-6, 9, 12 e 16 (il carattere di controllo), cifre agli altri, dove l'omocodia
# può mettere anche una di queste lettere. Le lettere e le cifre che l'OCR scambia più spesso.
FISCAL_CODE = re.compile(r"\b[A-Z0-9]{16}\b")
LETTER_PLACES = {0, 1, 2, 3, 4, 5, 8, 11, 15}
OMOCODE = set("LMNPQRSTUV")
AS_LETTER = {"0": "OQD", "1": "I", "2": "Z", "4": "A", "5": "S", "6": "G", "7": "T", "8": "B"}
AS_DIGIT = {"O": "0", "D": "0", "I": "1", "Z": "2", "A": "4", "G": "6", "B": "8"}

PDF = b"%PDF-"
IMAGES = {b"\x89PNG\r\n\x1a\n": "PNG", b"\xff\xd8\xff": "JPEG"}


class Unreadable(Exception):
    """Il documento non si può leggere: `status` e `detail` sono la risposta per l'utente."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def clean(text: str) -> str:
    """Il testo senza righe vuote ripetute e spazi in fondo alle righe."""
    lines = [line.rstrip() for line in text.replace("\r", "\n").replace("\f", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def problem(status: int, detail: str) -> Response:
    return Response({"detail": detail}, status=status)


def tesseract(image: bytes) -> str:
    """Il testo di un'immagine (PNG), letto da Tesseract."""
    try:
        result = subprocess.run(["tesseract", "-", "-", "-l", OCR_LANGUAGES, "--psm", "3", "-c", "thresholding_method=2"],
                                input=image, capture_output=True, timeout=OCR_SECONDS, check=True)
    except FileNotFoundError as error:
        logger.error("Tesseract non è installato: le scansioni non si possono leggere")
        raise Unreadable(503, "Per ora non posso leggere scansioni e foto: mandami un PDF con testo.") from error
    except subprocess.TimeoutExpired as error:
        raise Unreadable(422, "Leggere questa scansione richiede troppo tempo: scrivimi i dati, o manda un PDF con testo.") from error
    except subprocess.CalledProcessError as error:
        logger.warning("Tesseract non ha letto l'immagine: %s", error.stderr.decode(errors="replace")[-300:])
        raise Unreadable(422, "Non riesco a leggere questa immagine.") from error
    return result.stdout.decode("utf-8", errors="replace")


def fix_fiscal_code(code: str) -> str:
    """Un codice fiscale letto dall'OCR, corretto solo se la correzione è sicura; se no, com'è.

    Si cambiano solo i caratteri del tipo sbagliato per il loro posto (una cifra dove va una lettera, o il contrario),
    con lo scambio tipico dell'OCR, e solo se una sola delle prove dà un codice valido. Il carattere di controllo
    verifica il resto: se è anche lui da indovinare, si corregge solo quando è l'unico carattere sbagliato.
    """
    if codicefiscale.is_valid(code):
        return code
    doubts = []
    for place, char in enumerate(code):
        if place in LETTER_PLACES and char.isdigit():
            doubts.append([(place, letter) for letter in AS_LETTER.get(char, "")])
        elif place not in LETTER_PLACES and char.isalpha() and char not in OMOCODE:
            doubts.append([(place, digit) for digit in AS_DIGIT.get(char, "")])
    checked = all(place != 15 for options in doubts for place, _ in options)
    if not doubts or not all(doubts) or len(doubts) > 2 or (len(doubts) > 1 and not checked):
        return code
    valid = set()
    for choice in itertools.product(*doubts):
        candidate = list(code)
        for place, char in choice:
            candidate[place] = char
        if codicefiscale.is_valid("".join(candidate)):
            valid.add("".join(candidate))
    return valid.pop() if len(valid) == 1 else code


def correct(text: str) -> str:
    """Un testo letto dall'OCR, con i codici fiscali corretti dove è sicuro."""
    return FISCAL_CODE.sub(lambda match: fix_fiscal_code(match.group()), text)


def png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def skew(image: Image.Image) -> float:
    """Di quanti gradi girare la pagina perché le righe di testo siano orizzontali.

    Su una copia piccola si separa l'inchiostro dalla carta intorno (così la luce non conta), poi si prova ogni angolo:
    con le righe dritte il profilo orizzontale dell'inchiostro alterna più nettamente righe piene e spazi vuoti.
    """
    small = image.resize((800, max(1, round(image.height * 800 / image.width)))).filter(ImageFilter.MedianFilter(3))
    ink = ImageChops.subtract(small.filter(ImageFilter.MaxFilter(9)), small).point(lambda v: 255 if v > 40 else 0)
    best, best_score = 0.0, -1.0
    for half_degrees in range(-2 * MAX_SKEW, 2 * MAX_SKEW + 1):
        angle = half_degrees / 2
        rows = ink.rotate(angle, resample=Image.Resampling.NEAREST).resize((1, ink.height), Image.Resampling.BOX)
        profile = list(rows.get_flattened_data())
        score = sum((after - before) ** 2 for before, after in zip(profile, profile[1:]))
        if score > best_score:
            best, best_score = angle, score
    return best


def prepare(image: Image.Image) -> Image.Image:
    """Una pagina in scala di grigi pronta per Tesseract: abbastanza grande e dritta."""
    side = max(image.size)
    if side < MIN_IMAGE_SIDE:
        scale = MIN_IMAGE_SIDE / side
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    angle = skew(image)
    if angle:
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    return image


def image_text(content: bytes) -> str:
    """Il testo di una foto o di una scansione in JPEG o PNG."""
    try:
        with Image.open(io.BytesIO(content)) as opened:
            if opened.width * opened.height > MAX_IMAGE_PIXELS:
                raise Unreadable(413, "L'immagine è troppo grande: al massimo 50 megapixel.")
            # dritta come la vede chi l'ha scattata, in scala di grigi
            image = ImageOps.exif_transpose(opened).convert("L")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise Unreadable(422, "Non riesco ad aprire questa immagine.") from error
    return tesseract(png(prepare(image)))


def scan_text(content: bytes, number: int, longest: float) -> str:
    """Il testo della pagina `number` (da 1) di un PDF: diventa un'immagine e la legge Tesseract.

    `longest` è il lato più lungo della pagina, in punti (72 per pollice).
    """
    dpi = min(OCR_DPI, MAX_PAGE_SIDE * 72 / max(longest, 1))
    with tempfile.TemporaryDirectory(prefix="assistant-ocr-") as folder:
        source = Path(folder) / "documento.pdf"
        source.write_bytes(content)
        try:
            subprocess.run(["pdftoppm", "-f", str(number), "-l", str(number), "-r", str(dpi), "-gray", "-png",
                            "-singlefile", str(source), str(Path(folder) / "pagina")],
                           capture_output=True, timeout=OCR_SECONDS, check=True)
        except (FileNotFoundError, subprocess.SubprocessError) as error:
            logger.warning("pdftoppm non ha trasformato il PDF in immagini", exc_info=True)
            raise Unreadable(422, "Non riesco a leggere questo PDF.") from error
        with Image.open(Path(folder) / "pagina.png") as image:
            return tesseract(png(prepare(image.convert("L"))))


def page_text(page) -> tuple[str, bool]:
    """Il testo di una pagina e se è una scansione: le immagini la coprono per più di metà e il testo è al massimo un timbro."""
    covered = 0.0

    def measure(operator, _operands, matrix, _text_matrix):
        nonlocal covered
        if operator == b"Do":  # un'immagine si disegna in un quadrato di lato 1: la matrice dice quanto diventa grande
            covered += abs(matrix[0] * matrix[3] - matrix[1] * matrix[2])

    text = clean(page.extract_text(visitor_operand_before=measure) or "")
    return text, len(text) < STAMP_CHARS and covered > float(page.mediabox.width * page.mediabox.height) / 2


def pdf_text(content: bytes) -> tuple[str, int, bool]:
    """Testo, pagine e se è servito l'OCR."""
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable(422, "Il PDF è protetto da password: non posso leggerlo.")
        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise Unreadable(413, f"Il PDF ha troppe pagine: al massimo {MAX_PAGES}.")
        texts, scans = map(list, zip(*map(page_text, reader.pages))) if pages else ([], [])
        sides = [float(max(page.mediabox.width, page.mediabox.height)) for page in reader.pages]
    except (PdfReadError, ValueError, KeyError, TypeError) as error:
        logger.warning("PDF non leggibile", exc_info=True)
        raise Unreadable(422, "Non riesco a leggere questo PDF.") from error
    has_text = len("".join(texts)) >= MIN_CHARS
    if not has_text:
        scans = [True] * pages
        if pages > MAX_OCR_PAGES:
            raise Unreadable(413, f"Il PDF è una scansione di {pages} pagine: ne leggo al massimo {MAX_OCR_PAGES}. "
                                  "Manda solo le pagine che servono.")
    for done, index in enumerate(index for index, scan in enumerate(scans) if scan):
        # Il testo digitale resta sempre: è esatto, e la pagina può essere una slide con uno sfondo, non una scansione.
        try:
            texts[index] += "\n" + (correct(scan_text(content, index + 1, sides[index])) if done < MAX_OCR_PAGES else NOT_READ)
        except Unreadable:
            if not has_text:
                raise
            texts[index] += "\n" + NOT_READ
    return clean("\n\n".join(texts)), pages, any(scans)


def read(content: bytes) -> tuple[str, int, bool]:
    """Testo, pagine e se è servito l'OCR, per un PDF o una foto."""
    if content.startswith(PDF):
        text, pages, ocr = pdf_text(content)
    elif any(content.startswith(magic) for magic in IMAGES):
        text, pages, ocr = clean(correct(image_text(content))), 1, True
    else:
        raise Unreadable(415, "Posso leggere solo PDF e foto o scansioni in JPEG o PNG.")
    if len(text) < MIN_CHARS:
        # un PDF con meno testo di così passa sempre dall'OCR: qui si arriva solo da una scansione o da una foto
        raise Unreadable(422, "Non trovo testo da leggere in questa scansione o foto: prova con una più nitida e "
                              "dritta, o scrivimi i dati.")
    if len(text) > MAX_CHARS:
        raise Unreadable(413, "Il documento è troppo lungo: usa un PDF più breve o solo le pagine che servono.")
    return text, pages, ocr


class DocumentTextView(APIView):
    """`POST /api/assistant/document/` con il campo `file`: risponde con nome, pagine, testo e se è servito l'OCR."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            return problem(400, "Nessun file ricevuto.")
        if upload.size > MAX_BYTES:
            return problem(413, "Il file è troppo grande: al massimo 10 MB.")
        try:
            text, pages, ocr = read(upload.read())
        except Unreadable as error:
            if error.status == 422:
                logger.info("Documento non letto (utente %s): %s", request.user.pk, error.detail)
            return problem(error.status, error.detail)
        name = " ".join(str(upload.name).split())[:MAX_NAME]
        return Response({"name": name, "pages": pages, "text": text, "ocr": ocr})

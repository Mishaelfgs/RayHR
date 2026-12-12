"""Reading a document's text and splitting it into passages that can be cited.

PDF, Word (.docx) and plain-text files are read directly. Scanned PDF pages (an image
with no text layer) and PNG or JPEG images are read by text recognition on this server
(see ``ocr``) when it's available; their passages are marked as recognised, and pages
too unclear to trust aren't searched. Spreadsheets aren't read. Everything here runs in
the worker, never in a web request, with limits on pages, size and output so a hostile
file can only fail.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from app.core.config import get_settings
from app.knowledge import ocr

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = {"text/plain", "text/csv"}
IMAGES = {"image/png", "image/jpeg"}

MAX_PAGES = 500
MAX_CHARS = 2_000_000           # extracted text kept from one document
MAX_DOCX_XML = 25 * 1024 * 1024  # word/document.xml, uncompressed
MAX_PASSAGES = 2000
TARGET = 1000                    # characters a passage aims for...
HARD = 1600                      # ...and never exceeds
MIN_TEXT = 40                    # fewer readable characters than this: nothing to search
SCAN_TEXT = 25                   # a PDF page with less text than this and an image is a scan

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t ]+")
_NUMBERED = re.compile(r"^(\d+(\.\d+)*\.?|[A-Z]\.|section \d+|part [ivx\d]+)\s+\S", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_PAGE_NUMBER = re.compile(r"^(page\s+)?\d+(\s+(of|/)\s+\d+)?$", re.I)


class Unreadable(Exception):
    """The file has no text RayHR can read. The message says why, for HR to see.
    needs_ocr: it could be read once text recognition is available here."""

    def __init__(self, message: str, *, needs_ocr: bool = False) -> None:
        super().__init__(message)
        self.needs_ocr = needs_ocr


@dataclass
class Block:
    text: str
    heading: bool = False
    page: int | None = None
    ocr: bool = False        # recognised from an image of the page


@dataclass
class Passage:
    text: str
    heading: str | None
    page: int | None
    ocr: bool = False


@dataclass
class Extracted:
    blocks: list[Block]
    pages: int | None = None              # for PDFs
    ocr_pages: int = 0                    # pages whose text was recognised from an image
    ocr_confidence: int | None = None     # Tesseract's mean confidence in them, 0-100
    note: str | None = None               # pages that aren't searched, for HR to see
    needs_ocr: bool = False               # some pages wait for text recognition
    tried_ocr: bool = False
    scanned: list[int] = field(default_factory=list)


def _clean(text: str) -> str:
    return _SPACES.sub(" ", _CONTROL.sub(" ", text)).strip()


def _looks_like_heading(line: str) -> bool:
    if not line or len(line) > 90 or line.endswith((".", ",", ";", ":")):
        return False
    words = line.split()
    if len(words) > 12:
        return False
    if _NUMBERED.match(line) or (line.isupper() and any(c.isalpha() for c in line)):
        return True
    # Title Case: most words capitalised ("Annual Leave Entitlement").
    caps = sum(1 for w in words if w[:1].isupper() or not w[:1].isalpha())
    return len(words) <= 8 and caps == len(words)


def _lines_to_blocks(lines: list[str], page: int | None) -> list[Block]:
    """Lines of running text (a PDF page, a text file) into headings and paragraphs."""
    blocks: list[Block] = []
    para: list[str] = []

    def end_paragraph() -> None:
        if para:
            text = " ".join(para)
            text = re.sub(r"(\w)- (\w)", r"\1\2", text)  # words hyphenated across lines
            blocks.append(Block(text, page=page))
            para.clear()

    for raw in lines:
        line = _clean(raw)
        if not line:
            end_paragraph()
            continue
        if _PAGE_NUMBER.match(line):  # running footers such as "Page 3 of 12"
            continue
        marked = line.startswith("#")
        # PDFs often lose blank lines, so a heading may follow a finished sentence, or a
        # short line such as a title, directly.
        ended = bool(para) and para[-1].endswith((".", "!", "?", ":"))
        short = bool(para) and not ended and len(para[-1]) < 60
        if marked or ((not para or ended or short) and _looks_like_heading(line)):
            if short and len(para) == 1:  # a lone short line before a heading is a title
                blocks.append(Block(para.pop(), heading=True, page=page))
            end_paragraph()
            blocks.append(Block(line.lstrip("#").strip() if marked else line, heading=True,
                                page=page))
            continue
        para.append(line)
        if line.endswith((".", "!", "?", ":")) and len(" ".join(para)) > TARGET:
            end_paragraph()
    end_paragraph()
    return blocks


def _has_image(page) -> bool:  # noqa: ANN001 - a pypdf page
    try:
        return len(page.images) > 0
    except Exception:  # noqa: BLE001 - a damaged image list: treat the page as text
        return False


def _pdf(data: bytes) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("The PDF is password-protected. Upload a copy without a password.")
        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise Unreadable(f"The PDF has {pages} pages; the policy library reads up to "
                             f"{MAX_PAGES}.")
        result = Extracted([], pages)
        total = 0
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if len(text.strip()) < SCAN_TEXT and _has_image(page):
                result.scanned.append(number)  # an image of the page: recognise it
                continue
            total += len(text)
            if total > MAX_CHARS:
                break
            result.blocks += _lines_to_blocks(text.splitlines(), number)
        return result
    except Unreadable:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Unreadable(f"The PDF couldn't be read ({type(exc).__name__}). "
                         "Export it again and upload the new copy.") from None


def _docx(data: bytes) -> list[Block]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML:
                raise Unreadable("The Word document is too large to read.")
            xml = z.read(info)
            # Word never writes a DTD; one here could only be an entity-expansion attack.
            if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                raise Unreadable("The Word document couldn't be read safely.")
            root = ElementTree.fromstring(xml)
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise Unreadable("The Word document couldn't be read. Save it again as .docx "
                         "and upload the new copy.") from None
    blocks: list[Block] = []
    total = 0
    for p in root.iter(f"{_W}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag in (f"{_W}tab", f"{_W}br"):
                parts.append(" ")
        text = _clean("".join(parts))
        if not text:
            continue
        total += len(text)
        if total > MAX_CHARS:
            break
        style = p.find(f"{_W}pPr/{_W}pStyle")
        name = (style.get(f"{_W}val") or "") if style is not None else ""
        heading = name.lower().startswith(("heading", "title")) and len(text) <= 300
        blocks.append(Block(text, heading=heading))
    return blocks


def _text(data: bytes) -> list[Block]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return _lines_to_blocks(text[:MAX_CHARS].splitlines(), None)


def _pages(numbers: list[int]) -> str:
    return f"page {numbers[0]}" if len(numbers) == 1 else \
        "pages " + ", ".join(map(str, numbers[:-1])) + f" and {numbers[-1]}"


def _recognised(texts: list[ocr.PageText], result: Extracted) -> list[ocr.PageText]:
    """Keep the pages Tesseract is sure enough of; note the rest for HR."""
    result.tried_ocr = True
    minimum = get_settings().ocr_min_confidence
    kept = [t for t in texts if t.words and t.confidence >= minimum]
    unclear = [t for t in texts if t.words and t.confidence < minimum]
    words = sum(t.words for t in kept)
    if kept:
        result.ocr_pages = len(kept)
        result.ocr_confidence = round(sum(t.confidence * t.words for t in kept) / words)
    for t in kept:
        blocks = _lines_to_blocks(t.lines, t.page)
        for b in blocks:
            b.ocr = True
        result.blocks += blocks
    if unclear and kept or unclear and result.blocks:
        pages = [t.page for t in unclear if t.page]
        it, them = ("it isn't", "it") if len(pages) == 1 else ("they aren't", "them")
        result.note = (f"Text recognition couldn't read {_pages(pages)} clearly enough, so "
                       f"{it} searched. Upload a clearer scan to include {them}."
                       if pages else None)
    elif unclear:
        sure = round(sum(t.confidence * t.words for t in unclear) /
                     sum(t.words for t in unclear))
        raise Unreadable(f"The scan is too unclear to read reliably (text recognition was "
                         f"only {sure}% sure of its words). Upload a clearer scan, or a PDF "
                         "exported from the original document.")
    return kept


def _recognise_pdf(data: bytes, result: Extracted) -> None:
    scanned = result.scanned
    status = ocr.status()
    if not status.available:
        result.needs_ocr = True
        if sum(len(b.text) for b in result.blocks if not b.heading) < MIN_TEXT:
            raise Unreadable(f"No readable text was found: this looks like a scanned PDF. "
                             f"{status.reason} Upload a PDF exported from the original "
                             "document, or ask your administrator to set up text "
                             "recognition.", needs_ocr=True)
        verb = "is a scan" if len(scanned) == 1 else "are scans"
        result.note = (f"{_pages(scanned).capitalize()} {verb} and can't be searched yet. "
                       f"{status.reason}")
        return
    limit = get_settings().ocr_max_pages
    if len(scanned) > limit:
        raise Unreadable(f"The PDF has {len(scanned)} scanned pages; text recognition reads "
                         f"up to {limit} in one document. Split the scan, or upload a PDF "
                         "exported from the original document.")
    try:
        texts = ocr.read_pdf_pages(data, scanned)
    except ocr.OcrError as exc:
        raise Unreadable(f"The scanned pages couldn't be read. {exc}") from None
    _recognised(texts, result)
    result.blocks.sort(key=lambda b: b.page or 0)  # stable: each page keeps its order


def _image(data: bytes, content_type: str) -> Extracted:
    status = ocr.status()
    if not status.available:
        raise Unreadable(f"Images are read by text recognition. {status.reason}",
                         needs_ocr=True)
    try:
        text = ocr.read_image(data, content_type)
    except ocr.OcrError as exc:
        raise Unreadable(f"The image couldn't be read. {exc}") from None
    result = Extracted([])
    _recognised([text], result)
    return result


def extract(data: bytes, content_type: str) -> Extracted:
    """Blocks of text in reading order, with the page count for PDFs and what text
    recognition read."""
    if content_type == PDF:
        result = _pdf(data)
        if result.scanned:
            _recognise_pdf(data, result)
    elif content_type == DOCX:
        result = Extracted(_docx(data))
    elif content_type in TEXT:
        result = Extracted(_text(data))
    elif content_type in IMAGES:
        result = _image(data, content_type)
    else:
        raise Unreadable("RayHR reads text from PDF, Word (.docx) and text files, and from "
                         "PNG and JPEG images. Spreadsheets can't be searched.")
    if sum(len(b.text) for b in result.blocks if not b.heading) < MIN_TEXT:
        if result.tried_ocr:
            raise Unreadable("No readable text was found, even with text recognition. Upload "
                             "a clearer scan, or a PDF exported from the original document.")
        raise Unreadable("No readable text was found." + (
            " Upload a PDF exported from the original document." if content_type == PDF
            else ""))
    return result


def _pieces(text: str) -> list[str]:
    """A paragraph no longer than HARD, split at sentence ends where possible."""
    if len(text) <= HARD:
        return [text]
    out: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text):
        while len(sentence) > HARD:  # one enormous "sentence": cut it
            out += [current] if current else []
            current = ""
            out.append(sentence[:HARD])
            sentence = sentence[HARD:]
        if current and len(current) + 1 + len(sentence) > TARGET:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out


def passages(blocks: list[Block]) -> list[Passage]:
    """Group paragraphs into passages of about TARGET characters. Each passage keeps the
    heading it falls under and the page it starts on, for citations."""
    out: list[Passage] = []
    heading: str | None = None
    buf: list[str] = []
    page: int | None = None
    recognised = False

    def flush() -> None:
        nonlocal recognised
        if buf:
            out.append(Passage("\n\n".join(buf), heading, page, recognised))
            buf.clear()
        recognised = False

    for block in blocks:
        if block.heading:
            flush()
            heading = block.text[:300]
            continue
        for piece in _pieces(block.text):
            if buf and sum(len(b) + 2 for b in buf) + len(piece) > TARGET:
                flush()
            if not buf:
                page = block.page
            buf.append(piece)
            recognised = recognised or block.ocr
        if len(out) >= MAX_PASSAGES:
            break
    flush()
    return out[:MAX_PASSAGES]

"""Reading a document's text and splitting it into passages that can be cited.

PDF (with a text layer), Word (.docx) and plain-text files are read. Images, scanned
PDFs and spreadsheets aren't: RayHR has no OCR, and says so instead of guessing.
Everything here is deterministic and runs in the worker, never in a web request, with
limits on pages, size and output so a hostile file can only fail.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = {"text/plain", "text/csv"}

MAX_PAGES = 500
MAX_CHARS = 2_000_000           # extracted text kept from one document
MAX_DOCX_XML = 25 * 1024 * 1024  # word/document.xml, uncompressed
MAX_PASSAGES = 2000
TARGET = 1000                    # characters a passage aims for...
HARD = 1600                      # ...and never exceeds
MIN_TEXT = 40                    # fewer readable characters than this: nothing to search

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t ]+")
_NUMBERED = re.compile(r"^(\d+(\.\d+)*\.?|[A-Z]\.|section \d+|part [ivx\d]+)\s+\S", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_PAGE_NUMBER = re.compile(r"^(page\s+)?\d+(\s+(of|/)\s+\d+)?$", re.I)


class Unreadable(Exception):
    """The file has no text RayHR can read. The message says why, for HR to see."""


@dataclass
class Block:
    text: str
    heading: bool = False
    page: int | None = None


@dataclass
class Passage:
    text: str
    heading: str | None
    page: int | None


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


def _pdf(data: bytes) -> tuple[list[Block], int]:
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
        blocks: list[Block] = []
        total = 0
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_CHARS:
                break
            blocks += _lines_to_blocks(text.splitlines(), number)
        return blocks, pages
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


def extract(data: bytes, content_type: str) -> tuple[list[Block], int | None]:
    """Blocks of text in reading order, and the page count for PDFs."""
    pages = None
    if content_type == PDF:
        blocks, pages = _pdf(data)
    elif content_type == DOCX:
        blocks = _docx(data)
    elif content_type in TEXT:
        blocks = _text(data)
    else:
        raise Unreadable("RayHR reads text from PDF, Word (.docx) and text files. Images and "
                         "spreadsheets can't be searched.")
    if sum(len(b.text) for b in blocks if not b.heading) < MIN_TEXT:
        raise Unreadable("No readable text was found. A scanned PDF is an image of text, "
                         "which RayHR can't read: upload a PDF exported from the original "
                         "document instead.")
    return blocks, pages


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

    def flush() -> None:
        if buf:
            out.append(Passage("\n\n".join(buf), heading, page))
            buf.clear()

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
        if len(out) >= MAX_PASSAGES:
            break
    flush()
    return out[:MAX_PASSAGES]

"""Text recognition (OCR) for scanned PDFs and images, run on this server.

Nothing leaves RayHR: Poppler's ``pdftoppm`` draws a scanned page as an image and
Tesseract reads it, each as a separate process with a time limit, a memory limit where
``prlimit`` is available, and an environment holding nothing but what they need (no
credentials). A crash or hang in either is contained to that process.

Recognised text can contain misread characters. Each page comes back with Tesseract's
confidence in its words, so a page too unclear to trust isn't searched at all, and the
passages that are searched say they were recognised from a scan.
"""

import functools
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import get_settings

SCALE_TO = 3300            # longest side of a drawn page, in pixels (about 280 dpi on A4)
MAX_PIXELS = 40_000_000    # an image larger than this isn't read (a decompression bomb)
MEMORY_LIMIT = 2 * 1024 ** 3  # bytes each OCR process may use, where prlimit is available
LIST_TIMEOUT = 10


class OcrError(Exception):
    """Recognition couldn't finish: the message says why, for HR to see."""


@dataclass
class PageText:
    page: int | None
    lines: list[str]
    confidence: int          # Tesseract's mean confidence in the page's words, 0-100
    words: int = 0


@dataclass
class Availability:
    available: bool
    languages: list[str] = field(default_factory=list)
    reason: str | None = None  # why not, for HR to see


@functools.cache
def _status(enabled: bool, wanted: str) -> Availability:
    if not enabled:
        return Availability(False, reason="Text recognition (OCR) is turned off on this "
                                          "server (RAYHR_OCR_ENABLED).")
    missing = [tool for tool in ("tesseract", "pdftoppm") if shutil.which(tool) is None]
    if missing:
        return Availability(False, reason="Text recognition (OCR) isn't installed on this "
                                          f"server ({' and '.join(missing)} not found).")
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True,
                             timeout=LIST_TIMEOUT, env=_env(), check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return Availability(False, reason="Text recognition (OCR) is installed but doesn't "
                                          "start on this server.")
    installed = {line.strip() for line in out.splitlines()[1:] if line.strip()}
    languages = wanted.split("+")
    absent = [lang for lang in languages if lang not in installed]
    if absent:
        return Availability(False, reason="Text recognition (OCR) is missing the language "
                                          f"data for {', '.join(absent)} on this server.")
    return Availability(True, languages)


def status() -> Availability:
    """Whether scans can be read here. Checked once per process and setting."""
    s = get_settings()
    return _status(s.ocr_enabled, s.ocr_languages)


def _env() -> dict[str, str]:
    """Only what the tools need: never the server's credentials."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OMP_THREAD_LIMIT": "1",
           "LC_ALL": "C.UTF-8"}
    if os.environ.get("TESSDATA_PREFIX"):
        env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
    return env


def _limited(cmd: list[str], timeout: float) -> list[str]:
    prlimit = shutil.which("prlimit")
    if prlimit is None:
        return cmd
    return [prlimit, f"--as={MEMORY_LIMIT}", f"--cpu={int(timeout) + 5}", "--", *cmd]


def _run(cmd: list[str], timeout: float, what: str) -> str:
    try:
        done = subprocess.run(_limited(cmd, timeout), capture_output=True, timeout=timeout,
                              env=_env(), check=False)
    except subprocess.TimeoutExpired:
        raise OcrError(f"{what} took longer than {int(timeout)} seconds.") from None
    except OSError:
        raise OcrError(f"{what} couldn't start.") from None
    if done.returncode != 0:
        raise OcrError(f"{what} failed.")
    return done.stdout.decode("utf-8", "replace")


def _continues(lines: list[str], word: str) -> bool:
    """Tesseract sometimes starts a new paragraph mid-sentence, where a line wraps: keep a
    lowercase continuation of an unfinished sentence in the same paragraph."""
    return bool(lines and lines[-1] and lines[-1][-1] not in ".:;!?" and word[:1].islower())


def _tsv(tsv: str, page: int | None) -> PageText:
    """Tesseract's TSV output: words with their block, paragraph, line and confidence."""
    lines: list[str] = []
    current: tuple[str, str, str] | None = None
    para: tuple[str, str] | None = None
    words: list[str] = []
    weighted = chars = count = 0
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":  # level 5: a word
            continue
        text = cols[11].strip()
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if not text or conf < 0:
            continue
        key = (cols[2], cols[3], cols[4])
        if key != current:
            if words:
                lines.append(" ".join(words))
                words = []
            if para is not None and key[:2] != para and not _continues(lines, text):
                lines.append("")  # a new paragraph
            current, para = key, key[:2]
        words.append(text)
        weighted += conf * len(text)
        chars += len(text)
        count += 1
    if words:
        lines.append(" ".join(words))
    confidence = round(weighted / chars) if chars else 0
    return PageText(page, lines, confidence, count)


def _recognise(image: Path, page: int | None, timeout: float) -> PageText:
    s = get_settings()
    out = _run(["tesseract", str(image), "stdout", "-l", s.ocr_languages, "--psm", "3", "tsv"],
               timeout, "Text recognition")
    return _tsv(out, page)


class Deadline:
    """A document's whole time budget, shared by its pages."""

    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def left(self, per_step: float) -> float:
        remaining = self.end - time.monotonic()
        if remaining <= 1:
            raise OcrError("Reading the scan took too long. Upload a smaller file, or a PDF "
                           "exported from the original document.")
        return min(per_step, remaining)


def read_pdf_pages(data: bytes, pages: list[int]) -> list[PageText]:
    """Draw each of these pages (numbered from 1) and recognise its text."""
    s = get_settings()
    deadline = Deadline(s.ocr_document_timeout_seconds)
    out: list[PageText] = []
    with tempfile.TemporaryDirectory(prefix="rayhr-ocr-") as tmp:
        pdf = Path(tmp, "in.pdf")
        pdf.write_bytes(data)
        for number in pages:
            stem = Path(tmp, f"p{number}")
            _run(["pdftoppm", "-f", str(number), "-l", str(number), "-singlefile", "-gray",
                  "-scale-to", str(SCALE_TO), str(pdf), str(stem)],
                 deadline.left(s.ocr_page_timeout_seconds), f"Drawing page {number}")
            image = stem.with_suffix(".pgm")
            if not image.exists():
                raise OcrError(f"Page {number} couldn't be drawn.")
            out.append(_recognise(image, number, deadline.left(s.ocr_page_timeout_seconds)))
            image.unlink()
    return out


_JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height from a PNG or JPEG header, without decoding the image."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data.startswith(b"\xff\xd8"):
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                return None
            marker = data[i + 1]
            if marker == 0xFF:  # padding
                i += 1
                continue
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:  # no length
                i += 2
                continue
            length = int.from_bytes(data[i + 2:i + 4], "big")
            if marker in _JPEG_SOF:
                h = int.from_bytes(data[i + 5:i + 7], "big")
                w = int.from_bytes(data[i + 7:i + 9], "big")
                return w, h
            if length < 2:
                return None
            i += 2 + length
    return None


_SUFFIX = {"image/png": ".png", "image/jpeg": ".jpg"}


def read_image(data: bytes, content_type: str) -> PageText:
    size = image_size(data)
    if size is None or not all(size):
        raise OcrError("It isn't a PNG or JPEG file RayHR can open: save it again and "
                       "upload the new copy.")
    if size[0] * size[1] > MAX_PIXELS:
        raise OcrError(f"It's too large ({size[0]} × {size[1]} pixels): upload a smaller "
                       "copy.")
    s = get_settings()
    with tempfile.TemporaryDirectory(prefix="rayhr-ocr-") as tmp:
        image = Path(tmp, "in" + _SUFFIX.get(content_type, ".png"))
        image.write_bytes(data)
        return _recognise(image, None, min(s.ocr_page_timeout_seconds,
                                           s.ocr_document_timeout_seconds))


def self_test(enabled: bool, languages: str) -> tuple[bool, str]:
    """Draw and read a known sentence, as the preflight check does. (works, message)"""
    from app.services.pdf import render_text_pdf

    status = _status(enabled, languages)
    if not status.available:
        return False, status.reason or "Text recognition isn't available."
    pdf = render_text_pdf("RayHR", "Scanned policies are searchable.")
    with tempfile.TemporaryDirectory(prefix="rayhr-ocr-") as tmp:
        src, stem = Path(tmp, "check.pdf"), Path(tmp, "check")
        src.write_bytes(pdf)
        try:
            _run(["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-gray", "-r", "150",
                  str(src), str(stem)], 30, "Drawing a page")
            out = _run(["tesseract", str(stem.with_suffix(".pgm")), "stdout", "-l", languages,
                        "--psm", "3", "tsv"], 30, "Text recognition")
        except OcrError as exc:
            return False, str(exc)
    words = " ".join(" ".join(line for line in _tsv(out, 1).lines).split()).lower()
    if "policies are searchable" not in words:
        return False, "Text recognition ran but didn't read a test page correctly."
    return True, f"Text recognition reads scanned policies ({'+'.join(status.languages)})"


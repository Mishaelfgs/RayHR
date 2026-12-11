"""Upload checks: size, allowed types, and content that matches the claimed type.

The type is decided from the file's own bytes, never from the browser's Content-Type,
and must agree with the extension. Anything that could run in a browser (HTML, SVG,
scripts) is not accepted, and downloads are always served as attachments.
"""

import io
import re
import unicodedata
import zipfile
from urllib.parse import quote

from app.core.errors import BusinessRuleError

MAX_BYTES = 10 * 1024 * 1024
ALLOWED = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".txt": "text/plain",
    ".csv": "text/csv",
}
ALLOWED_LABEL = "PDF, PNG, JPEG, Word (.docx), Excel (.xlsx), text or CSV"


def safe_filename(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(c for c in name if c.isprintable())
    name = re.sub(r"[^\w .()\-]", "_", name).strip(" .")
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:190] + dot + ext) if dot else name[:200]
    return name or "file"


def _zip_has(data: bytes, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return any(n.startswith(prefix) for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def _looks_like(ext: str, data: bytes) -> bool:
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".docx":
        return data.startswith(b"PK\x03\x04") and _zip_has(data, "word/")
    if ext == ".xlsx":
        return data.startswith(b"PK\x03\x04") and _zip_has(data, "xl/")
    if ext in (".txt", ".csv"):
        if b"\x00" in data:
            return False
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return not re.match(r"\s*<(?:!doctype|html|svg|script)", text[:512], re.I)
    return False


def validate_upload(filename: str, data: bytes) -> tuple[str, str]:
    """Returns (safe filename, content type) or raises a 422 with a plain reason."""
    if not data:
        raise BusinessRuleError("The file is empty")
    if len(data) > MAX_BYTES:
        raise BusinessRuleError("Files can be at most 10 MB")
    name = safe_filename(filename)
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in ALLOWED:
        raise BusinessRuleError(f"Only {ALLOWED_LABEL} files can be uploaded")
    if not _looks_like(ext, data):
        raise BusinessRuleError(f"The file's contents don't match its {ext} extension")
    return name, ALLOWED[ext]


def content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "'").replace("?", "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"

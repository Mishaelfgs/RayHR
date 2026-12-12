"""Scanned documents for tests: PDFs whose pages are only images, and PNG images.

The text is drawn by RayHR's own PDF writer, then turned into pictures with Poppler,
so text recognition has real pixels to read.
"""

import subprocess
import tempfile
import zlib
from pathlib import Path

from app.services.pdf import render_text_pdf


def _pgm(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    parts = data.split(maxsplit=4)  # P5, width, height, maxval, pixels
    assert parts[0] == b"P5" and parts[3] == b"255"
    return int(parts[1]), int(parts[2]), parts[4]


def page_images(title: str, body: str, dpi: int = 150) -> list[tuple[int, int, bytes]]:
    """Each page of the rendered text as 8-bit grey pixels: (width, height, pixels)."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp, "text.pdf")
        src.write_bytes(render_text_pdf(title, body))
        subprocess.run(["pdftoppm", "-gray", "-r", str(dpi), str(src), str(Path(tmp, "p"))],
                       check=True, capture_output=True)
        return [_pgm(p) for p in sorted(Path(tmp).glob("p*.pgm"))]


def image_pdf(images: list[tuple[int, int, bytes]], dpi: int = 150) -> bytes:
    """A PDF with one image per page and no text layer, like a scanner's output."""
    objects: list[bytes] = []
    kids = []
    for i, (w, h, pixels) in enumerate(images):
        page_no, content_no, image_no = 3 + 3 * i, 4 + 3 * i, 5 + 3 * i
        kids.append(page_no)
        pw, ph = w * 72 / dpi, h * 72 / dpi
        draw = f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /Im0 Do Q".encode()
        packed = zlib.compress(pixels)
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.2f} {ph:.2f}] "
            f"/Resources << /XObject << /Im0 {image_no} 0 R >> >> "
            f"/Contents {content_no} 0 R >>".encode(),
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(draw), draw),
            (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace "
             f"/DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(packed)} >>"
             "\nstream\n").encode() + packed + b"\nendstream",
        ]
    head = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] "
            f"/Count {len(kids)} >>".encode()]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(head + objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offsets) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(offsets) + 1, xref)
    return bytes(out)


def scanned_pdf(title: str, body: str, dpi: int = 150) -> bytes:
    return image_pdf(page_images(title, body, dpi), dpi)


def png(width: int, height: int, pixels: bytes) -> bytes:
    """8-bit greyscale PNG."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (len(data).to_bytes(4, "big") + kind + data
                + zlib.crc32(kind + data).to_bytes(4, "big"))
    rows = b"".join(b"\x00" + pixels[y * width:(y + 1) * width] for y in range(height))
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes([8, 0, 0, 0, 0])
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


def scanned_png(title: str, body: str, dpi: int = 150) -> bytes:
    w, h, pixels = page_images(title, body, dpi)[0]
    return png(w, h, pixels)

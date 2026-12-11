"""A small, dependency-free PDF writer for plain-text letters.

It lays out a title and paragraphs in Helvetica on A4 pages with word wrapping. Text is
encoded as Windows-1252 (the standard PDF WinAnsi encoding); characters outside it are
replaced with "?". Output is deterministic for the same input.
"""

PAGE_W, PAGE_H = 595, 842  # A4 in points
MARGIN = 64
BODY_SIZE, BODY_LEADING = 11, 16
TITLE_SIZE = 15

# Helvetica advance widths (per 1000 em) for ASCII 32..126, from the standard AFM metrics.
_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
      556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
      1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
      667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
      333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
      556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def _width(text: str, size: float, bold: bool = False) -> float:
    total = sum(_W[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in text)
    return total * size / 1000 * (1.06 if bold else 1)


def _wrap(text: str, size: float, max_w: float, bold: bool = False) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split(" "):
        candidate = f"{line} {word}" if line else word
        if _width(candidate, size, bold) <= max_w:
            line = candidate
            continue
        if line:
            lines.append(line)
        while _width(word, size, bold) > max_w:  # a single over-long word: hard-break it
            cut = len(word)
            while cut > 1 and _width(word[:cut], size, bold) > max_w:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    lines.append(line)
    return lines


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def render_text_pdf(title: str, body: str) -> bytes:
    max_w = PAGE_W - 2 * MARGIN
    # (font, size, text) per line, None = vertical gap
    items: list[tuple[str, float, str] | None] = []
    for ln in _wrap(" ".join(title.split()), TITLE_SIZE, max_w, bold=True):
        items.append(("F2", TITLE_SIZE, ln))
    items.append(None)
    for para in body.replace("\r\n", "\n").split("\n"):
        para = para.replace("\t", "    ").rstrip()
        if not para.strip():
            items.append(None)
            continue
        for ln in _wrap(para, BODY_SIZE, max_w):
            items.append(("F1", BODY_SIZE, ln))

    pages: list[list[bytes]] = [[]]
    y = PAGE_H - MARGIN
    for item in items:
        step = BODY_LEADING if item is None or item[1] == BODY_SIZE else TITLE_SIZE + 6
        if y - step < MARGIN:
            pages.append([])
            y = PAGE_H - MARGIN
            if item is None:
                continue
        y -= step
        if item is not None:
            font, size, text = item
            pages[-1].append(b"BT /%s %g Tf %d %d Td (%s) Tj ET" % (
                font.encode(), size, MARGIN, y, _escape(text)))

    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    catalog = add(b"")  # filled in below
    pages_id = add(b"")
    f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
             b"/Encoding /WinAnsiEncoding >>")
    kids = []
    for n, content in enumerate(pages, start=1):
        footer = b"BT /F1 8 Tf %d %d Td (Page %d of %d) Tj ET" % (
            MARGIN, MARGIN // 2, n, len(pages))
        stream = b"\n".join([*content, footer])
        c = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] "
                        b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                        % (pages_id, PAGE_W, PAGE_H, f1, f2, c)))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    objects[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids), len(kids))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, catalog, xref)
    return bytes(out)

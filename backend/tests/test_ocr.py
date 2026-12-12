"""Text recognition: scanned PDFs and images in the policy library, read on the server.

Tests marked with the ``tesseract`` fixture run the real Tesseract and Poppler. Without
them they're skipped locally, unless RAYHR_TEST_REQUIRE_OCR is set, as it is in CI.
The rest use a stand-in for the recognition step, so they test RayHR's handling of its
results: unclear pages, limits, failures and when text recognition isn't available.
"""

import io
import os
import shutil
import threading
from datetime import UTC, datetime, timedelta

import pytest
from pypdf import PdfReader, PdfWriter
from sqlalchemy import select

from app.automation import engine, worker
from app.core.config import Settings, get_settings
from app.database.session import system_session
from app.knowledge import embeddings, ocr
from app.knowledge.extract import PDF, Unreadable, extract, passages
from app.models import AuditEvent, KnowledgeChunk
from app.services import knowledge
from app.services.pdf import render_text_pdf
from tests.scans import image_pdf, png, scanned_pdf, scanned_png
from tests.test_knowledge import API, index, upload

LEAVE = """ANNUAL LEAVE

Full-time employees get 25 days of annual leave a year, plus public holidays. Up to five
unused days can be carried over to the next year and must be used by 31 March.

EXPENSES

Claim expenses within 30 days with a receipt. Meals are reimbursed up to 25 GBP a day."""


@pytest.fixture
def tesseract():
    if shutil.which("tesseract") and shutil.which("pdftoppm"):
        assert ocr.status().available, ocr.status().reason
        return
    if os.environ.get("RAYHR_TEST_REQUIRE_OCR"):
        pytest.fail("Tesseract and Poppler (pdftoppm) are required here")
    pytest.skip("Tesseract and Poppler (pdftoppm) aren't installed")


@pytest.fixture
def org(make_tenant):
    return make_tenant(n_employees=1)


@pytest.fixture(autouse=True)
def no_embeddings():
    embeddings.set_embedder(None)
    yield
    embeddings.set_embedder(None)


REAL_READ_IMAGE = ocr.read_image


class Pages(dict):
    """What the stand-in returns for each page (None: an image), and the pages it read."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[list[int]] = []


@pytest.fixture
def fake_ocr(monkeypatch):
    """Text recognition that's available and returns what a test sets for each page."""
    pages = Pages()
    calls = pages.calls
    monkeypatch.setattr(ocr, "status", lambda: ocr.Availability(True, ["eng"]))

    def read_pdf_pages(data, numbers):
        calls.append(list(numbers))
        out = []
        for n in numbers:
            page = pages.get(n, ocr.PageText(n, [], 0, 0))
            if isinstance(page, Exception):
                raise page
            out.append(page)
        return out

    def read_image(data, content_type):
        page = pages[None]
        if isinstance(page, Exception):
            raise page
        return page

    monkeypatch.setattr(ocr, "read_pdf_pages", read_pdf_pages)
    monkeypatch.setattr(ocr, "read_image", read_image)
    return pages


def no_ocr(monkeypatch):
    monkeypatch.setattr(ocr, "status", lambda: ocr.Availability(
        False, reason="Text recognition (OCR) isn't installed on this server."))


def blank_scan(n_pages: int) -> bytes:
    """A PDF of n pages that are only (white) images."""
    return image_pdf([(60, 80, b"\xff" * 60 * 80)] * n_pages)


def text(lines: str, page: int | None, confidence: int) -> ocr.PageText:
    rows = lines.splitlines()
    return ocr.PageText(page, rows, confidence, sum(len(r.split()) for r in rows))


def join(*pdfs: bytes) -> bytes:
    out = PdfWriter()
    for data in pdfs:
        for page in PdfReader(io.BytesIO(data)).pages:
            out.add_page(page)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


# --- Real text recognition -----------------------------------------------------------------

def test_reads_a_scanned_pdf_into_marked_passages(login, org, tesseract):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Staff handbook (signed)", "signed.pdf", scanned_pdf("Staff handbook", LEAVE),
                 "application/pdf")
    src = hr.post(f"{API}/sources", json={"document_id": doc}).json()
    index()
    [src] = hr.get(f"{API}/sources").json()
    assert src["status"] == "ready", src["detail"]
    assert src["ocr_pages"] == 1 and src["ocr_confidence"] >= 80 and src["page_count"] == 1
    hit = hr.get(f"{API}/search", params={"q": "carried over unused days"}).json()["hits"][0]
    assert hit["ocr"] is True and hit["heading"] == "ANNUAL LEAVE" and hit["page"] == 1
    assert "31 March" in hit["text"]
    with system_session() as db:
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "knowledge.indexed",
                                                    AuditEvent.organisation_id == org.org.id))
    assert "1 of them recognised from scanned pages" in event.summary
    assert event.details["ocr_pages"] == 1


def test_reads_an_image(login, org, tesseract):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Expenses notice", "notice.png",
                 scanned_png("Expenses", "Claim expenses within 30 days with a receipt. Meals "
                             "are reimbursed up to 25 GBP a day."), "image/png")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    [src] = hr.get(f"{API}/sources").json()
    assert src["status"] == "ready" and src["ocr_pages"] == 1 and src["page_count"] is None
    [hit] = hr.get(f"{API}/search", params={"q": "expenses receipt"}).json()["hits"]
    assert hit["ocr"] and "within 30 days" in hit["text"] and hit["heading"] == "Expenses"


def test_a_pdf_with_some_scanned_pages(tesseract):
    data = join(render_text_pdf("Leave policy", "Annual leave is booked in RayHR two weeks "
                                "ahead and approved by your line manager."),
                scanned_pdf("Appendix", "Sick leave must be reported to your line manager "
                            "before 10am on the first day."))
    read = extract(data, PDF)
    assert read.pages == 2 and read.ocr_pages == 1 and read.note is None
    found = passages(read.blocks)
    assert [(p.page, p.ocr) for p in found] == [(1, False), (2, True)]
    assert "before 10am" in found[1].text


# --- RayHR's handling of what recognition returns ------------------------------------------

def test_unclear_pages_are_left_out_and_named(fake_ocr):
    fake_ocr[1] = text("REMOTE WORKING\nStaff may work from home up to two days a week with "
                       "their manager's agreement.", 1, 91)
    fake_ocr[2] = text("Cl@im exp3nses w1thin 3O dayz", 2, 38)
    read = extract(blank_scan(2), PDF)
    assert read.ocr_pages == 1 and read.ocr_confidence == 91
    assert read.note == ("Text recognition couldn't read page 2 clearly enough, so it "
                         "isn't searched. Upload a clearer scan to include it.")
    assert all("3O" not in b.text for b in read.blocks)
    fake_ocr[3] = text("Bo0k tr@vel 14 dayz ahe@d", 3, 30)
    assert extract(blank_scan(3), PDF).note == (
        "Text recognition couldn't read pages 2 and 3 clearly enough, so they aren't "
        "searched. Upload a clearer scan to include them.")
    del fake_ocr[3]
    # Nothing clear enough at all: the whole document is unreadable, saying how unsure.
    fake_ocr[1] = text("Staff may w0rk fr0m h0me up t0 tw0 days a week", 1, 41)
    with pytest.raises(Unreadable, match=r"too unclear to read reliably \(text recognition "
                                         r"was only 40% sure"):
        extract(blank_scan(2), PDF)


def test_limits_and_failures(fake_ocr, monkeypatch):
    monkeypatch.setattr(get_settings(), "ocr_max_pages", 2)
    with pytest.raises(Unreadable, match="has 3 scanned pages; text recognition reads up to 2"):
        extract(blank_scan(3), PDF)
    assert fake_ocr.calls == []  # refused before any page was drawn
    fake_ocr[1] = ocr.OcrError("Text recognition took longer than 60 seconds.")
    with pytest.raises(Unreadable, match="The scanned pages couldn't be read. Text "
                                         "recognition took longer than 60 seconds."):
        extract(blank_scan(1), PDF)
    with pytest.raises(Unreadable, match="even with text recognition"):
        fake_ocr[1] = ocr.PageText(1, [], 0, 0)  # a blank page
        extract(blank_scan(1), PDF)
    # Images: too large to decode safely, or not an image at all, without running Tesseract.
    monkeypatch.setattr(ocr, "read_image", REAL_READ_IMAGE)
    huge = png(1, 1, b"\x00")[:16] + (50_000).to_bytes(4, "big") * 2 + png(1, 1, b"\x00")[24:]
    with pytest.raises(Unreadable, match=r"too large \(50000 × 50000 pixels\)"):
        extract(huge, "image/png")
    with pytest.raises(Unreadable, match="isn't a PNG or JPEG file"):
        extract(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")


def test_image_sizes_come_from_headers():
    assert ocr.image_size(png(7, 3, b"\x00" * 21)) == (7, 3)
    # A baseline JPEG header: SOI, APP0 (16 bytes), SOF0 with height 480 and width 640.
    jpeg = (b"\xff\xd8" + b"\xff\xe0\x00\x10" + b"JFIF\x00" + b"\x00" * 9
            + b"\xff\xc0\x00\x11\x08\x01\xe0\x02\x80\x03" + b"\x00" * 9)
    assert ocr.image_size(jpeg) == (640, 480)
    assert ocr.image_size(b"not an image") is None


def test_without_text_recognition_scans_wait_for_it(login, org, monkeypatch, fake_ocr):
    hr = login(org.users["hr_manager"])
    no_ocr(monkeypatch)
    scan = upload(hr, "Dress code (scan)", "dress.pdf", blank_scan(1), "application/pdf")
    mixed = upload(hr, "Travel policy", "travel.pdf",
                   join(render_text_pdf("Travel", "Book travel at standard class through the "
                                        "portal, at least two weeks ahead."), blank_scan(1)),
                   "application/pdf")
    for doc in (scan, mixed):
        hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    by_title = {s["title"]: s for s in hr.get(f"{API}/sources").json()}
    assert by_title["Dress code (scan)"]["status"] == "unsupported"
    assert "looks like a scanned PDF. Text recognition (OCR) isn't installed" in \
        by_title["Dress code (scan)"]["detail"]
    travel = by_title["Travel policy"]
    assert travel["status"] == "ready" and travel["detail"] == (
        "Page 2 is a scan and can't be searched yet. Text recognition (OCR) isn't installed "
        "on this server.")
    assert hr.get(f"{API}/summary").json()["ocr"] == {
        "available": False, "languages": [],
        "reason": "Text recognition (OCR) isn't installed on this server."}

    # Once it's available, both are read again without anyone asking.
    monkeypatch.setattr(ocr, "status", lambda: ocr.Availability(True, ["eng"]))
    fake_ocr[1] = text("DRESS CODE\nSmart casual dress in the office, and a suit for client "
                       "meetings.", 1, 88)
    fake_ocr[2] = text("Taxis are allowed after 9pm with a receipt.", 2, 90)
    index()
    by_title = {s["title"]: s for s in hr.get(f"{API}/sources").json()}
    assert by_title["Dress code (scan)"]["status"] == "ready"
    assert by_title["Dress code (scan)"]["ocr_pages"] == 1
    assert by_title["Travel policy"]["detail"] is None
    assert by_title["Travel policy"]["ocr_pages"] == 1
    hits = hr.get(f"{API}/search", params={"q": "taxis receipt"}).json()["hits"]
    # One passage runs on from the typed page into the scanned one, so it's marked as
    # recognised: part of it was.
    assert hits[0]["title"] == "Travel policy" and hits[0]["ocr"]
    assert "Taxis are allowed after 9pm" in hits[0]["text"]
    index()  # nothing more to do: they aren't read a third time
    assert len(fake_ocr.calls) == 2


def test_reading_holds_no_lock_and_drops_stale_results(login, org, fake_ocr):
    """Text recognition can take minutes: HR can change or remove the document meanwhile,
    and what the worker read is then dropped."""
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Uniform policy", "uniform.pdf", blank_scan(1), "application/pdf")
    src = hr.post(f"{API}/sources", json={"document_id": doc}).json()
    removed = threading.Event()

    def slow_read(data, numbers):
        # The source isn't locked while this runs, so removing it doesn't wait.
        assert hr.delete(f"{API}/sources/{src['id']}").status_code == 204
        removed.set()
        return [text("Uniform is provided for front-of-house staff.", 1, 90)]

    from pytest import MonkeyPatch
    with MonkeyPatch.context() as m:
        m.setattr(ocr, "read_pdf_pages", slow_read)
        index()
    assert removed.is_set()
    with system_session() as db:
        assert db.scalar(select(KnowledgeChunk.id).where(
            KnowledgeChunk.organisation_id == org.org.id)) is None
    assert hr.get(f"{API}/sources").json() == []


def test_the_assistant_is_told_a_passage_was_recognised(login, org, fake_ocr):
    from app.agents import registry, tools
    assert "recognised_from_scan" in registry.POLICY_RULES
    assert "recognised_from_scan" in tools.search_policies.description
    hr = login(org.users["hr_manager"])
    fake_ocr[None] = text("Parking permits are renewed every April at reception.", None, 93)
    doc = upload(hr, "Parking notice", "parking.png", png(4, 4, b"\x00" * 16), "image/png")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    [hit] = hr.get(f"{API}/search", params={"q": "parking permits"}).json()["hits"]
    assert hit["ocr"] is True


# --- The tools run safely -------------------------------------------------------------------

def test_tools_get_no_credentials(monkeypatch):
    monkeypatch.setenv("RAYHR_AI_API_KEY", "secret")
    monkeypatch.setenv("RAYHR_JWT_SECRET", "secret")
    env = ocr._env()
    assert not any(k.startswith("RAYHR_") for k in env) and env["OMP_THREAD_LIMIT"] == "1"


def test_tesseract_tsv_into_lines():
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight"
        "\tconf\ttext",
        "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t",
        "5\t1\t1\t1\t1\t1\t0\t0\t9\t9\t96.5\tANNUAL",
        "5\t1\t1\t1\t1\t2\t0\t0\t9\t9\t95.5\tLEAVE",
        "5\t1\t2\t1\t1\t1\t0\t0\t9\t9\t90\tStaff",
        "5\t1\t2\t1\t1\t2\t0\t0\t9\t9\t80\tget",
        "5\t1\t2\t1\t2\t1\t0\t0\t9\t9\t70\t25",
        "5\t1\t2\t1\t2\t2\t0\t0\t9\t9\t-1\t ",
    ])
    page = ocr._tsv(tsv, 3)
    assert page.lines == ["ANNUAL LEAVE", "", "Staff get", "25"]
    assert page.words == 5 and page.page == 3
    assert page.confidence == round((96.5 * 6 + 95.5 * 5 + 90 * 5 + 80 * 3 + 70 * 2) / 21)
    # A sentence that Tesseract splits into two paragraphs where a line wraps stays one.
    words = [("1", "1", "leave"), ("1", "1", "by"), ("1", "1", "the"),
             ("2", "1", "nearest"), ("2", "1", "exit."), ("3", "1", "Do"), ("3", "1", "not")]
    tsv = "header\n" + "\n".join(f"5\t1\t{b}\t{p}\t1\t1\t0\t0\t9\t9\t90\t{w}"
                                 for b, p, w in words)
    assert ocr._tsv(tsv, 1).lines == ["leave by the", "nearest exit.", "", "Do not"]


def test_language_setting_is_checked():
    assert Settings(ocr_languages=" eng+fra ").ocr_languages == "eng+fra"
    with pytest.raises(ValueError, match="RAYHR_OCR_LANGUAGES"):
        Settings(ocr_languages="eng;rm -rf /")


def test_turned_off_or_missing(monkeypatch):
    ocr._status.cache_clear()
    monkeypatch.setattr(get_settings(), "ocr_enabled", False)
    assert "turned off" in ocr.status().reason
    monkeypatch.setattr(get_settings(), "ocr_enabled", True)
    monkeypatch.setattr(get_settings(), "ocr_languages", "xxx")
    monkeypatch.setattr(shutil, "which", lambda tool: None)
    assert "isn't installed" in ocr.status().reason
    ocr._status.cache_clear()


# --- The worker reads documents on a thread of its own --------------------------------------

def test_worker_reads_documents_on_its_own_thread(monkeypatch):
    calls = []
    monkeypatch.setattr(knowledge, "index_due", lambda now: calls.append(now) or 0)
    reader = worker.DocumentReader(interval=0.01)
    reader.start()
    try:
        for _ in range(200):
            if len(calls) >= 2:
                break
            threading.Event().wait(0.01)
    finally:
        reader.stopping.set()
        reader.join(timeout=5)
    assert len(calls) >= 2 and not reader.is_alive()
    # The main pass then leaves documents to the reader.
    done = engine.tick(datetime.now(UTC) + timedelta(seconds=1), read_documents=False)
    assert "knowledge" not in done and "emails" in done


def test_preflight_reads_a_test_page(tesseract):
    from app import manage
    from tests.test_manage import _settings

    assert ("ok", "Text recognition reads scanned policies (eng)") in \
        manage.check(_settings()).lines
    assert ("info", "Text recognition is off: scanned PDFs and images in the policy library "
                    "can't be searched") in manage.check(_settings(ocr_enabled=False)).lines

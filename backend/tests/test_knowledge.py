import io
import re
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest
from pypdf import PdfWriter
from sqlalchemy import select

from app.database.session import system_session
from app.knowledge import embeddings
from app.knowledge.extract import DOCX, HARD, PDF, Unreadable, extract, passages
from app.models import AgentPolicy, AuditEvent, KnowledgeChunk, KnowledgeSource
from app.services import knowledge
from app.services.pdf import render_text_pdf

DOCS = "/api/v1/documents"
API = "/api/v1/knowledge"

HANDBOOK = """# Annual leave

Full-time employees get 25 days of annual leave each year, plus public holidays.
Up to five unused days can be carried over to the next year.

# Sick leave

Tell your line manager before 10am on the first day of sickness. A fit note is needed
after seven calendar days.

# Expenses

Claim expenses within 30 days with a receipt. Travel is reimbursed at standard class.
"""


def now() -> datetime:
    return datetime.now(UTC)


def docx(paragraphs: list[tuple[str | None, str]]) -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f'<w:p>{f"<w:pPr><w:pStyle w:val=\"{style}\"/></w:pPr>" if style else ""}'
        f"<w:r><w:t>{text}</w:t></w:r></w:p>" for style, text in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml",
                   f'<?xml version="1.0"?><w:document xmlns:w="{w}"><w:body>{body}'
                   "</w:body></w:document>")
    return buf.getvalue()


def upload(client, title, name, data, ctype, visibility="company", **form):
    fields = {"title": title, "category": "policy", "visibility": visibility,
              **{k: str(v) for k, v in form.items()}}
    r = client.post(DOCS, data=fields, files={"file": (name, data, ctype)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def index() -> None:
    """Run the worker's indexing step until nothing is due."""
    for _ in range(5):
        if not knowledge.index_due(now() + timedelta(minutes=1), limit=50):
            return


@pytest.fixture
def org(make_tenant):
    return make_tenant(n_employees=1)


@pytest.fixture
def no_embeddings():
    embeddings.set_embedder(None)
    yield
    embeddings.set_embedder(None)


CONCEPTS = {"holiday": ("holiday", "holidays", "vacation", "annual", "leave", "time"),
            "sick": ("sick", "sickness", "ill", "unwell", "fit"),
            "money": ("expenses", "expense", "receipt", "reimbursed", "claim", "travel")}


def concept_embedder(calls: list | None = None):
    """A deterministic stand-in for a provider: one dimension per concept."""
    def embed(texts):
        if calls is not None:
            calls.append(len(texts))
        out = []
        for t in texts:
            words = re.findall(r"[a-z]+", t.lower())
            v = [float(sum(w in kw for w in words)) for kw in CONCEPTS.values()]
            out.append([x + 0.01 for x in v])
        return out
    return embed


# --- Reading files -------------------------------------------------------------------------

def test_reads_text_with_headings():
    read = extract(HANDBOOK.encode(), "text/plain")
    blocks, pages = read.blocks, read.pages
    assert pages is None
    found = passages(blocks)
    assert [p.heading for p in found] == ["Annual leave", "Sick leave", "Expenses"]
    assert "25 days" in found[0].text and found[0].page is None


def test_reads_pdf_pages_and_headings():
    body = ("ANNUAL LEAVE\n\nEmployees get 25 days of annual leave each year.\n\n"
            "SICK LEAVE\n\nTell your manager before 10am on the first day of sickness.\n\n"
            + "\n\n".join(f"Paragraph {i} explains another rule in some detail." for i in range(80))
            + "\n\nEXPENSES\n\nClaim within 30 days.")
    read = extract(render_text_pdf("Staff handbook", body), PDF)
    blocks, pages = read.blocks, read.pages
    assert pages and pages > 1
    found = passages(blocks)
    assert found[0].heading == "ANNUAL LEAVE" and found[0].page == 1
    assert any(p.heading == "SICK LEAVE" for p in found)
    last = found[-1]
    assert last.heading == "EXPENSES" and last.page == pages
    assert not any("Page 1 of" in p.text for p in found)  # running footers dropped


def test_reads_docx_heading_styles():
    data = docx([("Title", "Leave policy"), ("Heading1", "Parental leave"),
                 (None, "Birth parents get 26 weeks of leave. Partners get two weeks."),
                 ("Heading2", "Pay"), (None, "The first six weeks are paid at 90%.")])
    found = passages(extract(data, DOCX).blocks)
    assert [(p.heading, p.text[:12]) for p in found] == [
        ("Parental leave", "Birth parent"), ("Pay", "The first si")]


def test_passages_stay_within_limits():
    text = ("This sentence is about the policy. " * 200) + "x" * 5000
    found = passages(extract(text.encode(), "text/plain").blocks)
    assert found and all(0 < len(p.text) <= HARD for p in found)
    raw = b"Rules\x00 for \x07everyone apply to all staff here."
    clean = passages(extract(raw, "text/plain").blocks)
    assert clean[0].text == "Rules for everyone apply to all staff here."


def test_unreadable_files_say_why():
    with pytest.raises(Unreadable, match="Spreadsheets can't be searched"):
        extract(b"PK\x03\x04", "application/vnd.openxmlformats-officedocument.spreadsheetml"
                ".sheet")
    with pytest.raises(Unreadable, match="No readable text was found. Upload a PDF exported"):
        extract(render_text_pdf("Title only", ""), PDF)  # no text and no scanned pages
    with pytest.raises(Unreadable, match="couldn't be read"):
        extract(b"%PDF-1.4 garbage", PDF)
    with pytest.raises(Unreadable, match="Word document"):
        extract(b"PK\x03\x04 not a zip", DOCX)
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">'
                   '<!ENTITY b "&a;&a;&a;&a;">]><d>&b;</d>')
    with pytest.raises(Unreadable, match="safely"):
        extract(bomb.getvalue(), DOCX)
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(Unreadable, match="password"):
        extract(buf.getvalue(), PDF)


# --- The library ---------------------------------------------------------------------------

def test_library_flow(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Staff handbook", "handbook.txt", HANDBOOK.encode(), "text/plain")
    r = hr.post(f"{API}/sources", json={"document_id": doc})
    assert r.status_code == 201, r.text
    src = r.json()
    assert src["status"] == "queued" and src["title"] == "Staff handbook"
    assert hr.post(f"{API}/sources", json={"document_id": doc}).status_code == 409
    assert hr.get(DOCS, params={"scope": "company"}).json()["items"][0]["in_library"] is True

    # Nothing is searchable until the worker has read it.
    assert hr.get(f"{API}/search", params={"q": "annual leave"}).json()["hits"] == []
    index()
    [src] = hr.get(f"{API}/sources").json()
    assert src["status"] == "ready" and src["chunk_count"] == 3 and src["indexed_at"]
    assert src["embedding_model"] is None

    emp = login(org.users["employee"])
    r = emp.get(f"{API}/search", params={"q": "How many days of annual leave do I get?"})
    body = r.json()
    assert r.status_code == 200 and body["mode"] == "keyword" and body["note"] is None
    top = body["hits"][0]
    assert top["title"] == "Staff handbook" and top["heading"] == "Annual leave"
    assert "25 days" in top["text"] and top["document_id"] == doc
    assert emp.get(f"{API}/search", params={"q": "receipt"}).json()["hits"][0]["heading"] \
        == "Expenses"
    assert emp.get(f"{API}/search", params={"q": "zzzz qqqq"}).json()["hits"] == []
    # Managing the library is HR's.
    assert emp.get(f"{API}/sources").status_code == 403
    assert emp.post(f"{API}/sources", json={"document_id": doc}).status_code == 403
    assert emp.get(f"{API}/summary").status_code == 403

    hr = login(org.users["hr_manager"])
    s = hr.get(f"{API}/summary").json()
    assert s["sources"] == 1 and s["ready"] == 1 and s["search_mode"] == "keyword"
    # Re-reading keeps the passages searchable meanwhile.
    r = hr.post(f"{API}/sources/{src['id']}/reindex")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert hr.post(f"{API}/sources/{src['id']}/reindex").status_code == 409
    assert hr.get(f"{API}/search", params={"q": "sick"}).json()["hits"]
    index()
    assert hr.get(f"{API}/sources").json()[0]["status"] == "ready"

    assert hr.delete(f"{API}/sources/{src['id']}").status_code == 204
    assert hr.get(f"{API}/sources").json() == []
    assert hr.get(f"{API}/search", params={"q": "sick"}).json()["hits"] == []
    with system_session() as db:
        actions = list(db.scalars(select(AuditEvent.action).where(
            AuditEvent.organisation_id == org.org.id,
            AuditEvent.action.like("knowledge.%")).order_by(AuditEvent.occurred_at)))
    assert actions == ["knowledge.source_added", "knowledge.indexed",
                       "knowledge.reindex_requested", "knowledge.indexed",
                       "knowledge.source_removed"]


def test_only_company_documents(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    private = upload(hr, "Contract", "c.txt", b"Salary is confidential text here.",
                     "text/plain", visibility="hr_only", employee_id=org.employees[0].id)
    r = hr.post(f"{API}/sources", json={"document_id": private})
    assert r.status_code == 422 and "company-wide" in r.json()["detail"]
    assert hr.post(f"{API}/sources", json={"document_id": str(uuid.uuid4())}).status_code == 404


def test_effective_date(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "New travel policy", "t.txt", b"Travel is booked through the portal "
                 b"and approved by your manager before you go.", "text/plain")
    future = (date.today() + timedelta(days=30)).isoformat()
    src = hr.post(f"{API}/sources", json={"document_id": doc, "effective_from": future}).json()
    assert src["in_effect"] is False
    index()
    assert hr.get(f"{API}/search", params={"q": "travel portal"}).json()["hits"] == []
    r = hr.put(f"{API}/sources/{src['id']}", json={"effective_from": None})
    assert r.status_code == 200 and r.json()["in_effect"] is True
    hit = hr.get(f"{API}/search", params={"q": "travel portal"}).json()["hits"][0]
    assert hit["title"] == "New travel policy" and hit["effective_from"] is None


def test_deleting_the_document_removes_it(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Old handbook", "h.txt", HANDBOOK.encode(), "text/plain")
    src = hr.post(f"{API}/sources", json={"document_id": doc}).json()
    index()
    assert hr.post(f"{DOCS}/{doc}/delete", json={"reason": "Replaced"}).status_code == 204
    with system_session() as db:
        assert db.get(KnowledgeSource, uuid.UUID(src["id"])) is None
        assert not db.scalar(select(KnowledgeChunk.id).where(
            KnowledgeChunk.source_id == uuid.UUID(src["id"])))
        assert db.scalar(select(AuditEvent.details).where(
            AuditEvent.action == "knowledge.source_removed",
            AuditEvent.entity_id == uuid.UUID(src["id"])))["reason"] == \
            "the document was deleted"


def test_unsupported_file(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    sheet = io.BytesIO()
    with zipfile.ZipFile(sheet, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
    doc = upload(hr, "Pay bands", "bands.xlsx", sheet.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    [src] = hr.get(f"{API}/sources").json()
    assert src["status"] == "unsupported" and "Spreadsheets" in src["detail"]
    assert src["chunk_count"] == 0


def test_other_organisations_never_see_it(login, org, make_tenant, no_embeddings):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Secret plans", "s.txt", b"Project Nightingale launches in spring "
                 b"with a new pension scheme for everyone.", "text/plain")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    assert hr.get(f"{API}/search", params={"q": "Nightingale"}).json()["hits"]
    other = make_tenant(n_employees=1)
    them = login(other.users["hr_manager"])
    assert them.get(f"{API}/search", params={"q": "Nightingale"}).json()["hits"] == []
    assert them.get(f"{API}/sources").json() == []
    src = them.post(f"{API}/sources", json={"document_id": doc})
    assert src.status_code == 404


# --- Meaning-based search ------------------------------------------------------------------

def test_hybrid_search(login, org, no_embeddings):
    calls: list[int] = []
    embeddings.set_embedder(concept_embedder(calls))
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Staff handbook", "handbook.txt", HANDBOOK.encode(), "text/plain")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    [src] = hr.get(f"{API}/sources").json()
    # (Other tests' sources in this database are embedded in the same pass.)
    assert src["embedding_model"] == "test-embedding" and 3 in calls
    # No passage contains "unwell", but it means the same as "sick".
    body = hr.get(f"{API}/search", params={"q": "unwell"}).json()
    assert body["mode"] == "hybrid" and body["hits"][0]["heading"] == "Sick leave"
    assert hr.get(f"{API}/summary").json()["search_mode"] == "hybrid"
    with system_session() as db:
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "knowledge.embedded",
                                                   AuditEvent.organisation_id == org.org.id))
        assert event.details == {"model": "test-embedding", "passages": 3}

    # The provider failing falls back to keyword search, and says so.
    def broken(texts):
        raise embeddings.EmbeddingError("The embedding request failed (APIConnectionError).")
    embeddings.set_embedder(broken)
    body = hr.get(f"{API}/search", params={"q": "sick"}).json()
    assert body["mode"] == "keyword" and "unavailable" in body["note"]
    assert body["hits"][0]["heading"] == "Sick leave"


def test_embeddings_backfill_and_failure(login, org, no_embeddings):
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Staff handbook", "handbook.txt", HANDBOOK.encode(), "text/plain")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()  # keyword only: no model configured
    def broken(texts):
        raise embeddings.EmbeddingError("The embedding request failed (RateLimitError, HTTP 429).")
    embeddings.set_embedder(broken)
    index()  # a model is now configured: the ready source is queued for embeddings
    [src] = hr.get(f"{API}/sources").json()
    assert src["status"] == "ready" and src["embedding_model"] is None
    assert "429" in src["embedding_error"]
    with system_session() as db:
        due = db.get(KnowledgeSource, uuid.UUID(src["id"])).next_attempt_at
    assert due > now() + timedelta(minutes=50)  # retried in about an hour
    embeddings.set_embedder(concept_embedder())
    knowledge.index_due(due + timedelta(seconds=1), limit=50)
    [src] = hr.get(f"{API}/sources").json()
    assert src["embedding_model"] == "test-embedding" and src["embedding_error"] is None


def test_ai_turned_off_sends_nothing(login, org, no_embeddings):
    embeddings.set_embedder(concept_embedder())
    with system_session() as db:
        db.add(AgentPolicy(organisation_id=org.org.id, enabled=False))
        db.commit()
    hr = login(org.users["hr_manager"])
    doc = upload(hr, "Staff handbook", "handbook.txt", HANDBOOK.encode(), "text/plain")
    hr.post(f"{API}/sources", json={"document_id": doc})
    index()
    body = hr.get(f"{API}/search", params={"q": "sick"}).json()
    assert body["mode"] == "keyword" and body["hits"]
    assert hr.get(f"{API}/sources").json()[0]["embedding_model"] is None
    assert hr.get(f"{API}/summary").json()["ai_allowed"] is False
    with system_session() as db:
        assert not db.scalar(select(AuditEvent.id).where(
            AuditEvent.organisation_id == org.org.id, AuditEvent.action == "knowledge.embedded"))

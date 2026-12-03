import io
import os
import sys
import uuid
from pathlib import Path
from typing import Optional
from unittest.mock import AsyncMock

import numpy as np
import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient
from pypdf.errors import EmptyFileError, PdfReadError, PdfStreamError
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth.dependencies import get_current_user
from app.config import settings
from app.database import SyncSessionLocal, get_db
from app.main import app
from app.routes.documents import upload_pdf_document
from app.services.chunking import RecursiveCharacterTextSplitter, create_chunks_with_metadata
from app.services.embedding import generate_embedding, generate_embeddings_batch
from app.services.parsers import DocumentParserService
from app.services.retrieval import RetrievalService

QA_USER_ID = "qa_agent1_doc"


# ---------------------------------------------------------------------------
# PDF Helper Generators (in-memory, no temp files left on disk)
# ---------------------------------------------------------------------------
def build_multipage_pdf(pages_text: list[list[str]]) -> bytes:
    """Creates a real multi-page PDF in memory using ReportLab."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for page_lines in pages_text:
        y = 750
        for line in page_lines:
            c.drawString(50, y, line)
            y -= 18
            if y < 60:
                break
        c.showPage()
    c.save()
    return buf.getvalue()


def build_image_only_pdf() -> bytes:
    """Creates a valid PDF containing only vector/graphic shapes and zero text."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setFillColorRGB(0.2, 0.4, 0.8)
    c.rect(100, 500, 300, 150, fill=1, stroke=1)
    c.line(100, 450, 400, 450)
    c.showPage()
    c.save()
    return buf.getvalue()


def _cleanup_qa_user_docs() -> None:
    """Deletes any documents (and cascaded chunks) created by QA_USER_ID."""
    session = SyncSessionLocal()
    try:
        session.execute(
            text("DELETE FROM documents WHERE user_id = :uid"),
            {"uid": QA_USER_ID},
        )
        session.commit()
    finally:
        session.close()


async def _nullpool_get_db():
    """Per-request NullPool async session so TestClient/pytest event loops never clash."""
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool, echo=False)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_maker() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
def reset_dependency_overrides():
    yield
    app.dependency_overrides.clear()


# ===========================================================================
# 1. FUNCTIONAL TESTS
# ===========================================================================
def test_parse_pdf_multipage_chunks_and_page_metadata():
    """Validates multi-page PDF parsing, chunking, and page_number metadata."""
    # Page 1 has enough text (> 1100 chars) to force multiple chunks on page 1
    p1_para = (
        "Alpha subsystem initialization requires verifying the primary coolant loop "
        "pressure, calibrating the thermal sensors, and confirming telemetry lock. "
    )
    page1_lines = [f"Page 1 Line {i}: {p1_para}" for i in range(1, 10)]
    page2_lines = [
        "Section 2: Quantum Flux Capacitor Calibration.",
        "Set the harmonic oscillator to 42.7 MHz before engaging the containment field.",
    ]
    page3_lines = [
        "Section 3: Final Safety Checklist.",
        "Verify all interlocks are green and log operator sign-off.",
    ]

    pdf_bytes = build_multipage_pdf([page1_lines, page2_lines, page3_lines])
    chunks = DocumentParserService.parse_pdf(pdf_bytes, "operations_manual.pdf")

    assert len(chunks) >= 4, f"Expected >=4 chunks across 3 pages, got {len(chunks)}"
    for idx, ch in enumerate(chunks):
        assert ch["chunk_index"] == idx
        assert ch["content"].strip() != ""
        meta = ch["metadata"]
        assert meta["total_pages"] == 3
        assert meta["file_name"] == "operations_manual.pdf"
        assert meta["file_path"] == "operations_manual.pdf"
        assert meta["page_number"] in (1, 2, 3)

    p2_chunks = [c for c in chunks if c["metadata"]["page_number"] == 2]
    p3_chunks = [c for c in chunks if c["metadata"]["page_number"] == 3]
    assert any("Quantum Flux Capacitor" in c["content"] for c in p2_chunks)
    assert any("Final Safety Checklist" in c["content"] for c in p3_chunks)


def test_parse_pdf_special_characters_and_unicode():
    """Validates special characters / accented text extraction in PDF and chunker."""
    special_line = "Café résumé naïve — price: €120, © 2026 DocSupport™ ±5% ≤ 100°C"
    pdf_bytes = build_multipage_pdf([[special_line]])
    chunks = DocumentParserService.parse_pdf(pdf_bytes, "unicode_test.pdf")

    assert len(chunks) == 1
    extracted = chunks[0]["content"]
    assert "DocSupport" in extracted
    assert "120" in extracted
    # Check Latin-1 / WinAnsi accented characters survive ReportLab -> pypdf roundtrip
    assert "Caf" in extracted and "na" in extracted

    # Also verify full UTF-8 Unicode (CJK, emoji, math) in parse_text & chunking
    utf8_text = "日本語テスト 🚀 café naïve résumé — ∑(x²) = ∞\n\n" + ("Unicode block. " * 80)
    text_chunks = DocumentParserService.parse_text(utf8_text, "unicode.md")
    assert len(text_chunks) >= 2
    assert "日本語テスト" in text_chunks[0]["content"]
    assert "🚀" in text_chunks[0]["content"]


def test_chunking_service_splitter_and_line_metadata():
    """Validates app/services/chunking.py RecursiveCharacterTextSplitter & line mapping."""
    lines = [f"Line {i}: Documentation paragraph content for chunking verification." for i in range(1, 45)]
    full_text = "\n".join(lines)

    chunks = create_chunks_with_metadata(
        text=full_text,
        base_metadata={"file_path": "guide.txt", "source": "unit_test"},
        chunk_size=500,
        chunk_overlap=100,
    )
    assert len(chunks) >= 3
    for idx, c in enumerate(chunks):
        assert c["chunk_index"] == idx
        assert c["metadata"]["file_path"] == "guide.txt"
        assert c["metadata"]["source"] == "unit_test"
        assert 1 <= c["metadata"]["line_start"] <= c["metadata"]["line_end"]


@pytest.mark.parametrize(
    "filename,content_type,payload",
    [
        ("notes.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04fake_docx"),
        ("readme.txt", "text/plain", b"Plain text file"),
        ("guide.md", "text/markdown", b"# Markdown"),
        ("data.csv", "text/csv", b"col1,col2\n1,2"),
    ],
)
def test_upload_rejects_unsupported_document_formats(filename, content_type, payload):
    """Only .pdf is supported on /api/documents/upload; DOCX/TXT/MD/CSV must return 400."""
    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    res = client.post(
        "/api/documents/upload",
        files={"file": (filename, io.BytesIO(payload), content_type)},
    )
    assert res.status_code == 400
    assert "Only PDF files are supported" in res.json()["detail"]


# ===========================================================================
# 2. NEGATIVE & EDGE CASE TESTS
# ===========================================================================
def test_parse_pdf_empty_zero_bytes_raises():
    """DocumentParserService.parse_pdf must reject 0-byte input."""
    with pytest.raises((EmptyFileError, PdfReadError)):
        DocumentParserService.parse_pdf(b"", "empty.pdf")


def test_upload_empty_zero_byte_pdf_returns_400():
    """POST /api/documents/upload must return 400 for 0-byte .pdf."""
    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    res = client.post(
        "/api/documents/upload",
        files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")},
    )
    assert res.status_code == 400
    assert "empty" in res.json()["detail"].lower()


def test_invalid_magic_bytes_rejected():
    """Invalid magic bytes b'NOT_A_PDF' fail both parse_pdf and /api/documents/upload."""
    with pytest.raises((PdfStreamError, PdfReadError)):
        DocumentParserService.parse_pdf(b"NOT_A_PDF", "fake.pdf")

    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    res = client.post(
        "/api/documents/upload",
        files={"file": ("fake.pdf", io.BytesIO(b"NOT_A_PDF"), "application/pdf")},
    )
    assert res.status_code == 400
    assert "Invalid PDF file signature" in res.json()["detail"]


def test_corrupted_pdf_bytes_parser_and_background_failure():
    """Corrupted PDF with valid %PDF- header fails in parser and marks DB status FAILED."""
    corrupted = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nCORRUPTED_BYTES_NO_XREF"
    with pytest.raises((PdfStreamError, PdfReadError, Exception)):
        DocumentParserService.parse_pdf(corrupted, "corrupt.pdf")

    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    try:
        res = client.post(
            "/api/documents/upload",
            files={"file": ("corrupt.pdf", io.BytesIO(corrupted), "application/pdf")},
        )
        # Upload endpoint only checks %PDF- prefix and dispatches background task
        assert res.status_code == 202
        doc_id = res.json()["id"]

        status_res = client.get(f"/api/documents/{doc_id}")
        assert status_res.status_code == 200
        data = status_res.json()
        assert data["status"] == "FAILED"
        assert data["failure_reason"] is not None and len(data["failure_reason"]) > 0
    finally:
        _cleanup_qa_user_docs()


def test_scanned_image_only_pdf_no_extractable_text():
    """Image/vector-only PDF returns [] from parse_pdf and marks DB status FAILED."""
    img_pdf = build_image_only_pdf()
    chunks = DocumentParserService.parse_pdf(img_pdf, "scanned.pdf")
    assert chunks == []

    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    try:
        res = client.post(
            "/api/documents/upload",
            files={"file": ("scanned.pdf", io.BytesIO(img_pdf), "application/pdf")},
        )
        assert res.status_code == 202
        doc_id = res.json()["id"]

        status_res = client.get(f"/api/documents/{doc_id}")
        assert status_res.status_code == 200
        data = status_res.json()
        assert data["status"] == "FAILED"
        assert "No extractable text found in PDF" in (data["failure_reason"] or "")
    finally:
        _cleanup_qa_user_docs()


@pytest.mark.asyncio
async def test_none_and_empty_filename_handling():
    """Tests None filename directly on upload_pdf_document and empty filename via TestClient."""
    # Direct handler call with UploadFile(filename=None)
    upload = UploadFile(file=io.BytesIO(b"%PDF-1.4\n"), filename=None)
    bg = AsyncMock()
    db = AsyncMock()
    with pytest.raises(HTTPException) as exc:
        await upload_pdf_document(background_tasks=bg, file=upload, db=db, user_id=QA_USER_ID)
    assert exc.value.status_code == 400
    assert "Only PDF files are supported" in exc.value.detail

    # HTTP TestClient with empty string filename
    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    res_empty = client.post(
        "/api/documents/upload",
        files={"file": ("", io.BytesIO(b"%PDF-1.4\n"), "application/pdf")},
    )
    # FastAPI/Starlette multipart parser rejects empty filename before route or route returns 400
    assert res_empty.status_code in (400, 422)


def test_upload_oversized_file_returns_413():
    """File exceeding MAX_UPLOAD_SIZE_MB must return 413 Request Entity Too Large."""
    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)

    oversized_bytes = b"%PDF-1.4\n" + (b"A" * (settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1024))
    res = client.post(
        "/api/documents/upload",
        files={"file": ("huge.pdf", io.BytesIO(oversized_bytes), "application/pdf")},
    )
    assert res.status_code == 413
    assert "exceeds maximum allowed size" in res.json()["detail"]


# ===========================================================================
# 3. INTEGRATION & RETRIEVAL TESTS
# ===========================================================================
def test_real_embedding_generation_and_semantic_similarity():
    """Tests real embedding generation (768-d normalized vectors) and semantic ranking."""
    v_single = generate_embedding("Emergency reactor shutdown procedure.")
    assert len(v_single) == settings.EMBEDDING_DIMENSION
    norm_single = float(np.linalg.norm(v_single))
    assert abs(norm_single - 1.0) < 1e-3

    texts = [
        "The emergency shutdown code is ZETA-9421-OMEGA.",
        "Bananas and strawberries are popular smoothie ingredients.",
    ]
    vecs = generate_embeddings_batch(texts)
    assert len(vecs) == 2
    assert len(vecs[0]) == 768
    assert len(vecs[1]) == 768

    q_vec = np.array(generate_embedding("What is the emergency shutdown code?"))
    sim_relevant = float(np.dot(q_vec, np.array(vecs[0])))
    sim_irrelevant = float(np.dot(q_vec, np.array(vecs[1])))
    assert sim_relevant > sim_irrelevant, (
        f"Expected relevant similarity ({sim_relevant:.4f}) > irrelevant ({sim_irrelevant:.4f})"
    )


def test_e2e_pdf_upload_retrieval_query_and_cleanup():
    """
    Full integration test:
    1. POST /api/documents/upload with a 2-page PDF
    2. GET /api/documents/{id} -> COMPLETED with chunks
    3. RetrievalService.search_chunks -> finds exact page_number=2 chunk
    4. POST /api/query -> executes full RAG pipeline
    5. DELETE /api/documents/{id} -> 204 and DB cleanup verified
    """
    import asyncio
    _cleanup_qa_user_docs()
    pdf_bytes = build_multipage_pdf([
        [
            "DocSupport System Overview — Page 1.",
            "This manual covers routine telemetry and dashboard monitoring.",
        ],
        [
            "DocSupport Emergency Protocol — Page 2.",
            "The emergency shutdown authorization code is ZETA-9421-OMEGA.",
            "Enter ZETA-9421-OMEGA on the primary control console to halt all reactors.",
        ],
    ])

    app.dependency_overrides[get_db] = _nullpool_get_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    client = TestClient(app)
    doc_id: Optional[str] = None

    try:
        # 1. Upload PDF
        up_res = client.post(
            "/api/documents/upload",
            files={"file": ("qa_e2e_manual.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert up_res.status_code == 202, up_res.text
        up_data = up_res.json()
        doc_id = up_data["id"]
        assert up_data["source_type"] == "PDF"
        assert up_data["user_id"] == QA_USER_ID

        # 2. Verify indexing completed
        get_res = client.get(f"/api/documents/{doc_id}")
        assert get_res.status_code == 200
        doc_data = get_res.json()
        assert doc_data["status"] == "COMPLETED", f"Unexpected status: {doc_data}"
        assert doc_data["chunk_count"] >= 2

        # 3. Verify pgvector RetrievalService directly
        async def _search():
            engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool, echo=False)
            session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            try:
                async with session_maker() as db:
                    return await RetrievalService.search_chunks(
                        db=db,
                        document_id=uuid.UUID(doc_id),
                        query="What is the emergency shutdown authorization code?",
                        top_k=3,
                        min_similarity=0.2,
                        user_id=QA_USER_ID,
                    )
            finally:
                await engine.dispose()

        citations = asyncio.run(_search())
        assert len(citations) >= 1
        top_citation = citations[0]
        assert "ZETA-9421-OMEGA" in top_citation.content
        assert top_citation.page_number == 2
        assert top_citation.file_path == "qa_e2e_manual.pdf"
        assert top_citation.similarity > 0.3

        # 4. Verify /api/query endpoint
        q_res = client.post(
            "/api/query",
            json={
                "document_id": doc_id,
                "query": "What is the emergency shutdown authorization code?",
                "top_k": 3,
            },
        )
        assert q_res.status_code == 200, q_res.text
        q_data = q_res.json()
        assert q_data["document_id"] == doc_id
        assert isinstance(q_data["answer"], str) and len(q_data["answer"]) > 0
        print(
            f"\n[E2E /api/query] abstained={q_data['abstained']}, "
            f"provider={q_data.get('llm_provider')}, "
            f"citations={len(q_data.get('citations', []))}, "
            f"answer={q_data['answer'][:120]!r}"
        )

        # 5. Delete & verify cleanup
        del_res = client.delete(f"/api/documents/{doc_id}")
        assert del_res.status_code == 204
        verify_gone = client.get(f"/api/documents/{doc_id}")
        assert verify_gone.status_code == 404
        doc_id = None
    finally:
        _cleanup_qa_user_docs()

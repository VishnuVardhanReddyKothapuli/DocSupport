"""
QA Agent 4 — Text-Based Source Specialist Test Suite
Scope:
  - backend/app/routes/documents.py (/api/documents/text)
  - backend/app/schemas/document.py (TextIngestRequest)
  - backend/app/services/parsers.py (DocumentParserService.parse_text)
  - backend/app/services/chunking.py (RecursiveCharacterTextSplitter, create_chunks_with_metadata)
  - backend/app/tasks/ingestion_tasks.py (ingest_text_task)
  - Integration: Embedding generation, PostgreSQL + pgvector storage, RetrievalService.search_chunks
"""

import os
import sys
import uuid
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("STRICT_EMBEDDINGS", "false")

from app.main import app
from app.config import settings
from app.database import SyncSessionLocal, get_db
from app.auth.dependencies import get_current_user
from app.models.document import Document
from app.models.chunk import DocumentChunk
from app.services.parsers import DocumentParserService
from app.services.chunking import (
    RecursiveCharacterTextSplitter as CustomSplitter,
    create_chunks_with_metadata,
)
from app.services.embedding import generate_embedding, generate_embeddings_batch
from app.services.retrieval import RetrievalService
from app.tasks.ingestion_tasks import ingest_text_task

QA_USER_ID = "qa_agent4_text"


def _cleanup_qa_rows() -> int:
    """Deletes all Document (and cascaded DocumentChunk) rows for QA_USER_ID."""
    session = SyncSessionLocal()
    try:
        docs = session.query(Document).filter(Document.user_id == QA_USER_ID).all()
        count = len(docs)
        for d in docs:
            session.delete(d)
        session.commit()
        return count
    finally:
        session.close()


@pytest.fixture(scope="module", autouse=True)
def qa_db_cleanup() -> Generator[None, None, None]:
    """Ensure clean DB state before and after all QA Agent 4 tests."""
    _cleanup_qa_rows()
    yield
    _cleanup_qa_rows()


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """
    FastAPI TestClient with get_current_user overridden to QA_USER_ID
    and get_db using a NullPool async engine per test to avoid cross-loop issues.
    """
    test_async_engine = create_async_engine(
        settings.DATABASE_URL,
        poolclass=NullPool,
        future=True,
    )
    TestAsyncSession = async_sessionmaker(
        bind=test_async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )

    async def _override_get_db():
        async with TestAsyncSession() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as tc:
            yield tc
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        test_async_engine.sync_engine.dispose()


# ===========================================================================
# 1. FUNCTIONAL TESTS
# ===========================================================================

def test_parse_text_short_exact_10_chars():
    """Short text at exact min_length=10 boundary produces 1 valid chunk."""
    text = "1234567890"
    chunks = DocumentParserService.parse_text(text, title="Short Doc")
    assert len(chunks) == 1
    c = chunks[0]
    assert c["chunk_index"] == 0
    assert c["content"] == "1234567890"
    assert c["metadata"]["file_path"] == "Short Doc"
    assert c["metadata"]["line_start"] == 1
    assert c["metadata"]["line_end"] == 1
    assert c["metadata"]["total_lines"] == 1


def test_parse_text_long_multiparagraph_and_overlap():
    """Long multi-paragraph text splits into multiple overlapping chunks within chunk_size."""
    paragraphs = [
        f"Paragraph {i}: " + ("The quick brown fox jumps over the lazy dog in distributed systems. " * 6)
        for i in range(1, 12)
    ]
    long_text = "\n\n".join(paragraphs)
    assert len(long_text) > 3000

    chunks = DocumentParserService.parse_text(long_text, title="Long Architecture Guide")
    assert len(chunks) >= 3

    for idx, c in enumerate(chunks):
        assert c["chunk_index"] == idx
        assert len(c["content"]) <= 900
        meta = c["metadata"]
        assert meta["file_path"] == "Long Architecture Guide"
        assert meta["line_start"] >= 1
        assert meta["line_end"] >= meta["line_start"]

    # Verify consecutive chunks have non-empty overlap
    overlaps_found = 0
    for i in range(len(chunks) - 1):
        prev_tail = chunks[i]["content"][-120:]
        curr_head = chunks[i + 1]["content"][:200]
        # Check if any 20-char substring from prev_tail appears in curr_head
        if any(prev_tail[j : j + 20] in curr_head for j in range(0, max(1, len(prev_tail) - 20), 5)):
            overlaps_found += 1
    assert overlaps_found >= 1, "Expected overlapping content between consecutive chunks"


def test_parse_text_unicode_emoji_special_chars():
    """Unicode, emojis, accented characters, and special symbols are preserved intact."""
    text = (
        "Release Notes 🚀✨ — Café & Naïve Bayes\n\n"
        "Symbols: © ™ ∑ ∆ √ ∞ ≠ ≤ ≥ \"smart quotes\" 'single'\n\n"
        "Status: 100% operational 💻🔥"
    )
    chunks = DocumentParserService.parse_text(text, title="Unicode 🚀 Notes")
    assert len(chunks) == 1
    content = chunks[0]["content"]
    assert "🚀✨" in content
    assert "Café & Naïve" in content
    assert "© ™ ∑ ∆" in content
    assert "💻🔥" in content
    assert chunks[0]["metadata"]["line_start"] == 1
    assert chunks[0]["metadata"]["line_end"] == 5


def test_parse_text_non_english():
    """Non-English scripts (Japanese, Arabic, Hindi, Cyrillic) parse without loss."""
    text = (
        "日本語のドキュメントテストです。ベクトル検索の精度を確認します。\n\n"
        "اختبار المستند باللغة العربية للتحقق من تقسيم النصوص.\n\n"
        "यह हिंदी भाषा में एक परीक्षण दस्तावेज़ है।\n\n"
        "Тестирование документа на русском языке для проверки чанкинга."
    )
    chunks = DocumentParserService.parse_text(text, title="Multilingual Doc")
    assert len(chunks) >= 1
    joined = "\n".join(c["content"] for c in chunks)
    assert "日本語のドキュメントテスト" in joined
    assert "اختبار المستند باللغة العربية" in joined
    assert "यह हिंदी भाषा में" in joined
    assert "Тестирование документа на русском" in joined


def test_parse_text_metadata_includes_title():
    """Verify parse_text chunk metadata includes title, file_path, line_start, line_end."""
    text = "Line 1: Introduction\nLine 2: Details\nLine 3: Conclusion"
    chunks = DocumentParserService.parse_text(text, title="My Text Title")
    assert len(chunks) == 1
    meta = chunks[0]["metadata"]
    assert meta.get("file_path") == "My Text Title"
    assert meta.get("line_start") == 1
    assert meta.get("line_end") == 3
    assert meta.get("title") == "My Text Title", (
        f"Expected 'title' in chunk metadata, got keys: {list(meta.keys())}"
    )


def test_chunking_service_overlap_and_line_mapping():
    """Test app.services.chunking.create_chunks_with_metadata for size, overlap, and lines."""
    paragraphs = [
        f"Section {i}: " + ("Consistent hashing distributes keys evenly across nodes. " * 6)
        for i in range(1, 8)
    ]
    text = "\n\n".join(paragraphs)
    chunks = create_chunks_with_metadata(
        text=text,
        base_metadata={"file_path": "custom_chunking.txt"},
        chunk_size=500,
        chunk_overlap=100,
    )
    assert len(chunks) >= 3
    for idx, c in enumerate(chunks):
        assert c["chunk_index"] == idx
        assert c["metadata"]["file_path"] == "custom_chunking.txt"
        assert c["metadata"]["line_start"] >= 1
        assert c["metadata"]["line_end"] >= c["metadata"]["line_start"]
        assert len(c["content"]) <= 500, (
            f"Chunk {idx} exceeded chunk_size=500 (actual len={len(c['content'])})"
        )


# ===========================================================================
# 2. NEGATIVE / EDGE TESTS (FastAPI TestClient)
# ===========================================================================

def test_api_text_empty_content_rejected(client: TestClient):
    """Empty content string must be rejected with 422."""
    res = client.post("/api/documents/text", json={"title": "Empty", "content": ""})
    assert res.status_code == 422


def test_api_text_short_content_under_10_chars_rejected(client: TestClient):
    """Content shorter than 10 characters must be rejected with 422."""
    for short in ["a", "short", "123456789"]:
        res = client.post("/api/documents/text", json={"title": "Too Short", "content": short})
        assert res.status_code == 422, f"Expected 422 for len={len(short)}, got {res.status_code}"


def test_api_text_whitespace_only_content_rejected(client: TestClient):
    """Whitespace-only content (>= 10 spaces) should be rejected with 422 at validation time."""
    res = client.post(
        "/api/documents/text",
        json={"title": "Whitespace Only", "content": "          "},
    )
    assert res.status_code == 422, (
        f"Whitespace-only content was accepted with {res.status_code}: {res.text}"
    )


def test_api_text_empty_title_rejected(client: TestClient):
    """Empty or whitespace-only title should be rejected with 422."""
    res = client.post(
        "/api/documents/text",
        json={"title": "", "content": "Valid content with enough characters."},
    )
    assert res.status_code == 422, (
        f"Empty title was accepted with {res.status_code}: {res.text}"
    )


def test_api_text_title_over_255_chars_rejected(client: TestClient):
    """Title exceeding 255 characters must be rejected with 422."""
    res = client.post(
        "/api/documents/text",
        json={"title": "T" * 256, "content": "Valid content with enough characters."},
    )
    assert res.status_code == 422


def test_api_text_malformed_json_rejected(client: TestClient):
    """Malformed JSON payload must be rejected with 422."""
    res = client.post(
        "/api/documents/text",
        content="{bad json",
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 422


def test_api_text_missing_fields_rejected(client: TestClient):
    """Missing required fields must be rejected with 422."""
    assert client.post("/api/documents/text", json={}).status_code == 422
    assert client.post("/api/documents/text", json={"title": "Only title"}).status_code == 422
    assert client.post("/api/documents/text", json={"content": "Only content >= 10"}).status_code == 422


def test_api_text_over_max_length_1mb_rejected(client: TestClient):
    """Content exceeding max_length=1,000,000 must be rejected with 422."""
    res = client.post(
        "/api/documents/text",
        json={"title": "Too Huge", "content": "x" * 1_000_001},
    )
    assert res.status_code == 422


def test_api_text_large_input_200kb(client: TestClient):
    """200KB text ingestion succeeds with 202 and indexes all chunks."""
    block = "Distributed consensus with Raft ensures linearizable state machine replication.\n"
    large_content = block * (204_800 // len(block))
    assert len(large_content) >= 200_000

    res = client.post(
        "/api/documents/text",
        json={"title": "QA 200KB Raft Doc", "content": large_content},
    )
    assert res.status_code == 202, f"Expected 202, got {res.status_code}: {res.text}"
    data = res.json()
    doc_id = uuid.UUID(data["id"])
    assert data["source_type"] == "TEXT"
    assert data["user_id"] == QA_USER_ID

    # TestClient runs BackgroundTasks synchronously before returning; verify DB state
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_id).first()
        assert doc is not None
        assert doc.status == "COMPLETED", f"Expected COMPLETED, got {doc.status} ({doc.failure_reason})"
        assert doc.chunk_count > 100
    finally:
        session.close()


# ===========================================================================
# 3. INTEGRATION & RETRIEVAL TESTS (Embeddings, DB Storage, Vector Search)
# ===========================================================================

def test_e2e_text_ingestion_embedding_and_db_storage(client: TestClient):
    """End-to-end POST /api/documents/text -> ingest_text_task -> PostgreSQL + pgvector."""
    payload = {
        "title": "QA E2E Storage Doc",
        "content": (
            "DocSupport uses pgvector with HNSW cosine similarity indexing.\n"
            "Embeddings are 768-dimensional vectors normalized to unit length.\n"
            "Each chunk stores file_path, line_start, and line_end in JSONB metadata."
        ),
    }
    res = client.post("/api/documents/text", json=payload)
    assert res.status_code == 202
    doc_id = uuid.UUID(res.json()["id"])

    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_id).first()
        assert doc is not None
        assert doc.status == "COMPLETED", f"Status={doc.status}, reason={doc.failure_reason}"
        assert doc.chunk_count >= 1

        chunks = (
            session.query(DocumentChunk)
            .filter(DocumentChunk.document_id == doc_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        assert len(chunks) == doc.chunk_count
        for c in chunks:
            assert len(c.embedding) == settings.EMBEDDING_DIMENSION
            assert c.content.strip() != ""
            assert c.chunk_metadata.get("file_path") == "QA E2E Storage Doc"
            assert c.chunk_metadata.get("line_start") >= 1
            assert c.chunk_metadata.get("line_end") >= c.chunk_metadata.get("line_start")
    finally:
        session.close()


@pytest.mark.asyncio
async def test_e2e_retrieval_accuracy_on_ingested_text():
    """Ingests multi-topic text and verifies RetrievalService returns accurate top-k citations."""
    doc_id = uuid.uuid4()
    multi_topic_text = (
        "Section 1: QuantumFlux Capacitor\n"
        + ("The QuantumFlux Capacitor operates at 1.21 gigawatts and stabilizes temporal manifolds in Sector 7G. " * 10)
        + "\n\nSection 2: ZephyrDB Latency\n"
        + ("ZephyrDB achieves sub-millisecond p99 read latency using an in-memory LSM tree and NVMe write-ahead log. " * 10)
        + "\n\nSection 3: OrionAuth Token\n"
        + ("OrionAuth issues short-lived EdDSA JWT tokens with a strict 15-minute expiration and automatic key rotation. " * 10)
    )

    session = SyncSessionLocal()
    try:
        doc = Document(
            id=doc_id,
            user_id=QA_USER_ID,
            original_name="QA Retrieval Accuracy Doc",
            source_type="TEXT",
            status="PENDING",
            chunk_count=0,
        )
        session.add(doc)
        session.commit()
    finally:
        session.close()

    # Run ingestion task directly
    ingest_text_task(str(doc_id), "QA Retrieval Accuracy Doc", multi_topic_text)

    # Verify COMPLETED
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_id).first()
        assert doc is not None and doc.status == "COMPLETED"
        assert doc.chunk_count >= 3
    finally:
        session.close()

    # Query via RetrievalService using async session
    test_async_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool, future=True)
    TestAsyncSession = async_sessionmaker(bind=test_async_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with TestAsyncSession() as async_db:
            citations = await RetrievalService.search_chunks(
                db=async_db,
                document_id=doc_id,
                query="What is the p99 read latency of ZephyrDB?",
                top_k=3,
                min_similarity=0.25,
                user_id=QA_USER_ID,
            )
            assert len(citations) >= 1, "Expected at least 1 relevant citation for ZephyrDB query"
            assert "ZephyrDB" in citations[0].content, (
                f"Expected top citation to discuss ZephyrDB, got: {citations[0].content[:120]}"
            )
            assert citations[0].similarity >= 0.25
            assert citations[0].file_path == "QA Retrieval Accuracy Doc"
            assert citations[0].line_start is not None
            assert citations[0].line_end is not None

            # Cross-user isolation check
            other_citations = await RetrievalService.search_chunks(
                db=async_db,
                document_id=doc_id,
                query="What is the p99 read latency of ZephyrDB?",
                top_k=3,
                min_similarity=0.25,
                user_id="unauthorized_other_user",
            )
            assert len(other_citations) == 0, "Cross-user retrieval must return 0 citations"
    finally:
        await test_async_engine.dispose()

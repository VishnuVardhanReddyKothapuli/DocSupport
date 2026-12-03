import asyncio
import os
import re
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, func

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("ENVIRONMENT", "development")

from app.auth.dependencies import get_current_user
from app.database import AsyncSessionLocal, SyncSessionLocal, get_db
from app.main import app
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.services.parsers import DocumentParserService
from app.services.retrieval import RetrievalService
from app.services.url_validator import validate_external_url
from app.tasks.ingestion_tasks import ingest_youtube_task

QA_USER_ID = "qa_agent2_yt"
ME_AT_THE_ZOO_ID = "jNQXAC9IVRw"
RICKROLL_ID = "dQw4w9WgXcQ"


def _cleanup_qa_user_rows() -> int:
    """Deletes all Document and DocumentChunk rows for qa_agent2_yt. Returns deleted doc count."""
    session = SyncSessionLocal()
    try:
        doc_ids = [
            row[0]
            for row in session.query(Document.id)
            .filter(Document.user_id == QA_USER_ID)
            .all()
        ]
        if doc_ids:
            session.query(DocumentChunk).filter(
                DocumentChunk.document_id.in_(doc_ids)
            ).delete(synchronize_session=False)
            deleted = (
                session.query(Document)
                .filter(Document.user_id == QA_USER_ID)
                .delete(synchronize_session=False)
            )
            session.commit()
            return deleted
        return 0
    finally:
        session.close()


# ===========================================================================
# 1. FUNCTIONAL TESTS
# ===========================================================================


def test_parse_youtube_standard_watch_url():
    """Real public video via standard youtube.com/watch?v=... URL."""
    url = f"https://www.youtube.com/watch?v={ME_AT_THE_ZOO_ID}"
    chunks = DocumentParserService.parse_youtube(url)

    assert len(chunks) >= 1
    first = chunks[0]
    assert first["chunk_index"] == 0
    assert first["metadata"]["video_id"] == ME_AT_THE_ZOO_ID
    assert first["metadata"]["url"] == url
    assert first["metadata"]["title"] == f"YouTube Video: {ME_AT_THE_ZOO_ID}"
    assert first["metadata"]["file_path"] == url

    content = "\n".join(c["content"] for c in chunks)
    assert f"# Video Transcript: YouTube Video: {ME_AT_THE_ZOO_ID} ({url})" in content
    assert re.search(r"\[\d{2,}:\d{2}\]", content), "Expected [MM:SS] timestamp format"
    assert "elephants" in content.lower()


def test_parse_youtube_youtu_be_short_url_with_custom_title():
    """Real public video via youtu.be/<id> URL with custom title."""
    url = f"https://youtu.be/{ME_AT_THE_ZOO_ID}"
    chunks = DocumentParserService.parse_youtube(url, custom_title="Me at the zoo")

    assert len(chunks) >= 1
    first = chunks[0]
    assert first["metadata"]["video_id"] == ME_AT_THE_ZOO_ID
    assert first["metadata"]["url"] == url
    assert first["metadata"]["title"] == "Me at the zoo"
    assert f"# Video Transcript: Me at the zoo ({url})" in first["content"]
    assert "elephants" in first["content"].lower()


def test_parse_youtube_watch_url_with_query_params():
    """Real public video with extra query params (&t=10s)."""
    url = f"https://www.youtube.com/watch?v={RICKROLL_ID}&t=10s"
    chunks = DocumentParserService.parse_youtube(url)

    assert len(chunks) >= 1
    assert chunks[0]["metadata"]["video_id"] == RICKROLL_ID
    assert chunks[0]["metadata"]["url"] == url
    combined = "\n".join(c["content"] for c in chunks)
    assert re.search(r"\[\d{2,}:\d{2}\]", combined)
    assert "never gonna give you up" in combined.lower()


def test_parse_youtube_shorts_url():
    """YouTube Shorts URL format (youtube.com/shorts/<id>) video ID & transcript extraction."""
    url = f"https://www.youtube.com/shorts/{ME_AT_THE_ZOO_ID}"
    chunks = DocumentParserService.parse_youtube(url)

    assert len(chunks) >= 1
    assert chunks[0]["metadata"]["video_id"] == ME_AT_THE_ZOO_ID
    assert chunks[0]["metadata"]["url"] == url
    assert "elephants" in chunks[0]["content"].lower()


def test_parse_youtube_mobile_and_embed_urls():
    """Mobile (m.youtube.com) and embed (youtube.com/embed/<id>) URL formats."""
    for url in (
        f"https://m.youtube.com/watch?v={ME_AT_THE_ZOO_ID}",
        f"https://www.youtube.com/embed/{ME_AT_THE_ZOO_ID}",
    ):
        chunks = DocumentParserService.parse_youtube(url)
        assert len(chunks) >= 1
        assert chunks[0]["metadata"]["video_id"] == ME_AT_THE_ZOO_ID
        assert "elephants" in chunks[0]["content"].lower()


def test_parse_youtube_playlist_and_v_param_order():
    """URL with list= param before v= param should still extract the video ID."""
    url = f"https://www.youtube.com/watch?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf&v={ME_AT_THE_ZOO_ID}"
    chunks = DocumentParserService.parse_youtube(url)

    assert len(chunks) >= 1
    assert chunks[0]["metadata"]["video_id"] == ME_AT_THE_ZOO_ID


def test_parse_youtube_timestamp_formatting_over_one_hour():
    """Verify [MM:SS] formatting for segments at 0s, 65s, and >= 3600s."""
    fake_snippets = [
        SimpleNamespace(start=0.4, text="Intro segment."),
        SimpleNamespace(start=65.9, text="One minute five seconds."),
        SimpleNamespace(start=3665.0, text="Over one hour mark."),
    ]
    with patch("youtube_transcript_api.YouTubeTranscriptApi") as mock_cls:
        del mock_cls.get_transcript  # force v1.x branch
        mock_instance = MagicMock()
        mock_instance.fetch.return_value = fake_snippets
        mock_cls.return_value = mock_instance

        chunks = DocumentParserService.parse_youtube(
            f"https://www.youtube.com/watch?v={ME_AT_THE_ZOO_ID}"
        )

    content = chunks[0]["content"]
    assert "[00:00] Intro segment." in content
    assert "[01:05] One minute five seconds." in content
    assert "[61:05] Over one hour mark." in content


# ===========================================================================
# 2. NEGATIVE & EDGE CASE TESTS
# ===========================================================================


def test_parse_youtube_disabled_or_missing_transcript():
    """Video with disabled/missing transcripts raises a clear error."""
    from youtube_transcript_api import TranscriptsDisabled

    with patch("youtube_transcript_api.YouTubeTranscriptApi") as mock_cls:
        del mock_cls.get_transcript
        mock_instance = MagicMock()
        mock_instance.fetch.side_effect = TranscriptsDisabled(ME_AT_THE_ZOO_ID)
        mock_cls.return_value = mock_instance

        with pytest.raises(TranscriptsDisabled):
            DocumentParserService.parse_youtube(
                f"https://www.youtube.com/watch?v={ME_AT_THE_ZOO_ID}"
            )


def test_parse_youtube_nonexistent_video_id_live():
    """Non-existent / unavailable video ID against live YouTube API raises exception."""
    url = "https://www.youtube.com/watch?v=00000000000"
    with pytest.raises(Exception) as exc_info:
        DocumentParserService.parse_youtube(url)
    assert exc_info.value is not None


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "not-a-url",
        "ftp://youtube.com/watch?v=jNQXAC9IVRw",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
    ],
)
def test_parse_youtube_invalid_urls(bad_url):
    """Invalid or ID-less YouTube URLs raise ValueError."""
    with pytest.raises(ValueError):
        DocumentParserService.parse_youtube(bad_url)


@pytest.mark.parametrize(
    "non_yt_url",
    [
        "https://example.com/12345678901",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://notyoutube.com/watch?v=dQw4w9WgXcQ",
        "https://vimeo.com/12345678901",
    ],
)
def test_parse_youtube_rejects_non_youtube_domains(non_yt_url):
    """Non-YouTube domains (including lookalike subdomains) are rejected by parse_youtube."""
    with pytest.raises(ValueError, match="Invalid YouTube domain"):
        DocumentParserService.parse_youtube(non_yt_url)


@pytest.mark.parametrize(
    "ssrf_url",
    [
        "http://127.0.0.1/watch?v=dQw4w9WgXcQ",
        "http://localhost/watch?v=dQw4w9WgXcQ",
        "http://169.254.169.254/watch?v=dQw4w9WgXcQ",
        "http://10.0.0.1/watch?v=dQw4w9WgXcQ",
        "--upload-pack=evil",
    ],
)
def test_ssrf_blocks_unsafe_youtube_urls(ssrf_url):
    """SSRF validator and /api/documents/youtube route reject internal/local/invalid URLs with 400."""
    with pytest.raises(HTTPException) as exc:
        validate_external_url(ssrf_url, label="YouTube URL")
    assert exc.value.status_code == 400

    async def fake_db():
        yield AsyncMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    try:
        client = TestClient(app)
        res = client.post("/api/documents/youtube", json={"url": ssrf_url})
        assert res.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_youtube_route_accepts_non_youtube_domain_then_fails_async():
    """
    Documented behavior check: /api/documents/youtube only runs validate_external_url
    (not YouTube domain check), so https://example.com/12345678901 returns 202
    if not validated at route level, and only fails later in ingest_youtube_task.
    """
    from app.database import get_db

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    async def fake_refresh(obj):
        from datetime import datetime, timezone
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)
        if getattr(obj, "updated_at", None) is None:
            obj.updated_at = datetime.now(timezone.utc)

    mock_db.refresh = AsyncMock(side_effect=fake_refresh)

    async def fake_db():
        yield mock_db

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = lambda: QA_USER_ID
    try:
        with patch("app.routes.documents.dispatch_task") as mock_dispatch:
            client = TestClient(app)
            res = client.post(
                "/api/documents/youtube",
                json={"url": "https://example.com/12345678901"},
            )
            # Fixed: /api/documents/youtube now rejects non-YouTube domains synchronously with 400
            assert res.status_code == 400
            assert not mock_dispatch.called
    finally:
        app.dependency_overrides.clear()


def test_parse_youtube_long_transcript_chunking():
    """Long transcript (250 segments, >12k chars) is chunked into multiple sequential chunks."""
    fake_snippets = [
        SimpleNamespace(
            start=float(i * 10),
            text=f"Segment {i:03d}: discussing distributed systems, vector databases, and retrieval.",
        )
        for i in range(250)
    ]
    url = f"https://www.youtube.com/watch?v={ME_AT_THE_ZOO_ID}"
    with patch("youtube_transcript_api.YouTubeTranscriptApi") as mock_cls:
        del mock_cls.get_transcript
        mock_instance = MagicMock()
        mock_instance.fetch.return_value = fake_snippets
        mock_cls.return_value = mock_instance

        chunks = DocumentParserService.parse_youtube(url, custom_title="Long Video Test")

    assert len(chunks) > 10
    header = f"# Video Transcript: Long Video Test ({url})\n"
    for idx, chunk in enumerate(chunks):
        assert chunk["chunk_index"] == idx
        assert chunk["content"].startswith(header)
        body = chunk["content"][len(header):]
        assert len(body) <= 900
        assert chunk["metadata"]["video_id"] == ME_AT_THE_ZOO_ID
        assert chunk["metadata"]["title"] == "Long Video Test"


# ===========================================================================
# 3. INTEGRATION & RETRIEVAL TESTS (REAL POSTGRES + EMBEDDINGS + CLEANUP)
# ===========================================================================


def test_e2e_youtube_ingestion_embedding_and_retrieval():
    """
    Full E2E integration:
    1. Creates Document row in PostgreSQL (status=PENDING)
    2. Runs ingest_youtube_task on real YouTube video jNQXAC9IVRw
    3. Verifies Document status=COMPLETED, chunk_count > 0, DocumentChunk embeddings
    4. Runs RetrievalService.search_chunks and verifies semantic retrieval & tenant isolation
    5. Cleans up all rows for user_id='qa_agent2_yt'
    """
    _cleanup_qa_user_rows()
    url = f"https://www.youtube.com/watch?v={ME_AT_THE_ZOO_ID}"
    doc_id = uuid.uuid4()

    session = SyncSessionLocal()
    try:
        doc = Document(
            id=doc_id,
            user_id=QA_USER_ID,
            original_name="QA Agent2 Me at the zoo",
            source_type="YOUTUBE",
            source_url=url,
            status="PENDING",
            chunk_count=0,
        )
        session.add(doc)
        session.commit()
    finally:
        session.close()

    try:
        ingest_youtube_task(str(doc_id), url, "QA Agent2 Me at the zoo")

        verify_session = SyncSessionLocal()
        try:
            refreshed = verify_session.query(Document).filter(Document.id == doc_id).first()
            assert refreshed is not None
            assert refreshed.status == "COMPLETED", f"Unexpected status: {refreshed.status}, reason: {refreshed.failure_reason}"
            assert refreshed.chunk_count > 0
            assert refreshed.failure_reason is None

            chunks = (
                verify_session.query(DocumentChunk)
                .filter(DocumentChunk.document_id == doc_id)
                .all()
            )
            assert len(chunks) == refreshed.chunk_count
            assert len(chunks[0].embedding) == 768
            assert chunks[0].chunk_metadata.get("video_id") == ME_AT_THE_ZOO_ID
            assert chunks[0].chunk_metadata.get("url") == url
            assert chunks[0].chunk_metadata.get("title") == "QA Agent2 Me at the zoo"
        finally:
            verify_session.close()

        async def _run_retrieval():
            async with AsyncSessionLocal() as async_db:
                hits = await RetrievalService.search_chunks(
                    db=async_db,
                    document_id=doc_id,
                    query="elephants in front of the zoo",
                    top_k=5,
                    min_similarity=0.25,
                    user_id=QA_USER_ID,
                )
                wrong_user_hits = await RetrievalService.search_chunks(
                    db=async_db,
                    document_id=doc_id,
                    query="elephants in front of the zoo",
                    top_k=5,
                    min_similarity=0.25,
                    user_id="unauthorized_other_user",
                )
                return hits, wrong_user_hits

        hits, wrong_user_hits = asyncio.run(_run_retrieval())
        assert len(hits) >= 1, "Expected at least 1 relevant citation from YouTube transcript"
        assert "elephants" in hits[0].content.lower()
        assert hits[0].similarity >= 0.25
        assert hits[0].url == url
        assert wrong_user_hits == [], "Tenant isolation failed: wrong user_id returned chunks"
    finally:
        _cleanup_qa_user_rows()
        check_session = SyncSessionLocal()
        try:
            remaining = check_session.query(Document).filter(Document.user_id == QA_USER_ID).count()
            assert remaining == 0, f"Cleanup failed: {remaining} docs still present"
        finally:
            check_session.close()


def test_e2e_youtube_task_marks_failed_on_non_youtube_url():
    """Verify ingest_youtube_task marks Document FAILED with failure_reason for non-YouTube URL."""
    _cleanup_qa_user_rows()
    bad_url = "https://example.com/12345678901"
    doc_id = uuid.uuid4()

    session = SyncSessionLocal()
    try:
        doc = Document(
            id=doc_id,
            user_id=QA_USER_ID,
            original_name=bad_url,
            source_type="YOUTUBE",
            source_url=bad_url,
            status="PENDING",
            chunk_count=0,
        )
        session.add(doc)
        session.commit()
    finally:
        session.close()

    try:
        ingest_youtube_task(str(doc_id), bad_url, None)

        verify_session = SyncSessionLocal()
        try:
            refreshed = verify_session.query(Document).filter(Document.id == doc_id).first()
            assert refreshed is not None
            assert refreshed.status == "FAILED"
            assert refreshed.failure_reason is not None
            assert "Invalid YouTube domain" in refreshed.failure_reason
        finally:
            verify_session.close()
    finally:
        _cleanup_qa_user_rows()

"""
QA Agent 3 — Webpage Ingestion Specialist Test Suite
Scope:
  - backend/app/routes/documents.py (/api/documents/web)
  - backend/app/services/parsers.py (DocumentParserService.parse_website)
  - backend/app/services/url_validator.py (validate_external_url)
  - backend/app/tasks/ingestion_tasks.py (ingest_web_task)
  - End-to-end embedding + pgvector retrieval + cleanup under user_id="qa_agent3_web"
"""

import http.server
import os
import socket
import sys
import threading
import uuid
from pathlib import Path
from typing import Tuple

import pytest
import requests
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("ENVIRONMENT", "development")

from app.auth.dependencies import get_current_user
from app.database import AsyncSessionLocal, SyncSessionLocal
from app.main import app
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.services.parsers import DocumentParserService
from app.services.retrieval import RetrievalService
from app.services.url_validator import validate_external_url
from app.tasks.ingestion_tasks import ingest_web_task

TEST_USER_ID = "qa_agent3_web"


# ---------------------------------------------------------------------------
# Local HTTP Test Server Helper (for controlled edge-case & redirect tests)
# ---------------------------------------------------------------------------
class _MockWebHandler(http.server.BaseHTTPRequestHandler):
    routes = {}

    def log_message(self, format, *args):
        pass  # Suppress noisy HTTP server logs

    def do_GET(self):
        route = self.routes.get(self.path)
        if route is None:
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body><h1>404 Not Found</h1></body></html>")
            return

        status_code, headers, body = route
        self.send_response(status_code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        if isinstance(body, str):
            body = body.encode("utf-8")
        # Stream in 64KB chunks if large
        chunk_size = 65536
        for i in range(0, len(body), chunk_size):
            try:
                self.wfile.write(body[i : i + chunk_size])
            except BrokenPipeError:
                break


def _start_local_server(routes: dict) -> Tuple[http.server.ThreadingHTTPServer, int]:
    class CustomHandler(_MockWebHandler):
        pass

    CustomHandler.routes = routes
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CustomHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _cleanup_test_user_rows():
    """Remove all Document and DocumentChunk rows created under qa_agent3_web."""
    session = SyncSessionLocal()
    try:
        docs = session.query(Document).filter(Document.user_id == TEST_USER_ID).all()
        for doc in docs:
            session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete()
            session.delete(doc)
        session.commit()
    finally:
        session.close()


# ===========================================================================
# 1. FUNCTIONAL TESTS (Real Public Webpages & HTML Parsing)
# ===========================================================================
def test_01_parse_real_example_com():
    """Functional: Parse https://example.com and verify chunks, title, metadata."""
    chunks = DocumentParserService.parse_website("https://example.com")
    assert len(chunks) >= 1, "Expected at least 1 chunk from example.com"

    first = chunks[0]
    assert first["chunk_index"] == 0
    assert "Example Domain" in first["content"]
    meta = first["metadata"]
    assert meta["url"] == "https://example.com"
    assert "Example Domain" in meta["page_title"]
    assert meta["file_path"] == "https://example.com"
    assert meta["line_start"] == 1
    assert first["content"].startswith("# Source: ")


def test_02_parse_real_docs_python_json():
    """Functional: Parse https://docs.python.org/3/library/json.html and verify chunking & metadata."""
    url = "https://docs.python.org/3/library/json.html"
    chunks = DocumentParserService.parse_website(url)
    assert len(chunks) > 5, f"Expected multiple chunks from Python json docs, got {len(chunks)}"

    full_text = "\n".join(c["content"] for c in chunks)
    assert "json.dumps" in full_text
    assert "json.loads" in full_text

    # Verify chunk_index, line_start progression, and metadata
    for idx, c in enumerate(chunks):
        assert c["chunk_index"] == idx
        assert c["metadata"]["url"] == url
        assert c["metadata"]["line_start"] == idx * 15 + 1
        assert "json" in c["metadata"]["page_title"].lower()
        # Ensure <script> / <style> / <nav> / <footer> / <header> / <svg> / <iframe> tags' raw markup is stripped
        assert "<script" not in c["content"].lower()
        assert "<style" not in c["content"].lower()
        assert "<svg" not in c["content"].lower()
        assert "<iframe" not in c["content"].lower()


def test_03_parse_strips_unwanted_html_tags_and_cleans_text():
    """Functional: Verify removal of <script>, <style>, <noscript>, <svg>, <iframe>, <nav>, <footer>, <header>."""
    html = """<!DOCTYPE html>
    <html>
      <head>
        <title>  Clean Test Page  </title>
        <style>body { color: red; } .hidden-css { display: none; }</style>
        <script>var SECRET_JS = "SHOULD_NOT_APPEAR";</script>
      </head>
      <body>
        <header>HEADER_BANNER_TEXT</header>
        <nav><a href="/home">NAV_LINK_HOME</a></nav>
        <noscript>NOSCRIPT_FALLBACK_TEXT</noscript>
        <svg><text>SVG_TEXT_CONTENT</text></svg>
        <iframe src="https://example.com">IFRAME_FALLBACK_TEXT</iframe>
        <main>
          <h1>Main Article Heading</h1>
          <p>This is the core documentation paragraph.</p>
        </main>
        <footer>FOOTER_COPYRIGHT_TEXT</footer>
      </body>
    </html>"""
    server, port = _start_local_server({
        "/clean": (200, {"Content-Type": "text/html; charset=utf-8"}, html)
    })
    try:
        chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/clean")
        assert len(chunks) == 1
        content = chunks[0]["content"]
        assert "Main Article Heading" in content
        assert "This is the core documentation paragraph." in content
        assert chunks[0]["metadata"]["page_title"] == "Clean Test Page"

        for forbidden in [
            "SHOULD_NOT_APPEAR",
            "hidden-css",
            "HEADER_BANNER_TEXT",
            "NAV_LINK_HOME",
            "NOSCRIPT_FALLBACK_TEXT",
            "SVG_TEXT_CONTENT",
            "IFRAME_FALLBACK_TEXT",
            "FOOTER_COPYRIGHT_TEXT",
        ]:
            assert forbidden not in content, f"Stripped tag content leaked: {forbidden}"
    finally:
        server.shutdown()


def test_04_custom_title_override():
    """Functional: custom_title overrides HTML <title> in metadata and chunk header."""
    html = "<html><head><title>Original HTML Title</title></head><body><p>Body text here.</p></body></html>"
    server, port = _start_local_server({
        "/title": (200, {"Content-Type": "text/html; charset=utf-8"}, html)
    })
    try:
        chunks = DocumentParserService.parse_website(
            f"http://127.0.0.1:{port}/title",
            custom_title="Custom Override Title",
        )
        assert len(chunks) == 1
        assert chunks[0]["metadata"]["page_title"] == "Custom Override Title"
        assert chunks[0]["content"].startswith("# Source: Custom Override Title (")
    finally:
        server.shutdown()


def test_05_utf8_meta_charset_without_http_charset_header():
    """Edge/Encoding: UTF-8 page where HTTP Content-Type omits charset=utf-8 (requests defaults to ISO-8859-1)."""
    html = (
        '<html><head><meta charset="utf-8"><title>UTF8 Test — Café</title></head>'
        "<body><p>Price: €50 — naïve résumé 🚀</p></body></html>"
    )
    server, port = _start_local_server({
        "/utf8": (200, {"Content-Type": "text/html"}, html)  # Note: NO charset=utf-8 in HTTP header
    })
    try:
        chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/utf8")
        content = chunks[0]["content"]
        assert "Café" in content and "€50" in content and "résumé" in content, (
            f"UTF-8 mojibake detected when HTTP Content-Type omits charset: {content!r}"
        )
    finally:
        server.shutdown()


# ===========================================================================
# 2. NEGATIVE / EDGE / SECURITY TESTS
# ===========================================================================
@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "-http://example.com",
        "ftp://example.com/resource",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "not-a-valid-url",
        "https://nonexistent.invalid.domain.qa.test",
    ],
)
def test_06_invalid_urls_rejected(bad_url):
    """Negative: Invalid schemes, empty strings, leading dash, unresolvable hostnames return 400."""
    with pytest.raises(HTTPException) as exc:
        validate_external_url(bad_url, label="Website URL")
    assert exc.value.status_code == 400


@pytest.mark.parametrize(
    "ssrf_url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:8000/api/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:8000/",
        "http://localhost.localdomain/",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://172.16.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
    ],
)
def test_07_ssrf_private_ips_blocked(ssrf_url):
    """Security: Direct SSRF / private / loopback / link-local URLs are blocked with 400."""
    with pytest.raises(HTTPException) as exc:
        validate_external_url(ssrf_url, label="Website URL")
    assert exc.value.status_code == 400


def test_08_ssrf_ipv4_mapped_ipv6_blocked():
    """Security: IPv4-mapped IPv6 loopback http://[::ffff:127.0.0.1]/ should be blocked."""
    with pytest.raises(HTTPException) as exc:
        validate_external_url("http://[::ffff:127.0.0.1]/", label="Website URL")
    assert exc.value.status_code == 400


def test_09_ssrf_redirect_to_private_ip_blocked():
    """Security: requests.get in parse_website MUST NOT follow HTTP 302 redirects to private/loopback IPs."""
    secret_hit = {"hit": False}

    class RedirectAndSecretHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/redirect-to-internal":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/internal-secret")
                self.end_headers()
            elif self.path == "/internal-secret":
                secret_hit["hit"] = True
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<html><body><p>INTERNAL_METADATA_SECRET</p></body></html>")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RedirectAndSecretHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Call parse_website on /redirect-to-internal.
        # Expected secure behavior: should NOT fetch /internal-secret via redirect without re-validating.
        try:
            chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/redirect-to-internal")
            leaked = any("INTERNAL_METADATA_SECRET" in c["content"] for c in chunks)
        except Exception:
            leaked = False

        assert not secret_hit["hit"] and not leaked, (
            "SSRF Redirect Vulnerability: parse_website followed 302 redirect to private IP 127.0.0.1 "
            "and fetched internal content without re-validating redirect target!"
        )
    finally:
        server.shutdown()


def test_10_broken_404_link_fails():
    """Negative: 404 Not Found raises HTTPError in parse_website."""
    server, port = _start_local_server({})
    try:
        with pytest.raises(requests.HTTPError) as exc:
            DocumentParserService.parse_website(f"http://127.0.0.1:{port}/does-not-exist-404")
        assert exc.value.response.status_code == 404
    finally:
        server.shutdown()


def test_11_large_webpage_exceeds_5mb_cap():
    """Edge: Webpage > 5 MB raises ValueError('Webpage content exceeds 5 MB limit.')."""
    big_body = b"<html><body><p>" + (b"A" * (5 * 1024 * 1024 + 1024)) + b"</p></body></html>"
    server, port = _start_local_server({
        "/large": (200, {"Content-Type": "text/html; charset=utf-8"}, big_body)
    })
    try:
        with pytest.raises(ValueError, match="5 MB limit"):
            DocumentParserService.parse_website(f"http://127.0.0.1:{port}/large")
    finally:
        server.shutdown()


def test_12_js_rendered_empty_body_no_title():
    """Edge: JS-rendered SPA with empty body and no <title> yields 0 chunks."""
    html = '<html><head></head><body><div id="root"></div><script>renderApp();</script></body></html>'
    server, port = _start_local_server({
        "/spa-notitle": (200, {"Content-Type": "text/html; charset=utf-8"}, html)
    })
    try:
        chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/spa-notitle")
        assert chunks == [], f"Expected 0 chunks for empty SPA, got {chunks}"
    finally:
        server.shutdown()


def test_13_js_rendered_empty_body_with_title_should_not_index_title_only():
    """Edge: JS-rendered SPA with <title>My React App</title> and empty <body> should yield 0 chunks, not index <title> alone."""
    html = (
        '<html><head><title>My React App</title></head>'
        '<body><div id="root"></div><script>window.__DATA__={};</script></body></html>'
    )
    server, port = _start_local_server({
        "/spa-title": (200, {"Content-Type": "text/html; charset=utf-8"}, html)
    })
    try:
        chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/spa-title")
        assert chunks == [], (
            f"Empty-body SPA with <title> produced bogus chunk(s) from <head><title>: {chunks}"
        )
    finally:
        server.shutdown()


# ===========================================================================
# 3. BOILERPLATE / COOKIE BANNER / AD LEAKAGE & END-TO-END RETRIEVAL TESTS
# ===========================================================================
def test_14_cookie_banner_ads_boilerplate_leakage():
    """Quality: Check whether cookie banners, GDPR dialogs, and ad sidebars leak into chunks."""
    html = """<!DOCTYPE html>
    <html>
      <head><title>Product Docs</title></head>
      <body>
        <div id="cookie-consent-banner" class="cookie-banner">
          We use cookies to personalize content and ads. Click Accept All Cookies to continue.
        </div>
        <aside class="advertisement sidebar-ads">
          SPONSORED AD: Buy SuperWidget 3000 today for 50% off!
        </aside>
        <main>
          <article>
            <h1>Authentication Guide</h1>
            <p>Use Bearer tokens in the Authorization header to authenticate API requests.</p>
          </article>
        </main>
      </body>
    </html>"""
    server, port = _start_local_server({
        "/boilerplate": (200, {"Content-Type": "text/html; charset=utf-8"}, html)
    })
    try:
        chunks = DocumentParserService.parse_website(f"http://127.0.0.1:{port}/boilerplate")
        full_text = "\n".join(c["content"] for c in chunks)
        assert "Use Bearer tokens" in full_text
        assert "Accept All Cookies" not in full_text, "Cookie banner leaked into chunks!"
        assert "SPONSORED AD" not in full_text, "Sidebar advertisement leaked into chunks!"
    finally:
        server.shutdown()


def test_15_docs_python_sidebar_boilerplate_check():
    """Quality: Check if Sphinx sidebar/boilerplate leaks in real https://docs.python.org/3/library/json.html."""
    chunks = DocumentParserService.parse_website("https://docs.python.org/3/library/json.html")
    first_chunk = chunks[0]["content"]
    # Sphinx docs have a <div class="sphinxsidebar"> with "Table of Contents", "Previous topic", "Next topic"
    leaked_markers = [m for m in ["Previous topic", "Next topic", "Quick search"] if m in first_chunk]
    assert not leaked_markers, (
        f"Sphinx sidebar boilerplate leaked into first chunk of Python docs: {leaked_markers}"
    )


def test_16_api_route_post_web_rejects_ssrf_and_accepts_public_url(monkeypatch):
    """API Route: POST /api/documents/web validates SSRF (400) and accepts public URL (202), cleaning up DB."""
    from app.routes import documents as doc_routes

    dispatched = []
    monkeypatch.setattr(
        doc_routes,
        "dispatch_task",
        lambda task_fn, *args, **kwargs: dispatched.append((task_fn.__name__, args)),
    )
    app.dependency_overrides[get_current_user] = lambda: TEST_USER_ID
    try:
        client = TestClient(app)

        # 1. SSRF URL rejected with 400
        res_bad = client.post(
            "/api/documents/web",
            json={"url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert res_bad.status_code == 400

        # 2. Valid public URL accepted with 202
        res_ok = client.post(
            "/api/documents/web",
            json={"url": "https://example.com", "title": "QA Agent3 Example"},
        )
        assert res_ok.status_code == 202, f"Expected 202, got {res_ok.status_code}: {res_ok.text}"
        body = res_ok.json()
        assert body["source_type"] == "WEBSITE"
        assert body["source_url"] == "https://example.com"
        assert body["status"] == "PENDING"
        assert body["user_id"] == TEST_USER_ID
        assert len(dispatched) == 1
        assert dispatched[0][0] == "ingest_web_task"
    finally:
        app.dependency_overrides.clear()
        _cleanup_test_user_rows()


@pytest.mark.asyncio
async def test_17_e2e_ingest_web_task_embedding_and_retrieval():
    """E2E: Ingest https://docs.python.org/3/library/json.html via ingest_web_task, embed, search via RetrievalService, and clean up."""
    url = "https://docs.python.org/3/library/json.html"
    doc_id = uuid.uuid4()

    # 1. Insert PENDING Document row under qa_agent3_web
    session = SyncSessionLocal()
    try:
        doc = Document(
            id=doc_id,
            user_id=TEST_USER_ID,
            original_name="QA Agent3 Python JSON Docs",
            source_type="WEBSITE",
            source_url=url,
            status="PENDING",
            chunk_count=0,
        )
        session.add(doc)
        session.commit()
    finally:
        session.close()

    try:
        # 2. Run ingest_web_task synchronously
        ingest_web_task(str(doc_id), url, "QA Agent3 Python JSON Docs")

        # 3. Verify Document status == COMPLETED and chunk_count > 0
        session = SyncSessionLocal()
        try:
            refreshed = session.query(Document).filter(Document.id == doc_id).first()
            assert refreshed is not None
            assert refreshed.status == "COMPLETED", f"Expected COMPLETED, got {refreshed.status}: {refreshed.failure_reason}"
            assert refreshed.chunk_count > 0
            chunk_rows = session.query(DocumentChunk).filter(DocumentChunk.document_id == doc_id).count()
            assert chunk_rows == refreshed.chunk_count
        finally:
            session.close()

        # 4. Run pgvector RetrievalService semantic search (use a fresh async engine bound to this event loop)
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
        from app.config import settings

        local_engine = create_async_engine(settings.DATABASE_URL, echo=False, future=True)
        LocalAsyncSession = async_sessionmaker(bind=local_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with LocalAsyncSession() as async_db:
                citations = await RetrievalService.search_chunks(
                    db=async_db,
                    document_id=doc_id,
                    query="How to serialize Python dictionary to JSON string using json.dumps",
                    top_k=5,
                    min_similarity=0.25,
                    user_id=TEST_USER_ID,
                )
                assert len(citations) > 0, "RetrievalService returned 0 citations for Python json.dumps query!"
                top = citations[0]
                assert top.url == url
                assert top.line_start is not None and top.line_start >= 1
                assert top.similarity >= 0.25
                combined = " ".join(c.content for c in citations)
                assert "dumps" in combined or "JSON" in combined
        finally:
            await local_engine.dispose()
    finally:
        # 5. Clean up all test DB rows under qa_agent3_web
        _cleanup_test_user_rows()
        # Verify cleanup
        session = SyncSessionLocal()
        try:
            remaining = session.query(Document).filter(Document.user_id == TEST_USER_ID).count()
            assert remaining == 0, f"Cleanup failed: {remaining} rows left for {TEST_USER_ID}"
        finally:
            session.close()

import os
import re
import sys
import uuid
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app
from app.auth.dependencies import get_current_user
from app.database import SyncSessionLocal, async_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from app.models.document import Document
from app.models.chunk import DocumentChunk
from app.services.git_loader_service import GitLoaderService
from app.services.retrieval import RetrievalService
from app.tasks.ingestion_tasks import ingest_git_repo_task

TEST_USER_ID = "qa_agent5_git"
SMALL_PY_REPO = "https://github.com/kennethreitz/samplemod"
HELLO_WORLD_REPO = "https://github.com/octocat/Hello-World"


def _list_git_loader_temp_dirs() -> set[str]:
    tmp_root = Path(tempfile.gettempdir())
    return {p.name for p in tmp_root.glob("git_loader_*") if p.is_dir()}


def _force_remove_leftovers(before: set[str], after: set[str]) -> list[str]:
    """Removes any newly created git_loader_* temp dirs and returns their names."""
    leaked = sorted(after - before)
    tmp_root = Path(tempfile.gettempdir())

    def _on_rm_error(func, path, exc_info):
        os.chmod(path, 0o700)
        func(path)

    for name in leaked:
        shutil.rmtree(tmp_root / name, onerror=_on_rm_error)
    return leaked


def _cleanup_test_db_rows():
    session = SyncSessionLocal()
    try:
        docs = session.query(Document).filter(Document.user_id == TEST_USER_ID).all()
        for doc in docs:
            session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete()
            session.delete(doc)
        session.commit()
    finally:
        session.close()


@pytest.fixture(autouse=True)
def cleanup_db_after_test():
    yield
    _cleanup_test_db_rows()


# ---------------------------------------------------------------------------
# 1. FUNCTIONAL TESTS
# ---------------------------------------------------------------------------

def test_func_clone_public_python_repo_and_metadata():
    """Clones a real small public GitHub repo and checks commit hash, file discovery, metadata, and temp cleanup."""
    before_dirs = _list_git_loader_temp_dirs()
    loader = GitLoaderService(repo_url=SMALL_PY_REPO)
    result = loader.process_repository()
    after_dirs = _list_git_loader_temp_dirs()
    leaked = _force_remove_leftovers(before_dirs, after_dirs)

    assert re.fullmatch(r"[0-9a-f]{40}", result["commit_hash"]), f"Invalid commit hash: {result['commit_hash']}"
    assert result["branch"] == "default"
    assert len(result["files_indexed"]) > 0, "Expected at least one indexed file"
    assert any(f.endswith(".py") for f in result["files_indexed"]), f"Expected .py files in {result['files_indexed']}"

    chunks = result["chunks"]
    assert len(chunks) > 0, "Expected extracted code chunks"

    for c in chunks:
        meta = c["metadata"]
        assert meta["file_path"], "Missing file_path"
        assert "\\" not in meta["file_path"], f"Non-POSIX path separator in {meta['file_path']}"
        assert meta["line_start"] >= 1
        assert meta["line_end"] >= meta["line_start"]
        assert meta["total_file_lines"] >= 1
        assert meta["git_commit_hash"] == result["commit_hash"]
        assert meta["source_url"] == SMALL_PY_REPO
        assert f"File: {meta['file_path']} | Lines {meta['line_start']}-{meta['line_end']}" in c["content"]

    assert leaked == [], f"Temporary git_loader_* directory leaked in %TEMP%: {leaked}"


def test_func_explicit_branch_and_hello_world():
    """Tests explicit branch handling on octocat/Hello-World."""
    before_dirs = _list_git_loader_temp_dirs()
    loader = GitLoaderService(repo_url=HELLO_WORLD_REPO, branch="master")
    result = loader.process_repository()
    after_dirs = _list_git_loader_temp_dirs()
    leaked = _force_remove_leftovers(before_dirs, after_dirs)

    assert re.fullmatch(r"[0-9a-f]{40}", result["commit_hash"])
    assert result["branch"] == "master"
    # Note: octocat/Hello-World only has an extensionless 'README' file
    assert leaked == [], f"Temporary git_loader_* directory leaked in %TEMP%: {leaked}"


def test_func_api_endpoint_dispatches_and_persists_document():
    """Tests POST /api/documents/git creates a PENDING GIT document and dispatches the task."""
    app.dependency_overrides[get_current_user] = lambda: TEST_USER_ID
    try:
        with patch("app.routes.ingest_git.dispatch_task") as mock_dispatch:
            client = TestClient(app)
            resp = client.post(
                "/api/documents/git",
                json={
                    "repo_url": SMALL_PY_REPO,
                    "branch": "master",
                    "name": "QA SampleMod",
                },
            )
            assert resp.status_code == 202, resp.text
            data = resp.json()
            assert data["source_type"] == "GIT"
            assert data["status"] == "PENDING"
            assert data["original_name"] == "QA SampleMod"
            assert data["git_branch"] == "master"
            assert mock_dispatch.called
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 2. EXCLUSIONS VERIFICATION
# ---------------------------------------------------------------------------

def _build_exclusion_fixture(target_dir: Path):
    """Populates a synthetic repo directory to test all exclusion rules."""
    # .git directory
    (target_dir / ".git" / "objects").mkdir(parents=True, exist_ok=True)
    (target_dir / ".git" / "config").write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")

    # node_modules directory
    (target_dir / "node_modules" / "lodash").mkdir(parents=True, exist_ok=True)
    (target_dir / "node_modules" / "lodash" / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

    # minified JS
    (target_dir / "app.min.js").write_text("function a(){return 1;}\n", encoding="utf-8")
    (target_dir / "vendor-min.js").write_text("function b(){return 2;}\n", encoding="utf-8")

    # lockfile
    (target_dir / "package-lock.json").write_text('{"name": "test"}\n', encoding="utf-8")

    # .env and secrets
    (target_dir / ".env").write_text("SECRET_KEY=supersecret\n", encoding="utf-8")
    (target_dir / ".env.local").write_text("API_KEY=local_secret\n", encoding="utf-8")
    (target_dir / "secrets.json").write_text('{"api_key": "sk-live-secret-12345"}\n', encoding="utf-8")

    # binary files: (1) non-UTF8 bytes, (2) valid UTF-8 with null bytes
    (target_dir / "bad_utf8.py").write_bytes(b"\xff\xfe\x00\x01binary_payload")
    (target_dir / "null_bytes.py").write_bytes(b"print('hello')\x00\x00\x00binary_tail")

    # >1MB file
    (target_dir / "huge.py").write_text("x = 1\n" * 200_000, encoding="utf-8")  # ~1.2 MB

    # valid files that SHOULD be indexed
    (target_dir / "README.md").write_text("# Sample Project\n\nThis is a valid markdown readme.\n", encoding="utf-8")
    (target_dir / "main.py").write_text("def greet(name: str) -> str:\n    return f'Hello, {name}'\n", encoding="utf-8")


def test_exclusions_standard_skips():
    """Verifies .git, node_modules, .min.js, lockfiles, .env, >1MB, and invalid-UTF8 binary files are skipped."""
    loader = GitLoaderService(repo_url="https://github.com/example/fixture")

    def fake_clone(target_dir: str) -> str:
        _build_exclusion_fixture(Path(target_dir))
        return "a" * 40

    with patch.object(loader, "_clone_repository", side_effect=fake_clone):
        result = loader.process_repository()

    indexed = set(result["files_indexed"])
    assert "README.md" in indexed
    assert "main.py" in indexed

    assert ".git/config" not in indexed
    assert "node_modules/lodash/index.js" not in indexed
    assert "app.min.js" not in indexed
    assert "vendor-min.js" not in indexed
    assert "package-lock.json" not in indexed
    assert ".env" not in indexed
    assert ".env.local" not in indexed
    assert "huge.py" not in indexed
    assert "bad_utf8.py" not in indexed


def test_exclusions_binary_with_null_bytes():
    """Verifies whether a file containing null bytes (\\x00) but valid ASCII/UTF-8 prefix is skipped as binary."""
    loader = GitLoaderService(repo_url="https://github.com/example/fixture")

    def fake_clone(target_dir: str) -> str:
        _build_exclusion_fixture(Path(target_dir))
        return "a" * 40

    with patch.object(loader, "_clone_repository", side_effect=fake_clone):
        result = loader.process_repository()

    indexed = set(result["files_indexed"])
    assert "null_bytes.py" not in indexed, "Binary file with null bytes (\\x00) was NOT skipped!"


def test_exclusions_secrets_json():
    """Verifies whether secrets.json is skipped by secret/exclusion filtering."""
    loader = GitLoaderService(repo_url="https://github.com/example/fixture")

    def fake_clone(target_dir: str) -> str:
        _build_exclusion_fixture(Path(target_dir))
        return "a" * 40

    with patch.object(loader, "_clone_repository", side_effect=fake_clone):
        result = loader.process_repository()

    indexed = set(result["files_indexed"])
    assert "secrets.json" not in indexed, "secrets.json was indexed despite containing secrets!"


# ---------------------------------------------------------------------------
# 3. NEGATIVE & EDGE CASES
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_url", ["", "not-a-url", "ftp://example.com/repo.git"])
def test_negative_invalid_repo_urls_api(bad_url):
    app.dependency_overrides[get_current_user] = lambda: TEST_USER_ID
    try:
        client = TestClient(app)
        resp = client.post("/api/documents/git", json={"repo_url": bad_url})
        assert resp.status_code == 400, f"Expected 400 for {bad_url!r}, got {resp.status_code}: {resp.text}"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("file_url", ["file:///etc/passwd", "file:///C:/Windows/win.ini"])
def test_negative_file_url_blocked_api_and_service(file_url):
    app.dependency_overrides[get_current_user] = lambda: TEST_USER_ID
    try:
        client = TestClient(app)
        resp = client.post("/api/documents/git", json={"repo_url": file_url})
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.clear()

    loader = GitLoaderService(repo_url=file_url)
    with pytest.raises(RuntimeError, match="Git clone failed"):
        loader.process_repository()


def test_negative_dash_prefixed_url_and_branch():
    app.dependency_overrides[get_current_user] = lambda: TEST_USER_ID
    try:
        client = TestClient(app)
        resp_url = client.post("/api/documents/git", json={"repo_url": "--upload-pack=evil"})
        assert resp_url.status_code == 400

        resp_branch = client.post(
            "/api/documents/git",
            json={"repo_url": HELLO_WORLD_REPO, "branch": "--upload-pack=evil"},
        )
        assert resp_branch.status_code == 400
    finally:
        app.dependency_overrides.clear()

    with pytest.raises(ValueError, match="cannot start with '-'"):
        GitLoaderService(repo_url="-evil").process_repository()

    with pytest.raises(ValueError, match="cannot start with '-'"):
        GitLoaderService(repo_url=HELLO_WORLD_REPO, branch="-evil").process_repository()


def test_negative_nonexistent_repo():
    before_dirs = _list_git_loader_temp_dirs()
    loader = GitLoaderService(repo_url="https://github.com/octocat/nonexistent-repo-qa-agent5-99999")
    with pytest.raises(RuntimeError, match="Git clone failed"):
        loader.process_repository()
    after_dirs = _list_git_loader_temp_dirs()
    leaked = _force_remove_leftovers(before_dirs, after_dirs)
    assert leaked == [], f"Temp dir leaked on failed clone: {leaked}"


def test_negative_nonexistent_branch():
    before_dirs = _list_git_loader_temp_dirs()
    loader = GitLoaderService(repo_url=HELLO_WORLD_REPO, branch="nonexistent-branch-qa-agent5-99999")
    with pytest.raises(RuntimeError, match="Git clone failed"):
        loader.process_repository()
    after_dirs = _list_git_loader_temp_dirs()
    leaked = _force_remove_leftovers(before_dirs, after_dirs)
    assert leaked == [], f"Temp dir leaked on failed branch clone: {leaked}"


def test_negative_pat_redaction_on_clone_failure():
    secret_pat = "ghp_QA5SUPERSECRETTOKEN987654321"
    loader = GitLoaderService(
        repo_url="https://github.com/octocat/nonexistent-repo-qa-agent5-99999",
        access_token=secret_pat,
    )
    with pytest.raises(RuntimeError) as exc_info:
        loader.process_repository()
    assert secret_pat not in str(exc_info.value), "PAT leaked in RuntimeError message!"

    # Also verify task persistence redacts PAT in failure_reason
    session = SyncSessionLocal()
    doc = Document(
        id=uuid.uuid4(),
        user_id=TEST_USER_ID,
        original_name="octocat/nonexistent-pat-test",
        source_type="GIT",
        source_url="https://github.com/octocat/nonexistent-repo-qa-agent5-99999",
        status="PENDING",
        chunk_count=0,
    )
    session.add(doc)
    session.commit()
    doc_id = str(doc.id)
    session.close()

    ingest_git_repo_task(
        doc_id,
        "https://github.com/octocat/nonexistent-repo-qa-agent5-99999",
        access_token=secret_pat,
    )

    check_session = SyncSessionLocal()
    try:
        updated = check_session.query(Document).filter(Document.id == uuid.UUID(doc_id)).first()
        assert updated is not None
        assert updated.status == "FAILED"
        assert updated.failure_reason is not None
        assert secret_pat not in updated.failure_reason, "PAT leaked in Document.failure_reason!"
    finally:
        check_session.close()


# ---------------------------------------------------------------------------
# 4. INTEGRATION & RETRIEVAL (EMBEDDINGS + PGVECTOR)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_integration_ingest_and_retrieve_with_file_path():
    """End-to-end: clones real repo, generates embeddings, stores in pgvector, retrieves with file_path."""
    before_dirs = _list_git_loader_temp_dirs()

    session = SyncSessionLocal()
    doc = Document(
        id=uuid.uuid4(),
        user_id=TEST_USER_ID,
        original_name="kennethreitz/samplemod",
        source_type="GIT",
        source_url=SMALL_PY_REPO,
        status="PENDING",
        chunk_count=0,
    )
    session.add(doc)
    session.commit()
    doc_uuid = doc.id
    session.close()

    ingest_git_repo_task(str(doc_uuid), SMALL_PY_REPO)

    after_dirs = _list_git_loader_temp_dirs()
    _force_remove_leftovers(before_dirs, after_dirs)

    verify_session = SyncSessionLocal()
    try:
        updated = verify_session.query(Document).filter(Document.id == doc_uuid).first()
        assert updated is not None
        assert updated.status == "COMPLETED", f"Expected COMPLETED, got {updated.status}: {updated.failure_reason}"
        assert updated.chunk_count > 0
        assert updated.git_commit_hash and re.fullmatch(r"[0-9a-f]{40}", updated.git_commit_hash)
    finally:
        verify_session.close()

    await async_engine.dispose()
    test_async_session = async_sessionmaker(bind=async_engine, class_=AsyncSession, expire_on_commit=False)
    async with test_async_session() as async_db:
        citations = await RetrievalService.search_chunks(
            db=async_db,
            document_id=doc_uuid,
            query="hmm get_hmm contemplation",
            top_k=5,
            min_similarity=0.1,
            user_id=TEST_USER_ID,
        )
    await async_engine.dispose()

    assert len(citations) > 0, "Expected retrieval citations for ingested Git repo"
    assert any(c.file_path == "sample/core.py" for c in citations), (
        f"Expected sample/core.py in citations, got {[c.file_path for c in citations]}"
    )
    for c in citations:
        assert c.file_path is not None
        assert c.line_start is not None and c.line_start >= 1
        assert c.line_end is not None and c.line_end >= c.line_start
        assert c.url == SMALL_PY_REPO

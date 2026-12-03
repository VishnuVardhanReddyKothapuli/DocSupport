import uuid
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from fastapi import BackgroundTasks
from app.celery_app import celery_app
from app.config import settings
from app.database import SyncSessionLocal
from app.models.document import Document
from app.models.chunk import DocumentChunk
from app.services.embedding import generate_embeddings_batch
from app.services.git_loader_service import GitLoaderService
from app.services.parsers import DocumentParserService

logger = logging.getLogger(__name__)
_LOCAL_EXECUTOR = ThreadPoolExecutor(max_workers=4)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _mark_failed(session, doc_uuid: uuid.UUID, error: Exception, secret: Optional[str] = None) -> None:
    """Safely rolls back and records failure_reason without leaking secrets or crashing on DB errors."""
    msg = str(error)
    if secret:
        msg = msg.replace(secret, "***")
    try:
        session.rollback()
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if doc:
            doc.status = "FAILED"
            doc.failure_reason = msg[:2000]
            doc.updated_at = _utcnow()
            session.commit()
    except Exception as db_err:
        logger.error(f"Failed to persist FAILED status for document {doc_uuid}: {db_err}")


def _save_chunks_and_finish(
    session,
    doc_id: uuid.UUID,
    chunks_data: List[Dict[str, Any]],
    git_commit_hash: Optional[str] = None
):
    """Embeds chunks in batch and persists to PostgreSQL with pgvector."""
    if not chunks_data:
        raise ValueError("No text chunks could be extracted from this source.")

    # Generate embeddings
    raw_texts = [c["content"] for c in chunks_data]
    logger.info(f"Generating embeddings for {len(raw_texts)} chunks...")
    embeddings = generate_embeddings_batch(raw_texts)

    # Persist chunks
    now = _utcnow()
    chunk_models = []
    for idx, c in enumerate(chunks_data):
        chunk_model = DocumentChunk(
            id=uuid.uuid4(),
            document_id=doc_id,
            chunk_index=c.get("chunk_index", idx),
            content=c["content"],
            embedding=embeddings[idx],
            chunk_metadata=c.get("metadata", {}),
            created_at=now
        )
        chunk_models.append(chunk_model)

    session.bulk_save_objects(chunk_models)

    # Update document status
    doc = session.query(Document).filter(Document.id == doc_id).first()
    if doc:
        doc.status = "COMPLETED"
        doc.chunk_count = len(chunk_models)
        if git_commit_hash:
            doc.git_commit_hash = git_commit_hash
        doc.updated_at = _utcnow()
        session.commit()
        logger.info(f"Document {doc_id} successfully indexed with {len(chunk_models)} chunks.")


@celery_app.task(name="app.tasks.ingestion_tasks.ingest_pdf_task")
def ingest_pdf_task(
    document_id: str,
    content_bytes: Optional[bytes],
    filename: str,
    s3_key: Optional[str] = None,
):
    """Background task for PDF parsing and embedding (reads from S3 if s3_key is provided)."""
    doc_uuid = uuid.UUID(document_id)
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            return
        doc.status = "PROCESSING"
        doc.updated_at = _utcnow()
        session.commit()

        raw_bytes = content_bytes
        if s3_key:
            from app.services.s3_storage import S3StorageService
            raw_bytes = S3StorageService.download_bytes(s3_key)
        if not raw_bytes:
            raise ValueError("PDF payload is empty or unavailable.")

        chunks = DocumentParserService.parse_pdf(raw_bytes, filename)
        if not chunks:
            raise ValueError("No extractable text found in PDF.")
        _save_chunks_and_finish(session, doc_uuid, chunks)
    except Exception as e:
        logger.exception(f"PDF ingestion failed for document {document_id}: {e}")
        _mark_failed(session, doc_uuid, e)
    finally:
        session.close()


@celery_app.task(name="app.tasks.ingestion_tasks.ingest_git_repo_task")
def ingest_git_repo_task(
    document_id: str,
    repo_url: str,
    branch: Optional[str] = None,
    file_extensions: Optional[List[str]] = None,
    access_token: Optional[str] = None
):
    """Celery background worker task for cloning & indexing a Git codebase."""
    doc_uuid = uuid.UUID(document_id)
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            logger.error(f"Document {document_id} not found.")
            return

        doc.status = "PROCESSING"
        doc.updated_at = _utcnow()
        session.commit()

        loader = GitLoaderService(
            repo_url=repo_url,
            branch=branch,
            file_extensions=file_extensions,
            access_token=access_token
        )
        result = loader.process_repository()

        _save_chunks_and_finish(
            session=session,
            doc_id=doc_uuid,
            chunks_data=result["chunks"],
            git_commit_hash=result.get("commit_hash")
        )

    except Exception as e:
        logger.error(f"Git ingestion failed for document {document_id}: {str(e).replace(access_token, '***') if access_token else e}")
        _mark_failed(session, doc_uuid, e, secret=access_token)
    finally:
        session.close()


@celery_app.task(name="app.tasks.ingestion_tasks.ingest_text_task")
def ingest_text_task(document_id: str, title: str, content: str):
    """Celery task for raw text / markdown ingestion."""
    doc_uuid = uuid.UUID(document_id)
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            return
        doc.status = "PROCESSING"
        doc.updated_at = _utcnow()
        session.commit()

        chunks = DocumentParserService.parse_text(content, title)
        _save_chunks_and_finish(session, doc_uuid, chunks)

    except Exception as e:
        logger.exception(f"Text ingestion failed: {e}")
        _mark_failed(session, doc_uuid, e)
    finally:
        session.close()


@celery_app.task(name="app.tasks.ingestion_tasks.ingest_web_task")
def ingest_web_task(document_id: str, url: str, title: Optional[str] = None):
    """Celery task for web page text extraction."""
    doc_uuid = uuid.UUID(document_id)
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            return
        doc.status = "PROCESSING"
        doc.updated_at = _utcnow()
        session.commit()

        chunks = DocumentParserService.parse_website(url, title)
        _save_chunks_and_finish(session, doc_uuid, chunks)

    except Exception as e:
        logger.exception(f"Web ingestion failed: {e}")
        _mark_failed(session, doc_uuid, e)
    finally:
        session.close()


@celery_app.task(name="app.tasks.ingestion_tasks.ingest_youtube_task")
def ingest_youtube_task(document_id: str, url: str, title: Optional[str] = None):
    """Celery task for YouTube transcript extraction."""
    doc_uuid = uuid.UUID(document_id)
    session = SyncSessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            return
        doc.status = "PROCESSING"
        doc.updated_at = _utcnow()
        session.commit()

        chunks = DocumentParserService.parse_youtube(url, title)
        _save_chunks_and_finish(session, doc_uuid, chunks)

    except Exception as e:
        logger.exception(f"YouTube ingestion failed: {e}")
        _mark_failed(session, doc_uuid, e)
    finally:
        session.close()


def dispatch_task(task_func, *args, background_tasks: Optional[BackgroundTasks] = None, **kwargs):
    """
    Dispatches ingestion tasks:
    - When USE_CELERY=True (Docker/Render with Redis), enqueues via Celery `.delay()`.
    - When USE_CELERY=False (local uvicorn without Docker/Redis), runs in FastAPI
      BackgroundTasks (or bounded ThreadPoolExecutor) without blocking on Redis.
    """
    if settings.USE_CELERY:
        try:
            task_func.delay(*args, **kwargs)
            logger.info(f"Dispatched Celery task {task_func.__name__}.")
            return
        except Exception as e:
            logger.warning(f"Celery dispatch failed ({e}), falling back to local background execution.")

    if background_tasks is not None:
        logger.info(f"Scheduling {task_func.__name__} via FastAPI BackgroundTasks.")
        background_tasks.add_task(task_func, *args, **kwargs)
    else:
        logger.info(f"Scheduling {task_func.__name__} via local ThreadPoolExecutor.")
        _LOCAL_EXECUTOR.submit(task_func, *args, **kwargs)


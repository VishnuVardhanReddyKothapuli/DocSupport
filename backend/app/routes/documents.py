import uuid
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.config import settings
from app.database import get_db
from app.auth.dependencies import get_current_user
from app.models.document import Document
from app.schemas.document import (
    DocumentResponse,
    DocumentListResponse,
    TextIngestRequest,
    WebIngestRequest,
    YouTubeIngestRequest
)
from app.tasks.ingestion_tasks import (
    ingest_pdf_task,
    ingest_text_task,
    ingest_web_task,
    ingest_youtube_task,
    dispatch_task
)
from app.services.url_validator import validate_external_url
from app.services.parsers import DocumentParserService
from app.services.s3_storage import S3StorageService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["Documents"])


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    source_type: Optional[str] = Query(None, description="Filter by source type: PDF, WEBSITE, YOUTUBE, TEXT, GIT"),
    limit: int = Query(50, ge=1, le=200, description="Max documents to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Lists knowledge sources for the authenticated user with pagination."""
    base_filter = [Document.user_id == user_id]
    if source_type:
        base_filter.append(Document.source_type == source_type.upper())

    count_stmt = select(func.count()).select_from(Document).where(*base_filter)
    total = (await db.execute(count_stmt)).scalar_one()

    stmt = (
        select(Document)
        .where(*base_filter)
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    docs = result.scalars().all()
    return DocumentListResponse(documents=docs, total=total)

@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Retrieves metadata and indexing status for a single document."""
    stmt = select(Document).where(Document.id == document_id, Document.user_id == user_id)
    result = await db.execute(stmt)
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Deletes a document and cascades deletion to all associated chunks."""
    stmt = select(Document).where(Document.id == document_id, Document.user_id == user_id)
    result = await db.execute(stmt)
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if doc.source_type == "PDF" and doc.source_url and doc.source_url.startswith("s3://"):
        S3StorageService.delete_object(doc.source_url)

    await db.delete(doc)
    await db.commit()
    return None

@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_pdf_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Uploads and asynchronously indexes a PDF document with size and magic-byte validation."""
    filename = (file.filename or "").strip()
    if not filename or not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are supported on this endpoint"
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    chunks = []
    total_size = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB"
            )
        chunks.append(chunk)

    content_bytes = b"".join(chunks)
    if len(content_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
    if not content_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PDF file signature")

    doc_id = uuid.uuid4()
    s3_key: Optional[str] = None
    source_uri: Optional[str] = None
    if S3StorageService.is_enabled():
        s3_key = S3StorageService.upload_pdf(user_id, str(doc_id), filename, content_bytes)
        source_uri = f"s3://{settings.S3_BUCKET_NAME}/{s3_key}"

    doc = Document(
        id=doc_id,
        user_id=user_id,
        original_name=filename[:255],
        source_type="PDF",
        source_url=source_uri,
        status="PENDING",
        chunk_count=0
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    dispatch_task(
        ingest_pdf_task,
        str(doc.id),
        None if s3_key else content_bytes,
        filename,
        s3_key=s3_key,
        background_tasks=background_tasks,
    )
    return doc


@router.post("/text", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_raw_text(
    payload: TextIngestRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Direct raw text / markdown ingestion."""
    doc = Document(
        id=uuid.uuid4(),
        user_id=user_id,
        original_name=payload.title,
        source_type="TEXT",
        status="PENDING",
        chunk_count=0
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    dispatch_task(ingest_text_task, str(doc.id), payload.title, payload.content, background_tasks=background_tasks)
    return doc


@router.post("/web", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_web_page(
    payload: WebIngestRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Scrapes and indexes a webpage URL."""
    safe_url = validate_external_url(payload.url, label="Website URL")
    doc_name = payload.title or safe_url
    doc = Document(
        id=uuid.uuid4(),
        user_id=user_id,
        original_name=doc_name[:255],
        source_type="WEBSITE",
        source_url=safe_url,
        status="PENDING",
        chunk_count=0
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    dispatch_task(ingest_web_task, str(doc.id), safe_url, payload.title, background_tasks=background_tasks)
    return doc


@router.post("/youtube", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_youtube_video(
    payload: YouTubeIngestRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user)
):
    """Extracts and indexes YouTube transcripts."""
    safe_url = validate_external_url(payload.url, label="YouTube URL")
    try:
        DocumentParserService.extract_youtube_video_id(safe_url)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    doc_name = payload.title or safe_url
    doc = Document(
        id=uuid.uuid4(),
        user_id=user_id,
        original_name=doc_name[:255],
        source_type="YOUTUBE",
        source_url=safe_url,
        status="PENDING",
        chunk_count=0
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    dispatch_task(ingest_youtube_task, str(doc.id), safe_url, payload.title, background_tasks=background_tasks)
    return doc

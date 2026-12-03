import asyncio
import uuid
import logging
from typing import List, Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.embedding import generate_embedding
from app.schemas.query import Citation

logger = logging.getLogger(__name__)


class RetrievalService:
    @staticmethod
    async def search_chunks(
        db: AsyncSession,
        document_id: uuid.UUID,
        query: str,
        top_k: int = 5,
        min_similarity: float = 0.25,
        user_id: Optional[str] = None,
    ) -> List[Citation]:
        """
        Generates query embedding off the event loop and executes pgvector HNSW
        cosine distance search filtered by document_id (and user_id if provided).
        """
        # 1. Generate 768-d query vector without blocking the async event loop
        query_vec = await asyncio.to_thread(generate_embedding, query)
        vec_str = "[" + ",".join(str(round(v, 6)) for v in query_vec) + "]"

        # 2. Order directly by cosine distance (<=>) ASC so pgvector HNSW index is used
        if user_id:
            query_sql = text("""
                SELECT
                    dc.id,
                    dc.chunk_index,
                    dc.content,
                    dc.metadata,
                    1 - (dc.embedding <=> CAST(:query_vector AS vector)) AS similarity
                FROM document_chunks dc
                JOIN documents d ON d.id = dc.document_id
                WHERE dc.document_id = :doc_id AND d.user_id = :user_id
                ORDER BY dc.embedding <=> CAST(:query_vector AS vector) ASC
                LIMIT :top_k;
            """)
            params = {
                "query_vector": vec_str,
                "doc_id": document_id,
                "user_id": user_id,
                "top_k": top_k,
            }
        else:
            query_sql = text("""
                SELECT
                    id,
                    chunk_index,
                    content,
                    metadata,
                    1 - (embedding <=> CAST(:query_vector AS vector)) AS similarity
                FROM document_chunks
                WHERE document_id = :doc_id
                ORDER BY embedding <=> CAST(:query_vector AS vector) ASC
                LIMIT :top_k;
            """)
            params = {
                "query_vector": vec_str,
                "doc_id": document_id,
                "top_k": top_k,
            }

        result = await db.execute(query_sql, params)
        rows = result.fetchall()

        citations: List[Citation] = []
        for row in rows:
            chunk_id = str(row[0])
            chunk_index = int(row[1])
            content = str(row[2])
            raw_meta = row[3] or {}
            similarity = float(row[4])

            # Apply relevance threshold
            if similarity < min_similarity:
                continue

            citation = Citation(
                id=chunk_id,
                chunk_index=chunk_index,
                content=content,
                similarity=round(similarity, 4),
                file_path=raw_meta.get("file_path"),
                page_number=raw_meta.get("page_number"),
                line_start=raw_meta.get("line_start"),
                line_end=raw_meta.get("line_end"),
                url=raw_meta.get("url") or raw_meta.get("source_url"),
                language=raw_meta.get("language")
            )
            citations.append(citation)

        return citations

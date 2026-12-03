import logging
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from app.config import settings

logger = logging.getLogger(__name__)

# Base Model
Base = declarative_base()

# Async Engine (for FastAPI routes; NullPool in test avoids cross-event-loop asyncpg pool errors)
_async_engine_kwargs = (
    {"poolclass": NullPool}
    if settings.ENVIRONMENT == "test"
    else {"pool_size": settings.DB_POOL_SIZE, "max_overflow": settings.DB_MAX_OVERFLOW}
)
async_engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True,
    **_async_engine_kwargs,
)

# Async Session Factory
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

# Synchronous Engine (for Celery workers & script tasks)
sync_engine = create_engine(
    settings.SYNC_DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True
)

SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    autocommit=False,
    autoflush=False
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for obtaining async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

def get_sync_db():
    """Context/session for Celery background workers."""
    session = SyncSessionLocal()
    try:
        yield session
    finally:
        session.close()

async def init_db():
    """Initializes pgvector extension and creates database schema if needed."""
    try:
        # Import models so they are registered in Base.metadata
        import app.models  # noqa: F401
        async with async_engine.begin() as conn:
            # Enable pgvector extension
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
            # Create all tables defined in models
            await conn.run_sync(Base.metadata.create_all)
            # Create HNSW index on document_chunks table if not exists
            await conn.execute(text("""
                CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw 
                ON document_chunks USING hnsw (embedding vector_cosine_ops)
                WITH (m = 16, ef_construction = 64);
            """))
        logger.info("Database and vector extension initialized successfully.")
    except Exception as e:
        logger.error(
            f"Database initialization failed ({settings.DATABASE_URL.split('@')[-1]}): {e}. "
            "Ensure PostgreSQL 16+ with the pgvector extension is running and reachable."
        )
        raise

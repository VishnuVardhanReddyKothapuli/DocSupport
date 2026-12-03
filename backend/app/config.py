import os
from typing import List, Union
from pydantic_settings import BaseSettings
from pydantic import Field, field_validator, AliasChoices

class Settings(BaseSettings):
    # Server
    PORT: int = 8000
    ENVIRONMENT: str = "development"
    DEBUG: bool = False
    ALLOW_DEMO_AUTH: bool = False
    USE_CELERY: bool = False
    STRICT_EMBEDDINGS: bool = True
    MAX_UPLOAD_SIZE_MB: int = 25
    LOG_FORMAT: str = "text"  # "text" or "json" (recommended for AWS CloudWatch)

    # Optional AWS S3 Storage (for persistent PDF uploads in multi-container ECS)
    AWS_REGION: str = Field(default="us-east-1", validation_alias="AWS_REGION")
    S3_BUCKET_NAME: str = Field(default="", validation_alias="S3_BUCKET_NAME")
    
    # Database
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/docsupport",
        validation_alias="DATABASE_URL"
    )
    SYNC_DATABASE_URL: str = Field(
        default="postgresql+psycopg2://postgres:postgres@localhost:5432/docsupport",
        validation_alias="SYNC_DATABASE_URL"
    )
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_async_db_url(cls, v: str) -> str:
        if isinstance(v, str):
            if v.startswith("postgres://"):
                return "postgresql+asyncpg://" + v[len("postgres://"):]
            if v.startswith("postgresql://"):
                return "postgresql+asyncpg://" + v[len("postgresql://"):]
        return v

    @field_validator("SYNC_DATABASE_URL", mode="before")
    @classmethod
    def normalize_sync_db_url(cls, v: str) -> str:
        if isinstance(v, str):
            if v.startswith("postgres://"):
                return "postgresql+psycopg2://" + v[len("postgres://"):]
            if v.startswith("postgresql://"):
                return "postgresql+psycopg2://" + v[len("postgresql://"):]
            if v.startswith("postgresql+asyncpg://"):
                return "postgresql+psycopg2://" + v[len("postgresql+asyncpg://"):]
        return v
    
    # Redis
    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        validation_alias="REDIS_URL"
    )
    
    # LLM Inference (Groq & Gemini Dual Engine with Mutual Failover)
    PRIMARY_LLM_PROVIDER: str = Field(default="groq", validation_alias="PRIMARY_LLM_PROVIDER")
    GROQ_API_KEY: str = Field(default="", validation_alias="GROQ_API_KEY")
    GROQ_MODEL: str = Field(default="llama-3.3-70b-versatile", validation_alias="GROQ_MODEL")
    GROQ_GUARD_MODEL: str = Field(default="llama-3.1-8b-instant", validation_alias="GROQ_GUARD_MODEL")
    
    GEMINI_API_KEY: str = Field(
        default="",
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    GEMINI_MODEL: str = Field(default="gemini-4-hydrogen", validation_alias="GEMINI_MODEL")
    GEMINI_FALLBACK_MODEL: str = Field(default="gemini-3.5-flash-lite", validation_alias="GEMINI_FALLBACK_MODEL")
    
    # Embedding Configuration
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-base-en-v1.5"
    EMBEDDING_DIMENSION: int = 768
    HUGGINGFACE_API_KEY: str = Field(default="", validation_alias="HUGGINGFACE_API_KEY")
    
    # Clerk Auth
    CLERK_PUBLISHABLE_KEY: str = Field(default="", validation_alias="CLERK_PUBLISHABLE_KEY")
    CLERK_SECRET_KEY: str = Field(default="", validation_alias="CLERK_SECRET_KEY")
    CLERK_JWKS_URL: str = Field(
        default="https://api.clerk.com/v1/jwks",
        validation_alias="CLERK_JWKS_URL"
    )

    # Langfuse Observability & Tracing
    LANGFUSE_PUBLIC_KEY: str = Field(default="", validation_alias="LANGFUSE_PUBLIC_KEY")
    LANGFUSE_SECRET_KEY: str = Field(default="", validation_alias="LANGFUSE_SECRET_KEY")
    LANGFUSE_HOST: str = Field(default="https://cloud.langfuse.com", validation_alias="LANGFUSE_HOST")
    LANGFUSE_ENABLED: bool = True
    
    # CORS (explicit origins only; '*' is incompatible with allow_credentials=True)
    CORS_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:3000",
        "http://localhost",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, v):
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    model_config = {
        "env_file": [".env", "../.env"],
        "env_file_encoding": "utf-8",
        "extra": "ignore"
    }

settings = Settings()

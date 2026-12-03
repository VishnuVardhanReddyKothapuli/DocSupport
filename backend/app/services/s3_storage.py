import logging
import re
from typing import Optional
from app.config import settings

logger = logging.getLogger(__name__)


def _sanitize_filename(filename: str) -> str:
    base = filename.replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).replace("..", "_")[:180]
    return cleaned.lstrip(".") or "document.pdf"


class S3StorageService:
    """
    Optional Amazon S3 object storage for uploaded PDF documents.
    Uses the IAM Task Role / default boto3 credential chain (never hardcoded keys).
    When S3_BUCKET_NAME is unset, is_enabled() returns False for local dev.
    """

    _client = None

    @classmethod
    def is_enabled(cls) -> bool:
        return bool((settings.S3_BUCKET_NAME or "").strip())

    @classmethod
    def _get_client(cls):
        if cls._client is None:
            import boto3
            cls._client = boto3.client("s3", region_name=settings.AWS_REGION)
        return cls._client

    @classmethod
    def upload_pdf(cls, user_id: str, document_id: str, filename: str, content_bytes: bytes) -> str:
        """Uploads PDF bytes privately with AES256 encryption and returns the S3 key."""
        safe_user = re.sub(r"[^A-Za-z0-9._-]", "_", user_id)[:64]
        safe_name = _sanitize_filename(filename)
        s3_key = f"uploads/{safe_user}/{document_id}/{safe_name}"

        client = cls._get_client()
        client.put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=s3_key,
            Body=content_bytes,
            ContentType="application/pdf",
            ServerSideEncryption="AES256",
            Metadata={
                "user_id": safe_user,
                "document_id": str(document_id),
            },
        )
        logger.info(f"Uploaded PDF to S3 key: {s3_key}")
        return s3_key

    @classmethod
    def download_bytes(cls, s3_key: str) -> bytes:
        """Downloads PDF bytes from S3 by key."""
        client = cls._get_client()
        resp = client.get_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key)
        return resp["Body"].read()

    @classmethod
    def delete_object(cls, s3_uri_or_key: str) -> None:
        """Deletes an S3 object given either 's3://bucket/key' or a raw key."""
        if not cls.is_enabled() or not s3_uri_or_key:
            return
        key = s3_uri_or_key
        prefix = f"s3://{settings.S3_BUCKET_NAME}/"
        if key.startswith(prefix):
            key = key[len(prefix):]
        try:
            client = cls._get_client()
            client.delete_object(Bucket=settings.S3_BUCKET_NAME, Key=key)
            logger.info(f"Deleted S3 object: {key}")
        except Exception as e:
            logger.warning(f"Failed to delete S3 object '{key}': {e}")

    @classmethod
    def generate_presigned_url(cls, s3_key: str, expires_in: int = 3600) -> Optional[str]:
        """Generates a time-limited presigned GET URL for private PDF retrieval."""
        if not cls.is_enabled() or not s3_key:
            return None
        client = cls._get_client()
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.S3_BUCKET_NAME, "Key": s3_key},
            ExpiresIn=expires_in,
        )

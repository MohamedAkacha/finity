from functools import lru_cache

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.config import get_settings
from app.crypto import decrypt, encrypt, file_key


@lru_cache
def _client():
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name=s.s3_region,
        config=Config(signature_version="s3v4"),
    )


def ensure_bucket() -> None:
    bucket = get_settings().s3_bucket
    try:
        _client().head_bucket(Bucket=bucket)
    except ClientError:
        _client().create_bucket(Bucket=bucket)


def put(key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    # Encrypted with AES-256-GCM when FILE_ENCRYPTION_KEY is set (see app/crypto.py)
    _client().put_object(Bucket=get_settings().s3_bucket, Key=key, Body=encrypt(data, file_key()),
                         ContentType=content_type)


def get(key: str) -> bytes:
    return decrypt(_client().get_object(Bucket=get_settings().s3_bucket, Key=key)["Body"].read(), file_key())


def delete(key: str) -> None:
    try:
        _client().delete_object(Bucket=get_settings().s3_bucket, Key=key)
    except ClientError:
        pass


def exists(key: str) -> bool:
    try:
        _client().head_object(Bucket=get_settings().s3_bucket, Key=key)
        return True
    except ClientError:
        return False


def document_key(office_id, document_id, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"offices/{office_id}/documents/{document_id}/original.{ext}"


def page_key(office_id, document_id, page: int, ext: str = "png") -> str:
    """Preview of one page. New documents: .webp (smaller); older ones: .png."""
    return f"offices/{office_id}/documents/{document_id}/pages/{page}.{ext}"


def export_key(office_id, export_id, fmt: str) -> str:
    return f"offices/{office_id}/exports/{export_id}.{fmt}"

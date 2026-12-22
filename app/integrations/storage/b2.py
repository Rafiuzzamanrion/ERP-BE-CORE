import asyncio
from functools import lru_cache

import boto3
from botocore.config import Config

from app.core.config import settings

SIGNED_URL_SECONDS = 5 * 60


@lru_cache
def _client():
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY_ID,
        aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


async def upload_file(key: str, content: bytes, content_type: str) -> None:
    await asyncio.to_thread(
        _client().put_object,
        Bucket=settings.S3_BUCKET,
        Key=key,
        Body=content,
        ContentType=content_type,
    )


async def delete_file(key: str) -> None:
    await asyncio.to_thread(_client().delete_object, Bucket=settings.S3_BUCKET, Key=key)


def signed_url(key: str) -> str:
    """The bucket is private, so a short-lived link is the only way to read a file."""
    return _client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.S3_BUCKET, "Key": key},
        ExpiresIn=SIGNED_URL_SECONDS,
    )

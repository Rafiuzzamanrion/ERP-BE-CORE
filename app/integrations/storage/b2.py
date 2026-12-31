import asyncio
from contextlib import suppress
from functools import lru_cache
from urllib.parse import quote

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


async def create_bucket() -> None:
    """For local development. The real bucket is made by hand, with its rules."""
    with suppress(_client().exceptions.BucketAlreadyOwnedByYou):
        await asyncio.to_thread(_client().create_bucket, Bucket=settings.S3_BUCKET)


async def upload_file(key: str, content: bytes, content_type: str) -> None:
    await asyncio.to_thread(
        _client().put_object,
        Bucket=settings.S3_BUCKET,
        Key=key,
        Body=content,
        ContentType=content_type,
    )


async def download_file(key: str) -> bytes:
    """For files that the app itself reads. Browsers get a `signed_url`."""

    def download() -> bytes:
        answer = _client().get_object(Bucket=settings.S3_BUCKET, Key=key)
        return answer["Body"].read()

    return await asyncio.to_thread(download)


async def delete_file(key: str) -> None:
    await asyncio.to_thread(_client().delete_object, Bucket=settings.S3_BUCKET, Key=key)


def signed_url(
    key: str, name: str = "", content_type: str = "", *, is_download: bool = False
) -> str:
    """The bucket is private, so a short-lived link is the only way to read a file."""
    params = {"Bucket": settings.S3_BUCKET, "Key": key}
    if name:
        use = "attachment" if is_download else "inline"
        disposition = f"{use}; filename*=UTF-8''{quote(name)}"
        params["ResponseContentDisposition"] = disposition
    if content_type:
        params["ResponseContentType"] = content_type
    return _client().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=SIGNED_URL_SECONDS
    )

import asyncio
from dataclasses import dataclass

import cloudinary
import cloudinary.uploader

from app.core.config import settings


@dataclass(frozen=True)
class StoredImage:
    url: str
    public_id: str


def _configure() -> None:
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )


async def upload_image(content: bytes, folder: str) -> StoredImage:
    _configure()
    result = await asyncio.to_thread(
        cloudinary.uploader.upload, content, folder=folder, resource_type="image"
    )
    return StoredImage(url=result["secure_url"], public_id=result["public_id"])


async def delete_image(public_id: str) -> None:
    _configure()
    await asyncio.to_thread(cloudinary.uploader.destroy, public_id)

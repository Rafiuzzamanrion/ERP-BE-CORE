"""Pictures that people upload: checked here, kept at Cloudinary."""

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import on_commit
from app.core.exceptions import AppException
from app.core.logger import create_logger
from app.integrations.storage import cloudinary
from app.integrations.storage.cloudinary import StoredImage

logger = create_logger(__name__)

MAX_IMAGE_BYTES = 5 * 1024 * 1024


class InvalidImageError(AppException):
    code = "INVALID_IMAGE"
    message = "Use a PNG, JPEG or WebP image"


class ImageTooLargeError(AppException):
    status_code = 413
    code = "IMAGE_TOO_LARGE"
    message = "The image is larger than 5 MB"


class ImagesDisabledError(AppException):
    status_code = 503
    code = "IMAGES_DISABLED"
    message = "Images cannot be uploaded yet"


def _is_image(content: bytes) -> bool:
    """By its first bytes, because the name and type are whatever the sender says.

    SVG is left out on purpose: it can hold scripts.
    """
    return content.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or (
        content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    )


async def store_image(file: UploadFile, folder: str) -> StoredImage:
    content = await file.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise ImageTooLargeError
    if not _is_image(content):
        raise InvalidImageError
    if not settings.CLOUDINARY_CLOUD_NAME:
        raise ImagesDisabledError
    return await cloudinary.upload_image(content, folder)


async def _delete(public_id: str) -> None:
    try:
        await cloudinary.delete_image(public_id)
    except Exception as exc:
        # The new picture is already saved. A leftover file is no reason to fail.
        logger.warning("image_delete_failed", public_id=public_id, error=repr(exc))


def swap_image(
    session: AsyncSession, entity, name: str, image: StoredImage | None
) -> None:
    """Set `<name>_url` and `<name>_public_id`. The old file goes after the commit."""
    old = getattr(entity, f"{name}_public_id")
    setattr(entity, f"{name}_url", image.url if image else None)
    setattr(entity, f"{name}_public_id", image.public_id if image else None)
    if old:
        on_commit(session, lambda: _delete(old))

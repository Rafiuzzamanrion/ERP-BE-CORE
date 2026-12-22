from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import settings
from app.core.database import close_database, init_database
from app.core.logger import create_logger
from app.core.queue import close_queue
from app.core.redis import close_redis

logger = create_logger("main")


async def close_connections() -> None:
    await close_queue()
    await close_redis()
    await close_database()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_database()
    logger.info("server_started", env=settings.ENVIRONMENT)
    yield
    await close_connections()
    logger.info("server_stopped")

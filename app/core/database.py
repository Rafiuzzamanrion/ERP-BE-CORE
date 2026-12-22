from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.tenancy import TenantSession

_engine: AsyncEngine | None = None

session_factory = async_sessionmaker(
    sync_session_class=TenantSession, expire_on_commit=False
)


def init_database() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.DATABASE_URL,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
            pool_pre_ping=True,
        )
        session_factory.configure(bind=_engine)
    return _engine


async def close_database() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


async def get_session() -> AsyncIterator[AsyncSession]:
    """One session per request. Services commit; whatever is left is rolled back."""
    async with session_factory() as session:
        yield session


@asynccontextmanager
async def transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Commit on success, roll back on error.

    A service that is called inside another service's transaction joins it, so only the
    outermost block commits.
    """
    if session.info.get("in_unit"):
        yield
        return
    session.info["in_unit"] = True
    callbacks = session.info["on_commit"] = []
    try:
        yield
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    finally:
        session.info["in_unit"] = False
    for callback in callbacks:
        await callback()


def on_commit(session: AsyncSession, callback: Callable[[], Awaitable[None]]) -> None:
    """Run a side effect (cache, socket, job) only once the data is really saved."""
    if not session.info.get("in_unit"):
        raise RuntimeError("on_commit needs an open transaction")
    session.info["on_commit"].append(callback)

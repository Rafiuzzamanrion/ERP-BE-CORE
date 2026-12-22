"""Runs migrations as the owner role. The app's own role may not change tables."""

import asyncio

from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.core.base_model import Base, import_all_models
from app.core.config import settings

import_all_models()


def run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=Base.metadata, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    if not settings.MIGRATION_DATABASE_URL:
        raise SystemExit("Set MIGRATION_DATABASE_URL to the owner role's address")
    engine = create_async_engine(
        settings.MIGRATION_DATABASE_URL, poolclass=pool.NullPool
    )
    async with engine.connect() as connection:
        await connection.run_sync(run)
        await connection.commit()
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported")
asyncio.run(main())

"""Tests run against the real PostgreSQL, Redis and RabbitMQ of docker-compose.dev.yml.

Each test happens inside one database transaction that is rolled back at the end. What
the app calls a commit is only a savepoint inside it.
"""

import asyncio
import os

# Before any import of the app, which reads its settings once.
# Parts of the suite can run side by side, each with a database and Redis number of its own.
_DB = "127.0.0.1:5442/" + os.environ.get("TEST_DB", "erp_test")
_REDIS = os.environ.get("TEST_REDIS_DB", "15")
os.environ |= {
    "ENV_FILE": ".env.example",
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"postgresql+asyncpg://erp_app:erp_app_dev@{_DB}",
    "MIGRATION_DATABASE_URL": f"postgresql+asyncpg://erp_owner:erp_owner_dev@{_DB}",
    "REDIS_URL": f"redis://127.0.0.1:6389/{_REDIS}",
    "EMAIL_PROVIDER": "console",
    "BCRYPT_ROUNDS": "4",
}

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from alembic import command
from app.core.context import RequestContext, set_context
from app.core.database import init_database, session_factory
from app.core.lifespan import close_connections
from app.core.redis import get_redis
from app.integrations.email import EmailMessage
from app.jobs.worker import WorkerSettings
from app.main import app
from app.seeds.run import seed


@pytest.fixture(scope="session", autouse=True)
async def database():
    """Build the schema from the migrations, after taking down any old one."""
    config = Config("alembic.ini")
    await asyncio.to_thread(command.downgrade, config, "base")
    await asyncio.to_thread(command.upgrade, config, "head")
    engine = init_database()
    async with session_factory() as session:
        await seed(session)
    yield engine
    await close_connections()


@pytest.fixture(autouse=True)
async def isolation(database):
    set_context(RequestContext(request_id="test"))
    await get_redis().flushdb()
    async with database.connect() as connection:
        outer = await connection.begin()
        session_factory.configure(
            bind=connection, join_transaction_mode="create_savepoint"
        )
        yield
        await outer.rollback()
    session_factory.configure(bind=database)


@pytest.fixture
async def session(isolation) -> AsyncSession:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(isolation) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture(autouse=True)
def outbox(monkeypatch) -> list[EmailMessage]:
    """Emails that would have been sent."""
    sent: list[EmailMessage] = []

    class Recorder:
        async def send(self, message: EmailMessage) -> None:
            sent.append(message)

    monkeypatch.setattr(
        "app.modules.notifications.services.email_service.get_email_sender", Recorder
    )
    return sent


@pytest.fixture(autouse=True)
def jobs(monkeypatch) -> list[str]:
    """Run jobs at once instead of queueing them, and note their names."""
    functions = {
        # A long job is wrapped, with its name and its time limit.
        getattr(f, "name", None) or f.__name__: getattr(f, "coroutine", f)
        for f in WorkerSettings.functions
    }
    ran: list[str] = []

    async def run_now(name: str, *args) -> None:
        ran.append(name)
        await functions[name]({}, *args)

    for service in (
        "auth.services.auth_service",
        "auth.services.two_factor_service",
        "approvals.services.approval_service",
        "hrm_core.services.import_service",
    ):
        monkeypatch.setattr(f"app.modules.{service}.enqueue_job", run_now)
    return ran

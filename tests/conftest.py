import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import settings

# Must run before app.main is imported: the rate limiter picks its storage at
# import time, and tests must not need a running Redis.
settings.REDIS_URL = "memory://"


@pytest_asyncio.fixture
async def client():
    from app.main import app

    # ASGITransport does not run the lifespan, so run it here: startup and
    # shutdown are then covered by every test that uses the client.
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac

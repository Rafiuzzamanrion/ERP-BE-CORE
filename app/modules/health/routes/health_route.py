from fastapi import APIRouter, Response

from app.modules.health.schemas.health_schema import HealthPublic
from app.modules.health.services.health_service import check_ready, check_worker

# For uptime monitors and containers, so outside /api/v1 and without the envelope.
router = APIRouter(prefix="/health", tags=["Health"])


def _respond(health: HealthPublic, response: Response) -> HealthPublic:
    if health.status == "error":
        response.status_code = 503
    return health


@router.get("/live")
async def live() -> HealthPublic:
    """The process is running."""
    return HealthPublic(status="ok")


@router.get("/ready")
async def ready(response: Response) -> HealthPublic:
    """The API can serve requests: database, Redis and RabbitMQ all answer."""
    return _respond(await check_ready(), response)


@router.get("/worker")
async def worker(response: Response) -> HealthPublic:
    """The job worker has reported in recently."""
    return _respond(await check_worker(), response)

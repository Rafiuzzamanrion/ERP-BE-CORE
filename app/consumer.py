"""The event consumer: `uv run faststream run app.consumer:app`."""

from faststream import FastStream
from faststream.rabbit import RabbitBroker

from app.core.base_model import import_all_models
from app.core.config import settings
from app.core.database import init_database
from app.core.events import DEAD_LETTER_EXCHANGE, DEAD_LETTER_QUEUE
from app.core.lifespan import close_connections
from app.core.logger import setup_logging
from app.core.sentry import init_sentry
from app.modules.hrm_core.handlers import router as hrm_router
from app.modules.users.handlers import router as users_router
from app.startup import register_modules

broker = RabbitBroker(settings.RABBITMQ_URL)
broker.include_router(users_router)
broker.include_router(hrm_router)
app = FastStream(broker)


@app.on_startup
async def start() -> None:
    setup_logging()
    init_sentry()
    import_all_models()
    register_modules()
    init_database()
    # Messages that keep failing wait here until someone looks at them.
    await broker.connect()
    exchange = await broker.declare_exchange(DEAD_LETTER_EXCHANGE)
    queue = await broker.declare_queue(DEAD_LETTER_QUEUE)
    await queue.bind(exchange, routing_key=DEAD_LETTER_QUEUE.routing_key)


@app.on_shutdown
async def stop() -> None:
    await close_connections()

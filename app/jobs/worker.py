"""The job worker: `uv run arq app.jobs.worker.WorkerSettings`."""

import logging
from typing import ClassVar
from zoneinfo import ZoneInfo

from app.core.base_model import import_all_models
from app.core.database import init_database
from app.core.lifespan import close_connections
from app.core.logger import create_logger, setup_logging
from app.core.queue import (
    HEARTBEAT_SECONDS,
    QUEUE_NAME,
    every_day_at,
    every_minutes,
    every_morning,
    every_night,
    every_seconds,
    heartbeat,
    long_job,
    redis_settings,
)
from app.core.sentry import init_sentry
from app.core.timezone import BUSINESS_TIMEZONE
from app.jobs.approval_jobs import chase_approvals, send_notification_email
from app.jobs.auth_jobs import send_password_reset, send_two_factor_code
from app.jobs.cleanup_jobs import clean_events, clean_sign_in_data, expire_invites
from app.jobs.hrm_jobs import (
    apply_lifecycle_actions,
    clean_employee_imports,
    import_employees,
    remind_due_lifecycle,
    remind_expiring_documents,
)
from app.jobs.monitoring_jobs import check_queues
from app.jobs.outbox_jobs import create_publisher, relay_events
from app.startup import register_modules

logger = create_logger("worker")


async def on_startup(ctx: dict) -> None:
    setup_logging()
    # arq adds its own handler, and reports every run of every cron job.
    arq_logger = logging.getLogger("arq")
    arq_logger.handlers.clear()
    arq_logger.setLevel(logging.WARNING)
    init_sentry()
    import_all_models()
    register_modules()
    init_database()
    ctx["broker"] = create_publisher()
    await ctx["broker"].start()
    logger.info("worker_started")


async def on_shutdown(ctx: dict) -> None:
    await ctx["broker"].stop()
    await close_connections()


class WorkerSettings:
    functions: ClassVar = [
        send_two_factor_code,
        send_password_reset,
        send_notification_email,
        long_job(import_employees, minutes=20),
    ]
    cron_jobs: ClassVar = [
        every_seconds(relay_events, 5),
        every_seconds(heartbeat, HEARTBEAT_SECONDS),
        every_minutes(check_queues, 5),
        every_minutes(chase_approvals, 30),
        every_day_at(apply_lifecycle_actions, hour=0, minute=5),
        every_night(expire_invites, minute=0),
        every_night(clean_sign_in_data, minute=10),
        every_night(clean_events, minute=20),
        every_night(clean_employee_imports, minute=30),
        every_morning(remind_expiring_documents, hour=7),
        every_morning(remind_due_lifecycle, hour=7),
    ]
    timezone = ZoneInfo(BUSINESS_TIMEZONE)
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = redis_settings()
    queue_name = QUEUE_NAME
    # Emails must not wait behind a full queue for long, nor block it for ever.
    job_timeout = 60
    max_tries = 5
    keep_result = 0

"""The nightly jobs. Each one can run twice without harm."""

from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, text

from app.core.config import settings
from app.core.events import OutboxEvent, ProcessedEvent
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.jobs import cleanup_jobs, worker
from app.modules.auth.constants import INVITE_TTL, LinkPurpose
from app.modules.auth.models.auth_model import (
    OneTimeLink,
    RefreshToken,
    TwoFactorChallenge,
)
from app.modules.users.models.user_model import Membership
from tests.factories import create_member, create_tenant, create_user


async def count(session, table: str) -> int:
    return await session.scalar(text(f"SELECT count(*) FROM {table}"))


async def test_expired_tokens_codes_and_links_go(session):
    user = await create_user()
    old, fresh = utcnow() - timedelta(days=2), utcnow() + timedelta(minutes=5)
    for number, expires_at in enumerate((old, fresh)):
        session.add_all(
            [
                RefreshToken(
                    user_id=user.id,
                    session_id=uuid4(),
                    token_hash=f"r{number}",
                    two_factor=False,
                    expires_at=expires_at,
                ),
                TwoFactorChallenge(user_id=user.id, expires_at=expires_at),
                OneTimeLink(
                    user_id=user.id,
                    purpose=LinkPurpose.PASSWORD_RESET,
                    token_hash=f"l{number}",
                    expires_at=expires_at,
                ),
            ]
        )
    await session.commit()
    assert await cleanup_jobs.clean_sign_in_data({}) == 3
    assert await cleanup_jobs.clean_sign_in_data({}) == 0
    for table in ("refresh_tokens", "two_factor_challenges", "one_time_links"):
        assert await count(session, table) == 1, table


async def test_old_events_go_but_waiting_ones_stay(session, monkeypatch):
    monkeypatch.setattr(settings, "EVENT_RETENTION_DAYS", 10)
    old, recent = utcnow() - timedelta(days=11), utcnow() - timedelta(days=9)
    for published_at in (old, recent, None):
        session.add(
            OutboxEvent(type="x", payload={}, published_at=published_at, created_at=old)
        )
    for created_at in (old, recent):
        session.add(
            ProcessedEvent(event_id=uuid4(), consumer="x", created_at=created_at)
        )
    await session.commit()
    assert await cleanup_jobs.clean_events({}) == 2
    assert await cleanup_jobs.clean_events({}) == 0
    assert await count(session, "outbox_events") == 2
    assert await count(session, "processed_events") == 1


async def test_invitations_expire_in_every_tenant(client, session):
    owners = [await create_member(await create_tenant(name)) for name in ("One", "Two")]
    for number, owner in enumerate(owners):
        for age, email in ((INVITE_TTL * 2, "old"), (timedelta(0), "new")):
            response = await client.post(
                "/api/v1/users/invite",
                json={"email": f"{email}{number}@example.com", "name": email},
                headers=owner.headers,
            )
            await set_tenant(session, owner.tenant_id)
            membership = await session.scalar(
                select(Membership).where(
                    Membership.id == UUID(response.json()["data"]["id"])
                )
            )
            membership.invited_at = utcnow() - age
            await session.commit()

    assert await cleanup_jobs.expire_invites({}) == 2
    assert await cleanup_jobs.expire_invites({}) == 0
    for owner in owners:
        response = await client.get("/api/v1/users?sort=email", headers=owner.headers)
        status = {m["name"]: m["status"] for m in response.json()["data"]}
        assert (status["old"], status["new"]) == ("deactivated", "invited")
        logs = await client.get(
            "/api/v1/audit-logs?action=users.invite.expire", headers=owner.headers
        )
        assert logs.json()["meta"]["total"] == 1
        assert logs.json()["data"][0]["actor_name"] is None


def test_the_worker_runs_them_every_day():
    daily = {
        job.coroutine.__name__
        for job in worker.WorkerSettings.cron_jobs
        if job.hour is not None
    }
    assert daily == {
        "clean_sign_in_data",
        "clean_events",
        "expire_invites",
        "remind_expiring_documents",
        "remind_due_lifecycle",
        "apply_lifecycle_actions",
        "clean_employee_imports",
    }

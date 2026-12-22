from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.integrations.email import EmailMessage, get_email_sender
from app.modules.notifications.repositories.notification_repository import (
    EmailTemplateRepository,
)

# Sandboxed, because admins will be able to edit the templates.
_html = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)
_text = SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)


class EmailService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.templates = EmailTemplateRepository(session)

    async def send(self, key: str, to: str, **values: object) -> None:
        template = await self.templates.get_by_key(key)
        if template is None:
            raise LookupError(f"Email template {key!r} is missing. Run the seeds.")
        subject = _text.from_string(template.subject).render(values)
        await get_email_sender().send(
            EmailMessage(
                to=to,
                # A line break here could add headers to the message.
                subject=" ".join(subject.split()),
                html=_html.from_string(template.html).render(values),
                text=_text.from_string(template.text).render(values),
            )
        )

    async def seed(self, templates: dict[str, dict[str, str]]) -> None:
        async with transaction(self.session):
            for key, values in templates.items():
                await self.templates.add_if_missing(key, **values)

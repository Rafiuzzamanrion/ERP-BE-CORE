from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    html: str
    text: str


class EmailSender(Protocol):
    async def send(self, message: EmailMessage) -> None: ...


def get_email_sender() -> EmailSender:
    from app.integrations.email.console import ConsoleEmailSender
    from app.integrations.email.resend import ResendEmailSender
    from app.integrations.email.smtp import SmtpEmailSender

    senders: dict[str, type[EmailSender]] = {
        "console": ConsoleEmailSender,
        "smtp": SmtpEmailSender,
        "resend": ResendEmailSender,
    }
    return senders[settings.EMAIL_PROVIDER]()

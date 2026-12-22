from app.core.logger import create_logger
from app.integrations.email import EmailMessage

logger = create_logger(__name__)


class ConsoleEmailSender:
    """Development without a mail server. Never used when deployed (see Settings)."""

    async def send(self, message: EmailMessage) -> None:
        logger.info("email", to=message.to, subject=message.subject, body=message.text)

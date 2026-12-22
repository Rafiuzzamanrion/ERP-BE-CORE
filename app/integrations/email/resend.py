import asyncio

import resend

from app.core.config import settings
from app.integrations.email import EmailMessage


class ResendEmailSender:
    async def send(self, message: EmailMessage) -> None:
        resend.api_key = settings.RESEND_API_KEY
        await asyncio.to_thread(
            resend.Emails.send,
            {
                "from": settings.EMAIL_FROM,
                "to": [message.to],
                "subject": message.subject,
                "html": message.html,
                "text": message.text,
            },
        )

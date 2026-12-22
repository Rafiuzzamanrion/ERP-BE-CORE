from typing import Protocol

from app.core.logger import create_logger

logger = create_logger(__name__)


class SmsProvider(Protocol):
    async def send(self, phone: str, text: str) -> None: ...


class ConsoleSmsProvider:
    async def send(self, phone: str, text: str) -> None:
        logger.info("sms", phone=phone, text=text)


def get_sms_provider() -> SmsProvider:
    # Only the console exists today. SMS_PROVIDER will choose once there are more.
    return ConsoleSmsProvider()

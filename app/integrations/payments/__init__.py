"""Payment gateways. None is registered yet; SSLCommerz comes first (ADR-014)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Checkout:
    reference: str
    redirect_url: str


@dataclass(frozen=True)
class PaymentResult:
    reference: str
    gateway_id: str
    paid: bool
    amount_minor: int
    currency: str


class PaymentGateway(Protocol):
    async def create_checkout(
        self, *, reference: str, amount_minor: int, currency: str
    ) -> Checkout: ...

    async def verify(self, gateway_id: str) -> PaymentResult:
        """Ask the gateway itself. Never trust the browser's callback."""
        ...


_gateways: dict[str, PaymentGateway] = {}


def register_gateway(code: str, gateway: PaymentGateway) -> None:
    _gateways[code] = gateway


def get_gateway(code: str) -> PaymentGateway:
    if code not in _gateways:
        raise LookupError(f"No payment gateway is registered as {code!r}")
    return _gateways[code]

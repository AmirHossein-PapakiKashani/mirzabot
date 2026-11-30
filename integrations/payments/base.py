from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict


class PaymentError(RuntimeError):
    pass


class PaymentEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    provider: str
    order_id: str
    provider_event_id: str | None = None
    amount_minor: int | None = None
    currency: str | None = None
    status: str
    raw: dict[str, Any] | None = None


class PaymentAdapter(ABC):
    """Provider boundary. Concrete gateways must verify callback authenticity."""

    name: str

    @abstractmethod
    async def parse_and_verify_webhook(self, body: bytes, headers: dict[str, str]) -> PaymentEvent:
        raise NotImplementedError

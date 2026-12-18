from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.schemas.serializers import serialize_datetime_utc


class CreateOrderTip(BaseModel):
    recipient_id: int = Field(ge=1)
    amount: Decimal = Field(ge=Decimal("0.01"), le=Decimal("500.00"), decimal_places=2)
    idempotency_key: UUID
    model_config = ConfigDict(extra="forbid")


class OrderTipItem(BaseModel):
    id: int
    order_id: int
    sender_id: int
    sender_name: str
    recipient_id: int
    recipient_name: str
    amount: Decimal
    service_fee: Decimal
    paid_amount: Decimal
    received_amount: Decimal
    sender_transaction_id: int | None
    recipient_transaction_id: int | None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str | None:
        return serialize_datetime_utc(value)


class OrderTipList(BaseModel):
    items: list[OrderTipItem]
    total: int
    page: int
    page_size: int


class TipRecipient(BaseModel):
    id: int
    name: str


class OrderTipEligibility(BaseModel):
    can_tip: bool
    reason: str | None = None
    recipients: list[TipRecipient]
    minimum: Decimal = Decimal("0.01")
    maximum: Decimal = Decimal("500.00")
    service_fee: Decimal = Decimal("0.00")

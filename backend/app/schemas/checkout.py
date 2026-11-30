"""The price and checkout intent confirmed by the buyer."""
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class CheckoutConfirmation(BaseModel):
    intent_id: UUID
    unit_price: Decimal = Field(gt=0, decimal_places=2)
    payable: Decimal = Field(ge=0, decimal_places=2)

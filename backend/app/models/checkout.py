"""One durable purchase intent per buyer and client-generated identifier."""
from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CheckoutIntent(Base):
    __tablename__ = "checkout_intents"

    # The order FK provides cascade cleanup. Reserving an intent must not lock
    # the buyer row before checkouts acquire the wallet and assignment locks.
    buyer_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    intent_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))

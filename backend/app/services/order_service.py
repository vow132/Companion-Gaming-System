"""
Order service module.
Business logic for order management operations.
"""

# 公共依赖与模块级工具（含 build_hall_visibility_scope 等对外函数）原样再导出，
# 既有的 `from app.services.order_service import X` 全部继续有效。
from app.services.orders.common import *  # noqa: F401,F403
from app.services.orders.common import (  # noqa: F401  显式再导出私有工具
    _ZERO,
    _to_decimal,
    _ensure_utc,
    _product_hall_scope,
)
from app.services.orders.creation import OrderCreationMixin
from app.services.orders.queries import OrderQueryMixin
from app.services.orders.acceptance import OrderAcceptanceMixin
from app.services.orders.claims import OrderClaimsMixin
from app.services.orders.settlement import OrderSettlementMixin
from app.services.orders.cancellation import OrderCancellationMixin
from app.services.orders.admin_ops import OrderAdminMixin


class OrderService(
    OrderCreationMixin,
    OrderQueryMixin,
    OrderAcceptanceMixin,
    OrderClaimsMixin,
    OrderSettlementMixin,
    OrderCancellationMixin,
    OrderAdminMixin,
):
    """
    Service class for order-related business logic.
    Handles CRUD operations and business rules for orders.
    """

    def __init__(self, db: AsyncSession) -> None:
        """
        Initialize order service with database session.

        Args:
            db: Async database session.
        """
        self._db = db


def get_order_service(db: AsyncSession) -> OrderService:
    """
    Factory function to create OrderService instance.

    Args:
        db: Async database session.

    Returns:
        OrderService instance.
    """
    return OrderService(db)

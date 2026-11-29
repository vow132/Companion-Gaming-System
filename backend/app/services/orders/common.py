"""订单服务的公共依赖与模块级工具（由 order_service.py 拆分而来）。

各 mixin 通过 ``from app.services.orders.common import *`` 共享同一套导入与
工具函数，保持拆分前的行为与名字解析完全一致。
"""

import logging
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Text, and_, case, cast, exists, func, or_, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload, selectinload

from app.core import ttl_cache
from app.core.config import settings
from app.core.money import resolve_service_fee_rate
from app.core.product_time import product_day_bounds
from app.core.security import encrypt_text, escape_like
from app.core.title_rules import apply_title_replacements, normalize_rules
from app.models.booster_service import BoosterService
from app.models.deposit import (
    SETTLEMENT_MODE_AFTER_APPROVAL,
    SETTLEMENT_MODE_AFTER_DELIVERY,
    SETTLEMENT_MODE_ORDER_DELAY,
    DepositSetting,
    DepositTier,
)
from app.models.game import Game
from app.models.order import (
    ClaimLifecycleStatus,
    ClaimStatus,
    Order,
    OrderClaim,
    OrderStatus,
    PaymentStatus,
)
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.product import BoosterLevel, BoosterProduct, ProductSku
from app.models.order_cancel_request import OrderCancelRequest, OrderCancelRequestStatus
from app.models.publisher_blacklist import PublisherBlacklist
from app.models.user import BOOSTER_ONLY_DETAIL, User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from app.schemas.booster_service import BoosterServiceOrderCreate
from app.schemas.order import DesignatedBoosterBrief, OrderCreate, OrderUpdate
from app.services.ai_service import LLMService
from app.services import platform_income_service
from app.services.blacklist_service import ACCEPT_BLOCKED_DETAIL, is_user_blacklisted
from app.services.publish_permission_service import (
    can_publish_effective,
    publish_forbidden_detail,
)
from app.services.site_setting_service import (
    get_hall_sort_mode,
    get_or_create_site_setting,
    get_order_title_replacements,
)
from app.services.wallet_service import calculate_order_income, get_wallet_service

logger = logging.getLogger(__name__)

_ZERO = Decimal("0.00")

# 指定派单：接单被拒文案（与订单详情/大厅拦截共用同一文案）。
ACCEPT_DESIGNATED_OTHER_DETAIL = "该订单已指定给其他用户，无法接单"


async def attach_designated_booster_briefs(
    db: AsyncSession,
    responses: list[Any],
) -> list[Any]:
    """按页批量回填指定接单人的展示信息（一次 SELECT，零 N+1）。

    只取 id/username/avatar_url；绝不加载 email。调用方可用同一 helper 处理
    单个响应（传 ``[response]``）。未指定或目标用户已被删除时 brief 保持 None。
    """
    if not responses:
        return responses
    designated_ids = {
        int(response.designated_booster_id)
        for response in responses
        if getattr(response, "designated_booster_id", None) is not None
    }
    if not designated_ids:
        return responses
    result = await db.execute(
        select(User.id, User.username, User.avatar_url).where(
            User.id.in_(designated_ids)
        )
    )
    briefs = {
        int(user_id): DesignatedBoosterBrief(
            id=int(user_id),
            username=username,
            avatar_url=avatar_url,
        )
        for user_id, username, avatar_url in result.all()
    }
    for response in responses:
        designated_id = getattr(response, "designated_booster_id", None)
        if designated_id is None:
            continue
        response.designated_booster = briefs.get(int(designated_id))
    return responses


def _to_decimal(value: Decimal | int | str | None) -> Decimal:
    """Coerce amounts to Decimal (never float); None -> 0."""
    if value is None:
        return _ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _ensure_utc(value: datetime | None) -> datetime | None:
    """MySQL DATETIME 不带时区：按 list_orders 既有约定补成 UTC 后再比较/下发。"""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


# 服务卡按小时下单的时长规则（与前端 min=1 step=0.5 一致）
SERVICE_ORDER_MIN_HOURS = Decimal("1")
SERVICE_ORDER_HOUR_STEP = Decimal("0.5")


def build_hall_visibility_scope(user: User):
    """构建大厅/订单列表共用的可见范围条件；管理员返回 None 表示不加过滤。

    摘要端点必须与 list_orders 用完全相同的过滤条件：客户端「摘要无变化就
    不拉全量列表」的前提是二者同源，口径不一致会出现摘要未变但列表实际
    已变（漏刷新）或反之的假阴性。

    注意：公开大厅（``GET /orders/`` 不带 mine_published）用的是
    ``build_public_hall_scope``（只含可抢订单）。本函数保留「可抢 + 自己
    发布/已接/已报名」的历史语义，供仍需要该口径的调用方使用。
    """
    if user.role == UserRole.ADMIN:
        return None
    now = datetime.now(timezone.utc)
    claimable = (
        Order.status.in_((OrderStatus.PENDING, OrderStatus.LOCKED))
        & (Order.claim_status == ClaimStatus.OPEN)
        & (Order.is_archived.is_(False))
        & (or_(Order.deadline.is_(None), Order.deadline > now))
        & (Order.claimed_count < Order.max_claims)
        # 指定派单只对指定人可抢：未指定（NULL）保持原大厅语义。
        & (
            Order.designated_booster_id.is_(None)
            | (Order.designated_booster_id == user.id)
        )
        & _product_hall_scope(user)
    )
    my_claim_exists = exists(
        select(OrderClaim.id).where(
            OrderClaim.order_id == Order.id,
            OrderClaim.booster_id == user.id,
        )
    )
    return (
        claimable
        | (Order.user_id == user.id)
        | (Order.booster_id == user.id)
        | my_claim_exists
    )


def build_public_hall_scope(user: User):
    """Public hall list/digest scope: ONLY orders the viewer can actually claim.

    The hall is a "grab orders" view; the frontend drops everything that is not
    claimable. Including the viewer's own/claimed history here used to be
    harmless while the hall was sorted newest-first, but with OLDEST sorting a
    publisher with thousands of archived orders filled page 1 entirely with
    old COMPLETED rows, so the filtered hall rendered empty (production
    incident 2026-11-22). Keep the hall scope claimable-only; personal history
    lives in 「我的订单」 and the admin dispatch list.

    与 ``build_hall_visibility_scope`` 不同，本函数**不对管理员特判**：管理员
    浏览公开大厅时同样只看可抢订单（否则管理员的大厅也会被历史单填满）。
    管理员的全量订单视图由后台派单管理（``GET /admin/orders``）提供。
    """
    now = datetime.now(timezone.utc)
    return (
        Order.status.in_((OrderStatus.PENDING, OrderStatus.LOCKED))
        & (Order.claim_status == ClaimStatus.OPEN)
        & (Order.is_archived.is_(False))
        & (or_(Order.deadline.is_(None), Order.deadline > now))
        & (Order.claimed_count < Order.max_claims)
        # 指定派单只对指定人可抢：未指定（NULL）保持原大厅语义。
        & (
            Order.designated_booster_id.is_(None)
            | (Order.designated_booster_id == user.id)
        )
        & _product_hall_scope(user)
    )


def purchased_level(legacy_level):
    # A snapshot can explicitly allow all levels. Only missing keys fall back.
    return case(
        (func.json_contains_path(Order.sku_snapshot, "one", "$.required_level") == 1,
         func.json_unquote(func.json_extract(Order.sku_snapshot, "$.required_level"))),
        else_=func.coalesce(legacy_level, BoosterLevel.NORMAL.value),
    )


def _product_hall_scope(user: User):
    if user.role == UserRole.ADMIN:
        return true()
    offers_product = exists(select(BoosterProduct.id).where(
        BoosterProduct.booster_id == user.id, BoosterProduct.product_id == Order.product_id,
    ))
    eligible = offers_product | (Order.designated_booster_id == user.id)
    if (user.booster_level or BoosterLevel.NORMAL.value) != BoosterLevel.ACE.value:
        legacy_level = select(ProductSku.required_level).where(ProductSku.id == Order.sku_id).scalar_subquery()
        eligible = eligible & (purchased_level(legacy_level) != BoosterLevel.ACE.value)
    return Order.product_id.is_(None) | eligible


__all__ = [
    'logging',
    'math',
    'datetime',
    'timedelta',
    'timezone',
    'Decimal',
    'Any',
    'HTTPException',
    'status',
    'Text',
    'and_',
    'case',
    'cast',
    'exists',
    'func',
    'or_',
    'select',
    'true',
    'update',
    'IntegrityError',
    'AsyncSession',
    'aliased',
    'joinedload',
    'selectinload',
    'ttl_cache',
    'settings',
    'resolve_service_fee_rate',
    'product_day_bounds',
    'encrypt_text',
    'escape_like',
    'apply_title_replacements',
    'normalize_rules',
    'BoosterService',
    'SETTLEMENT_MODE_AFTER_APPROVAL',
    'SETTLEMENT_MODE_AFTER_DELIVERY',
    'SETTLEMENT_MODE_ORDER_DELAY',
    'DepositSetting',
    'DepositTier',
    'Game',
    'ClaimLifecycleStatus',
    'ClaimStatus',
    'Order',
    'OrderClaim',
    'OrderStatus',
    'PaymentStatus',
    'AfterSaleStatus',
    'OrderAfterSale',
    'BoosterLevel',
    'BoosterProduct',
    'ProductSku',
    'OrderCancelRequest',
    'OrderCancelRequestStatus',
    'PublisherBlacklist',
    'BOOSTER_ONLY_DETAIL',
    'User',
    'UserRole',
    'Wallet',
    'WalletTransaction',
    'WalletTransactionType',
    'BoosterServiceOrderCreate',
    'DesignatedBoosterBrief',
    'OrderCreate',
    'OrderUpdate',
    'LLMService',
    'platform_income_service',
    'ACCEPT_BLOCKED_DETAIL',
    'is_user_blacklisted',
    'can_publish_effective',
    'publish_forbidden_detail',
    'get_hall_sort_mode',
    'get_or_create_site_setting',
    'get_order_title_replacements',
    'calculate_order_income',
    'get_wallet_service',
    'logger',
    '_ZERO',
    'ACCEPT_DESIGNATED_OTHER_DETAIL',
    'attach_designated_booster_briefs',
    '_to_decimal',
    '_ensure_utc',
    'SERVICE_ORDER_MIN_HOURS',
    'SERVICE_ORDER_HOUR_STEP',
    'build_hall_visibility_scope',
    'build_public_hall_scope',
    '_product_hall_scope',
    'purchased_level',
]

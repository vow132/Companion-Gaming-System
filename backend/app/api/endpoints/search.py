"""Unified search API endpoints."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import String, Text, cast, false, func, or_, select, true

from app.api.deps import DatabaseSession, OptionalCurrentUser, ReadDatabaseSession
from app.api.rate_limit import enforce_hall_list_limit, enforce_key_limit, enforce_user_limit
from app.core.client_ip import client_ip_from_request
from app.core.security import escape_like
from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.order import Order
from app.models.user import User, UserRole
from app.schemas.booster_service import BoosterServiceListResponse, BoosterServiceResponse
from app.schemas.order import OrderListResponse, OrderResponse
from app.schemas.search import SearchResponse, SearchType
from app.services.orders.common import build_public_hall_scope
from app.services.profile_visibility import public_profile_condition
from app.services.search_query import fulltext_candidates
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/search", tags=["search"])


def _build_order_response(
    items: list[Order],
    total: int,
    page: int,
    page_size: int,
) -> OrderListResponse:
    pages = (total + page_size - 1) // page_size if total > 0 else 0

    def _to_public(item: Order) -> OrderResponse:
        response = OrderResponse.model_validate(item)
        return response.model_copy(
            update={"game_account": None, "boss_contact": None}
        )

    return OrderListResponse(
        items=[_to_public(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


def _build_service_response(
    items: list[BoosterService],
    total: int,
    page: int,
    page_size: int,
) -> BoosterServiceListResponse:
    pages = (total + page_size - 1) // page_size if total > 0 else 0
    return BoosterServiceListResponse(
        items=[BoosterServiceResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.get("/", response_model=SearchResponse)
async def search(
    request: Request,
    db: ReadDatabaseSession,
    primary_db: DatabaseSession,
    current_user: OptionalCurrentUser,
    q: Annotated[str, Query(max_length=100, description="关键词")] = "",
    type: Annotated[SearchType, Query(description="搜索类型")] = SearchType.ALL,
    game_id: Annotated[int | None, Query(description="游戏ID")] = None,
    category: Annotated[GameCategory | None, Query(description="游戏分类")] = None,
    platform: Annotated[GamePlatform | None, Query(description="游戏平台")] = None,
    price_min: Annotated[Decimal | None, Query(description="最低价格")] = None,
    price_max: Annotated[Decimal | None, Query(description="最高价格")] = None,
    service_type: Annotated[str | None, Query(description="服务类型")] = None,
    page: Annotated[int, Query(ge=1, description="页码")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页数量")] = 20,
) -> SearchResponse:
    keyword = q.strip()
    like_pattern = f"%{escape_like(keyword)}%"
    structured = any(value is not None for value in (game_id, category, platform, price_min, price_max)) or bool(service_type)

    order_results: OrderListResponse | None = None
    service_results: BoosterServiceListResponse | None = None

    hall_allowed = current_user is not None and current_user.role in (UserRole.BOOSTER, UserRole.ADMIN)
    if type == SearchType.ORDERS and not hall_allowed:
        raise HTTPException(403 if current_user else 401, "仅打手和管理员可搜索大厅订单")
    if hall_allowed and type in (SearchType.ORDERS, SearchType.ALL):
        if current_user.role != UserRole.ADMIN:
            await enforce_hall_list_limit(current_user.id)
        # 搜索结果遵循公开大厅的开放状态与角色权限。
        order_filters = [build_public_hall_scope(current_user)]
        order_stmt = select(Order)
        order_count_stmt = select(func.count(Order.id))

        if keyword:
            candidate_filter = fulltext_candidates(Order.search_text, keyword, filtered=structured)
            if candidate_filter is not None:
                order_filters.append(candidate_filter)
            keyword_filter = or_(
                Order.game_name.like(like_pattern),
                Order.description_raw.like(like_pattern),
                cast(Order.ai_tags, Text).like(like_pattern),
            )
            order_filters.append(keyword_filter)

        if game_id is not None:
            order_filters.append(Order.game_id == game_id)
        if price_min is not None:
            order_filters.append(Order.price >= price_min)
        if price_max is not None:
            order_filters.append(Order.price <= price_max)
        if service_type:
            order_filters.append(Order.service_type == service_type.strip())
        if category is not None or platform is not None:
            order_stmt = order_stmt.join(Game, Order.game_id == Game.id)
            order_count_stmt = order_count_stmt.join(Game, Order.game_id == Game.id)
            if category is not None:
                order_filters.append(Game.category == category)
            if platform is not None:
                order_filters.append(Game.platform == platform)

        order_total = int(
            (await db.execute(order_count_stmt.where(*order_filters))).scalar() or 0
        )
        orders = list(
            (
                await db.execute(
                    order_stmt
                    .where(*order_filters)
                    .order_by(Order.created_at.desc(), Order.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()
        )
        if db is not primary_db and orders:
            # Replication lag must not restore current order/qualification
            # restrictions. Only this bounded candidate page is rechecked.
            visible_ids = set((await primary_db.scalars(select(Order.id).where(
                Order.id.in_([item.id for item in orders]), build_public_hall_scope(current_user),
            ))).all())
            visible = [item for item in orders if item.id in visible_ids]
            order_total = max(0, order_total - (len(orders) - len(visible)))
            orders = visible
        order_results = _build_order_response(orders, order_total, page, page_size)

    if type in (SearchType.SERVICES, SearchType.ALL):
        if current_user is None:
            await enforce_key_limit(f"service_search:ip:{client_ip_from_request(request)}", 30, 60,
                                    code="search_rate_limited")
        else:
            await enforce_user_limit(current_user.id, "service_search", 60, 60, code="search_rate_limited")
        # Equality on non-null booleans is sargable in MySQL; IS TRUE/FALSE
        # prevents the discovery index's leading columns from being used.
        service_visibility = [BoosterService.is_available == true(), BoosterService.moderation_hidden == false(), BoosterService.booster_id.in_(
            select(User.id).where(User.role == UserRole.BOOSTER, public_profile_condition())
        )]
        service_filters = list(service_visibility)
        service_stmt = select(BoosterService)
        service_count_stmt = select(func.count(BoosterService.id))

        if keyword:
            candidate_filter = fulltext_candidates(BoosterService.search_text, keyword, filtered=structured)
            if candidate_filter is not None:
                service_filters.append(candidate_filter)
            keyword_filter = or_(
                BoosterService.title.like(like_pattern),
                BoosterService.description.like(like_pattern),
                cast(BoosterService.tags, String(2000)).like(like_pattern),
            )
            service_filters.append(keyword_filter)

        if game_id is not None:
            service_filters.append(BoosterService.game_id == game_id)
        if price_min is not None:
            service_filters.append(BoosterService.price_per_hour >= price_min)
        if price_max is not None:
            service_filters.append(BoosterService.price_per_hour <= price_max)
        if service_type:
            service_filters.append(BoosterService.service_type == service_type.strip())
        if category is not None or platform is not None:
            service_stmt = service_stmt.join(Game, BoosterService.game_id == Game.id)
            service_count_stmt = service_count_stmt.join(Game, BoosterService.game_id == Game.id)
            if category is not None:
                service_filters.append(Game.category == category)
            if platform is not None:
                service_filters.append(Game.platform == platform)

        service_total = int(
            (await db.execute(service_count_stmt.where(*service_filters))).scalar() or 0
        )
        services = list(
            (
                await db.execute(
                    service_stmt
                    .where(*service_filters)
                    .order_by(BoosterService.created_at.desc(), BoosterService.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()
        )
        if db is not primary_db and services:
            # Profile hiding and moderation are current access rules, unlike
            # the eventual discovery count. Recheck them on the primary.
            visible_ids = set((await primary_db.scalars(select(BoosterService.id).where(
                BoosterService.id.in_([item.id for item in services]), *service_visibility,
            ))).all())
            visible = [item for item in services if item.id in visible_ids]
            service_total = max(0, service_total - (len(services) - len(visible)))
            services = visible
        service_results = _build_service_response(services, service_total, page, page_size)

    # Signing can write its URL cache and checks current media permissions. It
    # must remain on the primary even when discovery queries use a replica.
    return await sign_urls_in_payload(primary_db, SearchResponse(
        q=keyword,
        type=type,
        orders=order_results,
        services=service_results,
    ), current_user)

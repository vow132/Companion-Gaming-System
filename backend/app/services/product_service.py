"""
Boss-side catalog service (老板端，2026-11-29).

平台商品、分类、规格的查询与维护；达人（打手公开资料）列表；老板按规格下单；
客户点单榜。下单复用 ``OrderService.create_order``：托管扣款、指定打手校验、
服务费、标题替换都走同一条路径，只是跳过「发单权限」（买商品不是发自定义需求）。
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ttl_cache
from app.core.product_time import product_day_bounds
from app.core.security import escape_like
from app.models.booster_service import BoosterService
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.product import (
    BOOSTER_LEVEL_RANK,
    BoosterLevel,
    BoosterProduct,
    Product,
    ProductCategory,
    ProductSku,
    level_satisfies,
)
from app.models.review import Review
from app.models.user import User, UserRole
from app.schemas.order import OrderCreate
from app.schemas.product import (
    BoosterCard,
    BoosterListResponse,
    BoosterProfileDetail,
    BoosterReviewItem,
    BoosterServiceBrief,
    CustomerRankEntry,
    CustomerRankResponse,
    ProductCategoryCreate,
    ProductCategoryResponse,
    ProductCategoryUpdate,
    ProductCreate,
    ProductDetail,
    ProductListItem,
    ProductListResponse,
    ProductOrderCreate,
    ProductSkuInput,
    ProductSkuResponse,
    ProductUpdate,
)
from app.services.html_sanitizer import sanitize_announcement_html
from app.services.leaderboard_service import _period_start_utc
from app.services.order_service import get_order_service
from app.services.profile_visibility import profile_access_condition, public_profile_condition, public_profile_ids
from app.services.wallet_service import get_wallet_service

ProductSort = Literal["default", "sales", "price_asc", "price_desc", "newest"]
BoosterSort = Literal["default", "level"]

# 达人卡片上最多展示几项服务
CARD_SERVICE_LIMIT = 4
# 达人列表排序：可接单 > 忙碌 > 休息
_WORK_STATUS_ORDER = {"AVAILABLE": 0, "BUSY": 1, "RESTING": 2}
_PROFILE_TIMEZONE = timezone(timedelta(hours=8))


def _booster_local_now() -> datetime:
    return datetime.now(_PROFILE_TIMEZONE)


def _regular_hours_condition(available_now: bool):
    """Filter the same UTC+8 instant in both count and paginated SQL queries.

    A recurring overnight slot ends on the following weekday, including Sunday
    to Monday. Missing or null recurring schedules never count as availability.
    """
    current = _booster_local_now()
    weekday = current.weekday()
    clock = current.strftime("%H:%M")
    condition = """
        users.id IN (
            SELECT profile_owner.id
            FROM users AS profile_owner
            JOIN JSON_TABLE(
                profile_owner.regular_hours,
                '$[*]' COLUMNS (
                    weekday INTEGER PATH '$.weekday' NULL ON EMPTY NULL ON ERROR,
                    start_time VARCHAR(5) PATH '$.start' NULL ON EMPTY NULL ON ERROR,
                    end_time VARCHAR(5) PATH '$.end' NULL ON EMPTY NULL ON ERROR
                )
            ) AS profile_hours
            WHERE JSON_TYPE(profile_owner.regular_hours) = 'ARRAY'
              AND profile_hours.weekday BETWEEN 0 AND 6
              AND profile_hours.start_time REGEXP '^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$'
              AND profile_hours.end_time REGEXP '^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$'
              AND (
                  (profile_hours.start_time < profile_hours.end_time
                   AND profile_hours.weekday = :profile_weekday
                   AND profile_hours.start_time <= :profile_clock
                   AND :profile_clock < profile_hours.end_time)
                  OR
                  (profile_hours.start_time > profile_hours.end_time
                   AND ((profile_hours.weekday = :profile_weekday
                         AND profile_hours.start_time <= :profile_clock)
                        OR (profile_hours.weekday = :profile_previous_weekday
                            AND :profile_clock < profile_hours.end_time)))
              )
        )
    """
    return text(condition if available_now else "NOT " + condition).bindparams(
        profile_weekday=weekday,
        profile_previous_weekday=(weekday - 1) % 7,
        profile_clock=clock,
    )


def _pages(total: int, page_size: int) -> int:
    return (total + page_size - 1) // page_size if total > 0 else 0


def _mask_name(name: str) -> str:
    """客户点单榜昵称脱敏：保留首尾各一字。"""
    if len(name) <= 1:
        return name + "*"
    if len(name) == 2:
        return name[0] + "*"
    return name[0] + "*" * min(len(name) - 2, 3) + name[-1]


def public_review(review: Review) -> BoosterReviewItem:
    return BoosterReviewItem(
        id=review.id, rating=review.rating, content=review.content,
        reviewer_name=_mask_name(review.reviewer.username if review.reviewer else "老板"),
        created_at=review.created_at,
    )


def _active_skus(product: Product) -> list[ProductSku]:
    return [sku for sku in product.skus if sku.is_active]


def _min_price(product: Product) -> Decimal | None:
    prices = [sku.price for sku in _active_skus(product)]
    return min(prices) if prices else None


def _list_item(product: Product) -> ProductListItem:
    covers = product.cover_images or []
    skus = _active_skus(product)
    return ProductListItem(
        ace_only=bool(skus) and all(sku.required_level == BoosterLevel.ACE.value for sku in skus),
        id=product.id,
        title=product.title,
        subtitle=product.subtitle,
        category_id=product.category_id,
        category_name=product.category.name if product.category else None,
        game_id=product.game_id,
        game_name=product.game.name if product.game else None,
        cover_image=covers[0] if covers else None,
        tags=product.tags or [],
        min_price=_min_price(product),
        sold_count=product.sold_count,
        daily_limit=product.daily_limit,
        is_featured=product.is_featured,
        is_active=product.is_active,
    )


class ProductService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── 分类 ─────────────────────────────────────────────────────────────

    async def list_categories(self, *, active_only: bool = True) -> list[ProductCategoryResponse]:
        count_filter = [Product.category_id == ProductCategory.id]
        if active_only:
            count_filter.append(Product.is_active.is_(True))
        product_count = (
            select(func.count(Product.id)).where(*count_filter).scalar_subquery()
        )
        query = select(ProductCategory, product_count).order_by(
            ProductCategory.sort_order, ProductCategory.id
        )
        if active_only:
            query = query.where(ProductCategory.is_active.is_(True))
        rows = (await self._db.execute(query)).all()
        return [
            ProductCategoryResponse(
                id=category.id,
                name=category.name,
                icon_url=category.icon_url,
                game_id=category.game_id,
                sort_order=category.sort_order,
                is_active=category.is_active,
                product_count=int(count or 0),
            )
            for category, count in rows
        ]

    async def _get_category(self, category_id: int) -> ProductCategory:
        category = await self._db.get(ProductCategory, category_id)
        if category is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分类不存在")
        return category

    async def create_category(self, data: ProductCategoryCreate) -> ProductCategory:
        category = ProductCategory(**data.model_dump())
        self._db.add(category)
        await self._db.flush()
        return category

    async def update_category(
        self, category_id: int, data: ProductCategoryUpdate
    ) -> ProductCategory:
        category = await self._get_category(category_id)
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(category, key, value)
        await self._db.flush()
        return category

    async def delete_category(self, category_id: int) -> None:
        category = await self._get_category(category_id)
        # 外键 SET NULL：分类下的商品变成「未分类」，不会被删除
        await self._db.delete(category)
        await self._db.flush()

    # ── 商品查询 ─────────────────────────────────────────────────────────

    async def list_products(
        self,
        *,
        category_id: int | None = None,
        game_id: int | None = None,
        q: str | None = None,
        featured: bool | None = None,
        sort: ProductSort = "default",
        page: int = 1,
        page_size: int = 20,
        active_only: bool = True,
    ) -> ProductListResponse:
        filters = []
        if active_only:
            filters.append(Product.is_active.is_(True))
        if category_id is not None:
            filters.append(Product.category_id == category_id)
        if game_id is not None:
            filters.append(Product.game_id == game_id)
        if featured is not None:
            filters.append(Product.is_featured.is_(featured))
        if q and q.strip():
            pattern = f"%{escape_like(q.strip())}%"
            filters.append(
                or_(Product.title.like(pattern), Product.subtitle.like(pattern))
            )

        total = int(
            (await self._db.execute(select(func.count(Product.id)).where(*filters))).scalar() or 0
        )

        min_price = (
            select(func.min(ProductSku.price))
            .where(ProductSku.product_id == Product.id, ProductSku.is_active.is_(True))
            .scalar_subquery()
        )
        order_by = {
            "sales": [Product.sold_count.desc(), Product.id.desc()],
            "price_asc": [min_price.asc(), Product.id.desc()],
            "price_desc": [min_price.desc(), Product.id.desc()],
            "newest": [Product.id.desc()],
        }.get(
            sort,
            [Product.is_featured.desc(), Product.sort_order, Product.id.desc()],
        )
        rows = (
            await self._db.execute(
                select(Product)
                .where(*filters)
                .order_by(*order_by)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).unique().scalars().all()
        return ProductListResponse(
            items=[_list_item(product) for product in rows],
            total=total,
            page=page,
            page_size=page_size,
            pages=_pages(total, page_size),
        )

    async def get_product(self, product_id: int, *, active_only: bool = True) -> Product:
        product = (
            await self._db.execute(select(Product).where(Product.id == product_id))
        ).unique().scalar_one_or_none()
        if product is None or (active_only and not product.is_active):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="商品不存在或已下架")
        return product

    async def _today_ordered(self, user_id: int, product_id: int) -> int:
        """今天（北京时间自然日）已购买的**件数**（按 quantity 累加，取消单不计）。"""
        start, end = product_day_bounds(datetime.now(timezone.utc))
        snapshots = (
            await self._db.execute(
                select(Order.sku_snapshot).where(
                    Order.user_id == user_id,
                    Order.product_id == product_id,
                    Order.status != OrderStatus.CANCELLED,
                    Order.created_at >= start,
                    Order.created_at < end,
                )
                # 锁定读（FOR SHARE）读最新已提交数据：REPEATABLE READ 下普通
                # 读用的是事务早先建立的快照，排队拿到钱包锁之后仍看不到
                # 前一个请求刚提交的订单，限购就会被并发绕过。
                .with_for_update(read=True)
            )
        ).scalars().all()
        total = 0
        for snapshot in snapshots:
            try:
                total += max(1, int((snapshot or {}).get("quantity") or 1))
            except (TypeError, ValueError, AttributeError):
                total += 1
        return total

    async def product_detail(
        self, product: Product, viewer: User | None, *, include_inactive_skus: bool = False
    ) -> ProductDetail:
        booster_count = int(
            (
                await self._db.execute(
                    select(func.count(BoosterProduct.id))
                    .join(User, User.id == BoosterProduct.booster_id)
                    .where(
                        BoosterProduct.product_id == product.id,
                        User.role == UserRole.BOOSTER,
                        public_profile_condition(),
                    )
                )
            ).scalar()
            or 0
        )
        skus = product.skus if include_inactive_skus else _active_skus(product)
        item = _list_item(product)
        return ProductDetail(
            **item.model_dump(),
            cover_images=product.cover_images or [],
            detail=product.detail,
            skus=[ProductSkuResponse.model_validate(sku) for sku in skus],
            sort_order=product.sort_order,
            booster_count=booster_count,
            today_ordered=(
                await self._today_ordered(viewer.id, product.id) if viewer is not None else None
            ),
        )

    # ── 商品维护（管理端）───────────────────────────────────────────────

    def _apply_skus(self, product: Product, skus: list[ProductSkuInput]) -> None:
        existing = {sku.id: sku for sku in product.skus}
        seen: set[int] = set()
        for index, data in enumerate(skus):
            values = data.model_dump(exclude={"id"})
            if not data.sort_order:
                values["sort_order"] = index
            if data.id is not None:
                sku = existing.get(data.id)
                if sku is None:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"规格 {data.id} 不属于该商品",
                    )
                for key, value in values.items():
                    setattr(sku, key, value)
                seen.add(sku.id)
            else:
                product.skus.append(ProductSku(**values))
        # 未出现的旧规格只下架不删除：历史订单的 sku_id 仍要能查到
        for sku_id, sku in existing.items():
            if sku_id not in seen:
                sku.is_active = False

    async def create_product(self, data: ProductCreate) -> Product:
        values = data.model_dump(exclude={"skus"})
        values["detail"] = sanitize_announcement_html(values["detail"]) if values.get("detail") else None
        product = Product(**values, skus=[])
        self._apply_skus(product, data.skus)
        self._db.add(product)
        await self._db.flush()
        return await self.get_product(product.id, active_only=False)

    async def update_product(self, product_id: int, data: ProductUpdate) -> Product:
        product = await self.get_product(product_id, active_only=False)
        values = data.model_dump(exclude_unset=True, exclude={"skus"})
        if "detail" in values:
            values["detail"] = sanitize_announcement_html(values["detail"]) if values["detail"] else None
        if "tags" in values and values["tags"] is not None:
            values["tags"] = [tag.strip()[:20] for tag in values["tags"] if tag and tag.strip()]
        for key, value in values.items():
            setattr(product, key, value)
        if data.skus is not None:
            self._apply_skus(product, data.skus)
        await self._db.flush()
        self._db.expire(product)
        return await self.get_product(product_id, active_only=False)

    async def delete_product(self, product_id: int) -> None:
        """下架而不是物理删除：历史订单仍引用该商品。"""
        product = await self.get_product(product_id, active_only=False)
        product.is_active = False
        await self._db.flush()

    # ── 下单 ─────────────────────────────────────────────────────────────

    async def create_product_order(
        self, product: Product, payload: ProductOrderCreate, user: User
    ) -> Order:
        if user.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="管理员不能购买商品，请使用老板账号下单",
            )
        sku = next((s for s in product.skus if s.id == payload.sku_id), None)
        if sku is None or not sku.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="规格不存在或已下架")

        if product.daily_limit is not None:
            # 先锁买家钱包行：同一老板的并发下单在这里排队，避免两个请求都
            # 读到「今天还没买」而同时通过限购（托管扣款本来也要锁这一行）。
            wallet_service = get_wallet_service(self._db)
            wallet = await wallet_service.get_or_create_wallet(user.id)
            await wallet_service._lock_wallet(wallet.id)
            ordered = await self._today_ordered(user.id, product.id)
            if ordered + payload.quantity > product.daily_limit:
                remaining = max(0, product.daily_limit - ordered)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"该商品每日限购 {product.daily_limit} 件，"
                        f"今天还可购买 {remaining} 件"
                    ),
                )

        # 指定达人：必须勾选了该商品、等级满足规格（角色/停用/拉黑等由 create_order 校验）
        if payload.designated_booster_id is not None:
            booster = await self._db.get(User, payload.designated_booster_id)
            if booster is None or booster.role != UserRole.BOOSTER:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="指定的达人不存在")
            offers = (
                await self._db.execute(
                    select(BoosterProduct.id).where(
                        BoosterProduct.booster_id == booster.id,
                        BoosterProduct.product_id == product.id,
                    )
                )
            ).scalar_one_or_none()
            if offers is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="该达人未开通此商品"
                )
            if not level_satisfies(booster.booster_level, sku.required_level):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该达人等级不满足所选规格要求",
                )
            if booster.work_status == "RESTING":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="该达人正在休息，暂不接单"
                )

        unit_price = Decimal(sku.price)
        total_price = unit_price * payload.quantity
        if total_price > 100000:
            raise HTTPException(422, "单笔订单总金额不能超过 100000 元")
        title = f"{product.title}（{sku.name}）"
        if payload.quantity > 1:
            title = f"{title} ×{payload.quantity}"
        game_name = product.game.name if product.game else (
            product.category.name if product.category else "平台商品"
        )
        order_data = OrderCreate(
            game_id=product.game_id,
            game_name=game_name,
            title=title[:200],
            intro=product.subtitle,
            price=total_price,
            max_claims=1,
            designated_booster_id=payload.designated_booster_id,
            game_account=payload.game_account,
            game_password=payload.game_password,
            server=payload.server,
            boss_contact=payload.boss_contact,
            notes=payload.notes,
            coupon_id=payload.coupon_id,
        )
        order = await get_order_service(self._db).create_order(
            order_data,
            user,
            enforce_publish_permission=False,
            checkout=payload.checkout,
            source_fields={
                "order_source": "PRODUCT",
                "product_id": product.id,
                "sku_id": sku.id,
                "sku_snapshot": {
                    "product_title": product.title,
                    "sku_name": sku.name,
                    "unit_price": str(unit_price),
                    "quantity": payload.quantity,
                    "required_level": sku.required_level,
                    "cover_image": (product.cover_images or [None])[0],
                },
            },
        )
        # 「已售」按下单计（与参考站一致）；取消的订单不回退，避免数字跳动。
        # 用 SQL 原子自增：读-改-写在并发下单时会互相覆盖丢计数。
        await self._db.execute(
            update(Product)
            .where(Product.id == product.id)
            .values(sold_count=func.coalesce(Product.sold_count, 0) + payload.quantity)
            .execution_options(synchronize_session=False)
        )
        await self._db.refresh(product, attribute_names=["sold_count"])
        return order

    # ── 达人 ─────────────────────────────────────────────────────────────

    async def _booster_stats(self, booster_ids: list[int]) -> dict[int, dict]:
        stats: dict[int, dict] = {
            bid: {"completed_orders": 0, "rating_avg": None, "rating_count": 0}
            for bid in booster_ids
        }
        if not booster_ids:
            return stats
        completed = await self._db.execute(
            select(OrderClaim.booster_id, func.count(OrderClaim.id))
            .where(
                OrderClaim.booster_id.in_(booster_ids),
                OrderClaim.status == ClaimLifecycleStatus.SETTLED,
            )
            .group_by(OrderClaim.booster_id)
        )
        for bid, count in completed.all():
            stats[bid]["completed_orders"] = int(count)
        ratings = await self._db.execute(
            select(Review.target_id, func.avg(Review.rating), func.count(Review.id))
            .where(Review.target_id.in_(booster_ids), Review.is_hidden.is_(False))
            .group_by(Review.target_id)
        )
        for bid, avg, count in ratings.all():
            stats[bid]["rating_avg"] = round(float(avg), 1) if avg is not None else None
            stats[bid]["rating_count"] = int(count)
        return stats

    async def _booster_services(
        self, booster_ids: list[int]
    ) -> dict[int, list[BoosterServiceBrief]]:
        services: dict[int, list[BoosterServiceBrief]] = {bid: [] for bid in booster_ids}
        if not booster_ids:
            return services
        product_rows = (
            await self._db.execute(
                select(BoosterProduct.booster_id, Product)
                .join(Product, Product.id == BoosterProduct.product_id)
                .where(
                    BoosterProduct.booster_id.in_(booster_ids),
                    Product.is_active.is_(True),
                )
                .order_by(Product.sold_count.desc(), Product.id)
            )
        ).unique().all()
        for bid, product in product_rows:
            covers = product.cover_images or []
            services[bid].append(
                BoosterServiceBrief(
                    kind="PRODUCT",
                    id=product.id,
                    title=product.title,
                    price=_min_price(product),
                    price_unit="ORDER",
                    sold_count=product.sold_count,
                    cover_image=covers[0] if covers else None,
                )
            )
        card_rows = (
            await self._db.execute(
                select(BoosterService)
                .where(
                    BoosterService.booster_id.in_(booster_ids),
                    BoosterService.is_available.is_(True),
                    BoosterService.moderation_hidden.is_(False),
                )
                .order_by(BoosterService.order_count.desc(), BoosterService.id)
            )
        ).unique().scalars().all()
        for card in card_rows:
            services[card.booster_id].append(
                BoosterServiceBrief(
                    kind="SERVICE",
                    id=card.id,
                    title=card.title,
                    price=card.price_per_hour,
                    price_unit=card.price_unit,
                    sold_count=card.order_count,
                    cover_image=card.cover_url,
                )
            )
        return services

    async def _cards(self, users: list[User], *, service_limit: int | None) -> list[BoosterCard]:
        ids = [user.id for user in users]
        stats = await self._booster_stats(ids)
        services = await self._booster_services(ids)
        cards = []
        for user in users:
            items = services.get(user.id, [])
            cards.append(
                BoosterCard(
                    id=user.id,
                    username=user.username,
                    avatar_url=user.avatar_url,
                    gender=user.gender,
                    bio=user.bio,
                    booster_level=user.booster_level or BoosterLevel.NORMAL.value,
                    work_status=user.work_status or "AVAILABLE",
                    voice_url=user.voice_url,
                    voice_duration_seconds=user.voice_duration_seconds,
                    heroes=user.heroes or [],
                    rank_tags=user.rank_tags or [],
                    regular_hours=user.regular_hours or [],
                    service_count=len(items),
                    services=items[:service_limit] if service_limit else items,
                    **stats[user.id],
                )
            )
        return cards

    async def list_boosters(
        self,
        *,
        work_status: str | None = None,
        level: str | None = None,
        category_id: int | None = None,
        product_id: int | None = None,
        q: str | None = None,
        hero: str | None = None,
        rank_tag: str | None = None,
        has_voice: bool | None = None,
        available_now: bool | None = None,
        sort: BoosterSort = "default",
        page: int = 1,
        page_size: int = 20,
    ) -> BoosterListResponse:
        filters = [User.role == UserRole.BOOSTER, public_profile_condition()]
        if work_status:
            filters.append(User.work_status == work_status)
        if level:
            filters.append(User.booster_level == level)
        if hero is not None:
            filters.append(func.json_contains(User.heroes, json.dumps(hero.strip(), ensure_ascii=False)) == 1)
        if rank_tag is not None:
            filters.append(func.json_contains(User.rank_tags, json.dumps(rank_tag.strip(), ensure_ascii=False)) == 1)
        if has_voice is not None:
            voice_present = func.length(func.trim(func.coalesce(User.voice_url, ""))) > 0
            filters.append(voice_present if has_voice else ~voice_present)
        if available_now is not None:
            filters.append(_regular_hours_condition(available_now))
        if q and q.strip():
            keyword = q.strip()
            pattern = f"%{escape_like(keyword)}%"
            conditions = [User.username.like(pattern)]
            if keyword.isdigit():
                conditions.append(User.id == int(keyword))
            filters.append(or_(*conditions))
        if product_id is not None or category_id is not None:
            offer = select(BoosterProduct.booster_id).join(
                Product, Product.id == BoosterProduct.product_id
            ).where(Product.is_active.is_(True))
            if product_id is not None:
                offer = offer.where(BoosterProduct.product_id == product_id)
            if category_id is not None:
                offer = offer.where(Product.category_id == category_id)
            filters.append(User.id.in_(offer))

        total = int(
            (await self._db.execute(select(func.count(User.id)).where(*filters))).scalar() or 0
        )
        status_rank = case(
            *[(User.work_status == key, value) for key, value in _WORK_STATUS_ORDER.items()],
            else_=9,
        )
        # 等级按业务高低排序（王牌在前）；直接按字符串 DESC 会让 "NORMAL" > "ACE"。
        level_rank = case(
            *[(User.booster_level == key, value) for key, value in BOOSTER_LEVEL_RANK.items()],
            else_=0,
        ).desc()
        ranks = (level_rank, status_rank) if sort == "level" else (status_rank, level_rank)
        users = (
            await self._db.execute(
                select(User)
                .where(*filters)
                .order_by(*ranks, User.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return BoosterListResponse(
            items=await self._cards(list(users), service_limit=CARD_SERVICE_LIMIT),
            total=total,
            page=page,
            page_size=page_size,
            pages=_pages(total, page_size),
        )

    async def get_booster_profile(self, booster_id: int, *, viewer: User | None = None) -> BoosterProfileDetail:
        user = await self._db.scalar(select(User).where(
            User.id == booster_id, User.role == UserRole.BOOSTER, profile_access_condition(viewer),
        ))
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="达人不存在")
        card = (await self._cards([user], service_limit=None))[0]
        reviews = (
            await self._db.execute(
                select(Review)
                .where(Review.target_id == booster_id, Review.is_hidden.is_(False))
                .order_by(Review.created_at.desc())
                .limit(20)
            )
        ).unique().scalars().all()
        return BoosterProfileDetail(
            **card.model_dump(),
            created_at=user.created_at,
            reviews=[public_review(review) for review in reviews],
        )

    async def get_selected_product_ids(self, booster_id: int) -> list[int]:
        rows = await self._db.execute(
            select(BoosterProduct.product_id)
            .where(BoosterProduct.booster_id == booster_id)
            .order_by(BoosterProduct.product_id)
        )
        return [int(pid) for pid in rows.scalars().all()]

    async def set_selected_products(self, booster: User, product_ids: list[int]) -> list[int]:
        wanted = set(product_ids)
        if wanted:
            valid = set(
                (
                    await self._db.execute(
                        select(Product.id).where(
                            Product.id.in_(wanted), Product.is_active.is_(True)
                        )
                    )
                ).scalars().all()
            )
            if booster.booster_level != BoosterLevel.ACE.value:
                active_sku = (ProductSku.product_id == Product.id, ProductSku.is_active.is_(True))
                restricted = await self._db.scalar(select(Product.id).where(
                    Product.id.in_(wanted), select(ProductSku.id).where(*active_sku).exists(),
                    ~select(ProductSku.id).where(*active_sku, or_(ProductSku.required_level.is_(None),
                        ProductSku.required_level != BoosterLevel.ACE.value)).exists(),
                ).limit(1))
                if restricted is not None:
                    raise HTTPException(403, "该商品仅向王牌打手开放")
            invalid = wanted - valid
            if invalid:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"商品不存在或已下架：{sorted(invalid)}",
                )
        current = set(await self.get_selected_product_ids(booster.id))
        for pid in current - wanted:
            row = (
                await self._db.execute(
                    select(BoosterProduct).where(
                        BoosterProduct.booster_id == booster.id,
                        BoosterProduct.product_id == pid,
                    )
                )
            ).scalar_one()
            await self._db.delete(row)
        for pid in wanted - current:
            self._db.add(BoosterProduct(booster_id=booster.id, product_id=pid))
        await self._db.flush()
        return sorted(wanted)

    # ── 客户点单榜 ───────────────────────────────────────────────────────

    async def customer_rank(self, period: Literal["day", "week", "all"] = "week") -> CustomerRankResponse:
        """按老板下单消费额排名（取消的订单不计），昵称脱敏。

        公开接口、无需登录：结果短时缓存，避免被反复请求时每次都对全部订单
        做聚合（period=all 是全表扫描）。
        """
        rows = await ttl_cache.get_or_compute(
            f"customer_rank_rows:{period}", lambda: self._compute_customer_rank(period)
        )
        visible_ids = await public_profile_ids(self._db, [row[0] for row in rows])
        rows = [row for row in rows if row[0] in visible_ids][:30]
        return CustomerRankResponse(
            period=period,
            items=[
                CustomerRankEntry(
                    rank=index + 1,
                    display_name=_mask_name(username),
                    avatar_url=avatar,
                    order_count=int(count),
                    total_amount=Decimal(total).quantize(Decimal("0.01")),
                )
                for index, (_, username, avatar, count, total) in enumerate(rows)
            ],
        )

    async def _compute_customer_rank(
        self, period: Literal["day", "week", "all"]
    ) -> list:
        start = _period_start_utc(period, datetime.now(timezone.utc))
        # Purchase-time amount held for the buyer, excluding platform coupon subsidy.
        paid = Order.price * func.coalesce(Order.max_claims, 1) - func.coalesce(Order.coupon_discount, 0)
        filters = [
            Order.status != OrderStatus.CANCELLED,
            User.role != UserRole.ADMIN,
        ]
        if start is not None:
            filters.append(Order.created_at >= start)
        rows = (
            await self._db.execute(
                select(
                    User.id,
                    User.username,
                    User.avatar_url,
                    func.count(Order.id),
                    func.coalesce(func.sum(paid), 0),
                )
                .join(User, User.id == Order.user_id)
                .where(and_(*filters))
                .group_by(User.id, User.username, User.avatar_url)
                .order_by(func.sum(paid).desc())
            )
        ).all()
        return rows


def get_product_service(db: AsyncSession) -> ProductService:
    return ProductService(db)

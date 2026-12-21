"""订单读取：详情、列表、大厅摘要与统计。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from app.services.orders.common import *  # noqa: F401,F403
from sqlalchemy import false


class OrderQueryMixin:
    """订单读取：详情、列表、大厅摘要与统计。"""

    async def publisher_paid_amounts(self, order_ids: list[int]) -> dict[int, Decimal]:
        """整页汇总老板净实付：原托管本金减取消退款及售后退款，不含平台补贴。

        无托管流水的历史/平台单不推算金额，以免将变动的名额和原始优惠混算。
        """
        if not order_ids:
            return {}
        types = WalletTransactionType
        rows = (await self._db.execute(select(
            WalletTransaction.order_id, WalletTransaction.type,
            func.sum(WalletTransaction.amount),
        ).where(
            WalletTransaction.order_id.in_(order_ids),
            WalletTransaction.type.in_((types.ESCROW_HOLD, types.ESCROW_RELEASE,
                types.COUPON_SUBSIDY, types.AFTERSALE_REFUND)),
        ).group_by(WalletTransaction.order_id, WalletTransaction.type))).all()
        totals: dict[int, dict] = {}
        for order_id, tx_type, amount in rows:
            totals.setdefault(order_id, {})[tx_type] = _to_decimal(amount)
        return {
            order_id: max(_ZERO, -amounts.get(types.ESCROW_HOLD, _ZERO)
                - amounts.get(types.ESCROW_RELEASE, _ZERO)
                - amounts.get(types.AFTERSALE_REFUND, _ZERO))
            for order_id, amounts in totals.items()
            if types.ESCROW_HOLD in amounts or types.COUPON_SUBSIDY in amounts
        }

    async def get_order_by_id(
        self,
        order_id: int,
        user: User | None = None,
    ) -> Order:
        """
        Get order by ID with access control.

        Args:
            order_id: Order ID to fetch.
            user: Optional user for access control.

        Returns:
            Order instance.

        Raises:
            HTTPException: If order not found or access denied.
        """
        result = await self._db.execute(
            select(Order)
            .options(
                selectinload(Order.user),
                selectinload(Order.booster),
            )
            .where(Order.id == order_id)
        )
        order = result.scalar_one_or_none()

        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        # Access control
        if user is not None and user.role != UserRole.ADMIN:
            my_claim_exists = (
                await self._db.execute(
                    select(OrderClaim.id)
                    .where(
                        OrderClaim.order_id == order.id,
                        OrderClaim.booster_id == user.id,
                    )
                    .limit(1)
                )
            ).scalar() is not None
            hall_visible = False
            if user.role == UserRole.BOOSTER and order.user_id != user.id and not my_claim_exists:
                hall_visible = await self._db.scalar(select(Order.id).where(
                    Order.id == order.id, build_public_hall_scope(user),
                )) is not None
            can_view = (
                order.user_id == user.id
                or (order.booster_id is not None and order.booster_id == user.id)
                or hall_visible
                or my_claim_exists
            )
            if not can_view:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="无权访问此订单",
                )

        return order

    async def list_orders(
        self,
        user: User | None = None,
        game_name: str | None = None,
        status_filter: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
        mine_published: bool = False,
        boss_contact: str | None = None,
        q: str | None = None,
        cancel_pending_only: bool = False,
        after_sale_only: bool = False,
        apply_hall_sort: bool = False,
        public_hall: bool = False,
        game_id: int | None = None,
        category: str | None = None,
        price_min: Decimal | None = None,
        price_max: Decimal | None = None,
        claim_mode: str | None = None,
        designated_only: bool = False,
    ) -> tuple[list[Order], int, datetime | None, datetime | None]:
        """
        List orders with filtering and pagination.

        Args:
            user: Optional user for filtering (customers see own, boosters see available).
            mine_published: When true, return only orders published by ``user``;
                this scope takes precedence over the hall/assigned-order scope.
            public_hall: When true, return only orders the viewer can actually
                claim (``build_public_hall_scope``), for every role including
                admins. Takes precedence over the legacy role-based scope but
                yields to ``mine_published``. Used by the public hall list, whose
                client-side filter drops anything non-claimable.
            game_name: Optional game name filter.
            status_filter: Optional status filter.
            boss_contact: Optional boss-contact fuzzy filter (ilike); typically
                combined with mine_published=true so publishers can find their
                own orders by the boss ID they filled in.
            cancel_pending_only: When true, return only orders with a pending
                cancellation negotiation (「申请取消中」筛选).
            after_sale_only: When true, return only orders with a pending
                after-sale request (「售后中」筛选)；与订单状态正交。
            apply_hall_sort: When true, the public-hall ordering setting
                (site_settings.hall_sort_mode) decides the time direction.
                Callers must pass True only for the public hall scope; 「我的派单」
                and the admin dispatch list keep the fixed newest-first order.
            page: Page number (1-indexed).
            page_size: Items per page.

        Returns:
            Tuple of (orders list, total count, 大厅最近更新时间, 大厅最近截止时间)。
            后两个为同一聚合查询顺带取回的大厅摘要基线（无可见订单时为 None）。
        """
        query = select(Order).options(
            joinedload(Order.user),
            joinedload(Order.booster),
        )
        # 一次聚合同时取总数与大厅摘要（最近 updated_at / 最早 deadline），
        # 不额外增加查询往返；列表响应带上摘要基线，客户端全量刷新后无需再单独拉摘要。
        count_query = select(
            func.count(Order.id),
            func.max(Order.updated_at),
            func.min(Order.deadline),
        )
        # 同一聚合行顺带取回「本请求查看者上下文」标量：钱包三字段 + 保证金总开关
        # + 命中档位等待秒数。这些值原先分别由 claims_view（钱包）与 accept window
        # （钱包/开关/档位）多次串行往返取，现在合并进本聚合一次带回，整条列表链路
        # 不再重复查同一张钱包/档位表。管理员视图不需要该上下文，故跳过。
        viewer_needs_ctx = user is not None and user.role != UserRole.ADMIN
        if viewer_needs_ctx:
            wallet_id_sq = (
                select(Wallet.id).where(Wallet.user_id == user.id).scalar_subquery()
            )
            wallet_available_sq = (
                select(func.coalesce(Wallet.available_balance, 0))
                .where(Wallet.user_id == user.id)
                .scalar_subquery()
            )
            wallet_deposit_sq = (
                select(func.coalesce(Wallet.deposit_balance, 0))
                .where(Wallet.user_id == user.id)
                .scalar_subquery()
            )
            setting_enabled_sq = (
                select(DepositSetting.enabled)
                .where(DepositSetting.id == 1)
                .scalar_subquery()
            )
            # 档位解析与 deposit_service.resolve_tier 同口径：门槛 ≤ 余额的最高一档；
            # 都不满足时回退最低一档（enabled_only）。
            tier_wait_sq = func.coalesce(
                select(DepositTier.wait_seconds)
                .where(
                    DepositTier.enabled.is_(True),
                    DepositTier.threshold <= wallet_deposit_sq,
                )
                .order_by(DepositTier.threshold.desc())
                .limit(1)
                .scalar_subquery(),
                select(DepositTier.wait_seconds)
                .where(DepositTier.enabled.is_(True))
                .order_by(DepositTier.threshold.asc())
                .limit(1)
                .scalar_subquery(),
            )
            count_query = count_query.add_columns(
                wallet_id_sq.label("ctx_wallet_id"),
                wallet_available_sq.label("ctx_wallet_available"),
                wallet_deposit_sq.label("ctx_wallet_deposit"),
                setting_enabled_sq.label("ctx_deposit_enabled"),
                tier_wait_sq.label("ctx_tier_wait"),
            )
        # 挂起取消协商标记本就在本页订单范围内，直接作为相关子查询并入分页 SELECT，
        # 省掉后续 pending_cancel_order_ids 的一次独立往返（结果在请求内缓存复用）。
        pending_cancel_exists = exists(
            select(OrderCancelRequest.id).where(
                OrderCancelRequest.order_id == Order.id, self._cancel_view_scope(user),
                OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
            )
        )
        query = query.add_columns(pending_cancel_exists.label("cancel_pending"))
        # 售后中标记同样折进分页 SELECT：售后期间打手禁止提现，前端据此把
        # 「售后」按钮切为禁用态（与取消中标记同一手法，零额外往返）。
        after_sale_exists = exists(
            select(OrderAfterSale.id).where(
                OrderAfterSale.order_id == Order.id, self._after_sale_view_scope(user),
                OrderAfterSale.status == AfterSaleStatus.PENDING,
            )
        )
        query = query.add_columns(after_sale_exists.label("after_sale_pending"))

        # Apply user-based filtering
        if mine_published and user is not None:
            publisher_scope = Order.user_id == user.id
            query = query.where(publisher_scope)
            count_query = count_query.where(publisher_scope)
        elif public_hall and user is not None:
            # 公开大厅：只含可抢订单，所有角色（含管理员）一律如此。前端大厅
            # 会丢弃所有不可抢的条目，历史上把查看者自己的 COMPLETED 单混进来
            # 在 OLDEST 排序下会把第一页彻底填满（2026-11-22 线上事故）。
            hall_scope = build_public_hall_scope(user)
            query = query.where(hall_scope)
            count_query = count_query.where(hall_scope)
        elif user is not None:
            if user.role != UserRole.ADMIN:
                # Every non-admin account can act as a booster. The hall keeps
                # listing an order while it still has free claim slots
                # (PENDING or multi-claim LOCKED), and boosters always see the
                # orders they have claimed so LOCKED entries do not vanish
                # from "my orders".
                booster_scope = build_hall_visibility_scope(user)
                query = query.where(booster_scope)
                count_query = count_query.where(booster_scope)
            # Admins see all orders (no filter)

        # Apply game name filter
        filters = []
        if game_id is not None:
            filters.append(Order.game_id == game_id)
        if category is not None:
            filters.append(Order.game_id.in_(select(Game.id).where(Game.category == category)))
        if price_min is not None:
            filters.append(Order.price >= price_min)
        if price_max is not None:
            filters.append(Order.price <= price_max)
        if claim_mode == "single":
            filters.append(Order.max_claims == 1)
        elif claim_mode == "multi":
            filters.append(Order.max_claims > 1)
        if designated_only:
            filters.append(Order.designated_booster_id == user.id if user is not None else false())
        query = query.where(*filters)
        count_query = count_query.where(*filters)

        if game_name:
            pattern = f"%{escape_like(game_name)}%"
            query = query.where(Order.game_name.ilike(pattern))
            count_query = count_query.where(Order.game_name.ilike(pattern))

        # Apply status filter
        if cancel_pending_only:
            # 「申请取消中」：有待处理取消协商的订单（与订单状态正交，
            # 挂起期间订单本身仍处于 LOCKED/DELIVERED）。
            query = query.where(pending_cancel_exists)
            count_query = count_query.where(pending_cancel_exists)
        elif after_sale_only:
            # 「售后中」：存在进行中（PENDING）售后申请的订单（与订单状态正交，
            # 售后期间订单本身仍处于 COMPLETED）。复用上面已构造的 after_sale_exists。
            query = query.where(after_sale_exists)
            count_query = count_query.where(after_sale_exists)
        elif status_filter:
            if status_filter == OrderStatus.DISPUTED and user is not None and user.role == UserRole.ADMIN:
                disputed = or_(Order.status == OrderStatus.DISPUTED, exists(select(OrderClaim.id).where(
                    OrderClaim.order_id == Order.id, OrderClaim.dispute_pending.is_(True)
                )))
                query = query.where(disputed)
                count_query = count_query.where(disputed)
            elif mine_published and user is not None and status_filter == OrderStatus.DELIVERED:
                # 派单（我的发布）语义的「待确认」：名额制交付只把 claim 推到
                # DELIVERED（OrderStatus.DELIVERED 无人写入），所以命中条件是
                # 订单 LOCKED 且存在待审核交付的 claim；订单本身已是 DELIVERED
                # 的（管理员干预遗留）也命中。
                pending_review_claim_exists = exists(
                    select(OrderClaim.id).where(
                        OrderClaim.order_id == Order.id,
                        OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
                        OrderClaim.settlement_paused.is_(False),
                        OrderClaim.dispute_pending.is_(False),
                        OrderClaim.approved_at.is_(None),
                    )
                )
                delivered_scope = or_(
                    and_(Order.status == OrderStatus.LOCKED, pending_review_claim_exists),
                    Order.status == OrderStatus.DELIVERED,
                )
                query = query.where(delivered_scope)
                count_query = count_query.where(delivered_scope)
            elif mine_published and user is not None and status_filter == OrderStatus.LOCKED:
                # 派单语义的「进行中」：LOCKED 且不存在任何待审核交付的 claim。
                pending_review_claim_exists = exists(
                    select(OrderClaim.id).where(
                        OrderClaim.order_id == Order.id,
                        OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
                        OrderClaim.settlement_paused.is_(False),
                        OrderClaim.dispute_pending.is_(False),
                        OrderClaim.approved_at.is_(None),
                    )
                )
                locked_scope = and_(
                    Order.status == OrderStatus.LOCKED,
                    ~pending_review_claim_exists,
                )
                query = query.where(locked_scope)
                count_query = count_query.where(locked_scope)
            else:
                query = query.where(Order.status == status_filter)
                count_query = count_query.where(Order.status == status_filter)

        # Apply boss-contact fuzzy filter
        if boss_contact:
            pattern = f"%{escape_like(boss_contact)}%"
            query = query.where(Order.boss_contact.ilike(pattern))
            count_query = count_query.where(Order.boss_contact.ilike(pattern))

        # 综合搜索：空格分词后逐词 AND 匹配（订单号支持精确命中，含 "#36" 形式）。
        # 相关度排序：精确订单号 > 标题命中词数 > 其余字段（游戏/简介/需求内容），
        # 同分按发布时间倒序。每个词命中任一字段即视为命中该词。
        rank_clauses = None
        if q:
            tokens = q.strip().split()
            id_values = [int(t.lstrip("#")) for t in tokens if t.lstrip("#").isdigit()]
            id_values = list(dict.fromkeys(id_values))
            conditions = []
            title_score = None
            for token in tokens:
                tid = token.lstrip("#")
                pattern = f"%{escape_like(token)}%"
                cond = [
                    Order.title.ilike(pattern),
                    Order.intro.ilike(pattern),
                    Order.description.ilike(pattern),
                    Order.description_raw.ilike(pattern),
                    Order.description_ai.ilike(pattern),
                    Order.game_name.ilike(pattern),
                ]
                if tid.isdigit():
                    cond.append(Order.id == int(tid))
                conditions.append(or_(*cond))
                token_title = case((Order.title.ilike(pattern), 1), else_=0)
                title_score = token_title if title_score is None else title_score + token_title
            for c in conditions:
                query = query.where(c)
                count_query = count_query.where(c)
            rank_clauses = []
            if id_values:
                rank_clauses.append(case((Order.id.in_(id_values), 0), else_=1).asc())
            if title_score is not None:
                rank_clauses.append(title_score.desc())

        # Get total count and hall digest (one aggregate query)
        total_result = await self._db.execute(count_query)
        count_row = total_result.one()
        total = int(count_row[0] or 0)
        hall_max_updated_at = _ensure_utc(count_row[1])
        hall_earliest_deadline = _ensure_utc(count_row[2])
        if viewer_needs_ctx:
            # 本请求上下文缓存（挂在 session.info，同请求内其他方法复用）：
            # 钱包事实 + 保证金开关/档位等待秒数，避免重复往返。
            self._db.info["_gb_list_ctx"] = {
                "user_id": user.id,
                "wallet_id": (
                    int(count_row[3]) if count_row[3] is not None else None
                ),
                "available": _to_decimal(count_row[4]),
                "deposit": _to_decimal(count_row[5]),
                "deposit_enabled": bool(count_row[6]),
                "wait_seconds": int(count_row[7] or 0),
            }

        # Apply pagination and ordering (综合搜索时按相关度排序，否则按发布时间排序)
        offset = (page - 1) * page_size
        # 大厅公共列表可由管理员切换为 OLDEST（老单优先）；「我的派单」与后台
        # 派单管理走 apply_hall_sort=False，始终维持发布时间倒序。id 作为同秒
        # 时间戳的次级键，避免 MySQL 秒级精度下分页出现同一行跨页重复/漏页。
        if apply_hall_sort and await get_hall_sort_mode(self._db) == "OLDEST":
            time_clauses = (Order.created_at.asc(), Order.id.asc())
        else:
            time_clauses = (Order.created_at.desc(), Order.id.desc())
        if rank_clauses:
            query = query.order_by(*rank_clauses, *time_clauses)
        else:
            query = query.order_by(*time_clauses)
        query = query.offset(offset).limit(page_size)

        # Execute query
        result = await self._db.execute(query)
        rows = result.all()
        orders = [row[0] for row in rows]
        # 本页「申请取消中」订单集合缓存，供 pending_cancel_order_ids 复用
        # （键为本次请求的订单集合，集合不同则回退独立查询，保证不串请求）。
        self._db.info["_gb_pending_cancel"] = (
            (frozenset(order.id for order in orders), user.id if user and user.role != UserRole.ADMIN else None),
            {row[0].id for row in rows if row[1]},
        )
        self._db.info["_gb_pending_after_sale"] = (
            (frozenset(order.id for order in orders), user.id if user and user.role != UserRole.ADMIN else None),
            {row[0].id for row in rows if row[2]},
        )

        return orders, total, hall_max_updated_at, hall_earliest_deadline

    async def hall_digest(
        self, user: User
    ) -> tuple[int, datetime | None, datetime | None]:
        """大厅对账摘要：一条聚合查询取 (可抢订单数, 最近更新, 最近截止)。

        过滤条件复用 build_public_hall_scope，与 list_orders(public_hall=True)
        完全同口径（管理员同样只看可抢订单），保证客户端「摘要没变就不拉
        全量」的判断可靠。

        此前这里用的是 build_hall_visibility_scope（含自己的历史订单，
        管理员不加过滤），摘要计数远大于大厅实际能渲染的条目；2026-11-22
        起大厅只下发可抢订单，摘要必须同步收窄。
        """
        ttl = float(settings.HALL_DIGEST_CACHE_SECONDS)
        if ttl > 0:
            return await self._hall_digest_from_snapshot(user, ttl)
        query = select(
            func.count(Order.id),
            func.max(Order.updated_at),
            func.min(Order.deadline),
        )
        query = query.where(build_public_hall_scope(user))
        row = (await self._db.execute(query)).one()
        return int(row[0] or 0), _ensure_utc(row[1]), _ensure_utc(row[2])

    async def _load_open_hall_rows(self) -> list[tuple]:
        """全站「可抢订单」的最小列快照（与 build_public_hall_scope 去掉
        按人条件后的部分同口径）。"""
        now = datetime.now(timezone.utc)
        result = await self._db.execute(
            select(
                Order.updated_at,
                Order.deadline,
                Order.designated_booster_id,
                Order.product_id,
                purchased_level(ProductSku.required_level),
            )
            .outerjoin(ProductSku, ProductSku.id == Order.sku_id)
            .where(
                Order.status.in_((OrderStatus.PENDING, OrderStatus.LOCKED)),
                Order.claim_status == ClaimStatus.OPEN,
                Order.is_archived.is_(False),
                or_(Order.deadline.is_(None), Order.deadline > now),
                Order.claimed_count < Order.max_claims,
            )
        )
        return [
            (_ensure_utc(updated_at), _ensure_utc(deadline), designated, product_id, level)
            for updated_at, deadline, designated, product_id, level in result.all()
        ]

    async def _hall_digest_from_snapshot(
        self, user: User, ttl: float
    ) -> tuple[int, datetime | None, datetime | None]:
        """大厅摘要的共享快照实现：结果与 SQL 版本同口径。

        摘要是每个在线打手 10 秒一次的轮询心跳，原先每次都对订单表跑一条
        带关联子查询的聚合，查询量随在线人数线性增长。可抢订单集合对所有
        人相同，只有「指定给谁」「商品资格」因人而异：全站共享一份 2 秒快照，
        按人过滤在内存里完成，每人只多一条按主键前缀的小查询（已勾选商品）。
        """
        rows = await ttl_cache.get_or_compute(
            "hall_open_rows", self._load_open_hall_rows, ttl_seconds=ttl, shared=True
        )
        is_admin = user.role == UserRole.ADMIN
        selected_products: set[int] = set()
        if not is_admin and any(row[3] is not None for row in rows):
            selected_products = set(
                (
                    await self._db.execute(
                        select(BoosterProduct.product_id).where(
                            BoosterProduct.booster_id == user.id
                        )
                    )
                ).scalars().all()
            )
        is_ace = (user.booster_level or BoosterLevel.NORMAL.value) == BoosterLevel.ACE.value
        now = datetime.now(timezone.utc)
        count = 0
        max_updated: datetime | None = None
        min_deadline: datetime | None = None
        for updated_at, deadline, designated, product_id, required_level in rows:
            if deadline is not None and deadline <= now:
                continue
            if designated is not None and designated != user.id:
                continue
            if not is_admin and product_id is not None:
                if designated != user.id and product_id not in selected_products:
                    continue
                if not is_ace and required_level == BoosterLevel.ACE.value:
                    continue
            count += 1
            if updated_at is not None and (max_updated is None or updated_at > max_updated):
                max_updated = updated_at
            if deadline is not None and (min_deadline is None or deadline < min_deadline):
                min_deadline = deadline
        return count, max_updated, min_deadline

    async def hall_stats(self, user: User) -> dict[str, int]:
        """大厅顶部统计条的全量口径数字（老板 2026-10-19 反馈「数字不准」）。

        这里刻意**不复用列表页的数据**：大厅只显示可抢订单，列表一页 20 条，
        前端在当页数组上 filter 出来的数字必然与真实情况对不上（把待审核
        名额也算进「进行中」、翻页还会变）。

        **两把尺子，按身份分开算**——这是老板 2026-10-19 二次反馈的核心：

        - 管理员看的是**平台盘子**：全平台多少个待接单 / 在进行 / 待审核 /
          今日结算了多少。
        - 打手看的是**自己的活**：我手上还有几个没交、我交了几个在等确认、
          我今天结算了几单。绝不能把别人的名额算进「我的进行中」，
          更不能把别人结算的单算进「我的今日完成」——否则打手没干活也看到
          数字在涨（老板原话：「我一天啥也没干，今日完成也是有」）。

        早先的实现用 ``claim.order_id IN (可见订单)`` 统计名额，而可见订单
        里包含**所有可抢订单**，于是别人的名额被算进自己的数字；单打手的
        测试数据碰巧对得上，一多打手就串味。

        Returns:
            {"pending": 待接单, "active": 进行中, "pending_review": 待审核,
             "completed_today": 今日完成}

        性能约束（2026-10-20）：这是 ``GET /orders/hall-digest`` 的主体，而该
        接口是前端大厅的**轮询心跳**（默认 10s 一次，线上 4 万请求里占 23%，
        全站第一）。原先分 4 条查询：订单 count 1 条 + 名额 group by 1 条 +
        今日完成 1 条（后两条 EXPLAIN 都是 type=ALL 全表扫）。这里合并成
        **2 条**：订单一条，名额三条口径用一条条件聚合一次算完。跨表无法
        再合（orders 与 order_claims 是两张表，硬拼成 UNION/子查询反而更慢）。
        """
        now = datetime.now(timezone.utc)
        is_admin = user.role == UserRole.ADMIN

        # ── 第 1 条：待接单（还能抢的订单）────────────────────────────
        # PENDING 且仍有空位、未截止、未归档。这一项两边同义——都是「大厅里
        # 我现在能接多少单」，唯一区别是打手要按可见范围过滤（管理员本来就
        # 看得全）。
        pending_query = select(func.count(Order.id)).where(
            Order.status == OrderStatus.PENDING,
            Order.claim_status == ClaimStatus.OPEN,
            Order.is_archived.is_(False),
            or_(Order.deadline.is_(None), Order.deadline > now),
            Order.claimed_count < Order.max_claims,
        )
        if not is_admin:
            scope = build_hall_visibility_scope(user)
            if scope is not None:
                pending_query = pending_query.where(scope)
        pending_count = int((await self._db.execute(pending_query)).scalar() or 0)

        # ── 第 2 条：名额三条口径一次聚合 ──────────────────────────────
        # 名额维度：**一律以「我自己的名额」为准**（booster_id == 当前用户），
        # 管理员才是全平台。不做「可见订单内所有名额」——那会把别人的活
        # 算成自己的（老板原话：「我一天啥也没干，今日完成也是有」）。
        #
        # 今日完成按北京时间自然日的 [00:00, 次日00:00) 取结算时间；
        # 进行中/待审核仍以 settled_at IS NULL 的名额快照为准。
        day_start, day_end = product_day_bounds(datetime.now(timezone.utc))
        claim_query = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                OrderClaim.settled_at.is_(None),
                                OrderClaim.status == ClaimLifecycleStatus.CLAIMED,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                OrderClaim.settled_at.is_(None),
                                OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                OrderClaim.settled_at.is_not(None),
                                OrderClaim.settled_at >= day_start,
                                OrderClaim.settled_at < day_end,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        ).where(
            # 只扫「有意义的行」：未结算 ∪ 今日内结算的。已结算的历史行
            # （settled_at 为很早以前）与今日完成无关，用索引区间排除掉，
            # 避免全表扫。
            or_(
                OrderClaim.settled_at.is_(None),
                and_(
                    OrderClaim.settled_at >= day_start,
                    OrderClaim.settled_at < day_end,
                ),
            )
        )
        if not is_admin:
            claim_query = claim_query.where(OrderClaim.booster_id == user.id)
        active_count, review_count, completed_today = (
            await self._db.execute(claim_query)
        ).one()

        return {
            "pending": pending_count,
            "active": int(active_count or 0),
            "pending_review": int(review_count or 0),
            "completed_today": int(completed_today or 0),
        }

"""接单名额（claim）视图与统计。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from app.services.orders.common import *  # noqa: F401,F403
from app.services.order_access import retained_order_condition


class OrderClaimsMixin:
    """接单名额（claim）视图与统计。"""

    @staticmethod
    def _enum_value(value: Any) -> Any:
        """Return the raw value for enum-ish column data."""
        return value.value if hasattr(value, "value") else value

    @classmethod
    def _effective_claim_status(
        cls, claim_status: Any, order_status: Any
    ) -> Any:
        """Return the user-facing claim status after applying order state.

        Older cancellation code could close the parent order without closing
        its CLAIMED/DELIVERED claim rows.  Treat those rows as cancelled at the
        read boundary so old data cannot be shown as still in progress.
        SETTLED is intentionally preserved because that work has already been
        paid out.
        """
        claim_value = cls._enum_value(claim_status)
        order_value = cls._enum_value(order_status)
        if order_value == OrderStatus.CANCELLED.value and claim_value in {
            ClaimLifecycleStatus.CLAIMED.value,
            ClaimLifecycleStatus.DELIVERED.value,
        }:
            return ClaimLifecycleStatus.CANCELLED.value
        return claim_value

    def _serialize_claim(
        self,
        claim: OrderClaim,
        *,
        order_booster_id: int | None,
        order_status: OrderStatus | None = None,
        booster_nickname: str | None = None,
        booster_email: str | None = None,
        booster_deposit_balance: Decimal | None = None,
        booster_compensation_available: Decimal | None = None,
        order: Order | None = None,
    ) -> dict[str, Any]:
        """Serialize a claim into the public API contract shape.

        ``settlement_due_at`` 用 ``claim_effective_due`` 现算：ORDER_DELAY 名额
        库里不存 due（到期时间由订单时效现算），直接吐 None 会让前端没有倒计时、
        也看不到到账日期（老板 2026-10-18 报的「还是没有」）。传入 ``order``
        即可让这条口径生效；没传时退回原始字段，保持既有调用方行为。
        """
        from app.services import deposit_service

        effective_due = (
            deposit_service.claim_effective_due(claim, order)
            if order is not None
            else claim.settlement_due_at
        )
        # 展示用小时数：ORDER_DELAY 时按订单时效（留空则默认 3 天）给出，
        # 前端用它渲染「3天」这类文案；快照名额沿用库里的快照小时数，
        # 已结算/已取消名额不回报失效时长。
        effective_hours = (
            deposit_service.claim_effective_settle_hours(claim, order)
            if order is not None
            else claim.settle_hours_snapshot
        )
        return {
            "id": claim.id,
            "order_id": claim.order_id,
            "booster_id": claim.booster_id,
            "booster_nickname": booster_nickname,
            "booster_email": booster_email,
            "status": self._effective_claim_status(claim.status, order_status),
            "delivery_note": claim.delivery_note,
            "delivery_attachments": claim.delivery_attachments or None,
            "delivery_rejection_reason": claim.delivery_rejection_reason,
            "delivery_rejected_at": claim.delivery_rejected_at,
            "created_at": claim.created_at,
            "delivered_at": claim.delivered_at,
            "approved_at": claim.approved_at,
            "approved_payout_amount": claim.approved_payout_amount,
            "approved_deduction": claim.approved_deduction,
            "approved_note": claim.approved_note,
            "settlement_mode_snapshot": claim.settlement_mode_snapshot,
            "settle_hours_snapshot": effective_hours,
            "settlement_due_at": effective_due,
            "settled_at": claim.settled_at,
            "is_first": order_booster_id == claim.booster_id,
            "booster_deposit_balance": booster_deposit_balance,
            "booster_compensation_available": booster_compensation_available,
            "settlement_paused": bool(claim.settlement_paused),
            "dispute_pending": bool(claim.dispute_pending),
            "dispute_reason": claim.dispute_reason,
            "dispute_resolution": claim.dispute_resolution,
        }

    async def _claim_view_with_user(
        self, claim: OrderClaim, order: Order
    ) -> dict[str, Any]:
        """Claim contract dict enriched with the booster's nickname/email."""
        user_result = await self._db.execute(
            select(User.username, User.email).where(User.id == claim.booster_id)
        )
        row = user_result.one_or_none()
        username = row.username if row is not None else None
        email = row.email if row is not None else None
        wallet_result = await self._db.execute(
            select(Wallet.deposit_balance).where(Wallet.user_id == claim.booster_id)
        )
        deposit_balance = wallet_result.scalar_one_or_none()
        return self._serialize_claim(
            claim,
            order_booster_id=order.booster_id,
            order_status=order.status,
            booster_nickname=username,
            booster_email=email,
            booster_deposit_balance=(
                _to_decimal(deposit_balance) if deposit_balance is not None else _ZERO
            ),
            order=order,
        )

    async def get_order_claim_view(
        self, order: Order, booster: User
    ) -> dict[str, Any] | None:
        """The booster's claim contract dict on this order, or None."""
        result = await self._db.execute(
            select(OrderClaim)
            .where(OrderClaim.order_id == order.id, OrderClaim.booster_id == booster.id)
        )
        claim = result.scalar_one_or_none()
        if claim is None:
            return None
        wallet_result = await self._db.execute(
            select(Wallet).where(Wallet.user_id == booster.id)
        )
        wallet = wallet_result.scalar_one_or_none()
        deposit_balance = wallet.deposit_balance if wallet is not None else None
        # 打手「申请取消」弹窗要按可扣款项上限填赔偿金额：冻结赔付+可用余额
        # +保证金，与报名名单（list_order_claims）同一口径。
        if wallet is None:
            compensation_available: Decimal | None = _ZERO
        else:
            compensation_available = await self._cancel_compensation_collectible(
                get_wallet_service(self._db),
                wallet,
                order_id=order.id,
                booster_id=booster.id,
            )
        return self._serialize_claim(
            claim,
            order_booster_id=order.booster_id,
            order_status=order.status,
            booster_nickname=booster.username,
            booster_email=booster.email,
            booster_deposit_balance=(
                _to_decimal(deposit_balance) if deposit_balance is not None else _ZERO
            ),
            booster_compensation_available=compensation_available,
            order=order,
        )

    async def claims_view_for_booster(
        self, orders: list[Order], booster: User
    ) -> dict[int, dict[str, Any]]:
        """Map order_id -> the booster's claim contract dict (batched)."""
        order_ids = [order.id for order in orders]
        if not order_ids:
            return {}
        result = await self._db.execute(
            select(OrderClaim).where(
                OrderClaim.booster_id == booster.id,
                OrderClaim.order_id.in_(order_ids),
            )
        )
        claims = {claim.order_id: claim for claim in result.scalars().all()}
        # 钱包事实与可扣款项：钱包由 list_orders 的聚合顺带取回（同请求缓存），
        # 可扣款项按订单批量聚合为一条流水查询，避免重复查钱包与每单一查。
        wallet_id, deposit_amount, compensation_by_order = (
            await self._booster_wallet_facts(booster, order_ids)
        )
        views: dict[int, dict[str, Any]] = {}
        for order in orders:
            claim = claims.get(order.id)
            if claim is None:
                continue
            views[order.id] = self._serialize_claim(
                claim,
                order_booster_id=order.booster_id,
                order_status=order.status,
                booster_nickname=booster.username,
                booster_email=booster.email,
                booster_deposit_balance=deposit_amount,
                booster_compensation_available=compensation_by_order.get(
                    order.id, _ZERO
                ),
                order=order,
            )
        return views

    async def _booster_wallet_facts(
        self, booster: User, order_ids: list[int]
    ) -> tuple[int | None, Decimal, dict[int, Decimal]]:
        """返回 (wallet_id, 保证金余额, 按订单的可扣款项合计)。

        优先复用 list_orders 聚合顺带取回的请求内钱包上下文（避免重复往返）；
        缺上下文（详情等其它调用路径）时回退一条「只选列」的钱包查询——
        只取三个标量列，不加载 Wallet 实体，从而不触发 Wallet.transactions 的
        selectin 额外往返。
        """
        ctx = self._db.info.get("_gb_list_ctx")
        if ctx is not None and ctx.get("user_id") == booster.id:
            wallet_id = ctx.get("wallet_id")
            available = _to_decimal(ctx.get("available"))
            deposit = _to_decimal(ctx.get("deposit"))
        else:
            row = (
                await self._db.execute(
                    select(
                        Wallet.id,
                        Wallet.available_balance,
                        Wallet.deposit_balance,
                    ).where(Wallet.user_id == booster.id)
                )
            ).one_or_none()
            if row is None:
                return None, _ZERO, {}
            wallet_id = int(row[0])
            available = _to_decimal(row[1])
            deposit = _to_decimal(row[2])
        if wallet_id is None:
            # 无钱包行：与旧逻辑一致（Deposit 余额按 0 下发，可扣款为空）。
            return None, _ZERO, {}
        compensation = await self._cancel_compensation_collectible_batch_values(
            wallet_id=wallet_id,
            available_balance=available,
            deposit_balance=deposit,
            booster_id=booster.id,
            order_ids=order_ids,
        )
        return wallet_id, deposit, compensation


    async def claim_status_counts(
        self, order_ids: list[int]
    ) -> dict[int, dict[str, int]]:
        """Map order IDs to raw lifecycle counts and derived review counts.

        ``DELIVERED`` remains the raw lifecycle total. ``PENDING_REVIEW`` is a
        separate derived count and excludes DELIVERED claims already approved
        for AFTER_APPROVAL settlement (those remain DELIVERED until payout).
        """
        if not order_ids:
            return {}
        result = await self._db.execute(
            select(OrderClaim.order_id, OrderClaim.status, func.count(OrderClaim.id))
            .join(Order, OrderClaim.order_id == Order.id)
            .where(
                OrderClaim.order_id.in_(order_ids),
                or_(
                    Order.status != OrderStatus.CANCELLED,
                    OrderClaim.status.in_(
                        (
                            ClaimLifecycleStatus.SETTLED,
                            ClaimLifecycleStatus.CANCELLED,
                        )
                    ),
                ),
            )
            .group_by(OrderClaim.order_id, OrderClaim.status)
        )
        counts: dict[int, dict[str, int]] = {}
        for order_id, status_value, count in result.all():
            counts.setdefault(order_id, {})[self._enum_value(status_value)] = int(
                count or 0
            )

        # Keep the derived key stable even when no claim is pending review.
        for order_id in order_ids:
            counts.setdefault(order_id, {})["PENDING_REVIEW"] = 0

        pending_result = await self._db.execute(
            select(OrderClaim.order_id, func.count(OrderClaim.id))
            .where(
                OrderClaim.order_id.in_(order_ids),
                Order.status != OrderStatus.CANCELLED,
                OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
                OrderClaim.approved_at.is_(None),
                OrderClaim.settlement_paused.is_(False),
                OrderClaim.dispute_pending.is_(False),
            )
            .join(Order, OrderClaim.order_id == Order.id)
            .group_by(OrderClaim.order_id)
        )
        for order_id, count in pending_result.all():
            counts.setdefault(order_id, {})["PENDING_REVIEW"] = int(count or 0)
        return counts

    async def list_order_claims(self, order_id: int) -> list[dict[str, Any]]:
        """
        List the booster claim (报名) records of an order, oldest first.

        Args:
            order_id: Order ID whose claim list should be returned.

        Returns:
            List of claim dicts enriched with the booster's username/email,
            the per-claim lifecycle fields and an ``is_first`` flag marking
            the claim whose booster matches the order's current booster
            (i.e. the first successful grab).

        Raises:
            HTTPException: 404 if the order does not exist.
        """
        order_result = await self._db.execute(
            select(Order).where(Order.id == order_id)
        )
        order = order_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )
        order_booster_id = order.booster_id

        booster_ids = await self._db.execute(
            select(OrderClaim.booster_id).where(OrderClaim.order_id == order_id)
        )
        from app.services import deposit_service

        for booster_id in set(booster_ids.scalars().all()):
            await deposit_service.refresh_unsettled_claim_settlements(
                self._db,
                booster_id,
            )

        rows = await self._db.execute(
            select(OrderClaim, User.username, User.email)
            .join(User, OrderClaim.booster_id == User.id)
            .where(OrderClaim.order_id == order_id)
            .order_by(OrderClaim.created_at.asc(), OrderClaim.id.asc())
        )
        claim_rows = rows.all()
        # 报名打手的钱包：一条 IN 查询批量取（禁止 N+1），供发单员在
        # 「申请取消」弹窗里计算可扣款上限与保证金总额。
        wallet_by_booster: dict[int, Wallet] = {}
        booster_ids = sorted({claim.booster_id for claim, _username, _email in claim_rows})
        if booster_ids:
            wallet_rows = await self._db.execute(
                select(Wallet).where(Wallet.user_id.in_(booster_ids))
            )
            wallet_by_booster = {wallet.user_id: wallet for wallet in wallet_rows.scalars().all()}
        pending_claim_ids: set[int] = set()
        if claim_rows:
            pending_result = await self._db.execute(
                select(OrderCancelRequest.claim_id)
                .where(
                    OrderCancelRequest.order_id == order_id,
                    OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
                )
                .distinct()
            )
            pending_claim_ids = {row[0] for row in pending_result.all()}
        # 可扣款项上限（冻结赔付+可用余额+保证金）：整单名额一次流水聚合，
        # 取代旧版每名额一次 _cancel_compensation_collectible 的 N+1
        #（与「我的报名」list_my_claims 的批量版模式一致）。
        compensation_by_booster = (
            await self._cancel_compensation_collectible_batch_for_order(
                wallet_by_booster=wallet_by_booster,
                order_id=order.id,
                booster_ids=[bid for bid in booster_ids if bid in wallet_by_booster],
            )
            if booster_ids
            else {}
        )
        claims: list[dict[str, Any]] = []
        for claim, username, email in claim_rows:
            item = self._serialize_claim(
                claim,
                order_booster_id=order_booster_id,
                order_status=order.status,
                booster_nickname=username,
                booster_email=email,
                order=order,
            )
            wallet = wallet_by_booster.get(claim.booster_id)
            item["cancel_pending"] = claim.id in pending_claim_ids
            item["booster_deposit_balance"] = (
                _to_decimal(wallet.deposit_balance) if wallet is not None else _ZERO
            )
            # 可扣款项上限（冻结赔付+可用余额+保证金）：取消协商的实际可扣范围，
            # 无押金打手也能靠冻结赔付/余额参与赔偿（老板 2026-10-07）。
            if wallet is None:
                item["booster_compensation_available"] = _ZERO
            else:
                item["booster_compensation_available"] = compensation_by_booster.get(
                    claim.booster_id, _ZERO
                )
            claims.append(item)
        return claims

    async def list_my_claims(
        self,
        booster_id: int,
        status_filter: ClaimLifecycleStatus | None = None,
        page: int = 1,
        page_size: int = 20,
        q: str | None = None,
        boss_contact: str | None = None,
        cancel_pending_only: bool = False,
        after_sale_only: bool = False,
        disputed_only: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        """
        Paginated claims of one booster (我的报名), newest first.

        Each item is the claim contract dict plus an ``order`` summary.
        Search accepts the parent order ID as the canonical identifier and the
        claim record ID as a compatibility alias, so both sides can locate the
        same order from either number shown in older UI versions.

        ``cancel_pending_only`` restricts the page to claims with a pending
        cancellation negotiation; every item also carries a ``cancel_pending``
        flag so the 我的接单 cards can show 「申请取消中」 instead of 进行中.

        ``after_sale_only`` restricts the page to claims whose order has a
        pending after-sale request **for this very booster**；带 booster_id
        匹配是刻意的：只有真正被冻结提现的那个打手才在「售后中」里看到该单，
        与 has_pending_after_sale_for_booster 及卡片现有标签同口径。
        """
        from app.services import deposit_service

        await deposit_service.refresh_unsettled_claim_settlements(
            self._db,
            booster_id,
        )
        conditions = [OrderClaim.booster_id == booster_id]
        if disputed_only:
            conditions.append(or_(Order.status == OrderStatus.DISPUTED, OrderClaim.dispute_pending.is_(True)))
        if cancel_pending_only:
            conditions.append(
                exists(
                    select(OrderCancelRequest.id).where(
                        OrderCancelRequest.claim_id == OrderClaim.id,
                        OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
                    )
                )
            )
        elif after_sale_only:
            conditions.append(
                exists(
                    select(OrderAfterSale.id).where(
                        OrderAfterSale.order_id == OrderClaim.order_id,
                        OrderAfterSale.booster_id == OrderClaim.booster_id,
                        OrderAfterSale.status == AfterSaleStatus.PENDING,
                    )
                )
            )
        elif status_filter is not None:
            if status_filter in (
                ClaimLifecycleStatus.CLAIMED,
                ClaimLifecycleStatus.DELIVERED,
            ):
                conditions.extend(
                    (
                        Order.status != OrderStatus.CANCELLED,
                        OrderClaim.status == status_filter,
                    )
                )
            elif status_filter == ClaimLifecycleStatus.CANCELLED:
                conditions.append(
                    or_(
                        OrderClaim.status == ClaimLifecycleStatus.CANCELLED,
                        and_(
                            Order.status == OrderStatus.CANCELLED,
                            OrderClaim.status.in_(
                                (
                                    ClaimLifecycleStatus.CLAIMED,
                                    ClaimLifecycleStatus.DELIVERED,
                                )
                            ),
                        ),
                    )
                )
            else:
                conditions.append(OrderClaim.status == status_filter)

        if q and q.strip():
            for token in q.strip().split():
                normalized = token.lstrip("#")
                pattern = f"%{escape_like(token)}%"
                token_conditions = [
                    Order.title.ilike(pattern),
                    Order.intro.ilike(pattern),
                    Order.description.ilike(pattern),
                    Order.description_raw.ilike(pattern),
                    Order.description_ai.ilike(pattern),
                    Order.game_name.ilike(pattern),
                    Order.service_type.ilike(pattern),
                    Order.server.ilike(pattern),
                    cast(Order.ai_tags, Text).ilike(pattern),
                ]
                if normalized.isdigit():
                    number = int(normalized)
                    token_conditions.extend(
                        [Order.id == number, OrderClaim.id == number]
                    )
                conditions.append(or_(*token_conditions))

        if boss_contact and boss_contact.strip():
            conditions.append(retained_order_condition(booster_id))
            conditions.append(
                Order.boss_contact.ilike(f"%{escape_like(boss_contact.strip())}%")
            )

        total_result = await self._db.execute(
            select(func.count(OrderClaim.id))
            .join(Order, OrderClaim.order_id == Order.id)
            .where(*conditions)
        )
        total = int(total_result.scalar() or 0)

        result = await self._db.execute(
            select(OrderClaim, Order)
            .join(Order, OrderClaim.order_id == Order.id)
            .where(*conditions)
            .order_by(OrderClaim.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        claim_rows = result.all()
        order_ids = [order.id for _claim, order in claim_rows]
        visible_order_ids = set((await self._db.scalars(select(Order.id).where(
            Order.id.in_(order_ids), retained_order_condition(booster_id),
        ))).all()) if order_ids else set()

        # 打手「申请取消」弹窗要按可扣款项上限填赔偿金额：冻结赔付+可用余额
        # +保证金。整页一次钱包查询 + 一条流水聚合（与报名名单同口径），
        # 不再出现「我的报名看不到可扣款项」。
        wallet_result = await self._db.execute(
            select(Wallet).where(Wallet.user_id == booster_id)
        )
        wallet = wallet_result.scalar_one_or_none()
        compensation_by_order: dict[int, Decimal] = {}
        if wallet is not None:
            compensation_by_order = (
                await self._cancel_compensation_collectible_batch(
                    wallet,
                    booster_id=booster_id,
                    order_ids=[order.id for _claim, order in claim_rows],
                )
            )

        items: list[dict[str, Any]] = []
        for claim, order in claim_rows:
            item = self._serialize_claim(
                claim,
                order_booster_id=order.booster_id,
                order_status=order.status,
                booster_compensation_available=compensation_by_order.get(
                    order.id, _ZERO
                ),
                order=order,
            )
            can_view_sensitive = order.id in visible_order_ids
            if not can_view_sensitive:
                item["delivery_attachments"] = None
            item["order"] = {
                "id": order.id,
                "title": order.title,
                "intro": order.intro,
                "description": order.description,
                "description_raw": order.description_raw,
                "description_ai": order.description_ai,
                "ai_tags": order.ai_tags,
                "game_name": order.game_name,
                "current_rank": order.current_rank,
                "target_rank": order.target_rank,
                "service_type": order.service_type,
                "server": order.server,
                "price": order.price,
                "price_min": order.price_min,
                "price_max": order.price_max,
                "attachments": order.attachments if can_view_sensitive else None,
                "status": self._enum_value(order.status),
                "claim_status": self._enum_value(order.claim_status),
                "claimed_count": order.claimed_count,
                "max_claims": order.max_claims,
                "deadline": order.deadline,
                "created_at": order.created_at,
                # 我的报名必然已接单：老板联系方式对本人可见
                "boss_contact": order.boss_contact if can_view_sensitive else None,
                "compensation_amount": order.compensation_amount,
                "payout_delay_days": order.payout_delay_days,
                "payout_delay_hours": order.payout_delay_hours,
            }
            items.append(item)

        # 一条 IN 查询给整页名额打上「取消协商挂起」标记（禁止 N+1）。
        pending_claim_ids: set[int] = set()
        if items:
            pending_result = await self._db.execute(
                select(OrderCancelRequest.claim_id)
                .where(
                    OrderCancelRequest.claim_id.in_([item["id"] for item in items]),
                    OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
                )
                .distinct()
            )
            pending_claim_ids = {row[0] for row in pending_result.all()}
        for item in items:
            item["cancel_pending"] = item["id"] in pending_claim_ids
        return items, total

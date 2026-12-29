"""接单：资格闸门（保证金/每日上限/等待期/黑名单）、抢单、管理员派单。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from app.services.fund_lock_service import lock_fund_order, lock_fund_order_users
from app.services.orders.common import *  # noqa: F401,F403
from app.services.work_availability_service import ensure_accepting_now


class OrderAcceptanceMixin:
    """接单：资格闸门（保证金/每日上限/等待期/黑名单）、抢单、管理员派单。"""

    async def accept_window_wait(self, viewer: User) -> tuple[bool, int]:
        """返回 (保证金模式是否开启, 查看者接单等待秒数)。

        优先复用 list_orders 聚合顺带取回的请求内上下文（省掉钱包/开关/档位
        三次往返）；缺上下文时（详情等其它路径）回退 deposit_service 原实现，
        行为与旧代码逐字段一致。
        """
        ctx = self._db.info.get("_gb_list_ctx")
        if ctx is not None and ctx.get("user_id") == viewer.id:
            return bool(ctx.get("deposit_enabled")), int(ctx.get("wait_seconds") or 0)
        # 延迟导入避免 service -> api 的循环依赖
        from app.services import deposit_service
        if not await deposit_service.is_deposit_enabled(self._db):
            return False, 0
        tier, _balance = await deposit_service.get_user_tier(self._db, viewer.id)
        return True, int(tier.wait_seconds or 0) if tier else 0

    async def _active_claim_count(self, booster_id: int) -> int:
        """Count quota-consuming claims for one booster.
        
        A claim consumes quota only when it is CLAIMED or DELIVERED AND not yet
        settled (settled_at IS NULL). Once settled_at is set, the claim no longer
        blocks new orders even if the lifecycle status update lags behind.
        """
        result = await self._db.execute(
            select(func.count(OrderClaim.id)).where(
                OrderClaim.booster_id == booster_id,
                OrderClaim.status.in_(
                    (ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)
                ),
                OrderClaim.settled_at.is_(None),
            )
        )
        return int(result.scalar() or 0)

    async def _global_quota_limit(self) -> int:
        """读取全局接单配额（内部模式所有用户统一上限）。"""
        from app.services import deposit_service
        
        setting = await deposit_service.get_or_create_deposit_setting(self._db)
        return int(setting.global_booster_quota)

    async def _snapshot_claim_settlement(
        self,
        claim: OrderClaim,
        order: Order,
        delivered_at: datetime,
    ) -> None:
        """Capture the initial settlement timing when a post-033 claim is delivered.

        NULL is reserved for claims created before migration 033.  New claims
        use ``SETTLEMENT_MODE_ORDER_DELAY`` when the order itself carries the
        payout terms (or when deposit rules cannot provide a duration), so the
        scheduler can distinguish an explicit order-delay marker from legacy
        data.

        老板 2026-10-18 拍板（后台档位为基准、留空才兜底订单时效）：
        - 档位 ``settle_hours`` 有值 → 按档位时间结算（含 0 小时 = 交付即结算）；
        - 档位留空（NULL）→ 兜底按订单 ``payout_delay_*``；
        - 两边都没有 → ORDER_DELAY + due=None（永不自动结算，既有语义）。
        具体优先级只在 ``deposit_service.plan_settlement_terms`` 一处定义。
        """
        from app.services import deposit_service

        setting = await deposit_service.get_or_create_deposit_setting(self._db)
        tier = None
        if setting.enabled:
            tier, _balance = await deposit_service.get_user_tier(
                self._db, claim.booster_id
            )

        plan = deposit_service.plan_settlement_terms(tier, order, setting)

        if plan.mode == SETTLEMENT_MODE_ORDER_DELAY:
            # ORDER_DELAY 语义 = 到期时间由订单时效现算（调度器 _order_delay_due），
            # 快照不落小时数、也不落 due（保持既有契约：客户端的展示倒计时由
            # 调度/查询路径按订单时效现算，避免订单被改后留下陈旧时间）。
            claim.settlement_mode_snapshot = SETTLEMENT_MODE_ORDER_DELAY
            claim.settle_hours_snapshot = None
            claim.settlement_due_at = None
            return

        claim.settlement_mode_snapshot = plan.mode
        claim.settle_hours_snapshot = plan.hours
        if plan.mode == SETTLEMENT_MODE_AFTER_DELIVERY:
            claim.settlement_due_at = delivered_at + timedelta(hours=plan.hours or 0)
        else:
            # AFTER_APPROVAL gets its due time only at review.
            claim.settlement_due_at = None

    async def _holds_after_approval(self, claim: OrderClaim) -> bool:
        """Whether this claim was snapped to AFTER_APPROVAL timing."""
        return (
            claim.approved_at is None
            and claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
            and claim.settle_hours_snapshot is not None
        )

    async def _resolve_compensation(self, requested: Decimal | None) -> Decimal | None:
        """订单炸单赔付金：老板未指定时，按保证金配置的默认值兜底。

        保证金模式关闭时不填充默认值，保持原有行为（未设置即不冻结）。
        """
        if requested is not None:
            return requested
        from app.services import deposit_service

        if not await deposit_service.is_deposit_enabled(self._db):
            return None
        setting = await deposit_service.get_or_create_deposit_setting(self._db)
        default = _to_decimal(getattr(setting, "default_compensation", None))
        return default if default > _ZERO else None

    async def _resolve_order_service_fee(
        self,
        enabled: bool | None,
        requested: Decimal | None,
    ) -> Decimal | None:
        """解析并烙盘新发布订单的有效服务费费率（百分数）。

        - 逐单设置总开关关闭：所有新订单一律按后台全局费率烙盘，客户端传来的
          逐单字段全部忽略（老板 2026-10-05 口径：不允许单独设置 = 全部沿用
          全局设置，而不是不收服务费）。任何身份的发布者一视同仁——全局
          设置是平台级营收规则，不是管理员个人设置（2026-10-11 修复：此前
          非管理员发布者一律返回 None，导致他们的订单从不收服务费）；
        - 总开关开启：显式关闭=本单不收；手填费率=逐单优先；开启/未填=全局。
        """
        from app.services import service_fee_service

        setting = await service_fee_service.get_or_create_service_fee_setting(self._db)
        global_rate = _to_decimal(setting.service_fee_rate)
        if not setting.individual_service_fee_enabled:
            # 不允许逐单设置 → 全部沿用全局（发布瞬间烙盘，保护已发布订单）
            return global_rate
        if enabled is False:
            return Decimal("0.00")
        if requested is not None:
            return requested
        # An enabled switch, or an older caller without fee fields, inherits global.
        return global_rate

    async def _resolve_order_service_fee_source(
        self,
        enabled: bool | None,
        requested: Decimal | None,
    ) -> str:
        """与 ``_resolve_order_service_fee`` 同口径地给出费率来源（GLOBAL/CUSTOM/OFF）。

        只有 GLOBAL 的订单在开启分成档位后按打手档位结算（见 commission_service）。
        """
        from app.services import commission_service, service_fee_service

        setting = await service_fee_service.get_or_create_service_fee_setting(self._db)
        if not setting.individual_service_fee_enabled:
            return commission_service.FEE_SOURCE_GLOBAL
        if enabled is False:
            return commission_service.FEE_SOURCE_OFF
        if requested is not None:
            return commission_service.FEE_SOURCE_CUSTOM
        return commission_service.FEE_SOURCE_GLOBAL

    async def _deposit_gate(
        self, booster_id: int, *, deposit_on: bool | None = None
    ) -> tuple[int, bool]:
        """返回打手的 (接单等待秒数, 是否免除炸单赔付金)。

        保证金模式未开启时返回 (0, False)，即完全不干预现有接单流程。

        ``deposit_on`` 允许调用方复用已经取到的开关值，避免在一次接单里
        对同一张单行表重复查询（该查询已在锁内，能省则省）。
        """
        from app.services import deposit_service

        if deposit_on is None:
            deposit_on = await deposit_service.is_deposit_enabled(self._db)
        if not deposit_on:
            return 0, False
        tier, _balance = await deposit_service.get_user_tier(self._db, booster_id)
        if tier is None:
            return 0, False
        return int(tier.wait_seconds or 0), bool(tier.exempt_compensation)

    async def _daily_accept_gate(
        self, booster_id: int, *, deposit_on: bool | None = None
    ) -> None:
        """每日接单量闸门（fail-fast，加在等待闸门之前）。

        口径：按北京时间每天 0:00 刷新；窗口内接单且订单未取消才计数，
        被取消的不计；达到当前档位上限后拒绝接单，detail 带四项权益信息
        （档位标签 / 等级 / 已接数 / 上限）供前端弹窗。

        保证金模式未开启时不施加任何限制，保持原有体验；管理端派单路径
        （assign_order）不走本闸门，与等待闸门口径一致。

        ``deposit_on`` 允许调用方复用已经取到的开关值，省掉一次单行查询
        （接单路径要连续过两道闸门，重复查询没有意义）。
        """
        from app.services import deposit_service

        if deposit_on is None:
            deposit_on = await deposit_service.is_deposit_enabled(self._db)
        if not deposit_on:
            return
        # 局部变量不能用 status：会遮蔽模块级 from fastapi import status，
        # 下面 raise 处的 status.HTTP_400_BAD_REQUEST 将取到本对象而 500。
        daily = await deposit_service.daily_accept_status(self._db, booster_id)
        if daily.limit is None or daily.accepted < daily.limit:
            return
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "daily_accept_limit",
                "message": (
                    f"今日接单量已达上限（{daily.accepted}/{daily.limit}），"
                    f"每日0点刷新后恢复"
                ),
                "benefit": daily.label,
                "level": daily.level,
                "current": daily.accepted,
                "limit": daily.limit,
            },
        )

    # 接单被拒的文案：预检与持锁复核共用，避免两条路径判定漂移。
    _CLAIM_STATUS_REJECTIONS = {
        ClaimStatus.PAUSED.value: "订单已暂停抢单",
        ClaimStatus.CLOSED.value: "订单已截止，不能接单",
        ClaimStatus.FULL.value: "订单接单人数已满",
    }

    @classmethod
    def _accept_blocked_reason(
        cls,
        *,
        is_archived: Any,
        claim_status: Any,
        order_status: Any,
        claimed_count: int,
        max_claims: int,
        deadline: datetime | None,
        order_user_id: int,
        booster_id: int,
        # 可选默认 None 保持旧调用方（既有单元测试）兼容；两条真实接单路径
        # 均显式传入订单上的指定人。
        designated_booster_id: int | None = None,
        now: datetime,
        is_blacklisted: bool = False,
    ) -> tuple[str, ClaimStatus | None] | None:
        """接单的前置拒绝原因（纯读判定，无任何副作用）；None = 允许接单。

        返回 ``(用户文案, 需要同步的 claim_status)``。第二项只在「时限已过」
        和「名额已满」两种情形下非空：这两种是订单自身的终态，命中时顺带把
        ``claim_status`` 落成 CLOSED/FULL，让后续请求能在预检阶段直接拒掉
        （原实现的行为）。其余分支不写任何状态。

        预检（不加锁）和持锁复核共用这一份判据，保证「先快速拒绝」绝不会
        放过任何持锁路径本该拒绝的请求，两条路径给用户的文案也完全一致。
        判定顺序与原实现保持一致（归档 → 抢单状态 → 订单状态 → 时限 →
        名额 → 自己发的单 → 发单人黑名单）。黑名单只在该单本来可接时才
        返回拒绝，避免已满/已关闭的订单额外暴露拉黑关系。
        """
        if is_archived:
            return "订单已归档，不能接单", None

        claim_value = cls._enum_value(claim_status)
        if claim_value != ClaimStatus.OPEN.value:
            return (
                cls._CLAIM_STATUS_REJECTIONS.get(claim_value, "订单当前不允许接单"),
                None,
            )

        order_value = cls._enum_value(order_status)
        if order_value not in (OrderStatus.PENDING.value, OrderStatus.LOCKED.value):
            return "订单当前状态不允许接单", None
        # LOCKED 只有在允许多人接单时还能继续报名。
        if order_value == OrderStatus.LOCKED.value and max_claims <= 1:
            return "订单已被其他代练接单", None

        if deadline is not None:
            # MySQL DATETIME 返回 naive 时间，须补 UTC 再与 aware now 比较
            deadline_utc = (
                deadline if deadline.tzinfo else deadline.replace(tzinfo=timezone.utc)
            )
            if deadline_utc <= now:
                return "订单已截止，不能接单", ClaimStatus.CLOSED

        if claimed_count >= max_claims:
            return "订单接单人数已满", ClaimStatus.FULL
        if order_user_id == booster_id:
            return "不能接取自己的订单", None
        # 指定派单：只有被指定的用户可以接；其他人一律 403。
        if (
            designated_booster_id is not None
            and designated_booster_id != booster_id
        ):
            return ACCEPT_DESIGNATED_OTHER_DETAIL, None
        if is_blacklisted:
            # 发单人已拉黑该用户：403（唯一走 403 的接单拒绝分支）
            return ACCEPT_BLOCKED_DETAIL, None
        return None

    @classmethod
    def _accept_rejection_status(cls, reason: str) -> int:
        """权限拒绝 403，名额冲突 409，其余业务校验 400。"""
        if reason in (ACCEPT_BLOCKED_DETAIL, ACCEPT_DESIGNATED_OTHER_DETAIL):
            return status.HTTP_403_FORBIDDEN
        if reason in ("订单接单人数已满", "订单已被其他代练接单"):
            return status.HTTP_409_CONFLICT
        return status.HTTP_400_BAD_REQUEST

    async def accept_order(
        self,
        order_id: int,
        booster: User,
    ) -> Order:
        from app.core import redis_client
        from app.services import claim_cache_service

        # Preserve the role and cached-full fast paths without any database I/O.
        if booster.role != UserRole.BOOSTER:
            return await self._accept_order_mysql(order_id, booster)
        if await claim_cache_service.is_full(order_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "订单接单人数已满")
        token = None
        if redis_client.get_redis() is not None:
            capacity = await self._db.scalar(select(Order.max_claims).where(Order.id == order_id))
            if capacity is not None:
                admitted, token = await claim_cache_service.acquire_admission(order_id, int(capacity))
                if not admitted:
                    raise HTTPException(status.HTTP_409_CONFLICT, "抢单人数较多，请稍后重试")
                claim_cache_service.track_admission(self._db, order_id, token)
        try:
            return await self._accept_order_mysql(order_id, booster)
        except BaseException:
            await claim_cache_service.release_admission(order_id, token)
            raise

    async def _accept_order_mysql(
        self,
        order_id: int,
        booster: User,
    ) -> Order:
        """
        Accept an order as a booster.

        Only BOOSTER accounts may accept orders (老板 USER 需先申请入驻).
        Admins manage orders via the dedicated /admin/orders/{id}/intervene
        endpoint.
        """
        if booster.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="管理员请通过管理端处理订单，不能作为打手接单",
            )
        if booster.role != UserRole.BOOSTER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=BOOSTER_ONLY_DETAIL,
            )

        # 延迟导入，避免 service -> service 的模块级循环依赖（同其它方法）。
        from app.services import deposit_service
        from app.services import claim_cache_service

        # Lock publisher/claimants/target in ID order before the quota gate.
        # Concurrent accepts without this lock can both pass the count check
        # and exceed the quota.
        await lock_fund_order_users(self._db, order_id, [booster.id])
        locked_booster_result = await self._db.execute(
            select(User).where(User.id == booster.id).with_for_update().execution_options(populate_existing=True)
        )
        locked_booster = locked_booster_result.scalar_one_or_none()
        if locked_booster is None or not locked_booster.is_active or locked_booster.role != UserRole.BOOSTER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="代练账号不可用",
            )
        await ensure_accepting_now(self._db, locked_booster, status_code=403, restricted_detail="您已被禁止接单")

        active_orders_count = await self._active_claim_count(booster.id)
        limit = await self._global_quota_limit()
        if limit <= active_orders_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"当前同时接单数已达上限（{active_orders_count}/{limit}），请先完成现有订单",
            )

        now = datetime.now(timezone.utc)

        # ── 无锁预检（不碰订单行锁）──────────────────────────────────────
        # 抢单是纯竞速场景：热门订单常有一秒内 8–14 个打手同时点「接手」，
        # 而其中只有一个能成功（线上实测 accept 失败率约 73%）。若把全部
        # 判定都放在订单行锁里，输家会排队等赢家走完整个事务，实测 p95 拖到
        # 5.5s、max 5.6s，用户体感就是「点接手会卡」。
        # 这里先用一次不加锁的读把「已经抢不到」的请求直接拒掉：输家几乎
        # 立刻拿到和原来一模一样的拒绝文案，行锁只留给真正的赢家。
        # 预检必须按列查询、不能返回 ORM 实例：一旦 Order 进了 identity map，
        # 后面 with_for_update() 的复核就可能直接复用这份旧快照，把「预检读到
        # 的是旧值」变成「持锁复核也读旧值」，权威判定就失效了。只取需要的
        # 标量列，既避开 identity map，也少传整行宽字段。
        preflight = (
            await self._db.execute(
                select(
                    Order.id,
                    Order.user_id,
                    Order.status,
                    Order.claim_status,
                    Order.claimed_count,
                    Order.max_claims,
                    Order.deadline,
                    Order.is_archived,
                    Order.designated_booster_id,
                    Order.created_at,
                    # 发单人黑名单判断折进同一条预检查询：不增加额外往返，
                    # 命中时在每日/保证金闸门之前快速失败。
                    exists(
                        select(PublisherBlacklist.id).where(
                            or_(
                                and_(
                                    PublisherBlacklist.publisher_id == Order.user_id,
                                    PublisherBlacklist.blocked_user_id == booster.id,
                                ),
                                and_(
                                    PublisherBlacklist.publisher_id == booster.id,
                                    PublisherBlacklist.blocked_user_id == Order.user_id,
                                ),
                            )
                        )
                    ).label("is_blacklisted"),
                ).where(Order.id == order_id)
            )
        ).one_or_none()
        if preflight is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )
        blocked = self._accept_blocked_reason(
            is_archived=preflight.is_archived,
            claim_status=preflight.claim_status,
            order_status=preflight.status,
            claimed_count=int(preflight.claimed_count or 0),
            max_claims=int(preflight.max_claims or 0),
            deadline=preflight.deadline,
            order_user_id=preflight.user_id,
            booster_id=booster.id,
            designated_booster_id=preflight.designated_booster_id,
            now=now,
            is_blacklisted=bool(preflight.is_blacklisted),
        )
        if blocked is not None:
            # 预检只读：不改 claim_status，写状态一律留给持锁路径。
            raise HTTPException(
                status_code=self._accept_rejection_status(blocked[0]),
                detail=blocked[0],
            )
        # 重复报名也是纯读判定，唯一约束 uq_order_claim_booster 仍是最终兜底。
        existing = await self._db.execute(
            select(OrderClaim.id).where(
                OrderClaim.order_id == order_id,
                OrderClaim.booster_id == booster.id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="您已报名过该订单，无需重复报名",
            )
        # 平台商品订单：与大厅可见范围同口径（勾选了该商品、等级满足规格）。
        product_eligible = await self._db.execute(
            select(Order.id).where(Order.id == order_id, _product_hall_scope(locked_booster))
        )
        if product_eligible.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="你未开通该商品的接单资格或等级不满足规格要求",
            )

        # 每日接单量闸门：达到当前档位上限（北京时间每日 0 点刷新）即拒绝，
        # fail-fast 放在等待闸门之前，避免达限用户还卡在等待期才被拒。
        # 两道闸门只读打手侧的档位/钱包/全局开关，与订单行锁无关，放在锁外
        # 执行可进一步缩短锁持有时间。
        deposit_on = await deposit_service.is_deposit_enabled(self._db)
        await self._daily_accept_gate(booster.id, deposit_on=deposit_on)

        # 保证金接单闸门：订单发布后需等待 N 秒（按打手保证金档位减免秒数）。
        # 保证金模式未开启时不施加任何等待，保持原有体验。
        wait_seconds, exempt_compensation = await self._deposit_gate(
            booster.id, deposit_on=deposit_on
        )
        if wait_seconds > 0:
            published_at = preflight.created_at
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
            opens_at = published_at + timedelta(seconds=wait_seconds)
            if now < opens_at:
                remaining = int(math.ceil((opens_at - now).total_seconds()))
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"该订单还需等待 {remaining} 秒才开放接单"
                        f"（当前保证金档位需等待 {wait_seconds} 秒）"
                    ),
                )

        # ── 持锁复核 + 写入 ────────────────────────────────────────────
        # 预检只是节流手段，不是权威判定：并发窗口内状态可能已被别人改掉，
        # 所以拿到行锁后必须用同一份判据再判一次。判据复用
        # _accept_blocked_reason，两条路径不可能给出不同结论。
        order = await lock_fund_order(self._db, order_id)

        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        # 持锁复核时再查一次黑名单（只有抢单赢家多一次唯一索引查询）：
        # 预检到持锁之间可能刚被发单人拉黑，必须用锁定读看最新提交。
        is_blacklisted = await is_user_blacklisted(
            self._db,
            order.user_id,
            booster.id,
            for_update=True,
        )
        blocked = self._accept_blocked_reason(
            is_archived=order.is_archived,
            claim_status=order.claim_status,
            order_status=order.status,
            claimed_count=int(order.claimed_count or 0),
            max_claims=int(order.max_claims or 0),
            deadline=order.deadline,
            order_user_id=order.user_id,
            booster_id=booster.id,
            designated_booster_id=order.designated_booster_id,
            now=now,
            is_blacklisted=is_blacklisted,
        )
        if blocked is not None:
            reason, sync_status = blocked
            # 时限已过 / 名额已满时顺带把 claim_status 落成终态（原行为），
            # 让后续请求在预检阶段就能直接拒掉；其余分支无需写库。
            if sync_status is not None and order.claim_status != sync_status:
                order.claim_status = sync_status
                await self._db.flush()
            raise HTTPException(
                status_code=self._accept_rejection_status(reason), detail=reason
            )

        self._db.add(OrderClaim(order_id=order.id, booster_id=booster.id))
        # 行锁串行化配额检查，唯一约束兜底并发重复报名转409
        order.claimed_count += 1
        if order.booster_id is None:
            order.booster_id = booster.id
        if order.status == OrderStatus.PENDING:
            order.status = OrderStatus.LOCKED
            order.locked_at = order.locked_at or now
        if order.claimed_count >= order.max_claims:
            order.claim_status = ClaimStatus.FULL

        # 炸单赔偿金：接单即从打手可用余额冻结（同一事务，行锁保护）。
        # 余额不足时 hold_deposit 抛 400，整个接单（含名额）一并回滚。
        # 保证金档位免除赔付金的打手不冻结，真炸单时改从保证金中扣除。
        compensation = _to_decimal(order.compensation_amount)
        if compensation > _ZERO and not exempt_compensation:
            wallet_service = get_wallet_service(self._db)
            booster_wallet = await wallet_service.get_or_create_wallet(booster.id)
            await wallet_service.hold_deposit(
                booster_wallet,
                amount=compensation,
                order_id=order.id,
                booster_id=booster.id,
            )

        try:
            await self._db.flush()
            await self._db.refresh(order)
        except IntegrityError:
            # Concurrency fallback for UniqueConstraint uq_order_claim_booster:
            # two requests can both pass the row lock + pre-check window, and
            # only one INSERT survives. Translate the violation into the same
            # 409 instead of an unhandled 500.
            await self._db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="您已报名过该订单，无需重复报名",
            )

        logger.info(f"Order {order_id} accepted by booster {booster.id}")

        await claim_cache_service.update_after_commit(
            self._db, order_id, full=order.claimed_count >= order.max_claims
        )

        return order

    async def assign_order(
        self,
        order_id: int,
        booster_id: int,
        admin: User,
    ) -> Order:
        """
        Admin assigns a PENDING order to a booster.

        Mirrors accept_order's safety rules: locks the booster row to
        serialize quota checks, locks the order row, and only assigns
        PENDING orders that have no booster yet.
        """
        if admin.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有管理员才能派单",
            )

        # Use the same participant order as tips and order funding operations.
        await lock_fund_order_users(self._db, order_id, [booster_id])
        locked_booster_result = await self._db.execute(
            select(User).where(User.id == booster_id).with_for_update().execution_options(populate_existing=True)
        )
        locked_booster = locked_booster_result.scalar_one_or_none()
        if locked_booster is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="目标用户不存在",
            )
        if locked_booster.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="管理员账号不能作为打手接单",
            )
        if locked_booster.role != UserRole.BOOSTER:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只能派给打手，老板账号需先升级为打手",
            )
        if not locked_booster.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="代练账号不可用",
            )
        await ensure_accepting_now(self._db, locked_booster, status_code=400, restricted_detail="该用户已被禁止接单")

        active_orders_count = await self._active_claim_count(locked_booster.id)
        limit = await self._global_quota_limit()
        if limit <= active_orders_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"当前同时接单数已达上限（{active_orders_count}/{limit}），请先完成现有订单",
            )

        order = await lock_fund_order(self._db, order_id)

        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        if order.product_id is not None:
            legacy_level = select(ProductSku.required_level).where(ProductSku.id == Order.sku_id).scalar_subquery()
            required = await self._db.scalar(select(purchased_level(legacy_level)).where(Order.id == order.id))
            if required == BoosterLevel.ACE.value and locked_booster.booster_level != BoosterLevel.ACE.value:
                raise HTTPException(400, "该订单需要王牌打手，请选择符合购买规格的打手")

        if order.status != OrderStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有待接单的订单才能派单",
            )

        if order.is_archived or order.claim_status != ClaimStatus.OPEN:
            raise HTTPException(409, "派单要求订单处于开放接单状态")

        if order.booster_id is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已被接取或已派单",
            )

        if order.user_id == locked_booster.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能派单给下单用户本人",
            )

        # Administrative assignment remains immediate, so the accept-window
        # wait is deliberately not enforced here. The same tier resolution is
        # still required to decide whether this booster needs a compensation
        # hold, matching accept_order's balance behavior.
        # 同理，每日接单量上限（_daily_accept_gate）也不在派单路径施加：
        # 派单是管理端人工干预，口径与等待闸门保持一致。
        _wait_seconds, exempt_compensation = await self._deposit_gate(
            locked_booster.id
        )

        order.booster_id = locked_booster.id
        # 指定派单被管理员改派时同步指定人：保持「指定人 = 实际归属人」，
        # 否则原指定人仍会在大厅看到一张已被别人接走的指定单。
        if order.designated_booster_id is not None:
            order.designated_booster_id = locked_booster.id
        order.status = OrderStatus.LOCKED
        order.locked_at = datetime.now(timezone.utc)

        # Dispatch must materialize a claim row too: claim-level delivery
        # requires the booster to own a CLAIMED record on the order.
        existing_claim = await self._db.execute(
            select(OrderClaim).where(
                OrderClaim.order_id == order.id,
                OrderClaim.booster_id == locked_booster.id,
            )
        )
        previous_claim = existing_claim.scalar_one_or_none()
        if previous_claim is None:
            self._db.add(OrderClaim(
                order_id=order.id, booster_id=locked_booster.id, status=ClaimLifecycleStatus.CLAIMED,
            ))
        else:
            if previous_claim.status != ClaimLifecycleStatus.CANCELLED:
                raise HTTPException(409, "该打手已有名额")
            posted = await self._db.scalar(select(WalletTransaction.id).where(
                WalletTransaction.order_id == order.id, WalletTransaction.booster_id == locked_booster.id,
            ).limit(1))
            if posted is not None:
                raise HTTPException(409, "该打手的历史名额已产生资金流水，请另建订单或指派其他打手")
            await self.reset_delivery_submission(previous_claim, order, "管理员重新派单")
            previous_claim.delivery_rejection_reason = None
            previous_claim.delivery_rejected_at = None
            previous_claim.settled_at = None
            previous_claim.settlement_paused = False
            previous_claim.created_at = order.locked_at
        order.claimed_count += 1
        if order.claimed_count >= order.max_claims:
            order.claim_status = ClaimStatus.FULL

        # Keep assignment, claim creation, and compensation hold in one
        # transaction. An insufficient balance raises and the request-level
        # rollback removes the assignment and claim together.
        compensation = _to_decimal(order.compensation_amount)
        if compensation > _ZERO and not exempt_compensation:
            wallet_service = get_wallet_service(self._db)
            booster_wallet = await wallet_service.get_or_create_wallet(
                locked_booster.id
            )
            await wallet_service.hold_deposit(
                booster_wallet,
                amount=compensation,
                order_id=order.id,
                booster_id=locked_booster.id,
            )

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(
            f"Order {order_id} assigned to booster {booster_id} by admin {admin.id}"
        )

        from app.services import claim_cache_service

        await claim_cache_service.update_after_commit(
            self._db, order_id, full=order.claimed_count >= order.max_claims
        )

        return order

"""取消、协商取消、争议。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from html import escape

from app.services.orders.common import *  # noqa: F401,F403


class OrderCancellationMixin:
    """取消、协商取消、争议。"""

    async def cancel_order(
        self,
        order_id: int,
        user: User,
    ) -> Order:
        """
        Cancel an order.

        Args:
            order_id: Order ID to cancel.
            user: User cancelling the order.

        Returns:
            Updated Order instance.

        Raises:
            HTTPException: If order cannot be cancelled.
        """
        result = await self._db.execute(
            select(Order)
            .options(
                selectinload(Order.user),
                selectinload(Order.booster),
            )
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        # Only pending orders can be cancelled by users
        if order.status not in (OrderStatus.PENDING, OrderStatus.LOCKED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单状态不允许取消",
            )

        # Access control
        if user.role != UserRole.ADMIN:
            if order.user_id != user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="只有订单创建者才能取消订单",
                )
            if order.status == OrderStatus.LOCKED:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="订单已被接取，请联系客服处理",
                )

        return await self._cancel_order_locked(order, reason="订单取消，托管解冻")

    async def cancel_order_by_admin(
        self,
        order_id: int,
        reason: str | None = None,
    ) -> Order:
        """Cancel an order through the admin intervention workflow.

        Intervention cancellation is allowed regardless of the current order
        status, but uses the same claim and wallet cleanup as normal
        cancellation. The cleanup is deliberately idempotent so retrying an
        intervention cannot release a hold or escrow balance twice.
        """
        result = await self._db.execute(
            select(Order)
            .options(
                selectinload(Order.user),
                selectinload(Order.booster),
            )
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        if reason and order.status != OrderStatus.CANCELLED:
            order.notes = f"[ADMIN] {escape(reason)}" + (
                f"\n{order.notes}" if order.notes else ""
            )
        return await self._cancel_order_locked(order, reason="订单取消，托管解冻")

    async def _has_pending_cancel_request(
        self, *, order_id: int, claim_id: int | None = None
    ) -> bool:
        query = select(OrderCancelRequest.id).where(
            OrderCancelRequest.order_id == order_id,
            OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
        )
        if claim_id is not None:
            query = query.where(OrderCancelRequest.claim_id == claim_id)
        result = await self._db.execute(query.limit(1))
        return result.scalar_one_or_none() is not None

    async def _cancel_compensation_collectible(
        self,
        wallet_service,
        wallet: Wallet,
        *,
        order_id: int,
        booster_id: int,
    ) -> Decimal:
        """取消协商里该打手可扣出的款项合计（发起提议与同意裁决共用）。

        顺序（老板 2026-10-07 口径）：该名额仍在冻结的炸单赔偿金 →
        钱包可用余额 → 保证金。无押金打手的保证金为 0，但冻结赔付与
        可用余额照样可扣，不能再出现「没有保证金就无法参与取消赔偿」。
        """
        frozen_hold = await wallet_service.outstanding_compensation_hold(
            wallet, order_id=order_id, booster_id=booster_id
        )
        return (
            frozen_hold
            + _to_decimal(wallet.available_balance)
            + _to_decimal(wallet.deposit_balance)
        ).quantize(_ZERO)

    async def _cancel_compensation_collectible_batch(
        self,
        wallet: Wallet,
        *,
        booster_id: int,
        order_ids: list[int],
    ) -> dict[int, Decimal]:
        """批量版 _cancel_compensation_collectible：一条流水查询算多个订单。

        冻结赔付口径与 wallet_service._outstanding_compensation_hold 完全
        一致（DEPOSIT_HOLD/DEPOSIT_RELEASE/COMPENSATION_DEDUCT/
        CANCEL_COMPENSATION_DEDUCT 四个作用域流水按订单聚合），只是把
        per-order 查询合并为 group by order_id，供「我的报名」等列表路径
        避免 N+1。没有流水的订单返回 0 + 可用余额 + 保证金。
        """
        return await self._cancel_compensation_collectible_batch_values(
            wallet_id=wallet.id,
            available_balance=_to_decimal(wallet.available_balance),
            deposit_balance=_to_decimal(wallet.deposit_balance),
            booster_id=booster_id,
            order_ids=order_ids,
        )

    async def _cancel_compensation_collectible_batch_values(
        self,
        *,
        wallet_id: int,
        available_balance: Decimal,
        deposit_balance: Decimal,
        booster_id: int,
        order_ids: list[int],
    ) -> dict[int, Decimal]:
        """批量可扣款项（标量入参版）：复用同一条 group by order_id 聚合。

        与 ``_cancel_compensation_collectible_batch`` 同口径，但钱包只以
        (id, 可用余额, 保证金) 标量传入，不加载 Wallet 实体，避免触发
        Wallet.transactions 的 selectin 额外往返。
        """
        if not order_ids:
            return {}
        result = await self._db.execute(
            select(
                WalletTransaction.order_id,
                WalletTransaction.type,
                func.coalesce(func.sum(WalletTransaction.amount), 0),
            )
            .where(
                WalletTransaction.wallet_id == wallet_id,
                WalletTransaction.booster_id == booster_id,
                WalletTransaction.order_id.in_(order_ids),
                WalletTransaction.type.in_(
                    (
                        WalletTransactionType.DEPOSIT_HOLD,
                        WalletTransactionType.DEPOSIT_RELEASE,
                        WalletTransactionType.COMPENSATION_DEDUCT,
                        # 取消协商的赔偿扣除同样消耗该名额的冻结赔付。
                        WalletTransactionType.CANCEL_COMPENSATION_DEDUCT,
                    )
                ),
            )
            .group_by(WalletTransaction.order_id, WalletTransaction.type)
        )
        holds: dict[int, Decimal] = {}
        deductions: dict[int, Decimal] = {}
        for order_id, tx_type, total in result.all():
            if order_id is None:
                continue
            total = _to_decimal(total)
            if tx_type == WalletTransactionType.DEPOSIT_HOLD:
                holds[order_id] = holds.get(order_id, _ZERO) + max(-total, _ZERO)
            elif tx_type == WalletTransactionType.DEPOSIT_RELEASE:
                holds[order_id] = holds.get(order_id, _ZERO) - max(total, _ZERO)
            else:
                deductions[order_id] = (
                    deductions.get(order_id, _ZERO) + max(-total, _ZERO)
                )
        base = _to_decimal(available_balance) + _to_decimal(deposit_balance)
        return {
            order_id: (
                max(
                    holds.get(order_id, _ZERO) - deductions.get(order_id, _ZERO),
                    _ZERO,
                )
                + base
            ).quantize(_ZERO)
            for order_id in order_ids
        }

    async def _cancel_compensation_collectible_batch_for_order(
        self,
        *,
        wallet_by_booster: dict[int, Wallet],
        order_id: int,
        booster_ids: list[int],
    ) -> dict[int, Decimal]:
        """报名名单批量版：一条流水查询算「同一订单、多个打手」的可扣款项。

        口径与 ``_cancel_compensation_collectible`` 相同（同一冻结赔付流水
        按 (booster, order) 聚合），取代 list_order_claims 里每名额一次
        查询的 N+1，与「我的报名」的批量版互为对称。
        """
        if not booster_ids:
            return {}
        wallet_ids = [
            wallet_by_booster[bid].id for bid in booster_ids if bid in wallet_by_booster
        ]
        if not wallet_ids:
            return {}
        result = await self._db.execute(
            select(
                WalletTransaction.booster_id,
                WalletTransaction.type,
                func.coalesce(func.sum(WalletTransaction.amount), 0),
            )
            .where(
                WalletTransaction.wallet_id.in_(wallet_ids),
                WalletTransaction.booster_id.in_(booster_ids),
                WalletTransaction.order_id == order_id,
                WalletTransaction.type.in_(
                    (
                        WalletTransactionType.DEPOSIT_HOLD,
                        WalletTransactionType.DEPOSIT_RELEASE,
                        WalletTransactionType.COMPENSATION_DEDUCT,
                        WalletTransactionType.CANCEL_COMPENSATION_DEDUCT,
                    )
                ),
            )
            .group_by(WalletTransaction.booster_id, WalletTransaction.type)
        )
        holds: dict[int, Decimal] = {}
        deductions: dict[int, Decimal] = {}
        for booster_id, tx_type, total in result.all():
            if booster_id is None:
                continue
            total = _to_decimal(total)
            if tx_type == WalletTransactionType.DEPOSIT_HOLD:
                holds[booster_id] = holds.get(booster_id, _ZERO) + max(-total, _ZERO)
            elif tx_type == WalletTransactionType.DEPOSIT_RELEASE:
                holds[booster_id] = holds.get(booster_id, _ZERO) - max(total, _ZERO)
            else:
                deductions[booster_id] = (
                    deductions.get(booster_id, _ZERO) + max(-total, _ZERO)
                )
        result_map: dict[int, Decimal] = {}
        for booster_id in booster_ids:
            wallet = wallet_by_booster.get(booster_id)
            if wallet is None:
                result_map[booster_id] = _ZERO
                continue
            base = _to_decimal(wallet.available_balance) + _to_decimal(
                wallet.deposit_balance
            )
            result_map[booster_id] = (
                max(
                    holds.get(booster_id, _ZERO) - deductions.get(booster_id, _ZERO),
                    _ZERO,
                )
                + base
            ).quantize(_ZERO)
        return result_map


    @staticmethod
    def _cancel_view_scope(viewer: User | None):
        if viewer is None or viewer.role == UserRole.ADMIN:
            return true()
        return or_(Order.user_id == viewer.id, OrderCancelRequest.requester_id == viewer.id,
                   OrderCancelRequest.recipient_id == viewer.id)

    @staticmethod
    def _after_sale_view_scope(viewer: User | None):
        if viewer is None or viewer.role == UserRole.ADMIN:
            return true()
        return or_(Order.user_id == viewer.id, OrderAfterSale.booster_id == viewer.id)

    async def pending_cancel_order_ids(self, order_ids: list[int], viewer: User | None = None) -> set[int]:
        """返回这批订单中仍存在待处理取消协商的订单 ID 集合。

        列表/详情接口据此给前端打「申请取消中」标记：取消申请挂起期间
        订单仍显示进行中会让老板以为没起作用（2026-10-07 反馈）。
        """
        if not order_ids:
            return set()
        # list_orders 已把本页的挂起标记并入分页 SELECT 顺带取回；请求内命中
        # 同一订单集合时直接复用，省掉一次独立往返（集合不同则回退查询，绝不串请求）。
        cache = self._db.info.get("_gb_pending_cancel")
        if cache is not None and cache[0] == (frozenset(order_ids), viewer.id if viewer and viewer.role != UserRole.ADMIN else None):
            return set(cache[1])
        result = await self._db.execute(
            select(OrderCancelRequest.order_id).join(Order, Order.id == OrderCancelRequest.order_id)
            .where(
                self._cancel_view_scope(viewer),
                OrderCancelRequest.order_id.in_(order_ids),
                OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
            )
            .distinct()
        )
        return {row[0] for row in result.all()}

    async def pending_after_sale_order_ids(self, order_ids: list[int], viewer: User | None = None) -> set[int]:
        """返回这批订单中仍存在待处理售后申请的订单 ID 集合。

        列表/详情接口据此打「售后处理中」标记：售后期间打手禁止提现，
        前端把「售后」按钮切为禁用态，避免同一订单重复发起。
        """
        if not order_ids:
            return set()
        cache = self._db.info.get("_gb_pending_after_sale")
        if cache is not None and cache[0] == (frozenset(order_ids), viewer.id if viewer and viewer.role != UserRole.ADMIN else None):
            return set(cache[1])
        result = await self._db.execute(
            select(OrderAfterSale.order_id).join(Order, Order.id == OrderAfterSale.order_id)
            .where(
                self._after_sale_view_scope(viewer),
                OrderAfterSale.order_id.in_(order_ids),
                OrderAfterSale.status == AfterSaleStatus.PENDING,
            )
            .distinct()
        )
        return {row[0] for row in result.all()}

    async def list_cancel_requests(self, order_id: int, user: User) -> list[dict[str, Any]]:
        """List cancellation negotiation records visible to this order participant."""
        order = await self.get_order_by_id(order_id, user)
        requester = aliased(User)
        recipient = aliased(User)
        booster = aliased(User)
        query = (
            select(
                OrderCancelRequest,
                OrderClaim.booster_id,
                requester.username,
                recipient.username,
                booster.username,
            )
            .join(OrderClaim, OrderClaim.id == OrderCancelRequest.claim_id)
            .join(requester, requester.id == OrderCancelRequest.requester_id)
            .join(recipient, recipient.id == OrderCancelRequest.recipient_id)
            .join(booster, booster.id == OrderClaim.booster_id)
            .where(OrderCancelRequest.order_id == order_id)
        )
        if user.role != UserRole.ADMIN and user.id != order.user_id:
            own_claim_ids = await self._db.execute(
                select(OrderClaim.id).where(
                    OrderClaim.order_id == order_id,
                    OrderClaim.booster_id == user.id,
                )
            )
            ids = list(own_claim_ids.scalars().all())
            if not ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="只有订单参与方可以查看取消协商",
                )
            query = query.where(OrderCancelRequest.claim_id.in_(ids))
        query = query.order_by(OrderCancelRequest.created_at.desc(), OrderCancelRequest.id.desc())
        rows = (await self._db.execute(query)).all()
        return [
            {
                "id": request.id,
                "order_id": request.order_id,
                "claim_id": request.claim_id,
                "requester_id": request.requester_id,
                "recipient_id": request.recipient_id,
                "requester_role": request.requester_role,
                "requester_name": requester_name,
                "recipient_name": recipient_name,
                "booster_id": booster_id,
                "booster_username": booster_name,
                "reason": request.reason,
                "compensation_amount": request.compensation_amount,
                "status": self._enum_value(request.status),
                "decision_reason": request.decision_reason,
                "created_at": request.created_at,
                "resolved_at": request.resolved_at,
            }
            for request, booster_id, requester_name, recipient_name, booster_name in rows
        ]

    async def create_cancel_request(
        self,
        order_id: int,
        user: User,
        *,
        claim_id: int,
        reason: str,
        compensation_amount: Decimal,
    ) -> OrderCancelRequest:
        """Create a pending cancellation proposal for exactly one active claim."""
        order_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = order_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
        if order.status not in (OrderStatus.LOCKED, OrderStatus.DELIVERED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="仅进行中或待确认订单可以申请协商取消",
            )

        claim_result = await self._db.execute(
            select(OrderClaim)
            .where(OrderClaim.id == claim_id, OrderClaim.order_id == order.id)
            .with_for_update()
        )
        claim = claim_result.scalar_one_or_none()
        if claim is None or claim.status not in (
            ClaimLifecycleStatus.CLAIMED,
            ClaimLifecycleStatus.DELIVERED,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该接单名额已结束，不能申请取消",
            )

        if claim.dispute_pending:
            raise HTTPException(409, "该名额正在平台介入中")
        reason_text = (reason or "").strip()
        if len(reason_text) < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="取消原因至少 3 个字",
            )
        amount = _to_decimal(compensation_amount).quantize(_ZERO)
        if amount < _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="赔偿金额不能为负数",
            )

        if user.id == order.user_id:
            requester_role = "PUBLISHER"
            recipient_id = claim.booster_id
        elif user.id == claim.booster_id and user.role != UserRole.ADMIN:
            requester_role = "BOOSTER"
            recipient_id = order.user_id
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有发单员或该名额打手可以发起取消协商",
            )

        pending_result = await self._db.execute(
            select(OrderCancelRequest.id)
            .where(
                OrderCancelRequest.claim_id == claim.id,
                OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
            )
            .with_for_update()
            .limit(1)
        )
        if pending_result.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该接单名额已有待处理的取消申请",
            )

        wallet_service = get_wallet_service(self._db)
        booster_wallet = await wallet_service.get_or_create_wallet(claim.booster_id)
        booster_wallet = await wallet_service._lock_wallet(booster_wallet.id)
        # 可扣款项 = 该名额仍在冻结的炸单赔偿金 + 可用余额 + 保证金。
        # 老板 2026-10-07：无押金打手没有保证金可扣，但不能因此无法参与
        # 取消赔偿；接单时冻结的赔付、钱包余额都应可扣。
        collectible = await self._cancel_compensation_collectible(
            wallet_service,
            booster_wallet,
            order_id=order.id,
            booster_id=claim.booster_id,
        )
        if amount > collectible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"接单人可扣款项不足（冻结赔付+可用余额+保证金最高 ¥{collectible}）",
            )

        request = OrderCancelRequest(
            order_id=order.id,
            claim_id=claim.id,
            requester_id=user.id,
            recipient_id=recipient_id,
            requester_role=requester_role,
            reason=reason_text[:500],
            compensation_amount=amount,
            status=OrderCancelRequestStatus.PENDING,
        )
        self._db.add(request)
        await self._db.flush()
        await self._db.refresh(request)
        # 协商挂起期间暂停该单名额的到账倒计时，避免老板以为「申请取消中」
        # 单子还在走自动结算；对方同意/拒绝后再恢复。
        claim.settlement_paused = True
        await self._db.flush()
        logger.info(
            "Order %s claim %s cancellation requested by %s",
            order.id,
            claim.id,
            user.id,
        )
        return request

    async def decide_cancel_request(
        self,
        order_id: int,
        request_id: int,
        user: User,
        *,
        action: str,
        decision_reason: str | None = None,
    ) -> OrderCancelRequest:
        """Only the request recipient may accept/reject; approval cancels one claim."""
        order_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = order_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")

        request_result = await self._db.execute(
            select(OrderCancelRequest)
            .where(
                OrderCancelRequest.id == request_id,
                OrderCancelRequest.order_id == order_id,
            )
            .with_for_update()
        )
        request = request_result.scalar_one_or_none()
        if request is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="取消申请不存在")
        if user.id != request.recipient_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有申请的对方可以同意或拒绝",
            )
        if request.status != OrderCancelRequestStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该取消申请已处理",
            )
        if action not in ("approve", "reject"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="操作仅支持 approve 或 reject",
            )

        claim_result = await self._db.execute(
            select(OrderClaim)
            .where(OrderClaim.id == request.claim_id, OrderClaim.order_id == order_id)
            .with_for_update()
        )
        claim = claim_result.scalar_one_or_none()
        now = datetime.now(timezone.utc)
        decision_note = (decision_reason or "").strip()[:500] or None

        if action == "reject":
            request.status = OrderCancelRequestStatus.REJECTED
            request.decision_reason = decision_note
            request.resolved_at = now
            # 协商期间打手又提交了结单：拒绝后该提交作废，需重新结单
            # （名额回 CLAIMED、订单回 LOCKED、计时快照清空）。
            if claim is not None and claim.status == ClaimLifecycleStatus.DELIVERED:
                await self.reset_delivery_submission(
                    claim, order, "取消协商被拒绝，请重新提交结单"
                )
            # 协商结束：恢复该单名额的到账倒计时。
            if claim is not None and order.status != OrderStatus.DISPUTED:
                claim.settlement_paused = False
            await self._db.flush()
            await self._db.refresh(request)
            return request

        if (
            order.status not in (OrderStatus.LOCKED, OrderStatus.DELIVERED)
            or claim is None
            or claim.status not in (ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)
        ):
            request.status = OrderCancelRequestStatus.CANCELLED
            request.decision_reason = "订单或接单名额状态已变化，申请已关闭"
            request.resolved_at = now
            # 协商已收口：恢复该单其余名额的到账倒计时。
            if claim is not None and order.status != OrderStatus.DISPUTED:
                claim.settlement_paused = False
            await self._db.flush()
            await self._db.refresh(request)
            return request

        amount = _to_decimal(request.compensation_amount).quantize(_ZERO)
        wallet_service = get_wallet_service(self._db)
        booster_wallet = await wallet_service.get_or_create_wallet(claim.booster_id)
        booster_wallet = await wallet_service._lock_wallet(booster_wallet.id)
        collectible = await self._cancel_compensation_collectible(
            wallet_service,
            booster_wallet,
            order_id=order.id,
            booster_id=claim.booster_id,
        )
        if amount > collectible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="接单人可扣款项已不足以履行该赔偿金额（冻结赔付+可用余额+保证金不足），请拒绝并重新协商",
            )

        # Accepted requests only cancel the selected slot.  The agreed
        # compensation is taken from the booster in the order
        # 冻结赔付 → 可用余额 → 保证金 and credited to the publisher at the
        # same amount; any remaining scoped hold is released back.  Other
        # boosters and claims are untouched.
        if amount > _ZERO:
            actual = await wallet_service.consume_cancel_compensation(
                booster_wallet,
                amount=amount,
                order_id=order.id,
                booster_id=claim.booster_id,
                note=f"双方同意取消名额：{request.reason[:200]}",
            )
            if actual > _ZERO:
                publisher_wallet = await wallet_service.get_or_create_wallet(
                    order.user_id
                )
                await wallet_service.credit(
                    publisher_wallet,
                    amount=actual,
                    tx_type=WalletTransactionType.CANCEL_COMPENSATION_IN,
                    order_id=order.id,
                    booster_id=claim.booster_id,
                    remark=f"取消名额赔偿入账（打手 #{claim.booster_id}）",
                )
        await self._finish_cancelled_claim(order, claim, amount, request.reason, now)
        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(claim.booster_id)

        request.status = OrderCancelRequestStatus.APPROVED
        request.decision_reason = decision_note
        request.resolved_at = now
        # 名额已取消、协商收口：恢复该单其余名额的到账倒计时。
        claim.settlement_paused = False
        await self._db.flush()
        await self._db.refresh(request)
        await self._db.refresh(order)
        logger.info(
            "Cancel request %s accepted for order %s claim %s by user %s",
            request.id,
            order.id,
            claim.id,
            user.id,
        )
        return request

    async def _finish_cancelled_claim(self, order: Order, claim: OrderClaim, amount: Decimal, reason: str, now: datetime) -> None:
        wallet_service = get_wallet_service(self._db)
        booster_wallet = await wallet_service.get_or_create_wallet(claim.booster_id)
        # 未纳入赔偿的剩余冻结赔付原样解冻，归还打手可用余额（无剩余时为 no-op）。
        await wallet_service.release_all_compensation_hold(
            booster_wallet,
            order_id=order.id,
            booster_id=claim.booster_id,
            note="取消协商同意，剩余赔偿金解冻",
        )

        await self.release_escrow(
            order,
            requested=_to_decimal(order.price),
            reason="取消名额，托管退回",
        )
        claim.status = ClaimLifecycleStatus.CANCELLED
        claim.approved_at = None
        claim.approved_payout_amount = None
        claim.approved_deduction = amount if amount > _ZERO else None
        claim.approved_note = reason[:500]
        claim.settlement_mode_snapshot = None
        claim.settle_hours_snapshot = None
        claim.settlement_due_at = None
        if int(order.max_claims or 1) <= 1:
            order.status = OrderStatus.CANCELLED
            order.cancelled_at = order.cancelled_at or now
            order.claim_status = ClaimStatus.CLOSED
        else:
            order.claimed_count = max(int(order.claimed_count or 0) - 1, 0)
            # The refunded slot no longer has funding. Only the other slots remain available.
            order.max_claims -= 1
            if order.booster_id == claim.booster_id:
                order.booster_id = await self._db.scalar(select(OrderClaim.booster_id).where(
                    OrderClaim.order_id == order.id, OrderClaim.id != claim.id,
                    OrderClaim.status != ClaimLifecycleStatus.CANCELLED,
                ).order_by(OrderClaim.id).limit(1))
            if order.deadline is not None:
                deadline = order.deadline
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=timezone.utc)
                if deadline <= now:
                    order.claim_status = ClaimStatus.CLOSED
            if order.claim_status == ClaimStatus.FULL and order.claimed_count < order.max_claims:
                order.claim_status = ClaimStatus.OPEN
            if order.status == OrderStatus.DELIVERED:
                order.status = OrderStatus.LOCKED
            await self._db.flush()
            remaining_result = await self._db.execute(
                select(func.count(OrderClaim.id)).where(
                    OrderClaim.order_id == order.id,
                    OrderClaim.status.in_(
                        (ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)
                    ),
                )
            )
            remaining_active = int(remaining_result.scalar() or 0)
            if remaining_active == 0 and (order.claim_status == ClaimStatus.CLOSED or order.claimed_count >= order.max_claims):
                settled_result = await self._db.execute(
                    select(func.count(OrderClaim.id)).where(
                        OrderClaim.order_id == order.id,
                        OrderClaim.status == ClaimLifecycleStatus.SETTLED,
                    )
                )
                if int(settled_result.scalar() or 0) > 0:
                    order.status = OrderStatus.COMPLETED
                    order.completed_at = now
                    from app.services import marketing_service

                    await marketing_service.on_order_completed(self._db, order)
                else:
                    order.status = OrderStatus.CANCELLED
                    order.cancelled_at = order.cancelled_at or now
            elif order.status not in (OrderStatus.CANCELLED, OrderStatus.COMPLETED):
                order.status = OrderStatus.LOCKED if order.booster_id else OrderStatus.PENDING

    async def claim_dispute(
        self, order_id: int, claim_id: int, user: User, *, reason: str, resolution: str | None = None,
    ) -> tuple[Order, OrderClaim]:
        order = await self._db.scalar(select(Order).where(Order.id == order_id).with_for_update()
            .execution_options(populate_existing=True))
        claim = await self._db.scalar(select(OrderClaim).where(
            OrderClaim.id == claim_id, OrderClaim.order_id == order_id).with_for_update()
            .execution_options(populate_existing=True))
        if order is None or claim is None:
            raise HTTPException(404, "订单或名额不存在")
        if user.role != UserRole.ADMIN and user.id not in (order.user_id, claim.booster_id):
            raise HTTPException(403, "只有该名额的双方可以申请介入")
        if order.status not in (OrderStatus.PENDING, OrderStatus.LOCKED, OrderStatus.DELIVERED) or claim.status not in (
            ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED
        ):
            raise HTTPException(409, "该名额已结束或整单正在介入")
        if resolution is None:
            if claim.dispute_pending or await self._has_pending_cancel_request(order_id=order.id, claim_id=claim.id):
                raise HTTPException(409, "该名额已有待处理的协商或争议")
            claim.dispute_pending = True
            claim.dispute_reason = reason.strip() or None
            claim.dispute_resolution = None
            claim.settlement_paused = True
        else:
            if user.role != UserRole.ADMIN:
                raise HTTPException(403, "仅管理员可裁决")
            if not claim.dispute_pending:
                raise HTTPException(409, "该名额没有待裁决的争议")
            if resolution not in ("resume", "cancel") or not reason.strip():
                raise HTTPException(400, "请选择裁决方式并填写理由")
            if resolution == "cancel":
                await self._finish_cancelled_claim(order, claim, _ZERO, reason, datetime.now(timezone.utc))
            claim.dispute_pending = False
            claim.settlement_paused = False
            claim.dispute_resolution = reason.strip()
        await self._db.flush()
        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(claim.booster_id)
        return order, claim

    async def _cancel_order_locked(self, order: Order, *, reason: str) -> Order:
        """Apply cancellation cleanup to an order already locked by caller."""
        # Lock active claims plus CANCELLED claims.  The latter is important
        # for repairing rows left by older cancellation code: their scoped
        # DEPOSIT_HOLD can remain even though the lifecycle is already closed.
        claims_result = await self._db.execute(
            select(OrderClaim)
            .where(
                OrderClaim.order_id == order.id,
                OrderClaim.status.in_(
                    (
                        ClaimLifecycleStatus.CLAIMED,
                        ClaimLifecycleStatus.DELIVERED,
                        ClaimLifecycleStatus.CANCELLED,
                    )
                ),
            )
            .with_for_update()
        )
        claims_needing_cleanup = list(claims_result.scalars().all())
        wallet_service = get_wallet_service(self._db)
        for claim in claims_needing_cleanup:
            booster_wallet = await wallet_service.get_or_create_wallet(claim.booster_id)
            # Compute from scoped ledger rows rather than order compensation;
            # this repairs old rows and never releases another order's hold.
            await wallet_service.release_all_compensation_hold(
                booster_wallet,
                order_id=order.id,
                booster_id=claim.booster_id,
                note="订单取消，炸单赔偿金解冻",
            )

        order.status = OrderStatus.CANCELLED
        order.cancelled_at = order.cancelled_at or datetime.now(timezone.utc)
        # 取消订单：未结算的报名名额一并终止，打手端不再显示"进行中"；
        # 已结算（SETTLED）名额保留原状，钱已入账不受取消影响。
        for claim in claims_needing_cleanup:
            if claim.status in (
                ClaimLifecycleStatus.CLAIMED,
                ClaimLifecycleStatus.DELIVERED,
            ):
                claim.status = ClaimLifecycleStatus.CANCELLED
                if claim.dispute_pending:
                    claim.dispute_pending = False
                    claim.dispute_resolution = reason[:500]
                claim.settlement_paused = False

        # 整单经管理员/旧路径取消时，关闭所有尚未处理的名额取消协商，
        # 避免收件方后来对一条已结束订单做出过期裁决。
        await self._db.execute(
            update(OrderCancelRequest)
            .where(
                OrderCancelRequest.order_id == order.id,
                OrderCancelRequest.status == OrderCancelRequestStatus.PENDING,
            )
            .values(
                status=OrderCancelRequestStatus.CANCELLED,
                decision_reason="订单已通过其他流程取消，申请自动关闭",
                resolved_at=datetime.now(timezone.utc),
            )
        )

        # 取消订单：发布人当前持有的托管全额退回（已接单未结算名额的
        # 打款在其后结算时按剩余冻结尽力扣减——老板兜底）
        released = await self.release_all_escrow(order, reason=reason)
        if released > _ZERO:
            logger.info(
                "Order %s cancelled, released escrow %s back to publisher %s",
                order.id, released, order.user_id,
            )

        await self._db.flush()
        await self._db.refresh(order)

        logger.info("Order %s cancelled", order.id)

        return order

    async def dispute_order(
        self,
        order_id: int,
        user: User,
        reason: str | None = None,
    ) -> Order:
        """
        Mark an order as disputed.

        Args:
            order_id: Order ID to dispute.
            user: User raising the dispute.
            reason: Optional dispute reason.

        Returns:
            Updated Order instance.

        Raises:
            HTTPException: If order cannot be disputed.
        """
        # Serialize dispute against create_cancel_request using the same parent
        # order lock. If cancellation wins first, its pending row is visible here;
        # if dispute wins first, the later cancellation request sees DISPUTED.
        locked_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = locked_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        if order.status == OrderStatus.COMPLETED:
            raise HTTPException(400, "订单已完成，请通过售后处理")
        if await self._db.scalar(select(OrderClaim.id).where(OrderClaim.order_id == order.id, OrderClaim.dispute_pending.is_(True)).limit(1)):
            raise HTTPException(409, "该订单已有名额争议")
        if order.max_claims > 1 or (await self._db.scalar(select(func.count(OrderClaim.id)).where(OrderClaim.order_id == order.id))) > 1:
            raise HTTPException(409, "多人订单请按名额申请平台介入")
        # Only order owner, booster, or admin can dispute.
        if user.role != UserRole.ADMIN and order.user_id != user.id and order.booster_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权对此订单发起争议",
            )

        if await self._has_pending_cancel_request(order_id=order.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="订单有待处理的取消协商，请先由对方同意或拒绝",
            )

        if order.status not in (OrderStatus.LOCKED, OrderStatus.DELIVERED, OrderStatus.COMPLETED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有进行中、待确认或已完成的订单才能发起争议",
            )

        # 记住争议前状态：管理员撤销争议（cancel_dispute）时据此恢复，
        # 避免订单停在 DISPUTED 无处可去。
        order.pre_dispute_status = order.status
        order.status = OrderStatus.DISPUTED
        if reason:
            order.notes = f"争议原因: {escape(reason)}" + (f"\n{order.notes}" if order.notes else "")
        # 争议处理期间暂停名额的到账倒计时，撤销/处理完再恢复。
        await self.pause_order_settlement(order)

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(f"Order {order_id} disputed by user {user.id}")

        return order

    async def cancel_dispute(self, order_id: int, admin: User) -> Order:
        """撤销订单争议（管理员），订单回到争议前的状态。

        护栏（任一不满足即 400，防止撤销后资金/结算状态对不上）：
        - 订单不在争议中；
        - 资金已退款（payment_status=REFUNDED）；
        - 已有结算记录（存在 SETTLED 名额）；
        - 资金已落账（订单维度存在结算/托管/赔偿类钱包流水）。

        撤销历史整单争议时保留已有交付及审核结果，恢复争议前状态及到账计时，
        并剥掉争议期间写入 notes 首行的「争议原因: 」。
        """
        locked_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = locked_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        if order.status != OrderStatus.DISPUTED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单不在争议中",
            )
        if order.payment_status == PaymentStatus.REFUNDED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="资金已退款，无法撤销争议",
            )
        settled_exists = (
            await self._db.execute(
                select(OrderClaim.id)
                .where(
                    OrderClaim.order_id == order.id,
                    OrderClaim.status == ClaimLifecycleStatus.SETTLED,
                )
                .limit(1)
            )
        ).scalar_one_or_none() is not None
        legacy_multi = (await self._db.scalar(select(func.count(OrderClaim.id)).where(
            OrderClaim.order_id == order.id))) > 1 and order.pre_dispute_status in (OrderStatus.LOCKED, OrderStatus.DELIVERED)
        if settled_exists and not legacy_multi:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="已有结算记录，无法撤销争议",
            )
        # 资金落账口径与钱包流水一一对应：打手入账、托管打款/解冻、
        # 炸单赔偿扣除、取消赔偿扣除/入账。出现任一即说明钱已动过。
        ledger_exists = (
            await self._db.execute(
                select(WalletTransaction.id)
                .where(
                    WalletTransaction.order_id == order.id,
                    WalletTransaction.type.in_(
                        (
                            WalletTransactionType.ORDER_INCOME,
                            WalletTransactionType.ORDER_PAYMENT,
                            WalletTransactionType.ESCROW_RELEASE,
                            WalletTransactionType.COMPENSATION_DEDUCT,
                            WalletTransactionType.CANCEL_COMPENSATION_DEDUCT,
                            WalletTransactionType.CANCEL_COMPENSATION_IN,
                        )
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none() is not None
        if ledger_exists and not legacy_multi:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="资金已落账，无法撤销争议",
            )

        prev = order.pre_dispute_status
        order.pre_dispute_status = None
        order.status = prev or OrderStatus.LOCKED

        # 争议期间暂停的到账倒计时恢复计时。
        await self.resume_order_settlement(order)

        # 剥掉争议期间写在 notes 首行的「争议原因: 」，恢复老板原备注。
        if order.notes and order.notes.startswith("争议原因: "):
            parts = order.notes.split("\n", 1)
            remainder = parts[1] if len(parts) > 1 else ""
            order.notes = remainder or None

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(
            "Order %s dispute cancelled by admin %s, restored to %s",
            order.id,
            admin.id,
            order.status,
        )

        return order

"""交付、审核、托管与结算。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from app.services.orders.common import *  # noqa: F401,F403


class OrderSettlementMixin:
    """交付、审核、托管与结算。"""

    async def deliver_order(
        self,
        order_id: int,
        user: User,
        delivery_note: str | None = None,
    ) -> tuple[Order, OrderClaim]:
        """
        A claiming booster submits completion for their own slot (名额).

        Marks the caller's claim CLAIMED -> DELIVERED with the optional
        report note; the order itself stays PENDING/LOCKED so the remaining
        slots remain claimable and other boosters are unaffected. Admin-driven
        state changes must go through /admin/orders/{id}/intervene.

        Returns (order, claim) so the response can embed my_claim.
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

        if order.status not in (OrderStatus.PENDING, OrderStatus.LOCKED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有进行中的订单才能结束",
            )

        if user.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有已报名的打手才能交付",
            )

        claim_result = await self._db.execute(
            select(OrderClaim)
            .where(OrderClaim.order_id == order.id, OrderClaim.booster_id == user.id)
            .with_for_update()
        )
        claim = claim_result.scalar_one_or_none()
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有已报名的打手才能交付",
            )
        if claim.dispute_pending or await self._has_pending_cancel_request(order_id=order.id, claim_id=claim.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该名额有待处理的取消协商或平台争议",
            )
        if claim.status == ClaimLifecycleStatus.CANCELLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已取消，无法提交交付",
            )
        if claim.status == ClaimLifecycleStatus.DELIVERED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="您已提交过交付，请等待审核",
            )
        if claim.status == ClaimLifecycleStatus.SETTLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该报名记录已结算，无需重复交付",
            )

        # 老板开关：开启后必须先上传 ≥1 张完成截图，防止手快直接提交结单
        if order.require_delivery_image:
            attachments = claim.delivery_attachments or []
            if not any(attachments):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该订单要求先上传至少 1 张完成截图，再提交结单申请",
                )

        claim.status = ClaimLifecycleStatus.DELIVERED
        claim.delivered_at = datetime.now(timezone.utc)
        claim.delivery_rejection_reason = None
        claim.delivery_rejected_at = None
        if delivery_note is not None:
            claim.delivery_note = delivery_note.strip() or None
        await self._snapshot_claim_settlement(claim, order, claim.delivered_at)

        # 老板规则：打手提交结单申请即解冻该名额的炸单赔付金，让钱包
        # 立刻可用于接下一单；单款仍按结算时效到账，之后真炸单时扣除
        # 改走该打手的保证金/可用余额。按 (order, booster) 名额幂等，
        # 免赔档位等无冻结场景是空操作。
        if _to_decimal(order.compensation_amount) > _ZERO:
            wallet_service = get_wallet_service(self._db)
            booster_wallet = await wallet_service.get_or_create_wallet(claim.booster_id)
            await wallet_service.release_all_compensation_hold(
                booster_wallet,
                order_id=order.id,
                booster_id=claim.booster_id,
                note="交付即解冻",
            )

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(
            f"Order {order_id} claim {claim.id} delivered by user {user.id}"
        )

        return order, claim

    async def get_my_claim_for_delivery(
        self,
        order_id: int,
        user: User,
    ) -> tuple[Order, OrderClaim]:
        """Fetch the order plus a CLAIMED claim for draft delivery attachments.

        Submitted claims are immutable until reviewed. A rejected claim returns
        to CLAIMED so its booster can replace the submitted evidence and retry.
        """
        # Match deliver_order/create_cancel_request lock ordering: acquire the
        # parent order before its claim so attachment mutations serialize with
        # delivery and cancellation operations.
        order_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = order_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )

        # Preserve get_order_by_id's participant visibility checks while the
        # parent order row is already locked.
        order = await self.get_order_by_id(order_id, user)
        if order.status == OrderStatus.CANCELLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已取消，不能修改交付附件",
            )
        if order.status == OrderStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已完成，不能修改交付附件",
            )
        if order.status not in (OrderStatus.PENDING, OrderStatus.LOCKED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有进行中的订单才能修改交付附件",
            )

        # Keep the claim row lock until the request-scoped session commits. Both
        # upload and delete mutate the JSON attachment list, so serializing by
        # claim prevents concurrent requests from overwriting each other's updates.
        claim_result = await self._db.execute(
            select(OrderClaim)
            .where(
                OrderClaim.order_id == order.id, OrderClaim.booster_id == user.id
            )
            .with_for_update()
        )
        claim = claim_result.scalar_one_or_none()
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有已报名的打手才能上传交付附件",
            )
        if claim.dispute_pending or await self._has_pending_cancel_request(order_id=order.id, claim_id=claim.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该名额有待处理的取消协商或平台争议",
            )
        if claim.status == ClaimLifecycleStatus.CANCELLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已取消，不能修改交付附件",
            )
        if claim.status == ClaimLifecycleStatus.SETTLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该报名记录已结算，不能修改交付附件",
            )
        if claim.status != ClaimLifecycleStatus.CLAIMED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="交付已提交，审核前不能修改附件",
            )
        return order, claim

    async def _publisher_requires_escrow(self, order: Order) -> bool:
        """发布人是否为非管理员（需要从托管冻结中打款）。"""
        if order.requires_escrow is not None:
            return order.requires_escrow
        result = await self._db.execute(
            select(User.role).where(User.id == order.user_id)
        )
        role = result.scalar_one_or_none()
        return role is not None and role != UserRole.ADMIN

    async def _settle_booster_funds(
        self,
        order: Order,
        booster_id: int,
        *,
        payout_amount: Decimal | None = None,
        note: str | None = None,
        deduction: Decimal | None = None,
        fee_amount: Decimal | None = None,
    ) -> Decimal | None:
        """结算一个打手在某订单上的全部资金流。

        1) 打手入账 ORDER_INCOME +P（幂等键 (order_id, booster_id, type)）；
        2) 炸单赔偿金：扣除 C 走 COMPENSATION_DEDUCT 不返还，剩余
           compensation_amount - C 走 DEPOSIT_RELEASE 回补打手可用余额；
        3) 非管理员发布人：从该单托管冻结里扣出一个整单价格额度——
           打手净额走 ORDER_PAYMENT，服务费差额走 SERVICE_FEE_SETTLE
           （只减冻结、不动可用）并写入 platform_income（幂等）；
           显式部分打款时不收服务费，未裁定给打手的本金按补贴比例退回；
           托管不足时整笔结算回滚。

        Returns:
            实际入账金额 P；该打手已结算过（幂等命中）时返回 None。
        """
        wallet_service = get_wallet_service(self._db)
        # 分成档位：只影响「按费率计算」的默认打款；显式打款金额本来就不计服务费
        tier_rate = None
        if payout_amount is None:
            from app.services import commission_service

            tier_rate = await commission_service.booster_fee_rate(self._db, order, booster_id)
        escrow_backed = await self._publisher_requires_escrow(order)
        if escrow_backed:
            price = _to_decimal(order.price)
            if calculate_order_income(order, payout_amount, tier_rate) > price:
                raise HTTPException(409, "到账金额超过本名额托管金额")
            if await self._publisher_escrow_held(order) < price:
                prior = await self._db.scalar(select(WalletTransaction.id).where(
                    WalletTransaction.order_id == order.id, WalletTransaction.booster_id == booster_id,
                    WalletTransaction.type == WalletTransactionType.ORDER_INCOME,
                ))
                if prior is not None:
                    return None
                raise HTTPException(409, "本订单托管不足，已取消结算")
            payer = await wallet_service.get_or_create_wallet(order.user_id)
            payer = await wallet_service._lock_wallet(payer.id)
            if payer.frozen_balance < price:
                raise HTTPException(409, "托管冻结余额不足，请核对订单流水")
        income_tx = await wallet_service.settle_order_income(
            order,
            payout_amount=payout_amount,
            note=note,
            booster_id=booster_id,
            fee_rate=tier_rate,
        )
        if income_tx is None:
            return None
        payout = _to_decimal(income_tx.amount)

        # 炸单赔偿金：扣除 + 剩余返还
        compensation = _to_decimal(order.compensation_amount)
        if compensation > _ZERO:
            deduct = _to_decimal(deduction)
            deduct = min(max(deduct, _ZERO), compensation)
            booster_wallet = await wallet_service.get_or_create_wallet(booster_id)
            if deduct > _ZERO:
                # 先扣该订单/打手名额自己的赔付冻结；保证金档位免除
                # 预冻结时，差额再从保证金扣。WalletService 按流水范围
                # 计算两部分，绝不消费提现、托管或其他订单的冻结余额。
                await wallet_service.deduct_compensation(
                    booster_wallet,
                    amount=deduct,
                    order_id=order.id,
                    booster_id=booster_id,
                    note=note,
                )
            remainder = compensation - deduct
            if remainder > _ZERO:
                await wallet_service.release_deposit(
                    booster_wallet,
                    amount=remainder,
                    order_id=order.id,
                    booster_id=booster_id,
                    note=note,
                )

        if escrow_backed:
            if payout > _ZERO:
                paid = await wallet_service.pay_order_from_escrow(
                    order, booster_id=booster_id, amount=payout, note=note
                )
                if paid is None:
                    raise HTTPException(409, "订单打款流水已存在，请核对账目")
            # An explicit payout is the administrator's final net award. The
            # unawarded principal belongs to the buyer; it is not a service fee.
            fee = _to_decimal(fee_amount) if fee_amount is not None else (price - payout if payout_amount is None else _ZERO)
            if fee < _ZERO or payout + fee > price:
                raise HTTPException(409, "审核资金拆分超过托管金额")
            if fee > _ZERO:
                settled = await wallet_service.settle_service_fee(
                    order, booster_id=booster_id, amount=fee, note=note
                )
                if settled is None:
                    raise HTTPException(409, "订单服务费流水已存在，请核对账目")
                rate = (fee * 100 / price).quantize(Decimal("0.01")) if fee_amount is not None else resolve_service_fee_rate(
                    tier_rate if tier_rate is not None else order.service_fee_rate
                ) * 100
                await platform_income_service.record_order_service_fee(
                    self._db, order_id=order.id, booster_id=booster_id,
                    amount=fee, rate=rate,
                )
            if price > payout + fee:
                await self.release_escrow(
                    order, requested=price - payout - fee, reason="审核部分打款，退回剩余本金"
                )

        return payout

    async def settle_order_income(
        self,
        order: Order,
        payout_amount: Decimal | None = None,
        note: str | None = None,
        booster_id: int | None = None,
    ) -> None:
        """Settle an order's booster income when business rules allow it.

        Settlement is deliberately kept on the order service so every order
        completion path uses the same transaction and idempotent wallet logic.
        payout_amount 覆盖默认全额结算（审核部分到账时传入）。
        booster_id 指定结算的打手（名额制）；缺省沿用订单首抢打手。

        兼容路径（admin intervene 完结）：除打手入账外，同步处理炸单
        赔偿金全额返还（deduction=0）与发布人托管打款。
        """
        if booster_id is None:
            booster_id = order.booster_id
        if booster_id is None:
            return
        await self._settle_booster_funds(
            order,
            booster_id,
            payout_amount=payout_amount,
            note=note,
            deduction=_ZERO,
        )

    async def _settle_claim(
        self,
        order: Order,
        claim: OrderClaim,
        *,
        payout_amount: Decimal | None = None,
        note: str | None = None,
        deduction: Decimal | None = None,
        fee_amount: Decimal | None = None,
    ) -> None:
        """Settle one claim's booster payout and mark the claim SETTLED."""
        await self._settle_booster_funds(
            order,
            claim.booster_id,
            payout_amount=payout_amount,
            note=note,
            deduction=deduction,
            fee_amount=fee_amount,
        )
        claim.status = ClaimLifecycleStatus.SETTLED
        claim.settled_at = datetime.now(timezone.utc)
        # autoflush=False：必须显式刷库，_auto_complete_if_done 的统计查询
        # 才能读到 SETTLED，否则订单永远停在 LOCKED。
        await self._db.flush()

        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(claim.booster_id)

    async def auto_settle_due_claim(self, order: Order, claim: OrderClaim) -> bool:
        """Auto-settle a due claim using its stored approval terms."""
        if claim.status != ClaimLifecycleStatus.DELIVERED:
            return False
        if order.status == OrderStatus.DISPUTED:
            return False
        if claim.dispute_pending or await self._has_pending_cancel_request(order_id=order.id, claim_id=claim.id):
            return False
        # 旧实现在这里对「订单没填 payout_delay_* 且档位也没给时长」的名额直接
        # return False（当时的语义是"两边都没承诺 → 永不自动结算，需人工审核"）。
        # 老板 2026-10-18 改为「发布不填到账时效 = 默认 3 天」后，该情形已由
        # DEFAULT_PAYOUT_DELAY_DAYS 兜底、到期时间恒定可算，这道拦截会让钱
        # 永远不到账（线上表现就是"还是没有"），故删除。
        # A held AFTER_APPROVAL claim must have a concrete review snapshot.
        # Older partial snapshot data is left untouched for manual recovery;
        # never recalculate an arbitrary payout at scheduler time.
        if (
            claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
            and claim.approved_payout_amount is None
        ):
            return False
        payout_amount = claim.approved_payout_amount
        deduction = claim.approved_deduction if claim.approved_deduction is not None else _ZERO
        note = claim.approved_note or "到账时效自动结算"
        await self._settle_booster_funds(
            order,
            claim.booster_id,
            payout_amount=payout_amount,
            note=note,
            deduction=deduction,
            fee_amount=claim.approved_service_fee_amount,
        )
        claim.status = ClaimLifecycleStatus.SETTLED
        claim.settled_at = datetime.now(timezone.utc)
        await self._db.flush()
        await self._auto_complete_if_done(order)
        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(claim.booster_id)
        return True

    async def _auto_complete_if_done(self, order: Order, *, now: datetime | None = None) -> bool:
        """Auto-complete the order once every claim is settled and the quota
        is exhausted (or claiming was closed).

        Preserves the legacy service order_count increment on the transition
        into COMPLETED. Must be called with the order row locked.
        """
        if order.status == OrderStatus.DISPUTED:
            return False
        terminal = order.status in (OrderStatus.COMPLETED, OrderStatus.CANCELLED)

        counts_result = await self._db.execute(
            select(OrderClaim.status, func.count(OrderClaim.id))
            .where(OrderClaim.order_id == order.id)
            .group_by(OrderClaim.status)
        )
        counts = {
            status_value: int(count or 0)
            for status_value, count in counts_result.all()
        }
        now = now or datetime.now(timezone.utc)
        expired = False
        if order.deadline is not None:
            deadline = order.deadline
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            expired = deadline <= now
            if expired and not terminal:
                order.claim_status = ClaimStatus.CLOSED
        closed = expired or order.claim_status == ClaimStatus.CLOSED or order.is_archived
        active = counts.get(ClaimLifecycleStatus.CLAIMED, 0) + counts.get(ClaimLifecycleStatus.DELIVERED, 0)
        # Older assigned orders may predate claim rows; their payout is still owed.
        if not counts and order.booster_id is not None:
            active = 1
        if closed and order.intake_escrow_checked_at is None:
            price = _to_decimal(order.price)
            settled = counts.get(ClaimLifecycleStatus.SETTLED, 0)
            unused = max(order.max_claims - max(order.claimed_count, active + settled), 0)
            retained = price * active
            held = await self._publisher_escrow_held(order)
            if held < _ZERO:
                logger.warning("Negative escrow ledger requires manual reconciliation for order %s", order.id)
                return False
            if terminal and held > _ZERO:
                consistent_terminal = counts and not active and (
                    (order.status == OrderStatus.COMPLETED and settled > 0)
                    or (order.status == OrderStatus.CANCELLED and settled == 0)
                )
                if not consistent_terminal:
                    logger.warning("Manual escrow reconciliation required for closed order %s", order.id)
                    return False
            if held > _ZERO and held != retained:
                # Only transfer a proven whole-slot surplus. Old or contradictory
                # assignments stay available for manual ledger reconciliation.
                matched_slots = order.claimed_count == active + settled
                legacy_assignment = not counts and order.booster_id is not None
                if not matched_slots or legacy_assignment or held != retained + price * unused:
                    logger.warning("Manual escrow reconciliation required for closed order %s", order.id)
                    return False
                await self.release_escrow(order, requested=price * unused, reason="抢单截止，退回未接名额托管")
            order.intake_escrow_checked_at = now
        if terminal or active:
            return False
        if closed or order.claimed_count >= order.max_claims:
            if not counts.get(ClaimLifecycleStatus.SETTLED, 0):
                order.status = OrderStatus.CANCELLED
                order.game_password = None
                order.cancelled_at = order.cancelled_at or now
                return True
            order.status = OrderStatus.COMPLETED
            order.completed_at = now
            order.game_password = None
            # 邀请返利：被邀请人的第一张完成订单给邀请人发券（幂等）
            from app.services import marketing_service

            await marketing_service.on_order_completed(self._db, order)
            if order.service_id is not None:
                await self._db.execute(
                    update(BoosterService)
                    .where(BoosterService.id == order.service_id)
                    .values(order_count=BoosterService.order_count + 1)
                )
            return True
        return False

    async def _payout_cap(self, order: Order) -> Decimal:
        """Maximum allowed payout for one claim settlement."""
        price = Decimal(str(order.price))
        if not await self._publisher_requires_escrow(order) and order.price_max is not None:
            price = max(price, Decimal(str(order.price_max)))
        return price

    # ------------------------------------------------------------------
    # Publisher escrow release (close / cancel / delete / refund)
    # ------------------------------------------------------------------

    async def _publisher_escrow_held(self, order: Order) -> Decimal:
        """发布人在本订单当前持有的托管金额（按钱包流水动态聚合）。

        持有 = Σ托管（-Σ ESCROW_HOLD）- Σ已退回（Σ ESCROW_RELEASE）
        - Σ已打款（-Σ ORDER_PAYMENT）- Σ服务费结转（-Σ SERVICE_FEE_SETTLE）
        ；管理员发布的平台单没有托管流水，自然为 0。

        服务费结转必须计入，否则结单后会把已经结转给平台的钱仍算作
        「本单还持有」，导致多名额订单后续名额多扣/退款时多释。
        """
        result = await self._db.execute(
            select(
                WalletTransaction.type,
                func.coalesce(func.sum(WalletTransaction.amount), 0),
            )
            .where(
                WalletTransaction.order_id == order.id,
                WalletTransaction.type.in_((
                    WalletTransactionType.ESCROW_HOLD,
                    WalletTransactionType.ESCROW_RELEASE,
                    WalletTransactionType.ORDER_PAYMENT,
                    WalletTransactionType.SERVICE_FEE_SETTLE,
                    WalletTransactionType.COUPON_SUBSIDY,
                    WalletTransactionType.COUPON_SUBSIDY_REVERSAL,
                )),
            )
            .group_by(WalletTransaction.type)
        )
        held = _ZERO
        for tx_type, total in result.all():
            total = _to_decimal(total)
            if tx_type == WalletTransactionType.ESCROW_HOLD:
                held -= total          # HOLD 为负数 → 增加持有
            elif tx_type == WalletTransactionType.ESCROW_RELEASE:
                held -= total          # RELEASE 为正数 → 减少持有
            else:
                # ORDER_PAYMENT / SERVICE_FEE_SETTLE / 补贴收回为负数 → 减少持有；
                # 优惠券补贴为正数 → 增加持有（平台补进托管的部分）
                held += total
        return held

    async def release_escrow(
        self, order: Order, requested: Decimal | None, reason: str
    ) -> Decimal:
        """把发布人托管中未接单名额的资金解冻回可用余额。

        实际释放 min(requested, held)，防超释；已接单未结算名额的钱
        保留到各自结算。返回实际解冻金额。
        """
        held = await self._publisher_escrow_held(order)
        actual = held if requested is None else min(_to_decimal(requested), held)
        if actual <= _ZERO:
            return _ZERO
        # 用过优惠券的订单：先按比例收回平台补贴，剩下的才退回老板可用余额
        from app.services import marketing_service

        reclaimed = await marketing_service.reclaim_subsidy(self._db, order, release=actual)
        refund = actual - reclaimed
        returned = _ZERO
        if refund > _ZERO:
            wallet_service = get_wallet_service(self._db)
            wallet = await wallet_service.get_or_create_wallet(order.user_id)
            transaction = await wallet_service.release_escrow(
                wallet,
                amount=refund,
                order_id=order.id,
                remark=f"订单 #{order.id} {reason}",
            )
            if transaction is not None:
                returned = _to_decimal(transaction.amount)
        if order.coupon_id:
            await marketing_service.restore_coupon_if_unserved(
                self._db, order, held_after=held - actual
            )
        return returned

    async def release_all_escrow(self, order: Order, reason: str) -> Decimal:
        """释放发布人在本订单当前持有的全部托管（取消/删除/退款场景）。"""
        return await self.release_escrow(order, requested=None, reason=reason)

    async def pause_order_settlement(self, order: Order) -> None:
        """暂停该单进行中名额的到账倒计时（取消协商挂起/订单争议期间）。

        调度器只结算 settlement_paused=False 的 DELIVERED 名额，因此暂停后
        即使 settlement_due_at 到期也不会自动打款。只影响当前
        CLAIMED/DELIVERED 的名额；SETTLED/CANCELLED 名额不参与计时，无需处理。
        """
        claims_result = await self._db.execute(
            select(OrderClaim)
            .where(
                OrderClaim.order_id == order.id,
                OrderClaim.status.in_(
                    (ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)
                ),
            )
            .with_for_update()
        )
        for claim in claims_result.scalars().all():
            claim.settlement_paused = True
        await self._db.flush()

    async def resume_order_settlement(self, order: Order) -> None:
        """恢复该单进行中名额的到账倒计时（取消协商处理完/争议撤销后）。"""
        claims_result = await self._db.execute(
            select(OrderClaim)
            .where(
                OrderClaim.order_id == order.id,
                OrderClaim.status.in_(
                    (ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)
                ),
            )
            .with_for_update()
        )
        for claim in claims_result.scalars().all():
            claim.settlement_paused = False
        await self._db.flush()

    async def reset_delivery_submission(
        self, claim: OrderClaim, order: Order, reason: str
    ) -> None:
        """清空一次交付提交，让打手重新结单。

        审核驳回、争议撤销路径共用：名额回到 CLAIMED、
        交付物与审核/计时快照全部清空（原 review_claim 驳回块漏清 approved_at，
        已一并补上），订单级交付字段同步清空，且兼容旧单名额制之前的
        DELIVERED 聚合状态回退到 LOCKED。
        """
        claim.status = ClaimLifecycleStatus.CLAIMED
        claim.delivery_attachments = None
        claim.delivery_note = None
        claim.delivered_at = None
        claim.delivery_rejection_reason = reason[:500]
        claim.delivery_rejected_at = datetime.now(timezone.utc)
        claim.approved_payout_amount = None
        claim.approved_service_fee_amount = None
        claim.approved_deduction = None
        claim.approved_note = None
        claim.settlement_mode_snapshot = None
        claim.settle_hours_snapshot = None
        claim.settlement_due_at = None
        # 审核通过时间必须一起清：留着会让重置后的名额仍带「已审核通过」
        # 标记，调度器与 review_claim 的 approved_at 判定都会误判。
        claim.approved_at = None
        if order.booster_id == claim.booster_id:
            order.delivery_attachments = None
            order.delivery_note = None
        # Compatibility with legacy single-claim orders whose aggregate
        # order status was DELIVERED; the booster must be able to redeliver.
        if order.status == OrderStatus.DELIVERED:
            order.status = OrderStatus.LOCKED
        await self._db.flush()

    async def review_claim(
        self,
        order_id: int,
        claim_id: int,
        reviewer: User,
        action: str = "approve",
        payout_amount: Decimal | None = None,
        note: str | None = None,
        deduction: Decimal | None = None,
        rejection_reason: str | None = None,
    ) -> dict[str, Any]:
        """
        The order publisher or an admin approves or rejects one booster's
        delivered claim (名额审核).

        Settles the payout for that booster only; the order auto-completes
        when all claims are settled and the quota is exhausted. Returns the
        updated claim in the API contract shape.

        deduction 为炸单赔偿扣除金额（0 ~ compensation_amount，缺省 0）：
        扣除部分 COMPENSATION_DEDUCT 不返还打手，剩余部分解冻回补。
        """
        # 审核权：发单用户审核自己的单（人人可发单模式），管理员兜底
        if action not in ("approve", "reject"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不支持的审核操作",
            )

        locked_result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = locked_result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )
        if reviewer.role != UserRole.ADMIN and order.user_id != reviewer.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有订单发布人或管理员才能审核交付记录",
            )
        if order.status == OrderStatus.DISPUTED and reviewer.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单正在等待管理员裁决，暂不能审核交付记录",
            )

        claim_result = await self._db.execute(
            select(OrderClaim)
            .where(OrderClaim.id == claim_id, OrderClaim.order_id == order.id)
            .with_for_update()
        )
        claim = claim_result.scalar_one_or_none()
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="交付记录不存在",
            )
        if claim.dispute_pending or await self._has_pending_cancel_request(order_id=order.id, claim_id=claim.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该名额有待处理的取消协商或平台争议",
            )
        if claim.status != ClaimLifecycleStatus.DELIVERED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该记录不在待审核状态",
            )
        if claim.approved_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该记录已审核通过，等待自动结算",
            )
        if claim.settled_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该记录已结算，不能驳回",
            )

        if action == "reject":
            reason = (rejection_reason or "").strip()
            if len(reason) < 3:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="驳回原因至少需要 3 个字符",
                )
            # Clear only the rejected submission. Old proof files are removed
            # after commit so the booster can upload a fresh set safely.
            rejected_attachment_urls = [
                str(item.get("url"))
                for item in (claim.delivery_attachments or [])
                if isinstance(item, dict) and item.get("url")
            ]
            await self.reset_delivery_submission(claim, order, reason)

            await self._db.refresh(claim)
            result = await self._claim_view_with_user(claim, order)
            result["_rejected_attachment_urls"] = rejected_attachment_urls
            return result

        # 发布人自审固定结账金额（老板 2026-10-12 口径：审核时不能调节结单
        # 多少钱，只能固定结账钱）：非管理员审核一律忽略客户端传来的
        # 金额/扣除/备注，按「订单报酬-服务费」的固定净额结算；管理员兜底
        # 路径（派单台）仍可逐笔调节。
        if reviewer.role != UserRole.ADMIN:
            payout_amount = None
            deduction = None
            note = None

        if payout_amount is not None:
            cap = await self._payout_cap(order)
            if payout_amount > cap:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"到账金额不能超过订单报酬 {cap}",
                )

        # 炸单赔偿扣除校验
        compensation = _to_decimal(order.compensation_amount)
        if deduction is not None:
            deduct = _to_decimal(deduction)
            if compensation <= _ZERO:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该订单未设置炸单赔偿金，不能扣除",
                )
            if deduct < _ZERO or deduct > compensation:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"炸单赔偿扣除金额需在 0 ~ {compensation} 之间",
                )

        # AFTER_APPROVAL stores the review payout terms and starts the timer.
        # A later deposit upgrade may shorten the timer, but must not change
        # the concrete net payout or deduction approved by the reviewer.
        if await self._holds_after_approval(claim) and claim.settle_hours_snapshot > 0:
            approved_at = datetime.now(timezone.utc)
            claim.approved_at = approved_at
            tier_rate = None
            if payout_amount is None:
                from app.services import commission_service

                tier_rate = await commission_service.booster_fee_rate(
                    self._db, order, claim.booster_id
                )
            claim.approved_payout_amount = calculate_order_income(
                order, payout_amount, fee_rate=tier_rate
            )
            claim.approved_service_fee_amount = (
                max(_ZERO, _to_decimal(order.price) - claim.approved_payout_amount)
                if payout_amount is None else _ZERO
            )
            claim.approved_deduction = _to_decimal(deduction) if deduction is not None else _ZERO
            claim.approved_note = note.strip() if note and note.strip() else None
            claim.settlement_due_at = approved_at + timedelta(
                hours=max(int(claim.settle_hours_snapshot or 0), 0)
            )
            await self._db.flush()
            await self._db.refresh(claim)
            logger.info(
                "Order %s claim %s approved by user %s, payout held until %s",
                order_id,
                claim_id,
                reviewer.id,
                claim.settlement_due_at,
            )
            return await self._claim_view_with_user(claim, order)

        await self._settle_claim(
            order,
            claim,
            payout_amount=payout_amount,
            note=note,
            deduction=deduction,
        )
        await self._auto_complete_if_done(order)

        await self._db.flush()
        await self._db.refresh(order)
        await self._db.refresh(claim)

        logger.info(
            f"Order {order_id} claim {claim_id} reviewed (approve) by user {reviewer.id}"
        )

        return await self._claim_view_with_user(claim, order)

    async def confirm_order(
        self,
        order_id: int,
        user: User,
        payout_amount: Decimal | None = None,
        note: str | None = None,
    ) -> Order:
        """
        Boss confirms order completion (compat endpoint).

        Settles every DELIVERED claim of the order at full price (or the
        single claim with amount/note when provided), then runs the
        auto-completion check. Order-level delivery fields are no longer
        written; delivery lives on each claim.

        Args:
            order_id: int - Order ID to confirm.
            user: User confirming (must be order owner or admin).
            payout_amount: Decimal | None - 部分到账金额；缺省按订单全额结算。
            note: str | None - 打款备注，随钱包流水留存。

        Returns:
            Updated Order instance.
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

        if order.status not in (OrderStatus.PENDING, OrderStatus.LOCKED, OrderStatus.DELIVERED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单当前状态不允许确认完成",
            )

        if user.role != UserRole.ADMIN and order.user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有下单用户才能确认完成",
            )
        if user.role != UserRole.ADMIN:
            payout_amount = None
            note = None
        if await self._has_pending_cancel_request(order_id=order.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该订单有待处理的取消协商，请先完成协商后再确认",
            )

        delivered_result = await self._db.execute(
            select(OrderClaim)
            .where(
                OrderClaim.order_id == order.id,
                OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
                OrderClaim.dispute_pending.is_(False),
            )
            .order_by(OrderClaim.id.asc())
            .with_for_update()
        )
        delivered_claims = list(delivered_result.scalars().all())

        if not delivered_claims:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该订单没有待审核的交付记录",
            )

        # A claim snapped to AFTER_APPROVAL must first go through the review
        # path. The compatibility endpoint must never turn an unapproved hold
        # into an immediate payout.
        if any(
            claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
            and claim.approved_at is None
            for claim in delivered_claims
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该订单存在待审核的通过后结算记录，请先逐个审核",
            )
        # Claims approved by an older snapshot implementation may have an
        # approved_at but no concrete approved amount. Reject compatibility
        # confirmation rather than silently recalculating a different payout.
        if any(
            claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
            and claim.approved_at is not None
            and claim.approved_payout_amount is None
            for claim in delivered_claims
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该记录缺少已审核的到账金额，请逐个重新审核",
            )

        # An approved AFTER_APPROVAL claim has immutable review terms and a
        # fixed due time.  /confirm is a compatibility endpoint, not a way to
        # bypass that hold; reject early confirmations rather than settling it.
        now = datetime.now(timezone.utc)
        approved_claims = [
            claim
            for claim in delivered_claims
            if (
                claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
                and claim.approved_at is not None
            )
        ]
        for claim in approved_claims:
            if claim.settlement_due_at is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该记录缺少固定结算时间，请逐个重新审核",
                )
            due_at = claim.settlement_due_at
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=timezone.utc)
            else:
                due_at = due_at.astimezone(timezone.utc)
            if now < due_at:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该记录尚未到固定结算时间，请等待自动结算",
                )

        if payout_amount is not None:
            # Stored AFTER_APPROVAL claims ignore compatibility payload
            # overrides; only non-snapshot claims may use the old argument.
            if len(delivered_claims) - len(approved_claims) > 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="存在多个待审核记录，请逐个审核",
                )
            cap = await self._payout_cap(order)
            if delivered_claims and len(delivered_claims) > len(approved_claims) and payout_amount > cap:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"到账金额不能超过订单报酬 {cap}",
                )

        for claim in delivered_claims:
            # An already approved AFTER_APPROVAL claim has immutable review
            # terms. Ignore compatibility payload overrides for that claim and
            # settle with the stored amount, deduction, and note.
            if (
                claim.settlement_mode_snapshot == SETTLEMENT_MODE_AFTER_APPROVAL
                and claim.approved_at is not None
            ):
                claim_payout = claim.approved_payout_amount
                claim_deduction = claim.approved_deduction
                claim_note = claim.approved_note
                claim_fee = claim.approved_service_fee_amount
            else:
                claim_payout = payout_amount
                claim_deduction = None
                claim_note = note
                claim_fee = None
            await self._settle_claim(
                order,
                claim,
                payout_amount=claim_payout,
                note=claim_note,
                deduction=claim_deduction,
                fee_amount=claim_fee,
            )

        await self._auto_complete_if_done(order)

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(f"Order {order_id} confirmed by user {user.id}")

        return order

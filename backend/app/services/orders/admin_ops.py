"""订单修改、接单控制、删除、支付与退款。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from app.services.fund_lock_service import lock_fund_order
from app.services.order_attachments import owned_attachments
from app.services.orders.common import *  # noqa: F401,F403


class OrderAdminMixin:
    """订单修改、接单控制、删除、支付与退款。"""

    async def update_order(
        self,
        order_id: int,
        order_data: OrderUpdate,
        user: User,
    ) -> Order:
        """
        Update an order.

        Args:
            order_id: Order ID to update.
            order_data: Update data.
            user: User making the update.

        Returns:
            Updated Order instance.

        Raises:
            HTTPException: If order cannot be updated.
        """
        order = await lock_fund_order(self._db, order_id, [getattr(order_data, "designated_booster_id", None)])
        if order is None:
            raise HTTPException(404, "订单不存在")

        # Only pending orders can be updated
        if order.status != OrderStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有待接单的订单才能修改",
            )
        has_claim = await self._db.scalar(
            select(OrderClaim.id)
            .where(
                OrderClaim.order_id == order.id,
                OrderClaim.status != ClaimLifecycleStatus.CANCELLED,
            )
            .limit(1)
        )
        if int(order.claimed_count or 0) > 0 or has_claim is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单已有接单记录，不能修改",
            )

        # Access control
        if user.role != UserRole.ADMIN and order.user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有订单创建者才能修改订单",
            )

        # Update fields
        update_data = order_data.model_dump(exclude_unset=True)
        if "attachments" in update_data:
            update_data["attachments"] = await owned_attachments(self._db, order_data.attachments, order.user_id)
        if user.role != UserRole.ADMIN:
            update_data.pop("service_fee_enabled", None)
            update_data.pop("service_fee_rate", None)
        # 指定派单单人单：v1 不支持改派，也不允许把名额改回多人（含显式 None，
        # 它会被下游 setattr 成 NULL 触发 CHECK 约束）。
        if (
            order.designated_booster_id is not None
            and "max_claims" in update_data
            and update_data["max_claims"] != 1
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="指定派单只能保留 1 个接单名额",
            )
        non_nullable_fields = (
            "price",
            "max_claims",
            "game_name",
            "current_rank",
            "target_rank",
            "require_delivery_image",
            "priority",
        )
        if any(update_data[k] is None for k in non_nullable_fields if k in update_data):
            raise HTTPException(422, "必填字段不能为空")
        new_price = update_data.get("price", order.price)
        new_limit = update_data.get("max_claims", order.max_claims)
        if (new_price, new_limit) != (order.price, order.max_claims):
            if (order.order_source != "CUSTOM" or order.coupon_id or order.claimed_count
                    or order.is_archived or order.claim_status == ClaimStatus.CLOSED):
                raise HTTPException(409, "仅未接单的开放自定义无券订单可修改价格和名额")
            if await self._publisher_requires_escrow(order):
                held = await self._publisher_escrow_held(order)
                difference = new_price * new_limit - held
                if difference > _ZERO:
                    wallets = get_wallet_service(self._db)
                    wallet = await wallets.get_or_create_wallet(order.user_id)
                    await wallets.hold_escrow(wallet, amount=difference, order_id=order.id)
                elif difference < _ZERO:
                    await self.release_escrow(order, requested=-difference, reason="修改订单退回差额")
        if "game_password" in update_data:
            update_data["game_password"] = encrypt_text(update_data["game_password"])
        if "description" in update_data and "intro" not in update_data:
            update_data["intro"] = update_data["description"]
        if update_data.get("title"):
            title_rules = await get_order_title_replacements(self._db)
            update_data["title"] = apply_title_replacements(
                update_data["title"], title_rules
            )

        game: Game | None = None
        if "game_id" in update_data or "game_name" in update_data:
            game = await self._resolve_game(
                game_id=update_data.get("game_id", order.game_id),
                game_name=update_data.get("game_name", order.game_name),
            )
            if game is not None:
                update_data["game_id"] = game.id
                update_data["game_name"] = game.name

        rebuild_ai_tags = any(
            key in update_data
            for key in ("game_id", "game_name", "current_rank", "target_rank", "service_type", "server", "ai_tags")
        )
        if rebuild_ai_tags:
            current_rank = update_data.get("current_rank", order.current_rank)
            target_rank = update_data.get("target_rank", order.target_rank)
            service_type = update_data.get("service_type", order.service_type)
            server = update_data.get("server", order.server)
            ai_tags_input = update_data.get("ai_tags", order.ai_tags)
            if game is None and (order.game_id is not None or order.game_name):
                game = await self._resolve_game(
                    game_id=order.game_id,
                    game_name=order.game_name,
                )
            if game is not None and service_type:
                self._validate_service_type(game, service_type)
            update_data["ai_tags"] = self._build_ai_tags(
                existing=ai_tags_input,
                game=game,
                server=server,
                service_type=service_type,
                current_rank=current_rank,
                target_rank=target_rank,
                role=self._extract_ai_detail_value(ai_tags_input, "role"),
                requirements=self._extract_ai_detail_requirements(ai_tags_input),
            )

        # 服务费逐单字段（任何发布者身份一致）：后台总开关关闭时按当前全局
        # 重新烙盘；开启后开+手填=手填值、开+未填=全局、逐单关=不收取。
        # 两个字段都不传时下方循环不会碰到费率，值保持不变。
        if "service_fee_enabled" in update_data or "service_fee_rate" in update_data:
            # 开关/费率组合解析（两个字段都不传时下方循环不会碰到费率）：
            # 后台总开关关闭=按当前全局重新烙盘；开启后开+手填=手填值、开+未填=全局、逐单关=不收取
            update_data["service_fee_rate"] = await self._resolve_order_service_fee(
                update_data.get("service_fee_enabled"),
                update_data.get("service_fee_rate"),
            )
            update_data["service_fee_source"] = await self._resolve_order_service_fee_source(
                update_data.get("service_fee_enabled"), order_data.service_fee_rate,
            )
            update_data.pop("service_fee_enabled", None)

        if "payout_delay_days" in update_data or "payout_delay_hours" in update_data:
            from app.schemas.order import DEFAULT_PAYOUT_DELAY_DAYS

            merged_days = (
                update_data["payout_delay_days"]
                if "payout_delay_days" in update_data
                else order.payout_delay_days
            )
            merged_hours = (
                update_data["payout_delay_hours"]
                if "payout_delay_hours" in update_data
                else order.payout_delay_hours
            )
            if merged_days is None and merged_hours is None:
                update_data["payout_delay_days"] = DEFAULT_PAYOUT_DELAY_DAYS
                update_data["payout_delay_hours"] = 0
            elif (merged_days or 0) <= 0 and (merged_hours or 0) <= 0:
                raise HTTPException(
                    status_code=422,
                    detail=f"到账时效需至少设置天数或小时数中的一项（不填按默认 {DEFAULT_PAYOUT_DELAY_DAYS} 天）",
                )

        for field, value in update_data.items():
            if hasattr(order, field):
                setattr(order, field, value)

        await self._db.flush()
        await self._db.refresh(order)

        logger.info(f"Order {order_id} updated by user {user.id}")

        return order

    async def claim_control(self, order_id: int, action: str, admin: User) -> Order:
        if admin.role != UserRole.ADMIN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有管理员才能操作抢单控制")
        order = await lock_fund_order(self._db, order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="订单不存在")
        actions = {"pause": ClaimStatus.PAUSED, "resume": ClaimStatus.OPEN, "close": ClaimStatus.CLOSED}
        if action not in actions and action != "archive":
            raise HTTPException(status_code=400, detail="不支持的抢单操作")
        if action in ("resume", "pause") and (order.is_archived or order.claim_status == ClaimStatus.CLOSED):
            raise HTTPException(409, "已退还未接名额托管的订单不能重新开放")
        if action == "archive": order.is_archived = True
        else:
            if action == "resume" and order.claimed_count >= order.max_claims:
                order.claim_status = ClaimStatus.FULL
            else: order.claim_status = actions[action]
        if action in ("close", "archive"):
            await self._auto_complete_if_done(order)
        await self._db.flush(); await self._db.refresh(order)
        return order

    async def delete_order(self, order_id: int, admin: User) -> None:
        if admin.role != UserRole.ADMIN:
            raise HTTPException(status_code=403, detail="只有管理员才能删除订单")
        order = await lock_fund_order(self._db, order_id)
        if order is None: raise HTTPException(status_code=404, detail="订单不存在")
        if order.claimed_count or order.booster_id or order.payment_status != PaymentStatus.UNPAID or order.status != OrderStatus.PENDING:
            raise HTTPException(status_code=409, detail="订单已有业务记录，不能物理删除")
        if await self._db.scalar(select(Order.id).where(Order.source_order_id == order.id).limit(1)):
            raise HTTPException(status_code=409, detail="该订单已被续单关联，不能物理删除")
        # 删除前把发布人托管全额退回（钱包流水 order_id 随外键置空）
        await self.release_all_escrow(order, reason="订单删除，托管解冻")
        await self._db.delete(order); await self._db.flush()

    async def refund_order(self, order_id: int, admin: User) -> Order:
        """Admin refund: PAID -> REFUNDED. Order must be CANCELLED or DISPUTED."""
        if admin.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有管理员才能退款",
            )

        order = await lock_fund_order(self._db, order_id)
        if order is None:
            raise HTTPException(404, "订单不存在")

        if order.payment_status != PaymentStatus.PAID:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有已支付的订单才能退款",
            )

        if order.status not in (OrderStatus.CANCELLED, OrderStatus.DISPUTED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有已取消或争议中的订单才能退款",
            )

        if order.status == OrderStatus.DISPUTED:
            order = await self._cancel_order_locked(order, reason="订单退款，托管解冻")
            order.payment_status = PaymentStatus.REFUNDED
        else:
            order.payment_status = PaymentStatus.REFUNDED
            # 退款路径：发布人当前持有的托管一并退回
            released = await self.release_all_escrow(order, reason="订单退款，托管解冻")
            if released > _ZERO:
                logger.info(
                    "Order %s refunded, released escrow %s back to publisher %s",
                    order.id, released, order.user_id,
                )
        await self._db.flush()
        await self._db.refresh(order)
        return order

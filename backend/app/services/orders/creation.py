"""发单：自定义订单、服务卡订单、AI 需求解析与字段归一化。

由 app/services/order_service.py 机械拆分（方法体未改动）。
"""

from sqlalchemy.exc import IntegrityError

from app.schemas.checkout import CheckoutConfirmation
from app.services.checkout_service import verify_quote
from app.services.fund_lock_service import lock_fund_users
from app.services.order_attachments import owned_attachments
from app.services.orders.common import *  # noqa: F401,F403
from app.services.work_availability_service import ensure_accepting_now


class OrderCreationMixin:
    """发单：自定义订单、服务卡订单、AI 需求解析与字段归一化。"""

    async def _validate_source_order(self, source_order_id: int | None, user: User, checkout, order_source="CUSTOM") -> None:
        if source_order_id is None:
            return
        # Ownership/source are immutable; the new order's FK handles a concurrent
        # physical deletion. Do not invert the user -> wallet -> FK parent locks.
        with self._db.no_autoflush:
            source = (await self._db.execute(select(Order.user_id, Order.order_source).where(Order.id == source_order_id))).one_or_none()
        if source is None:
            raise HTTPException(404, detail={"code": "reorder_source_not_found", "message": "原订单不存在，请重新选择订单。"})
        if source.user_id != user.id:
            raise HTTPException(403, detail={"code": "reorder_source_forbidden", "message": "只能关联自己发布的原订单。"})
        if checkout is None:
            raise HTTPException(409, detail={"code": "reorder_confirmation_required", "message": "请核对当前价格与接单达人，再确认发布续单。"})
        if source.order_source in ("PRODUCT", "SERVICE") and source.order_source != order_source:
            raise HTTPException(409, detail={"code": "reorder_source_type_changed", "message": "请进入原商品或达人服务页面，按当前报价重新确认续单。"})

    async def _flush_created_order(self, source_order_id: int | None) -> None:
        try:
            await self._db.flush()
        except IntegrityError as error:
            if source_order_id is not None and getattr(error.orig, "args", [None])[0] == 1452 and "fk_orders_source_order" in str(error.orig):
                raise HTTPException(409, detail={"code": "reorder_source_deleted", "message": "原订单已删除，请重新选择订单并确认下单。"}) from error
            raise

    async def analyze_requirement(
        self,
        text: str,
        llm_service: LLMService,
    ) -> dict[str, Any]:
        """
        Analyze user requirement and build ai_tags-compatible result.
        """
        result = await llm_service.analyze_requirement(text)
        if result.get("is_risky", False):
            return result

        game = await self._resolve_game(
            game_name=result.get("game_name"),
            text=text,
        )
        service_type = self._infer_service_type(
            description=text,
            game=game,
            extracted_service_type=result.get("service_type"),
        )
        server = self._normalize_server_for_game(
            server=result.get("server"),
            game=game,
        )
        ai_tags = self._build_ai_tags(
            existing=result.get("ai_tags"),
            game=game,
            server=server,
            service_type=service_type,
            current_rank=result.get("current_rank"),
            target_rank=result.get("target_rank"),
            role=result.get("role"),
            requirements=self._normalize_requirements(result.get("requirements")),
        )

        return {
            "game_id": game.id if game is not None else None,
            "game_name": game.name if game is not None else result.get("game_name"),
            "current_rank": result.get("current_rank"),
            "target_rank": result.get("target_rank"),
            "price": result.get("price"),
            "role": result.get("role"),
            "server": server,
            "service_type": service_type,
            "ai_tags": ai_tags,
            "is_risky": result.get("is_risky", False),
        }

    async def _infer_designated_from_title(
        self, title: str | None, publisher: User
    ) -> int | None:
        """旧客户端兜底：标题写成「指定<打手昵称>」却没带 designated_booster_id。

        背景（2026-11-24）：续单自 2026-10-04（``311596e``）起就会把标题改成
        「指定<原打手昵称>」，但指定派单字段要到 2026-11-17（``ddfa754``）才有。
        跑着旧 chunk 的客户端（微信 XWEB 长驻页面）继续发单时，标题说「指定某某」，
        实际却是公开单，全站打手都能看见并接单。生产实测 11-14~11-16 的「指定X」
        标题单 100% 漏指定（144/144、157/157、133/133）。

        判据刻意收得很紧，避免误伤正常标题（如「指定派单测试订单」）：
        - 只认「指定」二字开头的标题，且「指定」后面的部分**完整等于**某个用户名；
        - ``users.username`` 唯一，所以不存在歧义；
        - 名字对上了但对方不能接（自己/管理员/停用/停接/被拉黑）时**直接 400**，
          绝不静默退回公开单——那样等于让「指定单」变成全站可见，正是要修的 bug。
        """
        if not title:
            return None
        stripped = title.strip()
        if not stripped.startswith("指定"):
            return None
        candidate_name = stripped[len("指定"):].strip()
        if not candidate_name:
            return None
        result = await self._db.execute(
            select(User).where(User.username == candidate_name)
        )
        candidate = result.scalar_one_or_none()
        if candidate is None:
            # 标题里的名字不对应任何账号：保持公开单行为（可能是手写标题）。
            return None
        if candidate.id == publisher.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单标题指定了自己，请改用「指定接单」选择其他打手",
            )
        if candidate.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单标题不能指定管理员，请选择普通打手",
            )
        if not candidate.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="标题指定的用户已被停用",
            )
        await ensure_accepting_now(self._db, candidate, status_code=400, restricted_detail="标题指定的用户当前不可接单")
        if await is_user_blacklisted(self._db, publisher.id, candidate.id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="标题指定的用户在你的黑名单中",
            )
        logger.info(
            "inferred designated booster from title: title=%r publisher=%s target=%s",
            stripped,
            publisher.id,
            candidate.id,
        )
        return int(candidate.id)

    async def create_order(
        self,
        order_data: OrderCreate,
        user: User,
        *,
        enforce_publish_permission: bool = True,
        checkout: CheckoutConfirmation | None = None,
        source_fields: dict[str, Any] | None = None,
    ) -> Order:
        """
        Create a new order for a user.

        Args:
            order_data: Validated order creation data.
            user: User creating the order.

        Returns:
            Created Order instance.

        Raises:
            HTTPException: If the user cannot escrow the order amount.

        Notes:
            - 任何活跃用户均可发单。ADMIN（平台单）不冻结资金；
            - 非管理员发布时托管 price × max_claims：发布人可用余额
              减少、冻结余额增加（ESCROW_HOLD），余额不足返回 400。
            - 发单权限按全站开关计算：publish_banned=true 的非管理员一律 403；
              全站 required=true 时还需 can_publish=true（已开通），false 时
              未封禁的非管理员都可发单；ADMIN 不受这些限制。
            - 服务费费率（百分比）仅 ADMIN 可设置，非管理员传入也被忽略
              （按平台默认费率结算，打手入账 = price × (1 - 有效费率)）。
        """
        funding_users = [user.id, order_data.designated_booster_id]
        if order_data.designated_booster_id is None and order_data.checkout is None and checkout is None:
            title = (order_data.title or "").strip()
            if title.startswith("指定") and title[2:].strip():
                with self._db.no_autoflush:
                    funding_users.append(await self._db.scalar(select(User.id).where(User.username == title[2:].strip())))
        await lock_fund_users(self._db, funding_users)
        await self._validate_source_order(order_data.source_order_id, user, order_data.checkout or checkout,
                                          (source_fields or {}).get("order_source", "CUSTOM"))
        # 站点设置只读一次：既用于发单权限总开关，也用于后面的标题替换规则。
        setting = await get_or_create_site_setting(self._db)
        required = bool(setting.publish_permission_required)
        # 老板购买平台商品（create_product_order）不走发单权限：那是买东西，
        # 不是往大厅发自定义需求。
        if enforce_publish_permission and user.role != UserRole.ADMIN and not can_publish_effective(
            user, required=required
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=publish_forbidden_detail(user, required=required),
            )
        game = await self._resolve_game(
            game_id=order_data.game_id,
            game_name=order_data.game_name,
        )
        current_rank = (
            order_data.current_rank
            or self._extract_ai_detail_value(order_data.ai_tags, "current_rank")
            or "未指定"
        )
        target_rank = (
            order_data.target_rank
            or self._extract_ai_detail_value(order_data.ai_tags, "target_rank")
            or "未指定"
        )
        game_name = order_data.game_name or (game.name if game is not None else None)
        if not game_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="游戏名称不能为空",
            )

        service_type = order_data.service_type or self._extract_ai_root_value(order_data.ai_tags, "service_type")
        server = order_data.server or self._extract_ai_root_value(order_data.ai_tags, "server")
        if game is not None and service_type:
            self._validate_service_type(game, service_type)

        ai_tags = self._build_ai_tags(
            existing=order_data.ai_tags,
            game=game,
            server=server,
            service_type=service_type,
            current_rank=current_rank,
            target_rank=target_rank,
            role=order_data.role,
            requirements=self._extract_ai_detail_requirements(order_data.ai_tags),
        )

        # 指定派单：扣托管（或落单）前先确认目标用户当前真的能接这一单。
        # 任何一条不满足都直接 400，不产生订单与资金流水残留。
        designated_booster_id = order_data.designated_booster_id
        inferred_designation = False
        if designated_booster_id is None and order_data.checkout is None and checkout is None:
            designated_booster_id = await self._infer_designated_from_title(
                order_data.title, user
            )
            # 标题推断出来的指定单一律按单人名额处理：旧客户端可能把
            # max_claims 填成多人，而 orders 表有 CHECK 约束保证指定单只有 1 人。
            inferred_designation = designated_booster_id is not None
        await lock_fund_users(self._db, [user.id, designated_booster_id])
        if designated_booster_id is not None:
            designated_result = await self._db.execute(
                select(User).where(User.id == designated_booster_id).with_for_update()
                .execution_options(populate_existing=True)
            )
            designated_booster = designated_result.scalar_one_or_none()
            if designated_booster is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="指定用户不存在",
                )
            if designated_booster.id == user.id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="不能指定自己",
                )
            if designated_booster.role == UserRole.ADMIN:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="不能指定管理员",
                )
            if designated_booster.role != UserRole.BOOSTER:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="只能指定打手",
                )
            if not designated_booster.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该用户已被停用",
                )
            await ensure_accepting_now(self._db, designated_booster, status_code=400, restricted_detail="该用户当前不可接单")
            if await is_user_blacklisted(
                self._db, user.id, designated_booster.id
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该用户在你的黑名单中",
                )

        # 指定派单固定 1 个名额：显式指定时 schema 已校验，标题推断出来的这
        # 条路径没有经过 schema，这里补一道，避免撞 CHECK 约束直接 500。
        max_claims = 1 if inferred_designation else order_data.max_claims

        # 非管理员发单需托管 price × max_claims；先校验余额再落单，
        # 不足直接 400（不产生订单残留）。
        escrow_required: Decimal | None = None
        publisher_wallet = None
        # 优惠券：平台补贴优惠部分，老板只冻结差价（见 marketing_service）
        coupon = None
        coupon_discount = Decimal("0.00")
        coupon_id = getattr(order_data, "coupon_id", None)
        if user.role != UserRole.ADMIN:
            escrow_required = _to_decimal(order_data.price) * int(max_claims)
            if coupon_id is not None:
                from app.services import marketing_service

                coupon, coupon_discount = await marketing_service.reserve_for_order(
                    self._db,
                    user,
                    coupon_id,
                    scope=marketing_service.scope_for_source((source_fields or {}).get("order_source")),
                    total=escrow_required,
                )
            payable = escrow_required - coupon_discount
            if checkout:
                verify_quote(checkout, Decimal(source_fields["sku_snapshot"]["unit_price"]), payable)
            elif order_data.checkout:
                verify_quote(order_data.checkout, order_data.price, payable)
            wallet_service = get_wallet_service(self._db)
            publisher_wallet = await wallet_service.get_or_create_wallet(user.id)
            publisher_wallet = await wallet_service._lock_wallet(publisher_wallet.id)
            if _to_decimal(publisher_wallet.available_balance) < payable:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"余额不足以托管该订单（需 ¥{payable}）",
                )
        elif coupon_id is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="管理员发单不走托管，不能使用优惠券"
            )
        elif order_data.checkout:
            verify_quote(order_data.checkout, order_data.price, Decimal("0"))

        fee_enabled = order_data.service_fee_enabled if user.role == UserRole.ADMIN else None
        fee_rate = order_data.service_fee_rate if user.role == UserRole.ADMIN else None
        title_rules = normalize_rules(setting.order_title_replacements)
        order = Order(
            user_id=user.id,
            source_order_id=order_data.source_order_id,
            requires_escrow=user.role != UserRole.ADMIN,
            game_id=game.id if game is not None else order_data.game_id,
            game_name=game.name if game is not None else game_name,
            current_rank=current_rank,
            target_rank=target_rank,
            price=order_data.price,
            price_min=order_data.price_min or order_data.price,
            price_max=order_data.price_max or order_data.price,
            title=apply_title_replacements(order_data.title, title_rules),
            intro=(
                (order_data.intro or order_data.description or "").strip() or None
            ),
            description=(
                (order_data.description or order_data.intro or "").strip() or None
            ),
            max_claims=max_claims,
            designated_booster_id=designated_booster_id,
            claim_status=ClaimStatus.OPEN,
            deadline=order_data.deadline,
            attachments=await owned_attachments(self._db, order_data.attachments, user.id) or None,
            # 需求描述自 2026-10-19 起可选：空串归一为 NULL，
            # 避免列表卡片拿到 "" 却又不回退到 AI 摘要/标题
            description_raw=(
                (order_data.description_raw or "").strip() or None
            ),
            description_ai=order_data.description_ai,
            ai_tags=ai_tags,
            game_account=order_data.game_account,
            game_password=encrypt_text(order_data.game_password),
            service_type=service_type,
            server=server,
            priority=order_data.priority,
            notes=order_data.notes,
            boss_contact=order_data.boss_contact,
            compensation_amount=await self._resolve_compensation(order_data.compensation_amount),
            payout_delay_days=order_data.payout_delay_days,
            payout_delay_hours=order_data.payout_delay_hours,
            require_delivery_image=bool(order_data.require_delivery_image),
            # 新订单在服务端按后台逐单服务费开关解析费率并烙盘；
            # 总开关关闭时一律按全局费率（任何发布者身份都一样）。
            service_fee_rate=await self._resolve_order_service_fee(
                fee_enabled, fee_rate
            ),
            service_fee_source=await self._resolve_order_service_fee_source(
                fee_enabled, fee_rate
            ),
            status=OrderStatus.PENDING,
        )
        # 订单来源字段（平台商品 / 服务卡）：order_source、product_id、sku_id、sku_snapshot
        for field_name, field_value in (source_fields or {}).items():
            setattr(order, field_name, field_value)

        self._db.add(order)
        await self._flush_created_order(order_data.source_order_id)

        # 托管冻结（非管理员发布人）；hold_escrow 内部带行锁二次校验。
        # 用券时老板只冻结差价，优惠部分由平台补贴进同一单的托管。
        if escrow_required is not None:
            payable = escrow_required - coupon_discount
            if payable > Decimal("0"):
                await wallet_service.hold_escrow(
                    publisher_wallet, amount=payable, order_id=order.id
                )
            if coupon is not None:
                from app.services import marketing_service

                await marketing_service.attach_to_order(self._db, coupon, order, coupon_discount)

        await self._db.refresh(order)

        logger.info(f"Created order {order.id} for user {user.id}")

        return order

    async def create_service_order(
        self,
        service: BoosterService,
        payload: BoosterServiceOrderCreate,
        current_user: User,
    ) -> Order:
        """
        Create a designated order awaiting the service owner's acceptance.

        老板端（2026-11-29）：老板和打手都能从服务卡下单。非管理员下单时
        价格由服务端按服务卡单价计算（不信任客户端传入的 price），并从
        余额托管扣款；管理员下单沿用原逻辑（可改价、不托管）。
        """

        await self._validate_source_order(payload.source_order_id, current_user, payload.checkout, "SERVICE")
        if current_user.id == service.booster_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能下单自己的服务",
            )

        if not service.is_available or getattr(service, "moderation_hidden", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该服务已下架",
            )

        await lock_fund_users(self._db, [current_user.id, service.booster_id])

        # Check present availability before charging the buyer. No quota is
        # consumed until the booster confirms through accept_order.
        booster_result = await self._db.execute(
            select(User).where(User.id == service.booster_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        booster = booster_result.scalar_one_or_none()
        if booster is None or not booster.is_active or booster.role != UserRole.BOOSTER or getattr(booster, "profile_hidden", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该服务的代练已不可用",
            )

        await ensure_accepting_now(self._db, booster, status_code=400, restricted_detail="该打手当前不可接单")
        if await is_user_blacklisted(self._db, current_user.id, booster.id, for_update=True):
            raise HTTPException(403, ACCEPT_BLOCKED_DETAIL)
        await self._daily_accept_gate(booster.id)

        active_count = await self._active_claim_count(booster.id)
        limit = await self._global_quota_limit()
        if limit <= active_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"当前同时接单数已达上限（{active_count}/{limit}），请先完成现有订单",
            )

        current_rank = (
            payload.current_rank
            or self._extract_ai_detail_value(payload.ai_tags, "current_rank")
            or "未指定"
        )
        target_rank = (
            payload.target_rank
            or self._extract_ai_detail_value(payload.ai_tags, "target_rank")
            or "未指定"
        )
        server = payload.server or self._extract_ai_root_value(payload.ai_tags, "server")
        ai_tags = self._build_ai_tags(
            existing=payload.ai_tags,
            game=service.game,
            server=server,
            service_type=service.service_type,
            current_rank=current_rank,
            target_rank=target_rank,
            role=self._extract_ai_detail_value(payload.ai_tags, "role"),
            requirements=self._extract_ai_detail_requirements(payload.ai_tags),
        )

        is_admin_buyer = current_user.role == UserRole.ADMIN
        if is_admin_buyer:
            from app.services.admin_security import admin_role

            if admin_role(current_user) not in ("SUPER_ADMIN", "OPERATOR"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="当前管理员岗位没有发单权限",
                )
        price = payload.price if is_admin_buyer else None
        if price is None:
            # 按单计价的服务卡固定 1 单；按小时计价按预估时长
            estimated_hours = (
                Decimal("1")
                if service.price_unit == "ORDER"
                else (payload.estimated_hours or Decimal("1"))
            )
            # Minimum billable duration matches the service-card input contract.
            if service.price_unit != "ORDER" and (
                estimated_hours < SERVICE_ORDER_MIN_HOURS
                or (estimated_hours / SERVICE_ORDER_HOUR_STEP)
                != (estimated_hours / SERVICE_ORDER_HOUR_STEP).to_integral_value()
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="预估时长至少 1 小时，且按 0.5 小时递增",
                )
            price = (service.price_per_hour * estimated_hours).quantize(Decimal("0.01"))
        if _to_decimal(price) <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="订单金额必须大于 0",
            )

        coupon = None
        coupon_discount = Decimal("0.00")
        if payload.coupon_id is not None:
            if is_admin_buyer:
                raise HTTPException(400, "管理员发单不走托管，不能使用优惠券")
            from app.services import marketing_service
            coupon, coupon_discount = await marketing_service.reserve_for_order(
                self._db, current_user, payload.coupon_id, scope=marketing_service.SCOPE_SERVICE,
                total=_to_decimal(price),
            )
        payable = _to_decimal(price) - coupon_discount
        verify_quote(payload.checkout, service.price_per_hour, payable)
        buyer_wallet = None
        if not is_admin_buyer:
            wallet_service = get_wallet_service(self._db)
            buyer_wallet = await wallet_service.get_or_create_wallet(current_user.id)
            buyer_wallet = await wallet_service._lock_wallet(buyer_wallet.id)
            if _to_decimal(buyer_wallet.available_balance) < payable:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"余额不足以托管该订单（需 ¥{payable}）",
                )

        title_rules = await get_order_title_replacements(self._db)
        generated_title = (
            f"{service.game.name} {service.service_type}单".strip()
            if service.service_type
            else f"{service.game.name} 服务单"
        )
        order = Order(
            user_id=current_user.id,
            source_order_id=payload.source_order_id,
            requires_escrow=not is_admin_buyer,
            designated_booster_id=service.booster_id,
            game_id=service.game_id,
            service_id=service.id,
            game_name=service.game.name,
            current_rank=current_rank,
            target_rank=target_rank,
            price=price,
            status=OrderStatus.PENDING,
            claim_status=ClaimStatus.OPEN,
            deadline=datetime.now(timezone.utc) + timedelta(minutes=30),
            # 服务卡订单没有标题输入框，按「游戏 + 服务类型」自动生成：
            # 标题自 2026-10-19 起必填，不生成会留下永远没有标题的订单。
            title=apply_title_replacements(generated_title, title_rules),
            description_raw=payload.description_raw,
            description_ai=payload.description_ai,
            ai_tags=ai_tags,
            game_account=payload.game_account,
            game_password=encrypt_text(payload.game_password),
            service_type=service.service_type,
            server=server,
            priority=0,
            notes=payload.notes,
            # 服务卡订单同样按后台全局服务费费率烙盘（2026-10-11：此前漏了
            # 费率解析，服务卡订单从不收服务费）。服务卡没有逐单字段，
            # 总开关开/关都一律沿用全局费率。
            service_fee_rate=await self._resolve_order_service_fee(None, None),
            service_fee_source=await self._resolve_order_service_fee_source(None, None),
            max_claims=1,
            claimed_count=0,
            compensation_amount=await self._resolve_compensation(None),
            order_source="SERVICE",
        )

        self._db.add(order)
        await self._flush_created_order(payload.source_order_id)

        if buyer_wallet is not None:
            if payable > Decimal("0"):
                await wallet_service.hold_escrow(
                    buyer_wallet, amount=payable, order_id=order.id
                )
            if coupon is not None:
                await marketing_service.attach_to_order(self._db, coupon, order, coupon_discount)

        # A claim (and its quota/deposit obligations) is created only when the
        # booster explicitly accepts through the normal accept_order gates.
        await self._db.refresh(order)

        logger.info(
            "Created pending service order %s from service %s for user %s",
            order.id,
            service.id,
            current_user.id,
        )

        return order

    async def _resolve_game(
        self,
        game_id: int | None = None,
        game_name: str | None = None,
        text: str | None = None,
    ) -> Game | None:
        if game_id is not None:
            result = await self._db.execute(
                select(Game).where(Game.id == game_id)
            )
            game = result.scalar_one_or_none()
            if game is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="游戏不存在",
                )
            return game

        if game_name:
            result = await self._db.execute(
                select(Game)
                .where(
                    or_(
                        Game.name == game_name,
                        Game.english_name == game_name,
                        Game.name.like(f"%{escape_like(game_name)}%"),
                        Game.english_name.like(f"%{escape_like(game_name)}%"),
                    )
                )
                .order_by(func.length(Game.name).desc(), Game.id.asc())
                .limit(1)
            )
            game = result.scalar_one_or_none()
            if game is not None:
                return game

        if text:
            result = await self._db.execute(
                select(Game).where(Game.is_active.is_(True)).order_by(func.length(Game.name).desc(), Game.id.asc())
            )
            games = list(result.scalars().all())
            lowered_text = text.lower()
            for game in games:
                english_name = (game.english_name or "").lower()
                if game.name in text or (english_name and english_name in lowered_text):
                    return game

        return None

    def _validate_service_type(self, game: Game, service_type: str) -> None:
        service_types = game.service_template.get("service_types", [])
        if service_types and service_type not in service_types:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="服务类型不属于该游戏模板",
            )

    def _infer_service_type(
        self,
        description: str,
        game: Game | None,
        extracted_service_type: str | None,
    ) -> str | None:
        if game is None:
            return extracted_service_type

        service_types = game.service_template.get("service_types", [])
        if extracted_service_type and extracted_service_type in service_types:
            return extracted_service_type

        for service_type in service_types:
            if service_type in description:
                return service_type

        return service_types[0] if service_types else extracted_service_type

    def _normalize_server_for_game(
        self,
        server: str | None,
        game: Game | None,
    ) -> str | None:
        if server is None or game is None:
            return server

        servers = game.service_template.get("servers", [])
        if not servers:
            return server

        for candidate in servers:
            if server == candidate or server in candidate or candidate in server:
                return candidate

        return server

    def _build_ai_tags(
        self,
        existing: dict[str, Any] | None,
        game: Game | None,
        server: str | None,
        service_type: str | None,
        current_rank: str | None,
        target_rank: str | None,
        role: str | None,
        requirements: list[str],
    ) -> dict[str, Any] | None:
        if (
            existing is None
            and game is None
            and server is None
            and service_type is None
            and current_rank is None
            and target_rank is None
            and role is None
            and not requirements
        ):
            return None

        ai_tags: dict[str, Any] = dict(existing or {})
        if game is not None:
            ai_tags["game_id"] = game.id
        elif "game_id" not in ai_tags:
            ai_tags["game_id"] = None

        if server is not None:
            ai_tags["server"] = server
        if service_type is not None:
            ai_tags["service_type"] = service_type

        detail = dict(ai_tags.get("detail") or {})
        if current_rank is not None:
            detail["current_rank"] = current_rank
        if target_rank is not None:
            detail["target_rank"] = target_rank
        if role is not None:
            detail["role"] = role
        detail["requirements"] = requirements
        ai_tags["detail"] = detail
        return ai_tags

    @staticmethod
    def _extract_ai_root_value(ai_tags: dict[str, Any] | None, key: str) -> str | None:
        if not ai_tags:
            return None
        value = ai_tags.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _extract_ai_detail_value(ai_tags: dict[str, Any] | None, key: str) -> str | None:
        if not ai_tags:
            return None
        detail = ai_tags.get("detail")
        if not isinstance(detail, dict):
            return None
        value = detail.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _extract_ai_detail_requirements(self, ai_tags: dict[str, Any] | None) -> list[str]:
        if not ai_tags:
            return []
        detail = ai_tags.get("detail")
        if not isinstance(detail, dict):
            return []
        return self._normalize_requirements(detail.get("requirements"))

    @staticmethod
    def _normalize_requirements(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            cleaned = value.strip()
            return [cleaned] if cleaned else []
        if isinstance(value, list):
            requirements: list[str] = []
            for item in value:
                cleaned = str(item).strip()
                if cleaned:
                    requirements.append(cleaned)
            return requirements
        cleaned = str(value).strip()
        return [cleaned] if cleaned else []

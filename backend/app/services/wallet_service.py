"""
Wallet service module.
Business logic for wallet balances, ledger entries and withdrawals.

All balance mutations go through WalletService so every change:
1. Locks the wallet row with SELECT ... FOR UPDATE (serializes concurrent
   mutations on the same wallet).
2. Computes balance_before / balance_after.
3. Inserts a ledger row into wallet_transactions.
4. Updates the wallet balances.

Amounts are always decimal.Decimal - never float.

Sign convention for WalletTransaction.amount:
- positive = money entering the wallet (available balance increases),
- negative = money leaving the wallet (available balance decreases).
balance_before / balance_after always snapshot available_balance.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import noload

from app.core.money import MAX_WITHDRAWAL_AMOUNT, is_whole_yuan, resolve_service_fee_rate
from app.core.product_time import product_local_date, product_noon_utc, product_wall_text
from app.models.order import Order
from app.models.recharge import RechargeOrder, RechargeStatus
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from app.models.withdrawal import WithdrawalChannel, WithdrawalRequest, WithdrawalStatus
from app.models.withdrawal_rule import WithdrawalRefreshMode
from app.services.fund_lock_service import lock_fund_users
from app.services.withdrawal_channel_service import ensure_channel_enabled
from app.services.withdrawal_rule_service import get_or_create_withdrawal_rule_setting
from app.services import wallet_summary_cache

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")


@dataclass(frozen=True)
class WithdrawalQuota:
    """某用户在当前刷新规则下能否提现。

    next_refresh_at 是 naive UTC；None = 当前有机会且为滚动模式
    （下次取决于何时提现）。
    """

    available: bool
    mode: WithdrawalRefreshMode
    interval_hours: int
    next_refresh_at: datetime | None
    withdrawal_fee_rate: Decimal = _ZERO


def _to_decimal(value: Decimal | int | str) -> Decimal:
    """Coerce incoming amounts to Decimal (never float)."""
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise HTTPException(400, "金额格式无效") from exc
    # 在比较、聚合后计算和 quantize 前拦截 NaN/Infinity，避免变成 500。
    if not result.is_finite():
        raise HTTPException(400, "金额格式无效")
    return result


def _clamp_withdrawal_fee_rate(value) -> Decimal:
    """提现手续费率为百分数；坏配置按不收费处理。"""
    try:
        rate = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return _ZERO
    if not rate.is_finite():
        return _ZERO
    # 先钳制再量化，避免异常大配置在 quantize 时溢出。
    rate = min(max(rate, _ZERO), Decimal("100"))
    return rate.quantize(_CENT, rounding=ROUND_HALF_UP)


def _is_unique_violation(exc: IntegrityError, constraint_name: str) -> bool:
    """识别指定唯一键，兼容 MySQL 键名和 SQLite 列签名。"""
    orig = exc.orig
    args = getattr(orig, "args", ())
    message = " ".join([str(orig), *(str(arg) for arg in args)]).lower()
    name = constraint_name.lower()

    # MySQL 1062 通常包含索引名，也可能带表名前缀。
    if name in message:
        return True

    signatures = {
        "uq_wallet_tx_recharge_order": (
            "wallet_transactions.recharge_order_id",
        ),
        "uq_wallet_tx_order_booster_type": (
            "wallet_transactions.order_id",
            "wallet_transactions.booster_id",
            "wallet_transactions.type",
        ),
    }
    expected = signatures.get(name)
    marker = "unique constraint failed:"
    if expected is None:
        return False

    # 按单条错误文本完整匹配列集合，不能把其它唯一键当成幂等。
    for text in (str(orig), *(str(arg) for arg in args)):
        normalized = text.lower()
        if marker not in normalized:
            continue
        columns = tuple(
            column.strip()
            for column in normalized.split(marker, 1)[1].strip().split(",")
        )
        if len(columns) == len(expected) and set(columns) == set(expected):
            return True
    return False


def calculate_order_income(
    order: Order, payout_amount: Decimal | None = None, fee_rate: Decimal | None = None
) -> Decimal:
    """Return the concrete booster income used by order settlement.

    An explicit payout is already the net amount agreed by the reviewer and
    therefore bypasses commission. An omitted payout follows the existing
    order-price minus commission rule, with the per-order service fee rate
    taking precedence over the global platform rate. Keeping this calculation
    in one place lets AFTER_APPROVAL review snapshots and the scheduler use
    identical rounding semantics.
    """
    if payout_amount is not None:
        return _to_decimal(payout_amount).quantize(_CENT, rounding=ROUND_HALF_UP)
    # fee_rate：打手分成档位给出的费率（百分数），优先于订单烙盘的费率
    commission_rate = resolve_service_fee_rate(
        fee_rate if fee_rate is not None else getattr(order, "service_fee_rate", None)
    )
    price = _to_decimal(order.price)
    fee = (price * commission_rate).quantize(_CENT, rounding=ROUND_HALF_UP)
    return price - fee


class WalletService:
    """
    Service class for wallet and withdrawal business logic.
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Wallet lookup
    # ------------------------------------------------------------------

    async def get_or_create_wallet(self, user_id: int) -> Wallet:
        """
        Return the wallet for a user, creating it (zero balances) on demand.

        Safe against concurrent creation: a duplicate insert raises a
        unique-key error inside a savepoint, which we roll back and then
        re-select the row created by the winning transaction.
        """
        result = await self._db.execute(
            select(Wallet).where(Wallet.user_id == user_id)
        )
        wallet = result.scalar_one_or_none()
        if wallet is not None:
            return wallet

        statement = insert(Wallet).values(user_id=user_id)
        await self._db.execute(statement.on_duplicate_key_update(user_id=statement.inserted.user_id))
        # A duplicate waits for its creator's transaction; do not upgrade a
        # duplicate INSERT's shared unique-index lock to SELECT FOR UPDATE.
        return (await self._db.scalars(select(Wallet).where(Wallet.user_id == user_id)
                                      .execution_options(populate_existing=True))).one()

    async def _lock_wallet(self, wallet_id: int) -> Wallet:
        """Re-select the wallet row with FOR UPDATE inside the current transaction."""
        with self._db.no_autoflush:
            owner_id = await self._db.scalar(select(Wallet.user_id).where(Wallet.id == wallet_id))
            await lock_fund_users(self._db, [owner_id])
        result = await self._db.execute(
            select(Wallet).options(noload("*")).where(Wallet.id == wallet_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        wallet = result.scalar_one()
        return wallet

    # ------------------------------------------------------------------
    # 提现机会（刷新规则由后台可配，每次请求现读现算）
    # ------------------------------------------------------------------

    async def _last_active_withdrawal_at(self, user_id: int) -> datetime | None:
        """该用户最近一条占用机会的提现时间（被驳回的不占机会）。"""
        result = await self._db.execute(
            select(WithdrawalRequest.created_at)
            .where(
                WithdrawalRequest.user_id == user_id,
                WithdrawalRequest.status != WithdrawalStatus.REJECTED,
            )
            .order_by(WithdrawalRequest.created_at.desc(), WithdrawalRequest.id.desc())
            .limit(1)
        )
        return result.scalars().first()

    async def get_withdrawal_quota(self, user: User) -> WithdrawalQuota:
        """按后台当前配置的刷新规则计算该用户的提现机会。"""
        rule = await get_or_create_withdrawal_rule_setting(self._db)
        # 库里是 naive UTC，保持既有约定
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        last = await self._last_active_withdrawal_at(user.id)

        if rule.mode == WithdrawalRefreshMode.DAILY_NOON:
            noon_today = product_noon_utc(product_local_date(now))
            # 全站统一墙钟：窗口 = [最近一次 12:00, 下一次 12:00)
            window_start = (
                noon_today
                if now >= noon_today
                else product_noon_utc(product_local_date(now) - timedelta(days=1))
            )
            next_refresh = window_start + timedelta(days=1)
            available = last is None or last < window_start
        else:
            # 模式 A：按每个用户自己滚动计时
            available = last is None
            next_refresh = (
                None
                if last is None
                else last + timedelta(hours=rule.interval_hours)
            )
            if next_refresh is not None:
                available = now >= next_refresh

        # 两种模式统一返回安全费率，避免展示与实际申请快照不一致。
        return WithdrawalQuota(
            available=available,
            mode=rule.mode,
            interval_hours=rule.interval_hours,
            next_refresh_at=next_refresh,
            withdrawal_fee_rate=_clamp_withdrawal_fee_rate(
                rule.withdrawal_fee_rate
            ),
        )

    async def _ensure_withdrawal_quota(self, user: User) -> WithdrawalQuota:
        """没有提现机会时抛 400。"""
        quota = await self.get_withdrawal_quota(user)
        if not quota.available:
            if quota.next_refresh_at is not None:
                detail = (
                    f"提现机会已用完，{product_wall_text(quota.next_refresh_at)}后可再次申请"
                )
            else:
                detail = "提现机会已用完，请等待刷新后再申请"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=detail,
            )
        return quota

    # ------------------------------------------------------------------
    # Core mutation primitive
    # ------------------------------------------------------------------

    async def _apply(
        self,
        wallet: Wallet,
        *,
        tx_type: WalletTransactionType,
        amount: Decimal,
        available_delta: Decimal,
        order_id: int | None = None,
        booster_id: int | None = None,
        withdrawal_id: int | None = None,
        tip_id: int | None = None,
        recharge_order_id: int | None = None,
        operator_id: int | None = None,
        remark: str | None = None,
        income_delta: Decimal = _ZERO,
        frozen_delta: Decimal = _ZERO,
        withdrawn_delta: Decimal = _ZERO,
        deposit_delta: Decimal = _ZERO,
    ) -> WalletTransaction:
        """
        Single mutation primitive.

        Locks the wallet row, appends the ledger row and applies deltas to
        available_balance / frozen_balance / total_income / total_withdrawn.

        Args:
            wallet: Wallet to mutate (re-locked inside).
            tx_type: Ledger entry type.
            amount: Signed amount recorded in the ledger.
            available_delta: Actual change to available_balance (differs from
                ``amount`` for WITHDRAWAL_PAID, which deducts frozen balance
                and leaves available unchanged).
            order_id / booster_id / withdrawal_id / recharge_order_id /
            operator_id / remark: ledger context. booster_id records which
                booster an order settlement belongs to (multi-claim orders
                settle per booster); recharge_order_id links a RECHARGE entry
                back to its recharge order (unique per order).
            income_delta: added to total_income (default 0).
            frozen_delta: added to frozen_balance (default 0).
            withdrawn_delta: added to total_withdrawn (default 0).
            deposit_delta: added to deposit_balance (default 0) — 保证金划转与扣款。
        """
        wallet = await self._lock_wallet(wallet.id)

        balance_before = _to_decimal(wallet.available_balance)
        balance_after = balance_before + available_delta

        new_frozen = wallet.frozen_balance + frozen_delta
        new_deposit = wallet.deposit_balance + deposit_delta
        if min(balance_after, new_frozen, new_deposit) < _ZERO:
            raise HTTPException(400, "钱包余额不足，资金操作已取消")
        # 只有可用余额与保证金合计减少时才校验保留金，纯扣冻结池不误伤。
        if available_delta + deposit_delta < _ZERO and tx_type in (
            WalletTransactionType.WITHDRAWAL_FREEZE,
            WalletTransactionType.ESCROW_HOLD,
            WalletTransactionType.DEPOSIT_HOLD,
            WalletTransactionType.DEPOSIT_REHOLD,
            WalletTransactionType.CANCEL_COMPENSATION_DEDUCT,
            WalletTransactionType.TIP_PAYMENT,
        ):
            from app.services.after_sale_service import pending_refund_reserve
            from app.services.marketing_service import invite_reward_reserve

            reserve = await pending_refund_reserve(self._db, wallet.user_id)
            reserve += await invite_reward_reserve(self._db, wallet.user_id)
            if balance_after + new_deposit < reserve:
                raise HTTPException(
                    400,
                    f"售后处理中或返利待追回，需保留 ¥{reserve}，请减少金额",
                )
        if max(balance_after, new_frozen, new_deposit, wallet.total_income + income_delta,
               wallet.total_withdrawn + withdrawn_delta) >= Decimal("10000000000"):
            raise HTTPException(400, "金额超过钱包账本精度上限")

        transaction = WalletTransaction(
            wallet_id=wallet.id,
            type=tx_type,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            # 新流水恒写入分池实际变化，0 与历史未知的 NULL 明确区分。
            frozen_delta=frozen_delta,
            deposit_delta=deposit_delta,
            order_id=order_id,
            booster_id=booster_id,
            withdrawal_id=withdrawal_id,
            tip_id=tip_id,
            recharge_order_id=recharge_order_id,
            operator_id=operator_id,
            remark=remark,
        )
        self._db.add(transaction)
        if tx_type in wallet_summary_cache.SUMMARY_TYPES:
            wallet_summary_cache.invalidate_after_commit(self._db, wallet.id)

        wallet.available_balance = balance_after
        if frozen_delta:
            wallet.frozen_balance = new_frozen
        if income_delta:
            wallet.total_income = _to_decimal(wallet.total_income) + income_delta
        if withdrawn_delta:
            wallet.total_withdrawn = (
                _to_decimal(wallet.total_withdrawn) + withdrawn_delta
            )
        if deposit_delta:
            wallet.deposit_balance = new_deposit
        wallet.updated_at = datetime.now(timezone.utc)

        await self._db.flush()
        await self._db.refresh(transaction)
        return transaction

    # ------------------------------------------------------------------
    # Public balance operations
    # ------------------------------------------------------------------

    async def credit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        tx_type: WalletTransactionType,
        order_id: int | None = None,
        booster_id: int | None = None,
        recharge_order_id: int | None = None,
        operator_id: int | None = None,
        remark: str | None = None,
    ) -> WalletTransaction:
        """
        Credit money into available balance. Accumulates total_income when
        the ledger type is ORDER_INCOME. amount must be positive.
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="入账金额必须大于0",
            )
        return await self._apply(
            wallet,
            tx_type=tx_type,
            amount=amount,
            available_delta=amount,
            order_id=order_id,
            booster_id=booster_id,
            recharge_order_id=recharge_order_id,
            operator_id=operator_id,
            remark=remark,
            income_delta=amount if tx_type == WalletTransactionType.ORDER_INCOME else _ZERO,
        )

    async def freeze(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        withdrawal_id: int,
        remark: str | None = None,
    ) -> WalletTransaction:
        """Move amount from available to frozen (withdrawal submission)."""
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="冻结金额必须大于0",
            )
        wallet = await self._lock_wallet(wallet.id)
        if _to_decimal(wallet.available_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="可用余额不足",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.WITHDRAWAL_FREEZE,
            amount=-amount,
            available_delta=-amount,
            withdrawal_id=withdrawal_id,
            remark=remark or "提现申请冻结",
            frozen_delta=amount,
        )

    async def unfreeze(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        withdrawal_id: int,
        remark: str | None = None,
    ) -> WalletTransaction:
        """Move amount from frozen back to available (withdrawal rejection)."""
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="解冻金额必须大于0",
            )
        wallet = await self._lock_wallet(wallet.id)
        if _to_decimal(wallet.frozen_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="冻结余额不足",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.WITHDRAWAL_REFUND,
            amount=amount,
            available_delta=amount,
            withdrawal_id=withdrawal_id,
            remark=remark or "提现驳回解冻",
            frozen_delta=-amount,
        )

    async def settle_withdrawal(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        withdrawal_id: int,
        remark: str | None = None,
    ) -> WalletTransaction:
        """
        Complete a withdrawal: deduct frozen balance and accumulate
        total_withdrawn (admin marked the payout as paid).
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="打款金额必须大于0",
            )
        wallet = await self._lock_wallet(wallet.id)
        if _to_decimal(wallet.frozen_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="冻结余额不足",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.WITHDRAWAL_PAID,
            amount=-amount,
            available_delta=_ZERO,
            withdrawal_id=withdrawal_id,
            remark=remark or "提现打款完成",
            frozen_delta=-amount,
            withdrawn_delta=amount,
        )

    async def adjust_user_balance(
        self, user_id: int, *, amount: Decimal, operator_id: int, reason: str,
    ) -> tuple[Wallet, WalletTransaction]:
        await lock_fund_users(self._db, [user_id, operator_id])
        if await self._db.scalar(select(User.id).where(User.id == user_id)) is None:
            raise HTTPException(404, "用户不存在")
        wallet = await self.get_or_create_wallet(user_id)
        entry = await self.admin_adjust(wallet, amount=amount, operator_id=operator_id, reason=reason)
        return wallet, entry

    async def admin_adjust(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        operator_id: int,
        reason: str,
    ) -> WalletTransaction:
        """
        Admin manual adjustment. Positive adds to available balance,
        negative deducts from it. Zero and negative-resulting amounts
        are rejected.
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount == _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="调整金额不能为0",
            )
        from app.services.fund_approval_service import enforce_fund_review

        await enforce_fund_review(self._db, "BALANCE", wallet.user_id, amount)
        wallet = await self._lock_wallet(wallet.id)
        if amount < _ZERO:
            new_balance = _to_decimal(wallet.available_balance) + amount
            if new_balance < _ZERO:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="调整后余额不能为负数",
                )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.ADMIN_ADJUST,
            amount=amount,
            available_delta=amount,
            operator_id=operator_id,
            remark=reason,
        )

    async def adjust_deposit(
        self,
        wallet: Wallet,
        *,
        delta: Decimal,
        tx_type: WalletTransactionType,
        operator_id: int | None = None,
        order_id: int | None = None,
        booster_id: int | None = None,
        remark: str | None = None,
    ) -> WalletTransaction:
        """调整保证金余额：正数存入、负数扣出（管理员调保证金 / 取消单扣赔偿金）。

        保证金是独立余额池：只动 deposit_balance，可用余额不受影响；
        扣出后余额不得为负。流水 amount 与 delta 同号。
        """
        delta = _to_decimal(delta).quantize(_CENT, rounding=ROUND_HALF_UP)
        if delta == _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="调整金额不能为0",
            )
        if tx_type in (WalletTransactionType.ADMIN_DEPOSIT_IN, WalletTransactionType.ADMIN_DEPOSIT_OUT):
            from app.services.fund_approval_service import enforce_fund_review

            await enforce_fund_review(self._db, "DEPOSIT", wallet.user_id, delta)
        wallet = await self._lock_wallet(wallet.id)
        if delta < _ZERO and _to_decimal(wallet.deposit_balance) + delta < _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="保证金余额不足",
            )
        return await self._apply(
            wallet,
            tx_type=tx_type,
            amount=delta,
            available_delta=_ZERO,
            deposit_delta=delta,
            order_id=order_id,
            booster_id=booster_id,
            operator_id=operator_id,
            remark=remark,
        )

    # ------------------------------------------------------------------
    # Self-service recharge (易支付)
    # ------------------------------------------------------------------
    async def complete_recharge(
        self,
        trade_no: str,
        *,
        epay_trade_no: str | None = None,
        notify_payload: str | None = None,
    ) -> RechargeOrder | None:
        """把一笔待支付充值订单置为成功并给用户入账。

        幂等设计（三重保障，防止易支付重复回调导致重复入账）：

        1. 回调侧对同一 trade_no 串行化（应用内订单锁）；
        2. 本方法 ``SELECT ... FOR UPDATE`` 锁定订单行，仅在 ``PENDING``
           时才流转状态，成功后重复调用直接返回；
        3. ``wallet_transactions.recharge_order_id`` 唯一键兜底，并发下
           重复写入会被数据库拒绝。

        Returns:
            已入账的充值订单；订单不存在或状态不可流转时返回 ``None``。
        """
        result = await self._db.execute(
            select(RechargeOrder)
            .where(RechargeOrder.trade_no == trade_no)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        order = result.scalar_one_or_none()
        if order is None:
            logger.warning("Recharge notify for unknown trade_no=%s", trade_no)
            return None

        if order.status == RechargeStatus.SUCCESS:
            return order
        if order.status != RechargeStatus.PENDING:
            logger.warning(
                "Recharge notify for non-pending order trade_no=%s status=%s",
                trade_no,
                order.status.value,
            )
            return None

        # 提前捕获标量，savepoint 回滚后不能隐式读取过期 ORM 属性。
        order_id = order.id
        order_user_id = order.user_id
        order_trade_no = order.trade_no
        order_amount = _to_decimal(order.amount).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )

        paid_at = datetime.now(timezone.utc)
        order.status = RechargeStatus.SUCCESS
        order.paid_at = paid_at
        if epay_trade_no:
            order.epay_trade_no = epay_trade_no
        if notify_payload:
            order.notify_payload = notify_payload

        wallet = await self.get_or_create_wallet(order_user_id)
        wallet_id = wallet.id

        try:
            async with self._db.begin_nested():
                await self.credit(
                    wallet,
                    amount=order_amount,
                    tx_type=WalletTransactionType.RECHARGE,
                    recharge_order_id=order_id,
                    remark=f"充值订单 {order_trade_no}",
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_recharge_order"
            ):
                raise

            result = await self._db.execute(
                select(WalletTransaction)
                .where(WalletTransaction.recharge_order_id == order_id)
                .execution_options(populate_existing=True)
            )
            existing = result.scalar_one_or_none()
            # 唯一键占位不代表正确入账，必须核对业务类型、钱包和金额。
            if (
                existing is None
                or existing.type != WalletTransactionType.RECHARGE
                or existing.wallet_id != wallet_id
                or _to_decimal(existing.amount) != order_amount
            ):
                raise

            await self._db.refresh(wallet)
            await self._db.refresh(order)
            # savepoint 回滚同时撤销了上面 flush 进去的状态变更，
            # 既有流水已核实入账，这里把订单状态重新置为 SUCCESS。
            order.status = RechargeStatus.SUCCESS
            order.paid_at = paid_at
            if epay_trade_no:
                order.epay_trade_no = epay_trade_no
            if notify_payload:
                order.notify_payload = notify_payload
            logger.info(
                "Recharge %s already credited (verified unique key hit)",
                order_trade_no,
            )

        await self._db.flush()
        await self._db.refresh(order)
        logger.info(
            "Recharge %s completed: user=%s amount=%s",
            order_trade_no,
            order_user_id,
            order_amount,
        )
        return order

    async def reverse_recharge(
        self,
        order: RechargeOrder,
        *,
        operator_id: int | None = None,
        remark: str | None = None,
    ) -> WalletTransaction:
        """把一笔已入账的充值冲正：从可用余额扣回，记 ``RECHARGE_REVERSAL``。

        仅在管理员把 ``SUCCESS`` 的充值单改判失败时调用（见
        ``recharge_service.admin_update_status``）。三条硬约束：

        1. **不允许把余额扣成负数**：用户可能已经把充值花掉了（发单托管 /
           提现），此时直接 400 让管理员先走「钱包调账」，绝不静默截断——
           截断会凭空产生差额，账对不上。
        2. **不带 ``recharge_order_id``**：``uq_wallet_tx_recharge_order``
           那条唯一键是给易支付回调入账用的幂等防线；冲正若也带上，
           一笔单只能冲正一次、且改判成功后无法再冲，语义会被绑死。
           商户单号写进 ``remark``，靠类型 + 备注追溯。
        3. ``total_income`` 不变：充值从来不计入累计收入，冲正同理。

        Raises:
            HTTPException: 可用余额不足时 400。
        """
        # 只有成功充值允许冲正，防止绕过管理员状态机重复扣款。
        if order.status != RechargeStatus.SUCCESS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="仅成功的充值订单允许冲正",
            )

        amount = _to_decimal(order.amount).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="充值金额异常，无法冲正",
            )

        wallet = await self.get_or_create_wallet(order.user_id)
        # get_or_create_wallet 返回的可能是缓存对象；这里读实时余额给出准确提示
        wallet = await self._lock_wallet(wallet.id)
        available = _to_decimal(wallet.available_balance)
        if available < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"用户可用余额不足：需扣回 ¥{amount:.2f}，当前可用仅 ¥{available:.2f}。"
                    "请先通过「钱包调账」补足差额，再改为失败。"
                ),
            )

        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.RECHARGE_REVERSAL,
            amount=-amount,
            available_delta=-amount,
            operator_id=operator_id,
            remark=remark or f"充值冲正 {order.trade_no}",
        )

    async def list_recharges(
        self,
        *,
        user_id: int | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[RechargeOrder], int]:
        """Paginated recharge orders, newest first. user_id=None lists all."""
        query = select(RechargeOrder)
        count_query = select(func.count(RechargeOrder.id))

        if user_id is not None:
            query = query.where(RechargeOrder.user_id == user_id)
            count_query = count_query.where(RechargeOrder.user_id == user_id)

        total = int((await self._db.execute(count_query)).scalar() or 0)

        result = await self._db.execute(
            query.order_by(RechargeOrder.created_at.desc(), RechargeOrder.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    # ------------------------------------------------------------------
    # Order settlement
    # ------------------------------------------------------------------

    async def settle_order_income(
        self,
        order: Order,
        payout_amount: Decimal | None = None,
        note: str | None = None,
        booster_id: int | None = None,
        fee_rate: Decimal | None = None,
    ) -> Optional[WalletTransaction]:
        """
        Credit a booster's income for an order.

        Default income: order.price * (1 - COMMISSION_RATE), rounded to cents.
        payout_amount（部分到账）直接覆盖该金额，不再计佣金。
        note 为老板打款备注，写入流水 remark 留存。
        booster_id 指定结算给哪个打手（名额制下每个打手独立结算）；
        缺省沿用订单的首抢打手 order.booster_id。

        Idempotent per booster via the (order_id, booster_id,
        type='ORDER_INCOME') unique constraint: if the ledger row already
        exists the duplicate-key error is caught inside a savepoint and None
        is returned (already settled).
        """
        if booster_id is None:
            booster_id = order.booster_id
        if booster_id is None:
            return None

        order_id = order.id
        tx_type = WalletTransactionType.ORDER_INCOME

        if payout_amount is not None:
            income = calculate_order_income(order, payout_amount)
            remark = f"订单 #{order_id} 部分到账"
        else:
            income = calculate_order_income(order, fee_rate=fee_rate)
            remark = f"订单 #{order_id} 结算收入"
        if note:
            remark = f"{remark}：{note}"

        if income < _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="打款金额不能为负数",
            )

        wallet = await self.get_or_create_wallet(booster_id)
        locked = await self._lock_wallet(wallet.id)
        # 锁后再次查重，减少并发结算触发唯一键冲突。
        existing = await self._find_order_transaction(
            order_id, booster_id, tx_type
        )
        if existing is not None:
            return None

        try:
            async with self._db.begin_nested():
                if income == _ZERO:
                    # credit 拒收零金额，直接记一条零流水占用幂等键。
                    return await self._apply(
                        locked,
                        tx_type=tx_type,
                        amount=_ZERO,
                        available_delta=_ZERO,
                        order_id=order_id,
                        booster_id=booster_id,
                        remark=remark,
                    )
                return await self.credit(
                    locked,
                    amount=income,
                    tx_type=tx_type,
                    order_id=order_id,
                    booster_id=booster_id,
                    remark=remark,
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_order_booster_type"
            ):
                raise
            existing = await self._find_order_transaction(
                order_id, booster_id, tx_type
            )
            if existing is None:
                raise
            await self._db.refresh(locked)
            logger.info(
                "Order %s income already settled for booster %s",
                order_id,
                booster_id,
            )
            return None

    # ------------------------------------------------------------------
    # User-publishing escrow & compensation deposit
    # ------------------------------------------------------------------

    async def hold_escrow(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        remark: str | None = None,
    ) -> WalletTransaction:
        """发单托管冻结（发布人）：可用余额扣减、冻结余额增加。

        非管理员发布订单时冻结 price × max_claims，一次性操作。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="托管金额必须大于0",
            )
        locked = await self._lock_wallet(wallet.id)
        if _to_decimal(locked.available_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="可用余额不足以托管该订单",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.ESCROW_HOLD,
            amount=-amount,
            available_delta=-amount,
            order_id=order_id,
            remark=remark or f"订单 #{order_id} 发单托管冻结",
            frozen_delta=amount,
        )

    async def _find_order_transaction(
        self,
        order_id: int,
        booster_id: int,
        tx_type: WalletTransactionType,
    ) -> WalletTransaction | None:
        """按订单幂等键锁定当前读；调用方须先锁钱包，避免 RR 快照读
        看不到并发提交的流水导致误报 500/漏赔。"""
        result = await self._db.execute(
            select(WalletTransaction)
            .where(
                WalletTransaction.order_id == order_id,
                WalletTransaction.booster_id == booster_id,
                WalletTransaction.type == tx_type,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def _escrow_held(self, wallet_id: int, order_id: int) -> Decimal:
        """按钱包和订单核算尚未支出的托管金额；调用方须先锁钱包。"""
        negative_types = (
            WalletTransactionType.ESCROW_HOLD,
            WalletTransactionType.ESCROW_RELEASE,
        )
        positive_types = (
            WalletTransactionType.ORDER_PAYMENT,
            WalletTransactionType.SERVICE_FEE_SETTLE,
            WalletTransactionType.COUPON_SUBSIDY,
            WalletTransactionType.COUPON_SUBSIDY_REVERSAL,
        )
        # 锁定当前读逐行聚合：普通 SUM 是 RR 快照读，并发释放提交后
        # 仍可能读旧 held 重复释放。amount 带符号，公式与订单层一致。
        result = await self._db.execute(
            select(WalletTransaction.amount, WalletTransaction.type)
            .where(
                WalletTransaction.wallet_id == wallet_id,
                WalletTransaction.order_id == order_id,
                WalletTransaction.type.in_(negative_types + positive_types),
            )
            .with_for_update()
        )
        held = _ZERO
        for amount, tx_type in result:
            amount = _to_decimal(amount)
            if tx_type in negative_types:
                held -= amount
            elif tx_type in positive_types:
                held += amount
        return held.quantize(_CENT, rounding=ROUND_HALF_UP)

    async def release_escrow(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        remark: str | None = None,
    ) -> WalletTransaction | None:
        """托管解冻退回（发布人）：冻结余额扣减、可用余额回补。

        冻结余额不足时中止资金操作。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None

        locked = await self._lock_wallet(wallet.id)
        # 锁后聚合，串行化同钱包并发释放并读取最新订单流水。
        held = await self._escrow_held(locked.id, order_id)
        if held <= _ZERO:
            logger.warning(
                "Order %s escrow release skipped: wallet=%s requested=%s held=%s",
                order_id,
                locked.id,
                amount,
                held,
            )
            return None

        actual = min(amount, held)
        if actual < amount:
            logger.warning(
                "Order %s escrow release capped: wallet=%s requested=%s held=%s actual=%s",
                order_id,
                locked.id,
                amount,
                held,
                actual,
            )

        if _to_decimal(locked.frozen_balance) < actual:
            # 按单账面足够而共享冻结池不足，属于账实不符，不能静默截断。
            raise HTTPException(409, "托管冻结余额不足，请核对订单流水")

        return await self._apply(
            locked,
            tx_type=WalletTransactionType.ESCROW_RELEASE,
            amount=actual,
            available_delta=actual,
            order_id=order_id,
            remark=remark or f"订单 #{order_id} 托管解冻退回",
            frozen_delta=-actual,
        )

    async def pay_order_from_escrow(
        self,
        order: Order,
        *,
        booster_id: int,
        amount: Decimal,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """订单打款（发布人侧）：从其托管冻结余额中支出该打手的结算金额。

        - 按 (order_id, booster_id, type=ORDER_PAYMENT) 幂等防重；
        - 冻结不足时中止结算。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None

        order_id = order.id
        tx_type = WalletTransactionType.ORDER_PAYMENT
        wallet = await self.get_or_create_wallet(order.user_id)
        locked = await self._lock_wallet(wallet.id)

        # 锁后查重必须先于冻结校验，重复请求不能因余额已扣而误报 409。
        existing = await self._find_order_transaction(
            order_id, booster_id, tx_type
        )
        if existing is not None:
            return None

        if _to_decimal(locked.frozen_balance) < amount:
            raise HTTPException(409, "托管冻结余额不足，请核对订单流水")

        remark = f"订单 #{order_id} 打款给打手"
        if note:
            remark = f"{remark}：{note}"

        try:
            async with self._db.begin_nested():
                return await self._apply(
                    locked,
                    tx_type=tx_type,
                    amount=-amount,
                    available_delta=_ZERO,
                    order_id=order_id,
                    booster_id=booster_id,
                    remark=remark,
                    frozen_delta=-amount,
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_order_booster_type"
            ):
                raise
            existing = await self._find_order_transaction(
                order_id, booster_id, tx_type
            )
            if existing is None:
                raise
            await self._db.refresh(locked)
            logger.info(
                "Order %s payout already recorded for booster %s",
                order_id,
                booster_id,
            )
            return None

    async def settle_service_fee(
        self,
        order: Order,
        *,
        booster_id: int,
        amount: Decimal,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """订单服务费结转（发布人侧）：只扣托管冻结，不动可用余额。

        发单按毛额冻结、结单按净额打款，差额（服务费）必须从发布人的
        冻结余额里结转出去，否则会永久残留在 ``frozen_balance``。这里
        与 ``ORDER_PAYMENT`` 分开记一条 ``SERVICE_FEE_SETTLE`` 流水：

        - ``amount = -fee``：服务费支出；
        - ``available_delta = 0``：不影响可用余额；
        - ``frozen_delta = -fee``：只减冻结余额。

        幂等键 ``(order_id, booster_id, type)`` 保证重复结算不会重复
        扣减；冻结余额不足时中止结算。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None

        order_id = order.id
        tx_type = WalletTransactionType.SERVICE_FEE_SETTLE
        wallet = await self.get_or_create_wallet(order.user_id)
        locked = await self._lock_wallet(wallet.id)

        # 同钱包并发结算串行化后先查重，再判断剩余冻结余额。
        existing = await self._find_order_transaction(
            order_id, booster_id, tx_type
        )
        if existing is not None:
            return None

        if _to_decimal(locked.frozen_balance) < amount:
            raise HTTPException(409, "托管冻结余额不足，请核对订单流水")

        remark = f"订单 #{order_id} 服务费结转"
        if note:
            remark = f"{remark}：{note}"

        try:
            async with self._db.begin_nested():
                return await self._apply(
                    locked,
                    tx_type=tx_type,
                    amount=-amount,
                    available_delta=_ZERO,
                    order_id=order_id,
                    booster_id=booster_id,
                    remark=remark,
                    frozen_delta=-amount,
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_order_booster_type"
            ):
                raise
            existing = await self._find_order_transaction(
                order_id, booster_id, tx_type
            )
            if existing is None:
                raise
            await self._db.refresh(locked)
            logger.info(
                "Order %s service fee already settled for booster %s",
                order_id,
                booster_id,
            )
            return None

    async def hold_deposit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        booster_id: int,
        remark: str | None = None,
    ) -> WalletTransaction:
        """接单冻结炸单赔偿金（打手）：可用余额扣减、冻结余额增加。

        幂等由 (order_id, booster_id, type=DEPOSIT_HOLD) 唯一键保证。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="赔偿金额必须大于0",
            )
        locked = await self._lock_wallet(wallet.id)
        existing = await self._db.execute(
            select(WalletTransaction).where(
                WalletTransaction.order_id == order_id,
                WalletTransaction.booster_id == booster_id,
                WalletTransaction.type == WalletTransactionType.DEPOSIT_HOLD,
            )
        )
        existing_transaction = existing.scalar_one_or_none()
        if existing_transaction is not None:
            return existing_transaction
        if _to_decimal(locked.available_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="余额不足以冻结炸单赔偿金",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.DEPOSIT_HOLD,
            amount=-amount,
            available_delta=-amount,
            order_id=order_id,
            booster_id=booster_id,
            remark=remark or f"订单 #{order_id} 接单冻结炸单赔偿金",
            frozen_delta=amount,
        )

    async def rehold_compensation(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        booster_id: int,
        note: str | None = None,
        target_total: Decimal | None = None,
    ) -> WalletTransaction | None:
        """交付驳回补冻赔偿金，可用余额不足时尽力冻结。

        amount 是本次请求补冻金额；target_total 是该名额目标冻结总额。
        传入 target_total 时，钱包锁后的当前读保证重复/并发调用不会超冻。

        DEPOSIT_REHOLD 的 booster_id 必须为 NULL，以绕开
        (order_id, booster_id, type) 唯一键。作用域由 wallet_id + order_id
        标识，booster_id 写入 remark 供审计。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None

        if target_total is not None:
            target_total = _to_decimal(target_total).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
            if target_total <= _ZERO:
                return None

        locked = await self._lock_wallet(wallet.id)

        # 免预冻档位打手接单时未冻结（无 DEPOSIT_HOLD），驳回不得误冻；
        # 补冻上限为历史实际冻结额。
        historical_hold = await self._db.scalar(
            select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
                WalletTransaction.wallet_id == locked.id,
                WalletTransaction.order_id == order_id,
                WalletTransaction.booster_id == booster_id,
                WalletTransaction.type == WalletTransactionType.DEPOSIT_HOLD,
            )
        )
        historical_hold = max(-_to_decimal(historical_hold), _ZERO)
        if historical_hold <= _ZERO:
            return None
        effective_target = (
            min(target_total, historical_hold)
            if target_total is not None
            else historical_hold
        )

        outstanding = await self._outstanding_compensation_hold(
            locked.id,
            order_id=order_id,
            booster_id=booster_id,
        )
        requested = min(amount, max(effective_target - outstanding, _ZERO))
        if requested <= _ZERO:
            return None

        from app.services.after_sale_service import pending_refund_reserve
        from app.services.marketing_service import invite_reward_reserve

        reserve = await pending_refund_reserve(self._db, locked.user_id)
        reserve += await invite_reward_reserve(self._db, locked.user_id)
        available_reserve_gap = max(
            reserve - max(_to_decimal(locked.deposit_balance), _ZERO),
            _ZERO,
        )
        reholdable = max(
            _to_decimal(locked.available_balance) - available_reserve_gap,
            _ZERO,
        )
        actual = min(requested, reholdable)
        if actual < requested:
            logger.warning(
                "Order %s compensation rehold for booster %s insufficient: "
                "requested %s, reholdable %s, actual %s, outstanding %s, target %s",
                order_id,
                booster_id,
                requested,
                reholdable,
                actual,
                outstanding,
                effective_target,
            )
        if actual <= _ZERO:
            return None

        remark = (
            f"订单 #{order_id} 交付驳回重新冻结赔偿金"
            f"（booster_id={booster_id}）"
        )
        if note:
            remark = f"{remark}：{note}"

        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.DEPOSIT_REHOLD,
            amount=-actual,
            available_delta=-actual,
            frozen_delta=actual,
            order_id=order_id,
            booster_id=None,
            remark=remark,
        )

    async def _outstanding_compensation_hold(
        self,
        wallet_id: int,
        *,
        order_id: int,
        booster_id: int,
    ) -> Decimal:
        """当前读一个名额仍持有的赔偿冻结。

        调用方必须先锁定钱包，统一采用 wallet -> ledger 的锁顺序。
        DEPOSIT_REHOLD 使用 NULL booster_id；一人一钱包，因此通过
        wallet_id + order_id 归属到该打手的订单名额。
        """
        scoped_types = (
            WalletTransactionType.DEPOSIT_HOLD,
            WalletTransactionType.DEPOSIT_RELEASE,
            WalletTransactionType.DEPOSIT_REHOLD,
            WalletTransactionType.COMPENSATION_DEDUCT,
            WalletTransactionType.CANCEL_COMPENSATION_DEDUCT,
        )
        result = await self._db.execute(
            select(
                WalletTransaction.type,
                WalletTransaction.amount,
            )
            .where(
                WalletTransaction.wallet_id == wallet_id,
                WalletTransaction.order_id == order_id,
                (
                    (
                        (WalletTransaction.booster_id == booster_id)
                        & WalletTransaction.type.in_(scoped_types)
                    )
                    | (
                        WalletTransaction.booster_id.is_(None)
                        & WalletTransaction.type.in_(
                            (
                                WalletTransactionType.DEPOSIT_REHOLD,
                                # 二次解冻流水 booster_id 为 NULL（见 release_deposit）
                                WalletTransactionType.DEPOSIT_RELEASE,
                            )
                        )
                    )
                ),
            )
            .with_for_update()
        )

        totals: dict[WalletTransactionType, Decimal] = {}
        for tx_type, amount in result.all():
            totals[tx_type] = totals.get(tx_type, _ZERO) + _to_decimal(amount)

        hold = _ZERO
        deductions = _ZERO
        for tx_type, total in totals.items():
            if tx_type in (
                WalletTransactionType.DEPOSIT_HOLD,
                WalletTransactionType.DEPOSIT_REHOLD,
            ):
                hold += max(-total, _ZERO)
            elif tx_type == WalletTransactionType.DEPOSIT_RELEASE:
                hold -= max(total, _ZERO)
            else:
                deductions += max(-total, _ZERO)

        return max(hold - deductions, _ZERO)

    async def outstanding_compensation_hold(
        self,
        wallet: Wallet,
        *,
        order_id: int,
        booster_id: int,
    ) -> Decimal:
        """Return the remaining scoped compensation hold using a current read."""
        locked = await self._lock_wallet(wallet.id)
        return await self._outstanding_compensation_hold(
            locked.id, order_id=order_id, booster_id=booster_id
        )

    async def release_deposit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        booster_id: int,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """炸单赔偿金解冻返还（打手）：冻结余额扣减、可用余额回补。"""
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None
        locked = await self._lock_wallet(wallet.id)
        outstanding = await self._outstanding_compensation_hold(
            locked.id,
            order_id=order_id,
            booster_id=booster_id,
        )
        actual = min(amount, outstanding)
        if actual <= _ZERO:
            logger.warning(
                "Order %s deposit release for booster %s skipped: scoped hold is 0",
                order_id,
                booster_id,
            )
            return None
        if actual < amount:
            logger.warning(
                "Order %s deposit release for booster %s capped: requested %s, scoped hold %s",
                order_id,
                booster_id,
                amount,
                outstanding,
            )
        remark = f"订单 #{order_id} 炸单赔偿金解冻返还"
        if note:
            remark = f"{remark}：{note}"
        # 驳回补冻后二次解冻：(order,booster,DEPOSIT_RELEASE) 唯一键已被
        # 首次解冻消费，追加流水 booster_id 置 NULL 绕开（作用域靠
        # wallet+order，_outstanding 已计入），否则唯一键冲突 500/锁死。
        existing_release = await self._find_order_transaction(
            order_id, booster_id, WalletTransactionType.DEPOSIT_RELEASE
        )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.DEPOSIT_RELEASE,
            amount=actual,
            available_delta=actual,
            order_id=order_id,
            booster_id=None if existing_release is not None else booster_id,
            remark=remark if existing_release is None else f"{remark}（booster_id={booster_id}）",
            frozen_delta=-actual,
        )

    async def release_all_compensation_hold(
        self,
        wallet: Wallet,
        *,
        order_id: int,
        booster_id: int,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """Release all positive hold remaining for one scoped claim.

        This is used by cancellation repair because old CANCELLED claims may
        still own a hold even when the current order compensation field is
        null or has since changed.  The outstanding-ledger calculation and the
        release primitive are both scoped and idempotent.
        """
        locked = await self._lock_wallet(wallet.id)
        outstanding = await self._outstanding_compensation_hold(
            locked.id, order_id=order_id, booster_id=booster_id
        )
        if outstanding <= _ZERO:
            return None
        return await self.release_deposit(
            locked,
            amount=outstanding,
            order_id=order_id,
            booster_id=booster_id,
            note=note,
        )

    async def deduct_compensation(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        booster_id: int,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """Deduct compensation from this claim's hold, then deposit, then balance.

        A single ``COMPENSATION_DEDUCT`` row records the combined amount so
        the existing (order_id, booster_id, type) idempotency key remains
        effective when all sources are used.

        可用余额是最后一道兜底：交付即解冻后该名额的冻结已退还，真炸单
        时按老板规则直接从打手余额里扣（先保证金、后可用余额）。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return None

        locked = await self._lock_wallet(wallet.id)
        tx_type = WalletTransactionType.COMPENSATION_DEDUCT
        existing = await self._find_order_transaction(
            order_id, booster_id, tx_type
        )
        if existing is not None:
            return None

        outstanding = await self._outstanding_compensation_hold(
            locked.id,
            order_id=order_id,
            booster_id=booster_id,
        )
        from_frozen = min(amount, outstanding)
        shortfall = amount - from_frozen
        deposit = _to_decimal(locked.deposit_balance)
        available = _to_decimal(locked.available_balance)
        from_deposit = min(shortfall, deposit)
        from_available = min(shortfall - from_deposit, available)
        actual = from_frozen + from_deposit + from_available

        if actual <= _ZERO:
            logger.warning(
                "Order %s compensation deduction for booster %s skipped: no scoped hold, deposit or balance",
                order_id,
                booster_id,
            )
            return None
        if actual < amount:
            logger.warning(
                "Order %s compensation deduction for booster %s capped: requested %s, scoped hold %s, deposit %s, available %s",
                order_id,
                booster_id,
                amount,
                outstanding,
                deposit,
                available,
            )

        remark = f"订单 #{order_id} 炸单赔偿扣除"
        if note:
            remark = f"{remark}：{note}"

        try:
            # 唯一键冲突只回滚本次扣款，不破坏外层审核事务。
            async with self._db.begin_nested():
                return await self._apply(
                    locked,
                    tx_type=tx_type,
                    amount=-actual,
                    available_delta=-from_available,
                    order_id=order_id,
                    booster_id=booster_id,
                    remark=remark,
                    frozen_delta=-from_frozen,
                    deposit_delta=-from_deposit,
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_order_booster_type"
            ):
                raise
            existing = await self._find_order_transaction(
                order_id, booster_id, tx_type
            )
            if existing is None:
                raise
            # savepoint 回滚可能使钱包过期，返回前恢复可安全读取的状态。
            await self._db.refresh(locked)
            logger.info(
                "Order %s compensation already deducted for booster %s",
                order_id,
                booster_id,
            )
            return None

    async def consume_cancel_compensation(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int,
        booster_id: int,
        note: str | None = None,
    ) -> Decimal:
        """取消协商赔偿划扣：先冻结的炸单赔偿金，再可用余额，最后保证金。

        老板 2026-10-07 口径：无押金打手没有保证金可扣，但不能因此无法参与
        取消赔偿。按「该名额仍在冻结的炸单赔偿金 → 可用余额 → 保证金」的
        顺序凑齐约定金额，返回实际扣出金额（调用方据此等额补偿发单员，
        不会多赔）。单一 CANCEL_COMPENSATION_DEDUCT 流水记录合计扣款，
        保持 (order_id, booster_id, type) 唯一键；frozen_delta 同步扣减
        冻结余额，剩余冻结部分由调用方另行解冻。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            return _ZERO
        locked = await self._lock_wallet(wallet.id)
        tx_type = WalletTransactionType.CANCEL_COMPENSATION_DEDUCT

        # 锁后先查幂等；重试必须返回首次实际扣款额，不能按本次余额重算。
        existing = await self._find_order_transaction(
            order_id, booster_id, tx_type
        )
        if existing is not None:
            return (-_to_decimal(existing.amount)).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )

        outstanding = await self._outstanding_compensation_hold(
            locked.id,
            order_id=order_id,
            booster_id=booster_id,
        )
        from_frozen = min(amount, outstanding)
        shortfall = amount - from_frozen
        available = _to_decimal(locked.available_balance)
        from_available = min(shortfall, available)
        shortfall -= from_available
        deposit = _to_decimal(locked.deposit_balance)
        from_deposit = min(shortfall, deposit)
        actual = (from_frozen + from_available + from_deposit).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )

        if actual <= _ZERO:
            logger.warning(
                "Order %s cancel compensation for booster %s skipped: no scoped hold, balance or deposit",
                order_id,
                booster_id,
            )
            return _ZERO
        if actual < amount:
            logger.warning(
                "Order %s cancel compensation for booster %s capped: requested %s, scoped hold %s, available %s, deposit %s",
                order_id,
                booster_id,
                amount,
                outstanding,
                available,
                deposit,
            )

        remark = f"订单 #{order_id} 取消名额赔偿扣除"
        if note:
            remark = f"{remark}：{note}"

        try:
            # 多池扣款与流水在同一 savepoint 内，唯一键冲突时一起撤销。
            async with self._db.begin_nested():
                await self._apply(
                    locked,
                    tx_type=tx_type,
                    amount=-actual,
                    available_delta=-from_available,
                    order_id=order_id,
                    booster_id=booster_id,
                    remark=remark,
                    frozen_delta=-from_frozen,
                    deposit_delta=-from_deposit,
                )
        except IntegrityError as exc:
            if not _is_unique_violation(
                exc, "uq_wallet_tx_order_booster_type"
            ):
                raise
            existing = await self._find_order_transaction(
                order_id, booster_id, tx_type
            )
            if existing is None:
                raise
            await self._db.refresh(locked)
            return (-_to_decimal(existing.amount)).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )

        return actual

    # ------------------------------------------------------------------
    # 保证金（可用余额 ⇄ 保证金余额）
    # ------------------------------------------------------------------

    async def transfer_to_deposit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        remark: str | None = None,
    ) -> WalletTransaction:
        """缴纳保证金：可用余额扣减，保证金余额增加（转入即冻结，不可消费）。"""
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="转入金额必须大于0",
            )
        locked = await self._lock_wallet(wallet.id)
        if _to_decimal(locked.available_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="可用余额不足以转入该保证金金额",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.DEPOSIT_TRANSFER_IN,
            amount=-amount,
            available_delta=-amount,
            remark=remark or "余额转入保证金",
            deposit_delta=amount,
        )

    async def transfer_from_deposit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        remark: str | None = None,
    ) -> WalletTransaction:
        """转回余额：保证金余额扣减，可用余额回补。

        冷却期（最后一单完成后 7 天）由调用方在业务层校验。
        """
        amount = _to_decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="转回金额必须大于0",
            )
        locked = await self._lock_wallet(wallet.id)
        if _to_decimal(locked.deposit_balance) < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="保证金余额不足",
            )
        return await self._apply(
            wallet,
            tx_type=WalletTransactionType.DEPOSIT_TRANSFER_OUT,
            amount=amount,
            available_delta=amount,
            remark=remark or "保证金转回余额",
            deposit_delta=-amount,
        )

    async def deduct_deposit(
        self,
        wallet: Wallet,
        *,
        amount: Decimal,
        order_id: int | None = None,
        booster_id: int | None = None,
        note: str | None = None,
    ) -> WalletTransaction | None:
        """Compatibility wrapper for scoped compensation deduction.

        The legacy method could write an unscoped COMPENSATION_DEDUCT row.
        Require both claim scope keys and delegate to the idempotent primitive.
        """
        if order_id is None or booster_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="炸单赔付扣除必须关联订单和打手名额",
            )
        return await self.deduct_compensation(
            wallet,
            amount=amount,
            order_id=order_id,
            booster_id=booster_id,
            note=note,
        )

    # ------------------------------------------------------------------
    # Withdrawal requests
    # ------------------------------------------------------------------

    async def create_withdrawal(
        self,
        user: User,
        *,
        amount: Decimal,
        channel,
        account_name: str,
        account_no: str,
        qrcode_url: str | None = None,
    ) -> WithdrawalRequest:
        """
        Create a PENDING withdrawal and freeze the amount.

        If the freeze fails (insufficient balance) the HTTPException rolls
        back the whole transaction, including the new request row.
        qrcode_url is expected to be pre-validated by the endpoint (must
        live under the caller's own /uploads/withdrawals/{user_id}/ folder).
        """
        # 白名单仅允许打手，未知或新增角色默认拒绝。
        if user.role != UserRole.BOOSTER:
            if user.role == UserRole.USER:
                detail = "老板账号暂不支持自助提现，如需退回余额请联系平台客服"
            elif user.role == UserRole.ADMIN:
                detail = "管理员账号不支持自助提现"
            else:
                detail = "当前账号角色不支持自助提现"
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail,
            )

        try:
            raw_amount = Decimal(str(amount))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提现金额格式无效",
            ) from exc
        if not raw_amount.is_finite():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提现金额格式无效",
            )
        if raw_amount < Decimal("1.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提现金额不能低于1元",
            )
        if raw_amount > MAX_WITHDRAWAL_AMOUNT:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提现金额超出允许范围",
            )
        if not is_whole_yuan(raw_amount):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提现金额必须为整数（元）",
            )
        amount = raw_amount.quantize(_CENT, rounding=ROUND_HALF_UP)

        await self._db.execute(select(User.id).where(User.id == user.id).with_for_update())
        wallet = await self.get_or_create_wallet(user.id)

        # 锁住该用户的钱包行：同一用户的并发提交会被串行化，第二个请求等第一个
        # 提交后必能看到已产生的记录，因此不建唯一索引也不会重复发放机会。
        await self._lock_wallet(wallet.id)
        await self._ensure_withdrawal_quota(user)

        # 提现手续费：申请时按后台费率快照计算，实际打款 = 申请金额 - 手续费。
        # 冻结的仍是申请金额；驳回时原路退回，平台不截留。
        rule = await get_or_create_withdrawal_rule_setting(self._db)
        # 后台坏配置不收费；有效费率限制为百分数 [0, 100]。
        fee_rate = _clamp_withdrawal_fee_rate(rule.withdrawal_fee_rate)
        fee_amount = (amount * fee_rate / Decimal("100")).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
        net_amount = (amount - fee_amount).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
        if net_amount < Decimal("0.01"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="扣除手续费后到账金额过低，请调整提现金额",
            )

        # 渠道开关校验：被后台关闭的支付宝/微信渠道不允许新增提现（BANK 不受限）。
        await ensure_channel_enabled(self._db, channel)

        withdrawal = WithdrawalRequest(
            user_id=user.id,
            amount=amount,
            fee_rate=fee_rate,
            fee_amount=fee_amount,
            net_amount=net_amount,
            channel=channel,
            account_name=account_name,
            account_no=account_no,
            qrcode_url=qrcode_url,
            status=WithdrawalStatus.PENDING,
        )
        self._db.add(withdrawal)
        await self._db.flush()
        await self._db.refresh(withdrawal)

        await self.freeze(
            wallet,
            amount=amount,
            withdrawal_id=withdrawal.id,
            remark=f"提现申请 #{withdrawal.id}",
        )

        logger.info(
            "Withdrawal %s created by user %s, amount=%s",
            withdrawal.id,
            user.id,
            amount,
        )
        return withdrawal

    async def get_withdrawal(self, withdrawal_id: int) -> WithdrawalRequest:
        result = await self._db.execute(
            select(WithdrawalRequest).where(WithdrawalRequest.id == withdrawal_id)
        )
        withdrawal = result.scalar_one_or_none()
        if withdrawal is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="提现记录不存在",
            )
        return withdrawal

    async def review_withdrawal(
        self,
        withdrawal_id: int,
        admin: User,
        *,
        approve: bool,
        reason: str | None = None,
        receipt_batch_id: int | None = None,
    ) -> WithdrawalRequest:
        """
        Admin reviews a PENDING withdrawal.

        approve: status -> APPROVED (amount stays frozen).
        reject: status -> REJECTED, frozen amount unfrozen back to
        available balance with a WITHDRAWAL_REFUND ledger entry.
        """
        # 统一采用 User -> WithdrawalRequest -> Wallet 锁顺序，避免与审批流程 AB-BA 死锁。
        owner_id = await self._db.scalar(
            select(WithdrawalRequest.user_id).where(WithdrawalRequest.id == withdrawal_id)
        )
        if owner_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="提现记录不存在",
            )
        await lock_fund_users(self._db, [owner_id])
        result = await self._db.execute(
            select(WithdrawalRequest)
            .where(WithdrawalRequest.id == withdrawal_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        withdrawal = result.scalar_one_or_none()
        if withdrawal is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="提现记录不存在",
            )

        if (
            not approve
            and (
                withdrawal.payout_batch_id is not None
                or withdrawal.in_transit_at is not None
            )
            and (
                withdrawal.payout_batch_id is None
                or receipt_batch_id != withdrawal.payout_batch_id
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="提现已加入代付批次，请在批次内处理驳回",
            )

        if withdrawal.status != WithdrawalStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有待审核的提现才能审核",
            )

        if not approve and not reason:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="驳回提现必须填写原因",
            )

        withdrawal.reviewed_by = admin.id
        withdrawal.reviewed_at = datetime.now(timezone.utc)

        if approve:
            withdrawal.status = WithdrawalStatus.APPROVED
            logger.info("Withdrawal %s approved by admin %s", withdrawal.id, admin.id)
        else:
            withdrawal.status = WithdrawalStatus.REJECTED
            withdrawal.reject_reason = reason
            wallet = await self.get_or_create_wallet(withdrawal.user_id)
            await self.unfreeze(
                wallet,
                amount=_to_decimal(withdrawal.amount),
                withdrawal_id=withdrawal.id,
                remark=f"提现驳回 #{withdrawal.id}: {reason}",
            )
            logger.info("Withdrawal %s rejected by admin %s", withdrawal.id, admin.id)

        await self._db.flush()
        await self._db.refresh(withdrawal)
        return withdrawal

    async def mark_withdrawal_paid(
        self,
        withdrawal_id: int,
        admin: User,
        *,
        payment_reference: str,
        receipt_batch_id: int | None = None,
    ) -> WithdrawalRequest:
        """
        Admin marks an APPROVED withdrawal as PAID: deducts the frozen
        amount, accumulates total_withdrawn and records the payout.
        """
        # 统一采用 User -> WithdrawalRequest -> Wallet 锁顺序，避免与审批流程 AB-BA 死锁。
        owner_id = await self._db.scalar(
            select(WithdrawalRequest.user_id).where(WithdrawalRequest.id == withdrawal_id)
        )
        if owner_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="提现记录不存在",
            )
        await lock_fund_users(self._db, [owner_id])
        result = await self._db.execute(
            select(WithdrawalRequest)
            .where(WithdrawalRequest.id == withdrawal_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        withdrawal = result.scalar_one_or_none()
        if withdrawal is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="提现记录不存在",
            )

        if (
            (
                withdrawal.payout_batch_id is not None
                or withdrawal.in_transit_at is not None
            )
            and (
                withdrawal.payout_batch_id is None
                or receipt_batch_id != withdrawal.payout_batch_id
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="提现已加入代付批次，请在批次内核对并导入渠道回执",
            )

        if withdrawal.status != WithdrawalStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有已审核通过的提现才能标记打款",
            )

        from app.services.fund_approval_service import enforce_fund_review

        await enforce_fund_review(self._db, "WITHDRAWAL", withdrawal.id, _to_decimal(withdrawal.amount))

        withdrawal.status = WithdrawalStatus.PAID
        withdrawal.payment_reference = payment_reference
        withdrawal.paid_by = admin.id
        withdrawal.paid_at = datetime.now(timezone.utc)

        wallet = await self.get_or_create_wallet(withdrawal.user_id)
        await self.settle_withdrawal(
            wallet,
            amount=_to_decimal(withdrawal.amount),
            withdrawal_id=withdrawal.id,
            remark=f"提现打款 #{withdrawal.id}",
        )

        await self._db.flush()
        await self._db.refresh(withdrawal)

        logger.info(
            "Withdrawal %s marked paid by admin %s, ref=%s",
            withdrawal.id,
            admin.id,
            payment_reference,
        )
        return withdrawal

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    async def get_wallet_spending_summary(
        self, wallet_id: int
    ) -> tuple[Decimal, Decimal]:
        """Return exact ledger totals, sharing unchanged committed results."""
        return await wallet_summary_cache.get_summary(
            self._db, wallet_id, lambda: self._compute_wallet_spending_summary(wallet_id)
        )

    async def _compute_wallet_spending_summary(
        self, wallet_id: int
    ) -> tuple[Decimal, Decimal]:
        """Original aggregate, also used inside a pending wallet transaction."""
        abs_amount = func.abs(WalletTransaction.amount)
        stmt = select(
            func.coalesce(
                func.sum(case((WalletTransaction.type == WalletTransactionType.RECHARGE, abs_amount), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(case((WalletTransaction.type == WalletTransactionType.RECHARGE_REVERSAL, abs_amount), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            WalletTransaction.type.in_(
                                (
                                    WalletTransactionType.ORDER_PAYMENT,
                                    WalletTransactionType.SERVICE_FEE_SETTLE,
                                    WalletTransactionType.TIP_PAYMENT,
                                )
                            ),
                            abs_amount,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((WalletTransaction.type == WalletTransactionType.COUPON_SUBSIDY, abs_amount), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case((WalletTransaction.type == WalletTransactionType.COUPON_SUBSIDY_REVERSAL, abs_amount), else_=0)
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((WalletTransaction.type == WalletTransactionType.AFTERSALE_REFUND, abs_amount), else_=0)),
                0,
            ),
        ).where(WalletTransaction.wallet_id == wallet_id)
        (
            recharged_raw,
            reversed_raw,
            spent_raw,
            subsidy_raw,
            subsidy_reversed_raw,
            refunded_raw,
        ) = (await self._db.execute(stmt)).one()
        total_recharged = max(
            _ZERO,
            (_to_decimal(recharged_raw) - _to_decimal(reversed_raw)).quantize(_CENT, rounding=ROUND_HALF_UP),
        )
        net_subsidy = _to_decimal(subsidy_raw) - _to_decimal(subsidy_reversed_raw)
        total_spent = max(
            _ZERO,
            (_to_decimal(spent_raw) - net_subsidy - _to_decimal(refunded_raw)).quantize(_CENT, rounding=ROUND_HALF_UP),
        )
        return total_recharged, total_spent

    async def list_transactions(
        self,
        user_id: int,
        *,
        page: int = 1,
        page_size: int = 20,
        category: str | None = None,
    ) -> tuple[list[WalletTransaction], int]:
        """Paginated ledger entries for a user's wallet, newest first."""
        wallet = await self.get_or_create_wallet(user_id)
        from app.services.wallet_history_service import TRANSACTION_CATEGORIES

        allowed_types = TRANSACTION_CATEGORIES.get(category) if category and category != "all" else None

        count_query = select(func.count(WalletTransaction.id)).where(
            WalletTransaction.wallet_id == wallet.id
        )
        data_query = select(WalletTransaction).where(
            WalletTransaction.wallet_id == wallet.id
        )
        if allowed_types:
            count_query = count_query.where(WalletTransaction.type.in_(allowed_types))
            data_query = data_query.where(WalletTransaction.type.in_(allowed_types))

        count_result = await self._db.execute(count_query)
        total = int(count_result.scalar() or 0)

        result = await self._db.execute(
            data_query
            .order_by(WalletTransaction.created_at.desc(), WalletTransaction.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    async def list_withdrawals(
        self,
        *,
        user_id: int | None = None,
        status_filter: WithdrawalStatus | None = None,
        channel_filter: WithdrawalChannel | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[WithdrawalRequest], int]:
        """Paginated withdrawal requests, newest first. user_id=None lists all."""
        query = select(WithdrawalRequest)
        count_query = select(func.count(WithdrawalRequest.id))

        if user_id is not None:
            query = query.where(WithdrawalRequest.user_id == user_id)
            count_query = count_query.where(WithdrawalRequest.user_id == user_id)
        if status_filter is not None:
            query = query.where(WithdrawalRequest.status == status_filter)
            count_query = count_query.where(WithdrawalRequest.status == status_filter)
        if channel_filter is not None:
            query = query.where(WithdrawalRequest.channel == channel_filter)
            count_query = count_query.where(WithdrawalRequest.channel == channel_filter)

        total = int((await self._db.execute(count_query)).scalar() or 0)

        result = await self._db.execute(
            query.order_by(WithdrawalRequest.created_at.desc(), WithdrawalRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total


def get_wallet_service(db: AsyncSession) -> WalletService:
    """
    Factory function to create WalletService instance.

    Args:
        db: Async database session.

    Returns:
        WalletService instance.
    """
    return WalletService(db)

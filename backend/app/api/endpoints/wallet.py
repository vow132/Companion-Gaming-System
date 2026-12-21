"""
Wallet and withdrawal API endpoints.
User-facing endpoints for wallet balances, ledger history and withdrawals.
"""

from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DatabaseSession
from app.api.rate_limit import enforce_user_limit
from app.models.user import UserRole
from app.schemas.wallet import (
    WalletResponse,
    WalletTransactionListResponse,
    WalletTransactionResponse,
    WithdrawalCreateRequest,
    WithdrawalListResponse,
    WithdrawalQrcodeUploadResponse,
    WithdrawalQuotaResponse,
    WithdrawalResponse,
)
from app.schemas.withdrawal_payout import (
    WithdrawalChannelOptionResponse,
    WithdrawalChannelOptionsResponse,
)
from app.services.file_service import save_image_bytes, validate_image_upload
# COS 托管图片的预签名改写（LOCAL 模式零行为变化）
from app.services.url_signing import sign_urls_in_payload
from app.services.wallet_service import get_wallet_service
from app.services.withdrawal_channel_service import get_channel_options

router = APIRouter(prefix="/wallet", tags=["钱包"])

withdrawals_router = APIRouter(prefix="/withdrawals", tags=["提现"])


def _pages(total: int, page_size: int) -> int:
    return (total + page_size - 1) // page_size if total > 0 else 0


@router.get("/spending-statement", summary="导出我的月度消费账单")
async def export_spending_statement(
    current_user: CurrentUser,
    month: Annotated[str, Query(pattern=r"^(?:19|20|21)\d{2}-(?:0[1-9]|1[0-2])$")],
) -> StreamingResponse:
    from app.services.spending_statement_service import iter_spending_csv
    await enforce_user_limit(current_user.id, "spending_statement", 5, 60, code="export_rate_limited")
    return StreamingResponse(iter_spending_csv(current_user.id, month), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="spending-{month}.csv"',
                                      "Cache-Control": "no-store"})


@router.get(
    "",
    response_model=WalletResponse,
    summary="获取我的钱包",
    description="获取当前登录用户的钱包余额概览",
)
async def get_my_wallet(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> WalletResponse:
    wallet_service = get_wallet_service(db)
    wallet = await wallet_service.get_or_create_wallet(current_user.id)
    total_recharged, total_spent = await wallet_service.get_wallet_spending_summary(wallet.id)
    base = WalletResponse.model_validate(wallet)
    return base.model_copy(
        update={
            "total_recharged": total_recharged,
            "total_spent": total_spent,
        }
    )


@router.get(
    "/transactions",
    response_model=WalletTransactionListResponse,
    summary="获取钱包流水",
    description="分页获取当前登录用户的钱包流水（时间倒序）",
)
async def list_my_transactions(
    current_user: CurrentUser,
    db: DatabaseSession,
    page: Annotated[int, Query(ge=1, description="页码")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页数量")] = 20,
    cursor: Annotated[str | None, Query(max_length=2048, description="签名流水游标")] = None,
    category: Annotated[
        Literal["all", "spend", "recharge", "refund", "income", "withdraw"] | None,
        Query(description="流水分类筛选"),
    ] = None,
) -> WalletTransactionListResponse:
    wallet_service = get_wallet_service(db)
    from app.services.wallet_history_service import list_wallet_cursor, wallet_cursor

    if cursor:
        wallet = await wallet_service.get_or_create_wallet(current_user.id)
        transactions, total = await list_wallet_cursor(db, wallet.id, cursor=cursor, user_id=current_user.id,
                                                      category=category, page_size=page_size, page=page)
    else:
        transactions, total = await wallet_service.list_transactions(current_user.id, page=page, page_size=page_size, category=category)
    return WalletTransactionListResponse(
        items=[WalletTransactionResponse.model_validate(tx) for tx in transactions],
        total=total,
        page=page,
        page_size=page_size,
        pages=_pages(total, page_size),
        next_cursor=wallet_cursor(transactions[-1], user_id=current_user.id, category=category, page_size=page_size,
                                  page=page + 1, total=total) if transactions and page * page_size < total else None,
    )


@withdrawals_router.post(
    "/qrcode",
    response_model=WithdrawalQrcodeUploadResponse,
    status_code=201,
    summary="上传收款二维码",
    description="上传提现收款二维码图片（PNG/JPEG/WebP，<=10MB），保存到当前用户专属目录",
)
async def upload_withdrawal_qrcode(
    current_user: CurrentUser,
    db: DatabaseSession,
    file: UploadFile = File(..., description="二维码图片"),
) -> WithdrawalQrcodeUploadResponse:
    """
    Upload a payment QR code image for withdrawals.

    - Any logged-in non-admin account
    - PNG/JPEG/WebP up to 10MB, magic bytes verified
    - Stored under uploads/withdrawals/{user_id}/ (per-user isolation);
      the returned URL must be referenced by the subsequent withdrawal
      create request
    """
    if current_user.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员无需上传提现二维码",
        )
    if current_user.role == UserRole.USER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="老板账号暂不支持自助提现，如需退回余额请联系平台客服",
        )

    await enforce_user_limit(current_user.id, "withdrawal_qrcode", 10, 60, code="upload_rate_limited")
    data, suffix, content_type = await validate_image_upload(file)
    name = Path(file.filename or "qrcode").name
    if not name or len(name) > 255:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="文件名无效",
        )
    url = await save_image_bytes(
        data, suffix, f"withdrawals/{current_user.id}", db, content_type=content_type
    )
    result = WithdrawalQrcodeUploadResponse(
        url=url,
        name=name,
        size=len(data),
        content_type=content_type,
    )
    return await sign_urls_in_payload(db, result, current_user)


def _validate_qrcode_url(qrcode_url: str, user_id: int) -> str:
    """A withdrawal QR code must live in the applicant's own upload folder."""
    prefix = f"/uploads/withdrawals/{user_id}/"
    if not qrcode_url.startswith(prefix) or len(qrcode_url) <= len(prefix):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="二维码图片路径无效",
        )
    filename = qrcode_url[len(prefix):]
    if "/" in filename or "\\" in filename or filename in {".", ".."}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="二维码图片路径无效",
        )
    return qrcode_url


@withdrawals_router.post(
    "",
    response_model=WithdrawalResponse,
    status_code=201,
    summary="申请提现",
    description="创建提现申请并冻结对应金额（仅普通登录用户）；可携带 qrcode_url 收款二维码",
)
async def create_withdrawal(
    payload: WithdrawalCreateRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> WithdrawalResponse:
    qrcode_url = payload.qrcode_url
    if qrcode_url is not None:
        qrcode_url = _validate_qrcode_url(qrcode_url, current_user.id)

    wallet_service = get_wallet_service(db)
    withdrawal = await wallet_service.create_withdrawal(
        current_user,
        amount=payload.amount,
        channel=payload.channel,
        account_name=payload.account_name,
        account_no=payload.account_no,
        qrcode_url=qrcode_url,
    )
    # COS 模式：收款二维码改写成预签名 URL（LOCAL 模式原样返回）。
    return (
        await sign_urls_in_payload(db, [WithdrawalResponse.model_validate(withdrawal)], current_user)
    )[0]


@withdrawals_router.get(
    "/channels",
    response_model=WithdrawalChannelOptionsResponse,
    summary="可用的提现渠道",
    description="返回各提现渠道（支付宝/微信/银行卡）及当前是否对外开放（BANK 始终开放）",
)
async def get_withdrawal_channels(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> WithdrawalChannelOptionsResponse:
    options = await get_channel_options(db)
    return WithdrawalChannelOptionsResponse(
        items=[WithdrawalChannelOptionResponse(**opt) for opt in options]
    )


@withdrawals_router.get(
    "/quota",
    response_model=WithdrawalQuotaResponse,
    summary="我的提现机会",
    description=(
        "按后台配置的刷新规则实时计算当前登录用户的提现机会"
        "（INTERVAL：按本人上次提现滚动计时；DAILY_NOON：自然日 12:00 全站刷新；被驳回的申请不占机会）"
    ),
)
async def get_my_withdrawal_quota(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> WithdrawalQuotaResponse:
    wallet_service = get_wallet_service(db)
    quota = await wallet_service.get_withdrawal_quota(current_user)
    return WithdrawalQuotaResponse(
        available=quota.available,
        mode=quota.mode,
        interval_hours=quota.interval_hours,
        next_refresh_at=quota.next_refresh_at,
        withdrawal_fee_rate=quota.withdrawal_fee_rate,
    )


@withdrawals_router.get(
    "/mine",
    response_model=WithdrawalListResponse,
    summary="我的提现记录",
    description="分页获取当前登录用户的提现记录（时间倒序）",
)
async def list_my_withdrawals(
    current_user: CurrentUser,
    db: DatabaseSession,
    page: Annotated[int, Query(ge=1, description="页码")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页数量")] = 20,
) -> WithdrawalListResponse:
    wallet_service = get_wallet_service(db)
    withdrawals, total = await wallet_service.list_withdrawals(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )
    return WithdrawalListResponse(
        # COS 模式：本次本人的收款二维码改写成预签名 URL。
        items=await sign_urls_in_payload(
            db, [WithdrawalResponse.model_validate(w) for w in withdrawals], current_user
        ),
        total=total,
        page=page,
        page_size=page_size,
        pages=_pages(total, page_size),
    )

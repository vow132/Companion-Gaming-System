"""管理员：邮件设置（SMTP）与邮箱验证码开关。

防锁死设计：注册/登录验证码只在「开关打开 **且** SMTP 已测试发信成功」时
生效（``SiteSetting.smtp_ready``）。修改任何连接参数都会清空测试成功
状态，必须重新测试；测试邮件只发给当前管理员自己的邮箱——保证打开
登录验证码的那个人一定能收到验证码，不会把自己锁在门外。万一仍然
锁死，用 ``python -m scripts.disable_email_codes`` 在服务器上关闭。
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import DatabaseSession, get_current_admin
from app.api.rate_limit import enforce_user_limit
from app.models.site_setting import SiteSetting
from app.models.user import User
from app.schemas.mail import MailSettingsResponse, MailSettingsUpdate, MailTestResponse
from app.services import mail_service
from app.services.site_setting_service import get_or_create_site_setting

router = APIRouter(prefix="/admin/mail", tags=["admin-mail"])

_CONNECTION_FIELDS = (
    "smtp_host",
    "smtp_port",
    "smtp_security",
    "smtp_username",
    "smtp_from_email",
)


async def _unverified_user_count(db) -> int:
    return int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.is_active.is_(True), User.is_verified.is_(False)
                )
            )
        ).scalar()
        or 0
    )


async def _response(db, setting: SiteSetting) -> MailSettingsResponse:
    return MailSettingsResponse(
        unverified_user_count=await _unverified_user_count(db),
        smtp_host=setting.smtp_host,
        smtp_port=setting.smtp_port,
        smtp_security=setting.smtp_security or "ssl",
        smtp_username=setting.smtp_username,
        password_set=bool(setting.smtp_password),
        smtp_from_email=setting.smtp_from_email,
        smtp_from_name=setting.smtp_from_name,
        smtp_verified_at=setting.smtp_verified_at,
        register_email_code_enabled=bool(setting.register_email_code_enabled),
        login_email_code_enabled=bool(setting.login_email_code_enabled),
        register_email_code_required=setting.register_email_code_required,
        login_email_code_required=setting.login_email_code_required,
    )


@router.get("/settings", response_model=MailSettingsResponse, summary="获取邮件设置")
async def get_mail_settings(
    db: DatabaseSession,
    _admin: Annotated[User, Depends(get_current_admin)],
) -> MailSettingsResponse:
    return await _response(db, await get_or_create_site_setting(db))


@router.put("/settings", response_model=MailSettingsResponse, summary="修改邮件设置")
async def update_mail_settings(
    payload: MailSettingsUpdate,
    db: DatabaseSession,
    current_admin: Annotated[User, Depends(get_current_admin)],
) -> MailSettingsResponse:
    setting = await get_or_create_site_setting(db)
    changed = False
    for field in _CONNECTION_FIELDS:
        value = getattr(payload, field)
        if field == "smtp_from_email" and value is not None:
            value = str(value)
        if getattr(setting, field) != value:
            setattr(setting, field, value)
            changed = True
    if payload.smtp_password is not None:
        new_password = payload.smtp_password or None
        if new_password != setting.smtp_password:
            setting.smtp_password = new_password
            changed = True
    setting.smtp_from_name = payload.smtp_from_name
    setting.register_email_code_enabled = payload.register_email_code_enabled
    setting.login_email_code_enabled = payload.login_email_code_enabled
    if changed:
        # 连接参数变了：之前的测试结果不再可信，验证码暂停生效直到重新测试
        setting.smtp_verified_at = None
    setting.updated_by = current_admin.id
    await db.flush()
    return await _response(db, setting)


@router.post("/test", response_model=MailTestResponse, summary="发送测试邮件")
async def send_test_mail(
    db: DatabaseSession,
    current_admin: Annotated[User, Depends(get_current_admin)],
) -> MailTestResponse:
    """用已保存的配置给当前管理员发一封测试邮件；成功后邮箱验证码才会生效。"""
    await enforce_user_limit(current_admin.id, "mail_test", 5, 60, code="mail_test_rate_limited")
    setting = await get_or_create_site_setting(db)
    config = mail_service.SmtpConfig.from_setting(setting)
    if config is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="请先填写并保存 SMTP 服务器和发件邮箱")
    site_name = setting.site_name or "游戏服务平台"
    to = current_admin.email
    # 发信最多 15 秒：先结束当前事务，不占着连接等 SMTP
    await db.commit()
    try:
        await mail_service.send_mail(
            config,
            to=to,
            subject=f"【{site_name}】SMTP 测试邮件",
            text=(
                "这是一封测试邮件，收到说明邮件设置正确。\n\n"
                "测试成功后，已开启的注册 / 登录邮箱验证码会立即生效。"
            ),
        )
    except mail_service.MailError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"发送失败：{exc}") from exc
    setting = await get_or_create_site_setting(db)
    # 发信期间配置被改过（另一个管理员保存了新参数）就不标记为已验证
    if mail_service.SmtpConfig.from_setting(setting) != config:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="测试期间邮件设置已被修改，请重新测试")
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    setting.smtp_verified_at = now
    setting.updated_by = current_admin.id
    await db.flush()
    return MailTestResponse(
        message=f"测试邮件已发送到 {mail_service.mask_email(to)}",
        sent_to=mail_service.mask_email(to),
        smtp_verified_at=now,
    )

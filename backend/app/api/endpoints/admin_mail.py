"""管理员邮件设置。首次测试激活；轮换已验证连接前先测试候选配置。"""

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
    await db.refresh(setting, with_for_update=True)
    original = mail_service.SmtpConfig.from_setting(setting)
    candidate = payload.model_copy(update={
        "smtp_password": setting.smtp_password if payload.smtp_password is None else payload.smtp_password,
    })
    if original and original.password and payload.smtp_password is None and any(
        getattr(candidate, field) != getattr(setting, field)
        for field in ("smtp_host", "smtp_port", "smtp_security", "smtp_username")
    ):
        raise HTTPException(400, "更换服务器或登录账号时，请重新填写新服务器的发信授权码")
    proposed = mail_service.SmtpConfig.from_setting(candidate)
    changed = any(getattr(candidate, key) != getattr(setting, key) for key in (*_CONNECTION_FIELDS, "smtp_password"))
    verified_at = setting.smtp_verified_at
    if changed and setting.smtp_ready and proposed:
        before = (original, verified_at, setting.register_email_code_enabled, setting.login_email_code_enabled)
        recipient = current_admin.email
        await db.commit()
        await enforce_user_limit(current_admin.id, "mail_test", 5, 60, code="mail_test_rate_limited")
        await _test_connection(proposed, recipient)
        await db.refresh(setting, with_for_update=True)
        current = (mail_service.SmtpConfig.from_setting(setting), setting.smtp_verified_at,
                   setting.register_email_code_enabled, setting.login_email_code_enabled)
        if before != current:
            raise HTTPException(409, "测试期间邮件设置已修改，请刷新后保存")
        verified_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    elif changed:
        if setting.smtp_ready and (payload.register_email_code_enabled or payload.login_email_code_enabled):
            raise HTTPException(400, "邮箱验证已启用，请填写并测试新发信配置")
        verified_at = None
    for field in _CONNECTION_FIELDS:
        setattr(setting, field, getattr(candidate, field))
    if payload.smtp_password is not None:
        setting.smtp_password = payload.smtp_password or None
    setting.smtp_from_name = payload.smtp_from_name
    setting.register_email_code_enabled = payload.register_email_code_enabled
    setting.login_email_code_enabled = payload.login_email_code_enabled
    setting.smtp_verified_at = verified_at
    setting.updated_by = current_admin.id
    await db.flush()
    return await _response(db, setting)


async def _test_connection(config: mail_service.SmtpConfig, recipient: str) -> None:
    try:
        await mail_service.send_mail(
            config, to=recipient, subject="游戏服务平台 · SMTP 测试邮件",
            text="这是一封管理员发信配置测试邮件。",
        )
    except mail_service.MailError as exc:
        raise HTTPException(400, f"测试发送失败：{exc}") from exc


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
    to = current_admin.email
    # 发信最多 15 秒：先结束当前事务，不占着连接等 SMTP
    await db.commit()
    await _test_connection(config, to)
    setting = await get_or_create_site_setting(db)
    await db.refresh(setting, with_for_update=True)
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

"""邮箱验证码：签发、校验、发送（注册 / 登录二次验证）。

规则
----
- 6 位数字，10 分钟有效，一次性使用；库里只存 HMAC 摘要。
- 同一邮箱同一用途：60 秒内只能发一封，1 小时最多 10 封（库内计数，多
  worker / 重启后仍然有效）；按 IP 的限流在 API 层另加。
- 每条验证码最多尝试 5 次。尝试次数先「预占」再比对，并用独立会话立即提交：
  请求失败时业务会话会回滚，如果计数写在业务会话里，错误次数永远累计不上；
  先预占也挡住了并发撞库（100 个并发请求不能同时拿到 attempts=0）。
- 发新码时作废同邮箱同用途的旧码，只有最新一封有效。
- 登录验证码额外绑定 ``challenge_id``（登录挑战令牌里的随机 ID）。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.core.config import settings
from app.models.email_code import EmailCode, EmailCodeLock
from app.services import mail_service

PURPOSES = ("register", "login", "password_reset")
CODE_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
RESEND_INTERVAL_SECONDS = 60
HOURLY_LIMIT = 10
RETENTION = timedelta(days=1)

_PURPOSE_LABELS = {"register": "注册", "login": "登录", "password_reset": "重置密码"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _digest(email: str, purpose: str, code: str) -> str:
    message = f"{purpose}:{normalize_email(email)}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def _too_many(message: str, retry_after: int) -> HTTPException:
    retry_after = max(1, int(retry_after))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": "email_code_rate_limited", "message": message, "retry_after": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


def _invalid(message: str = "验证码错误或已过期") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "email_code_invalid", "message": message},
    )


@dataclass
class IssuedCode:
    id: int
    code: str
    expires_at: datetime


async def issue(
    db: AsyncSession,
    *,
    email: str,
    purpose: str,
    ip_address: str | None = None,
    challenge_id: str | None = None,
) -> IssuedCode:
    """生成并落库一条验证码（不发送）；超过发送频率抛 429。"""
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}")
    email = normalize_email(email)
    now = _now()

    # Lock a durable unique row even when no previous code exists. The insert
    # waits for concurrent issuers and the row lock lives until commit/rollback.
    lock_key = hashlib.sha256(f"{purpose}:{email}".encode()).hexdigest()
    await db.execute(mysql_insert(EmailCodeLock).values(key=lock_key, touched_at=now).on_duplicate_key_update(touched_at=now))
    await db.execute(select(EmailCodeLock.key).where(EmailCodeLock.key == lock_key).with_for_update())

    latest = (
        await db.execute(
            select(EmailCode.created_at, EmailCode.consumed_at)
            .where(EmailCode.email == email, EmailCode.purpose == purpose)
            .order_by(EmailCode.created_at.desc(), EmailCode.id.desc())
            .limit(1)
            .with_for_update()
        )
    ).one_or_none()
    # 最新一封已经被成功使用（旧码只会被「更新的码」作废，最新一封被消费只能
    # 是验证通过）：说明本人收得到邮件，登录成功后立刻退出再登录不受 60 秒限制。
    # 每小时 10 封的上限照常计数。
    if latest is not None and latest.consumed_at is None:
        wait = RESEND_INTERVAL_SECONDS - int((now - latest.created_at).total_seconds())
        if wait > 0:
            raise _too_many(f"验证码已发送，请 {wait} 秒后再试", wait)

    hour_ago = now - timedelta(hours=1)
    sent_last_hour = len((
        await db.execute(
            select(EmailCode.id).where(
                EmailCode.email == email,
                EmailCode.purpose == purpose,
                EmailCode.created_at > hour_ago,
            ).with_for_update()
        )
    ).scalars().all())
    if sent_last_hour >= HOURLY_LIMIT:
        oldest = (
            await db.execute(
                select(func.min(EmailCode.created_at)).where(
                    EmailCode.email == email,
                    EmailCode.purpose == purpose,
                    EmailCode.created_at > hour_ago,
                )
            )
        ).scalar()
        retry = int((oldest + timedelta(hours=1) - now).total_seconds()) if oldest else 3600
        raise _too_many("验证码发送次数过多，请稍后再试", retry)

    # 只有最新一封有效：旧码立即作废（避免多封邮件里的码都能用）
    await db.execute(
        update(EmailCode)
        .where(
            EmailCode.email == email,
            EmailCode.purpose == purpose,
            EmailCode.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    code = f"{secrets.randbelow(10**6):06d}"
    row = EmailCode(
        email=email,
        purpose=purpose,
        code_hash=_digest(email, purpose, code),
        challenge_id=challenge_id,
        attempts=0,
        expires_at=now + CODE_TTL,
        created_at=now,
        ip_address=(ip_address or "")[:64] or None,
    )
    db.add(row)
    await db.flush()
    return IssuedCode(id=row.id, code=code, expires_at=row.expires_at)


async def recent_login_challenge(db: AsyncSession, email: str) -> tuple[str, int] | None:
    """60 秒内刚给这个邮箱发过、仍可用的登录验证码 → ``(challenge_id, 剩余等待秒数)``。

    用户提交密码后关掉弹窗又点了一次登录：不能因为「60 秒内只能发一封」
    就让他卡住，而是把新挑战绑到刚发出的那封邮件上，邮件里的码照样能用。
    """
    now = _now()
    row = (
        await db.execute(
            select(EmailCode.challenge_id, EmailCode.created_at)
            .where(
                EmailCode.email == normalize_email(email),
                EmailCode.purpose == "login",
                EmailCode.consumed_at.is_(None),
                EmailCode.expires_at > now,
                EmailCode.attempts < MAX_ATTEMPTS,
                EmailCode.challenge_id.is_not(None),
            )
            .order_by(EmailCode.created_at.desc(), EmailCode.id.desc())
            .limit(1)
        )
    ).one_or_none()
    if row is None:
        return None
    wait = RESEND_INTERVAL_SECONDS - int((now - row.created_at).total_seconds())
    if wait <= 0:
        return None
    return row.challenge_id, wait


async def discard(db: AsyncSession, code_id: int) -> None:
    """发送失败时删掉刚签发的码：不占用发送频率，用户可以立即重试。"""
    await db.execute(delete(EmailCode).where(EmailCode.id == code_id))


async def _reserve_attempt(code_id: int) -> bool:
    """独立会话里原子地占用一次尝试机会；已用完返回 False。"""
    from app.db import session as session_module

    async with session_module.async_session_factory() as session:
        result = await session.execute(
            update(EmailCode)
            .where(EmailCode.id == code_id, EmailCode.attempts < MAX_ATTEMPTS,
                   EmailCode.consumed_at.is_(None), EmailCode.expires_at > _now())
            .values(attempts=EmailCode.attempts + 1)
        )
        await session.commit()
        return result.rowcount == 1


async def verify(
    db: AsyncSession,
    *,
    email: str,
    purpose: str,
    code: str | None,
    challenge_id: str | None = None,
) -> None:
    """校验并消费验证码；失败抛 400（中文原因）。

    消费写在业务会话里：后续步骤失败（例如用户名被占用）整体回滚时验证码
    仍然可用，用户改完资料可以直接重提。
    """
    email = normalize_email(email)
    code = (code or "").strip()
    if not code:
        raise _invalid("请输入邮箱验证码")
    conditions = [
        EmailCode.email == email,
        EmailCode.purpose == purpose,
        EmailCode.consumed_at.is_(None),
        EmailCode.expires_at > _now(),
    ]
    if challenge_id is not None:
        conditions.append(EmailCode.challenge_id == challenge_id)
    row = (
        await db.execute(
            select(EmailCode.id, EmailCode.code_hash, EmailCode.attempts)
            .where(*conditions)
            .order_by(EmailCode.created_at.desc(), EmailCode.id.desc())
            .limit(1)
        )
    ).one_or_none()
    if row is None:
        raise _invalid()
    if row.attempts >= MAX_ATTEMPTS:
        raise _invalid("验证码错误次数过多，请重新获取")
    # Reserve before comparing even a correct code. Concurrent guesses can
    # perform no more than MAX_ATTEMPTS comparisons across workers.
    if not await _reserve_attempt(row.id):
        raise _invalid("验证码错误次数过多，请重新获取")
    if not (code.isdigit() and len(code) == 6) or not hmac.compare_digest(
        _digest(email, purpose, code), row.code_hash
    ):
        raise _invalid()
    consumed = await db.execute(
        update(EmailCode)
        .where(EmailCode.id == row.id, EmailCode.consumed_at.is_(None), EmailCode.attempts <= MAX_ATTEMPTS,
               EmailCode.expires_at > _now())
        .values(consumed_at=_now())
    )
    if consumed.rowcount != 1:  # 并发的另一个请求刚用掉
        raise _invalid()


def render(site_name: str, purpose: str, code: str) -> tuple[str, str, str]:
    """返回 (subject, text, html)。"""
    label = _PURPOSE_LABELS.get(purpose, "")
    minutes = int(CODE_TTL.total_seconds() // 60)
    site = site_name or "游戏服务平台"
    subject = f"【{site}】{label}验证码 {code}"
    text = (
        f"您的{label}验证码是：{code}\n\n"
        f"{minutes} 分钟内有效，请勿泄露给他人。\n"
        "如果这不是您本人的操作，请忽略本邮件"
        + ("，并尽快修改密码。" if purpose == "login" else "。")
    )
    warn = "，并尽快修改密码" if purpose == "login" else ""
    html = (
        '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;'
        'max-width:480px;margin:0 auto;padding:24px;color:#1f2329">'
        f'<p style="font-size:14px;color:#646a73;margin:0 0 8px">{_escape(site)}</p>'
        f'<p style="font-size:16px;margin:0 0 16px">您的{label}验证码是：</p>'
        '<p style="font-size:32px;font-weight:700;letter-spacing:8px;margin:0 0 16px;'
        f'font-family:Menlo,Consolas,monospace">{code}</p>'
        f'<p style="font-size:13px;color:#646a73;margin:0">{minutes} 分钟内有效，请勿泄露给他人。'
        f"如果这不是您本人的操作，请忽略本邮件{warn}。</p></div>"
    )
    return subject, text, html


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


async def issue_and_send(
    db: AsyncSession,
    setting,
    *,
    email: str,
    purpose: str,
    ip_address: str | None = None,
    challenge_id: str | None = None,
) -> IssuedCode:
    """签发 → 提交 → 发送；发送失败删除该码并返回 503。

    先提交再发信：SMTP 最多可能卡 15 秒，不能一直占着数据库连接和事务。
    """
    config = mail_service.SmtpConfig.from_setting(setting)
    if config is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="邮件服务未配置")
    site_name = setting.site_name
    issued = await issue(
        db, email=email, purpose=purpose, ip_address=ip_address, challenge_id=challenge_id
    )
    await db.commit()
    subject, text, html = render(site_name, purpose, issued.code)
    try:
        await mail_service.send_mail(config, to=normalize_email(email), subject=subject, text=text, html=html)
    except mail_service.MailError as exc:
        await discard(db, issued.id)
        await db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_send_failed", "message": "验证码邮件发送失败，请稍后重试"},
        ) from exc
    return issued


async def cleanup_old_codes(db: AsyncSession, *, batch_size: int = 5000) -> int:
    """删除一天前的验证码记录（分批，避免长事务）。"""
    cutoff = _now() - RETENTION
    total = 0
    while True:
        ids = (
            await db.execute(
                select(EmailCode.id).where(EmailCode.created_at < cutoff).limit(batch_size)
            )
        ).scalars().all()
        if not ids:
            await db.execute(delete(EmailCodeLock).where(EmailCodeLock.touched_at < cutoff))
            await db.commit()
            return total
        await db.execute(delete(EmailCode).where(EmailCode.id.in_(ids)))
        await db.commit()
        total += len(ids)

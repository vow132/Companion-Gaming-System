"""
Authentication API endpoints.
Handles user registration, login, and token management.
"""


import logging
import time

from fastapi import APIRouter, BackgroundTasks, Request, status
from fastapi.exceptions import HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentSessionId, CurrentUser, DatabaseSession
from app.api.rate_limit import enforce_key_limit
from app.core import redis_client
from app.core.client_ip import client_ip_from_request
from app.core.post_commit import run_after_commit
from app.core.security import (
    LOGIN_CHALLENGE_TTL,
    ahash_password,
    create_login_challenge,
    token_session_version,
    verify_token,
)
from app.models.user import User
from app.schemas.user import (
    EmailCodeRequest,
    EmailCodeSentResponse,
    LoginChallengeResponse,
    LoginResendRequest,
    LoginVerifyRequest,
    MessageResponse,
    PasswordChange,
    PasswordResetRequest,
    TokenRefresh,
    TokenResponse,
    UserLogin,
    UserRegister,
    UserResponse,
    UserUpdate,
)
from app.core.config import settings
from app.services import captcha_service, email_code_service, rate_limit_service, user_session_service
from app.services.connection_manager import get_connection_manager
from app.services.mail_service import mask_email
from app.services.publish_permission_service import can_publish_effective
from app.services.site_setting_service import (
    get_login_session_days,
    get_or_create_site_setting,
)
from app.services.user_service import get_user_service

router = APIRouter(prefix="/auth", tags=["认证"])
logger = logging.getLogger(__name__)


async def _send_password_reset_code(email: str, ip: str) -> None:
    """找回密码发信（后台独立会话）：账号不存在/停用/冷却/邮件未配置
    一律静默，只记日志。请求路径同步发信时，耗时与 429/503 报错都能
    枚举注册邮箱；异步化后响应特征与账号存在性无关。"""
    try:
        from app.db import session as session_module

        async with session_module.async_session_factory() as db:
            setting = await get_or_create_site_setting(db)
            user = await get_user_service(db).get_user_by_email(email)
            if user is not None and user.is_active:
                await email_code_service.issue_and_send(
                    db, setting, email=user.email, purpose="password_reset", ip_address=ip
                )
            await db.commit()
    except Exception:
        logger.exception("后台发送找回密码验证码失败")


@router.post("/password-reset/code", response_model=MessageResponse, summary="获取找回密码验证码")
async def send_password_reset_code(
    payload: EmailCodeRequest,
    db: DatabaseSession,
    request: Request,
    background_tasks: BackgroundTasks,
):
    ip = client_ip_from_request(request)
    email = email_code_service.normalize_email(str(payload.email))
    await enforce_key_limit(f"password_reset_code:ip:{ip}", 10, 3600, code="email_code_rate_limited")
    # 邮箱维度限流对存在/不存在的邮箱一视同仁，防代理池轮换 IP 刷单账号
    await enforce_key_limit(f"password_reset_code:email:{email}", 10, 3600, code="email_code_rate_limited")
    setting = await get_or_create_site_setting(db)
    if setting.registration_captcha_enabled and not await captcha_service.averify(
        payload.captcha_id, payload.captcha_code, "register"
    ):
        raise HTTPException(400, detail={"code": "captcha_invalid", "message": "图形验证码错误或已过期"})
    background_tasks.add_task(_send_password_reset_code, email, ip)
    return MessageResponse(message="若邮箱对应有效账号，验证码已发送，请检查邮箱", success=True)


@router.post("/password-reset", response_model=MessageResponse, summary="通过邮箱重置密码")
async def reset_password(payload: PasswordResetRequest, db: DatabaseSession, request: Request):
    ip = client_ip_from_request(request)
    await enforce_key_limit(f"password_reset:ip:{ip}", 20, 600, code="password_reset_rate_limited")
    # 账号维度限流：仅 IP 限流时代理池可对单账号无限撞验证码
    await enforce_key_limit(
        f"password_reset:email:{email_code_service.normalize_email(str(payload.email))}",
        10, 600, code="password_reset_rate_limited",
    )
    await email_code_service.verify(db, email=str(payload.email), purpose="password_reset", code=payload.code)
    user = await get_user_service(db).get_user_by_email(str(payload.email))
    if user is None or not user.is_active:
        raise HTTPException(400, detail="验证码错误或已过期")
    # Serialized with other password/session mutations; all old tokens become invalid.
    from sqlalchemy import select
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    await db.refresh(user)
    user.hashed_password = await ahash_password(payload.new_password)
    user.token_version += 1
    sids = await user_session_service.revoke_all(db, user.id, "password_changed")
    await _close_revoked_sessions(user.id, sids, code=4001, reason="password changed")
    return MessageResponse(message="密码已重置，请重新登录", success=True)

# 撞库防护（次数, 窗口秒）：按 IP 放宽到 60 次/分钟，同一网吧/工作室共用出口
# IP 的打手集中上线不会被误伤；账号跨 IP 累计 5 次失败/15 分钟后需图形
# 验证码（滑动窗口 retry_after 即退避，不做账号硬锁定，防恶意锁号）。
# 邮箱+IP 硬限流单独放宽，避免与账号失败阈值共用时误伤同 IP 正常登录。
LOGIN_IP_LIMIT = (60, 60)
LOGIN_ACCOUNT_LIMIT = (5, 900)
LOGIN_EMAIL_IP_LIMIT = (30, 900)


async def _user_response(db: AsyncSession, user: User) -> UserResponse:
    """构造带实际发单权限快照的用户响应。

    ``can_publish`` 是「是否已开通」，前端不能直接当作能否发单：全站开关
    关闭时未开通用户也能发单，被封禁用户则始终不能。这里每次请求都读取
    最新站点设置，避免客户端拿旧快照做错误判断。
    """
    setting = await get_or_create_site_setting(db)
    required = bool(setting.publish_permission_required)
    from app.services.media_access import is_voice_key, voice_review_url
    from app.services.url_signing import key_from_url
    voice_key = key_from_url(user.voice_url)
    voice_url = voice_review_url(voice_key) if voice_key and is_voice_key(voice_key) and int(voice_key.split("/")[1]) == user.id else user.voice_url
    return UserResponse.model_validate(user).model_copy(
        update={
            "can_publish_effective": can_publish_effective(user, required=required),
            "voice_url": voice_url,
        }
    )


class CaptchaResponse(BaseModel):
    captcha_id: str = Field(description="验证码ID")
    image: str = Field(description="base64 data URI 图片")


async def _close_revoked_sessions(
    user_id: int,
    sids: list[str],
    *,
    code: int = user_session_service.WS_CLOSE_DEVICE_LIMIT,
    reason: str = "device limit",
) -> None:
    """被吊销会话的设备：事务提交后关闭其 WebSocket。

    默认 4002/device limit（登录淘汰）；改密码等账号级失效传 4001
    + "password changed"，客户端据此先验证会话再决定是否重连。
    """
    if not sids:
        return
    manager = get_connection_manager()
    for sid in sids:
        await run_after_commit(
            lambda s=sid: manager.invalidate_session(user_id, s, code, reason)
        )


async def _issue_session_tokens(
    db: AsyncSession,
    request: Request,
    user: User,
    *,
    device_id: str | None,
    remember: bool,
) -> TokenResponse:
    """建立设备会话并签发令牌（注册、登录、登录验证码三处共用）。

    超过同时在线设备上限时淘汰最早登录的设备；refresh 令牌与会话同时到期
    （勾选免登录 = 后台「登录保持天数」，否则 24 小时）。
    """
    session, revoked_sids = await user_session_service.start_session(
        db,
        user,
        device_id=device_id,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip_from_request(request),
        remember=remember,
    )
    if revoked_sids:
        from sqlalchemy import select

        from app.models.user_session import UserSession
        limited = set((await db.scalars(select(UserSession.sid).where(
            UserSession.user_id == user.id, UserSession.sid.in_(revoked_sids),
            UserSession.revoked_reason == "device_limit",
        ))).all())
        await _close_revoked_sessions(user.id, [sid for sid in revoked_sids if sid in limited])
        await _close_revoked_sessions(user.id, [sid for sid in revoked_sids if sid not in limited],
                                      code=4001, reason="session replaced")
    tokens = get_user_service(db).create_tokens(
        user, session.sid, refresh_expires_at=session.expires_at
    )
    request.state.voice_session_token = tokens["access_token"]
    return TokenResponse(
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        token_type=tokens["token_type"],
        expires_in=tokens["expires_in"],
        user=await _user_response(db, user),
    )


def _challenge_expired() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "login_challenge_expired", "message": "登录验证已超时，请重新登录"},
    )


# login_challenge 生命周期：令牌本身无状态，核验成功后在 TTL 内仍可重放
# 重发/换会话。这里跟踪 cid 的消费与重发次数（Redis 共享，故障降级内存，
# 模式同 admin_security 的 reauth）。只记录已消费/已重发的 cid，未知 cid
# 放行，兼容上线前签发的挑战与无 Redis 多 worker 的历史行为。
LOGIN_CHALLENGE_MAX_RESENDS = 3
_LOGIN_CHALLENGE_STATE_TTL = 600
# cid -> [过期 monotonic 时间, 重发次数, 是否已消费]
_login_challenge_state: dict[str, list] = {}


def _challenge_memory_state(cid: str, *, create: bool = False) -> list | None:
    now = time.monotonic()
    state = _login_challenge_state.get(cid)
    if state is not None and state[0] <= now:
        del _login_challenge_state[cid]
        state = None
    if not create:
        return state
    for key in [k for k, v in _login_challenge_state.items() if v[0] <= now]:
        del _login_challenge_state[key]
    if state is None:
        if len(_login_challenge_state) >= 10000:
            oldest = min(_login_challenge_state, key=lambda k: _login_challenge_state[k][0])
            del _login_challenge_state[oldest]
        state = [now + _LOGIN_CHALLENGE_STATE_TTL, 0, False]
        _login_challenge_state[cid] = state
    return state


async def _challenge_is_consumed(cid: str) -> bool:
    state = _challenge_memory_state(cid)
    consumed = bool(state[2]) if state is not None else False
    try:
        client = redis_client.get_redis()
        if client is not None:
            value = await client.get(redis_client.key("login_challenge_consumed", cid))
            return value is not None or consumed
    except Exception:
        logger.exception("读取登录挑战消费状态失败，降级使用内存")
    return consumed


async def _consume_challenge(cid: str) -> None:
    state = _challenge_memory_state(cid, create=True)
    state[0] = time.monotonic() + _LOGIN_CHALLENGE_STATE_TTL
    state[2] = True
    try:
        client = redis_client.get_redis()
        if client is not None:
            await client.set(
                redis_client.key("login_challenge_consumed", cid), "1",
                ex=_LOGIN_CHALLENGE_STATE_TTL,
            )
    except Exception:
        logger.exception("写入登录挑战消费状态失败，降级使用内存")


async def _challenge_resend_count(cid: str) -> int:
    state = _challenge_memory_state(cid)
    count = int(state[1]) if state is not None else 0
    try:
        client = redis_client.get_redis()
        if client is not None:
            value = await client.get(redis_client.key("login_challenge_resend", cid))
            return max(int(value) if value is not None else 0, count)
    except Exception:
        logger.exception("读取登录挑战重发状态失败，降级使用内存")
    return count


async def _record_challenge_resend(cid: str) -> None:
    state = _challenge_memory_state(cid, create=True)
    state[1] = int(state[1]) + 1
    try:
        client = redis_client.get_redis()
        if client is not None:
            key = redis_client.key("login_challenge_resend", cid)
            count = int(await client.incr(key))
            if count == 1:
                await client.expire(key, _LOGIN_CHALLENGE_STATE_TTL)
            state[1] = max(int(state[1]), count)
    except Exception:
        logger.exception("写入登录挑战重发状态失败，降级使用内存")


async def _load_challenge(db: AsyncSession, token: str) -> tuple[User, dict]:
    """解析登录挑战令牌；过期、伪造、账号状态变化（停用/改密码）一律要求重新登录。"""
    payload = verify_token(token, token_type="login_challenge")
    if payload is None or not payload.get("cid"):
        raise _challenge_expired()
    if await _challenge_is_consumed(str(payload["cid"])):
        raise _challenge_expired()
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError) as err:
        raise _challenge_expired() from err
    user = await get_user_service(db).get_user_by_id(user_id)
    if user is None or token_session_version(payload) != user.token_version:
        raise _challenge_expired()
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账户已被禁用")
    return user, payload


@router.get(
    "/captcha",
    response_model=CaptchaResponse,
    summary="获取图形验证码",
    description="返回验证码ID和base64图片，5分钟内一次性使用；scene=login 时须提供 email",
)
async def get_captcha(
    request: Request,
    db: DatabaseSession,
    scene: str = "register",
    email: EmailStr | None = None,
) -> CaptchaResponse:
    import base64

    scene = (scene or "register").strip().lower()
    if scene == "accept":
        # 接单验证码必须绑定订单+用户，只能走 /orders/accept-captcha?order_id=；
        # 保留这个老入口会绕过绑定，直接拒绝。
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="接单验证码请从订单详情获取",
        )
    if scene not in ("register", "login"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="验证码场景无效",
        )

    setting = await get_or_create_site_setting(db)
    if scene == "login" and email is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="请提供登录邮箱")
    if scene == "register" and not setting.registration_captcha_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="注册验证码已关闭",
        )

    ip = client_ip_from_request(request)
    register_limit = captcha_service.rate_limit_for(scene)
    if not await captcha_service.acheck_rate_limit(
        captcha_service.scene_rate_key(scene, ip), register_limit
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "captcha_rate_limited",
                "message": "请求过于频繁，请稍后再试",
                "retry_after": 3,
            },
        )
    # PIL 图片生成放线程池，避免注册页高频刷新时阻塞事件循环
    captcha_id, png_bytes = await captcha_service.acreate(
        scene, subject=email_code_service.normalize_email(str(email)) if scene == "login" else None
    )
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return CaptchaResponse(
        captcha_id=captcha_id,
        image=f"data:image/png;base64,{b64}",
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="用户注册",
    description="注册新用户账户，返回JWT令牌",
)
async def register(
    user_data: UserRegister,
    db: DatabaseSession,
    request: Request,
) -> TokenResponse:
    """
    Register a new user account.

    - **email**: Valid email address (must be unique)
    - **username**: Display name (2-50 characters)
    - **password**: Password (minimum 6 characters)
    - Public registration always creates a USER account
    """
    await enforce_key_limit(f"register:ip:{client_ip_from_request(request)}", 30, 60, code="register_rate_limited")
    user_service = get_user_service(db)
    setting = await get_or_create_site_setting(db)

    email_verified = False
    if setting.register_email_code_required:
        # 邮箱验证码已经替代图形验证码（图形码在获取邮箱验证码时校验过）
        await email_code_service.verify(
            db, email=user_data.email, purpose="register", code=user_data.email_code
        )
        email_verified = True
    elif setting.registration_captcha_enabled:
        # 注册验证码是否开启由后台控制；关闭时不校验、请求可不带验证码字段
        if not await captcha_service.averify(
            user_data.captcha_id, user_data.captcha_code, "register"
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="验证码错误或已过期",
            )

    # Register user. 发单/接单默认权限由站点设置决定，客户端不能自选。
    # 后续任何一步失败都会整体回滚，邮箱验证码也随之恢复可用。
    user = await user_service.register_user(
        user_data,
        can_publish=setting.registration_default_can_publish,
        can_accept=setting.registration_default_can_accept,
    )
    if email_verified:
        user.is_verified = True
        await db.flush()

    # 营销：绑定邀请人、发新人券 / 被邀请人券（与注册同一事务）
    from app.services import marketing_service

    await marketing_service.on_user_registered(db, user, user_data.invite_code)

    return await _issue_session_tokens(
        db,
        request,
        user,
        device_id=user_data.device_id,
        remember=user_data.remember_device,
    )


@router.post(
    "/email-code",
    response_model=EmailCodeSentResponse,
    summary="获取注册邮箱验证码",
    description="后台开启注册邮箱验证时使用；开启了图形验证码则先校验图形验证码",
)
async def send_register_email_code(
    payload: EmailCodeRequest,
    db: DatabaseSession,
    request: Request,
) -> EmailCodeSentResponse:
    setting = await get_or_create_site_setting(db)
    if not setting.register_email_code_required:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="注册无需邮箱验证码"
        )
    ip = client_ip_from_request(request)
    await enforce_key_limit(
        f"email_code:register:ip:{ip}", 20, 3600, code="email_code_rate_limited"
    )
    if setting.registration_captcha_enabled and not await captcha_service.averify(
        payload.captcha_id, payload.captcha_code, "register"
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "captcha_invalid", "message": "图形验证码错误或已过期"},
        )
    email = str(payload.email)
    if await get_user_service(db).get_user_by_email(email) is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该邮箱已注册")
    await email_code_service.issue_and_send(
        db, setting, email=email, purpose="register", ip_address=ip
    )
    return EmailCodeSentResponse(
        masked_email=mask_email(email_code_service.normalize_email(email)),
        resend_after=email_code_service.RESEND_INTERVAL_SECONDS,
        expires_in=int(email_code_service.CODE_TTL.total_seconds()),
    )


@router.post(
    "/login",
    response_model=TokenResponse | LoginChallengeResponse,
    summary="用户登录",
    description=(
        "使用邮箱和密码登录。后台开启登录邮箱验证时，密码正确后返回"
        " verification_required=true 与挑战令牌，并向账号邮箱发送验证码，"
        "再调用 /auth/login/verify 换取令牌"
    ),
)
async def login(
    credentials: UserLogin,
    db: DatabaseSession,
    request: Request,
) -> TokenResponse | LoginChallengeResponse:
    ip = client_ip_from_request(request)
    await enforce_key_limit(f"login:ip:{ip}", *LOGIN_IP_LIMIT, code="login_rate_limited")
    await enforce_key_limit(
        f"login:email_ip:{email_code_service.normalize_email(credentials.email)}:{ip}",
        *LOGIN_EMAIL_IP_LIMIT,
        code="login_rate_limited",
    )
    account_key = f"login:email:{email_code_service.normalize_email(credentials.email)}"
    if settings.RATE_LIMIT_ENABLED:
        allowed, retry_after = await rate_limit_service.acheck(account_key, *LOGIN_ACCOUNT_LIMIT, record=False)
        if not allowed and not await captcha_service.averify(
            credentials.captcha_id, credentials.captcha_code, "login",
            subject=email_code_service.normalize_email(credentials.email),
        ):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail={"code": "login_captcha_required", "message": "登录尝试较多，请完成图形验证码后继续",
                        "captcha_required": True, "retry_after": retry_after},
                headers={"Retry-After": str(retry_after)},
            )
    try:
        user = await get_user_service(db).authenticate_user(
            email=credentials.email,
            password=credentials.password,
        )
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED and settings.RATE_LIMIT_ENABLED:
            # Failures survive request rollback in the shared limiter, while
            # successful logins never spend or reset the account's budget.
            await rate_limit_service.acheck(account_key, *LOGIN_ACCOUNT_LIMIT)
        raise

    setting = await get_or_create_site_setting(db)
    if not setting.login_email_code_required:
        return await _issue_session_tokens(
            db,
            request,
            user,
            device_id=credentials.device_id,
            remember=credentials.remember_device,
        )

    # 需要邮箱验证码：60 秒内刚发过就复用那封邮件（重复点登录不会卡住）；
    # 若该 challenge_id 已被消费，则必须重新签发，防止把新验证码绑到已失效挑战上。
    recent = await email_code_service.recent_login_challenge(db, user.email)
    if recent is not None and await _challenge_is_consumed(recent[0]):
        recent = None
    if recent is not None:
        challenge_id, resend_after = recent
    else:
        challenge_id = None
        resend_after = email_code_service.RESEND_INTERVAL_SECONDS
    token, challenge_id = create_login_challenge(
        user.id,
        remember=credentials.remember_device,
        session_version=user.token_version,
        challenge_id=challenge_id,
    )
    if recent is None:
        await email_code_service.issue_and_send(
            db, setting, email=user.email, purpose="login", ip_address=ip,
            challenge_id=challenge_id,
        )
    return LoginChallengeResponse(
        challenge_token=token,
        masked_email=mask_email(user.email),
        resend_after=resend_after,
        expires_in=int(LOGIN_CHALLENGE_TTL.total_seconds()),
    )


@router.post(
    "/login/verify",
    response_model=TokenResponse,
    summary="提交登录邮箱验证码",
)
async def login_verify(
    payload: LoginVerifyRequest,
    db: DatabaseSession,
    request: Request,
) -> TokenResponse:
    from sqlalchemy import select

    ip = client_ip_from_request(request)
    await enforce_key_limit(f"login_verify:ip:{ip}", 30, 60, code="login_rate_limited")
    user, claims = await _load_challenge(db, payload.challenge_token)
    cid = str(claims["cid"])
    # 账号/cid 维度限流：仅 IP 限流时代理池可对单账号无限撞验证码
    await enforce_key_limit(f"login_verify:user:{user.id}", 10, 600, code="login_rate_limited")
    await enforce_key_limit(f"login_verify:cid:{cid}", 10, 600, code="login_rate_limited")
    # 串行化同一用户的 login/verify 与 login/resend，并延后到提交后再写 Redis 消费标记。
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    await email_code_service.verify(
        db,
        email=user.email,
        purpose="login",
        code=payload.code,
        challenge_id=cid,
    )
    # 核验成功在事务提交后消费挑战：避免 DB 回滚时 Redis 提前毒化导致 60 秒锁死。
    await run_after_commit(lambda cid=cid: _consume_challenge(cid))
    if not user.is_verified:
        # 收到了发往账号邮箱的验证码 = 邮箱真实可用
        user.is_verified = True
        await db.flush()
    return await _issue_session_tokens(
        db,
        request,
        user,
        device_id=payload.device_id,
        remember=bool(claims.get("rem")),
    )


@router.post(
    "/login/resend",
    response_model=EmailCodeSentResponse,
    summary="重发登录邮箱验证码",
)
async def login_resend(
    payload: LoginResendRequest,
    db: DatabaseSession,
    request: Request,
) -> EmailCodeSentResponse:
    from sqlalchemy import select
    from app.models.email_code import EmailCode

    ip = client_ip_from_request(request)
    await enforce_key_limit(f"login_resend:ip:{ip}", 10, 600, code="email_code_rate_limited")
    user, claims = await _load_challenge(db, payload.challenge_token)
    cid = str(claims["cid"])
    if await _challenge_resend_count(cid) >= LOGIN_CHALLENGE_MAX_RESENDS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "email_code_rate_limited",
                    "message": "验证码重发次数过多，请重新登录", "retry_after": 600},
            headers={"Retry-After": "600"},
        )
    setting = await get_or_create_site_setting(db)
    if not setting.login_email_code_required:
        raise _challenge_expired()
    # 串行化同一用户的 verify 与 resend，防止已核验的 cid 仍发出新码。
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    consumed_row = await db.scalar(
        select(EmailCode.id)
        .where(
            EmailCode.email == email_code_service.normalize_email(user.email),
            EmailCode.purpose == "login",
            EmailCode.challenge_id == cid,
            EmailCode.consumed_at.is_not(None),
        )
        .limit(1)
    )
    if consumed_row is not None or await _challenge_is_consumed(cid):
        raise _challenge_expired()
    await email_code_service.issue_and_send(
        db, setting, email=user.email, purpose="login", ip_address=ip,
        challenge_id=cid,
    )
    # 仅成功发信消耗重发次数，冷却 429 不计数
    await _record_challenge_resend(cid)
    return EmailCodeSentResponse(
        masked_email=mask_email(user.email),
        resend_after=email_code_service.RESEND_INTERVAL_SECONDS,
        expires_in=int(email_code_service.CODE_TTL.total_seconds()),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="刷新令牌",
    description="使用刷新令牌获取新的访问令牌",
)
async def refresh_token(
    token_data: TokenRefresh,
    db: DatabaseSession,
    request: Request,
) -> TokenResponse:
    """
    Refresh access token using refresh token.

    - **refresh_token**: Valid refresh token
    """
    user_service = get_user_service(db)

    await enforce_key_limit(f"refresh:ip:{client_ip_from_request(request)}", 120, 60, code="refresh_rate_limited")
    # Refresh tokens
    tokens = await user_service.refresh_access_token(token_data.refresh_token)

    # Get user for response
    from app.core.security import verify_token
    payload = verify_token(tokens["access_token"], token_type="access")
    user = await user_service.get_user_by_id(int(payload["sub"]))

    request.state.voice_session_token = tokens["access_token"]
    return TokenResponse(
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        token_type=tokens["token_type"],
        expires_in=tokens["expires_in"],
        user=await _user_response(db, user),
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="获取当前用户",
    description="获取当前登录用户的信息",
)
async def get_current_user_info(
    db: DatabaseSession,
    current_user: CurrentUser,
) -> UserResponse:
    """
    Get current authenticated user information.

    Requires valid JWT token in Authorization header.
    """
    return await _user_response(db, current_user)


@router.put(
    "/me",
    response_model=UserResponse,
    summary="更新用户信息",
    description="更新当前用户的个人信息",
)
async def update_current_user(
    update_data: UserUpdate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> UserResponse:
    """
    Update current user profile.

    - **username**: New display name (optional)
    - **avatar_url**: Avatar image URL (optional)
    - **phone**: Phone number (optional)
    - **bio**: Personal biography (optional)
    """
    user_service = get_user_service(db)

    updated_user = await user_service.update_user(current_user, update_data)

    return await _user_response(db, updated_user)


@router.post(
    "/change-password",
    response_model=TokenResponse,
    summary="修改密码",
    description="修改当前用户的密码；本设备保持登录，其他设备登录状态立即失效",
)
async def change_password(
    password_data: PasswordChange,
    current_user: CurrentUser,
    db: DatabaseSession,
    current_sid: CurrentSessionId,
    request: Request,
) -> TokenResponse:
    """
    Change current user's password.

    - **current_password**: Current password for verification
    - **new_password**: New password (minimum 6 characters)

    改密码会自增账号的会话版本号，使此前签发的全部令牌作废（其他设备与
    已建立的 WebSocket 一起失效）。当前设备的会话保留，并用新版本号
    重新签发一对令牌返回，客户端替换保存即可。
    """
    user_service = get_user_service(db)
    # 改密此前无限流：持有效令牌可无限爆破原密码并高频打 bcrypt 线程池
    ip = client_ip_from_request(request)
    await enforce_key_limit(
        f"change_password:user:{current_user.id}:ip:{ip}", 10, 600,
        code="change_password_rate_limited",
    )
    await enforce_key_limit(
        f"change_password:user:{current_user.id}", 20, 3600,
        code="change_password_rate_limited",
    )

    user = await user_service.change_password(
        user=current_user,
        current_password=password_data.current_password,
        new_password=password_data.new_password,
        current_sid=current_sid,
    )

    # 只吊销其他设备的会话；当前 SID 保留并签发新版本令牌。
    await user_session_service.revoke_others(
        db, user.id, keep_sid=current_sid, reason="password_changed"
    )
    # 改密码不是「设备超限」：用 4001 + password changed 关闭其他设备，
    # 客户端收到后按账号级会话失效处理（不要显示「账号在其他设备登录」）。
    # The current SID survives, but its existing sockets authenticated with the
    # old token version must reconnect using the newly issued access token too.
    await run_after_commit(lambda: get_connection_manager().invalidate_user_connections(
        user.id, code=user_session_service.WS_CLOSE_SESSION_INVALIDATED, reason="password changed",
    ))

    # 当前设备的会话不变，新 refresh 与它同时到期
    session = await user_session_service.get_valid_session(db, current_sid, user.id)
    if session is not None:
        tokens = user_service.create_tokens(
            user, current_sid, refresh_expires_at=session.expires_at, refresh_generation=session.refresh_generation
        )
    else:
        tokens = user_service.create_tokens(
            user, current_sid, refresh_expires_days=await get_login_session_days(db)
        )

    request.state.voice_session_token = tokens["access_token"]
    return TokenResponse(
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        token_type=tokens["token_type"],
        expires_in=tokens["expires_in"],
        user=await _user_response(db, user),
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="用户登出",
    description="登出当前用户（客户端应删除令牌）",
)
async def logout(
    current_user: CurrentUser,
    db: DatabaseSession,
    current_sid: CurrentSessionId,
) -> MessageResponse:
    """
    Logout current user.

    吊销当前设备的会话（该 token 立即失效），并断开对应 WebSocket。
    """
    if current_sid:
        await user_session_service.revoke_session(db, current_sid, "logout")
        manager = get_connection_manager()
        await run_after_commit(
            lambda: manager.invalidate_session(
                current_user.id, current_sid, 4001, "logout"
            )
        )
    return MessageResponse(message="登出成功", success=True)

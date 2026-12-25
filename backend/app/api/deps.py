"""
API dependencies module.
FastAPI dependency injection functions for authentication and authorization.
"""

import logging
import re
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.exc import (
    DataError,
    DBAPIError,
    IntegrityError,
    TimeoutError as SQLAlchemyTimeoutError,
)
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from app.core.security import token_session_version, verify_token
from app.db import session as session_module
from app.db.session import get_async_session
from app.models.admin_audit import AdminAuditLog
from app.models.user import BOOSTER_ONLY_DETAIL, HALL_FORBIDDEN_DETAIL, User, UserRole
from app.models.user_session import UserSession
from app.services import user_session_service
from app.services import admin_audit_service  # noqa: F401

logger = logging.getLogger(__name__)

# HTTP Bearer token security scheme
security = HTTPBearer(
    scheme_name="JWT",
    description="JWT Bearer token authentication",
    auto_error=False,
)


async def _create_admin_audit(db: AsyncSession) -> None:
    """管理员写操作的审计尝试记录：独立会话立即提交。

    此前审计行 db.add 在业务会话里，岗位校验/二次认证 403、业务抛错
    回滚时审计行一并丢弃——最该留痕的事件恰好不留痕。现在尝试记录先
    独立落库，业务会话里只留一个 transient 对象供 before_flush 事件与
    endpoint 填充 changes/reason/target_ids，结束时由
    ``_finalize_admin_audit`` 回填。审计写不进去时管理员写操作
    fail-closed（503），不允许无审计地改数据。
    """
    log: AdminAuditLog = db.info["admin_audit"]
    try:
        row = AdminAuditLog(
            actor_id=log.actor_id, method=log.method, path=log.path,
            reason=log.reason, ip_address=log.ip_address,
            session_id=log.session_id,
            target_ids=dict(log.target_ids) if log.target_ids is not None else None,
            changes=list(log.changes or []),
        )
        async with session_module.async_session_factory() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            db.info["admin_audit_id"] = row.id
    except Exception as exc:
        logger.exception("管理员审计尝试记录写入失败")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="审计服务暂不可用，请稍后重试",
        ) from exc


def _status_code_for_exception(exc: BaseException) -> int:
    """将业务/框架异常映射为准确的 HTTP 状态码用于审计记录。"""
    if isinstance(exc, HTTPException):
        return exc.status_code
    if isinstance(exc, RequestValidationError):
        return status.HTTP_422_UNPROCESSABLE_ENTITY
    if isinstance(exc, IntegrityError):
        return status.HTTP_409_CONFLICT
    if isinstance(exc, DataError):
        return status.HTTP_400_BAD_REQUEST
    if isinstance(exc, (SQLAlchemyTimeoutError, DBAPIError)):
        return status.HTTP_503_SERVICE_UNAVAILABLE
    return status.HTTP_500_INTERNAL_SERVER_ERROR


async def finalize_admin_audit(db: AsyncSession, status_code: int) -> None:
    """把业务结果回填到独立提交的审计行（写入独立 status_code 列，不污染 changes）。

    回填是幂等的（pop admin_audit_id），保证只执行一次。回填失败只记日志：
    尝试记录已落库，不能让审计回填掩盖业务结果或原异常。
    """
    audit_id = db.info.pop("admin_audit_id", None)
    db.info.pop("admin_audit_pending_status", None)
    if audit_id is None:
        return
    try:
        log: AdminAuditLog = db.info["admin_audit"]
        async with session_module.async_session_factory() as session:
            await session.execute(
                update(AdminAuditLog)
                .where(AdminAuditLog.id == audit_id)
                .values(
                    status_code=status_code,
                    reason=(log.reason or "")[:500] or None,
                    target_ids=dict(log.target_ids) if log.target_ids is not None else None,
                    changes=list(log.changes or []),
                )
            )
            await session.commit()
    except Exception:
        logger.exception("管理员审计结果回填失败，audit_id=%s", audit_id)


_finalize_admin_audit = finalize_admin_audit


async def get_current_user(
    request: HTTPConnection,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(security),
    ],
    db: Annotated[AsyncSession, Depends(get_async_session, scope="function")],
) -> User:
    """
    Dependency to get the current authenticated user from JWT token.

    Extracts and validates the JWT token from the Authorization header,
    then retrieves the corresponding user from the database.

    Args:
        credentials: HTTP Bearer credentials containing the JWT token.
        db: Async database session.

    Returns:
        Authenticated User model instance.

    Raises:
        HTTPException: 401 if token is missing, invalid, or user not found.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未提供认证令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # Verify and decode token
    payload = verify_token(token, token_type="access")

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效或过期的令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Extract user ID from token
    user_id_str = payload.get("sub")

    if user_id_str is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的令牌内容",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = int(user_id_str)
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的用户标识",
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    # 设备会话校验：sid 必须对应一条未吊销、未过期的会话。
    # 老令牌没有 sid（上线前签发的）→ 401，客户端自动重登（老板 2026-10-22 确认）。
    sid = payload.get("sid")
    if not sid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=user_session_service.session_invalidated_detail(),
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Fetch user and validate the device session in one round trip
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    result = await db.execute(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            User.id == user_id,
            UserSession.sid == sid,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    )
    user = result.scalar_one_or_none()

    if user is None:
        # 会话记录给出了准确原因（改密码/管理员重置/停用/设备超限/自然过期），
        # 前端据此显示正确文案；没有记录时退回通用「会话已失效」。
        detail = await user_session_service.get_session_invalidation_detail(
            db, sid, user_id
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail or user_session_service.session_invalidated_detail(),
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 会话版本比对：改密码/被管理员重置后，此前签发的令牌全部作废。
    # 密码哈希变化对已发出的 JWT 没有任何影响（refresh 还能无限续期），
    # 只有版本号能真正让旧登录下线。
    if token_session_version(payload) != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=user_session_service.password_changed_detail(),
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账户已被禁用",
        )

    method = request.scope.get("method") or "GET"
    if user.role == UserRole.ADMIN:
        from app.core.client_ip import client_ip_from_request
        from app.services.admin_security import authorize_admin_business

        ip_address = client_ip_from_request(request)[:64]
        db.info["admin_audit_context"] = {"ip_address": ip_address, "session_id": sid,
                                         "target_ids": dict(request.path_params)}
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            # transient 对象不进业务会话：before_flush 事件与 endpoint
            # 继续往它身上填 changes/reason，尝试记录已独立提交（见
            # _create_admin_audit），业务回滚不再丢审计。
            # target_ids 只认 ASCII 数字：Unicode 上标数字能过 isdigit
            # 却让 int() 抛错（500），用 [0-9] 正则收口。
            log = AdminAuditLog(
                actor_id=user.id, method=method, path=request.url.path[:512],
                session_id=sid, ip_address=ip_address,
                target_ids={key: int(value) if key.endswith("_id") and isinstance(value, str)
                            and re.fullmatch(r"[0-9]{1,19}", value) else str(value)[:100]
                            for key, value in request.path_params.items()},
                reason=(request.headers.get("X-Admin-Reason") or "")[:500] or None,
                changes=[],
            )
            db.info["admin_audit"] = log
            await _create_admin_audit(db)
        try:
            await authorize_admin_business(user, request.url.path, method, sid)
        except HTTPException as exc:
            # yield 依赖此时尚未进入，授权失败的状态码在这里回填。
            await _finalize_admin_audit(db, exc.status_code)
            raise
    # 全部校验（含管理员岗位）通过后才暴露已验证的 sid，避免 403 后
    # request.state 残留 auth_sid 被后续代码误用。
    request.state.auth_sid = sid
    return user


async def _audited_current_user(
    request: HTTPConnection,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_async_session, scope="function")],
) -> AsyncIterator[User]:
    """CurrentUser 的审计收口：业务结束/抛错时回填审计状态码。

    get_current_user 本身被 middleware 与 get_optional_current_user 直接
    await，不能改成 yield；审计 finalize 放在这一层。依赖缓存保证同一
    请求只执行一次。CancelledError 不捕获，原样传播（尝试记录已落库）。
    """
    try:
        yield current_user
    except Exception as exc:
        await finalize_admin_audit(db, _status_code_for_exception(exc))
        raise
    if db.info.get("admin_audit_id") is not None:
        try:
            # 主会话提交前 flush，让 before_flush 捕获未落库的变更明细。
            await db.flush()
        except Exception as exc:
            await finalize_admin_audit(db, _status_code_for_exception(exc))
            raise
        route = request.scope.get("route")
        # 延迟到主会话 commit 成功后再落状态码，避免 commit 失败却误记 200。
        db.info["admin_audit_pending_status"] = getattr(route, "status_code", None) or 200


async def get_current_active_user(
    current_user: Annotated[User, Depends(_audited_current_user, scope="function")],
) -> User:
    """
    Dependency to ensure user is active.

    Args:
        current_user: Current authenticated user.

    Returns:
        Active User model instance.

    Raises:
        HTTPException: 403 if user is not active.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账户已被禁用",
        )
    return current_user


async def get_current_verified_user(
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> User:
    """
    Dependency to ensure user is verified.

    Args:
        current_user: Current active user.

    Returns:
        Verified User model instance.

    Raises:
        HTTPException: 403 if user is not verified.
    """
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账户未验证，请先完成邮箱验证",
        )
    return current_user


def require_role(*allowed_roles: UserRole):
    """
    Factory function to create role-checking dependencies.

    Args:
        allowed_roles: Roles that are allowed to access the endpoint.

    Returns:
        Dependency function that checks user role.

    Usage:
        @router.get("/admin")
        async def admin_endpoint(
            user: User = Depends(require_role(UserRole.ADMIN))
        ):
            ...
    """
    async def role_checker(
        current_user: Annotated[User, Depends(_audited_current_user, scope="function")],
    ) -> User:
        if current_user.role not in allowed_roles:
            role_names = ", ".join(role.value for role in allowed_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足，需要以下角色之一: {role_names}",
            )
        return current_user

    return role_checker


# Pre-defined role dependencies for convenience
async def get_current_booster(
    current_user: Annotated[User, Depends(_audited_current_user, scope="function")],
) -> User:
    """Only BOOSTER accounts act as boosters (老板 USER 需先申请入驻)."""
    if current_user.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员请通过管理端处理订单，不能作为打手接单",
        )
    if current_user.role != UserRole.BOOSTER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=BOOSTER_ONLY_DETAIL,
        )
    return current_user


def ensure_hall_access(user: User) -> None:
    """老板（USER）不能浏览公开大厅；打手和管理员可以。"""
    if user.role not in (UserRole.BOOSTER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=HALL_FORBIDDEN_DETAIL,
        )


async def get_current_admin(
    request: HTTPConnection,
    current_user: Annotated[User, Depends(_audited_current_user, scope="function")],
) -> User:
    from app.services.admin_security import is_sensitive, permitted, require_reauth

    method = request.scope.get("method", "GET")
    if not permitted(current_user, request.url.path, method):
        raise HTTPException(403, "当前管理员岗位没有此操作权限")
    if is_sensitive(request.url.path, method):
        # 已验证的 JWT 会话 ID 由 get_current_user 写入请求状态。
        await require_reauth(current_user, getattr(request.state, "auth_sid", None))
    return current_user


async def get_optional_current_user(
    request: HTTPConnection,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(security),
    ],
    db: Annotated[AsyncSession, Depends(get_async_session, scope="function")],
) -> User | None:
    """
    Dependency to optionally get the current user.
    Returns None if no valid token is provided instead of raising an exception.

    Args:
        credentials: HTTP Bearer credentials (optional).
        db: Async database session.

    Returns:
        User model instance or None.
    """
    if credentials is None:
        return None

    try:
        return await get_current_user(request, credentials, db)
    except HTTPException as exc:
        # 只把未认证降级为游客；403（封禁/管理员风控）等必须原样抛，
        # 否则被禁用账号会静默变成匿名继续访问公开接口。
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        if hasattr(request.state, "auth_sid"):
            delattr(request.state, "auth_sid")
        return None


async def get_current_session_id(
    request: HTTPConnection,
    _user: Annotated[User, Depends(get_current_user)],
) -> str | None:
    """读 get_current_user 已验证并写入 request.state 的设备会话 ID。

    此前这里再验签一次：令牌在两次校验间隙过期会得到 sid=None，登出
    返回成功却不吊销会话、改密码可能签发 sid=None 的死令牌。使用处都
    同时依赖 CurrentUser 且声明顺序在前（auth.py/push.py 已核查）。
    """
    return getattr(request.state, "auth_sid", None)


# Type aliases for cleaner dependency injection
CurrentUser = Annotated[User, Depends(_audited_current_user, scope="function")]
CurrentActiveUser = Annotated[User, Depends(get_current_active_user)]
CurrentVerifiedUser = Annotated[User, Depends(get_current_verified_user)]
OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]
CurrentSessionId = Annotated[str | None, Depends(get_current_session_id)]
DatabaseSession = Annotated[AsyncSession, Depends(get_async_session, scope="function")]


async def get_read_session(
    primary: Annotated[AsyncSession, Depends(get_async_session, scope="function")],
) -> AsyncIterator[AsyncSession]:
    """只读重查询用的会话：配置了 DB_READ_URL 时走副本独立会话，
    未配置时复用请求主会话（不双占主库连接池，也保留测试 override）。

    只用于看板/分析/排行榜这类允许几秒复制延迟的只读接口；任何写入
    或「写后立即读」的接口都必须用 DatabaseSession。
    """
    # AsyncSession 懒 checkout：配了副本时 primary 未被使用就不会占连接
    factory = session_module.read_session_factory
    if factory is None:
        yield primary
        return
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()


ReadDatabaseSession = Annotated[AsyncSession, Depends(get_read_session, scope="function")]

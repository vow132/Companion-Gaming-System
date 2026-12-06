"""
API dependencies module.
FastAPI dependency injection functions for authentication and authorization.
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import token_session_version, verify_token
from app.db.session import get_async_session
from starlette.requests import HTTPConnection
from app.models.admin_audit import AdminAuditLog
from app.models.user import BOOSTER_ONLY_DETAIL, HALL_FORBIDDEN_DETAIL, User, UserRole
from app.models.user_session import UserSession
from app.services import user_session_service
from app.services import admin_audit_service  # noqa: F401

# HTTP Bearer token security scheme
security = HTTPBearer(
    scheme_name="JWT",
    description="JWT Bearer token authentication",
    auto_error=False,
)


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

    request.state.auth_sid = sid
    method = request.scope.get("method")
    if user.role == UserRole.ADMIN:
        from app.services.admin_security import authorize_admin_business
        await authorize_admin_business(user, request.url.path, method or "GET", sid)
        from app.core.client_ip import client_ip_from_request
        db.info["admin_audit_context"] = {"ip_address": client_ip_from_request(request)[:64], "session_id": sid,
                                         "target_ids": dict(request.path_params)}
    if user.role == UserRole.ADMIN and method in ("POST", "PUT", "PATCH", "DELETE"):
        from app.core.client_ip import client_ip_from_request

        log = AdminAuditLog(actor_id=user.id, method=method, path=request.url.path[:512],
                            session_id=sid, ip_address=client_ip_from_request(request)[:64],
                            target_ids={key: int(value) if key.endswith("_id") and str(value).isdigit() and len(str(value)) < 20 else str(value)[:100]
                                        for key, value in request.path_params.items()},
                            reason=(request.headers.get("X-Admin-Reason") or "")[:500] or None)
        db.add(log)
        db.info["admin_audit"] = log
    return user


async def get_current_active_user(
    current_user: Annotated[User, Depends(get_current_user)],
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
        current_user: Annotated[User, Depends(get_current_user)],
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
    current_user: Annotated[User, Depends(get_current_user)],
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
    current_user: Annotated[User, Depends(get_current_user)],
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
    except HTTPException:
        return None


async def get_current_session_id(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(security),
    ],
) -> str | None:
    """只解码令牌取设备会话 ID，不查库（登出/改密码保留当前设备时用）。"""
    if credentials is None:
        return None
    payload = verify_token(credentials.credentials, token_type="access")
    if payload is None:
        return None
    return payload.get("sid")


# Type aliases for cleaner dependency injection
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentActiveUser = Annotated[User, Depends(get_current_active_user)]
CurrentVerifiedUser = Annotated[User, Depends(get_current_verified_user)]
OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]
CurrentSessionId = Annotated[str | None, Depends(get_current_session_id)]
DatabaseSession = Annotated[AsyncSession, Depends(get_async_session, scope="function")]


async def get_read_session(primary: DatabaseSession):
    """只读重查询用的会话：配置了 DB_READ_URL 时走副本，否则复用本请求的主库会话。

    只用于看板/分析/排行榜这类允许几秒复制延迟的只读接口；任何写入或
    「写后立即读」的接口都必须用 DatabaseSession。
    """
    from app.db import session as session_module

    if session_module.read_session_factory is None:
        yield primary
        return
    async with session_module.read_session_factory() as session:
        try:
            yield session
        finally:
            await session.rollback()


ReadDatabaseSession = Annotated[AsyncSession, Depends(get_read_session, scope="function")]

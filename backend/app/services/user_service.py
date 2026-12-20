"""
User service module.
Business logic for user management and authentication.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    ahash_password,
    averify_password,
    create_access_token,
    create_refresh_token,
    is_token_expired,
    token_session_version,
    verify_token,
)
from app.models.user import BoosterApplicationStatus, User, UserRole
from app.schemas.user import UserRegister, UserUpdate
from app.services import user_session_service

logger = logging.getLogger(__name__)

# 普通用户自助修改用户名的冷却期（老板要求：三个月只能改一次）；
# 管理员在后台改名走 bypass_username_cooldown，不受限。
USERNAME_CHANGE_COOLDOWN_DAYS = 90


class UserService:
    """
    Service class for user-related business logic.
    Handles authentication, registration, and user management.
    """

    def __init__(self, db: AsyncSession) -> None:
        """
        Initialize user service with database session.

        Args:
            db: Async database session.
        """
        self._db = db

    async def register_user(
        self,
        user_data: UserRegister,
        *,
        can_publish: bool | None = None,
        can_accept: bool | None = None,
    ) -> User:
        """
        Register a new user.

        Args:
            user_data: Validated registration data.
            can_publish: 新用户默认发单权限；None 时保持历史行为（允许）。
                由注册接口按站点设置传入，客户端不能自选权限。
            can_accept: 新用户默认接单权限；None 时保持历史行为（允许）。

        Returns:
            Created User instance.

        Raises:
            HTTPException: If email already exists.
        """
        # Check if email already exists
        existing_user = await self.get_user_by_email(user_data.email)
        if existing_user is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该邮箱已被注册",
            )

        # Check if username already exists. Without this, any later user can
        # claim the same display name and impersonate existing accounts in
        # chat/system messages.
        existing_username = await self._get_user_by_username(user_data.username)
        if existing_username is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该用户名已被占用",
            )

        # Create user with hashed password
        requested_role = user_data.role
        role = UserRole.USER
        if requested_role != UserRole.USER:
            logger.warning(
                "Public registration attempted non-USER role=%s, forced to USER",
                requested_role.value,
            )

        user = User(
            email=user_data.email,
            username=user_data.username,
            hashed_password=await ahash_password(user_data.password),
            role=role,
            is_active=True,
            is_verified=False,
            can_publish=True if can_publish is None else can_publish,
            can_accept=True if can_accept is None else can_accept,
        )

        self._db.add(user)
        # Two concurrent registrations with the same email/username can both
        # pass the check-then-insert above. The DB unique constraint catches
        # them; translate the IntegrityError into a clean 400 instead of a
        # raw 500.
        try:
            await self._db.flush()
        except IntegrityError as err:
            await self._db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该邮箱或用户名已被占用",
            ) from err
        await self._db.refresh(user)

        logger.info(f"Registered new user: {user.email} with role {user.role.value}")

        return user

    async def ensure_default_admin(self) -> User | None:
        """Create default admin account if it does not exist.

        The admin password MUST be supplied via the DEFAULT_ADMIN_PASSWORD
        environment variable.  If it is empty or shorter than 8 characters the
        bootstrap is skipped so the platform never starts with a well-known
        credential.
        """
        admin = await self.get_user_by_email(settings.DEFAULT_ADMIN_EMAIL)
        if admin is not None:
            if admin.role != UserRole.ADMIN:
                # 不再自动提权：注册不验证邮箱，DEFAULT_ADMIN_EMAIL 又有公开
                # 默认值。若首次部署没配 DEFAULT_ADMIN_PASSWORD（引导被跳过），
                # 任何人抢注这个邮箱，下次重启就会被提成管理员。
                logger.error(
                    "Account %s matches DEFAULT_ADMIN_EMAIL but is not an admin; "
                    "refusing to auto-promote it. Promote it manually if intended.",
                    admin.id,
                )
                return None
            return admin

        password = settings.DEFAULT_ADMIN_PASSWORD
        if not password or len(password) < 8 or password.lower().startswith("change_me"):
            logger.warning(
                "DEFAULT_ADMIN_PASSWORD is empty or too short (<8 chars). "
                "Skipping admin bootstrap. Set a strong password in your "
                "environment variables to create the default admin account."
            )
            return None

        admin = User(
            email=settings.DEFAULT_ADMIN_EMAIL,
            username=settings.DEFAULT_ADMIN_USERNAME,
            hashed_password=await ahash_password(password),
            role=UserRole.ADMIN,
            admin_role="SUPER_ADMIN",
            is_active=True,
            is_verified=True,
            booster_quota=0,
            booster_application_status=BoosterApplicationStatus.APPROVED,
        )
        self._db.add(admin)
        await self._db.flush()
        await self._db.refresh(admin)
        logger.warning("Default admin account created: %s", admin.email)
        return admin

    async def authenticate_user(
        self,
        email: str,
        password: str,
    ) -> User:
        """
        Authenticate user with email and password.

        Args:
            email: User email.
            password: Plain text password.

        Returns:
            Authenticated User instance.

        Raises:
            HTTPException: If authentication fails.
        """
        if email.lower() == settings.DEFAULT_ADMIN_EMAIL.lower():
            try:
                await self.ensure_default_admin()
            except Exception:
                logger.exception("Failed to ensure default admin during login.")

        user = await self.get_user_by_email(email)

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="邮箱或密码错误",
            )

        if not await averify_password(password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="邮箱或密码错误",
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="账户已被禁用",
            )

        logger.info(f"User authenticated: {email}")

        return user

    async def get_user_by_email(self, email: str) -> User | None:
        """
        Get user by email address.

        Args:
            email: User email.

        Returns:
            User instance or None if not found.
        """
        result = await self._db.execute(
            select(User).where(User.email == email)
        )
        return result.scalar_one_or_none()

    async def _get_user_by_username(self, username: str) -> User | None:
        """Return a user by username (case-insensitive exact match)."""
        result = await self._db.execute(
            select(User).where(User.username == username)
        )
        return result.scalar_one_or_none()

    async def get_user_by_id(self, user_id: int) -> User | None:
        """
        Get user by ID.

        Args:
            user_id: User ID.

        Returns:
            User instance or None if not found.
        """
        result = await self._db.execute(
            select(User).where(User.id == user_id)
        )
        return result.scalar_one_or_none()

    def create_tokens(
        self,
        user: User,
        sid: str | None = None,
        refresh_expires_days: int | None = None,
        refresh_expires_at: datetime | None = None,
        refresh_generation: int = 0,
    ) -> dict[str, Any]:
        """
        Create access and refresh tokens for user.

        Args:
            user: User to create tokens for.
            sid: 设备会话 ID（``user_sessions.sid``）。鉴权时校验该会话仍
                有效，被踢设备立即 401。
            refresh_expires_days: 刷新令牌有效天数（后台「登录保持天数」）。
                None 时沿用 ``settings.REFRESH_TOKEN_EXPIRE_DAYS``。
            refresh_expires_at: 刷新令牌的绝对到期时间（naive UTC，通常是设备
                会话的 ``expires_at``），优先于 ``refresh_expires_days``：令牌
                不会比会话活得更久。

        Returns:
            Dictionary containing tokens and metadata.
        """
        access_token = create_access_token(
            subject=user.id,
            additional_claims={
                "email": user.email,
                "role": user.role.value,
            },
            session_version=user.token_version,
            session_id=sid,
        )

        if refresh_expires_at is not None:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            refresh_delta = max(refresh_expires_at - now, timedelta(seconds=60))
        elif refresh_expires_days is not None:
            refresh_delta = timedelta(days=refresh_expires_days)
        else:
            refresh_delta = None
        refresh_token = create_refresh_token(
            subject=user.id,
            expires_delta=refresh_delta,
            refresh_generation=refresh_generation,
            session_version=user.token_version,
            session_id=sid,
        )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        }

    async def refresh_access_token(
        self,
        refresh_token: str,
    ) -> dict[str, Any]:
        """
        Refresh access token using refresh token.

        Args:
            refresh_token: Valid refresh token.

        Returns:
            Dictionary containing new tokens and metadata.

        Raises:
            HTTPException: If refresh token is invalid.
        """
        payload = verify_token(refresh_token, token_type="refresh")

        if payload is None:
            # 签名有效但已过期 = 登录自然到期；其他（伪造/类型不符）按会话失效，
            # 两者文案不同，前端据此准确提示。
            detail = (
                user_session_service.session_expired_detail()
                if is_token_expired(refresh_token, token_type="refresh")
                else user_session_service.session_invalidated_detail()
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail,
            )

        user_id_str = payload.get("sub")
        if user_id_str is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=user_session_service.session_invalidated_detail(),
            )

        try:
            user_id = int(user_id_str)
        except ValueError as err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=user_session_service.session_invalidated_detail(),
            ) from err

        user = await self.get_user_by_id(user_id)

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=user_session_service.session_invalidated_detail(),
            )

        # 设备会话校验：被踢下线/已登出/被管理员重置或停用的设备即使
        # refresh 未过期也不能续期。先查会话再比版本，才能让
        # admin_reset/disabled/device_limit 的精确原因不被「版本不符」
        # 统一改写成 password_changed。
        sid = payload.get("sid")
        session = await user_session_service.get_valid_session(
            self._db, sid, user.id, lock=True
        )
        if session is None:
            detail = await user_session_service.get_session_invalidation_detail(
                self._db, sid, user.id
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail
                or user_session_service.session_invalidated_detail(),
            )

        # 会话版本比对：改密码后旧 refresh 令牌不能再换出新 access，
        # 否则密码改了但旧登录可以一直续期下去。
        if token_session_version(payload) != user.token_version:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=user_session_service.password_changed_detail(),
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="账户已被禁用",
            )

        # 续签出的 refresh 令牌与设备会话同时到期：会话的绝对有效期在登录时
        # 就定了（勾选免登录 = 登录保持天数，否则 24 小时），续签不会延长它。
        if payload.get("gen", 0) != session.refresh_generation:
            raise HTTPException(401, detail=user_session_service.session_invalidated_detail())
        session.refresh_generation += 1
        await self._db.flush()
        return self.create_tokens(user, sid, refresh_expires_at=session.expires_at,
                                  refresh_generation=session.refresh_generation)

    async def update_user(
        self,
        user: User,
        update_data: UserUpdate,
        *,
        bypass_username_cooldown: bool = False,
    ) -> User:
        """
        Update user profile.

        Args:
            user: User to update.
            update_data: Update data.
            bypass_username_cooldown: 管理员改名旁路 90 天冷却
                （用户自助改名默认受限，管理员后台改名不受限）。

        Returns:
            Updated User instance.
        """
        data = update_data.model_dump(exclude_unset=True)

        # If the user is changing their username, make sure the target name
        # isn't already taken. Otherwise the DB unique constraint would
        # surface as a generic 500 — and without this check users could
        # attempt to grab an existing display name.
        new_username = data.get("username")
        username_changed = new_username is not None and new_username != user.username
        if username_changed:
            # 冷却期检查：上次改名后 90 天内（未旁路时）拒绝再次修改。
            if not bypass_username_cooldown and user.username_changed_at is not None:
                changed_at = user.username_changed_at
                # MySQL DATETIME 返回 naive，按项目时区约定补 UTC
                if changed_at.tzinfo is None:
                    changed_at = changed_at.replace(tzinfo=timezone.utc)
                cooldown = timedelta(days=USERNAME_CHANGE_COOLDOWN_DAYS)
                elapsed = datetime.now(timezone.utc) - changed_at
                if elapsed < cooldown:
                    remaining_days = max(1, (cooldown - elapsed).days)
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"用户名每 {USERNAME_CHANGE_COOLDOWN_DAYS} 天仅可修改一次，"
                            f"还需等待约 {remaining_days} 天（如有需要请联系管理员修改）"
                        ),
                    )
            collision = await self._get_user_by_username(new_username)
            if collision is not None and collision.id != user.id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="该用户名已被占用",
                )

        for field, value in data.items():
            if hasattr(user, field):
                setattr(user, field, value)

        if username_changed:
            # 存 naive UTC（项目约定：库内 DATETIME 一律 UTC 墙钟）
            user.username_changed_at = datetime.now(timezone.utc).replace(tzinfo=None)

        try:
            await self._db.flush()
        except IntegrityError as err:
            await self._db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该用户名已被占用",
            ) from err
        await self._db.refresh(user)

        logger.info(f"Updated user profile: {user.email}")

        return user

    async def change_password(
        self,
        user: User,
        current_password: str,
        new_password: str,
        *,
        current_sid: str | None = None,
    ) -> User:
        """
        Change user password.

        Args:
            user: User to change password for.
            current_password: Current password for verification.
            new_password: New password.

        Returns:
            Updated User instance.

        Raises:
            HTTPException: If current password is incorrect.
        """
        # The authentication dependency may have loaded this user before a
        # concurrent password reset committed. Serialize with reset/login and
        # compare the original version before trusting the refreshed hash.
        expected_version = user.token_version
        user = await self._db.scalar(
            select(User).where(User.id == user.id).with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or user.token_version != expected_version:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=user_session_service.password_changed_detail())
        if not user.is_active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="账户已被禁用")
        if current_sid is not None and not await user_session_service.get_valid_session(
            self._db, current_sid, user.id, lock=True
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=user_session_service.session_invalidated_detail())
        if not await averify_password(current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="当前密码错误",
            )

        user.hashed_password = await ahash_password(new_password)
        # 会话版本自增：此前签发的全部 access/refresh 令牌立即失效。
        # 改密码**只换哈希**对已发出的 JWT 没有任何约束力，旧登录可以靠
        # refresh 无限续期，必须靠版本号把其他设备踢下线。
        user.token_version += 1

        await self._db.flush()
        await self._db.refresh(user)

        logger.info(f"Password changed for user: {user.email}")

        return user

    async def deactivate_user(
        self,
        user: User,
        admin: User,
    ) -> User:
        """
        Deactivate a user account (admin only).

        Args:
            user: User to deactivate.
            admin: Admin performing the action.

        Returns:
            Updated User instance.

        Raises:
            HTTPException: If not authorized.
        """
        if admin.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="权限不足",
            )

        if user.id == admin.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能禁用自己的账户",
            )

        user.is_active = False
        from app.core.post_commit import run_after_commit
        from app.services import user_session_service
        from app.services.connection_manager import get_connection_manager
        await user_session_service.revoke_all(self._db, user.id, "disabled")
        await run_after_commit(lambda: get_connection_manager().invalidate_user_connections(user.id, reason="account disabled"))

        await self._db.flush()
        await self._db.refresh(user)

        logger.info(f"User deactivated by admin: {user.email}")

        return user

    async def submit_booster_application(
        self,
        user: User,
        game_name: str,
        current_rank: str,
        target_rank: str,
        proof_url: str,
        note: str | None = None,
        heroes: list[str] | None = None,
        rank_tags: list[str] | None = None,
        trial_voice=None,
    ) -> User:
        """Submit or update a user's booster application."""
        if user.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="管理员账号无需申请成为代练",
            )

        from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
        user = await self._db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
        if user is None or not user.is_active or user.role != UserRole.USER or user.booster_application_status == BoosterApplicationStatus.APPROVED:
            raise HTTPException(400, "当前账号不可提交入驻申请")
        if user.booster_application_status == BoosterApplicationStatus.PENDING:
            raise HTTPException(409, "入驻申请正在审核，请等待审核结果后再提交")
        previous = (await self._db.scalars(select(BoosterApplicationHistory).where(
            BoosterApplicationHistory.user_id == user.id, BoosterApplicationHistory.status == "PENDING"))).all()
        for row in previous:
            row.status = "SUPERSEDED"
            if row.voice_submission_id:
                voice = await self._db.get(VoiceSubmission, row.voice_submission_id)
                if voice and voice.status == "PENDING":
                    voice.status = "SUPERSEDED"
        user.booster_application_version = (user.booster_application_version or 0) + 1
        user.booster_application_status = BoosterApplicationStatus.PENDING
        user.booster_application_game = game_name
        user.booster_application_current_rank = current_rank
        user.booster_application_target_rank = target_rank
        user.booster_application_proof_url = proof_url
        user.booster_application_note = note
        user.reviewed_by_admin_id = None
        user.reviewed_at = None
        user.review_note = None
        self._db.add(BoosterApplicationHistory(user_id=user.id, version=user.booster_application_version,
            status="PENDING", proof_url=proof_url, voice_submission_id=trial_voice.id if trial_voice else None,
            snapshot={"username": user.username, "email": user.email, "game_name": game_name,
                "current_rank": current_rank, "target_rank": target_rank, "note": note,
                "heroes": heroes or [], "rank_tags": rank_tags or []}))

        await self._db.flush()
        await self._db.refresh(user)
        return user

    async def list_booster_applications(
        self,
        status_filter: BoosterApplicationStatus | None = None,
    ) -> list[User]:
        """List booster application users for admin review.

        Only users who actually submitted an application (status != NONE)
        are returned. Without this filter the endpoint would return every
        non-admin user on the platform as if they had applied.
        """
        query = select(User).where(User.role != UserRole.ADMIN)
        if status_filter is not None:
            query = query.where(User.booster_application_status == status_filter)
        else:
            query = query.where(
                User.booster_application_status != BoosterApplicationStatus.NONE
            )
        query = query.order_by(User.created_at.desc())

        result = await self._db.execute(query)
        return list(result.scalars().all())

    async def review_booster_application(
        self,
        admin: User,
        target_user_id: int,
        approve: bool,
        version: int | None = None,
        review_note: str | None = None,
    ) -> User:
        """Approve or reject a booster application."""
        if admin.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只有管理员可以审核申请",
            )

        from app.services.voice_moderation_service import is_voice_moderator
        if not is_voice_moderator(admin):
            raise HTTPException(403, "只有运营审核者可以审核入驻")
        user = await self._db.scalar(select(User).where(User.id == target_user_id).with_for_update()
            .execution_options(populate_existing=True))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在",
            )
        if user.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能审核管理员账号",
            )

        if (user.booster_application_status != BoosterApplicationStatus.PENDING or
            (version is not None and version != user.booster_application_version) or
            (version is None and user.booster_application_version > 1)):
            raise HTTPException(409, "申请已变更，请刷新待审列表")
        if not user.is_active:
            raise HTTPException(409, "账号状态已变更，当前不可通过申请")
        if not approve and (not review_note or not review_note.strip()):
            raise HTTPException(400, "驳回申请必须填写审核原因")
        from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
        history = await self._db.scalar(select(BoosterApplicationHistory).where(
            BoosterApplicationHistory.user_id == user.id, BoosterApplicationHistory.version == user.booster_application_version).with_for_update())
        if history is None:
            # Compatibility for an application created before migration/import.
            history = BoosterApplicationHistory(user_id=user.id, version=user.booster_application_version,
                proof_url=user.booster_application_proof_url, status="PENDING", snapshot={
                    "username": user.username, "email": user.email, "game_name": user.booster_application_game,
                    "current_rank": user.booster_application_current_rank, "target_rank": user.booster_application_target_rank,
                    "note": user.booster_application_note, "heroes": [], "rank_tags": []})
            self._db.add(history)
        if history.status != "PENDING":
            raise HTTPException(409, "申请版本已处理，请刷新待审列表")
        voice = await self._db.get(VoiceSubmission, history.voice_submission_id) if history.voice_submission_id else None
        if history.voice_submission_id and (voice is None or voice.purpose != "APPLICATION" or
                voice.application_version != history.version or voice.user_id != user.id or voice.status != "PENDING"):
            raise HTTPException(409, "申请试音版本已变更，请刷新待审列表")
        user.reviewed_by_admin_id = admin.id
        user.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        user.review_note = review_note.strip() if review_note else None
        history.status = "APPROVED" if approve else "REJECTED"
        history.reviewed_by_admin_id, history.reviewed_at, history.review_note = admin.id, user.reviewed_at, user.review_note
        if voice:
            voice.status = history.status
            voice.reviewed_by_admin_id, voice.reviewed_at, voice.review_note = admin.id, user.reviewed_at, user.review_note
        old_role = user.role

        if approve:
            user.role = UserRole.BOOSTER
            user.booster_application_status = BoosterApplicationStatus.APPROVED
            user.is_verified = True
            user.heroes = history.snapshot.get("heroes") or []
            user.rank_tags = history.snapshot.get("rank_tags") or []
            if voice:
                user.voice_url, user.voice_duration_ms = voice.url, voice.duration_ms
        else:
            user.role = UserRole.USER
            user.booster_quota = 0
            user.booster_application_status = BoosterApplicationStatus.REJECTED

        if user.role != old_role:
            # Existing HTTP tokens still read the newly approved role from the
            # database; reconnect sockets so they discard the old role snapshot.
            from app.core.post_commit import run_after_commit
            from app.services.connection_manager import get_connection_manager
            await run_after_commit(lambda: get_connection_manager().invalidate_user_connections(user.id, reason="role changed"))

        await self._db.flush()
        if audit := self._db.info.get("admin_audit"):
            audit.reason = user.review_note or "通过达人入驻申请"
        await self._db.refresh(user)
        return user


def get_user_service(db: AsyncSession) -> UserService:
    """
    Factory function to create UserService instance.

    Args:
        db: Async database session.

    Returns:
        UserService instance.
    """
    return UserService(db)

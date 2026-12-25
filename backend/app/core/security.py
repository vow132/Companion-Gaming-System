"""
Security utilities module.
Handles password hashing and JWT token generation/verification.
"""

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import anyio
import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import settings

# bcrypt 只使用前 72 字节；passlib 时代是静默截断，这里显式截断保持兼容
# （新版 bcrypt 对超长输入直接抛错）。
_BCRYPT_MAX_BYTES = 72
_BCRYPT_ROUNDS = 12


def _bcrypt_input(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


async def ahash_password(password: str) -> str:
    """bcrypt 哈希（约 200-400ms CPU）放线程池，避免冻结事件循环。"""
    return await anyio.to_thread.run_sync(hash_password, password)


async def averify_password(plain_password: str, hashed_password: str) -> bool:
    """bcrypt 校验放线程池，避免登录高峰时阻塞全站请求。"""
    return await anyio.to_thread.run_sync(verify_password, plain_password, hashed_password)


def _legacy_fernet_key() -> bytes:
    """历史密钥：由 SECRET_KEY 派生。始终保留在解密链末尾，老数据永远可解。"""
    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


@lru_cache(maxsize=8)
def _build_fernet(keys_raw: str, secret_key: str) -> MultiFernet:
    keys = [item.strip() for item in (keys_raw or "").split(",") if item.strip()]
    fernets = [Fernet(item.encode("utf-8")) for item in keys]
    fernets.append(Fernet(_legacy_fernet_key()))
    return MultiFernet(fernets)


def _get_fernet() -> MultiFernet:
    """加密用 DATA_ENCRYPTION_KEYS 的第一个；解密依次尝试全部密钥 + 旧密钥。

    与 SECRET_KEY 解耦后，令牌签名密钥泄露/轮换不再连带让历史游戏密码、
    支付商户密钥全部解不开。
    """
    return _build_fernet(settings.DATA_ENCRYPTION_KEYS, settings.SECRET_KEY)


# =============================================================================
# PASSWORD UTILITIES
# =============================================================================

def hash_password(password: str) -> str:
    """
    Hash a plain text password.

    Args:
        password: Plain text password.

    Returns:
        Hashed password string.
    """
    # 空字节会让 bcrypt 抛 ValueError 变 500；Schema 层先拦截，这里兜底
    if "\x00" in password:
        raise ValueError("密码不能包含控制字符")
    return bcrypt.hashpw(
        _bcrypt_input(password), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)
    ).decode("ascii")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a plain text password against a hash.

    Args:
        plain_password: Plain text password to verify.
        hashed_password: Hashed password to compare against.

    Returns:
        True if password matches, False otherwise.
    """
    if not hashed_password or "\x00" in plain_password:
        return False
    try:
        return bcrypt.checkpw(
            _bcrypt_input(plain_password), hashed_password.encode("ascii")
        )
    except (ValueError, TypeError, UnicodeEncodeError):
        return False


def encrypt_text(plain_text: str | None) -> str | None:
    """
    Encrypt sensitive text for storage.
    Returns None for empty input.
    """
    if plain_text is None or plain_text == "":
        return None
    # 不再 strip：游戏密码可能含首尾空格，落库裁剪会让打手登录失败。
    # 是否去空格由上层按字段决定（已核查：admin_storage 保存 COS 密钥前
    # 已 strip；EncryptedString 列类型对纯空白原样返回，支付商户密钥的
    # 规范化由其上层 schema 负责）。
    return _get_fernet().encrypt(plain_text.encode("utf-8")).decode("utf-8")


def decrypt_text(cipher_text: str | None) -> str | None:
    """
    Decrypt sensitive text.
    Returns None for invalid or empty input.
    """
    if cipher_text is None:
        return None
    value = cipher_text.strip()
    if not value:
        return None
    try:
        return _get_fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def rotate_ciphertext(cipher_text: str | None) -> str | None:
    """用当前主密钥重新加密（轮换密钥后的数据迁移用）；无法解密时原样返回。"""
    if not cipher_text or not cipher_text.strip():
        return cipher_text
    try:
        return _get_fernet().rotate(cipher_text.strip().encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return cipher_text


# =============================================================================
# JWT TOKEN UTILITIES
# =============================================================================

def create_access_token(
    subject: str | int,
    expires_delta: timedelta | None = None,
    additional_claims: dict[str, Any] | None = None,
    session_version: int = 0,
    session_id: str | None = None,
) -> str:
    """
    Create a JWT access token.

    Args:
        subject: Token subject (usually user ID).
        expires_delta: Custom expiration time. Defaults to settings value.
        additional_claims: Additional data to include in token.
        session_version: 签发时账号的 ``User.token_version``。

    Returns:
        Encoded JWT token string.
    """
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    to_encode: dict[str, Any] = {
        "sub": str(subject),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
        # 会话版本号：与数据库 User.token_version 不一致即视为失效。
        # 老令牌没有这个声明，按 0 处理，因此上线本身不会踢掉任何人。
        "ver": int(session_version or 0),
    }
    # 设备会话 ID：与 user_sessions.sid 对应。被踢设备即使 access 未过期，
    # 鉴权时也会因为会话已吊销而立即 401。
    if session_id:
        to_encode["sid"] = session_id

    if additional_claims:
        to_encode.update(additional_claims)

    return jwt.encode(
        to_encode,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def create_refresh_token(
    subject: str | int,
    expires_delta: timedelta | None = None,
    session_version: int = 0,
    session_id: str | None = None,
    refresh_generation: int = 0,
) -> str:
    """
    Create a JWT refresh token.

    Args:
        subject: Token subject (usually user ID).
        expires_delta: Custom expiration time. Defaults to settings value.
        session_version: 签发时账号的 ``User.token_version``。

    Returns:
        Encoded JWT refresh token string.
    """
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            days=settings.REFRESH_TOKEN_EXPIRE_DAYS
        )

    to_encode: dict[str, Any] = {
        "sub": str(subject),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "refresh",
        "gen": refresh_generation,
        # 刷新令牌同样绑定版本号：否则改密码后旧 refresh 还能换出新的
        # access，密码改了等于没改。
        "ver": int(session_version or 0),
    }
    if session_id:
        to_encode["sid"] = session_id

    return jwt.encode(
        to_encode,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def decode_token(token: str) -> dict[str, Any] | None:
    """
    Decode and verify a JWT token.

    Args:
        token: Encoded JWT token string.

    Returns:
        Decoded token payload or None if invalid.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            # 与 python-jose 时代一致：不校验 iat 是否在未来（多副本之间
            # 的时钟偏差不应让刚签发的令牌失效），exp 严格校验不加容差。
            options={"verify_iat": False},
        )
        return payload
    except jwt.PyJWTError:
        return None


def verify_token(token: str, token_type: str = "access") -> dict[str, Any] | None:
    """
    Verify a JWT token and check its type.

    Args:
        token: Encoded JWT token string.
        token_type: Expected token type ("access" or "refresh").

    Returns:
        Decoded token payload or None if invalid or wrong type.
    """
    payload = decode_token(token)

    if payload is None:
        return None

    if payload.get("type") != token_type:
        return None

    return payload


def is_token_expired(token: str, token_type: str = "access") -> bool:
    """判断令牌是否「签名有效但已过期」。

    ``verify_token`` 对过期与伪造令牌都返回 None。为了让刷新接口把「登录
    过期」和「令牌无效/被篡改」区分开，这里关闭 exp 校验后只验签名与类型，
    再检查声明的 exp 是否已经过去。签名错误、类型不符、缺少 exp 一律
    False（按无效令牌处理）。
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"verify_exp": False, "verify_iat": False},
        )
    except jwt.PyJWTError:
        return False

    if payload.get("type") != token_type:
        return False

    try:
        return int(payload.get("exp")) <= int(datetime.now(timezone.utc).timestamp())
    except (TypeError, ValueError):
        return False


LOGIN_CHALLENGE_TTL = timedelta(minutes=10)


def create_login_challenge(
    user_id: int,
    *,
    remember: bool,
    session_version: int,
    challenge_id: str | None = None,
) -> tuple[str, str]:
    """密码已验证、等待邮箱验证码时签发的短期挑战令牌。

    类型是 ``login_challenge``，鉴权与刷新只认 access/refresh，挑战令牌
    不能当登录态使用。``cid`` 绑定这一轮的邮箱验证码；``ver`` 绑定账号会话
    版本，期间改了密码则挑战作废。返回 ``(token, challenge_id)``。
    """
    cid = challenge_id or secrets.token_hex(16)
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": str(user_id),
            "type": "login_challenge",
            "cid": cid,
            "rem": bool(remember),
            "ver": int(session_version or 0),
            "iat": now,
            "exp": now + LOGIN_CHALLENGE_TTL,
        },
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    return token, cid


def token_session_version(payload: dict[str, Any]) -> int:
    """取令牌里的会话版本号。

    老令牌（本次改动之前签发）没有 ``ver`` 声明，一律按 0 处理：现有用户
    的 ``token_version`` 默认也是 0，所以**上线本身不会把任何已登录用户
    踢下线**，只有改密码/被重置密码才会让旧令牌失效。
    """
    try:
        return int(payload.get("ver") or 0)
    except (TypeError, ValueError):
        # 声明被篡改成非数字：当作最低版本，等同失效（签名校验之外再兜一层）
        return -1


# =============================================================================
# SQL UTILITIES
# =============================================================================

def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters so user input is treated literally.

    The backslash is used as the escape character (MySQL / SQLAlchemy default).
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

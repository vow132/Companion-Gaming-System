"""Startup checks shared by the API and scheduler without importing HTTP routes."""

from app.core.config import settings

_PLACEHOLDER_SECRET_KEYS = {
    "",
    "your_super_secret_key_change_in_production",
    "change_me_random_secret_key",
    "change-me",
    "changeme",
    "secret",
}


def _is_valid_login_email(value: str) -> bool:
    """与登录/注册接口同一套邮箱校验（pydantic EmailStr）。"""
    from pydantic import EmailStr, TypeAdapter, ValidationError

    try:
        TypeAdapter(EmailStr).validate_python(value)
        return True
    except ValidationError:
        return False


def _is_placeholder(value: str | None) -> bool:
    text = (value or "").strip()
    return text in _PLACEHOLDER_SECRET_KEYS or text.lower().startswith("change_me")


def _check_deployment_config() -> None:
    """启动前拦截会导致严重故障/漏洞的部署配置（DEBUG 开发模式除外）。"""
    if settings.DEBUG:
        if settings.WEB_CONCURRENCY > 1 and not (settings.REDIS_URL or "").strip():
            raise RuntimeError("WEB_CONCURRENCY>1 需要配置 REDIS_URL")
        return
    from cryptography.fernet import Fernet
    from sqlalchemy.engine import make_url

    db_password = make_url(settings.DB_URL).password
    if _is_placeholder(db_password):
        raise RuntimeError("数据库密码仍是占位值，拒绝启动。请运行 ./scripts/init-env.sh 生成 .env。")
    keys = [k.strip() for k in (settings.DATA_ENCRYPTION_KEYS or "").split(",") if k.strip()]
    if not keys:
        raise RuntimeError(
            "未配置 DATA_ENCRYPTION_KEYS（敏感字段加密密钥），拒绝启动。请运行 ./scripts/init-env.sh 生成 .env。"
        )
    for key in keys:
        try:
            Fernet(key.encode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("DATA_ENCRYPTION_KEYS 中有无效的 Fernet 密钥") from exc
    if _is_placeholder(settings.SECRET_KEY):
        # 用公开的默认密钥签名令牌 = 任何人都能伪造管理员令牌。
        raise RuntimeError(
            "SECRET_KEY 仍是占位默认值，拒绝启动。请在 .env 中设置一个随机长密钥"
            '（例如 python -c "import secrets;print(secrets.token_urlsafe(48))"）。'
        )
    if len(settings.SECRET_KEY) < 32:
        raise RuntimeError("SECRET_KEY 少于 32 个字符，强度不足，拒绝启动。")
    if not _is_valid_login_email(settings.DEFAULT_ADMIN_EMAIL):
        # 登录接口对邮箱做严格校验（拒绝 .local/.test 等保留域名）；引导时不校验
        # 的话会创建一个永远登录不上的管理员。
        raise RuntimeError(
            f"DEFAULT_ADMIN_EMAIL={settings.DEFAULT_ADMIN_EMAIL!r} 无法通过登录校验"
            "（不能用 .local/.test/localhost 等保留域名），请换成真实邮箱。"
        )
    if settings.WEB_CONCURRENCY > 1 and not (settings.REDIS_URL or "").strip():
        raise RuntimeError(
            "WEB_CONCURRENCY>1 需要配置 REDIS_URL：验证码、限流、在线状态和 "
            "WebSocket 推送必须跨进程共享，否则会随机出现验证码错误、推送丢失。"
        )

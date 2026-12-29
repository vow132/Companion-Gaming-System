"""岗位权限和与设备会话绑定的短期高危授权。"""
import re
import time
from datetime import UTC, datetime

from fastapi import HTTPException

from app.core import redis_client
from app.core.config import settings
from app.models.user import UserRole

REAUTH_SECONDS = 600
_reauth: dict[str, float] = {}
_OPERATOR_PREFIXES = (
    "/orders", "/games", "/products", "/product-categories", "/boosters", "/announcements", "/moderation",
    "/publish-permission", "/dashboard", "/order-analytics", "/marketing", "/after-sales", "/operational-alerts",
)
_FINANCE_PREFIXES = (
    "/withdrawals", "/withdrawal", "/withdrawal-payout", "/wallets", "/finance", "/service-fee",
    "/platform-income", "/deposit", "/recharge", "/payment/recharges", "/dashboard", "/order-analytics", "/orders", "/after-sales",
)


def admin_role(user) -> str:
    return getattr(user, "admin_role", None) or "OPERATOR"


def ensure_super_admin(user) -> None:
    if user.role != UserRole.ADMIN or admin_role(user) != "SUPER_ADMIN":
        raise HTTPException(403, "此操作仅限超级管理员")


def ensure_after_sale_review_permission(user, action: str) -> None:
    """客服仅做非资金审阅，退款划账必须由财务岗位处理。"""
    if user.role != UserRole.ADMIN:
        raise HTTPException(403, "当前管理员岗位没有此操作权限")
    role = admin_role(user)
    if action == "approve" and role not in ("FINANCE", "SUPER_ADMIN"):
        raise HTTPException(403, "售后退款划账仅限财务或超级管理员处理")
    if role not in ("SUPPORT", "FINANCE", "SUPER_ADMIN"):
        raise HTTPException(403, "当前管理员岗位没有此操作权限")


def _normalize_path(path: str) -> str:
    """路径规范化：折叠重复斜杠、去掉尾斜杠（根路径保留）。

    岗位权限按路径字符串匹配，``//admin//users``、``/admin/users/``
    这类等价写法此前会落到不同的匹配结果（多为误拒，个别前缀规则下
    也可能误放）；匹配前统一规范化。路由模板匹配需重写全部
    [0-9]+/endswith 规则，风险大于收益，暂以规范化收口残余风险。
    """
    return re.sub(r"/+", "/", path or "/").rstrip("/") or "/"


def permitted(user, path: str, method: str = "GET") -> bool:
    path = _normalize_path(path)
    if user.role != UserRole.ADMIN:
        return False
    if admin_role(user) == "SUPER_ADMIN":
        return True
    if admin_role(user) == "SUPPORT":
        suffix = path.removeprefix(settings.API_V1_PREFIX)
        if suffix == "/admin/todos" or suffix.startswith("/admin/security/reauth"):
            return True
        if suffix.startswith("/admin/support/"):
            return True
        if suffix.startswith("/admin/moderation/chat-risk/events"):
            return method in ("GET", "PATCH")
        if suffix == "/admin/users" or re.fullmatch(r"/admin/users/[0-9]+(?:/orders)?", suffix):
            return method == "GET"
        if suffix == "/admin/orders" or re.fullmatch(r"/admin/orders/[0-9]+", suffix):
            return method == "GET"
        if suffix == "/admin/after-sales":
            return method == "GET"
        if re.fullmatch(r"/admin/after-sales/[0-9]+/review", suffix):
            # The action-aware endpoint/service guard only allows reject/close.
            return method == "POST"
        return False
    if admin_role(user) not in ("OPERATOR", "FINANCE"):
        return False
    # Compatibility business URL uses the same job isolation as admin routes.
    if re.fullmatch(re.escape(settings.API_V1_PREFIX) + r"/users/[0-9]+/recalculate-credit", path):
        return method == "POST" and admin_role(user) == "OPERATOR"
    if "/admin" in path:
        suffix = path.split("/admin", 1)[-1]
    else:
        rel = path.removeprefix(settings.API_V1_PREFIX)
        if rel == "/games" or rel.startswith("/games/"):
            return admin_role(user) == "OPERATOR"
        return False
    if suffix.startswith("/security/reauth") or suffix == "/todos":
        return True
    if suffix.startswith("/support/"):
        return admin_role(user) == "OPERATOR"
    if suffix.startswith("/governance/approvals"):
        return admin_role(user) == "FINANCE"
    if suffix.startswith("/governance/exports"):
        return True  # The export domain separately checks the requested data kind.
    # 运营可审核入驻和发单权限，但不能改管理员、密码或余额。
    if suffix.startswith("/users"):
        if admin_role(user) == "OPERATOR":
            return method == "GET" or suffix.endswith(("/review", "/restrictions", "/bulk-publish-permission"))
        return (method == "GET" and suffix.endswith(("/balance", "/transactions"))) or (
            method == "POST" and suffix.endswith(("/adjust-balance", "/adjust-deposit"))
        )
    if suffix.startswith("/orders") and method != "GET":
        return suffix.endswith("/assign") if admin_role(user) == "OPERATOR" else not suffix.endswith("/assign")
    if suffix.startswith("/after-sales") and method != "GET":
        return admin_role(user) == "FINANCE"
    if suffix.startswith("/service-fee") and method != "GET":
        return False
    prefixes = _OPERATOR_PREFIXES if admin_role(user) == "OPERATOR" else _FINANCE_PREFIXES
    return any(suffix == prefix or suffix.startswith(prefix + "/") for prefix in prefixes)


def is_sensitive(path: str, method: str) -> bool:
    suffix = _normalize_path(path).split("/admin", 1)[-1]
    if suffix.startswith("/backup"):
        return "/download" in suffix or method != "GET"
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return False
    return (
        suffix.startswith("/governance/approvals")
        or suffix.startswith("/governance/settings")
        or suffix.startswith(("/payment", "/storage", "/mail", "/wallets", "/service-fee",
                              "/deposit/settings", "/withdrawal-rule", "/withdrawal-category"))
        or (suffix.startswith("/users") and (method == "PATCH" or suffix.endswith(("/reset-password", "/status", "/balance", "/adjust-balance", "/adjust-deposit"))))
        or (suffix.startswith("/orders") and not suffix.endswith("/assign"))
        or suffix.startswith("/after-sales")
        or (suffix.startswith("/withdrawals") and ("mark-paid" in suffix or "import-receipt" in suffix or "export.xls" in suffix or suffix.endswith("/review")))
    )


async def authorize_admin_business(user, path: str, method: str, sid: str) -> None:
    """业务路由的 CurrentUser 也必须遵守后台岗位，不能凭 ADMIN 绕过。"""
    suffix = _normalize_path(path).removeprefix(settings.API_V1_PREFIX)
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if method == "POST" and re.fullmatch(r"/services/[^/]+/order", suffix):
        if admin_role(user) not in ("SUPER_ADMIN", "OPERATOR"):
            raise HTTPException(403, "当前管理员岗位没有发单权限")
        await require_reauth(user, sid)
        return
    if method == "POST" and suffix in ("/uploads/presign", "/uploads/commit"):
        if admin_role(user) not in ("SUPER_ADMIN", "OPERATOR"):
            raise HTTPException(403, "当前管理员岗位没有此操作权限")
        return
    if suffix in ("/orders", "/orders/", "/orders/create", "/orders/analyze"):
        if admin_role(user) not in ("SUPER_ADMIN", "OPERATOR"):
            raise HTTPException(403, "当前管理员岗位没有发单权限")
        return
    if suffix.startswith("/orders/"):
        parts = suffix.split("/")
        # 无论 path param 是 +123 / %20123 / 1_23 等 Pydantic 可强转写法，均进入岗位与复验拦截。
        tail = "/" + "/".join(parts[3:]) if len(parts) > 3 else ""
        if tail == "/claim-control" and method == "PUT" and admin_role(user) == "OPERATOR":
            return  # The endpoint checks the individual action before changing intake or funds.
        if (
            tail == "/attachments"
            or (len(parts) == 5 and parts[3] == "attachments" and parts[4])
        ) and method in ("POST", "DELETE"):
            if admin_role(user) not in ("SUPER_ADMIN", "OPERATOR"):
                raise HTTPException(403, "当前管理员岗位没有此操作权限")
            return
        if admin_role(user) not in ("SUPER_ADMIN", "FINANCE"):
            raise HTTPException(403, "订单资金与结算操作仅限财务或超级管理员")
        await require_reauth(user, sid)


def _key(user, sid: str) -> str:
    return f"{user.id}:{sid}:{user.token_version}"


async def grant_reauth(user, sid: str) -> datetime:
    key = _key(user, sid)
    client = redis_client.get_redis()
    if client is not None:
        await client.set(redis_client.key("admin_reauth", key), "1", ex=REAUTH_SECONDS)
    else:
        now = time.monotonic()
        for stale in [k for k, expiry in _reauth.items() if expiry <= now]:
            _reauth.pop(stale, None)
        if len(_reauth) >= 10000:
            raise HTTPException(503, "验证服务繁忙，请稍后重试")
        _reauth[key] = now + REAUTH_SECONDS
    return datetime.fromtimestamp(time.time() + REAUTH_SECONDS, UTC)


async def require_reauth(user, sid: str | None) -> None:
    if not settings.ADMIN_REAUTH_REQUIRED:
        return
    client = redis_client.get_redis()
    key = _key(user, sid or "")
    valid = await client.get(redis_client.key("admin_reauth", key)) if client is not None else _reauth.get(key, 0) > time.monotonic()
    if not valid:
        raise HTTPException(403, "请先验证管理员密码", headers={"X-Admin-Reauth": "required"})

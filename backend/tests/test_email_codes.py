"""SMTP 邮件设置 + 注册 / 登录邮箱验证码 + 「N 天内免登录」。

发信层（``mail_service._send_sync``）替换成内存邮箱，其余全部走真实接口与
数据库：频率限制、尝试次数、挑战令牌、会话有效期。
"""

import re
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text, update

from app.core.config import settings
from app.models.email_code import EmailCode
from app.models.site_setting import SiteSetting
from app.models.user import User
from app.services import email_code_service, mail_service
from tests.conftest import auth_header

PASSWORD = "TestPass123"


class Mailbox:
    def __init__(self) -> None:
        self.messages = []
        self.fail_with: str | None = None

    def send(self, config, message) -> None:
        if self.fail_with:
            raise mail_service.MailError(self.fail_with)
        self.messages.append((config, message))

    def to(self, address: str) -> list:
        return [m for _, m in self.messages if m["To"] == address]

    def last_code(self, address: str) -> str:
        message = self.to(address)[-1]
        body = message.get_body(preferencelist=("plain",)).get_content()
        return re.search(r"(\d{6})", body).group(1)


@pytest.fixture
def mailbox(monkeypatch) -> Mailbox:
    box = Mailbox()
    monkeypatch.setattr(mail_service, "_send_sync", box.send)
    return box


SMTP_PAYLOAD = {
    "smtp_host": "smtp.example.com",
    "smtp_port": 465,
    "smtp_security": "ssl",
    "smtp_username": "noreply@example.com",
    "smtp_password": "app-secret",
    "smtp_from_email": "noreply@example.com",
    "smtp_from_name": "测试平台",
    "register_email_code_enabled": True,
    "login_email_code_enabled": True,
}


async def _enable_smtp(client: AsyncClient, admin_user: dict, mailbox: Mailbox, **overrides) -> dict:
    resp = await client.put(
        "/admin/mail/settings", json={**SMTP_PAYLOAD, **overrides}, headers=auth_header(admin_user)
    )
    assert resp.status_code == 200, resp.text
    test = await client.post("/admin/mail/test", headers=auth_header(admin_user))
    assert test.status_code == 200, test.text
    return test.json()


async def _disable_graphic_captcha(db_session) -> None:
    await db_session.execute(update(SiteSetting).values(registration_captcha_enabled=False))
    await db_session.commit()


def _refresh_days(token: str) -> float:
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    return (exp - datetime.now(timezone.utc)).total_seconds() / 86400


async def _age_codes(db_session, seconds: int) -> None:
    """把已发验证码的创建时间往前挪，模拟等待（绕过 60 秒重发间隔）。"""
    await db_session.execute(
        text("UPDATE email_codes SET created_at = created_at - INTERVAL :s SECOND"), {"s": seconds}
    )
    await db_session.commit()


# ---------------------------------------------------------------------------
# 后台邮件设置
# ---------------------------------------------------------------------------


async def test_codes_are_off_until_smtp_is_tested(client, admin_user, mailbox):
    public = (await client.get("/site/settings")).json()
    assert public["register_email_code_required"] is False
    assert public["login_email_code_required"] is False

    resp = await client.put(
        "/admin/mail/settings", json=SMTP_PAYLOAD, headers=auth_header(admin_user)
    )
    body = resp.json()
    assert body["password_set"] is True
    assert "smtp_password" not in body
    assert body["smtp_verified_at"] is None
    # 只保存不测试：开关打开也不生效（防止配错把所有人锁在门外）
    assert body["login_email_code_required"] is False
    assert (await client.get("/site/settings")).json()["login_email_code_required"] is False

    test = await client.post("/admin/mail/test", headers=auth_header(admin_user))
    assert test.status_code == 200, test.text
    sent = mailbox.to(admin_user["user"]["email"])
    assert len(sent) == 1 and "测试邮件" in sent[0]["Subject"]
    config = mailbox.messages[0][0]
    assert config.password == "app-secret" and config.host == "smtp.example.com"

    public = (await client.get("/site/settings")).json()
    assert public["register_email_code_required"] is True
    assert public["login_email_code_required"] is True
    assert "smtp_host" not in public and "smtp_password" not in public


async def test_smtp_rotation_keeps_verification_active(
    client, admin_user, mailbox, db_session
):
    await _enable_smtp(client, admin_user, mailbox)
    raw = (await db_session.execute(text("SELECT smtp_password FROM site_settings"))).scalar()
    assert raw and raw != "app-secret"

    # 不传密码 = 保持；只改开关不影响已验证状态
    keep = await client.put(
        "/admin/mail/settings",
        json={**SMTP_PAYLOAD, "smtp_password": None, "register_email_code_enabled": False},
        headers=auth_header(admin_user),
    )
    assert keep.json()["password_set"] is True
    assert keep.json()["smtp_verified_at"] is not None
    assert keep.json()["register_email_code_required"] is False
    assert keep.json()["login_email_code_required"] is True

    # 候选服务器不可用时原连接和验证策略继续生效。
    mailbox.fail_with = "SMTP 连接失败"
    failed = await client.put("/admin/mail/settings", json={**SMTP_PAYLOAD, "smtp_host": "smtp.other.com"},
                              headers=auth_header(admin_user))
    assert failed.status_code == 400
    active = (await client.get("/admin/mail/settings", headers=auth_header(admin_user))).json()
    assert active["smtp_host"] == SMTP_PAYLOAD["smtp_host"]
    assert active["login_email_code_required"] is True
    mailbox.fail_with = None
    # 新服务器测试成功才切换。
    moved = await client.put(
        "/admin/mail/settings",
        json={**SMTP_PAYLOAD, "smtp_password": "new-app-secret", "smtp_host": "smtp.other.com"},
        headers=auth_header(admin_user),
    )
    assert moved.json()["smtp_verified_at"] is not None
    assert moved.json()["login_email_code_required"] is True
    login = await client.post(
        "/auth/login", json={"email": admin_user["user"]["email"], "password": "AdminPass123"}
    )
    assert "challenge_token" in login.json()


async def test_failed_test_mail_does_not_enable_codes(client, admin_user, mailbox):
    await client.put("/admin/mail/settings", json=SMTP_PAYLOAD, headers=auth_header(admin_user))
    mailbox.fail_with = "SMTP 登录失败：用户名或授权码错误"
    resp = await client.post("/admin/mail/test", headers=auth_header(admin_user))
    assert resp.status_code == 400
    assert "授权码" in resp.json()["detail"]
    assert (await client.get("/site/settings")).json()["login_email_code_required"] is False


async def test_mail_settings_require_admin(client, registered_user):
    assert (await client.get("/admin/mail/settings", headers=auth_header(registered_user))).status_code == 403
    assert (await client.post("/admin/mail/test", headers=auth_header(registered_user))).status_code == 403


async def test_smtp_host_must_be_a_bare_hostname(client, admin_user):
    resp = await client.put(
        "/admin/mail/settings",
        json={**SMTP_PAYLOAD, "smtp_host": "https://smtp.qq.com"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code in (400, 422)


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------


async def test_register_with_email_code(client, admin_user, mailbox, db_session):
    await _enable_smtp(client, admin_user, mailbox)
    await _disable_graphic_captcha(db_session)
    email = "new.player@example.com"

    sent = await client.post("/auth/email-code", json={"email": email})
    assert sent.status_code == 200, sent.text
    assert sent.json()["resend_after"] == 60
    assert sent.json()["masked_email"] == "n***@example.com"
    code = mailbox.last_code(email)

    missing = await client.post(
        "/auth/register", json={"email": email, "username": "新玩家", "password": PASSWORD}
    )
    assert missing.status_code == 400
    wrong = await client.post(
        "/auth/register",
        json={"email": email, "username": "新玩家", "password": PASSWORD,
              "email_code": "000000" if code != "000000" else "111111"},
    )
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "email_code_invalid"

    ok = await client.post(
        "/auth/register",
        json={"email": email, "username": "新玩家", "password": PASSWORD,
              "email_code": code, "remember_device": True},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["user"]["is_verified"] is True
    assert _refresh_days(ok.json()["refresh_token"]) == pytest.approx(7, abs=0.01)


async def test_register_code_requires_graphic_captcha_when_enabled(
    client, admin_user, mailbox, make_captcha
):
    await _enable_smtp(client, admin_user, mailbox)
    no_captcha = await client.post("/auth/email-code", json={"email": "a@example.com"})
    assert no_captcha.status_code == 400
    assert mailbox.to("a@example.com") == []

    ok = await client.post("/auth/email-code", json={"email": "a@example.com", **make_captcha()})
    assert ok.status_code == 200, ok.text
    # 图形码已在发邮件时用掉，注册只看邮箱验证码
    reg = await client.post(
        "/auth/register",
        json={"email": "a@example.com", "username": "玩家A", "password": PASSWORD,
              "email_code": mailbox.last_code("a@example.com")},
    )
    assert reg.status_code == 201, reg.text


async def test_register_code_rate_limits_and_registered_email(
    client, admin_user, mailbox, db_session, registered_user
):
    await _enable_smtp(client, admin_user, mailbox)
    await _disable_graphic_captcha(db_session)

    taken = await client.post("/auth/email-code", json={"email": registered_user["user"]["email"]})
    assert taken.status_code == 400

    email = "rate@example.com"
    assert (await client.post("/auth/email-code", json={"email": email})).status_code == 200
    again = await client.post("/auth/email-code", json={"email": email})
    assert again.status_code == 429
    assert 0 < again.json()["detail"]["retry_after"] <= 60
    assert len(mailbox.to(email)) == 1

    # 过了 60 秒可以重发；新码生效、旧码作废
    first = mailbox.last_code(email)
    await _age_codes(db_session, 61)
    assert (await client.post("/auth/email-code", json={"email": email})).status_code == 200
    second = mailbox.last_code(email)
    if first != second:
        stale = await client.post(
            "/auth/register",
            json={"email": email, "username": "限流", "password": PASSWORD, "email_code": first},
        )
        assert stale.status_code == 400

    # 一小时最多 10 封
    for _ in range(8):
        await _age_codes(db_session, 61)
        assert (await client.post("/auth/email-code", json={"email": email})).status_code == 200
    await _age_codes(db_session, 61)
    capped = await client.post("/auth/email-code", json={"email": email})
    assert capped.status_code == 429


async def test_code_locks_after_five_wrong_attempts(client, admin_user, mailbox, db_session):
    await _enable_smtp(client, admin_user, mailbox)
    await _disable_graphic_captcha(db_session)
    email = "brute@example.com"
    await client.post("/auth/email-code", json={"email": email})
    code = mailbox.last_code(email)
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    payload = {"email": email, "username": "撞库", "password": PASSWORD}
    for _ in range(5):
        resp = await client.post("/auth/register", json={**payload, "email_code": wrong})
        assert resp.status_code == 400
    locked = await client.post("/auth/register", json={**payload, "email_code": code})
    assert locked.status_code == 400
    assert "次数过多" in locked.json()["detail"]["message"]


async def test_failed_registration_keeps_code_usable(
    client, admin_user, mailbox, db_session, registered_user
):
    await _enable_smtp(client, admin_user, mailbox)
    await _disable_graphic_captcha(db_session)
    email = "retry@example.com"
    await client.post("/auth/email-code", json={"email": email})
    code = mailbox.last_code(email)
    # 用户名被占用 → 整体回滚，验证码没有被消费
    clash = await client.post(
        "/auth/register",
        json={"email": email, "username": registered_user["user"]["username"],
              "password": PASSWORD, "email_code": code},
    )
    assert clash.status_code == 400
    ok = await client.post(
        "/auth/register",
        json={"email": email, "username": "换个名字", "password": PASSWORD, "email_code": code},
    )
    assert ok.status_code == 201, ok.text


async def test_send_failure_returns_503_and_leaves_no_code(client, admin_user, mailbox, db_session):
    await _enable_smtp(client, admin_user, mailbox)
    await _disable_graphic_captcha(db_session)
    mailbox.fail_with = "无法连接邮件服务器"
    resp = await client.post("/auth/email-code", json={"email": "down@example.com"})
    assert resp.status_code == 503
    count = (await db_session.execute(select(func.count(EmailCode.id)))).scalar()
    assert count == 0
    # 发送失败不占用 60 秒间隔
    mailbox.fail_with = None
    assert (await client.post("/auth/email-code", json={"email": "down@example.com"})).status_code == 200


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------


async def _login(client, email, password=PASSWORD, **extra):
    return await client.post("/auth/login", json={"email": email, "password": password, **extra})


async def test_login_requires_email_code(client, admin_user, mailbox, registered_user):
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]

    bad_password = await _login(client, email, "WrongPass1")
    assert bad_password.status_code == 401
    assert mailbox.to(email) == []

    step1 = await _login(client, email, device_id="dev-1")
    assert step1.status_code == 200, step1.text
    body = step1.json()
    assert body["verification_required"] is True
    assert "access_token" not in body
    assert body["masked_email"] == "t***@example.com"
    code = mailbox.last_code(email)

    # 挑战令牌不是登录态
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {body['challenge_token']}"})
    assert me.status_code == 401

    wrong = await client.post(
        "/auth/login/verify",
        json={"challenge_token": body["challenge_token"], "code": "12345x", "device_id": "dev-1"},
    )
    assert wrong.status_code == 400

    ok = await client.post(
        "/auth/login/verify",
        json={"challenge_token": body["challenge_token"], "code": code, "device_id": "dev-1"},
    )
    assert ok.status_code == 200, ok.text
    tokens = ok.json()
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})).status_code == 200
    # 没勾免登录：最多 24 小时
    assert _refresh_days(tokens["refresh_token"]) == pytest.approx(1, abs=0.01)

    # 同一个码不能再用
    replay = await client.post(
        "/auth/login/verify",
        json={"challenge_token": body["challenge_token"], "code": code, "device_id": "dev-2"},
    )
    assert replay.status_code == 400


async def test_login_again_right_after_a_successful_code_login(
    client, admin_user, mailbox, registered_user
):
    """用码登录成功后马上退出再登录：上一封已用掉，不受 60 秒间隔限制。"""
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    for round_no in (1, 2):
        step1 = await _login(client, email)
        assert step1.status_code == 200, step1.text
        assert len(mailbox.to(email)) == round_no
        ok = await client.post(
            "/auth/login/verify",
            json={"challenge_token": step1.json()["challenge_token"], "code": mailbox.last_code(email)},
        )
        assert ok.status_code == 200, ok.text


async def test_remember_device_carries_through_the_challenge(
    client, admin_user, mailbox, registered_user
):
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    step1 = (await _login(client, email, remember_device=True)).json()
    ok = await client.post(
        "/auth/login/verify",
        json={"challenge_token": step1["challenge_token"], "code": mailbox.last_code(email)},
    )
    assert ok.status_code == 200, ok.text
    assert _refresh_days(ok.json()["refresh_token"]) == pytest.approx(7, abs=0.01)


async def test_repeated_login_reuses_the_mail_just_sent(
    client, admin_user, mailbox, registered_user
):
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    first = (await _login(client, email)).json()
    second = (await _login(client, email)).json()
    assert len(mailbox.to(email)) == 1
    assert second["verification_required"] is True
    assert 0 < second["resend_after"] <= 60
    # 第二个挑战令牌绑定的是同一封邮件里的码
    ok = await client.post(
        "/auth/login/verify",
        json={"challenge_token": second["challenge_token"], "code": mailbox.last_code(email)},
    )
    assert ok.status_code == 200, ok.text
    assert first["verification_required"] is True


async def test_resend_login_code(client, admin_user, mailbox, registered_user, db_session):
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    step1 = (await _login(client, email)).json()
    too_soon = await client.post("/auth/login/resend", json={"challenge_token": step1["challenge_token"]})
    assert too_soon.status_code == 429

    old_code = mailbox.last_code(email)
    await _age_codes(db_session, 61)
    resent = await client.post("/auth/login/resend", json={"challenge_token": step1["challenge_token"]})
    assert resent.status_code == 200, resent.text
    assert len(mailbox.to(email)) == 2
    new_code = mailbox.last_code(email)
    if old_code != new_code:
        stale = await client.post(
            "/auth/login/verify", json={"challenge_token": step1["challenge_token"], "code": old_code}
        )
        assert stale.status_code == 400
    ok = await client.post(
        "/auth/login/verify", json={"challenge_token": step1["challenge_token"], "code": new_code}
    )
    assert ok.status_code == 200, ok.text


async def test_code_from_another_challenge_is_rejected(
    client, admin_user, mailbox, registered_user, db_session
):
    """验证码绑定挑战：别的挑战令牌（即使同一账号）拿不到它。"""
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    first = (await _login(client, email)).json()
    code = mailbox.last_code(email)
    await _age_codes(db_session, 61)
    second = (await _login(client, email)).json()  # 新挑战，旧码作废
    assert len(mailbox.to(email)) == 2
    resp = await client.post(
        "/auth/login/verify", json={"challenge_token": second["challenge_token"], "code": code}
    )
    if code != mailbox.last_code(email):
        assert resp.status_code == 400
    stale = await client.post(
        "/auth/login/verify", json={"challenge_token": first["challenge_token"], "code": code}
    )
    assert stale.status_code == 400


async def test_challenge_dies_when_password_changes_or_account_disabled(
    client, admin_user, mailbox, registered_user, db_session
):
    await _enable_smtp(client, admin_user, mailbox)
    email = registered_user["user"]["email"]
    step1 = (await _login(client, email)).json()
    code = mailbox.last_code(email)

    await db_session.execute(
        update(User).where(User.email == email).values(token_version=User.token_version + 1)
    )
    await db_session.commit()
    resp = await client.post(
        "/auth/login/verify", json={"challenge_token": step1["challenge_token"], "code": code}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "login_challenge_expired"

    forged = await client.post(
        "/auth/login/verify", json={"challenge_token": registered_user["refresh_token"], "code": code}
    )
    assert forged.status_code == 400


async def test_login_send_failure_is_reported(client, admin_user, mailbox, registered_user):
    await _enable_smtp(client, admin_user, mailbox)
    mailbox.fail_with = "无法连接邮件服务器"
    resp = await _login(client, registered_user["user"]["email"])
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "email_send_failed"


async def test_login_code_toggle_off_skips_code(client, admin_user, mailbox, registered_user):
    await _enable_smtp(client, admin_user, mailbox, login_email_code_enabled=False)
    resp = await _login(client, registered_user["user"]["email"])
    assert "access_token" in resp.json()
    assert mailbox.to(registered_user["user"]["email"]) == []


async def test_login_rate_limit(client, registered_user, rate_limits_enabled, monkeypatch):
    from app.api.endpoints import auth as auth_endpoints

    email = registered_user["user"]["email"]
    monkeypatch.setattr(auth_endpoints, "LOGIN_IP_LIMIT", (5, 60))
    statuses = [(await _login(client, email, "WrongPass1")).status_code for _ in range(6)]
    assert statuses == [401] * 5 + [429]

    # 按账号：IP 限额放宽后，同一账号仍按自己的桶限流（换 IP 也挡得住）。
    # 用另一个账号，避免上一段在共享（Redis）桶里留下的计数影响断言。
    monkeypatch.setattr(auth_endpoints, "LOGIN_IP_LIMIT", (1000, 60))
    monkeypatch.setattr(auth_endpoints, "LOGIN_ACCOUNT_LIMIT", (3, 900))
    other = "someone-else@example.com"
    statuses = [(await _login(client, other, "WrongPass1")).status_code for _ in range(4)]
    assert statuses == [401] * 3 + [429]


async def test_login_code_marks_email_verified_and_admin_sees_unverified_count(
    client, admin_user, mailbox, registered_user, db_session
):
    await _enable_smtp(client, admin_user, mailbox)
    before = (await client.get("/admin/mail/settings", headers=auth_header(admin_user))).json()
    # 两个账号都是图形验证码注册的：邮箱都没验证过
    assert before["unverified_user_count"] == 2
    email = registered_user["user"]["email"]
    step1 = (await _login(client, email)).json()
    ok = await client.post(
        "/auth/login/verify",
        json={"challenge_token": step1["challenge_token"], "code": mailbox.last_code(email)},
    )
    assert ok.json()["user"]["is_verified"] is True
    after = (await client.get("/admin/mail/settings", headers=auth_header(admin_user))).json()
    assert after["unverified_user_count"] == 1


# ---------------------------------------------------------------------------
# 运维
# ---------------------------------------------------------------------------


async def test_break_glass_script_disables_codes(client, admin_user, mailbox):
    await _enable_smtp(client, admin_user, mailbox)
    from scripts.disable_email_codes import main

    await main()
    public = (await client.get("/site/settings")).json()
    assert public["login_email_code_required"] is False
    assert public["register_email_code_required"] is False


async def test_cleanup_removes_day_old_codes(db_session):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for age in (timedelta(hours=1), timedelta(days=2)):
        db_session.add(
            EmailCode(
                email="x@example.com", purpose="register", code_hash="0" * 64,
                attempts=0, expires_at=now - age + timedelta(minutes=10), created_at=now - age,
            )
        )
    await db_session.commit()
    removed = await email_code_service.cleanup_old_codes(db_session)
    assert removed == 1
    assert (await db_session.execute(select(func.count(EmailCode.id)))).scalar() == 1


def test_render_contains_code_and_site_name():
    subject, text, html = email_code_service.render("<俱乐部>", "login", "123456")
    assert "123456" in subject and "123456" in text and "123456" in html
    assert "&lt;俱乐部&gt;" in html
    assert "修改密码" in text


def test_build_message_headers():
    config = mail_service.SmtpConfig(
        host="h", port=465, security="ssl", username=None, password=None,
        from_email="noreply@example.com", from_name="测试平台",
    )
    message = mail_service._build_message(config, "a@b.com", "主题", "正文", "<b>正文</b>")
    assert message["To"] == "a@b.com"
    assert "noreply@example.com" in message["From"]
    assert message.get_body(preferencelist=("html",)) is not None

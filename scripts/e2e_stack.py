"""整套服务端到端冒烟（真实镜像 + compose：MySQL、Redis、多 worker 后端、nginx）。

    ./scripts/init-env.sh && docker compose up -d --wait
    python scripts/e2e_stack.py            # 需要 httpx、websockets

环境变量：STACK_DIR（compose 所在目录，默认仓库根）、COMPOSE_PROJECT、E2E_BASE、
E2E_ROLE_BROWSER=1（用 Playwright 和 Chrome 走老板、打手、管理员完整交易流程）、
E2E_MAILPIT（Mailpit 的 HTTP 地址；设置后用真实 SMTP 跑邮箱验证码注册/登录，
后端通过 compose 网络里的 ``mailpit:1025`` 发信）。
覆盖：跨 worker 的 Redis 验证码 / 限流 / WebSocket 推送与踢线、新单广播与通知
中心、/metrics 只在内网可达、SMTP 邮箱验证码。任一检查失败退出码为 1。
"""

import asyncio
import json
import os
import re
import subprocess
import sys

import httpx
import websockets

STACK_DIR = os.environ.get("STACK_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECT = os.environ.get("COMPOSE_PROJECT", "")
BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
MAILPIT = os.environ.get("E2E_MAILPIT", "").rstrip("/")
API = BASE + "/api/v1"
ENV = {}
for _line in open(os.path.join(STACK_DIR, ".env"), encoding="utf-8").read().splitlines():
    if "=" in _line and not _line.lstrip().startswith("#"):
        _k, _v = _line.split("=", 1)
        ENV[_k.strip()] = _v.strip()


def compose(*args):
    cmd = ["docker", "compose"] + (["-p", PROJECT] if PROJECT else []) + list(args)
    return subprocess.run(cmd, cwd=STACK_DIR, capture_output=True, text=True).stdout
ok = lambda cond, msg: print(("PASS " if cond else "FAIL ") + msg) or cond
results = []

def redis_code(cid):
    prefix = ENV.get("REDIS_KEY_PREFIX", "gbp:")
    args = ["exec", "-T"]
    password = ENV.get("REDIS_PASSWORD", "")
    if password:
        args += ["-e", f"REDISCLI_AUTH={password}"]
    args += ["redis", "redis-cli"]
    if password:
        args.append("--no-auth-warning")
    args += ["HGET", f"{prefix}captcha:{cid}", "code"]
    return compose(*args).strip()

async def main():
    async with httpx.AsyncClient(timeout=20, trust_env=False) as c:
        r = await c.get(BASE + "/")
        results.append(ok(r.status_code == 200 and "<div id=\"app\"" in r.text, "frontend index served by nginx"))
        r = await c.get(BASE + "/metrics")
        results.append(ok("http_requests_total" not in r.text, "/metrics NOT exposed through nginx"))
        login = await c.post(API + "/auth/login", json={"email": ENV["DEFAULT_ADMIN_EMAIL"], "password": ENV["DEFAULT_ADMIN_PASSWORD"]})
        results.append(ok(login.status_code == 200, f"admin login ({login.status_code})"))
        admin_h = {"Authorization": "Bearer " + login.json()["access_token"]}
        verified = await c.post(API + "/admin/security/reauth", headers=admin_h,
                                json={"password": ENV["DEFAULT_ADMIN_PASSWORD"]})
        results.append(ok(verified.status_code == 200, "admin verifies password for sensitive actions"))
        verified.raise_for_status()

        async def register(email, name):
            cap = (await c.get(API + "/auth/captcha")).json()
            code = redis_code(cap["captcha_id"])
            r = await c.post(API + "/auth/register", json={"email": email, "username": name, "password": "E2ePass123", "captcha_id": cap["captcha_id"], "captcha_code": code})
            return r
        r = await register("boss@e2e-test.com", "E2EBoss")
        results.append(ok(r.status_code in (200, 201), f"register boss with Redis captcha ({r.status_code})"))
        boss = r.json()
        boosters = []
        for i in range(3):
            r = await register(f"b{i}@e2e-test.com", f"E2EBooster{i}")
            uid = r.json()["user"]["id"]
            pr = await c.put(API + f"/admin/boosters/{uid}", json={"role": "BOOSTER"}, headers=admin_h)
            lr = await c.post(API + "/auth/login", json={"email": f"b{i}@e2e-test.com", "password": "E2ePass123"})
            boosters.append((uid, lr.json()["access_token"]))
        results.append(ok(len(boosters) == 3 and pr.status_code == 200, "3 boosters registered and promoted"))

        # WebSocket: each booster opens 2 connections (spread across workers)
        received = {uid: [] for uid, _ in boosters}
        sockets = []
        async def listen(uid, token):
            ws = await websockets.connect(BASE.replace("http", "ws") + "/api/v1/chat/ws")
            await ws.send(json.dumps({"event": "auth", "data": {"token": token}}))
            msg = json.loads(await ws.recv())
            assert msg["event"] == "auth_ok", msg
            sockets.append(ws)
            async def pump():
                try:
                    async for raw in ws:
                        m = json.loads(raw)
                        if m.get("event") == "notification":
                            received[uid].append(m["data"])
                except Exception:
                    pass
            return asyncio.create_task(pump())
        pumps = [await listen(uid, tok) for uid, tok in boosters for _ in range(2)]
        await asyncio.sleep(2)  # presence heartbeat + subscriptions

        order_ids = []
        for i in range(4):
            r = await c.post(API + "/orders/create", json={"game_name": "三角洲行动", "current_rank": "黄金", "target_rank": "钻石", "price": "50.00", "boss_contact": "wx", "title": f"端到端测试单{i}"}, headers=admin_h)
            order_ids.append(r.json().get("id"))
        results.append(ok(all(order_ids), "admin published 4 public orders"))
        await asyncio.sleep(3)
        for uid, _ in boosters:
            got = {n["ref_id"] for n in received[uid] if n.get("title") == "新订单发布"}
            results.append(ok(set(order_ids) <= got, f"booster {uid} got all 4 new-order pushes over WS (got {len(got)})"))
        sample = next(iter(received[boosters[0][0]]), {})
        results.append(ok(sample.get("id", 0) < 0 and "order_card" in sample, "push is a virtual broadcast item with order_card"))

        b_h = {"Authorization": "Bearer " + boosters[0][1]}
        items = (await c.get(API + "/notifications", headers=b_h)).json()["items"]
        bitems = [n for n in items if n["title"] == "新订单发布"]
        results.append(ok(len(bitems) == 4 and all(n["id"] < 0 and not n["is_read"] for n in bitems), "notification center lists 4 unread broadcasts"))
        unread = (await c.get(API + "/notifications/unread-count", headers=b_h)).json()["count"]
        r = await c.post(API + f"/notifications/{bitems[0]['id']}/read", headers=b_h)
        unread2 = (await c.get(API + "/notifications/unread-count", headers=b_h)).json()["count"]
        results.append(ok(r.status_code == 200 and unread2 == unread - 1, f"mark broadcast read via negative id ({unread}->{unread2})"))
        boss_h = {"Authorization": "Bearer " + boss["access_token"]}
        bi = [n for n in (await c.get(API + "/notifications", headers=boss_h)).json()["items"] if n["title"] == "新订单发布"]
        results.append(ok(bi == [], "boss does not see new-order broadcasts"))

        if os.environ.get("E2E_ROLE_BROWSER") == "1":
            from e2e_role_browser import check_role_journey

            await check_role_journey(
                c, BASE, admin_h, (ENV["DEFAULT_ADMIN_EMAIL"], ENV["DEFAULT_ADMIN_PASSWORD"]),
                (boss["user"]["id"], "boss@e2e-test.com", "E2ePass123"),
                (boosters[1][0], "b1@e2e-test.com", "E2ePass123"),
                admin_password=ENV["DEFAULT_ADMIN_PASSWORD"],
            )
            results.append(ok(True, "three-role browser checkout, delivery, review and payout batch"))

        if MAILPIT:
            await email_code_checks(c, admin_h)

        # Redis-backed rate limit across workers: captcha 20/min per IP
        codes = [ (await c.get(API + "/auth/captcha")).status_code for _ in range(25)]
        results.append(ok(429 in codes, f"captcha rate limit enforced across workers (429 after {codes.index(429) if 429 in codes else '-'} reqs)"))

        # Kick: admin disables booster 2 -> its WS (on any worker) must close
        uid2 = boosters[2][0]
        await c.post(API + f"/admin/users/{uid2}/status", json={"is_active": False}, headers=admin_h)
        await asyncio.sleep(2)
        closed = [ws for ws in sockets[4:6] if ws.close_code is not None]
        results.append(ok(len(closed) == 2, f"disabled user's 2 WS connections closed across workers ({[ws.close_code for ws in sockets[4:6]]})"))
        for ws in sockets:
            await ws.close()
        for p in pumps:
            p.cancel()
    m = compose("exec", "-T", "backend", "python", "-c",
                "import os,urllib.request; request=urllib.request.Request('http://127.0.0.1:8000/metrics', "
                "headers={'Authorization':'Bearer '+os.environ['METRICS_TOKEN']}); "
                "print(urllib.request.urlopen(request,timeout=10).read().decode())")
    results.append(ok('route="/api/v1/orders/create"' in m and "new_order_broadcast_pushed_total" in m, "/metrics aggregates across workers (internal network)"))
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


async def latest_code(c, address, *, after=0):
    """从 Mailpit 取发给 address 的最新一封邮件里的 6 位验证码。"""
    for _ in range(40):
        listing = (await c.get(MAILPIT + "/api/v1/messages", params={"limit": 50})).json()
        mine = [m for m in listing.get("messages", []) if any(t.get("Address") == address for t in m.get("To", []))]
        if len(mine) > after:
            message = (await c.get(MAILPIT + f"/api/v1/message/{mine[0]['ID']}")).json()
            found = re.search(r"(\d{6})", message.get("Text", ""))
            return (found.group(1) if found else None), len(mine), message
        await asyncio.sleep(0.25)
    return None, after, {}


async def email_code_checks(c, admin_h):
    """真实 SMTP：后台配置 → 测试邮件 → 邮箱验证码注册 → 两步登录 → 应急关闭。"""
    admin_email = ENV["DEFAULT_ADMIN_EMAIL"]
    r = await c.put(API + "/admin/mail/settings", headers=admin_h, json={
        "smtp_host": "mailpit", "smtp_port": 1025, "smtp_security": "none",
        "smtp_from_email": "noreply@e2e-test.com", "smtp_from_name": "E2E 俱乐部",
        "register_email_code_enabled": True, "login_email_code_enabled": True,
    })
    results.append(ok(r.status_code == 200 and r.json()["login_email_code_required"] is False,
                      "SMTP saved; codes stay off until a test mail succeeds"))
    r = await c.post(API + "/admin/mail/test", headers=admin_h)
    _, count, msg = await latest_code(c, admin_email)
    results.append(ok(r.status_code == 200 and count >= 1 and "测试邮件" in msg.get("Subject", ""),
                      f"test mail delivered through real SMTP ({r.status_code})"))
    public = (await c.get(API + "/site/settings")).json()
    results.append(ok(public["register_email_code_required"] and public["login_email_code_required"],
                      "public settings report email codes active"))

    email = "mailuser@e2e-test.com"
    cap = (await c.get(API + "/auth/captcha")).json()
    r = await c.post(API + "/auth/email-code", json={"email": email, "captcha_id": cap["captcha_id"],
                                                    "captcha_code": redis_code(cap["captcha_id"])})
    code, count, msg = await latest_code(c, email)
    results.append(ok(r.status_code == 200 and code is not None and "注册验证码" in msg.get("Subject", ""),
                      f"register code mailed ({r.status_code})"))
    r = await c.post(API + "/auth/register", json={"email": email, "username": "MailUser", "password": "E2ePass123",
                                                  "email_code": code, "remember_device": True})
    results.append(ok(r.status_code == 201 and r.json()["user"]["is_verified"], f"registered with email code ({r.status_code})"))

    r = await c.post(API + "/auth/login", json={"email": email, "password": "E2ePass123", "device_id": "e2e-mail"})
    body = r.json()
    results.append(ok(r.status_code == 200 and body.get("verification_required") and "access_token" not in body,
                      "login asks for an email code instead of issuing tokens"))
    code, _, msg = await latest_code(c, email, after=count)
    r = await c.post(API + "/auth/login/verify", json={"challenge_token": body.get("challenge_token"), "code": code,
                                                      "device_id": "e2e-mail"})
    me = await c.get(API + "/auth/me", headers={"Authorization": "Bearer " + r.json().get("access_token", "")})
    results.append(ok(r.status_code == 200 and me.status_code == 200, f"login completed with mailed code ({r.status_code})"))

    out = compose("exec", "-T", "backend", "python", "-m", "scripts.disable_email_codes")
    r = await c.post(API + "/auth/login", json={"email": email, "password": "E2ePass123"})
    results.append(ok("已关闭" in out and "access_token" in r.json(), "break-glass script turns codes off in the real image"))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

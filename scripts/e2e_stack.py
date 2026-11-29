"""整套服务端到端冒烟（真实镜像 + compose：MySQL、Redis、多 worker 后端、nginx）。

    ./scripts/init-env.sh && docker compose up -d --wait
    python scripts/e2e_stack.py            # 需要 httpx、websockets

环境变量：STACK_DIR（compose 所在目录，默认仓库根）、COMPOSE_PROJECT、E2E_BASE。
覆盖：跨 worker 的 Redis 验证码 / 限流 / WebSocket 推送与踢线、新单广播与通知
中心、/metrics 只在内网可达。任一检查失败退出码为 1。
"""

import asyncio
import json
import os
import subprocess
import sys

import httpx
import websockets

STACK_DIR = os.environ.get("STACK_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECT = os.environ.get("COMPOSE_PROJECT", "")
BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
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
    return compose("exec", "-T", "redis", "redis-cli", "HGET", f"{prefix}captcha:{cid}", "code").strip()

async def main():
    async with httpx.AsyncClient(timeout=20, trust_env=False) as c:
        r = await c.get(BASE + "/")
        results.append(ok(r.status_code == 200 and "<div id=\"app\"" in r.text, "frontend index served by nginx"))
        r = await c.get(BASE + "/metrics")
        results.append(ok("http_requests_total" not in r.text, "/metrics NOT exposed through nginx"))
        login = await c.post(API + "/auth/login", json={"email": ENV["DEFAULT_ADMIN_EMAIL"], "password": ENV["DEFAULT_ADMIN_PASSWORD"]})
        results.append(ok(login.status_code == 200, f"admin login ({login.status_code})"))
        admin_h = {"Authorization": "Bearer " + login.json()["access_token"]}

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
    m = compose("exec", "-T", "frontend", "wget", "-qO-", "http://backend:8000/metrics")
    results.append(ok('route="/api/v1/orders/create"' in m and "new_order_broadcast_pushed_total" in m, "/metrics aggregates across workers (internal network)"))
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

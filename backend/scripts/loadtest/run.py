"""压测：模拟在线打手的轮询心跳（大厅摘要 + 未读数），输出吞吐与延迟分位。

    python -m scripts.loadtest.run --base http://127.0.0.1:8000/api/v1 \\
        --tokens /tmp/lt_tokens.json --concurrency 200 --seconds 30

每个并发协程随机挑一个打手令牌，交替请求 /orders/hall-digest 与
/notifications/unread-count，不做客户端限速（测的是服务端容量）。
"""

import argparse
import asyncio
import json
import random
import statistics
import time

import httpx

ENDPOINTS = ("/orders/hall-digest", "/notifications/unread-count")


async def worker(client, tokens, deadline, latencies, statuses):
    while time.perf_counter() < deadline:
        token = random.choice(tokens)
        path = random.choice(ENDPOINTS)
        started = time.perf_counter()
        try:
            resp = await client.get(path, headers={"Authorization": f"Bearer {token}"})
            statuses[resp.status_code] = statuses.get(resp.status_code, 0) + 1
        except httpx.HTTPError as exc:
            statuses[type(exc).__name__] = statuses.get(type(exc).__name__, 0) + 1
            continue
        latencies.setdefault(path, []).append(time.perf_counter() - started)


def pct(values, q):
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000


async def main(base, tokens_path, concurrency, seconds):
    with open(tokens_path) as handle:
        tokens = json.load(handle)
    latencies: dict[str, list[float]] = {}
    statuses: dict = {}
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base, timeout=30, limits=limits, trust_env=False) as client:
        deadline = time.perf_counter() + seconds
        await asyncio.gather(
            *(worker(client, tokens, deadline, latencies, statuses) for _ in range(concurrency))
        )
    total = sum(len(v) for v in latencies.values())
    print(f"requests={total} rps={total / seconds:.0f} statuses={statuses}")
    for path, values in latencies.items():
        print(
            f"  {path:32s} n={len(values):6d} p50={pct(values, 0.5):7.1f}ms "
            f"p95={pct(values, 0.95):7.1f}ms p99={pct(values, 0.99):7.1f}ms "
            f"mean={statistics.mean(values) * 1000:7.1f}ms"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--tokens", default="/tmp/lt_tokens.json")
    parser.add_argument("--concurrency", type=int, default=200)
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    asyncio.run(main(args.base, args.tokens, args.concurrency, args.seconds))

"""进程内滑动窗口限流。

用法：``await acheck(key, limit, window_seconds)`` 每次请求调用一次，返回
``(allowed, retry_after)``。配置 ``REDIS_URL`` 时用 Redis 有序集合实现跨
worker / 副本共享的滑动窗口；未配置时回退为进程内内存桶（``check``），
只适用于单 worker 部署。Redis 故障时降级到内存桶并记日志（限流是防护
措施，不能因为它让业务整体不可用）。
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from collections import deque

from app.core import redis_client

logger = logging.getLogger(__name__)

# KEYS[1]=zset；ARGV: now_ms, window_ms, limit, member, record(0/1)
# 返回 {allowed(0/1), retry_after_ms}
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then retry = tonumber(oldest[2]) + window - now end
  return {0, retry}
end
if ARGV[5] == '0' then return {1, 0} end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, window)
return {1, 0}
"""

_BUCKET_CLEANUP_INTERVAL = 60.0
_BUCKET_IDLE_SECONDS = 3600.0
MAX_MEMORY_BUCKETS = 20_000

# key -> 请求时间戳（monotonic 秒），deque 内按时间递增
_buckets: dict[str, deque[float]] = {}
_last_cleanup = 0.0


def check(key: str, limit: int, window_seconds: float, *, record: bool = True) -> tuple[bool, int]:
    """记录一次请求并判断是否放行。

    Args:
        key: 限流键（用户/订单/场景组合）。
        limit: 窗口内允许的最大请求数。
        window_seconds: 滑动窗口长度。
        record: False 只检查现有计数，不占用请求额度。

    Returns:
        ``(True, 0)`` 放行；``(False, retry_after)`` 超限，retry_after 为建议
        等待秒数（至少 1，供 ``Retry-After`` 与前端退避使用）。
    """
    now = time.monotonic()
    bucket = _buckets.get(key)
    if bucket is None:
        if not record:
            return True, 0
        _cleanup(now)
        if len(_buckets) >= MAX_MEMORY_BUCKETS:
            # Do not evict active buckets: that would reset an attacker's limits.
            return False, 60
        bucket = deque()
        _buckets[key] = bucket

    cutoff = now - window_seconds
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()

    if len(bucket) >= limit:
        retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
        return False, retry_after

    if record:
        bucket.append(now)
    _cleanup(now)
    return True, 0


async def acheck(key: str, limit: int, window_seconds: float, *, record: bool = True) -> tuple[bool, int]:
    """``check`` 的共享版本：有 Redis 用 Redis，否则回退进程内实现。"""
    client = redis_client.get_redis()
    if client is None:
        return check(key, limit, window_seconds, record=record)
    now_ms = int(time.time() * 1000)
    window_ms = max(1, int(window_seconds * 1000))
    try:
        allowed, retry_ms = await client.eval(
            _SLIDING_WINDOW_LUA,
            1,
            redis_client.key("rl", key),
            now_ms,
            window_ms,
            int(limit),
            f"{now_ms}-{uuid.uuid4().hex[:8]}",
            "1" if record else "0",
        )
    except Exception:  # noqa: BLE001
        logger.warning("Redis rate limit failed; falling back to in-process", exc_info=True)
        return check(key, limit, window_seconds, record=record)
    if int(allowed) == 1:
        return True, 0
    return False, max(1, math.ceil(int(retry_ms) / 1000))


def _cleanup(now: float) -> None:
    """低频清理空桶/长期无请求的键，避免用户量增长后字典无限膨胀。"""
    global _last_cleanup
    if now - _last_cleanup < _BUCKET_CLEANUP_INTERVAL:
        return
    _last_cleanup = now
    stale = [
        key
        for key, bucket in _buckets.items()
        if not bucket or bucket[-1] <= now - _BUCKET_IDLE_SECONDS
    ]
    for key in stale:
        _buckets.pop(key, None)


def reset() -> None:
    """清空全部桶（测试之间隔离；也可用于运维热重置）。"""
    global _last_cleanup
    _buckets.clear()
    _last_cleanup = 0.0

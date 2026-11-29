"""压测数据：N 个打手（带有效设备会话的令牌）+ 一批可抢订单。

    python -m scripts.loadtest.seed --boosters 2000 --orders 300 --out /tmp/lt_tokens.json

只用于独立的压测库，绝不要对生产库执行（会插入大量测试账号）。
"""

import argparse
import asyncio
import json
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import insert, select

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import async_session_factory
from app.models.order import Order
from app.models.user import User, UserRole
from app.models.user_session import UserSession


async def main(boosters: int, orders: int, out: str) -> None:
    if "prod" in settings.DB_URL:
        raise SystemExit("拒绝在疑似生产库上灌压测数据")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tag = secrets.token_hex(3)
    async with async_session_factory() as db:
        publisher = User(
            email=f"lt-pub-{tag}@example.com",
            username=f"lt-pub-{tag}",
            hashed_password="x",
            role=UserRole.ADMIN,
        )
        db.add(publisher)
        await db.flush()
        await db.execute(
            insert(User),
            [
                {
                    "email": f"lt-{tag}-{i}@example.com",
                    "username": f"lt-{tag}-{i}",
                    "hashed_password": "x",
                    "role": UserRole.BOOSTER,
                    "is_active": True,
                    "can_accept": True,
                }
                for i in range(boosters)
            ],
        )
        ids = (
            await db.execute(select(User.id).where(User.email.like(f"lt-{tag}-%")))
        ).scalars().all()
        sids = {uid: secrets.token_hex(16) for uid in ids}
        await db.execute(
            insert(UserSession),
            [
                {
                    "user_id": uid,
                    "sid": sid,
                    "created_at": now,
                    "last_seen_at": now,
                    "expires_at": now + timedelta(days=7),
                }
                for uid, sid in sids.items()
            ],
        )
        await db.execute(
            insert(Order),
            [
                {
                    "user_id": publisher.id,
                    "game_name": "压测游戏",
                    "title": f"压测订单 {i}",
                    "current_rank": "黄金",
                    "target_rank": "钻石",
                    "price": Decimal("100.00"),
                    "max_claims": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                for i in range(orders)
            ],
        )
        await db.commit()
    tokens = [
        create_access_token(uid, session_id=sid, expires_delta=timedelta(hours=6))
        for uid, sid in sids.items()
    ]
    with open(out, "w") as handle:
        json.dump(tokens, handle)
    print(f"seeded {len(tokens)} boosters, {orders} orders -> {out}")
    from app.db.session import engine

    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--boosters", type=int, default=2000)
    parser.add_argument("--orders", type=int, default=300)
    parser.add_argument("--out", default="/tmp/lt_tokens.json")
    args = parser.parse_args()
    asyncio.run(main(args.boosters, args.orders, args.out))

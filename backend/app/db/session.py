"""
Database session management module.
Provides async engine and session factory for MySQL database operations.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.core.config import settings
from app.core.post_commit import drain_registry, start_registry, stop_registry

logger = logging.getLogger(__name__)
_ROLLBACK_ASSETS = "rollback_asset_callbacks"


def register_rollback_asset(
    session: AsyncSession, factory: Callable[[], Coroutine[Any, Any, None]]
) -> None:
    """Keep newly saved assets recoverable until this transaction commits."""
    session.info.setdefault(_ROLLBACK_ASSETS, []).append(factory)


async def commit_and_run_hooks(session: AsyncSession) -> None:
    await session.commit()
    # Clear synchronously after a confirmed commit, before any hook can fail.
    session.info.pop(_ROLLBACK_ASSETS, None)
    await drain_registry()


async def wait_for_asset_io(operation: Coroutine[Any, Any, Any]) -> Any:
    """Finish resource I/O even when its HTTP waiter is cancelled repeatedly."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            task.exception()
        raise


async def _rollback_and_cleanup(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception:
        logger.warning("request rollback failed before asset cleanup", exc_info=True)
    callbacks = session.info.pop(_ROLLBACK_ASSETS, [])
    for factory in callbacks:
        try:
            await factory()
        except Exception:
            logger.warning("rollback asset cleanup failed", exc_info=True)


async def rollback_and_cleanup(session: AsyncSession) -> None:
    await wait_for_asset_io(_rollback_and_cleanup(session))

# Create async engine with connection pooling optimized for MySQL
engine: AsyncEngine = create_async_engine(
    settings.DB_URL,
    # Ledger and quota checks run after locking the order, user or wallet row.
    isolation_level="READ COMMITTED",
    echo=settings.DEBUG,
    poolclass=AsyncAdaptedQueuePool,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    # aiomysql's SQLAlchemy adapter requires ping(reconnect), while
    # SQLAlchemy's pre-ping hook calls ping() without arguments.  Enabling
    # pool_pre_ping therefore crashes on aiomysql 0.2.0; bounded recycle plus
    # the database-backed health probe below is the compatible safeguard.
    pool_pre_ping=False,
    connect_args={
        "connect_timeout": settings.DB_CONNECT_TIMEOUT,
        "init_command": "SET time_zone = '+00:00'",
    },
)

# 可选只读副本（DB_READ_URL）：只给重聚合的只读查询用，见 app.api.deps.get_read_session
read_engine: AsyncEngine | None = (
    create_async_engine(
        settings.DB_READ_URL,
        echo=settings.DEBUG,
        poolclass=AsyncAdaptedQueuePool,
        pool_size=max(2, settings.DB_POOL_SIZE // 2),
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_recycle=settings.DB_POOL_RECYCLE,
        pool_pre_ping=False,
        connect_args={"connect_timeout": settings.DB_CONNECT_TIMEOUT, "init_command": "SET time_zone = '+00:00'"},
    )
    if (settings.DB_READ_URL or "").strip()
    else None
)
read_session_factory: async_sessionmaker[AsyncSession] | None = (
    async_sessionmaker(bind=read_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    if read_engine is not None
    else None
)

# Create async session factory
async_session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Dependency injection function for FastAPI.
    Yields an async database session and ensures proper cleanup.

    Usage:
        @router.get("/users")
        async def get_users(db: AsyncSession = Depends(get_async_session)):
            ...
    """
    async with async_session_factory() as session:
        token = start_registry()
        try:
            yield session
            # 事务已提交：此刻执行登记在案的推送/广播，行锁与连接已释放，
            # 慢客户端再也拖不住业务事务。钩子异常在 drain 内部吞掉记日志。
            await commit_and_run_hooks(session)
        except BaseException:
            await rollback_and_cleanup(session)
            raise
        finally:
            stop_registry(token)
            await session.close()


async def init_db() -> None:
    """
    Initialize database connection.
    Called during application startup to verify connectivity.
    """
    async with engine.begin() as conn:
        # Test connection
        await conn.run_sync(lambda _: None)


async def close_db() -> None:
    """
    Close database connections.
    Called during application shutdown for graceful cleanup.
    """
    await engine.dispose()
    if read_engine is not None:
        await read_engine.dispose()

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
    if session.info.get("admin_audit_id") is not None:
        from app.api.deps import finalize_admin_audit

        await finalize_admin_audit(session, session.info.pop("admin_audit_pending_status", 200))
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


async def _rollback_and_cleanup(session: AsyncSession, exc: BaseException | None = None) -> None:
    try:
        await session.rollback()
    except Exception:
        logger.warning("request rollback failed before asset cleanup", exc_info=True)
    if session.info.get("admin_audit_id") is not None:
        if isinstance(exc, asyncio.CancelledError):
            session.info.pop("admin_audit_id", None)
            session.info.pop("admin_audit_pending_status", None)
        else:
            from app.api.deps import _status_code_for_exception, finalize_admin_audit

            code = _status_code_for_exception(exc) if exc is not None else 500
            await finalize_admin_audit(session, code)
    callbacks = session.info.pop(_ROLLBACK_ASSETS, [])
    for factory in callbacks:
        try:
            await factory()
        except Exception:
            logger.warning("rollback asset cleanup failed", exc_info=True)


async def rollback_and_cleanup(session: AsyncSession, exc: BaseException | None = None) -> None:
    await wait_for_asset_io(_rollback_and_cleanup(session, exc))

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
        except BaseException as exc:
            await rollback_and_cleanup(session, exc)
            raise
        finally:
            stop_registry(token)
            await session.close()


def connection_budgets() -> dict[str, tuple[int, int]]:
    """Estimate maximum application connections separately for each DB server."""
    from sqlalchemy.engine import make_url

    workers = max(1, settings.WEB_CONCURRENCY)
    schedulers = settings.SCHEDULER_CONCURRENCY
    primary = workers * (settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW)
    primary += schedulers * (settings.SCHEDULER_DB_POOL_SIZE + settings.SCHEDULER_DB_MAX_OVERFLOW)
    budgets = {"primary": (primary, settings.MYSQL_MAX_CONNECTIONS)}
    if (settings.DB_READ_URL or "").strip():
        replica = workers * (max(2, settings.DB_POOL_SIZE // 2) + settings.DB_MAX_OVERFLOW)
        replica += schedulers * (max(2, settings.SCHEDULER_DB_POOL_SIZE // 2) +
                                 settings.SCHEDULER_DB_MAX_OVERFLOW)
        primary_url, read_url = make_url(settings.DB_URL), make_url(settings.DB_READ_URL)
        if (primary_url.host, primary_url.port or 3306) == (read_url.host, read_url.port or 3306):
            budgets["primary"] = (primary + replica, settings.MYSQL_MAX_CONNECTIONS)
        else:
            budgets["read replica"] = (replica, settings.DB_READ_MAX_CONNECTIONS)
    return budgets


def warn_connection_budget() -> None:
    if settings.DB_POOL_SIZE <= 0 or settings.DB_MAX_OVERFLOW < 0:
        logger.warning("Database pool has unlimited capacity; configure DB_POOL_SIZE and DB_MAX_OVERFLOW")
        return
    for server, (estimate, maximum) in connection_budgets().items():
        if estimate >= maximum * 0.8:
            logger.warning(
                "Estimated %s database connection budget %s reaches 80%% of max_connections=%s; "
                "reduce WEB_CONCURRENCY/DB_POOL_SIZE/DB_MAX_OVERFLOW and include scheduler pools "
                "and other application replicas before scaling",
                server, estimate, maximum,
            )


async def init_db() -> None:
    """
    Initialize database connection.
    Called during application startup to verify connectivity.
    """
    warn_connection_budget()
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

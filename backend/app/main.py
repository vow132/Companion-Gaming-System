"""
Main FastAPI application module.
Entry point for the Game Boosting Platform API.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp
from sqlalchemy.exc import (
    DataError,
    DBAPIError,
    IntegrityError,
    SQLAlchemyError,
    TimeoutError as SQLAlchemyTimeoutError,
)

from app.api.router import api_router
from app.core.config import settings
from app.core.deployment import _check_deployment_config
from app.core.metrics import MetricsMiddleware
from app.core.request_timing import RequestTimingMiddleware
from app.db.session import async_session_factory, close_db, engine, init_db
from app.middleware_uploads import UploadsStorageMiddleware
from app.services.site_setting_service import ensure_site_settings
from app.services.user_service import get_user_service

# Configure logging
logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)
UPLOAD_PATH = Path(settings.UPLOAD_DIR)
UPLOAD_PATH.mkdir(parents=True, exist_ok=True)

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan manager.
    Handles startup and shutdown events.
    """
    # Startup
    logger.info("Starting Game Boosting Platform API...")
    _check_deployment_config()
    try:
        await init_db()
        upload_dir = Path(settings.UPLOAD_DIR)
        upload_dir.mkdir(parents=True, exist_ok=True)

        async def _bootstrap() -> None:
            async with async_session_factory() as session:
                user_service = get_user_service(session)
                await user_service.ensure_default_admin()
                # 首次部署初始化站点设置（仅行不存在时创建，重启不覆盖后台修改）。
                await ensure_site_settings(session)
                await session.commit()

        try:
            # 多个 worker 同时启动：用全局锁排队执行，后到的看到管理员已存在
            # 直接跳过，不会因唯一键冲突失败（也不会误报「迁移未执行」）。
            from app.core.singleton import run_exclusive

            await run_exclusive("startup_bootstrap", _bootstrap, wait_seconds=30)
        except SQLAlchemyError:
            # 表未迁移时只记录 warning，不阻止应用启动。
            logger.warning(
                "Skip default admin bootstrap before migrations are applied."
            )

        logger.info("Database connection established")
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        raise

    # WebSocket 跨进程扇出与在线心跳（仅配置 REDIS_URL 时启动）
    from app.services.connection_manager import get_connection_manager

    await get_connection_manager().start()

    from app.services.background_tasks import start_background_tasks, stop_background_tasks

    tasks = start_background_tasks(enabled=settings.ENABLE_BACKGROUND_TASKS)
    try:
        yield
    finally:
        logger.info("Shutting down Game Boosting Platform API...")
        await stop_background_tasks(tasks)
        await get_connection_manager().stop()
        from app.core.redis_client import close_redis

        await close_redis()
        await close_db()
        logger.info("Database connection closed")


# Create FastAPI application
app = FastAPI(
    title=settings.APP_NAME,
    description="游戏代练服务平台 API - Game Boosting Platform API",
    version="1.0.0",
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if settings.DEBUG else None,
    docs_url=f"{settings.API_V1_PREFIX}/docs" if settings.DEBUG else None,
    redoc_url=f"{settings.API_V1_PREFIX}/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)

# /uploads 回源：COS 模式下从对象存储读取并在本地磁盘兜底；LOCAL 模式不介入，
# 完全保持 StaticFiles 的原行为。注册在 CORS 之前，让 CORS 处在外层，
# 这样 COS 代理响应同样带跨域头；它先于 mount 所在的 router 执行。
app.add_middleware(UploadsStorageMiddleware)

# Configure CORS – only allow the methods and headers actually used by the
# frontend.  Avoid wildcards so the browser enforces a stricter policy.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Idempotency-Key", "X-Admin-Reason"],
    expose_headers=["Server-Timing", "Content-Disposition", "Retry-After", "X-Admin-Reauth"],
)

logger.info("Configured CORS origins: %s", settings.cors_origins)


class UploadCacheControlMiddleware:
    """给 /uploads 静态图补 Cache-Control。

    文件名是 uuid hex（file_service.save_image_bytes），内容永不变化，可以
    immutable 永久缓存；Starlette FileResponse 默认只发 ETag/Last-Modified，
    大截图每次打开审核面板都要回源验证，跨境链路上白白多一个 RTT。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith("/uploads/"):
            async def send_with_cache(message) -> None:
                if message["type"] == "http.response.start":
                    from app.services.media_access import is_public_key, is_voice_key

                    headers = MutableHeaders(scope=message)
                    key = scope["path"].removeprefix("/uploads/")
                    public = is_public_key(key)
                    if is_voice_key(key):
                        headers["Cache-Control"] = "no-store"
                    elif public and message["status"] in (200, 206, 304):
                        headers["Cache-Control"] = "public, max-age=31536000, immutable"
                    else:
                        headers["Cache-Control"] = "private, no-store"
                await send(message)

            await self.app(scope, receive, send_with_cache)
        else:
            await self.app(scope, receive, send)


app.add_middleware(UploadCacheControlMiddleware)
app.add_middleware(RequestTimingMiddleware)
# 最外层：按路由模板统计请求数与耗时
app.add_middleware(MetricsMiddleware)

# Serve uploaded files in development/runtime container.
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_PATH)), name="uploads")


# 用户可读的中文表单字段名，覆盖常见请求字段；未映射的字段回退为原始英文名。
FIELD_LABELS_ZH = {
    "email": "邮箱",
    "username": "昵称",
    "password": "密码",
    "current_password": "当前密码",
    "new_password": "新密码",
    "captcha_id": "验证码",
    "captcha_code": "验证码",
    "title": "标题",
    "game": "游戏",
    "game_name": "游戏名称",
    "service_type": "服务类型",
    "price": "价格",
    "amount": "金额",
    "deadline": "截止时间",
    "note": "备注",
    "description": "描述",
    "content": "内容",
    "current_rank": "当前段位",
    "target_rank": "目标段位",
    "boss_contact": "老板ID",
    "proof_url": "证明材料",
    "name": "名称",
    "days": "天数",
}


# Custom exception handlers
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """
    Handle Pydantic validation errors with Chinese messages that include the
    concrete reason (field label + limit) so the frontend can show it directly.
    """
    translated_errors = []
    for error in exc.errors():
        loc_parts = [str(loc) for loc in error["loc"] if loc != "body"]
        field = ".".join(loc_parts)
        leaf = loc_parts[-1] if loc_parts else ""
        label = FIELD_LABELS_ZH.get(leaf, leaf)
        error_type = error["type"]
        ctx = error.get("ctx") or {}

        if error_type == "missing":
            msg = f"请填写{label}" if label else "存在未填写的必填项"
        elif error_type == "string_too_short":
            minimum = ctx.get("min_length")
            msg = f"{label}至少需要 {minimum} 个字符" if minimum else f"{label}长度不足"
        elif error_type == "string_too_long":
            maximum = ctx.get("max_length")
            msg = f"{label}最多 {maximum} 个字符" if maximum else f"{label}长度超限"
        elif error_type == "string_pattern_mismatch":
            msg = f"{label}格式不正确"
        elif error_type in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
            msg = f"{label}数值超出允许范围"
        elif error_type == "value_error":
            custom = str(ctx.get("error") or "").strip()
            if leaf == "email":
                # 邮箱库的错误信息是英文，统一换成中文
                msg = "邮箱格式不正确"
            elif custom and any("\u4e00" <= ch <= "\u9fff" for ch in custom):
                # schema 自定义校验器抛出的中文错误，直接使用
                msg = custom
            else:
                msg = f"{label}格式不正确"
        elif error_type in ("enum", "literal_error"):
            msg = f"{label}取值不合法"
        elif error_type in ("int_parsing", "float_parsing", "int_from_float"):
            msg = f"{label}必须是数字"
        elif error_type == "json_invalid":
            msg = "请求内容不是有效的 JSON"
        else:
            msg = f"{label}填写有误（{error['msg']}）"

        translated_errors.append({"field": field, "message": msg})

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": "请求参数验证失败",
            "errors": translated_errors,
        },
    )


async def _database_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    """Fail fast when the pool/database is unavailable instead of hanging clients."""
    logger.warning("Database unavailable for %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "database temporarily unavailable"},
        headers={"Retry-After": "5"},
    )


async def _integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    """唯一键/外键冲突是业务并发冲突（重复提交、两请求抢同一唯一键），不是库挂了。

    IntegrityError 是 DBAPIError 的子类，之前会落进下面的 503 处理器，前端看到
    「数据库暂不可用 + Retry-After」并自动重试，既误导排障又会重复冲撞。
    """
    logger.info("Integrity conflict for %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "数据冲突，请刷新后重试"},
    )


async def _data_error_handler(request: Request, exc: DataError) -> JSONResponse:
    """字段超长/数值越界等输入问题：400，而不是 503。"""
    logger.info("Data error for %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": "提交的数据格式或长度不符合要求"},
    )


app.add_exception_handler(SQLAlchemyTimeoutError, _database_unavailable_handler)
app.add_exception_handler(DBAPIError, _database_unavailable_handler)
# Starlette 按 MRO 选最具体的处理器，子类处理器优先于 DBAPIError。
app.add_exception_handler(IntegrityError, _integrity_error_handler)
app.add_exception_handler(DataError, _data_error_handler)


# Include API router
app.include_router(api_router, prefix=settings.API_V1_PREFIX)


# Health check endpoint
@app.get("/health", tags=["健康检查"])
async def health_check() -> dict:
    """
    Health check endpoint for container orchestration.

    A process-only response is not sufficient here: the API can be alive while
    every request is waiting for a stale or exhausted MySQL connection.
    """
    try:
        async def _probe_database() -> None:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

        await asyncio.wait_for(_probe_database(), timeout=settings.DB_HEALTH_TIMEOUT)
    except Exception as exc:
        logger.warning("Database health probe failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from exc

    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": "1.0.0",
        "database": "ok",
    }


@app.get("/metrics", include_in_schema=False)
async def metrics_endpoint(request: Request) -> Response:
    """Prometheus 抓取入口。只在容器网络内可达（nginx 不转发 /metrics）。"""
    from app.core.metrics import render
    import hmac

    supplied = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not settings.METRICS_TOKEN or not hmac.compare_digest(supplied, settings.METRICS_TOKEN):
        raise HTTPException(403, "监控接口需要有效的抓取令牌")

    body, content_type = render()
    return Response(content=body, media_type=content_type)


# Root endpoint
@app.get("/", tags=["根路径"])
async def root() -> dict:
    """
    Root endpoint with API information.
    """
    return {
        "message": "欢迎使用游戏代练服务平台 API",
        "docs": app.docs_url,
        "redoc": app.redoc_url,
    }

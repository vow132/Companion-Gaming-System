"""
Application configuration module using pydantic-settings.
Loads environment variables for database, API keys, and security settings.
"""

import json
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.
    All sensitive configuration is externalized for security.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database Configuration
    DB_URL: str
    # The browser talks to the API, never to MySQL directly.  Keep the pool
    # tunable from environment variables so production can be adjusted without
    # a code change.
    DB_POOL_SIZE: int = 25
    DB_MAX_OVERFLOW: int = 15
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 1200
    DB_CONNECT_TIMEOUT: int = 5
    DB_HEALTH_TIMEOUT: int = 3
    # 可选只读副本：配置后看板、发单分析、排行榜等重聚合查询走副本，
    # 主库只承担交易写入。留空 = 全部走主库（无额外连接开销）。
    DB_READ_URL: str = ""
    # Capacity warnings are per database server; the scheduler has its own pool.
    MYSQL_MAX_CONNECTIONS: int = Field(default=500, ge=1)
    DB_READ_MAX_CONNECTIONS: int = Field(default=500, ge=1)
    SCHEDULER_CONCURRENCY: int = Field(default=0, ge=0)
    SCHEDULER_DB_POOL_SIZE: int = Field(default=5, ge=1)
    SCHEDULER_DB_MAX_OVERFLOW: int = Field(default=5, ge=0)
    # Keep embedded jobs available for existing single-process integrations.
    ENABLE_BACKGROUND_TASKS: bool = True
    RISK_METRICS_SCAN_INTERVAL_SECONDS: int = Field(default=600, ge=60)
    SEARCH_FULLTEXT_ENABLED: bool = True
    HISTORY_ARCHIVE_ENABLED: bool = False
    WS_AUTH_VALIDATION_INTERVAL_SECONDS: int = Field(default=180, ge=120, le=300)
    # mysqldump 可执行文件路径。生产镜像通过 apt 安装 default-mysql-client，
    # 命令就在 PATH 里；本地开发可指向具体的 mysqldump.exe 绝对路径。
    MYSQLDUMP_BIN: str = "mysqldump"
    FFMPEG_BIN: str = "ffmpeg"

    # DeepSeek API Configuration
    DEEPSEEK_API_KEY: str = ""

    # Security Configuration
    SECRET_KEY: str

    # JWT Configuration
    # 120 分钟：打手挂大厅页为主，短令牌会让 WS 重连频繁撞上过期窗口
    # （401 刷新竞态在弱网手机上表现就是「老掉线」）；刷新令牌仍是 7 天。
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALGORITHM: str = "HS256"

    # Application Configuration
    APP_NAME: str = "Game Boosting Platform"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    BACKEND_CORS_ORIGINS: str = (
        "http://localhost,http://127.0.0.1,http://localhost:3000,http://127.0.0.1:3000"
    )

    # Bootstrap admin account – credentials MUST be set via environment variables.
    # The defaults below are intentionally invalid so the app cannot start with
    # a well-known password.
    DEFAULT_ADMIN_EMAIL: str = "admin@gameboost.com"
    DEFAULT_ADMIN_USERNAME: str = "SystemAdmin"
    DEFAULT_ADMIN_PASSWORD: str = ""

    # 首次部署初始化 site_settings 时的默认权限（只在该行不存在时生效，
    # 之后管理员在后台的修改不会因重启被覆盖）。生产站保持 true；
    # 新站可在 .env 设 REGISTRATION_DEFAULT_CAN_PUBLISH=false。
    REGISTRATION_DEFAULT_CAN_PUBLISH: bool = True
    REGISTRATION_DEFAULT_CAN_ACCEPT: bool = True
    PUBLISH_PERMISSION_APPLY_ENABLED: bool = True
    # 全站发单权限总开关的初始值（同样只在 site_settings 行不存在时生效）。
    # 生产站保持 true；之后以后台「站点管理」里的开关为准。
    PUBLISH_PERMISSION_REQUIRED: bool = True

    # File upload
    UPLOAD_DIR: str = "uploads"

    # 通知保留期：发单会给全站活跃用户各写一条「新订单发布」广播，表会持续
    # 增长；后台任务按保留天数分批清理过期广播（其他类型通知与系统公告不删），
    # 避免无上限堆积拖慢写入与查询。
    NOTIFICATION_RETENTION_DAYS: int = 2
    NOTIFICATION_CLEANUP_BATCH_SIZE: int = 2000
    NOTIFICATION_CLEANUP_INTERVAL_SECONDS: int = 6 * 3600
    # 公开新单广播在通知中心里算「未读」的时长（分钟），超过即视为已读
    NEW_ORDER_BROADCAST_UNREAD_MINUTES: int = 60
    # 普通通知保留：已读 90 天、最长 365 天（0 = 不按该规则清理）
    NOTIFICATION_READ_RETENTION_DAYS: int = 90
    NOTIFICATION_MAX_RETENTION_DAYS: int = 365

    # Wallet: platform commission rate charged on order settlement.
    # Booster income = order_price * (1 - COMMISSION_RATE), rounded to cents.
    COMMISSION_RATE: float = 0.0

    # 可信反向代理（CIDR 或 IP，逗号分隔）。用于从 X-Forwarded-For 回溯真实
    # 客户端 IP：只有直连对端落在这些网段时才采信该头部，否则忽略以防伪造。
    # 留空表示信任全部私网段（容器/宿主机互连的默认情形）。
    TRUSTED_PROXY_IPS: str = ""

    # 限流：验证码按「场景+来源」分桶；接单抢单场景明显高于注册，
    # 因此分开配置。60 秒滑动窗口内的允许次数。
    CAPTCHA_RATE_LIMIT_REGISTER: int = 20
    CAPTCHA_RATE_LIMIT_ACCEPT: int = 60

    # 反自动化限流总开关（大厅列表/摘要/接单验证码/接单尝试）。生产默认开启；
    # 测试环境在 conftest 里关闭，避免既有用例连续请求触发 429；需要验证
    # 限流的用例会显式打开。
    RATE_LIMIT_ENABLED: bool = True
    ADMIN_REAUTH_REQUIRED: bool = True
    METRICS_TOKEN: str = ""

    PUSH_VAPID_PUBLIC_KEY: str = ""
    PUSH_VAPID_PRIVATE_KEY: str = ""
    PUSH_VAPID_SUBJECT: str = "mailto:admin@example.com"
    SMTP_INTERNAL_RELAY: str = ""
    PUSH_ENABLED: bool = False

    # 共享状态（多 worker / 多副本必需）：验证码、限流、在线用户、WS 跨进程
    # 扇出。留空 = 进程内内存实现，只适用于单 worker 单副本部署。
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "gbp:"
    # uvicorn worker 数（docker-entrypoint 读取同名环境变量）。>1 时必须配
    # REDIS_URL，否则启动直接失败，避免跨进程状态静默错乱。
    WEB_CONCURRENCY: int = 1

    # 敏感字段（订单游戏账号密码等）加密密钥，逗号分隔、第一个用于加密，
    # 其余只用于解密（轮换期）。每个值是 Fernet key（urlsafe base64 32 字节）。
    # 留空时回退为由 SECRET_KEY 派生的旧密钥，保证历史数据可解。
    DATA_ENCRYPTION_KEYS: str = ""

    # 单用户同时打开的 WebSocket 上限（多标签/多端），超出时关闭最早的连接。
    WS_MAX_CONNECTIONS_PER_USER: int = 8

    # 备份恢复演练间隔（小时，0 = 关闭）：定期把最近一次备份恢复到临时库校验
    BACKUP_RESTORE_VERIFY_INTERVAL_HOURS: int = 168
    BACKUP_COS_BUCKET: str = ""
    BACKUP_COS_REGION: str = ""
    BACKUP_COS_SECRET_ID: str = ""
    BACKUP_COS_SECRET_KEY: str = ""

    # 排行榜等全站聚合结果的进程内缓存秒数（0 = 不缓存，测试使用）
    AGGREGATE_CACHE_SECONDS: int = 30
    # 大厅摘要（每个在线打手 10 秒轮询一次）共享的「可抢订单」快照缓存秒数
    HALL_DIGEST_CACHE_SECONDS: float = 2.0

    # 登录会话保留：已撤销/已过期超过该天数的会话行由清理任务删除。
    USER_SESSION_RETENTION_DAYS: int = 30

    @property
    def cors_origins(self) -> list[str]:
        """
        Parse CORS origins from environment.
        Supports either:
        - comma-separated string
        - JSON array string
        """
        raw = (self.BACKEND_CORS_ORIGINS or "").strip()
        if not raw:
            return []

        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass

        return [item.strip() for item in raw.split(",") if item.strip()]

    @property
    def trusted_proxy_ips(self) -> list[str]:
        """可信反向代理列表；空列表表示使用「全部私网段」默认值。"""
        raw = (self.TRUSTED_PROXY_IPS or "").strip()
        if not raw:
            return []
        return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    """
    Returns cached settings instance.
    Using lru_cache ensures settings are only loaded once.
    """
    return Settings()


settings = get_settings()

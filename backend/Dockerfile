# =============================================================================
# Backend Dockerfile - Game Boosting Platform
# Base: python:3.12-slim (Debian)
# =============================================================================

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 依赖装到独立前缀，生产阶段整体拷到 /usr/local：非 root 用户也能读到
#（原先装在 /root/.local，只有 root 能用，容器因此一直以 root 运行）。
COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt


# =============================================================================
# Production Stage
# =============================================================================
FROM python:3.12-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus

WORKDIR /app

# 数据库备份与恢复演练需要 mysqldump / mysql 客户端。Debian 的
# default-mysql-client 是 MariaDB 客户端（支持 MySQL 8.4 的
# caching_sha2_password）；补上 mysqldump / mysql 命令名。
# 放在 COPY 代码之前，代码改动不会让这一层缓存失效。
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-mysql-client gzip \
    && ln -sf /usr/bin/mariadb-dump /usr/bin/mysqldump \
    && ln -sf /usr/bin/mariadb /usr/bin/mysql \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local

RUN groupadd -r appgroup && useradd -r -g appgroup -d /app appuser

COPY --chown=appuser:appgroup . .

# Windows CRLF → LF；上传目录预先建好并归属 appuser（命名卷首次挂载会继承
# 镜像内目录的属主）。
RUN sed -i 's/\r$//' /app/docker-entrypoint.sh \
    && chmod +x /app/docker-entrypoint.sh \
    && mkdir -p /app/uploads \
    && chown appuser:appgroup /app/uploads

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=5)"

CMD ["/app/docker-entrypoint.sh"]

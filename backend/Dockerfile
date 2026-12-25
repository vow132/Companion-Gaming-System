# =============================================================================
# Backend Dockerfile - Game Boosting Platform
# Base: python:3.13-slim-trixie (Debian 13)
# =============================================================================

FROM python:3.13-slim-trixie AS python-base

# The Python image can predate Debian's OpenSSL/glibc security releases. Installing
# unrelated packages does not upgrade an already satisfied libssl dependency.
# Request the patched packages explicitly from the image's signed Debian sources,
# and fail the build if a stale mirror cannot supply the patched ABI-compatible
# version. Both builder and production inherit the updated TLS libraries.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl libssl3t64 openssl-provider-legacy libc6 libc-bin \
    && for package in openssl libssl3t64 openssl-provider-legacy; do \
        version="$(dpkg-query -W -f='${Version}' "$package")" || exit 1; \
        dpkg --compare-versions "$version" ge '3.5.10-1~deb13u1' || exit 1; \
    done \
    && for package in libc6 libc-bin; do \
        version="$(dpkg-query -W -f='${Version}' "$package")" || exit 1; \
        dpkg --compare-versions "$version" ge '2.41-12+deb13u6' || exit 1; \
    done \
    && python -c 'import ssl; assert ssl.OPENSSL_VERSION_INFO >= (3, 5, 0, 10, 0), ssl.OPENSSL_VERSION' \
    && rm -rf /var/lib/apt/lists/*

# Keep the installer used by both stages on the same verified PyPI wheel.
RUN printf '%s\n' 'pip==26.3 --hash=sha256:f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13' \
    | python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes --upgrade -r /dev/stdin

FROM python-base AS builder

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
FROM python-base AS production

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
    && apt-get install -y --no-install-recommends default-mysql-client gzip libzstd1 login.defs passwd ffmpeg \
    && ln -sf /usr/bin/mariadb-dump /usr/bin/mysqldump \
    && ln -sf /usr/bin/mariadb /usr/bin/mysql \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local

RUN groupadd -r appgroup && useradd -r -g appgroup -d /app appuser

# 代码归 root 只读，运行用户不可改源码/入口脚本
COPY . .

# Windows CRLF → LF；上传目录预先建好并归属 appuser（命名卷首次挂载会继承
# 镜像内目录的属主）。
RUN sed -i 's/\r$//' /app/docker-entrypoint.sh \
    && chmod +x /app/docker-entrypoint.sh \
    && mkdir -p /app/uploads \
    && chown appuser:appgroup /app/uploads

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"

CMD ["/app/docker-entrypoint.sh"]

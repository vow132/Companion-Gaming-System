#!/bin/sh
set -e

# Prometheus 多进程指标目录：每次启动清空，避免上次进程的残留计数
if [ -n "${PROMETHEUS_MULTIPROC_DIR:-}" ]; then
    rm -rf "${PROMETHEUS_MULTIPROC_DIR}"
    mkdir -p "${PROMETHEUS_MULTIPROC_DIR}"
fi

echo "Running database migrations..."
alembic upgrade head

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

echo "Starting backend service..."
# 注意：这里**不要**加 --forwarded-allow-ips=*。
#
# uvicorn 的 ProxyHeadersMiddleware 在 always_trust 模式下取
# X-Forwarded-For 的**最左**值作为 client，而最左值完全由客户端控制
# （nginx 的 $proxy_add_x_forwarded_for 是把真实 IP 追加到右侧）。一旦放开，
# 攻击者每次轮换 XFF 首段就能把 request.client.host 变成任意值，使按 IP 的
# 限流彻底失效——比原 bug 更危险。
#
# 真实客户端 IP 交给应用层 app.core.client_ip 解析：它把「直连对端」
# （容器私网 IP，落在可信段）当可信代理，再从 XFF 右往左跳过可信代理取
# 第一个不可信地址，因此客户端伪造的首段会被忽略。
#
# WEB_CONCURRENCY>1 时启动多个 worker 进程（需要 REDIS_URL，否则应用会拒绝
# 启动）。--proxy-headers 关闭同理：真实 IP 由应用层解析。
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
    --workers "${WEB_CONCURRENCY:-1}" \
    --no-proxy-headers \
    --timeout-graceful-shutdown 20

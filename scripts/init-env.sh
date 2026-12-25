#!/usr/bin/env bash
# 生成部署用 .env：所有密码 / 密钥都是随机值，绝不使用仓库里的占位默认值。
#
#   ./scripts/init-env.sh            # 在仓库根目录生成 .env（已存在则拒绝覆盖）
#   ./scripts/init-env.sh --force    # 覆盖已有 .env（会丢失原密钥，慎用！）
#
# 生成后请再编辑 .env 里的 BACKEND_CORS_ORIGINS、DEFAULT_ADMIN_EMAIL 等站点信息。
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -f .env && "${1:-}" != "--force" ]]; then
  echo "已存在 .env，拒绝覆盖（会让已加密的数据无法解密）。确需重建请加 --force。" >&2
  exit 1
fi

command -v python3 >/dev/null || { echo "需要 python3" >&2; exit 1; }

umask 077

# 单机 compose 里 MySQL、后端 worker（每个约 250-300MB）、Redis、nginx 共用内存：
# InnoDB 缓冲池取 35%（至少 256M）；worker 数取 CPU 核数，但不超过 30% 内存
# 能容纳的数量，也不超过 8；内存小于 4G 时 Redis 上限 128MB。
mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)
mem_mb=$(( mem_kb / 1024 ))
pool_mb=$(( mem_mb * 35 / 100 ))
(( pool_mb < 256 )) && pool_mb=256
cpus=$(nproc 2>/dev/null || echo 2)
workers_by_mem=$(( mem_mb * 30 / 100 / 300 ))
(( workers_by_mem < 1 )) && workers_by_mem=1
workers=$cpus
(( workers > workers_by_mem )) && workers=$workers_by_mem
(( workers > 8 )) && workers=8
redis_mb=256
(( mem_mb < 4096 )) && redis_mb=128
db_mem_mb=$(( pool_mb + 1024 ))
redis_mem_mb=$(( redis_mb + 256 ))
backend_mem_mb=$(( workers * 400 + 512 ))
(( backend_mem_mb < 1536 )) && backend_mem_mb=1536

python3 - "$pool_mb" "$workers" "$redis_mb" "$db_mem_mb" "$redis_mem_mb" "$backend_mem_mb" "${1:-}" <<'PY'
import base64
import os
import re
import secrets
import sys
import tempfile

pool_mb, workers, redis_mb, db_mem_mb, redis_mem_mb, backend_mem_mb, option = sys.argv[1:]
root_pw, db_pw, secret, admin_pw = (secrets.token_urlsafe(n) for n in (24, 24, 48, 12))
enc_keys = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
text = open(".env.example", encoding="utf-8").read()
values = {
    "MYSQL_ROOT_PASSWORD": root_pw,
    "MYSQL_PASSWORD": db_pw,
    "SECRET_KEY": secret,
    "METRICS_TOKEN": secrets.token_urlsafe(32),
    "DATA_ENCRYPTION_KEYS": enc_keys,
    "DEFAULT_ADMIN_PASSWORD": admin_pw,
    "MYSQL_INNODB_BUFFER_POOL_SIZE": f"{pool_mb}M",
    "WEB_CONCURRENCY": workers,
    "REDIS_MAXMEMORY": f"{redis_mb}mb",
    "DB_MEM_LIMIT": f"{db_mem_mb}m",
    "REDIS_MEM_LIMIT": f"{redis_mem_mb}m",
    "BACKEND_MEM_LIMIT": f"{backend_mem_mb}m",
    "REDIS_PASSWORD": secrets.token_urlsafe(24),
}
for key, value in values.items():
    pattern = re.compile(rf"^#?\s*{key}=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(f"{key}={value}", text, count=1)
    else:
        text += f"\n{key}={value}\n"
with tempfile.NamedTemporaryFile("w", dir=".", prefix=".env.", delete=False, encoding="utf-8") as handle:
    temporary = handle.name
    try:
        handle.write(text)
        handle.flush()
        if option == "--force":
            os.replace(temporary, ".env")
        else:
            os.link(temporary, ".env")
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
print("已生成 .env（权限 600）。")
print(f"首个管理员密码（只显示这一次，登录后请立即修改）：{admin_pw}")
PY
echo "请妥善备份 .env：丢失 DATA_ENCRYPTION_KEYS 将无法解密订单里的游戏密码和支付密钥。"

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

rand() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }

MYSQL_ROOT_PASSWORD="$(rand 24)"
MYSQL_PASSWORD="$(rand 24)"
SECRET_KEY="$(rand 48)"
DATA_ENCRYPTION_KEYS="$(fernet)"
ADMIN_PASSWORD="$(rand 12)"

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

python3 - "$MYSQL_ROOT_PASSWORD" "$MYSQL_PASSWORD" "$SECRET_KEY" "$DATA_ENCRYPTION_KEYS" \
  "$ADMIN_PASSWORD" "$pool_mb" "$workers" "$redis_mb" <<'PY'
import re
import sys

root_pw, db_pw, secret, enc_keys, admin_pw, pool_mb, workers, redis_mb = sys.argv[1:]
text = open(".env.example", encoding="utf-8").read()
values = {
    "MYSQL_ROOT_PASSWORD": root_pw,
    "MYSQL_PASSWORD": db_pw,
    "SECRET_KEY": secret,
    "DATA_ENCRYPTION_KEYS": enc_keys,
    "DEFAULT_ADMIN_PASSWORD": admin_pw,
    "MYSQL_INNODB_BUFFER_POOL_SIZE": f"{pool_mb}M",
    "WEB_CONCURRENCY": workers,
    "REDIS_MAXMEMORY": f"{redis_mb}mb",
}
for key, value in values.items():
    pattern = re.compile(rf"^#?\s*{key}=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(f"{key}={value}", text, count=1)
    else:
        text += f"\n{key}={value}\n"
with open(".env", "w", encoding="utf-8") as handle:
    handle.write(text)
PY
chmod 600 .env

echo "已生成 .env（权限 600）。"
echo "首个管理员密码（只显示这一次，登录后请立即修改）：$ADMIN_PASSWORD"
echo "请妥善备份 .env：丢失 DATA_ENCRYPTION_KEYS 将无法解密订单里的游戏密码和支付密钥。"

#!/usr/bin/env bash
# The deployment SSH key may request only this encrypted, fixed-site snapshot.
set -euo pipefail
umask 077
base=/opt/companion-gaming-system
[[ $EUID == 0 && -d $base && ! -L $base ]] || exit 1
cd "$base"
exec 9>.deploy.lock
flock -w 120 9
recipient_file="$base/backup-recipient"
keyring="$base/backup-keyring"
[[ -f $recipient_file && ! -L $recipient_file && $(stat -c '%u %a' "$recipient_file") == '0 600' ]] || exit 1
[[ -d $keyring && ! -L $keyring && $(stat -c '%u %a' "$keyring") == '0 700' ]] || exit 1
recipient=$(cat "$recipient_file")
[[ $recipient =~ ^[A-F0-9]{40}$ ]] || exit 1
[[ -f .env && ! -L .env && $(stat -c '%u %a' .env) == '0 600' ]] || exit 1
release=$(readlink -f current)
[[ $release == "$base/releases/"* && -f $release/docker-compose.yml ]] || exit 1
db=$(docker ps -q --filter label=com.docker.compose.project=companion-gaming-system --filter label=com.docker.compose.service=db)
[[ -n $db && $db != *$'\n'* ]] || exit 1
uploads=$(docker volume inspect -f '{{.Mountpoint}}' companion-gaming-system_backend_uploads)
[[ -d $uploads && $(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' companion-gaming-system_backend_uploads) == companion-gaming-system ]] || exit 1
work=$(mktemp -d "$base/.offsite.XXXXXXXX")
paused=()
cleanup() {
    local result=$?
    if (( ${#paused[@]} )); then docker unpause "${paused[@]}" >/dev/null || result=1; fi
    rm -rf -- "$work"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
cp -p .env "$work/.env"
cp "$release/docker-compose.yml" "$release/docker-compose.override.yml" "$work/"
mkdir "$work/uploads"
# Freeze application writers during the database and media snapshot. A deletion
# between these two copies would otherwise leave dangling attachment references.
backend=$(docker ps -q --filter label=com.docker.compose.project=companion-gaming-system --filter label=com.docker.compose.service=backend)
[[ -n $backend && $backend != *$'\n'* ]] || exit 1
for service in backend scheduler; do
    ids=$(docker ps -q --filter label=com.docker.compose.project=companion-gaming-system --filter "label=com.docker.compose.service=$service")
    while IFS= read -r id; do
        [[ -n $id ]] || continue
        docker pause "$id" >/dev/null
        paused+=("$id")
    done <<< "$ids"
done
storage_mode=$(docker exec "$db" sh -ec 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysql -uroot -BN -D "$MYSQL_DATABASE" -e "SELECT storage_mode FROM site_settings WHERE id=1"')
[[ $storage_mode == LOCAL ]] || { echo 'This backup requires LOCAL media. Configure independent object-storage replication before using COS.' >&2; exit 1; }
# Credentials stay in the container.
docker exec "$db" sh -ec 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysqldump -uroot --single-transaction --quick --hex-blob --no-tablespaces --set-gtid-purged=OFF --routines --events --triggers --databases "$MYSQL_DATABASE"' | gzip -1 > "$work/database.sql.gz"
gzip -t "$work/database.sql.gz"
tar -C "$uploads" -cf - . | tar -C "$work/uploads" -xf -
docker unpause "${paused[@]}" >/dev/null
paused=()
python3 - "$work" "$release" <<'PY'
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
root=Path(sys.argv[1])
digest=hashlib.sha256()
with (root/"database.sql.gz").open("rb") as dump:
    for block in iter(lambda: dump.read(1024 * 1024), b""):
        digest.update(block)
data={"version":1,"created_at":datetime.now(timezone.utc).isoformat(),"release":Path(sys.argv[2]).name,"database_sha256":digest.hexdigest(),"upload_files":sum(1 for p in (root/"uploads").rglob("*") if p.is_file())}
(root/"manifest.json").write_text(json.dumps(data)+"\n")
PY
# Standard OpenPGP encryption includes integrity protection. The server has no secret key.
tar -C "$work" -czf - .env database.sql.gz manifest.json docker-compose.yml docker-compose.override.yml uploads |
  gpg --homedir "$keyring" --batch --no-tty --trust-model always --recipient "$recipient" --cipher-algo AES256 --compress-algo none --encrypt

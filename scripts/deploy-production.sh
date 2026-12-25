#!/usr/bin/env bash
# Installed outside the checkout as a root-owned SSH forced command.
set -euo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C

die() { printf '%s\n' "$*" >&2; exit 1; }

base=/opt/companion-gaming-system
project=companion-gaming-system
repository=vow132/Companion-Gaming-System
prefix=ghcr.io/vow132/companion-gaming-system
if [[ ${SSH_ORIGINAL_COMMAND:-} == backup ]]; then
    exec /usr/local/libexec/companion-offsite-backup
fi
command_pattern='^(deploy|warm) ([0-9a-f]{40}) (sha256:[0-9a-f]{64}) (sha256:[0-9a-f]{64}) ([a-zA-Z0-9][a-zA-Z0-9_-]*(\[bot\])?)$'
[[ ${SSH_ORIGINAL_COMMAND:-} =~ $command_pattern ]] || die 'Invalid deployment command.'
mode=${BASH_REMATCH[1]}
sha=${BASH_REMATCH[2]}
backend="$prefix-backend@${BASH_REMATCH[3]}"
frontend="$prefix-frontend@${BASH_REMATCH[4]}"
actor=${BASH_REMATCH[5]}
[[ $EUID == 0 ]] || die 'The deployment command must run as root.'
[[ -d $base && ! -L $base && $(stat -c %u "$base") == 0 ]] || die 'Missing root-owned production directory.'
[[ -f $base/.env && ! -L $base/.env && $(stat -c '%u %a' "$base/.env") == '0 600' ]] ||
    die 'Provision the root-owned production .env with mode 600 first.'
(( (8#$(stat -c %a "$base") & 8#022) == 0 )) || die 'Production directory must be writable only by root.'
cd "$base"
restore_enabled=$(sed -n 's/^BACKUP_RESTORE_ENABLED=//p' "$base/.env")
restore_enabled=${restore_enabled:-false}
[[ $restore_enabled == true || $restore_enabled == false ]] || die 'BACKUP_RESTORE_ENABLED must be true or false.'
services=(db redis backend scheduler frontend)
if [[ $restore_enabled == true ]]; then services+=(restore-db restore-drill); fi
if [[ $mode == warm ]]; then
    # stdout is the binary transfer protocol's control channel.
    exec 9>"$base/.deploy.lock"
    flock -w 600 9 || die 'Another production deployment holds the lock.'
    exec timeout --kill-after=10s 40m /usr/bin/python3 -I /usr/local/libexec/companion-warm-layers \
        "$sha" "${backend#*@}" "${frontend#*@}" "$actor"
fi
mkdir -p "$base/logs"
log=$(mktemp "$base/logs/$(date -u +%Y%m%dT%H%M%SZ)-$sha-XXXXXXXX.log")
exec > >(tee -a "$log") 2>&1
printf 'Deploying %s. Server log: %s\n' "$sha" "$log"
exec 9>"$base/.deploy.lock"
flock -w 600 9 || die 'Another production deployment holds the lock.'

scratch=$(mktemp -d "$base/.deploy.XXXXXXXX")
stopped=()
cleanup() {
    local status=$?
    if (( ${#stopped[@]} )); then
        docker start "${stopped[@]}" >/dev/null || printf 'Could not restart previous application containers.\n' >&2
    fi
    rm -rf -- "$scratch"
    if (( status != 0 )); then printf 'Deployment failed (exit %s). See %s\n' "$status" "$log" >&2; fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

export DOCKER_CONFIG="$scratch/docker-config"
mkdir -m 700 "$DOCKER_CONFIG"
# Keep login inside this directory even on hosts with an OS credential helper.
printf '%s\n' '{"auths":{"ghcr.io":{}}}' > "$DOCKER_CONFIG/config.json"
IFS= read -r -t 30 -n 8193 token || die 'A registry token is required on stdin.'
[[ -n $token && ${#token} -le 8192 && $token != *[[:space:]]* ]] || die 'Invalid registry token.'
if IFS= read -r -t 5 -n 1 extra; then
    die 'Unexpected data after registry token.'
elif (( $? != 1 )); then
    die 'Expected EOF after registry token.'
fi
# GitHub API and source archives also require authentication for private repos.
# The header file keeps the short-lived token out of argv and deployment logs.
printf 'Authorization: Bearer %s\n' "$token" > "$scratch/github-headers"
printf '%s\n' "$token" | docker login ghcr.io --username "$actor" --password-stdin >/dev/null
unset token

download=(curl --disable --proto '=https' --connect-timeout 10 --retry 2 --retry-delay 1 -fsS
    -H "@$scratch/github-headers")
main_sha() {
    "${download[@]}" --max-time 30 -H 'Accept: application/vnd.github+json' -H 'Cache-Control: no-cache' \
        "https://api.github.com/repos/$repository/git/ref/heads/main" |
        python3 -c 'import json, sys
ref = json.load(sys.stdin)
if ref.get("ref") != "refs/heads/main" or ref["object"].get("type") != "commit":
    sys.exit("Unexpected GitHub main ref")
print(ref["object"]["sha"])'
}
head=$(main_sha)
[[ $head == "$sha" ]] || die 'Requested commit is no longer main.'
pair=$(printf '%s\n' "$backend" "$frontend" | sha256sum | cut -c1-16)
mkdir -p "$base/releases" "$base/backups"
release="$base/releases/$sha-$pair"
if [[ ! -d $release ]]; then
    mkdir "$scratch/release"
    "${download[@]}" --max-time 180 -o "$scratch/source.tar.gz" "https://codeload.github.com/$repository/tar.gz/$sha"
    archive_root="Companion-Gaming-System-$sha"
    tar -xzf "$scratch/source.tar.gz" --no-same-owner --same-permissions --strip-components=1 \
        -C "$scratch/release" "$archive_root/docker-compose.yml" "$archive_root/docker"
    [[ -f $scratch/release/docker-compose.yml && -d $scratch/release/docker/mysql ]] || die 'Incomplete release archive.'
    [[ -z $(find "$scratch/release" ! -type f ! -type d -print -quit) ]] || die 'Unexpected entry in release archive.'
    ln -s "$base/.env" "$scratch/release/.env"
    cat > "$scratch/release/docker-compose.override.yml" <<EOF
name: $project
services:
  backend:
    image: $backend
    pull_policy: missing
  scheduler:
    image: $backend
    pull_policy: missing
  restore-drill:
    image: $backend
    pull_policy: missing
  frontend:
    image: $frontend
    pull_policy: missing
EOF
    mv "$scratch/release" "$release"
fi
export BACKEND_IMAGE="$backend"
export FRONTEND_IMAGE="$frontend"
compose=(docker compose --project-name "$project" --env-file "$base/.env"
    -f "$release/docker-compose.yml" -f "$release/docker-compose.override.yml")
"${compose[@]}" config --quiet
"${compose[@]}" pull --policy missing "${services[@]}"
if [[ -f /usr/local/libexec/companion-warm-layers ]]; then
    /usr/bin/python3 -I /usr/local/libexec/companion-warm-layers --release-pins ||
        printf 'Warm-layer pins will be released by the scheduled cleanup.\n' >&2
fi
for image in "$backend" "$frontend"; do
    [[ $(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image") == "$sha" ]] ||
        die 'Image revision does not match the requested commit.'
done

site_health() {
    local port response
    port=$("${compose[@]}" port frontend 8080) || return 1
    [[ $port =~ ^127\.0\.0\.1:[0-9]+$ ]] || return 1
    response=$(curl --noproxy '*' --max-time 10 -fsS "http://$port/nginx-health") || return 1
    [[ $response == healthy ]] || return 1
    curl --noproxy '*' --max-time 10 -fsS "http://$port/api/v1/games/?page_size=1" |
        python3 -c 'import json, sys; data = json.load(sys.stdin); sys.exit(0 if isinstance(data.get("items"), list) and isinstance(data.get("total"), int) else 1)'
}

already_healthy() {
    local service id expected actual
    [[ -L $base/current && $(readlink -f "$base/current") == "$release" ]] || return 1
    for service in "${services[@]}"; do
        id=$("${compose[@]}" ps --quiet "$service") || return 1
        [[ -n $id && $id != *$'\n'* ]] || return 1
        [[ $(docker inspect --format '{{.State.Health.Status}}' "$id") == healthy ]] || return 1
        case $service in
            backend|scheduler|restore-drill) expected=$backend ;;
            frontend) expected=$frontend ;;
            *) continue ;;
        esac
        actual=$(docker inspect --format '{{.Config.Image}}' "$id") || return 1
        [[ $actual == "$expected" ]] || return 1
    done
    site_health
}
if [[ $restore_enabled == false ]]; then
    "${compose[@]}" stop --timeout 45 restore-drill restore-db
    for service in restore-drill restore-db; do
        ids=$("${compose[@]}" ps --all --quiet "$service")
        if [[ -n $ids ]]; then
            while IFS= read -r id; do docker update --restart=no "$id" >/dev/null; done <<< "$ids"
        fi
    done
fi
if already_healthy; then
    printf 'Release %s is already healthy.\n' "$sha"
    exit 0
fi

# Capture a coherent pre-migration copy of the persistent data. A failed backup
# restores any previously running writers. After migration starts, rollback
# requires a deliberate choice of a matching database and application release.
volumes=$(docker volume ls --format '{{.Name}}')
volume_path() {
    local name="${project}_$1" owner
    if ! grep -Fxq "$name" <<< "$volumes"; then return 0; fi
    owner=$(docker volume inspect --format '{{index .Labels "com.docker.compose.project"}}/{{index .Labels "com.docker.compose.volume"}}/{{.Driver}}' "$name") || return 1
    [[ $owner == "$project/$1/local" ]] || { printf 'Unexpected ownership of volume %s\n' "$name" >&2; return 1; }
    docker volume inspect --format '{{.Mountpoint}}' "$name"
}
db_data=$(volume_path mysql_data)
uploads=$(volume_path backend_uploads)
containers() {
    docker ps "$2" --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.service=$1" --filter 'label=com.docker.compose.oneoff=False'
}
check_mount() {
    local service=$1 destination=$2 expected=$3 ids id actual
    ids=$(containers "$service" -aq)
    if [[ -z $ids ]]; then return 0; fi
    while IFS= read -r id; do
        actual=$(docker inspect --format "{{range .Mounts}}{{if eq .Destination \"$destination\"}}{{.Name}}{{end}}{{end}}" "$id")
        [[ $actual == "$expected" ]] || die "Existing $service container uses an unexpected $destination mount."
    done <<< "$ids"
}
check_mount db /var/lib/mysql "${project}_mysql_data"
check_mount backend /app/uploads "${project}_backend_uploads"
if [[ -n $db_data || -n $uploads ]]; then
    used_kb=0
    for path in "$db_data" "$uploads"; do
        if [[ -n $path ]]; then
            [[ -d $path ]] || die 'Persistent volume is unavailable.'
            size=$(du -sk -- "$path" | cut -f1)
            used_kb=$((used_kb + size))
        fi
    done
    free_kb=$(df -Pk "$base/backups" | awk 'END {print $4}')
    (( free_kb > used_kb + 65536 )) || die 'Insufficient space for the pre-migration backup. Archive existing backups and retry.'
    mkdir "$scratch/backup"
    cp -p "$base/.env" "$scratch/backup/.env"
    docker ps -a --no-trunc --filter "label=com.docker.compose.project=$project" \
        --format '{{.Names}} {{.Image}}' > "$scratch/backup/previous-images"
    if [[ -L $base/current ]]; then readlink -f "$base/current" > "$scratch/backup/previous-release"; fi
    for service in restore-drill scheduler backend; do
        ids=$(containers "$service" -q)
        if [[ -n $ids ]]; then
            while IFS= read -r id; do
                stopped+=("$id")
                docker stop --time 45 "$id" >/dev/null
            done <<< "$ids"
        fi
    done
    if [[ -n $db_data && -n $(find "$db_data" -mindepth 1 -maxdepth 1 -print -quit) ]]; then
        db=$(containers db -q)
        [[ -n $db && $db != *$'\n'* ]] || die 'The previous database must be running to create a migration backup.'
        docker exec "$db" sh -ec 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"
            exec mysqldump -uroot --single-transaction --quick --hex-blob --no-tablespaces \
                --set-gtid-purged=OFF --routines --events --triggers --databases "$MYSQL_DATABASE"' |
            gzip -1 > "$scratch/backup/database.sql.gz"
        gzip -t "$scratch/backup/database.sql.gz"
    fi
    if [[ -n $uploads ]]; then
        tar -czf "$scratch/backup/uploads.tar.gz" -C "$uploads" .
        tar -tzf "$scratch/backup/uploads.tar.gz" >/dev/null
    fi
    # 与异地备份共用只含公钥的 keyring；持久目录只留加密快照。
    recipient_file="$base/backup-recipient"
    keyring="$base/backup-keyring"
    [[ -f $recipient_file && ! -L $recipient_file && $(stat -c '%u %a' "$recipient_file") == '0 600' ]] || die 'Provision the backup recipient before deployment.'
    [[ -d $keyring && ! -L $keyring && $(stat -c '%u %a' "$keyring") == '0 700' ]] || die 'Provision the public backup keyring before deployment.'
    recipient=$(cat "$recipient_file")
    [[ $recipient =~ ^[A-F0-9]{40}$ ]] || die 'Invalid backup recipient fingerprint.'
    backup="$base/backups/$(date -u +%Y%m%dT%H%M%SZ)-${scratch##*.}.tar.gpg"
    tar -C "$scratch/backup" -czf - . |
        gpg --homedir "$keyring" --batch --no-tty --trust-model always --recipient "$recipient" \
            --cipher-algo AES256 --compress-algo none --encrypt > "$scratch/encrypted-backup"
    [[ -s $scratch/encrypted-backup ]] || die 'Encrypted pre-migration backup is empty.'
    mv "$scratch/encrypted-backup" "$backup"
    sync -f "$backup"
    # 将旧部署脚本生成的明文目录转成加密归档，成功持久化后才清理源目录。
    while IFS= read -r -d '' legacy; do
        legacy_name=${legacy##*/}
        [[ $legacy_name =~ ^[0-9]{8}T[0-9]{6}Z-[A-Za-z0-9]+$ ]] || continue
        [[ ! -L $legacy && $(realpath -- "$legacy") == "$base/backups/$legacy_name" ]] || die 'Unexpected legacy backup path.'
        [[ ! -e $legacy.tar.gpg ]] || die 'Legacy backup archive already exists; verify it before removing the original.'
        tar -C "$legacy" -czf - . |
            gpg --homedir "$keyring" --batch --no-tty --trust-model always --recipient "$recipient" \
                --cipher-algo AES256 --compress-algo none --encrypt > "$scratch/legacy-backup"
        [[ -s $scratch/legacy-backup ]] || die 'Encrypted legacy backup is empty.'
        mv "$scratch/legacy-backup" "$legacy.tar.gpg"
        sync -f "$legacy.tar.gpg"
        rm -rf -- "$legacy"
    done < <(find "$base/backups" -mindepth 1 -maxdepth 1 -type d -print0)
    # 固定目录和后缀，只清理超过30天的加密快照。
    find "$base/backups" -maxdepth 1 -type f -name '*.tar.gpg' -mtime +30 -delete
    printf 'Pre-migration backup: %s\n' "$backup"
fi

head=$(main_sha)
[[ $head == "$sha" ]] || die 'main advanced during deployment preparation.'
ln -s "$release" "$scratch/current"
# Point manual Compose operations at the migration being attempted, including
# when startup fails and an operator needs to inspect the new containers.
mv -Tf "$scratch/current" "$base/current"
stopped=()
"${compose[@]}" up -d --pull never --wait --wait-timeout 360 "${services[@]}"
if [[ $restore_enabled == true ]]; then
    for service in restore-drill restore-db; do
        id=$("${compose[@]}" ps --quiet "$service")
        docker update --restart=unless-stopped "$id" >/dev/null
    done
fi
if ! site_health; then
    # Nginx resolves the backend container address when it starts.
    "${compose[@]}" restart --no-deps frontend
    for attempt in 1 2 3 4 5; do
        if site_health; then break; fi
        (( attempt < 5 )) || die 'Public frontend and catalog health checks failed.'
        sleep 2
    done
fi
printf 'Healthy production deployment: %s\n' "$sha"

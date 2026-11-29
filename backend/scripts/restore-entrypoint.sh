#!/bin/sh
set -eu
unset PROMETHEUS_MULTIPROC_DIR
reader_password=$(cat /run/restore-reader/password)
export DB_URL="mysql+aiomysql://gbp_restore_reader:${reader_password}@db:3306/${MYSQL_DATABASE}"
python -c 'import asyncio; from scripts.verify_backup_restore import check_source_reader; asyncio.run(check_source_reader())'
exec "$@"

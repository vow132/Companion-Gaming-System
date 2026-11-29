#!/bin/sh
set -eu
unset PROMETHEUS_MULTIPROC_DIR
reader_password=$(cat /run/restore-reader/password)
export DB_URL="mysql+aiomysql://gbp_restore_reader:${reader_password}@db:3306/${MYSQL_DATABASE}"
exec "$@"

#!/bin/sh
# Runs once per deployment using the source server's local socket.
set -eu
case "$MYSQL_DATABASE" in ''|*[!a-zA-Z0-9_-]*) echo 'Unsupported database identifier' >&2; exit 1;; esac
if [ "$MYSQL_USER" = gbp_restore_reader ]; then echo 'The restore reader needs a dedicated account' >&2; exit 1; fi
umask 077
file=/reader/password
if [ ! -s "$file" ]; then
  od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$file.new"
  mv "$file.new" "$file"
fi
password=$(cat "$file")
case "$password" in ''|*[!0-9a-f]*) exit 1;; esac
grant_db=$(printf '%s' "$MYSQL_DATABASE" | sed 's/_/\\_/g')
mysql --protocol=socket --user=root <<SQL
CREATE USER IF NOT EXISTS 'gbp_restore_reader'@'%' IDENTIFIED BY '$password';
ALTER USER 'gbp_restore_reader'@'%' IDENTIFIED BY '$password';
GRANT SELECT ON \`$grant_db\`.* TO 'gbp_restore_reader'@'%';
SQL
chmod 0444 "$file"

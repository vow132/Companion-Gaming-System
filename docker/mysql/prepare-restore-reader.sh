#!/bin/sh
# Runs once per deployment using the source server's local socket.
set -eu
case "$MYSQL_DATABASE" in ''|*[!a-zA-Z0-9_-]*) echo 'Unsupported database identifier' >&2; exit 1;; esac
if [ "$MYSQL_USER" = gbp_restore_reader ]; then echo 'The restore reader needs a dedicated account' >&2; exit 1; fi
umask 077
file=/reader/password
if [ ! -s "$file" ]; then
  openssl rand -hex 32 > "$file.new"
  mv "$file.new" "$file"
fi
password=$(cat "$file")
case "$password" in ''|*[!0-9a-f]*) exit 1;; esac
source_mysql() {
  mysql --protocol=SOCKET --socket=/var/run/mysqld/mysqld.sock --user=root "$@"
}
# With partial_revokes enabled, MySQL treats schema names in GRANT as literals.
if [ "$(source_mysql -Nse 'SELECT @@global.partial_revokes')" = 1 ]; then
  grant_db=$MYSQL_DATABASE
else
  grant_db=$(printf '%s' "$MYSQL_DATABASE" | sed 's/_/\\_/g')
fi
source_mysql <<SQL
CREATE USER IF NOT EXISTS 'gbp_restore_reader'@'%' IDENTIFIED BY '$password';
SQL
grants=$(source_mysql -BN --raw -e "SHOW GRANTS FOR 'gbp_restore_reader'@'%'")
principal='`gbp_restore_reader`@`%`'
while IFS= read -r line; do
  case "$line" in
    "GRANT USAGE ON *.* TO $principal"|"GRANT SELECT ON \`$grant_db\`.* TO $principal") ;;
    *) echo 'Existing restore reader has unexpected grants; inspect this account before deployment' >&2; exit 1;;
  esac
done <<GRANTS
$grants
GRANTS
source_mysql <<SQL
ALTER USER 'gbp_restore_reader'@'%' IDENTIFIED BY '$password';
GRANT SELECT ON \`$grant_db\`.* TO 'gbp_restore_reader'@'%';
SQL
chmod 0444 "$file"

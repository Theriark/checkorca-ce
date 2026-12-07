#!/usr/bin/env bash
# Backup of the Checkorca-CE database (phase C10-B, docs/backup-restore.md):
# one pg_dump in the custom format per run. Without an argument the file is
# written into the project folder; a relative output file is taken from the
# folder you run the script in.
#
#   bash scripts/backup.sh [output file]
#
# Works against the Docker Compose install of README.md: pg_dump runs in the
# db service of docker-compose.yml as the checkorca role. On another install
# run it against your own PostgreSQL with CHECKORCA_DB_EXEC="" (pg_dump on
# this host, with PGHOST, PGPORT and PGPASSWORD set as for psql), and
# CHECKORCA_DB_USER and CHECKORCA_DB_NAME when they are not checkorca.
#
# The dump is written to a temporary file next to the output (readable by
# this user only) and moved into place only when pg_dump succeeded: a failed
# run leaves no file behind.
#
# The dump holds the database, not the environment: the secrets of .env
# (SECRET_KEY, FERNET_KEY, and METRICS_TOKEN and EXTERNAL_HEARTBEAT_URL when
# set) are not in it and never printed. Keep them in your password manager,
# and keep every FERNET_KEY you ever used next to the backups
# (docs/auth.md, rotation), or the stored credentials of a restore cannot
# be read.
set -euo pipefail
# The dump holds raw customer mail, password hashes and encrypted
# credentials: no other user on this host may read it.
umask 077

# A file argument is relative to the folder the script was called from,
# not to the project folder the script changes into.
if [[ -n "${1:-}" && "${1}" != /* ]]; then
  set -- "${PWD}/${1}" "${@:2}"
fi
cd "$(dirname "$0")/.."
read -ra db_exec <<< "${CHECKORCA_DB_EXEC-docker compose exec -T db}"
db_user="${CHECKORCA_DB_USER:-checkorca}"
db_name="${CHECKORCA_DB_NAME:-checkorca}"
when="$(date -u +%Y%m%d-%H%M%S)"
out="${1:-checkorca-backup-${when}.dump}"
if [[ -e "${out}" ]]; then
  echo "backup: ${out} already exists; give a new file name" >&2
  exit 1
fi
partial="$(mktemp "${out}.partial.XXXXXX")"
trap 'rm -f "${partial}"' EXIT
"${db_exec[@]}" pg_dump --format=custom --username="${db_user}" "${db_name}" > "${partial}"
mv "${partial}" "${out}"
size="$(du -h "${out}" | cut -f1)"
echo "backup: wrote ${out} (${size}); keep the .env secrets and every old FERNET_KEY with it (docs/backup-restore.md)."

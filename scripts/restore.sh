#!/usr/bin/env bash
# Restore a Checkorca-CE backup made by scripts/backup.sh (phase C10-B,
# docs/backup-restore.md):
#
#   bash scripts/restore.sh checkorca-backup-YYYYmmdd-HHMMSS.dump
#
# A relative file name is taken from the folder you run the script in.
#
# 1. Checks that the dump can be read, before anything stops.
# 2. Stops the app (the web and worker containers). From here on the app is
#    started again however the script ends.
# 3. In ONE transaction as the checkorca role: drops the public schema with
#    everything in it, creates it empty and loads the dump into it. Any
#    error (a dump that breaks off, a statement that fails) rolls the whole
#    transaction back and the database stays exactly as it was. Because the
#    schema is recreated, a dump of the previous release also restores onto
#    a newer schema: no newer table is left behind.
# 4. Starts the app: on start the web container runs the migrations, so a
#    restored schema moves forward to this image's revision (the
#    one-release-back rule of docs/upgrade.md).
#
# The environment of .env is untouched: the same SECRET_KEY and FERNET_KEY
# must still be set, or sign-in sessions and stored credentials cannot be
# read.
#
# On another install: stop the app yourself and set CHECKORCA_MANAGE_APP=0,
# CHECKORCA_DB_EXEC="" (pg_restore and psql on this host, with PGHOST, PGPORT
# and PGPASSWORD set), and CHECKORCA_DB_USER and CHECKORCA_DB_NAME when they
# are not checkorca. Then run the migrations (python -m app migrate) before
# the app starts again.
set -euo pipefail

# A file argument is relative to the folder the script was called from,
# not to the project folder the script changes into.
if [[ -n "${1:-}" && "${1}" != /* ]]; then
  set -- "${PWD}/${1}" "${@:2}"
fi
cd "$(dirname "$0")/.."
read -ra db_exec <<< "${CHECKORCA_DB_EXEC-docker compose exec -T db}"
db_user="${CHECKORCA_DB_USER:-checkorca}"
db_name="${CHECKORCA_DB_NAME:-checkorca}"
manage_app="${CHECKORCA_MANAGE_APP:-1}"
dump="${1:-}"
if [[ -z "${dump}" || ! -f "${dump}" ]]; then
  echo "restore: name the backup file: bash scripts/restore.sh <file.dump>" >&2
  exit 1
fi
if ! "${db_exec[@]}" pg_restore --list < "${dump}" > /dev/null; then
  echo "restore: ${dump} is not a readable backup; nothing was changed" >&2
  exit 1
fi

start_app() {
  echo "restore: starting the app (the web container runs the migrations)"
  docker compose up -d --wait
}

# The SQL of the restore, on stdout: BEGIN, the new empty schema, the dump,
# and COMMIT only when pg_restore read the whole dump. Otherwise the input
# ends with an error instead (the \. first ends a COPY the dump broke off
# in; outside a COPY it is an error itself), psql stops on it and the
# transaction rolls back: psql never commits half a dump.
restore_sql() {
  printf 'BEGIN;\nSET client_min_messages = warning;\nDROP SCHEMA IF EXISTS public CASCADE;\nCREATE SCHEMA public;\n'
  if "${db_exec[@]}" pg_restore --no-owner --no-acl --file=- < "${dump}"; then
    printf 'COMMIT;\n'
  else
    printf '\n\\.\n'
    printf "DO \$\$ BEGIN RAISE EXCEPTION 'the dump could not be read to the end'; END \$\$;\n"
  fi
}

if [[ "${manage_app}" == "1" ]]; then
  echo "restore: stopping the app"
  docker compose stop web worker > /dev/null
  trap start_app EXIT
fi
echo "restore: loading ${dump} into the database (one transaction)"
if ! restore_sql | "${db_exec[@]}" psql --no-psqlrc --quiet --set=ON_ERROR_STOP=1 \
    --username="${db_user}" --dbname="${db_name}" > /dev/null; then
  echo "restore: failed; the database was rolled back and is unchanged" >&2
  exit 1
fi
echo "restore: loaded ${dump}"
if [[ "${manage_app}" == "1" ]]; then
  echo "restore: open /healthz and /readyz, sign in, and check the data (docs/backup-restore.md)."
fi

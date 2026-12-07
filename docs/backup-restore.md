# Backup and restore

Phase C10-B. What an operator of a self-hosted Checkorca-CE keeps, how, and
how it comes back. The Docker Compose install of the README is the example;
`scripts/backup.sh` and `scripts/restore.sh` work against it. On another
install the same `pg_dump`/`pg_restore` against your PostgreSQL does the
same job.

## What a backup must hold

1. **The database** (`scripts/backup.sh`): every client, job, result, raw
   message, occurrence, flip, notification, user, session and setting of the
   installation, in one custom-format dump. Nothing outside this database is
   in it.
2. **The environment secrets** (`.env`, kept in a password manager, never
   in the dump or next to it): `SECRET_KEY`, `FERNET_KEY`, and
   `METRICS_TOKEN` and `EXTERNAL_HEARTBEAT_URL` when set, plus the seed
   passwords of a Development or Stage install. Without the same
   `SECRET_KEY` a restored install cannot read its old session cookies and
   API tokens; without the `FERNET_KEY` that was current when the backup was
   made, the stored credentials (the IMAP passwords, channel secrets) cannot
   be decrypted.
3. **Every `FERNET_KEY` you ever used**, for as long as you keep backups
   made under it (docs/auth.md, rotation): a backup from before a rotation
   restores rows that only the old key can read.

```sh
bash scripts/backup.sh                       # writes checkorca-backup-<UTC time>.dump
bash scripts/backup.sh /safe/place/name.dump # or names the file itself
```

Without an argument the dump goes into the project folder (the folder of
`docker-compose.yml`). A file name you give is taken as usual: an absolute
path as it is, a relative one from the folder you run the script in (from
`/srv/backups`, `bash /opt/checkorca/scripts/backup.sh mine.dump` writes
`/srv/backups/mine.dump`). The same holds for the file `scripts/restore.sh`
reads.

`pg_dump` runs in the `db` service as the `checkorca` role. The script sets
`umask 077`, so the dump is readable by your user only (it holds raw
customer mail, password hashes and encrypted credentials), and writes it to
a temporary file that is moved into place only when `pg_dump` succeeded: a
failed backup leaves no file behind.

Back up daily: the retention purge (docs/ingest.md) keeps raw messages 30
days by default, results and flip history 90 days, audit events 365 days, so
an older backup is the only place a purged row still exists. A restore
brings purged rows back until the next daily purge removes them again.

## Restore

```sh
bash scripts/restore.sh checkorca-backup-20261124-013000.dump
```

What the script does, in order:

1. Checks that the file is a readable dump (`pg_restore --list`); nothing
   stops or changes when it is not.
2. Stops the app (`docker compose stop web worker`). From here on the app
   is started again however the script ends.
3. Replaces the database content in **one transaction**, as the `checkorca`
   role: `DROP SCHEMA public CASCADE`, `CREATE SCHEMA public`, then the
   dump (`pg_restore --no-owner --no-acl`, run through
   `psql --set=ON_ERROR_STOP=1`). Any error, including a dump that breaks
   off part-way, rolls the whole transaction back: the database is then
   exactly as it was before, never half-dropped. Because the schema is
   recreated, a dump of the previous release leaves no newer table behind.
4. Starts the app (`docker compose up -d --wait`). The web container runs
   the migrations on start, so a dump of the previous release moves forward
   to this image's revision (the one-release-back rule of
   [upgrade.md](upgrade.md)).

Then:

1. `GET /healthz` answers the running version; `GET /readyz` answers 200
   once the worker has ticked (up to a minute).
2. Sign in with the accounts of the backup; sessions of the backup are only
   readable with the same `SECRET_KEY`.
3. Spot-check the Morning check and one client page.

On another install (your own PostgreSQL): stop the app yourself, run
`CHECKORCA_MANAGE_APP=0 CHECKORCA_DB_EXEC="" bash scripts/restore.sh <file>`
with `PGHOST`, `PGPORT` and `PGPASSWORD` set as for `psql`
(`CHECKORCA_DB_USER` and `CHECKORCA_DB_NAME` when they are not
`checkorca`), then `python -m app migrate` and start the app.
Use the client tools (`pg_dump`, `pg_restore`, `psql`) of your server's
major version: a newer `pg_restore` writes settings an older server
refuses (PostgreSQL 17's `transaction_timeout` on a 16 server), and the
restore then fails and rolls back. The Docker Compose default runs the
tools inside the `db` container, so they always match. The same
variables let `scripts/backup.sh` dump such an install.

CI runs exactly these two commands on every gate run (job `restore-test`
of `ci.yml`, with the PostgreSQL 16 client tools of the server's image): it seeds a database with
the accounts and the demo data, dumps it with `scripts/backup.sh`, restores
the dump into a second, empty database with `scripts/restore.sh`, checks
that every table holds the same number of rows in both, and runs
`python -m app migrate` on the restored database.

Rollback after a bad upgrade is the same procedure with the backup made
before the upgrade (docs/ci-cd.md, Rollback).

## What a backup never touches

Checkorca-CE watches backups and job results of other systems; its own
backup is only this database (legal D-5). The retention purge, an upgrade
and a restore never read or write the MSP's backup files, backup jobs or
their results: those live outside this server, and Checkorca only stores the
alert mails and pings they send. Conversely, a database backup of an MSP's
own systems never contains Checkorca data; back up Checkorca itself as
described here.

"""scripts/backup.sh and scripts/restore.sh (phase C10-B): a real round trip.

The scripts run as they are, with their own pg_dump, pg_restore and psql
commands, against two scratch databases on the test server. The client
tools must be the server's major version (db_exec_prefix picks them: the
host's /usr/lib/postgresql/<major>/bin, or the server's container, or
CHECKORCA_TEST_DB_EXEC such as `podman exec -i <container>`), passed as
CHECKORCA_DB_EXEC; PGHOST, PGPORT and PGPASSWORD come from DATABASE_URL.
CHECKORCA_MANAGE_APP=0: there is no compose app to
stop and start; the app's own start runs `python -m app migrate`, which the
tests do by hand.

Covered: a same-revision round trip, a previous-revision dump onto a newer
schema that then migrates forward, a dump that breaks off part-way (the
database stays exactly as it was), and the backup's file mode and its
temporary file.
"""

import asyncio
import os
import shutil
import stat
import subprocess
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.__main__ import alembic_config
from app.settings import load_settings
from helpers import DATABASE_URL

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "checkorca_backup_source"
TARGET = "checkorca_backup_target"
AT = datetime(2027, 1, 4, 9, tzinfo=UTC)


def url_of(database: str) -> str:
    return (
        make_url(DATABASE_URL)
        .set(database=database)
        .render_as_string(hide_password=False)
    )


async def _execute(database: str, *statements: str) -> list[list[tuple[object, ...]]]:
    engine = create_async_engine(
        url_of(database), poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as connection:
            answers = []
            for statement in statements:
                result = await connection.execute(text(statement))
                answers.append(
                    [tuple(row) for row in result.all()] if result.returns_rows else []
                )
            return answers
    finally:
        await engine.dispose()


def execute(database: str, *statements: str) -> list[list[tuple[object, ...]]]:
    return asyncio.run(_execute(database, *statements))


def migrate(database: str, revision: str) -> None:
    settings = load_settings(database_url=url_of(database))
    command.upgrade(alembic_config(settings), revision)


def head_and_previous() -> tuple[str, str]:
    scripts = ScriptDirectory.from_config(alembic_config(load_settings()))
    head = scripts.get_revision(scripts.get_current_head())
    assert head is not None and isinstance(head.down_revision, str)
    return head.revision, head.down_revision


def add_client(database: str, name: str) -> uuid.UUID:
    found = uuid.uuid4()
    execute(
        database,
        "INSERT INTO client (id, name, name_key, created_at) VALUES "
        f"('{found}', '{name}', '{name.lower()}', '{AT.isoformat()}')",
    )
    return found


def clients(database: str) -> set[tuple[object, ...]]:
    return set(execute(database, "SELECT id, name FROM client")[0])


def revision_of(database: str) -> str:
    return str(execute(database, "SELECT version_num FROM alembic_version")[0][0][0])


def tables_of(database: str) -> set[str]:
    query = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    return {str(row[0]) for row in execute(database, query)[0]}


def server_major() -> int:
    database = make_url(DATABASE_URL).database
    assert database is not None
    answer = execute(database, "SHOW server_version_num")[0][0][0]
    return int(str(answer)) // 10000


def db_exec_prefix() -> str:
    """The command prefix for pg_dump, pg_restore and psql, as
    CHECKORCA_DB_EXEC: client tools of the server's own major version (a
    newer pg_restore writes settings an older server refuses, such as
    transaction_timeout). CHECKORCA_TEST_DB_EXEC first; else this host's
    tools of that version (Debian and Ubuntu install them under
    /usr/lib/postgresql/<major>/bin); else the server's own container
    (CI's service container publishes the port), as the scripts' default
    `docker compose exec -T db`."""
    given = os.environ.get("CHECKORCA_TEST_DB_EXEC")
    if given is not None:
        return given
    major = server_major()
    tools = Path(f"/usr/lib/postgresql/{major}/bin")
    if (tools / "pg_restore").exists():
        return f"env PATH={tools}:{os.environ.get('PATH', '')}"
    port = make_url(DATABASE_URL).port or 5432
    if shutil.which("docker"):
        found = subprocess.run(
            ["docker", "ps", "--quiet", "--filter", f"publish={port}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
        if len(found) == 1:
            return f"docker exec -i {found[0]}"
    raise AssertionError(
        f"no PostgreSQL {major} client tools: set CHECKORCA_TEST_DB_EXEC"
    )


def script_env() -> dict[str, str]:
    url = make_url(DATABASE_URL)
    env = dict(os.environ)
    env.update(
        CHECKORCA_DB_EXEC=db_exec_prefix(),
        CHECKORCA_DB_USER=str(url.username),
        CHECKORCA_MANAGE_APP="0",
        PGHOST=str(url.host),
        PGPORT=str(url.port or 5432),
        PGPASSWORD=str(url.password or ""),
    )
    return env


def run_script(
    name: str, *args: str, database: str, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = script_env()
    env["CHECKORCA_DB_NAME"] = database
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / name), *args],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def scratch() -> Iterator[None]:
    """Two empty scratch databases next to the test database."""
    database = make_url(DATABASE_URL).database
    assert database is not None
    names = (SOURCE, TARGET)
    execute(database, *(f"DROP DATABASE IF EXISTS {name}" for name in names))
    execute(database, *(f"CREATE DATABASE {name}" for name in names))
    yield
    execute(
        database, *(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)" for name in names)
    )


def backup(tmp_path: Path) -> Path:
    dump = tmp_path / "checkorca.dump"
    done = run_script("backup.sh", str(dump), database=SOURCE)
    assert done.returncode == 0, done.stderr
    assert f"backup: wrote {dump}" in done.stdout
    return dump


@pytest.mark.usefixtures("scratch")
def test_a_backup_restores_onto_the_same_revision(tmp_path: Path) -> None:
    """The dump replaces the target's content: the source's rows come back,
    the target's own rows are gone, the revision is the dump's. The dump is
    readable by its owner only and no temporary file is left."""
    head, _ = head_and_previous()
    migrate(SOURCE, head)
    migrate(TARGET, head)
    kept = add_client(SOURCE, "Dental practice")
    add_client(TARGET, "Overwritten client")
    dump = backup(tmp_path)
    assert stat.S_IMODE(dump.stat().st_mode) == 0o600
    assert [path.name for path in tmp_path.iterdir()] == [dump.name]

    done = run_script("restore.sh", str(dump), database=TARGET)
    assert done.returncode == 0, done.stderr
    assert clients(TARGET) == {(kept, "Dental practice")}
    assert revision_of(TARGET) == head
    assert tables_of(TARGET) == tables_of(SOURCE)


@pytest.mark.usefixtures("scratch")
def test_a_previous_release_dump_restores_onto_a_newer_schema(tmp_path: Path) -> None:
    """A dump of the previous revision onto a database at head: the newer
    tables are gone with the old schema, the revision goes back, and the
    migrations on start move it forward again with the data kept."""
    head, previous = head_and_previous()
    migrate(SOURCE, previous)
    migrate(TARGET, head)
    kept = add_client(SOURCE, "Dental practice")
    dump = backup(tmp_path)

    done = run_script("restore.sh", str(dump), database=TARGET)
    assert done.returncode == 0, done.stderr
    assert revision_of(TARGET) == previous
    assert tables_of(TARGET) == tables_of(SOURCE)
    migrate(TARGET, "head")
    assert revision_of(TARGET) == head
    assert clients(TARGET) == {(kept, "Dental practice")}


# A pg_restore that breaks off inside the COPY of the client rows, as one
# reading a damaged dump does after it already sent part of the SQL: the
# worst case for the restore's single transaction.
BREAKING_EXEC = """#!/usr/bin/env bash
if [[ "$1" == pg_restore && " $* " == *" --file=- "* ]]; then
  ${PREFIX} "$@" | awk '{ print }
    /^COPY public.client /{ cut = NR + 5 }
    cut && NR >= cut { exit }'
  exit 1
fi
exec ${PREFIX} "$@"
"""


def run_breaking_restore(
    dump: Path, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    wrapper = tmp_path / "breaking-exec.sh"
    wrapper.write_text(BREAKING_EXEC)
    wrapper.chmod(0o700)
    env = script_env()
    env.update(
        PREFIX=env["CHECKORCA_DB_EXEC"],
        CHECKORCA_DB_EXEC=str(wrapper),
        CHECKORCA_DB_NAME=TARGET,
    )
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "restore.sh"), str(dump)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.usefixtures("scratch")
def test_a_broken_dump_leaves_the_database_unchanged(tmp_path: Path) -> None:
    """A dump that breaks off inside its data, a truncated dump and a file
    that is no dump: the restore fails, and the target keeps its schema,
    rows and revision (never half-dropped)."""
    head, _ = head_and_previous()
    migrate(SOURCE, head)
    migrate(TARGET, head)
    for number in range(50):
        add_client(SOURCE, f"Client {number:02}")
    own = add_client(TARGET, "Target client")
    dump = backup(tmp_path)
    content = dump.read_bytes()
    truncated = tmp_path / "truncated.dump"
    truncated.write_bytes(content[: len(content) * 3 // 4])
    garbage = tmp_path / "garbage.dump"
    garbage.write_bytes(b"not a dump\n")
    before = tables_of(TARGET)

    def assert_unchanged() -> None:
        assert clients(TARGET) == {(own, "Target client")}
        assert revision_of(TARGET) == head
        assert tables_of(TARGET) == before

    broken = run_breaking_restore(dump, tmp_path)
    assert broken.returncode != 0
    assert "the database was rolled back and is unchanged" in broken.stderr
    assert_unchanged()
    for bad in (truncated, garbage):
        done = run_script("restore.sh", str(bad), database=TARGET)
        assert done.returncode != 0
        assert "nothing was changed" in done.stderr
        assert_unchanged()


@pytest.mark.usefixtures("scratch")
def test_a_failed_backup_leaves_no_file(tmp_path: Path) -> None:
    """pg_dump of a database that does not exist fails: no dump and no
    temporary file are left behind."""
    dump = tmp_path / "missing.dump"
    done = run_script("backup.sh", str(dump), database="checkorca_no_such_database")
    assert done.returncode != 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("scratch")
def test_relative_file_names_are_taken_from_the_callers_folder(
    tmp_path: Path,
) -> None:
    """Run from another folder, a relative name means that folder: the
    backup is written there (not into the project folder) and the restore
    reads it from there."""
    head, _ = head_and_previous()
    migrate(SOURCE, head)
    migrate(TARGET, head)
    kept = add_client(SOURCE, "Dental practice")
    assert tmp_path != ROOT

    done = run_script("backup.sh", "mine.dump", database=SOURCE, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "mine.dump").is_file()
    assert not (ROOT / "mine.dump").exists()

    done = run_script("restore.sh", "mine.dump", database=TARGET, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert clients(TARGET) == {(kept, "Dental practice")}


@pytest.mark.usefixtures("scratch")
def test_c11_ingest_marks_only_the_inbox_of_an_earlier_seed() -> None:
    """The demo inbox an earlier seed made (Development, Stage) gets
    seed_data when it shares the created_at of the seed's clients; a real
    inbox with the same label and another created_at stays unmarked."""
    migrate(SOURCE, "c9_notify")
    seeded = "2026-11-22T08:00:00+00:00"
    later = "2026-12-01T10:30:00+00:00"
    demo_inbox, real_inbox = uuid.uuid4(), uuid.uuid4()
    execute(
        SOURCE,
        "INSERT INTO client (id, name, name_key, notes, created_at) VALUES "
        f"('{uuid.uuid4()}', 'Quillfern Dental Studio', 'quillfern dental studio', "
        f"'Seed data', '{seeded}')",
        *(
            "INSERT INTO inbox (id, kind, label, code, created_at, updated_at) "
            f"VALUES ('{inbox}', 'smtp', 'Demo alerts (seed data)', '{code}', "
            f"'{at}', '{at}')"
            for inbox, code, at in (
                (demo_inbox, "a" * 24, seeded),
                (real_inbox, "b" * 24, later),
            )
        ),
    )
    migrate(SOURCE, "c11_ingest")
    marked = execute(SOURCE, "SELECT id, seed_data FROM inbox")[0]
    assert {(str(inbox), flag) for inbox, flag in marked} == {
        (str(demo_inbox), True),
        (str(real_inbox), False),
    }


@pytest.mark.usefixtures("scratch")
def test_c11_seed_marker_marks_the_seeded_clients_and_clears_the_note() -> None:
    """The 20 clients an earlier seed made (note 'Seed data', the seed's
    created_at) are marked and lose the note; the seed's inbox gets a neutral
    label. A real client that happens to have that note keeps it, unmarked."""
    migrate(SOURCE, "c11_ingest")
    seeded = "2026-11-22T08:00:00+00:00"
    later = "2026-12-01T10:30:00+00:00"
    demo_inbox = uuid.uuid4()
    rows = [
        "INSERT INTO client (id, name, name_key, notes, created_at) VALUES "
        f"('{uuid.uuid4()}', 'Client {n:02}', 'client {n:02}', 'Seed data', "
        f"'{seeded}')"
        for n in range(20)
    ]
    real = uuid.uuid4()
    rows.append(
        "INSERT INTO client (id, name, name_key, notes, created_at) VALUES "
        f"('{real}', 'Real Client Ltd', 'real client ltd', 'Seed data', '{later}')"
    )
    rows.append(
        "INSERT INTO inbox (id, kind, label, code, created_at, updated_at, "
        f"seed_data) VALUES ('{demo_inbox}', 'smtp', 'Demo alerts (seed data)', "
        f"'{'c' * 24}', '{seeded}', '{seeded}', true)"
    )
    execute(SOURCE, *rows)
    migrate(SOURCE, "c11_seed_marker")
    clients = execute(SOURCE, "SELECT id, notes, seed_data FROM client")[0]
    marked = [row for row in clients if row[2]]
    assert len(marked) == 20 and {row[1] for row in marked} == {""}
    assert [(str(row[0]), row[1], row[2]) for row in clients if not row[2]] == [
        (str(real), "Seed data", False)
    ]
    labels = execute(SOURCE, "SELECT label FROM inbox")[0]
    assert labels == [("Backup alerts",)]


@pytest.mark.usefixtures("scratch")
def test_c12_seed_results_marks_only_the_earlier_seeds_results() -> None:
    """Results tied to the marked inbox or a marked client's job, and the
    earlier seed's purged Unmatched result (every field as the seed wrote
    it), are marked; a real orphaned result with the same names but another
    time stays unmarked."""
    migrate(SOURCE, "c12_pack_values")
    at = "2026-11-22T08:00:00+00:00"
    inbox, client, job, mail = (uuid.uuid4() for _ in range(4))
    by_mail, by_job, orphan, real = (uuid.uuid4() for _ in range(4))
    orphan_at = "2026-11-13T05:12:00+00:00"
    real_at = "2026-11-13T09:40:00+00:00"

    def result(rid: uuid.UUID, received: str, run_id: str, **link: str) -> str:
        columns = ", ".join(
            [
                "id",
                "status",
                "received_at",
                "job_name",
                "client_hint",
                "run_id",
                "details",
                *link,
            ]
        )
        values = ", ".join(
            [
                f"'{rid}'",
                "'failed'",
                f"'{received}'",
                "'Tape rotation backup'",
                "'Example Archive Services'",
                f"'{run_id}'",
                '\'{"host": "FS-01"}\'',
                *(f"'{v}'" for v in link.values()),
            ]
        )
        return f"INSERT INTO job_result ({columns}) VALUES ({values})"

    execute(
        SOURCE,
        "INSERT INTO inbox (id, kind, label, code, created_at, updated_at, "
        f"seed_data) VALUES ('{inbox}', 'smtp', 'Backup alerts', '{'d' * 24}', "
        f"'{at}', '{at}', true)",
        "INSERT INTO client (id, name, name_key, created_at, seed_data) VALUES "
        f"('{client}', 'Quillfern Dental Studio', 'quillfern dental studio', "
        f"'{at}', true)",
        "INSERT INTO job (id, client_id, name, name_key, kind, schedule_kind, "
        "schedule_expr, timezone, ping_token, created_at, updated_at) VALUES "
        f"('{job}', '{client}', 'VM backup', 'vm backup', 'backup', 'daily', "
        f"'23:00', 'Europe/Lisbon', '{'p' * 24}', '{at}', '{at}')",
        "INSERT INTO raw_message (id, inbox_id, received_at, sha256, "
        "body_sha256, size, body_zlib, purge_after) VALUES "
        f"('{mail}', '{inbox}', '{at}', '{'a' * 64}', '{'b' * 64}', 1, "
        f"'\\x00', '{at}')",
        result(by_mail, at, "x", raw_message_id=str(mail)),
        result(by_job, at, "y", job_id=str(job)),
        result(orphan, orphan_at, "run-20261113-0502"),
        result(real, real_at, "run-20261113-0930"),
    )
    migrate(SOURCE, "c12_seed_results")
    marked = dict(execute(SOURCE, "SELECT id, seed_data FROM job_result")[0])
    assert {str(rid): flag for rid, flag in marked.items()} == {
        str(by_mail): True,
        str(by_job): True,
        str(orphan): True,
        str(real): False,
    }

"""Migration c12_pack_values: the neutral pack status and origin names.

A parser_pack row written with the old names (status unverified-synthetic,
fixture origin synthetic) gets the new ones in its status and its stored
Pack YAML, comments and layout kept; the CHECK takes only the new status.
The downgrade gives the old names back. Runs on a scratch database next to
the test database.
"""

import asyncio
import importlib.util
import logging
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.__main__ import alembic_config
from app.settings import load_settings
from helpers import DATABASE_URL

SCRATCH = "checkorca_pack_values"
AT = "2026-12-01T10:00:00+00:00"
LEGACY_YAML = """# Example Tool: unverified-synthetic until a real mail confirms it.
id: example-tool
version: 2
vendor: Example Tool
status: unverified-synthetic
match:
  all:
    - from: '@example\\.com$'
status_rules:
  - {status: success, regex: '(?i)success'}
fixtures:
  - {name: sample-ok, origin: synthetic, class: success}
  - {name: sample-real, origin: real, class: failed}
"""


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


def config() -> Config:
    return alembic_config(load_settings(database_url=url_of(SCRATCH)))


@pytest.fixture
def scratch() -> Iterator[None]:
    database = make_url(DATABASE_URL).database
    assert database is not None
    execute(
        database, f"DROP DATABASE IF EXISTS {SCRATCH}", f"CREATE DATABASE {SCRATCH}"
    )
    yield
    execute(database, f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)")


def insert(pack_id: str, status: str, source: str, body: str) -> None:
    quoted = body.replace("'", "''")
    execute(
        SCRATCH,
        "INSERT INTO parser_pack (id, version, vendor, status, source, yaml, "
        f"created_at, updated_at) VALUES ('{pack_id}', 2, 'Example Tool', "
        f"'{status}', '{source}', '{quoted}', '{AT}', '{AT}')",
    )


def row(pack_id: str) -> tuple[str, str]:
    ((status, body),) = execute(
        SCRATCH, f"SELECT status, yaml FROM parser_pack WHERE id = '{pack_id}'"
    )[0]
    return str(status), str(body)


@pytest.mark.usefixtures("scratch")
def test_the_old_names_become_the_new_ones_and_back() -> None:
    migrations = config()
    command.upgrade(migrations, "c11_seed_marker")
    insert("example-tool", "unverified-synthetic", "custom", LEGACY_YAML)
    verified = LEGACY_YAML.replace(
        "status: unverified-synthetic", "status: verified"
    ).replace("origin: synthetic", "origin: real")
    insert("verified-tool", "verified", "custom", verified)

    command.upgrade(migrations, "c12_pack_values")
    status, body = row("example-tool")
    assert status == "unverified"
    assert "status: unverified\n" in body
    assert "{name: sample-ok, origin: public-documentation, class: success}" in body
    assert "{name: sample-real, origin: real, class: failed}" in body
    # Comments stay as written; only values change.
    assert body.splitlines()[0] == LEGACY_YAML.splitlines()[0]
    document = yaml.safe_load(body)
    assert document["status"] == "unverified"
    assert row("verified-tool") == ("verified", verified)
    with pytest.raises(IntegrityError):
        insert("old-tool", "unverified-synthetic", "custom", LEGACY_YAML)

    command.downgrade(migrations, "c11_seed_marker")
    assert row("example-tool") == ("unverified-synthetic", LEGACY_YAML)
    assert row("verified-tool") == ("verified", verified)
    with pytest.raises(IntegrityError):
        insert("new-tool", "unverified", "custom", LEGACY_YAML)


def c12() -> ModuleType:
    path = Path(__file__).parents[2] / "migrations/versions/c12_pack_values.py"
    spec = importlib.util.spec_from_file_location("c12_pack_values", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPGRADE = (
    ("unverified-synthetic", "unverified"),
    ("synthetic", "public-documentation"),
)


def migration_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "migrations.c12_pack_values"]


def test_a_plain_rewrite_is_logged_with_ids_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The note's text reads "origin: synthetic" too: the line rewrite changes
    # a value, so the row is written out again as plain YAML.
    body = f"{LEGACY_YAML}notes: |\n  Mail origin: synthetic\n"
    with caplog.at_level(logging.DEBUG, logger="migrations.c12_pack_values"):
        rewritten = c12()._rewrite("example-tool", body, *UPGRADE)
    assert yaml.safe_load(rewritten)["notes"] == "Mail origin: synthetic\n"
    (record,) = migration_records(caplog)
    assert record.levelno == logging.DEBUG
    assert record.__dict__["pack_id"] == "example-tool"
    assert record.__dict__["fields"] == ["origin", "status"]
    assert record.__dict__["paths"] == ["/status", "/fixtures/0/origin"]
    assert "plain YAML" in record.__dict__["reason"]
    logged = f"{record.getMessage()} {vars(record)!r}"
    for value in ("synthetic", "public-documentation", "Example Tool", "Mail"):
        assert value not in logged, value


def test_a_row_that_is_not_yaml_is_logged_and_kept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    body = "status: [unverified-synthetic\norigin: synthetic"
    with caplog.at_level(logging.DEBUG, logger="migrations.c12_pack_values"):
        assert c12()._rewrite("broken-tool", body, *UPGRADE) == body
        assert c12()._rewrite("example-tool", LEGACY_YAML, *UPGRADE) != LEGACY_YAML
    (record,) = migration_records(caplog)
    assert record.__dict__["pack_id"] == "broken-tool"
    assert record.__dict__["paths"] == []
    assert "not YAML" in record.__dict__["reason"]
    assert "synthetic" not in f"{record.getMessage()} {vars(record)!r}"

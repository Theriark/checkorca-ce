"""The whole migration chain on an empty database: c0_baseline, then every
revision up to head, then the app answers on it (phase C12-B). Runs on a
scratch database next to the test database."""

import asyncio
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.__main__ import alembic_config
from app.main import create_app
from app.settings import load_settings
from helpers import DATABASE_URL, running

SCRATCH = "checkorca_upgrade_path"


def url_of(database: str) -> str:
    return (
        make_url(DATABASE_URL)
        .set(database=database)
        .render_as_string(hide_password=False)
    )


async def _scalar(database: str, statement: str) -> object:
    engine = create_async_engine(
        url_of(database), poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text(statement))
            return result.scalar() if result.returns_rows else None
    finally:
        await engine.dispose()


def execute(database: str, *statements: str) -> None:
    for statement in statements:
        asyncio.run(_scalar(database, statement))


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


@pytest.mark.usefixtures("scratch")
async def test_c0_baseline_upgrades_step_by_step_to_head() -> None:
    migrations = config()
    script = ScriptDirectory.from_config(migrations)
    (head,) = script.get_heads()
    chain = [rev.revision for rev in script.walk_revisions("base", head)][::-1]
    assert chain[0] == "c0_baseline"
    await asyncio.to_thread(command.upgrade, migrations, "c0_baseline")
    assert await _scalar(SCRATCH, "SELECT version_num FROM alembic_version") == (
        "c0_baseline"
    )
    for revision in chain[1:]:
        await asyncio.to_thread(command.upgrade, migrations, revision)
        assert await _scalar(SCRATCH, "SELECT version_num FROM alembic_version") == (
            revision
        )
    assert chain[-1] == head
    application = create_app(
        load_settings(database_url=url_of(SCRATCH)),
        static_dir=None,
    )
    async with running(application) as client:
        state = await client.get("/api/v1/auth/setup-state")
    assert state.status_code == 200

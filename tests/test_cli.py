"""python -m app: the commands and the ROLE default."""

import asyncio
import base64
import logging
from datetime import UTC, datetime

import pytest
import uvicorn
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.__main__ as cli
from app.access import SYSTEM, AllowAllPolicy
from app.db.engine import make_engine
from app.db.models import Channel, Inbox
from app.repos.inboxes import InboxRepository
from app.repos.notifications import ChannelRepository
from app.security.crypto import SecretBox
from app.seed.demo import RefreshReport, ResetReport
from app.settings import Settings, load_settings
from helpers import DATABASE_URL, TABLES, TEST_FERNET_KEY

pytestmark = pytest.mark.usefixtures("quiet_cli")


async def current_revision() -> str:
    engine = make_engine(load_settings().database_url.get_secret_value())
    query = text("SELECT version_num FROM alembic_version")
    try:
        async with engine.connect() as connection:
            return str((await connection.execute(query)).scalar_one())
    finally:
        await engine.dispose()


def test_invalid_settings_exit_with_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SECRET_KEY")
    assert cli.main(["web"]) == 2
    assert "SECRET_KEY" in capsys.readouterr().err


def test_unknown_command_is_refused() -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["deploy"])
    assert caught.value.code == 2


def test_migrate_upgrades_the_database_to_head() -> None:
    scripts = ScriptDirectory.from_config(cli.alembic_config(load_settings()))
    assert cli.main(["migrate"]) == 0
    head = scripts.get_current_head()
    assert asyncio.run(current_revision()) == head == "c12_seed_channels"
    # A second run finds nothing to do.
    assert cli.main(["migrate"]) == 0


def test_seed_without_dev_seed_does_nothing(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app"):
        assert cli.main(["seed"]) == 0
    assert "nothing to seed" in caplog.text


@pytest.mark.parametrize(("argv", "role"), [(["worker"], "all"), ([], "worker")])
def test_worker_runs_the_worker_loop(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], role: str
) -> None:
    monkeypatch.setenv("ROLE", role)
    calls: list[asyncio.Event] = []

    async def fake_run_worker(settings: Settings, stop: asyncio.Event) -> None:
        calls.append(stop)

    monkeypatch.setattr(cli, "run_worker", fake_run_worker)
    assert cli.main(argv) == 0
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("argv", "role", "with_worker"),
    [
        (["web"], "all", False),
        (["all"], "web", True),
        ([], "all", True),
        ([], "web", False),
    ],
)
def test_web_and_all_migrate_before_serving(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], role: str, with_worker: bool
) -> None:
    monkeypatch.setenv("ROLE", role)
    events: list[object] = []

    def fake_migrate(settings: Settings) -> None:
        events.append("migrate")

    def fake_seed(settings: Settings) -> None:
        events.append("seed")

    async def fake_serve(settings: Settings, with_worker: bool) -> None:
        events.append(("serve", with_worker))

    monkeypatch.setattr(cli, "migrate", fake_migrate)
    monkeypatch.setattr(cli, "seed", fake_seed)
    monkeypatch.setattr(cli, "serve", fake_serve)
    assert cli.main(argv) == 0
    # The seed accounts exist before the HTTP port opens (first-run takeover).
    assert events == ["migrate", "seed", ("serve", with_worker)]


async def test_serve_starts_and_stops_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ports: list[int] = []

    async def fake_serve(self: uvicorn.Server, sockets: object = None) -> None:
        ports.append(self.config.port)

    monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
    settings = load_settings(port=18080)
    await cli.serve(settings, with_worker=True)
    await cli.serve(settings, with_worker=False)
    assert ports == [18080, 18080]


OLD_SECRET = "relay-password-cli-test"
NEW_KEY = base64.urlsafe_b64encode(b"\x05" * 32).decode()
CLI_NOW = datetime(2027, 1, 4, 9, tzinfo=UTC)


async def _empty_database() -> None:
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
            await connection.execute(
                text("UPDATE settings SET external_heartbeat_url_enc = NULL")
            )
    finally:
        await engine.dispose()


async def _add_inbox_and_channel(password_enc: str) -> None:
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    policy = AllowAllPolicy()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            await InboxRepository(db, policy).create(
                SYSTEM,
                kind="imap",
                label="Vendor mailbox",
                now=CLI_NOW,
                imap_host="imap.example.com",
                imap_password_enc=password_enc,
            )
            await ChannelRepository(db, policy).create(
                SYSTEM, kind="email", label="Ops mail", now=CLI_NOW, config={}
            )
            await db.commit()
    finally:
        await engine.dispose()


async def _stored() -> tuple[str | None, str | None]:
    """The stored inbox password and channel secret, as ciphertext."""
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine)() as db:
            inbox = (await db.scalars(select(Inbox))).one()
            channel = (await db.scalars(select(Channel))).one()
            return inbox.imap_password_enc, channel.secret_enc
    finally:
        await engine.dispose()


@pytest.fixture
def rotation_rows(migrated: None) -> str:
    """An empty database with one IMAP inbox whose password the test key
    encrypted, and one channel without a secret; the ciphertext."""
    password_enc = SecretBox(TEST_FERNET_KEY).encrypt(OLD_SECRET)
    asyncio.run(_empty_database())
    asyncio.run(_add_inbox_and_channel(password_enc))
    return password_enc


def _assert_nothing_secret(text_: str) -> None:
    for value in (OLD_SECRET, NEW_KEY, TEST_FERNET_KEY):
        assert value not in text_


def test_rotate_fernet_re_encrypts_and_prints_only_counts(
    rotation_rows: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The real command moves the stored secrets to the new key and says
    only how many; no key or secret value reaches stdout, stderr or a log
    line."""
    monkeypatch.setenv("FERNET_KEY", f"{NEW_KEY},{TEST_FERNET_KEY}")
    with caplog.at_level(logging.DEBUG):
        assert cli.main(["rotate-fernet"]) == 0
    captured = capsys.readouterr()
    assert "rotated 1 stored credential(s)" in captured.out
    for text_ in (captured.out, captured.err, caplog.text):
        _assert_nothing_secret(text_)
    password_enc, secret_enc = asyncio.run(_stored())
    assert password_enc is not None and password_enc != rotation_rows
    assert SecretBox(NEW_KEY).decrypt(password_enc) == OLD_SECRET
    assert secret_enc is None


def test_rotate_fernet_refuses_without_the_old_key(
    rotation_rows: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A row the new key cannot read refuses the whole command: exit 2, a
    readable message, nothing secret in any output, and the rows unchanged."""
    monkeypatch.setenv("FERNET_KEY", NEW_KEY)
    with caplog.at_level(logging.DEBUG):
        assert cli.main(["rotate-fernet"]) == 2
    captured = capsys.readouterr()
    assert "cannot be decrypted" in captured.err
    for text_ in (captured.out, captured.err, caplog.text):
        _assert_nothing_secret(text_)
    assert asyncio.run(_stored()) == (rotation_rows, None)


def test_seed_demo_reports_what_it_removed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """seed demo says how many clients, messages and results went (the
    results count includes those whose mail the purge took), on stdout and
    in the log."""

    async def reset(settings: Settings) -> ResetReport:
        return ResetReport(clients=20, messages=7, results=1, channels=3)

    monkeypatch.setenv("DEV_DEMO_DATA", "1")
    monkeypatch.setattr(cli, "reseed_demo", reset)
    with caplog.at_level(logging.INFO, logger="app"):
        assert cli.main(["seed", "demo"]) == 0
    out = capsys.readouterr().out
    removed = (
        "removed 20 demo clients, 7 demo messages, 1 results and 3 notification "
        "channels"
    )
    assert removed in out
    assert removed in caplog.text


def test_seed_demo_refresh_reports_what_it_added(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """seed demo --refresh delivers the demo runs since the newest one and
    says how many, on stdout and in the log; nothing is removed."""
    called: list[str] = []

    async def refresh(settings: Settings) -> RefreshReport:
        called.append("refresh")
        return RefreshReport(mails=41, pings=6)

    async def reset(settings: Settings) -> ResetReport:
        raise AssertionError("--refresh must not remove anything")

    monkeypatch.setenv("DEV_DEMO_DATA", "1")
    monkeypatch.setattr(cli, "refresh_demo_now", refresh)
    monkeypatch.setattr(cli, "reseed_demo", reset)
    with caplog.at_level(logging.INFO, logger="app"):
        assert cli.main(["seed", "demo", "--refresh"]) == 0
    assert called == ["refresh"]
    assert "added 41 demo mails and 6 pings" in capsys.readouterr().out
    assert "seed demo --refresh: added 41 mails and 6 pings" in caplog.text


def test_seed_demo_refresh_needs_dev_demo_data_and_the_demo_target(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["seed", "demo", "--refresh"]) == 2
    assert "needs DEV_DEMO_DATA=1" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stopped:
        cli.main(["seed", "--refresh"])
    assert stopped.value.code == 2
    assert "--refresh goes with seed demo" in capsys.readouterr().err

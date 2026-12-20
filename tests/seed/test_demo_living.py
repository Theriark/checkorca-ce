"""The demo data stays alive (phase A-1): the worker's refresh delivers last
night's runs, the seeded notification channels take their targets from the
settings, and every mail carries a Message-ID in its sender's style."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

import app.seed.demo as demo_module
from app.access import SYSTEM
from app.db.locks import DEMO_REFRESH_LOCK, USER_BOOTSTRAP_LOCK, WORKER_LOCK
from app.db.models import (
    AppSettings,
    AppUser,
    Channel,
    ChannelRule,
    Job,
    JobResult,
    RawMessage,
)
from app.evaluator.tick import evaluate_jobs
from app.main import create_app
from app.repos.messages import RawMessageRepository
from app.repos.notifications import ChannelRepository
from app.seed.demo import (
    CHANNELS,
    MESSAGE_HOSTS,
    PAUSED,
    DemoSeedHook,
    channel_targets_missing,
    demo_plan,
    ensure_demo_channels,
    job_events,
    live_runs,
    message_id,
    refresh_demo,
    reset_demo,
    unmatched_events,
)
from app.settings import load_settings
from app.worker.loop import WorkerContext, build_context
from app.worker.parse import parse_messages
from helpers import ADMIN_EMAIL, ADMIN_PASSWORD, FakeClock, giveaways, running, sign_in

RELAY = "relay.example.org"
SLACK = "http://alerts.example.org:8080/capture/slack/k-ops"
WEBHOOK = "http://alerts.example.org:8080/capture/hook/k-tickets"
NOW = datetime(2027, 1, 20, 9, 30, tzinfo=UTC)


@pytest.fixture
def reachable(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every channel host resolves (the hosts asked are kept)."""
    asked: list[str] = []

    async def resolves(host: str) -> bool:
        asked.append(host)
        return True

    monkeypatch.setattr(demo_module, "resolves", resolves)
    return asked


@pytest.fixture
async def demo(
    db_engine: AsyncEngine, clock: FakeClock, reachable: list[str]
) -> AsyncIterator[WorkerContext]:
    """A worker context with DEV_DEMO_DATA=1, the channel targets set and
    resolving."""
    settings = load_settings(
        dev_demo_data=True,
        dev_demo_relay_host=RELAY,
        dev_demo_relay_port=1025,
        dev_demo_slack_url=SLACK,
        dev_demo_webhook_url=WEBHOOK,
    )
    built = build_context(settings, clock)
    yield built
    await built.engine.dispose()


def test_message_ids_read_like_their_senders() -> None:
    """L4: no Message-ID reads as generated; each is in its sender's style,
    on its sender's host, and the same run always gets the same one."""
    shapes = {
        "veeam-br": r"<[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}@",
        "nable-cove": r"<[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}@",
        "synology-abb": r"<\d{14}\.[0-9A-F]{8}@",
        "synology-hyperbackup": r"<\d{14}\.[0-9A-F]{8}@",
        "acronis-cp-cloud": r"<0100[0-9a-f]{12}-[0-9a-f]{8}-[0-9a-f]{4}-000000@",
        "msp360": r"<[0-9a-f]{20}\.\d{10}@",
        "acronis-cp-legacy": r"<[0-9A-F]{32}@",
        "generic-keywords": r"<\d{14}\.[0-9A-F]{12}@",
    }
    assert set(shapes) == set(MESSAGE_HOSTS)
    for source, pattern in shapes.items():
        found = message_id(source, "job-7", NOW)
        assert re.fullmatch(pattern + re.escape(MESSAGE_HOSTS[source]) + ">", found)
        assert found == message_id(source, "job-7", NOW)
        assert found != message_id(source, "job-7", NOW + timedelta(days=1))
        assert found != message_id(source, "job-8", NOW)
    start = NOW - timedelta(days=14)
    ids = [
        line
        for job in demo_plan()
        for event in job_events(job, start, NOW)
        if event.raw is not None
        for line in event.raw.decode().splitlines()
        if line.startswith("Message-ID:")
    ]
    ids += [
        line
        for event in unmatched_events(NOW)
        for line in (event.raw or b"").decode().splitlines()
        if line.startswith("Message-ID:")
    ]
    assert len(ids) > 300 and len(set(ids)) == len(ids)
    for line in ids:
        assert giveaways("Message-ID", line) == []
        assert "<run-" not in line and "<tape-" not in line


def test_live_runs_are_the_same_from_any_window_and_mostly_verified() -> None:
    """A run of the living night depends only on the job and its moment, so
    two refreshes that see it agree; over a week most runs are verified, a
    few fail or warn, the silent jobs stay silent."""
    outcomes: list[Any] = []
    for job in demo_plan():
        wide = live_runs(job, NOW - timedelta(days=7), NOW)
        narrow = live_runs(job, NOW - timedelta(days=2), NOW)
        assert narrow == [run for run in wide if run[0] >= NOW - timedelta(days=2)]
        outcomes += [outcome for *_, outcome in wide]
        if job.profile in ("never", "stopped"):
            assert {outcome for *_, outcome in wide} == {None}
    share = outcomes.count("success") / len(outcomes)
    assert 0.7 < share < 0.95, share
    assert {"failed", "warning", None} <= set(outcomes)


def test_the_refresh_lock_is_its_own() -> None:
    assert len({DEMO_REFRESH_LOCK, USER_BOOTSTRAP_LOCK, WORKER_LOCK}) == 3


async def test_the_seeded_channels_use_the_settings_and_go_with_the_reset(
    demo: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    admin: AppUser,
) -> None:
    """M4: the three channels target the DEV_DEMO_* hosts, show only those
    neutral names and carry the hidden marker; seed demo removes them (not a
    channel a person made) and the worker creates them again."""
    await DemoSeedHook()(demo, clock.now())
    async with demo.sessionmaker() as db:
        rows = (await db.scalars(select(Channel).order_by(Channel.label))).all()
        assert [(row.label, row.kind, row.seed_data) for row in rows] == sorted(
            (label, kind, True) for label, kind, _ in CHANNELS
        )
        by_kind = {row.kind: row for row in rows}
        assert by_kind["email"].config["host"] == RELAY
        assert by_kind["email"].config["port"] == 1025
        assert by_kind["email"].config["starttls"] is False
        assert by_kind["email"].secret_enc is None
        for kind, url in (("slack", SLACK), ("webhook", WEBHOOK)):
            assert by_kind[kind].config == {
                "url_set": True,
                "url_host": "alerts.example.org",
            }
            stored = by_kind[kind].secret_enc
            assert stored is not None and demo.secret_box.decrypt(stored) == url
        rules = (await db.scalars(select(ChannelRule))).all()
        events = {rule.channel_id: tuple(rule.events) for rule in rules}
        assert {rule.scope for rule in rules} == {"all"}
        assert {(row.label, events[row.id]) for row in rows} == {
            (label, tuple(wanted)) for label, _, wanted in CHANNELS
        }
        person = await ChannelRepository(db, demo.policy).create(
            SYSTEM, kind="email", label="Escalation mail", now=clock.now(), config={}
        )
        await db.commit()

    app = create_app(load_settings(), static_dir=None, clock=clock)
    async with running(app) as client:
        await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        listed = (await client.get("/api/v1/channels")).json()["items"]
    assert all("seed_data" not in item for item in listed)
    assert giveaways("channels", listed) == []
    assert "mock" not in str(listed).lower()

    reset = await reset_demo(
        demo.sessionmaker,
        demo.policy,
        demo.secret_box,
        demo.settings.base_url,
        clock.now(),
    )
    assert reset.channels == 3
    async with demo.sessionmaker() as db:
        left = (await db.scalars(select(Channel))).all()
        assert [row.id for row in left] == [person.id]
        assert (await db.scalars(select(ChannelRule))).all() == []
    await DemoSeedHook()(demo, clock.now())
    async with demo.sessionmaker() as db:
        labels = sorted((await db.scalars(select(Channel.label))).all())
    assert labels == sorted(["Escalation mail", *(label for label, *_ in CHANNELS)])


async def drain(context: WorkerContext, now: datetime) -> None:
    """Parse every pending mail, then evaluate, as the worker's tick does."""
    for _ in range(20):
        await parse_messages(context, now)
        async with context.sessionmaker() as db:
            left = await RawMessageRepository(db, context.policy).pending_count(SYSTEM)
        if not left:
            break
    await evaluate_jobs(context, now)


async def delivered_after(engine: AsyncEngine, moment: datetime) -> list[JobResult]:
    async with async_sessionmaker(engine)() as db:
        query = select(JobResult).where(JobResult.received_at > moment)
        return list((await db.scalars(query)).all())


async def test_the_night_stays_alive(
    demo: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    admin: AppUser,
) -> None:
    """M1: a day after the seed, the worker's refresh has delivered last
    night: the morning check is mostly verified; a second refresh adds
    nothing; paused jobs get nothing; after a long stop nothing older than
    14 days is added; every result keeps the hidden marker."""
    hook = DemoSeedHook()
    await hook(demo, clock.now())
    seeded_at = clock.now()
    for _ in range(24):
        clock.advance(hours=1)
        await hook(demo, clock.now())
        await drain(demo, clock.now())
    again = await refresh_demo(demo, clock.now())
    assert (again.mails, again.pings, again.reason) == (0, 0, "")

    fresh = await delivered_after(db_engine, seeded_at)
    assert len(fresh) > 40
    assert all(row.seed_data for row in fresh)
    assert max(row.received_at for row in fresh) <= clock.now()
    async with async_sessionmaker(db_engine)() as db:
        paused = select(Job.id).where(Job.enabled.is_(False))
        paused_ids = set((await db.scalars(paused)).all())
        assert len(paused_ids) == len(PAUSED)
        pending = select(func.count()).select_from(RawMessage)
        pending = pending.where(RawMessage.parse_state == "pending")
        assert (await db.execute(pending)).scalar_one() == 0
    assert not {row.job_id for row in fresh} & paused_ids

    app = create_app(load_settings(), static_dir=None, clock=clock)
    async with running(app) as client:
        await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        today = (await client.get("/api/v1/dashboard/today")).json()
        preview = (await client.get("/api/v1/digest/preview")).json()
    coverage = today["coverage"]
    assert coverage["ratio"] is not None and coverage["ratio"] > 0.6, coverage
    stats = {name: item["value"] for name, item in today["stats"].items()}
    assert stats["verified"] > stats["silent"] > 0, stats
    assert "verified" in preview["subject"]

    # After a month without the worker, the night starts 14 days back.
    clock.advance(days=30)
    stopped_at = clock.now()
    caught_up = await refresh_demo(demo, stopped_at)
    assert caught_up.mails > 0
    late = await delivered_after(db_engine, seeded_at + timedelta(days=1, hours=1))
    async with async_sessionmaker(db_engine)() as db:
        mail = select(func.min(RawMessage.received_at)).where(
            RawMessage.received_at > seeded_at + timedelta(days=1, hours=1)
        )
        first = (await db.execute(mail)).scalar_one()
    assert first is not None and first >= stopped_at - timedelta(days=14)
    assert all(row.received_at >= stopped_at - timedelta(days=14) for row in late)


async def test_a_refresh_before_the_seed_adds_nothing(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    report = await refresh_demo(demo, clock.now())
    assert (report.mails, report.pings, report.reason) == (0, 0, "not seeded")
    async with async_sessionmaker(db_engine)() as db:
        assert (
            await db.execute(select(func.count()).select_from(RawMessage))
        ).scalar_one() == 0


@pytest.mark.parametrize(
    ("changes", "answer", "reason"),
    [
        ({}, True, "DEV_DEMO_SLACK_URL and DEV_DEMO_WEBHOOK_URL are not both set"),
        ({"dev_demo_slack_url": SLACK}, True, "not both set"),
        (
            {"dev_demo_slack_url": SLACK, "dev_demo_webhook_url": "hooks"},
            True,
            "has no host",
        ),
        (
            {"dev_demo_slack_url": SLACK, "dev_demo_webhook_url": WEBHOOK},
            False,
            "the channel host smtp.example.net does not resolve",
        ),
        ({"dev_demo_slack_url": SLACK, "dev_demo_webhook_url": WEBHOOK}, True, ""),
    ],
    ids=["unset", "one-url", "no-host", "default-relay-unresolved", "ready"],
)
async def test_the_channels_wait_for_their_targets(
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, str],
    answer: bool,
    reason: str,
) -> None:
    asked: list[str] = []

    async def resolves(host: str) -> bool:
        asked.append(host)
        return answer

    monkeypatch.setattr(demo_module, "resolves", resolves)
    missing = await channel_targets_missing(load_settings(**changes))
    assert reason in missing if reason else missing == ""
    if missing == "":
        assert asked == ["smtp.example.net", "alerts.example.org"]


async def test_resolves_answers_for_a_name_that_does_not_exist() -> None:
    """The real lookup: a name under .invalid never resolves (RFC 6761)."""
    assert await demo_module.resolves("hooks.checkorca.invalid") is False


async def test_without_targets_the_seed_goes_on_without_channels(
    db_engine: AsyncEngine,
    clock: FakeClock,
    reachable: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The fail-safe: with the URLs unset the seed and the living night run
    without channels or rules, one warning says why (not again on the next
    tick), and once the URLs are set the next refresh makes the channels."""
    context = build_context(load_settings(dev_demo_data=True), clock)
    hook = DemoSeedHook()
    try:
        with caplog.at_level(logging.WARNING, logger="app.seed.demo"):
            await hook(context, clock.now())
            clock.advance(hours=1)
            await hook(context, clock.now())
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert warnings == [
            "demo seed: no notification channels yet: DEV_DEMO_SLACK_URL and "
            "DEV_DEMO_WEBHOOK_URL are not both set; the demo data goes on "
            "without them"
        ]
        async with context.sessionmaker() as db:
            assert (await db.scalars(select(Channel))).all() == []
            assert (await db.scalars(select(ChannelRule))).all() == []
            seeded = (await db.scalars(select(AppSettings.demo_seeded))).one()
        assert seeded is True
        assert reachable == []
    finally:
        await context.engine.dispose()

    ready = build_context(
        load_settings(
            dev_demo_data=True, dev_demo_slack_url=SLACK, dev_demo_webhook_url=WEBHOOK
        ),
        clock,
    )
    try:
        clock.advance(hours=1)
        report = await refresh_demo(ready, clock.now())
        assert report.channels == ""
        async with ready.sessionmaker() as db:
            labels = sorted((await db.scalars(select(Channel.label))).all())
        assert labels == sorted(label for label, *_ in CHANNELS)
        again = await refresh_demo(ready, clock.now())
        assert again.channels == ""
        async with ready.sessionmaker() as db:
            assert len((await db.scalars(select(Channel))).all()) == 3
    finally:
        await ready.engine.dispose()


async def test_a_refresh_after_an_older_seed_delivers_no_run_twice(
    demo: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F-1: on a database seeded before the vendor-style Message-IDs, a
    refresh must not deliver a run its job already has a result of, even
    though the new Message-ID cannot match the stored one."""
    await DemoSeedHook()(demo, clock.now())
    async with demo.sessionmaker() as db:
        mails = (await db.scalars(select(RawMessage))).all()
        assert len(mails) > 300
        for number, mail in enumerate(mails):
            mail.message_id = f"<run-{number:04d}-202701040300@mail.example.net>"
        await db.commit()
        before = len((await db.scalars(select(JobResult))).all())
    # Look back two days instead of one hour: every run in that span was
    # delivered by the older seed and must be found by its job and time.
    monkeypatch.setattr(demo_module, "REFRESH_OVERLAP", timedelta(days=2))
    clock.advance(minutes=1)
    report = await refresh_demo(demo, clock.now())
    await drain(demo, clock.now())
    assert report.mails == 0
    async with demo.sessionmaker() as db:
        rows = (await db.scalars(select(JobResult))).all()
    assert len(rows) - before == report.pings
    # No run has two results: per job, results lie a run apart at least.
    by_job: dict[Any, list[datetime]] = {}
    for row in rows:
        if row.job_id is not None:
            by_job.setdefault(row.job_id, []).append(row.started_at or row.received_at)
    for times in by_job.values():
        times.sort()
        gaps = [
            later - earlier for earlier, later in zip(times, times[1:], strict=False)
        ]
        assert all(gap > timedelta(minutes=30) for gap in gaps), gaps


async def test_two_callers_at_once_make_one_set_of_channels(
    demo: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N-1: both callers find no channel and resolve slowly at the same
    time; DEMO_REFRESH_LOCK and the second check let only one create."""

    async def slow(host: str) -> bool:
        await asyncio.sleep(0.5)
        return True

    monkeypatch.setattr(demo_module, "resolves", slow)
    first, second = await asyncio.gather(
        ensure_demo_channels(demo, clock.now()),
        ensure_demo_channels(demo, clock.now()),
    )
    assert (first, second) == ("", "")
    async with demo.sessionmaker() as db:
        assert len((await db.scalars(select(Channel))).all()) == 3
        assert len((await db.scalars(select(ChannelRule))).all()) == 3

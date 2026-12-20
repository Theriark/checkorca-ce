"""The demo data (phase C8-B, app/seed/demo.py): the plan, the mail
templates against the real packs, the host rule, the full seed through the
pipeline on PostgreSQL, and that a second run adds nothing.

Every client, job and address is synthetic (legal R-11).
"""

import dataclasses
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, get_args

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.__main__ import main
from app.access import SYSTEM
from app.db.models import (
    AppSettings,
    AppUser,
    AuditEvent,
    Client,
    Flip,
    Inbox,
    Job,
    JobResult,
    JobStateRecord,
    Notification,
    Occurrence,
    RawMessage,
    name_key,
)
from app.ext.events import Event
from app.ingest.mime import message_text
from app.ingest.results import ParsedResult
from app.ingest.store import raw_bytes, record_result, store_raw
from app.main import create_app
from app.matcher import tokens
from app.notify.dispatcher import dispatch_notifications
from app.parsers.engine import Parsed, mail_from_raw, parse
from app.parsers.loader import builtin_packs
from app.repos.inboxes import InboxRepository
from app.repos.notifications import ChannelRepository, ChannelRuleRepository
from app.schedule import parse_spec
from app.seed.accounts import SeedError
from app.seed.demo import (
    CLIENTS,
    INBOX_LABEL,
    SOURCES,
    ZONE,
    DemoSeedHook,
    demo_plan,
    demo_runs,
    job_events,
    reset_demo,
    seed_demo,
    unmatched_events,
)
from app.seed.demo_mail import NAMES_CLIENT, TEMPLATES, Outcome, Run, render_mail
from app.settings import load_settings
from app.worker.loop import WorkerContext, build_context
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    FakeClock,
    giveaways,
    running,
    sign_in,
)

COUNTED = (Client, Job, RawMessage, JobResult, Occurrence, Flip, AuditEvent)


class Recorder:
    """An event subscriber that keeps what it receives."""

    name = "recorder"

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def handle(self, event: Event) -> None:
        self.events.append(event)


@pytest.fixture
async def demo(
    db_engine: AsyncEngine, clock: FakeClock
) -> AsyncIterator[WorkerContext]:
    """A worker context with DEV_DEMO_DATA=1 on localhost."""
    built = build_context(load_settings(dev_demo_data=True), clock)
    yield built
    await built.engine.dispose()


async def counts(engine: AsyncEngine) -> dict[str, int]:
    found = {}
    async with engine.connect() as connection:
        for table in COUNTED:
            result = await connection.execute(select(func.count()).select_from(table))
            found[table.__tablename__] = int(result.scalar_one())
    return found


def test_the_plan_has_20_clients_and_60_jobs_of_every_source() -> None:
    plan = demo_plan()
    assert len(CLIENTS) == 20 and len({name for name, _ in CLIENTS}) == 20
    assert len(plan) == 60
    assert {job.source for job in plan} == set(SOURCES)
    assert set(SOURCES) - {"ping"} == set(TEMPLATES)
    per_client = {(name_key(job.client), name_key(job.name)) for job in plan}
    assert len(per_client) == 60
    # A vendor whose mail does not name the client needs a unique job name.
    unnamed = [job.name for job in plan if job.source not in NAMES_CLIENT | {"ping"}]
    assert len(set(unnamed)) == len(unnamed)
    created = datetime(2027, 1, 1, tzinfo=UTC)
    for job in plan:
        parse_spec(job.schedule_kind, job.schedule_expr, ZONE, created)
    profiles = {job.profile for job in plan}
    assert profiles == {
        "healthy",
        "flaky",
        "failing",
        "warning",
        "stopped",
        "never",
        "overdue",
    }
    overdue = [job for job in plan if job.profile == "overdue"]
    assert [job.source for job in overdue] == ["ping"]


@pytest.mark.parametrize("pack_id", sorted(TEMPLATES))
@pytest.mark.parametrize("outcome", get_args(Outcome))
def test_every_template_is_claimed_by_its_own_pack(
    pack_id: str, outcome: Outcome
) -> None:
    started = datetime(2027, 1, 4, 22, 1, 5, tzinfo=UTC)
    run = Run(
        job="Quillfern VM backup",
        client="Quillfern Dental Studio",
        outcome=outcome,
        started=started,
        finished=started + timedelta(minutes=37, seconds=12),
        message_id="<demo-test@seed.example.com>",
    )
    parsed = parse(builtin_packs(), mail_from_raw(render_mail(pack_id, run)))
    assert isinstance(parsed, Parsed), parsed
    assert parsed.pack_id == pack_id
    (result,) = parsed.results
    assert result.status == outcome
    assert tokens(result.job_name) == tokens(run.job)
    if pack_id in NAMES_CLIENT:
        assert tokens(result.client_hint) == tokens(run.client)
    assert result.started_at == run.started
    assert result.finished_at in (None, run.finished)


async def test_a_production_like_host_is_refused(
    db_engine: AsyncEngine,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    quiet_cli: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = load_settings(
        dev_demo_data=True, base_url="https://checkorca.example.com"
    )
    context = build_context(settings, clock)
    try:
        with pytest.raises(SeedError, match="DEV_DEMO_DATA=1 is refused"):
            await seed_demo(context, clock.now())
        # The hook logs the refusal; the worker goes on.
        await DemoSeedHook()(context, clock.now())
        assert "demo seed refused" in caplog.text
    finally:
        await context.engine.dispose()
    assert (await counts(db_engine))["client"] == 0
    monkeypatch.setenv("DEV_DEMO_DATA", "1")
    monkeypatch.setenv("BASE_URL", "https://checkorca.example.com")
    assert main(["seed"]) == 2


async def test_the_hook_waits_for_the_setting(
    db_engine: AsyncEngine, clock: FakeClock
) -> None:
    context = build_context(load_settings(), clock)
    try:
        await DemoSeedHook()(context, clock.now())
    finally:
        await context.engine.dispose()
    assert (await counts(db_engine))["client"] == 0


async def test_demo_clients_left_by_an_interrupted_seed_are_not_doubled(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    name = CLIENTS[0][0]
    async with async_sessionmaker(db_engine)() as db:
        db.add(Client(name=name, name_key=name_key(name), created_at=clock.now()))
        await db.commit()
    report = await seed_demo(demo, clock.now())
    assert (report.seeded, report.reason) == (False, "demo clients exist already")
    assert (await counts(db_engine))["job"] == 0
    # The history of that seed is incomplete: it is not marked as seeded.
    async with async_sessionmaker(db_engine)() as db:
        assert (await db.scalars(select(AppSettings.demo_seeded))).one() is False


async def test_the_demo_seed_goes_through_the_pipeline_once(
    demo: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    admin: AppUser,
) -> None:
    hook = DemoSeedHook()
    recorder = Recorder()
    await hook(dataclasses.replace(demo, subscribers=(recorder,)), clock.now())
    assert hook.logged == ""
    seeded = await counts(db_engine)
    assert seeded["client"] == 20 and seeded["job"] == 60
    assert seeded["raw_message"] > 300 and seeded["flip"] > 0
    # Made-up flips never reach a subscriber (phase C9 notifies through them).
    assert recorder.events == []
    async with async_sessionmaker(db_engine)() as db:
        notes = set((await db.scalars(select(Client.notes))).all())
        assert notes == {""}
        marked = set((await db.scalars(select(Client.seed_data))).all())
        assert marked == {True}
        assert (await db.scalars(select(AppSettings.demo_seeded))).one() is True
        states = dict(
            (
                await db.execute(
                    select(RawMessage.parse_state, func.count()).group_by(
                        RawMessage.parse_state
                    )
                )
            ).all()
        )
        assert states == {"parsed": seeded["raw_message"]}
        waiting = select(func.count()).select_from(JobResult)
        waiting = waiting.where(JobResult.job_id.is_(None))
        assert (await db.execute(waiting)).scalar_one() == 3
        # Every result the seed made carries its hidden marker.
        unmarked = select(func.count()).select_from(JobResult)
        unmarked = unmarked.where(JobResult.seed_data.is_(False))
        assert (await db.execute(unmarked)).scalar_one() == 0
        bound = (
            select(Job.parser_pack_id, func.count())
            .join(JobResult, JobResult.job_id == Job.id)
            .group_by(Job.parser_pack_id)
        )
        packs = dict((await db.execute(bound)).all())
        assert set(packs) == set(TEMPLATES) | {None}
        paused = select(func.count()).select_from(Job).where(Job.enabled.is_(False))
        assert (await db.execute(paused)).scalar_one() == 2

    # A second run adds nothing.
    again = await seed_demo(demo, clock.now())
    assert (again.seeded, again.reason) == (False, "already seeded")
    assert await counts(db_engine) == seeded

    application = create_app(load_settings(), static_dir=None, clock=clock)
    async with running(application) as client:
        csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        await check_the_dashboard(client)
        # Deleting a demo client leaves nothing of it behind.
        made = (await client.get("/api/v1/clients", params={"q": "Quillfern"})).json()
        (quillfern,) = made["items"]
        deleted = await client.delete(
            f"/api/v1/clients/{quillfern['id']}",
            params={"confirm_name": quillfern["name"]},
            headers={CSRF_HEADER: csrf},
        )
        assert deleted.status_code == 204
    gone = uuid.UUID(quillfern["id"])
    async with async_sessionmaker(db_engine)() as db:
        left = select(func.count()).select_from(RawMessage)
        left = left.where(RawMessage.client_id == gone)
        assert (await db.execute(left)).scalar_one() == 0
        jobs = select(func.count()).select_from(Job).where(Job.client_id == gone)
        assert (await db.execute(jobs)).scalar_one() == 0


async def check_the_dashboard(client: httpx.AsyncClient) -> None:
    """The Morning check with the demo data: numbers, attention, ribbon,
    exports and digest, and dashboard/today well under 500 ms."""
    assert (await client.get("/api/v1/dashboard/today")).status_code == 200
    started = time.perf_counter()
    response = await client.get("/api/v1/dashboard/today")
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    assert elapsed < 0.5, elapsed
    today: dict[str, Any] = response.json()
    assert "demo_seeded" not in today
    assert today["stats"]["paused"]["value"] == 2
    assert today["stats"]["unmatched"]["value"] == 3
    states = {item["state"] for item in today["attention"]}
    assert {"missed", "failed", "warning", "overdue"} <= states
    assert today["coverage"]["expected"] > 0
    ribbon = (await client.get("/api/v1/dashboard/ribbon")).json()
    hollow = [
        run
        for lane in ribbon["clients"]
        for job in lane["jobs"]
        for run in job["occurrences"]
        if run["state"] in ("overdue", "missed")
    ]
    assert hollow
    trend = (await client.get("/api/v1/dashboard/trend")).json()["items"]
    assert sum(day["verified"] for day in trend) > 100
    vendors = (await client.get("/api/v1/dashboard/breakdown")).json()["items"]
    assert len(vendors) == len(TEMPLATES) + 1
    day = await client.get("/api/v1/exports/day.csv")
    assert day.status_code == 200 and day.text.count("\n") > 1
    preview = (await client.get("/api/v1/digest/preview")).json()
    assert "<script" not in preview["html"].lower()


async def test_the_replay_notifies_no_channel(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    """The worker's context carries the NotificationQueue; the replay drops
    it (subscribers=()), so two weeks of made-up flips queue nothing, even
    with a channel listening to every job."""
    assert demo.subscribers, "build_context adds the NotificationQueue"
    async with demo.sessionmaker() as db:
        channel = await ChannelRepository(db, demo.policy).create(
            SYSTEM, kind="email", label="Ops mail", now=clock.now(), config={}
        )
        await ChannelRuleRepository(db, demo.policy).create(
            SYSTEM,
            channel_id=channel.id,
            scope="all",
            scope_id=None,
            events=["failing", "missed", "warning", "recovered"],
            now=clock.now(),
        )
        await db.commit()
    report = await seed_demo(demo, clock.now())
    assert report.seeded
    await dispatch_notifications(demo, clock.now())
    seeded = await counts(db_engine)
    assert seeded["flip"] > 0
    async with async_sessionmaker(db_engine)() as db:
        # No flip of the replay is notified (the digest is not about a flip).
        query = select(func.count()).select_from(Notification)
        query = query.where(Notification.flip_id.is_not(None))
        assert (await db.execute(query)).scalar_one() == 0


SHAPE_NOW = datetime(2027, 1, 20, 9, 30, tzinfo=UTC)


def shape(now: datetime) -> list[tuple[int, timedelta, timedelta, Outcome | None]]:
    """Every demo run seeded at now, as offsets from now and outcomes."""
    start = now - timedelta(days=14)
    return [
        (job.number, due - now, finished - now, outcome)
        for job in demo_plan()
        for due, finished, outcome in demo_runs(job, start, now)
    ]


def test_the_seed_is_deterministic() -> None:
    """D-10: the same moment gives the same mails and pings, byte for byte,
    and every draw comes from DEMO_SEED and the run's place before now:
    a week later (same weekday and time of day, no clock change between)
    the shape is the same, so a seed on any date looks alike."""
    start = SHAPE_NOW - timedelta(days=14)
    first = [e for job in demo_plan() for e in job_events(job, start, SHAPE_NOW)]
    again = [e for job in demo_plan() for e in job_events(job, start, SHAPE_NOW)]
    assert first == again
    assert unmatched_events(SHAPE_NOW) == unmatched_events(SHAPE_NOW)
    assert shape(SHAPE_NOW) == shape(SHAPE_NOW + timedelta(days=7))
    outcomes = [outcome for *_, outcome in shape(SHAPE_NOW)]
    assert {"success", "failed", "warning", None} <= set(outcomes)


def test_the_newest_runs_end_just_before_now() -> None:
    """The data is placed relative to now, never to a fixed date: on any
    date the newest reported run of every daily healthy job finished within
    the last day, so Development looks alive whenever it is seeded."""
    for now in (SHAPE_NOW, datetime(2031, 6, 3, 14, 5, tzinfo=UTC)):
        start = now - timedelta(days=14)
        for job in demo_plan():
            if job.profile != "healthy" or job.schedule_kind != "daily":
                continue
            runs = demo_runs(job, start, now)
            assert runs, job.name
            assert now - timedelta(days=1) < runs[-1][1] <= now, job.name


async def test_seed_demo_removes_only_the_demo_data_and_the_worker_seeds_again(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    """python -m app seed demo removes the demo clients, the demo inbox with
    its mails and clears demo_seeded; a real client and its rows stay. The
    worker's hook then seeds again on its next tick, with the same shape."""
    hook = DemoSeedHook()
    await hook(demo, clock.now())
    seeded = await counts(db_engine)
    async with async_sessionmaker(db_engine)() as db:
        real = Client(name="Real Client Ltd", name_key=name_key("Real Client Ltd"))
        real.created_at = clock.now()
        db.add(real)
        await db.commit()

    reset = await reset_demo(
        demo.sessionmaker,
        demo.policy,
        demo.secret_box,
        demo.settings.base_url,
        clock.now(),
    )
    # No channel targets set here, so the seed made no channel (fail-safe).
    assert reset.clients == 20 and reset.messages == 3 and reset.channels == 0
    left = await counts(db_engine)
    assert (left["client"], left["job"], left["raw_message"]) == (1, 0, 0)
    async with async_sessionmaker(db_engine)() as db:
        assert (await db.scalars(select(AppSettings.demo_seeded))).one() is False
        names = set((await db.scalars(select(Client.name))).all())
        assert names == {"Real Client Ltd"}
        actions = set((await db.scalars(select(AuditEvent.action))).all())
        assert "seed.demo_reset" in actions

    await hook(demo, clock.now())
    again = await counts(db_engine)
    for table in ("job", "raw_message", "job_result", "occurrence"):
        assert again[table] == seeded[table], table
    assert again["client"] == seeded["client"] + 1


def test_seed_demo_needs_dev_demo_data(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without DEV_DEMO_DATA=1 the worker would not seed again: refused,
    exit 2, nothing removed; a production-like host is refused too."""
    monkeypatch.setattr("app.__main__.configure_logging", lambda *args: None)
    assert main(["seed", "demo"]) == 2
    assert "DEV_DEMO_DATA=1" in capsys.readouterr().err
    monkeypatch.setenv("DEV_DEMO_DATA", "1")
    monkeypatch.setenv("BASE_URL", "https://checkorca.example.com")
    assert main(["seed", "demo"]) == 2
    assert "ce-dev-" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["migrate", "demo"])


async def add_inbox_with_mail(
    demo: WorkerContext, *, seed_data: bool, number: int
) -> tuple[uuid.UUID, uuid.UUID]:
    """An smtp inbox labelled as the seed labels its own, marked or not, with
    one stored mail; the ids of the inbox and the mail."""
    now = demo.clock.now()
    async with demo.sessionmaker() as db:
        inbox, _ = await InboxRepository(db, demo.policy).create(
            SYSTEM, kind="smtp", label=INBOX_LABEL, now=now
        )
        inbox.seed_data = seed_data
        stored = await store_raw(
            db,
            demo.policy,
            SYSTEM,
            inbox_id=inbox.id,
            raw=(
                f"From: Tape <tape@example.com>\r\nSubject: [Failed] Tape\r\n"
                f"Date: Mon, 4 Jan 2027 0{number}:00:00 +0000\r\n"
                f"Message-ID: <reset-{number}@example.com>\r\n\r\nFailed\r\n"
            ).encode(),
            received_at=now - timedelta(hours=number),
        )
        await db.commit()
    return inbox.id, stored.id


async def test_seed_demo_keeps_a_real_inbox_with_the_demo_label(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    """Only the inbox the seed marked (seed_data) goes, never one that
    merely has its label; and a demo result bound to a real job meanwhile
    takes that job's last_success_at with it, re-derived from what remains."""
    demo_inbox, demo_mail = await add_inbox_with_mail(demo, seed_data=True, number=1)
    real_inbox, real_mail = await add_inbox_with_mail(demo, seed_data=False, number=2)
    now = clock.now()
    async with demo.sessionmaker() as db:
        client = Client(name="Real Client Ltd", name_key=name_key("Real Client Ltd"))
        client.created_at = now
        db.add(client)
        await db.flush()
        job = Job(
            client_id=client.id,
            name="Tape",
            name_key=name_key("Tape"),
            kind="backup",
            schedule_kind="daily",
            schedule_expr="23:00",
            timezone=ZONE,
            ping_token="t" * 24,
            created_at=now,
            updated_at=now,
        )
        db.add(job)
        await db.flush()
        bound = await record_result(
            db,
            demo.policy,
            SYSTEM,
            ParsedResult(status="success", job_name="Tape"),
            received_at=now,
            job_id=job.id,
            raw_message_id=demo_mail,
        )
        due = now - timedelta(hours=2)
        db.add(
            Occurrence(
                job_id=job.id,
                scheduled_for=due,
                deadline=due + timedelta(hours=8),
                state="verified",
                evaluated_at=now,
                result_id=bound,
            )
        )
        db.add(
            JobStateRecord(
                job_id=job.id,
                state="ok",
                since=now,
                last_success_at=now,
                evaluated_at=now,
                job_updated_at=now,
            )
        )
        await db.commit()

    reset = await reset_demo(
        demo.sessionmaker,
        demo.policy,
        demo.secret_box,
        demo.settings.base_url,
        now,
    )
    assert (reset.clients, reset.messages) == (0, 1)
    async with async_sessionmaker(db_engine)() as db:
        inboxes = set((await db.scalars(select(Inbox.id))).all())
        assert inboxes == {real_inbox}
        mails = set((await db.scalars(select(RawMessage.id))).all())
        assert mails == {real_mail}
        assert demo_inbox not in inboxes and demo_mail not in mails
        state = await db.get(JobStateRecord, job.id)
        assert state is not None and state.last_success_at is None


async def test_the_seeded_data_has_no_test_or_demo_look(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    """Every text a user or admin sees of the seeded data (clients, jobs,
    the inbox, every mail's headers and text, results, state changes and
    occurrence notes) reads like a customer's: no test, QA, crew, dev, demo,
    acceptance, seed, sim, sample or synthetic, and example only as the
    reserved domain."""
    await DemoSeedHook()(demo, clock.now())
    hits: list[str] = []
    async with async_sessionmaker(db_engine)() as db:
        for client in (await db.scalars(select(Client))).all():
            hits += giveaways("client.name", client.name)
            hits += giveaways("client.notes", client.notes)
            hits += giveaways("client.aliases", client.aliases)
        for job in (await db.scalars(select(Job))).all():
            hits += giveaways("job.name", job.name)
            hits += giveaways("job.match_key", job.match_key)
        for inbox in (await db.scalars(select(Inbox))).all():
            hits += giveaways("inbox.label", inbox.label)
        for message in (await db.scalars(select(RawMessage))).all():
            hits += giveaways("message.message_id", message.message_id)
            hits += giveaways("message.headers", message.headers)
            text, _ = message_text(raw_bytes(message.body_zlib))
            hits += giveaways("message.text", text)
        for result in (await db.scalars(select(JobResult))).all():
            for field in ("job_name", "client_hint", "run_id"):
                hits += giveaways(f"result.{field}", getattr(result, field))
            hits += giveaways("result.details", result.details)
        for flip in (await db.scalars(select(Flip))).all():
            hits += giveaways("flip.reason", flip.reason)
        for occurrence in (await db.scalars(select(Occurrence))).all():
            hits += giveaways("occurrence.note", occurrence.note)
    assert hits == []


def test_the_giveaway_check_finds_the_words() -> None:
    assert giveaways("x", "Synthetic demo data for Checkorca-CE")
    assert giveaways("x", {"note": "Seed data"})
    assert giveaways("x", "Example Archive Services")
    assert giveaways("x", ["QA mailbox"])
    assert not giveaways("x", "alerts@example.com <run-01@mail.example.net>")
    assert not giveaways("x", "Quillfern Dental Studio nightly VM backup")


async def test_seed_demo_removes_the_seeds_results_whose_mail_was_purged(
    demo: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    """A result the seed made whose mail the retention purge took (no mail,
    no job, so nothing ties it to the seed but its marker) goes with seed
    demo; a real result in the same state, with the same names, stays."""
    await add_inbox_with_mail(demo, seed_data=True, number=1)
    now = clock.now()
    made: dict[bool, uuid.UUID] = {}
    async with demo.sessionmaker() as db:
        for seeded in (True, False):
            result = await record_result(
                db,
                demo.policy,
                SYSTEM,
                ParsedResult(
                    status="failed",
                    job_name="Tape rotation backup",
                    client_hint="Harrowgate Archive Services",
                ),
                received_at=now - timedelta(days=40),
            )
            row = await db.get(JobResult, result)
            assert row is not None
            row.seed_data = seeded
            made[seeded] = result
        await db.commit()

    reset = await reset_demo(
        demo.sessionmaker, demo.policy, demo.secret_box, demo.settings.base_url, now
    )
    assert reset.results == 1
    async with async_sessionmaker(db_engine)() as db:
        left = set((await db.scalars(select(JobResult.id))).all())
    assert left == {made[False]}

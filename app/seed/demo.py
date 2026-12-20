"""Development demo data (dev-work-plan C8-B item 3).

With DEV_DEMO_DATA=1 on a seed host (BASE_URL host ce-dev-*, ce-stg-* or
localhost, as for the seed accounts) the worker seeds, once: 20 fictional
clients (legal R-11), marked by the hidden client.seed_data, 60 jobs (every CE parser
pack, plus scripts that report through their ping URL) and one SMTP inbox,
then 14 days of their history. settings.demo_seeded is set at the end; a
second run adds nothing. When demo clients exist without demo_seeded (an
earlier seed stopped half way) nothing is added and demo_seeded stays false.
The replay delivers no event to the event subscribers.

The history goes through the real pipeline on an injected clock that walks
the 14 days: each alert mail is checked and stored by accept_message (the
receivers' path), each ping is recorded by record_result (the ping route's
path), then the worker's parse hook and the evaluator run every STEP of
simulated time. So the occurrences, flips, job states and Unmatched results
are the ones the product makes itself. Some jobs never report (silent),
some stopped reporting three days ago, some fail, some warn, one hourly
script is overdue right now, two jobs are paused and three mails wait in
Unmatched.

The seed runs as the first tick hook while the worker holds the worker lock,
so no other evaluator runs meanwhile; the replay evaluates the demo jobs
only and leaves every other job to the next tick. It keeps the heartbeat
fresh while it runs. Times follow the moment it runs, so the data ages from
then on (phase C11-B makes the seed deterministic, D-10).
"""

import asyncio
import dataclasses
import hashlib
import logging
import random
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer

from app.access import SYSTEM, AccessPolicy
from app.db.locks import DEMO_REFRESH_LOCK
from app.db.models import (
    Channel,
    Client,
    Inbox,
    Job,
    JobResult,
    RawMessage,
    name_key,
)
from app.evaluator.tick import Evaluator
from app.ext.audit import AuditRecord, DatabaseAuditSink
from app.ingest.receive import accept_message
from app.ingest.results import ParsedResult
from app.ingest.store import record_result
from app.repos.clients import ClientRepository
from app.repos.heartbeat import HeartbeatRepository
from app.repos.inboxes import InboxRepository
from app.repos.jobs import JobRepository
from app.repos.messages import RawMessageRepository, delete_results
from app.repos.notifications import ChannelRepository, ChannelRuleRepository
from app.repos.settings import SettingsRepository
from app.schedule import occurrences, parse_spec
from app.security.crypto import SecretBox
from app.seed.accounts import SeedError, check_seed_host
from app.seed.demo_mail import NAMES_CLIENT, Outcome, Run, render_mail
from app.settings import Settings
from app.worker.parse import ParseHook

if TYPE_CHECKING:
    from app.worker.loop import WorkerContext

logger = logging.getLogger(__name__)

# The fixed seed of every random draw (D-10): run durations and the outcomes
# of the flaky and healthy jobs. Changing it changes every demo seed.
DEMO_SEED: Final = "checkorca-demo-1"
DAYS: Final = 14
# Simulated time between two runs of the parse hook and the evaluator.
STEP: Final = timedelta(hours=3)
ZONE: Final = "Europe/Lisbon"
INBOX_LABEL: Final = "Backup alerts"
# The host part of each sender's Message-IDs, as the vendor's mail system
# writes it (the reserved example.com names, legal R-11).
MESSAGE_HOSTS: Final = {
    "veeam-br": "vbr-01.example.com",
    "synology-abb": "nas-01.example.com",
    "synology-hyperbackup": "nas-01.example.com",
    "acronis-cp-legacy": "ams.example.com",
    "acronis-cp-cloud": "email.example.com",
    "nable-cove": "reports.example.com",
    "msp360": "mail.example.com",
    "generic-keywords": "backup-01.example.com",
}

# Fictional companies (legal R-11); the short name starts the names of jobs
# whose vendor mail does not name the client.
CLIENTS: Final[tuple[tuple[str, str], ...]] = (
    ("Quillfern Dental Studio", "Quillfern"),
    ("Brackenmoor Law Partners", "Brackenmoor"),
    ("Tidewick Accounting", "Tidewick"),
    ("Orchardvale Veterinary", "Orchardvale"),
    ("Lanternbrook Architects", "Lanternbrook"),
    ("Copperwell Logistics", "Copperwell"),
    ("Mistralyn Travel", "Mistralyn"),
    ("Fernhollow Pharmacy", "Fernhollow"),
    ("Saltmarsh Print Works", "Saltmarsh"),
    ("Kestrelby Engineering", "Kestrelby"),
    ("Wrenfield Primary Trust", "Wrenfield"),
    ("Amberlock Insurance Brokers", "Amberlock"),
    ("Driftmere Hotels", "Driftmere"),
    ("Thornquill Publishing", "Thornquill"),
    ("Pebblecroft Physiotherapy", "Pebblecroft"),
    ("Hollowmere Estate Agents", "Hollowmere"),
    ("Glimmerdale Opticians", "Glimmerdale"),
    ("Larkspur Row Bakery", "Larkspur"),
    ("Ironvale Machining", "Ironvale"),
    ("Bramblecote Care Homes", "Bramblecote"),
)
# The source of each job, in turn: the eight CE parser packs, then a script
# with a ping URL. Three in a row are never the same, so a client's three
# jobs have three sources.
SOURCES: Final = (
    "veeam-br",
    "synology-abb",
    "synology-hyperbackup",
    "acronis-cp-legacy",
    "acronis-cp-cloud",
    "nable-cove",
    "msp360",
    "generic-keywords",
    "ping",
)
JOBS_PER_CLIENT: Final = 3
DAILY_TIMES: Final = (
    "19:30",
    "20:00",
    "21:00",
    "21:30",
    "22:00",
    "22:30",
    "23:00",
    "23:30",
    "00:30",
    "01:00",
    "02:00",
    "03:00",
)

Profile = Literal[
    "healthy", "flaky", "failing", "warning", "stopped", "never", "overdue"
]
# How jobs behave, by job number (0 to 59); the others are healthy.
PROFILE_GROUPS: Final[tuple[tuple[Profile, tuple[int, ...]], ...]] = (
    ("never", (4, 17, 31, 46)),
    ("stopped", (10, 29, 57)),
    ("failing", (2, 14, 23, 39, 51)),
    ("warning", (6, 21, 40, 55)),
    ("flaky", (0, 12, 19, 27, 34, 45, 48, 58)),
    ("overdue", (8,)),
)
PROFILES: Final[dict[int, Profile]] = {
    number: profile for profile, numbers in PROFILE_GROUPS for number in numbers
}
# Jobs paused at the end of the seed.
PAUSED: Final = frozenset({15, 49})
# Jobs that run once a week (Saturday 03:00).
WEEKLY: Final = frozenset({5, 33})
# A stopped job sent nothing for this long.
STOPPED_FOR: Final = timedelta(days=3)
# The hourly script of the overdue profile sent nothing for this long: its
# runs since are overdue (deadline after 45 minutes, missed 2 hours later).
OVERDUE_FOR: Final = timedelta(minutes=150)
# Mails for a job nobody created, some days ago: they wait in Unmatched.
UNMATCHED_DAYS: Final = (1, 4, 9)
UNMATCHED_JOB: Final = "Tape rotation backup"
UNMATCHED_CLIENT: Final = "Harrowgate Archive Services"
# The notification channels of the demo data: label, kind and the events of
# its one rule (every client). Their targets come from the DEV_DEMO_*
# settings (app/settings.py).
CHANNELS: Final[tuple[tuple[str, str, tuple[str, ...]], ...]] = (
    ("Service desk e-mail", "email", ("failing", "missed", "recovered", "digest")),
    ("Operations Slack", "slack", ("failing", "missed", "recovered")),
    ("Ticketing webhook", "webhook", ("failing", "missed", "warning", "recovered")),
)
# Seconds a channel host gets to resolve before the seed leaves the channels
# for a later tick.
RESOLVE_TIMEOUT: Final = 3.0
CHANNEL_SENDER: Final = "checkorca@example.net"
CHANNEL_RECIPIENT: Final = "servicedesk@example.net"


@dataclass(frozen=True, slots=True)
class DemoJob:
    """One demo job: its number, client, name, source and schedule."""

    number: int
    client: str
    name: str
    source: str
    kind: str
    schedule_kind: str
    schedule_expr: str
    max_runtime_minutes: int
    grace_minutes: int
    escalate_minutes: int
    profile: Profile

    @property
    def pack_id(self) -> str | None:
        return None if self.source == "ping" else self.source


def _job_name(source: str, short: str, number: int) -> str:
    """Vendors whose mail names the client may reuse a name across clients;
    the others get the client's short name in front."""
    if source in NAMES_CLIENT:
        return {
            "acronis-cp-cloud": "SRV-DC-01",
            "nable-cove": "FS-02",
            "msp360": "Daily Files",
            "generic-keywords": "Nightly server backup",
        }[source]
    if source == "ping":
        return ("Certificate renewal script", "Database export script")[number % 2]
    if source == "acronis-cp-legacy":
        return f"{short.upper()}-FS01"
    return {
        "veeam-br": f"{short} VM backup",
        "synology-abb": f"{short} office PCs",
        "synology-hyperbackup": f"{short} offsite copy",
    }[source]


def _schedule(
    source: str, number: int, profile: Profile
) -> tuple[str, str, int, int, int]:
    """kind, expression, max runtime, grace and escalation minutes."""
    if profile == "overdue":
        return "cron", "0 * * * *", 30, 15, 120
    if source == "ping":
        if number % 2:
            return "cron", "15 */6 * * *", 60, 30, 30
        return "daily", "04:00", 60, 30, 30
    if number in WEEKLY:
        return "cron", "0 3 * * 6", 180, 60, 30
    return "daily", DAILY_TIMES[number % len(DAILY_TIMES)], 180, 60, 30


def demo_plan() -> list[DemoJob]:
    """The 60 demo jobs, three per client."""
    jobs: list[DemoJob] = []
    for index, (client, short) in enumerate(CLIENTS):
        for slot in range(JOBS_PER_CLIENT):
            number = index * JOBS_PER_CLIENT + slot
            source = SOURCES[number % len(SOURCES)]
            profile = PROFILES.get(number, "healthy")
            kind, expr, runtime, grace, escalate = _schedule(source, number, profile)
            jobs.append(
                DemoJob(
                    number=number,
                    client=client,
                    name=_job_name(source, short, number),
                    source=source,
                    kind="script" if source == "ping" else "backup",
                    schedule_kind=kind,
                    schedule_expr=expr,
                    max_runtime_minutes=runtime,
                    grace_minutes=grace,
                    escalate_minutes=escalate,
                    profile=profile,
                )
            )
    return jobs


def message_id(source: str, key: str, moment: datetime) -> str:
    """A Message-ID in the style of the sender's mail system, the same for
    the same run every time (key names the run): a GUID from the .NET
    senders, a time-stamped one from a NAS or a backup server's mailer, an
    opaque queue id from a cloud service."""
    digest = hashlib.sha256(f"{DEMO_SEED}-{key}-{moment:%Y%m%d%H%M}".encode())
    hexed = digest.hexdigest()
    host = MESSAGE_HOSTS[source]
    utc = moment.astimezone(UTC)
    if source in ("veeam-br", "nable-cove"):
        return f"<{uuid.UUID(hexed[:32])}@{host}>"
    if source in ("synology-abb", "synology-hyperbackup"):
        return f"<{utc:%Y%m%d%H%M%S}.{hexed[:8].upper()}@{host}>"
    if source == "acronis-cp-cloud":
        return f"<0100{hexed[:12]}-{hexed[12:20]}-{hexed[20:24]}-000000@{host}>"
    if source == "msp360":
        return f"<{hexed[:20]}.{int(utc.timestamp())}@{host}>"
    if source == "acronis-cp-legacy":
        return f"<{hexed[:32].upper()}@{host}>"
    return f"<{utc:%Y%m%d%H%M%S}.{hexed[:12].upper()}@{host}>"


@dataclass(frozen=True, slots=True)
class Event:
    """Something that arrives at a moment: a mail (raw) or a ping (status)."""

    at: datetime
    job_number: int | None
    raw: bytes | None = None
    status: Literal["success", "failed"] | None = None


def _runtime(job: DemoJob, rng: random.Random) -> timedelta:
    if job.profile == "overdue":
        return timedelta(minutes=rng.randint(1, 3), seconds=rng.randint(0, 59))
    if job.source == "ping":
        return timedelta(minutes=rng.randint(2, 10), seconds=rng.randint(0, 59))
    return timedelta(minutes=rng.randint(8, 75), seconds=rng.randint(0, 59))


def _rng(job: DemoJob, back: int, what: str) -> random.Random:
    """The draws of one run, from DEMO_SEED, the job and how many runs before
    the newest it is (0: the newest): never from a date, so every seed has
    the same shape whenever it runs (D-10)."""
    return random.Random(f"{DEMO_SEED}-{job.number}-{back}-{what}")


def _outcomes(
    job: DemoJob, runs: Sequence[datetime], now: datetime
) -> list[Outcome | None]:
    """The outcome of each run (None: it never reported)."""
    found: list[Outcome | None] = []
    last = len(runs) - 1
    for index, moment in enumerate(runs):
        rng = _rng(job, last - index, "outcome")
        outcome: Outcome | None = "success"
        if job.profile == "never":
            outcome = None
        elif job.profile == "stopped" and moment >= now - STOPPED_FOR:
            outcome = None
        elif job.profile == "overdue" and moment >= now - OVERDUE_FOR:
            outcome = None
        elif job.profile == "failing" and index >= last - 1:
            outcome = "failed"
        elif job.profile == "warning" and index == last:
            outcome = "warning"
        elif job.profile == "flaky" and index < last and rng.random() < 0.2:
            outcome = "failed"
        elif job.profile == "healthy" and rng.random() < 0.05:
            outcome = "warning"
        found.append(outcome)
    return found


def demo_runs(
    job: DemoJob, start: datetime, now: datetime
) -> list[tuple[datetime, datetime, Outcome | None]]:
    """The job's runs due from start that finished before now: when each was
    due, when it finished and its outcome (None: it never reported). Every
    draw comes from DEMO_SEED and the run's place before now, so the same
    job at the same time of day gives the same runs on any date."""
    spec = parse_spec(job.schedule_kind, job.schedule_expr, ZONE, start)
    reported: list[tuple[datetime, datetime]] = []
    due = list(occurrences(spec, start, now))
    for index, moment in enumerate(due):
        rng = _rng(job, len(due) - 1 - index, "runtime")
        finished = moment + timedelta(minutes=1) + _runtime(job, rng)
        if finished <= now:
            reported.append((moment, finished))
    outcomes = _outcomes(job, [moment for moment, _ in reported], now)
    return [
        (moment, finished, outcome)
        for (moment, finished), outcome in zip(reported, outcomes, strict=True)
    ]


def _event(
    job: DemoJob, moment: datetime, finished: datetime, outcome: Outcome
) -> Event:
    """The mail or ping of one run that reported."""
    pack_id = job.pack_id
    if pack_id is None:
        status: Literal["success", "failed"] = (
            "failed" if outcome == "failed" else "success"
        )
        return Event(at=finished, job_number=job.number, status=status)
    run = Run(
        job=job.name,
        client=job.client,
        outcome=outcome,
        started=moment + timedelta(minutes=1),
        finished=finished,
        message_id=message_id(pack_id, f"job-{job.number}", moment),
    )
    return Event(at=finished, job_number=job.number, raw=render_mail(pack_id, run))


def job_events(job: DemoJob, start: datetime, now: datetime) -> list[Event]:
    """The mails or pings of the job's runs due from start that reported
    before now."""
    return [
        _event(job, moment, finished, outcome)
        for moment, finished, outcome in demo_runs(job, start, now)
        if outcome is not None
    ]


# How often a profile's run ends otherwise in the living night (refresh): a
# few jobs fail or warn on a given night, most are verified.
LIVE_ODDS: Final[dict[Profile, tuple[Outcome | None, float]]] = {
    "failing": ("failed", 0.6),
    "warning": ("warning", 0.6),
    "flaky": ("failed", 0.2),
    "healthy": ("warning", 0.04),
    "overdue": (None, 0.1),
}


def live_runs(
    job: DemoJob, start: datetime, now: datetime
) -> list[tuple[datetime, datetime, Outcome | None]]:
    """The job's runs due from start that finished before now, after the
    seed (refresh_demo). Every draw comes from DEMO_SEED, the job and the
    run's own scheduled moment, so a run is the same whenever and however
    often it is computed. Jobs that never report or stopped stay silent."""
    spec = parse_spec(job.schedule_kind, job.schedule_expr, ZONE, start)
    runs: list[tuple[datetime, datetime, Outcome | None]] = []
    for moment in occurrences(spec, start, now):
        rng = random.Random(f"{DEMO_SEED}-{job.number}-{moment:%Y%m%d%H%M}-live")
        finished = moment + timedelta(minutes=1) + _runtime(job, rng)
        if finished > now:
            continue
        outcome: Outcome | None = "success"
        if job.profile in ("never", "stopped"):
            outcome = None
        else:
            other, odds = LIVE_ODDS[job.profile]
            if rng.random() < odds:
                outcome = other
        runs.append((moment, finished, outcome))
    return runs


def live_events(job: DemoJob, start: datetime, now: datetime) -> list[Event]:
    """The mails or pings of the job's live runs due from start that
    reported before now."""
    return [
        _event(job, moment, finished, outcome)
        for moment, finished, outcome in live_runs(job, start, now)
        if outcome is not None
    ]


def unmatched_events(now: datetime) -> list[Event]:
    """Mails for a job nobody created: their results wait in Unmatched."""
    events: list[Event] = []
    for days in UNMATCHED_DAYS:
        day = (now - timedelta(days=days)).replace(
            hour=5, minute=12, second=0, microsecond=0
        )
        run = Run(
            job=UNMATCHED_JOB,
            client=UNMATCHED_CLIENT,
            outcome="failed",
            started=day - timedelta(minutes=10),
            finished=day,
            message_id=message_id("generic-keywords", "archive", day),
        )
        events.append(
            Event(at=day, job_number=None, raw=render_mail("generic-keywords", run))
        )
    return events


class SimulatedClock:
    """The seed's clock: now() walks the simulated days; monotonic() is
    real, so the parse hook and the evaluator keep their time budgets."""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def monotonic(self) -> float:
        return time.monotonic()


@dataclass
class DemoReport:
    """What the seed did, for the log and the tests."""

    seeded: bool = False
    clients: int = 0
    jobs: int = 0
    mails: int = 0
    pings: int = 0
    ticks: int = 0
    reason: str = ""
    # Why the notification channels were not made yet ("" when they exist).
    channels: str = ""


async def _keep_alive(context: WorkerContext) -> None:
    """Write the heartbeat again (real time): the seed runs inside one tick
    and /readyz wants a heartbeat younger than 3 minutes."""
    async with context.sessionmaker() as db:
        heartbeats = HeartbeatRepository(db, context.policy)
        row = await heartbeats.get(SYSTEM)
        if row is None:
            return
        await heartbeats.beat(
            SYSTEM,
            at=context.clock.now(),
            holder=row.holder,
            started_at=row.started_at,
        )
        await db.commit()


async def _create(
    context: WorkerContext, plan: Sequence[DemoJob], created: datetime
) -> tuple[Inbox, dict[int, Job]] | None:
    """The clients, jobs and inbox, in one transaction; None when demo
    clients exist already (an interrupted earlier seed)."""
    async with context.sessionmaker() as db:
        if await _demo_clients(db, any_note=True):
            return None
        clients = ClientRepository(db, context.policy)
        by_name: dict[str, Client] = {}
        for name, _ in CLIENTS:
            client = await clients.create(
                SYSTEM, name=name, notes="", aliases=[], now=created
            )
            # The marker reset_demo goes by: hidden, so nothing a user sees
            # says where the client came from.
            client.seed_data = True
            by_name[name] = client
        jobs = JobRepository(db, context.policy)
        made: dict[int, Job] = {}
        for item in plan:
            made[item.number] = await jobs.create(
                SYSTEM,
                client_id=by_name[item.client].id,
                name=item.name,
                now=created,
                kind=item.kind,
                parser_pack_id=item.pack_id,
                schedule_kind=item.schedule_kind,
                schedule_expr=item.schedule_expr,
                timezone=ZONE,
                max_runtime_minutes=item.max_runtime_minutes,
                grace_minutes=item.grace_minutes,
                escalate_minutes=item.escalate_minutes,
            )
        inbox, _ = await InboxRepository(db, context.policy).create(
            SYSTEM, kind="smtp", label=INBOX_LABEL, now=created
        )
        # The marker reset_demo goes by; the label is only for people.
        inbox.seed_data = True
        await db.commit()
    return inbox, made


async def resolves(host: str) -> bool:
    """Whether host has an address (the DNS answer within RESOLVE_TIMEOUT)."""
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(RESOLVE_TIMEOUT):
            return bool(await loop.getaddrinfo(host, None))
    except OSError, TimeoutError:
        return False


async def channel_targets_missing(settings: Settings) -> str:
    """Why the demo channels cannot be made yet, or "" when they can: both
    URLs are set and every target host resolves. Until then the seed makes
    no channel, so the living night's flips never queue notifications that
    can only fail (or go out to the reserved example.net names)."""
    slack = settings.dev_demo_slack_url.get_secret_value()
    webhook = settings.dev_demo_webhook_url.get_secret_value()
    if not slack or not webhook:
        return "DEV_DEMO_SLACK_URL and DEV_DEMO_WEBHOOK_URL are not both set"
    hosts = [settings.dev_demo_relay_host]
    for url in (slack, webhook):
        host = urlsplit(url).hostname
        if not host:
            return "DEV_DEMO_SLACK_URL or DEV_DEMO_WEBHOOK_URL has no host"
        hosts.append(host)
    for host in dict.fromkeys(hosts):
        if not await resolves(host):
            return f"the channel host {host} does not resolve"
    return ""


async def ensure_demo_channels(context: WorkerContext, now: datetime) -> str:
    """The three channels of the demo data, made once their targets are
    ready (channel_targets_missing); "" when they exist or were made now,
    else why not. Never raises for a target that is not ready.

    The hosts are resolved first, outside any lock (up to RESOLVE_TIMEOUT
    each); then one transaction takes DEMO_REFRESH_LOCK, checks again that
    no demo channel exists and creates them. So two callers at once (the
    worker's tick and the CLI, or the seed and a refresh) make one set."""
    made = select(Channel.id).where(Channel.seed_data.is_(True)).limit(1)
    async with context.sessionmaker() as db:
        if (await db.execute(made)).first() is not None:
            return ""
    missing = await channel_targets_missing(context.settings)
    if missing:
        return missing
    async with context.sessionmaker() as db:
        await db.execute(select(func.pg_advisory_xact_lock(DEMO_REFRESH_LOCK)))
        if (await db.execute(made)).first() is None:
            await _create_channels(db, context, now)
        await db.commit()
    return ""


async def _create_channels(
    db: AsyncSession, context: WorkerContext, created: datetime
) -> None:
    """The three notification channels, each with one rule for every client,
    marked channel.seed_data. Their targets are the DEV_DEMO_* settings, so
    Development points them at its own receivers under neutral names; the
    URLs are stored encrypted like any channel's secret."""
    settings = context.settings
    channels = ChannelRepository(db, context.policy)
    rules = ChannelRuleRepository(db, context.policy)
    for label, kind_name, events in CHANNELS:
        kind = context.kinds[kind_name]
        secret: str | None = None
        if kind_name == "email":
            config = kind.check_config(
                {
                    "host": settings.dev_demo_relay_host,
                    "port": settings.dev_demo_relay_port,
                    "starttls": False,
                    "from_address": CHANNEL_SENDER,
                    "to": [CHANNEL_RECIPIENT],
                },
                has_secret=False,
            )
        else:
            url = (
                settings.dev_demo_slack_url
                if kind_name == "slack"
                else settings.dev_demo_webhook_url
            ).get_secret_value()
            config = kind.check_config({"url": url}, has_secret=True)
            secret = url
        channel = await channels.create(
            SYSTEM,
            kind=kind_name,
            label=label,
            now=created,
            config=config,
            secret_enc=None if secret is None else context.secret_box.encrypt(secret),
        )
        # Hidden, like the other markers: reset_demo removes only these.
        channel.seed_data = True
        await rules.create(
            SYSTEM,
            channel_id=channel.id,
            scope="all",
            scope_id=None,
            events=list(events),
            now=created,
        )


async def _deliver(
    context: WorkerContext,
    inbox: Inbox,
    jobs: dict[int, Job],
    events: Sequence[Event],
    report: DemoReport,
) -> None:
    """Store the mails and record the pings, in one transaction."""
    if not events:
        return
    async with context.sessionmaker() as db:
        for event in events:
            if event.raw is not None:
                await accept_message(
                    db,
                    context.policy,
                    SYSTEM,
                    inbox=inbox,
                    raw=event.raw,
                    received_at=event.at,
                )
                report.mails += 1
            elif event.status is not None and event.job_number is not None:
                await record_result(
                    db,
                    context.policy,
                    SYSTEM,
                    ParsedResult(status=event.status, details={"source": "ping"}),
                    received_at=event.at,
                    job_id=jobs[event.job_number].id,
                )
                report.pings += 1
        await db.commit()


async def _replay(
    context: WorkerContext,
    inbox: Inbox,
    jobs: dict[int, Job],
    events: Sequence[Event],
    start: datetime,
    now: datetime,
    report: DemoReport,
) -> None:
    """Walk the simulated time: deliver what arrived, parse, evaluate. The
    replay has no event subscribers: two weeks of made-up flips must never
    reach a notification channel."""
    clock = SimulatedClock(start)
    simulated = dataclasses.replace(context, clock=clock, subscribers=())
    evaluator = Evaluator(simulated, only=frozenset(job.id for job in jobs.values()))
    parse = ParseHook()
    pending = sorted(events, key=lambda event: event.at)
    position = 0
    moment = start
    while True:
        moment = min(moment + STEP, now)
        arrived: list[Event] = []
        while position < len(pending) and pending[position].at <= moment:
            arrived.append(pending[position])
            position += 1
        await _deliver(context, inbox, jobs, arrived, report)
        clock.current = moment
        await parse(simulated, moment)
        await evaluator.run(moment)
        report.ticks += 1
        await _keep_alive(context)
        if moment >= now:
            break
    # Whatever the parse budget left behind, then the final evaluation.
    for _ in range(10):
        async with context.sessionmaker() as db:
            left = await RawMessageRepository(db, context.policy).pending_count(SYSTEM)
        if not left:
            break
        await parse(simulated, now)
    await evaluator.run(now)


# A refresh delivers again what finished up to this long before the newest
# delivered run (a mail stored twice is kept once; a ping is looked up).
REFRESH_OVERLAP: Final = timedelta(hours=1)
# Runs due this long before the window still finish inside it.
LONGEST_RUN: Final = timedelta(hours=2)


@dataclass
class RefreshReport:
    """What refresh_demo delivered."""

    mails: int = 0
    pings: int = 0
    reason: str = ""
    # Why the notification channels were not made yet ("" when they exist).
    channels: str = ""


async def _demo_jobs(db: AsyncSession) -> dict[tuple[str, str], Job]:
    """The jobs of the demo clients, by client and job name."""
    query = (
        select(Client.name, Job)
        .join(Client, Job.client_id == Client.id)
        .where(Client.seed_data.is_(True))
    )
    return {(name, job.name): job for name, job in (await db.execute(query)).all()}


async def _newest_delivery(
    db: AsyncSession, inbox: Inbox, job_ids: Sequence[uuid.UUID]
) -> datetime | None:
    """When the newest demo mail or result arrived."""
    mail = select(func.max(RawMessage.received_at)).where(
        RawMessage.inbox_id == inbox.id
    )
    results = select(func.max(JobResult.received_at)).where(
        or_(JobResult.seed_data.is_(True), JobResult.job_id.in_(job_ids))
    )
    found = [
        (await db.execute(mail)).scalar_one(),
        (await db.execute(results)).scalar_one(),
    ]
    times = [moment for moment in found if moment is not None]
    return max(times) if times else None


async def _reported(
    db: AsyncSession, job_id: uuid.UUID, moment: datetime, runtime: timedelta
) -> bool:
    """Whether the job has a result of the run due at moment, whatever
    brought it (a ping, or a mail with any Message-ID, also one an earlier
    seed wrote in another format): a result that started, or arrived, after
    the run was due and before its longest runtime had passed."""
    window_end = moment + runtime
    query = select(JobResult.id).where(
        JobResult.job_id == job_id,
        or_(
            JobResult.started_at.between(moment, window_end),
            JobResult.received_at.between(moment, window_end),
        ),
    )
    return (await db.execute(query.limit(1))).first() is not None


async def refresh_demo(context: WorkerContext, now: datetime) -> RefreshReport:
    """Keep the demo night alive: deliver the runs of the demo jobs that
    finished since the newest delivered one, up to now, through the same
    paths as the seed (accept_message for mails, record_result for pings).
    The worker's parse hook and evaluator take them from there, so the
    morning check, the ribbon and the digest show last night as it went:
    most jobs verified, a few failed or warning, the silent ones silent.

    Safe to run at any time and as often as wanted: under DEMO_REFRESH_LOCK,
    a run its job already has a result of is skipped (whatever brought it,
    also a mail an earlier seed stored with an older Message-ID), a mail
    already stored is kept once by its Message-ID, paused jobs and jobs a
    user deleted get nothing, and nothing older than DAYS is added (after a
    long pause the night starts DAYS back). What it adds ages out with the
    retention purge like any data. Does nothing before the seed ran
    (demo_seeded) or without the demo inbox. SeedError when the host is
    not a seed host."""
    check_demo_host(context.settings.base_url)
    report = RefreshReport()
    now = now.astimezone(UTC)
    plan = demo_plan()
    async with context.sessionmaker() as db:
        await db.execute(select(func.pg_advisory_xact_lock(DEMO_REFRESH_LOCK)))
        settings = SettingsRepository(db, context.policy, context.secret_box)
        if not (await settings.get(SYSTEM)).demo_seeded:
            report.reason = "not seeded"
            return report
        inboxes = select(Inbox).where(Inbox.seed_data.is_(True)).limit(1)
        inbox = (await db.scalars(inboxes)).first()
        if inbox is None:
            report.reason = "no demo inbox"
            return report
        jobs = await _demo_jobs(db)
        job_ids = [job.id for job in jobs.values()]
        newest = await _newest_delivery(db, inbox, job_ids)
        floor = now - timedelta(days=DAYS)
        since = max(floor, (newest or floor) - REFRESH_OVERLAP)
        if since >= now:
            return report
        for item in plan:
            job = jobs.get((item.client, item.name))
            if job is None or not job.enabled:
                continue
            runtime = timedelta(minutes=job.max_runtime_minutes)
            for moment, finished, outcome in live_runs(item, since - LONGEST_RUN, now):
                if outcome is None or finished <= since:
                    continue
                # Already reported, whatever brought it: never twice.
                if await _reported(db, job.id, moment, runtime):
                    continue
                event = _event(item, moment, finished, outcome)
                if event.raw is not None:
                    stored = await accept_message(
                        db,
                        context.policy,
                        SYSTEM,
                        inbox=inbox,
                        raw=event.raw,
                        received_at=event.at,
                    )
                    report.mails += 0 if stored.duplicate else 1
                elif event.status is not None:
                    await record_result(
                        db,
                        context.policy,
                        SYSTEM,
                        ParsedResult(status=event.status, details={"source": "ping"}),
                        received_at=event.at,
                        job_id=job.id,
                    )
                    report.pings += 1
        # The marker of every result of the demo data so far, also those the
        # parse hook made from earlier refreshed mails.
        seeded_mail = select(RawMessage.id).where(RawMessage.inbox_id == inbox.id)
        await db.execute(
            update(JobResult)
            .where(
                JobResult.seed_data.is_(False),
                or_(
                    JobResult.raw_message_id.in_(seeded_mail),
                    JobResult.job_id.in_(job_ids),
                ),
            )
            .values(seed_data=True)
        )
        await db.commit()
    # The channels, once their targets were set after the seed.
    report.channels = await ensure_demo_channels(context, now)
    return report


def check_demo_host(base_url: str) -> None:
    """The host rule of the seed accounts: ce-dev-*, ce-stg-* or localhost."""
    try:
        check_seed_host(base_url)
    except SeedError:
        raise SeedError(
            "DEV_DEMO_DATA=1 is refused: the BASE_URL host must start with "
            "ce-dev- or ce-stg- or be localhost"
        ) from None


async def seed_demo(context: WorkerContext, now: datetime) -> DemoReport:
    """Seed the demo data once (see the module text). SeedError when the
    host is not a seed host."""
    check_demo_host(context.settings.base_url)
    report = DemoReport()
    async with context.sessionmaker() as db:
        settings = SettingsRepository(db, context.policy, context.secret_box)
        if (await settings.get(SYSTEM)).demo_seeded:
            report.reason = "already seeded"
            return report
    now = now.astimezone(UTC)
    start = now - timedelta(days=DAYS)
    created = start - timedelta(hours=1)
    plan = demo_plan()
    made = await _create(context, plan, created)
    if made is None:
        # An earlier seed stopped half way: its history is incomplete, so
        # demo_seeded stays false. python -m app seed demo removes it.
        report.reason = "demo clients exist already"
        return report
    inbox, jobs = made
    report.clients = len(CLIENTS)
    report.jobs = len(jobs)
    events = [event for job in plan for event in job_events(job, start, now)]
    events += unmatched_events(now)
    await _replay(context, inbox, jobs, events, start, now, report)
    async with context.sessionmaker() as db:
        repository = JobRepository(db, context.policy)
        for number in sorted(PAUSED):
            job = await repository.get(SYSTEM, jobs[number].id, for_update=True)
            if job is not None:
                await repository.update(SYSTEM, job, enabled=False, updated_at=now)
        await db.commit()
    async with context.sessionmaker() as db:
        # Every result the replay made: from the seed's mails or pings to
        # its jobs. The marker lets seed demo find them after the purge has
        # taken their mail.
        seeded_mail = select(RawMessage.id).where(RawMessage.inbox_id == inbox.id)
        await db.execute(
            update(JobResult)
            .where(
                or_(
                    JobResult.raw_message_id.in_(seeded_mail),
                    JobResult.job_id.in_([job.id for job in jobs.values()]),
                )
            )
            .values(seed_data=True)
        )
        await db.commit()
    report.seeded = True
    # After the replay, so its made-up flips never find a channel.
    report.channels = await ensure_demo_channels(context, now)
    async with context.sessionmaker() as db:
        settings = SettingsRepository(db, context.policy, context.secret_box)
        await settings.mark_demo_seeded(SYSTEM)
        await DatabaseAuditSink().record(
            db,
            AuditRecord(
                at=context.clock.now(),
                actor="system",
                action="seed.demo",
                details={
                    "clients": report.clients,
                    "jobs": report.jobs,
                    "mails": report.mails,
                    "pings": report.pings,
                },
            ),
        )
        await db.commit()
    return report


async def _demo_clients(db: AsyncSession, *, any_note: bool = False) -> list[Client]:
    """The demo clients in the database: those the seed marked
    (client.seed_data). With any_note, every client with a CLIENTS name (the
    seed adds none next to one); a reset deletes only marked ones, never a
    real client that happens to have such a name."""
    if not any_note:
        query = select(Client).where(Client.seed_data.is_(True))
        return list((await db.scalars(query)).all())
    names = [name_key(name) for name, _ in CLIENTS]
    query = select(Client).where(Client.name_key.in_(names))
    return list((await db.scalars(query)).all())


@dataclass
class ResetReport:
    """What reset_demo removed."""

    clients: int = 0
    messages: int = 0
    results: int = 0
    channels: int = 0


async def reset_demo(
    sessionmaker: async_sessionmaker[AsyncSession],
    policy: AccessPolicy,
    secret_box: SecretBox,
    base_url: str,
    now: datetime,
) -> ResetReport:
    """Remove the demo data, in one transaction, and clear demo_seeded, so
    the worker (DEV_DEMO_DATA=1) seeds it again on its next tick, relative
    to that moment (python -m app seed demo). Only the demo clients (marked
    client.seed_data) with every row of the client delete map, and the inbox the
    seed marked (inbox.seed_data) with its messages and their results (the
    Unmatched demo mails), and every other result the seed made
    (job_result.seed_data, those whose mail the purge took) go; nothing else
    is touched.
    SeedError when the host is not a seed host."""
    check_demo_host(base_url)
    report = ResetReport()
    async with sessionmaker() as db:
        clients = ClientRepository(db, policy)
        for client in await _demo_clients(db):
            locked = await clients.find_by_name(SYSTEM, client.name, for_update=True)
            if locked is not None and locked.seed_data:
                await clients.delete(SYSTEM, locked)
                report.clients += 1
        # The inbox the seed marked, locked; never one chosen by its label.
        demo_inboxes = select(Inbox).where(Inbox.seed_data.is_(True))
        for inbox in (await db.scalars(demo_inboxes.with_for_update())).all():
            messages = RawMessageRepository(db, policy)
            mail = (
                select(RawMessage)
                .where(RawMessage.inbox_id == inbox.id)
                .options(defer(RawMessage.body_zlib))
                .order_by(RawMessage.received_at, RawMessage.id)
            )
            # One at a time, as the admin delete does: a result that was
            # bound to a real job meanwhile takes that job's
            # last_success_at with it, re-derived from what remains.
            for message in (await db.scalars(mail)).all():
                await messages.delete_with_results(SYSTEM, message)
                report.messages += 1
            await InboxRepository(db, policy).delete(SYSTEM, inbox)
        # The channels the seed made (channel.seed_data), with their rules
        # and notifications; a channel a person made stays.
        demo_channels = select(Channel).where(Channel.seed_data.is_(True))
        channel_repository = ChannelRepository(db, policy)
        for channel in (await db.scalars(demo_channels.with_for_update())).all():
            await channel_repository.delete(SYSTEM, channel)
            report.channels += 1
        # Results the seed made whose mail the retention purge took
        # (raw_message_id NULL, so no message above reached them); bound to
        # a real job meanwhile, that job's last_success_at is derived again.
        report.results = await delete_results(db, JobResult.seed_data.is_(True))
        await SettingsRepository(db, policy, secret_box).clear_demo_seeded(SYSTEM)
        await DatabaseAuditSink().record(
            db,
            AuditRecord(
                at=now,
                actor="system",
                action="seed.demo_reset",
                details={
                    "clients": report.clients,
                    "messages": report.messages,
                    "results": report.results,
                    "channels": report.channels,
                },
            ),
        )
        await db.commit()
    return report


class DemoSeedHook:
    """The first tick hook: with DEV_DEMO_DATA=1, seed whenever
    settings.demo_seeded is false (once, and again after python -m app seed
    demo), and on every other tick refresh the demo data (refresh_demo), so
    the night stays alive without a scheduled job. A refused host, demo
    clients left by an interrupted seed and a failure are logged once; the
    worker goes on."""

    def __init__(self) -> None:
        self.logged = ""
        self.channels_logged = ""

    def _once(self, reason: str, level: int, text: str, *args: object) -> None:
        if self.logged != reason:
            self.logged = reason
            logger.log(level, text, *args)

    def _channels(self, missing: str) -> None:
        """One line while the channels wait for their targets; again only
        when the reason changes."""
        if missing and self.channels_logged != missing:
            logger.warning(
                "demo seed: no notification channels yet: %s; the demo data "
                "goes on without them",
                missing,
            )
        self.channels_logged = missing

    async def __call__(self, context: WorkerContext, now: datetime) -> None:
        if not context.settings.dev_demo_data:
            return
        try:
            report = await seed_demo(context, now)
        except SeedError as error:
            self._once("refused", logging.ERROR, "demo seed refused: %s", error)
            return
        if report.reason == "already seeded":
            refreshed = await refresh_demo(context, now)
            self._channels(refreshed.channels)
            if refreshed.mails or refreshed.pings:
                logger.info(
                    "demo data refreshed: %d mails, %d pings",
                    refreshed.mails,
                    refreshed.pings,
                )
            return
        if report.reason == "demo clients exist already":
            self._once(
                report.reason,
                logging.WARNING,
                "demo seed: demo clients exist already; not seeded again "
                "(python -m app seed demo removes them)",
            )
        if report.seeded:
            self.logged = ""
            self._channels(report.channels)
            logger.info(
                "demo seed: %d clients, %d jobs, %d mails, %d pings in %d steps",
                report.clients,
                report.jobs,
                report.mails,
                report.pings,
                report.ticks,
            )


seed_demo_data = DemoSeedHook()

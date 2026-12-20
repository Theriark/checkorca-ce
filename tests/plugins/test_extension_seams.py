"""The extension API, frozen at EXTENSION_API_LEVEL 1 (phase C12-B).

One contract test per seam: its members and signatures are pinned below, the
CE default has every member with the same parameters, and the default behaves
as docs/extension-api.md says. The in-process events and the records the
seams pass are pinned field by field. A change to any of them fails here:
it changes the API, so it raises EXTENSION_API_LEVEL (and this snapshot) in
the same change.
"""

import dataclasses
import inspect
import typing
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

import app.ext as ext
from app.access import SYSTEM, Action, AllowAllPolicy
from app.db.models import AppSettings, AuditEvent
from app.evaluator.model import MaintenanceWindow
from app.ext import (
    audit,
    auth,
    events,
    ingest,
    notifications,
    parsers,
    reports,
    retention,
    suppression,
    tickets,
    ui,
)
from app.ext.entitlements import CommunityEntitlements
from app.ingest.imap import ImapConnector
from app.ingest.results import ParsedResult
from app.notify.digest import DigestRenderer
from app.notify.registry import default_kinds
from app.parsers.loader import builtin_pack_texts
from app.repos.packs import PackRepository

AT = datetime(2026, 12, 20, 7, 30, tzinfo=UTC)

# Each seam's members: "attribute", or the method's signature.
SEAMS: dict[str, dict[str, str]] = {
    "AccessPolicy": {
        "check": "(self, principal: app.access.Principal, action: "
        "app.access.Action) -> None",
        "scope": "(self, principal: app.access.Principal, resource: str, "
        "query: S) -> S",
    },
    "AuthProvider": {
        "begin": "(self, state: str, redirect_uri: str) -> str",
        "complete": "(self, answer: collections.abc.Mapping[str, str], "
        "redirect_uri: str) -> app.ext.auth.ExternalIdentity",
        "label": "attribute",
        "name": "attribute",
    },
    "AuditSink": {
        "record": "(self, db: sqlalchemy.ext.asyncio.session.AsyncSession, "
        "event: app.ext.audit.AuditRecord) -> None",
    },
    "TicketSink": {
        "flip": "(self, event: app.ext.events.FlipCreated) -> None",
        "name": "attribute",
    },
    "EventSubscriber": {
        "handle": "(self, event: Event) -> None",
        "name": "attribute",
    },
    "ChannelKind": {
        "check_config": "(self, config: collections.abc.Mapping[str, typing.Any], "
        "*, has_secret: bool) -> dict[str, typing.Any]",
        "name": "attribute",
        "secret_label": "attribute",
        "secret_targets": "attribute",
        "send": "(self, config: collections.abc.Mapping[str, typing.Any], "
        "secret: str | None, message: app.ext.notifications.Message, "
        "outbound: app.ext.notifications.Outbound) -> None",
        "url_key": "attribute",
    },
    "EscalationPolicy": {
        "plan": "(self, flip: app.ext.events.FlipCreated, event: str, "
        "channel_ids: collections.abc.Sequence[uuid.UUID]) -> "
        "collections.abc.Sequence[app.ext.notifications.EscalationStep]",
    },
    "SuppressionProvider": {
        "maintenance": "(self, targets: collections.abc.Sequence["
        "app.ext.suppression.MaintenanceTarget], start: datetime.datetime, "
        "end: datetime.datetime) -> collections.abc.Mapping[uuid.UUID, "
        "collections.abc.Sequence[app.evaluator.model.MaintenanceWindow]]",
    },
    "ParserPackSource": {
        "packs": "(self, db: sqlalchemy.ext.asyncio.session.AsyncSession, "
        "policy: app.access.AccessPolicy, principal: app.access.Principal) -> "
        "collections.abc.Sequence[app.ext.parsers.PackText]",
    },
    "MailboxConnector": {
        "acknowledge": "(self, account: app.ext.ingest.MailboxAccount, "
        "refs: collections.abc.Sequence[str]) -> None",
        "fetch": "(self, account: app.ext.ingest.MailboxAccount, *, limit: int) "
        "-> collections.abc.Sequence[app.ext.ingest.FetchedMessage]",
        "kind": "attribute",
    },
    "ResultSource": {
        "name": "attribute",
        "poll": "(self, now: datetime.datetime) -> "
        "collections.abc.Sequence[app.ext.ingest.SourcedResult]",
    },
    "RetentionPolicy": {
        "plan": "(self, row: app.db.models.AppSettings, now: datetime.datetime) "
        "-> app.ext.retention.Retention",
    },
    "ReportRenderer": {
        "render": "(self, digest: app.ext.reports.Digest) -> "
        "app.ext.reports.RenderedReport",
    },
    "EntitlementView": {
        "allows": "(self, feature: str) -> bool",
        "edition": "attribute",
    },
}

# The records the seams pass and the events, field by field.
RECORDS: dict[type, tuple[str, ...]] = {
    events.FlipCreated: (
        "flip_id",
        "job_id",
        "client_id",
        "from_state",
        "to_state",
        "reason",
        "at",
    ),
    events.OccurrenceChanged: (
        "job_id",
        "scheduled_for",
        "old_state",
        "new_state",
        "at",
    ),
    events.NotificationSent: ("notification_id", "flip_id", "channel_id", "status"),
    audit.AuditRecord: (
        "at",
        "actor",
        "action",
        "target_kind",
        "target_id",
        "ip",
        "details",
    ),
    ingest.MailboxAccount: (
        "inbox_id",
        "host",
        "port",
        "username",
        "password",
        "folder",
        "tls",
    ),
    ingest.FetchedMessage: ("raw", "ref"),
    ingest.SourcedResult: ("result", "job_id"),
    ParsedResult: (
        "status",
        "job_name",
        "client_hint",
        "started_at",
        "finished_at",
        "run_id",
        "details",
        "spans",
    ),
    parsers.PackText: ("id", "source", "yaml"),
    retention.Retention: (
        "raw_before",
        "results_before",
        "audit_before",
        "raw_received_before",
    ),
    reports.Digest: (
        "day",
        "timezone",
        "start",
        "end",
        "generated_at",
        "verified",
        "warning",
        "failed",
        "silent",
        "items",
        "more_items",
        "url",
    ),
    reports.DigestItem: ("client", "job", "state", "scheduled_for", "deadline", "note"),
    reports.RenderedReport: ("subject", "html", "text"),
    notifications.Message: (
        "event",
        "subject",
        "text",
        "url",
        "at",
        "html",
        "flip",
        "digest_day",
        "digest",
    ),
    notifications.FlipFacts: (
        "flip_id",
        "job_id",
        "job",
        "job_kind",
        "client_id",
        "client",
        "from_state",
        "to_state",
        "reason",
        "at",
        "scheduled_for",
        "deadline",
        "url",
    ),
    notifications.Outbound: ("allow_private", "allowed_hosts"),
    notifications.EscalationStep: ("channel_id", "delay"),
    suppression.MaintenanceTarget: ("job_id", "client_id"),
    MaintenanceWindow: ("start", "end"),
    auth.ExternalIdentity: ("provider", "subject", "email"),
    ui.UiExtension: ("id", "title", "script", "placement", "min_role"),
}

# Each seam's CE default; None where CE registers none.
DEFAULTS: dict[str, object | None] = {
    "AccessPolicy": AllowAllPolicy(),
    "AuthProvider": None,
    "AuditSink": audit.DatabaseAuditSink(),
    "TicketSink": None,
    "EventSubscriber": None,
    "ChannelKind": default_kinds()["email"],
    "EscalationPolicy": notifications.AllAtOnce(),
    "SuppressionProvider": suppression.NoSuppression(),
    "ParserPackSource": parsers.TablePackSource(),
    "MailboxConnector": ImapConnector(),
    "ResultSource": None,
    "RetentionPolicy": retention.RetainBySettings(),
    "ReportRenderer": DigestRenderer(),
    "EntitlementView": CommunityEntitlements(),
}


def members(protocol: type) -> dict[str, str]:
    found = {}
    for name in sorted(typing.get_protocol_members(protocol)):
        value = getattr(protocol, name, None)
        found[name] = str(inspect.signature(value)) if callable(value) else "attribute"
    return found


def test_the_level_is_one() -> None:
    assert ext.EXTENSION_API_LEVEL == 1


@pytest.mark.parametrize("seam", sorted(SEAMS))
def test_the_seam_is_frozen(seam: str) -> None:
    protocol = getattr(ext, seam)
    assert typing.is_protocol(protocol), seam
    assert members(protocol) == SEAMS[seam]


@pytest.mark.parametrize("seam", sorted(DEFAULTS))
def test_the_ce_default_has_every_member(seam: str) -> None:
    default = DEFAULTS[seam]
    if default is None:
        return
    for name, signature in SEAMS[seam].items():
        assert hasattr(default, name), (seam, name)
        if signature == "attribute":
            continue
        wanted = inspect.signature(getattr(getattr(ext, seam), name))
        given = inspect.signature(getattr(default, name))
        assert list(given.parameters) == list(wanted.parameters)[1:], (seam, name)


@pytest.mark.parametrize("record", list(RECORDS), ids=lambda item: item.__name__)
def test_the_records_are_frozen(record: type) -> None:
    assert tuple(field.name for field in dataclasses.fields(record)) == RECORDS[record]
    assert record.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_every_name_of_the_package_loads() -> None:
    for name in ext.__all__:
        assert getattr(ext, name) is not None, name
    with pytest.raises(AttributeError):
        ext.NoSuchSeam  # noqa: B018


def test_ce_registers_no_auth_provider_ticket_sink_or_ui() -> None:
    assert auth.COMMUNITY_AUTH_PROVIDERS == ()
    assert tickets.COMMUNITY_TICKET_SINKS == ()
    assert ext.Extensions.community().plugins == ()


def test_access_policy_allows_and_keeps_the_query() -> None:
    policy = AllowAllPolicy()
    assert policy.check(SYSTEM, Action("job", "list")) is None
    query = select(AuditEvent)
    assert policy.scope(SYSTEM, "audit_event", query) is query


async def test_audit_sink_adds_to_the_callers_transaction(
    db_engine: AsyncEngine,
) -> None:
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    record = audit.AuditRecord(at=AT, actor="system", action="example.check")
    async with sessions() as db:
        await audit.DatabaseAuditSink().record(db, record)
        await db.rollback()
        assert (await db.scalars(select(AuditEvent))).all() == []
        await audit.DatabaseAuditSink().record(db, record)
        await db.commit()
        (row,) = (await db.scalars(select(AuditEvent))).all()
    assert (row.actor, row.action) == ("system", "example.check")


async def test_ticket_subscriber_hands_failing_and_missed_flips_only() -> None:
    seen: list[str] = []

    class Sink:
        name = "example"

        async def flip(self, event: events.FlipCreated) -> None:
            seen.append(event.to_state)

    class Broken:
        name = "broken"

        async def flip(self, event: events.FlipCreated) -> None:
            raise RuntimeError("down")

    subscriber = tickets.TicketSubscriber([Broken(), Sink()])
    for state in ("failing", "ok", "missed", "warning"):
        flip = events.FlipCreated(
            uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "ok", state, "r", AT
        )
        await subscriber.handle(flip)
    await subscriber.handle(
        events.NotificationSent(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "sent")
    )
    assert seen == ["failing", "missed"]


def test_escalation_policy_notifies_every_channel_at_once() -> None:
    channels = [uuid.uuid4(), uuid.uuid4()]
    flip = events.FlipCreated(
        uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "ok", "failing", "r", AT
    )
    steps = notifications.AllAtOnce().plan(flip, "failing", channels)
    assert [(step.channel_id, step.delay) for step in steps] == [
        (channels[0], timedelta(0)),
        (channels[1], timedelta(0)),
    ]


async def test_suppression_provider_suppresses_nothing() -> None:
    target = suppression.MaintenanceTarget(uuid.uuid4(), uuid.uuid4())
    assert await suppression.NoSuppression().maintenance([target], AT, AT) == {}


async def test_parser_pack_source_gives_the_enabled_packs(
    db_engine: AsyncEngine,
) -> None:
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    shipped = builtin_pack_texts()
    async with sessions() as db:
        repository = PackRepository(db, AllowAllPolicy())
        await repository.sync_builtin(SYSTEM, shipped, AT)
        first = await repository.get(SYSTEM, shipped[0][0].id)
        assert first is not None
        await repository.set_enabled(SYSTEM, first, False, AT)
        await db.commit()
        packs = await parsers.TablePackSource().packs(db, AllowAllPolicy(), SYSTEM)
    enabled = sorted(pack.id for pack, _ in shipped[1:])
    assert [pack.id for pack in packs] == enabled
    assert {pack.source for pack in packs} == {"builtin"}
    assert all(pack.yaml for pack in packs)


def test_mailbox_connector_serves_imap() -> None:
    assert ImapConnector().kind == "imap"


def test_retention_policy_reads_the_settings() -> None:
    row = AppSettings(
        retention_raw_days=30, retention_results_days=90, retention_audit_days=0
    )
    plan = retention.RetainBySettings().plan(row, AT)
    assert plan.raw_before == AT
    assert plan.results_before == AT - timedelta(days=90)
    assert plan.audit_before is None


def test_report_renderer_is_pure() -> None:
    digest = reports.Digest(
        day=AT.date(),
        timezone="Europe/Lisbon",
        start=AT - timedelta(days=1),
        end=AT,
        generated_at=AT,
        verified=3,
        warning=0,
        failed=1,
        silent=0,
        items=(reports.DigestItem("<b>Client</b>", "Nightly", "failed", AT, AT, None),),
        more_items=0,
        url="https://checkorca.example.com/",
    )
    first = DigestRenderer().render(digest)
    assert first == DigestRenderer().render(digest)
    assert "<script" not in first.html and "<b>Client</b>" not in first.html


def test_channel_kinds_have_their_fixed_names() -> None:
    assert sorted(default_kinds()) == ["email", "slack", "teams", "webhook"]
    for name, kind in default_kinds().items():
        assert kind.name == name


def test_entitlements_are_the_community_edition_without_features() -> None:
    view = CommunityEntitlements()
    assert view.edition == "community"
    assert view.allows("anything") is False


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"id": "Bad Id"}, "id"),
        ({"title": ""}, "title"),
        ({"script": "/assets/page.js"}, "script"),
        ({"script": "/api/v1/ext/a/../../x.js"}, "script"),
    ],
)
def test_a_ui_extension_is_checked(changes: dict[str, str], words: str) -> None:
    fields = {"id": "reports", "title": "Reports", "script": "/api/v1/ext/x/page.js"}
    with pytest.raises(ValueError, match=words):
        ui.UiExtension(**{**fields, **changes})  # type: ignore[arg-type]

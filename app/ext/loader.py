"""Plugins: the entry-point group checkorca.plugins (rnd-report-2 5.3).

A plugin is an installed distribution that names an object in the group, for
example in its pyproject.toml:

    [project.entry-points."checkorca.plugins"]
    example = "example_plugin:plugin"

The object (a module or any object) has EXTENSION_API_LEVEL, the level it was
built for, and register(registry), which adds its parts through the
PluginRegistry methods. load_extensions reads the group once per process (the
web app and the worker each load it):

- a plugin built for another level is refused with one log line and not
  called at all; Checkorca keeps running without it;
- a plugin whose loading or register raises or exits (SystemExit: sys.exit()
  or argparse over Checkorca's own arguments), or that sets a part another
  plugin already set, is refused the same way, and nothing it registered is
  used; KeyboardInterrupt still stops the process;
- the parts of the accepted plugins replace or extend the CE defaults
  (Extensions.community).

Every plugin, loaded or refused, is listed by GET /api/v1/edition. Nothing
here checks a licence (E-1). Frozen in phase C12 (EXTENSION_API_LEVEL 1).
"""

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from importlib import metadata
from typing import TYPE_CHECKING, Any, Final, Literal

from app.access import AccessPolicy, AllowAllPolicy
from app.ext import EXTENSION_API_LEVEL
from app.ext.audit import AuditSink, DatabaseAuditSink
from app.ext.auth import COMMUNITY_AUTH_PROVIDERS, AuthProvider
from app.ext.entitlements import CommunityEntitlements, EntitlementView
from app.ext.events import EventSubscriber
from app.ext.ingest import MailboxConnector, ResultSource
from app.ext.notifications import AllAtOnce, ChannelKind, EscalationPolicy
from app.ext.parsers import ParserPackSource, TablePackSource
from app.ext.reports import ReportRenderer
from app.ext.retention import RetainBySettings, RetentionPolicy
from app.ext.suppression import NoSuppression, SuppressionProvider
from app.ext.tickets import COMMUNITY_TICKET_SINKS, TicketSink
from app.ext.ui import UiExtension

if TYPE_CHECKING:
    from fastapi import APIRouter

GROUP: Final = "checkorca.plugins"
# A plugin's name is its entry point's name: part of its API path.
PLUGIN_NAME: Final = re.compile(r"[a-z][a-z0-9_-]{0,39}")
# Inbox kinds a MailboxConnector may serve: the polled ones.
CONNECTOR_KINDS: Final = frozenset({"imap"})

type PluginStatus = Literal["loaded", "refused"]

logger = logging.getLogger(__name__)


class PluginConflict(ValueError):
    """A plugin set a part another plugin set, or added a name twice."""


@dataclass(frozen=True, slots=True)
class PluginInfo:
    """One entry of the group: what it is and whether it runs."""

    name: str
    package: str | None
    version: str | None
    extension_api_level: int | None
    status: PluginStatus
    # Why a plugin was refused: one sentence, never a traceback.
    detail: str | None = None
    ui_extensions: tuple[UiExtension, ...] = ()


class PluginRegistry:
    """What one plugin's register() adds. Each part that has one CE default
    (the access policy, the audit sink, the escalation policy, the
    suppression provider, the parser pack source, the IMAP connector, the
    retention policy, the report renderer, the entitlements) can be set once
    over all plugins; the others are lists that every plugin may extend."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.single: dict[str, object] = {}
        self.auth_providers: list[AuthProvider] = []
        self.ticket_sinks: list[TicketSink] = []
        self.event_subscribers: list[EventSubscriber] = []
        self.channel_kinds: dict[str, ChannelKind] = {}
        self.result_sources: list[ResultSource] = []
        self.ui_extensions: list[UiExtension] = []
        self.routers: list[APIRouter] = []

    def _set(self, part: str, value: object) -> None:
        if part in self.single:
            raise PluginConflict(f"{part} is set twice")
        self.single[part] = value

    def set_access_policy(self, policy: AccessPolicy) -> None:
        self._set("access_policy", policy)

    def set_audit_sink(self, sink: AuditSink) -> None:
        self._set("audit_sink", sink)

    def set_escalation_policy(self, policy: EscalationPolicy) -> None:
        self._set("escalation_policy", policy)

    def set_suppression_provider(self, provider: SuppressionProvider) -> None:
        self._set("suppression", provider)

    def set_parser_pack_source(self, source: ParserPackSource) -> None:
        self._set("pack_source", source)

    def set_mailbox_connector(self, connector: MailboxConnector) -> None:
        """Replace the IMAP connector; connector.kind must be imap."""
        if connector.kind not in CONNECTOR_KINDS:
            raise PluginConflict(f"no inbox kind {connector.kind!r} is polled")
        self._set("mailbox_connector", connector)

    def set_retention_policy(self, policy: RetentionPolicy) -> None:
        self._set("retention_policy", policy)

    def set_report_renderer(self, renderer: ReportRenderer) -> None:
        self._set("report_renderer", renderer)

    def set_entitlements(self, view: EntitlementView) -> None:
        self._set("entitlements", view)

    def add_auth_provider(self, provider: AuthProvider) -> None:
        self.auth_providers.append(provider)

    def add_ticket_sink(self, sink: TicketSink) -> None:
        self.ticket_sinks.append(sink)

    def add_event_subscriber(self, subscriber: EventSubscriber) -> None:
        self.event_subscribers.append(subscriber)

    def add_channel_kind(self, kind: ChannelKind) -> None:
        if kind.name in self.channel_kinds:
            raise PluginConflict(f"channel kind {kind.name!r} is added twice")
        self.channel_kinds[kind.name] = kind

    def add_result_source(self, source: ResultSource) -> None:
        self.result_sources.append(source)

    def add_ui_extension(self, page: UiExtension) -> None:
        self.ui_extensions.append(page)

    def add_api_router(self, router: APIRouter) -> None:
        """Routes served under /api/v1/ext/<plugin name>/; the router guards
        them itself (app/api/deps.py: AdminDep, ReaderDep)."""
        self.routers.append(router)


@dataclass(frozen=True)
class Extensions:
    """The parts the web app and the worker run with: the CE defaults, with
    what the accepted plugins set or added."""

    plugins: tuple[PluginInfo, ...] = ()
    access_policy: AccessPolicy = field(default_factory=AllowAllPolicy)
    audit_sink: AuditSink = field(default_factory=DatabaseAuditSink)
    auth_providers: tuple[AuthProvider, ...] = COMMUNITY_AUTH_PROVIDERS
    ticket_sinks: tuple[TicketSink, ...] = COMMUNITY_TICKET_SINKS
    event_subscribers: tuple[EventSubscriber, ...] = ()
    # Added to the CE kinds (app/notify/registry.py); a CE name cannot be
    # replaced.
    channel_kinds: Mapping[str, ChannelKind] = field(default_factory=dict)
    escalation_policy: EscalationPolicy = field(default_factory=AllAtOnce)
    suppression: SuppressionProvider = field(default_factory=NoSuppression)
    pack_source: ParserPackSource = field(default_factory=TablePackSource)
    # None: the CE IMAP connector (app/ingest/imap.py).
    mailbox_connector: MailboxConnector | None = None
    result_sources: tuple[ResultSource, ...] = ()
    retention_policy: RetentionPolicy = field(default_factory=RetainBySettings)
    # None: the CE DigestRenderer (app/notify/digest.py).
    report_renderer: ReportRenderer | None = None
    entitlements: EntitlementView = field(default_factory=CommunityEntitlements)
    # Plugin name to its API router.
    routers: tuple[tuple[str, APIRouter], ...] = ()

    @classmethod
    def community(cls) -> Extensions:
        """CE without plugins."""
        return cls()

    @property
    def edition(self) -> str:
        return self.entitlements.edition


def _describe(entry: metadata.EntryPoint) -> tuple[str | None, str | None]:
    """The distribution's name and version, when the entry point has one."""
    dist = entry.dist
    if dist is None:
        return None, None
    return dist.metadata["Name"], dist.version


def _level(plugin: object) -> int | None:
    level = getattr(plugin, "EXTENSION_API_LEVEL", None)
    return level if type(level) is int else None


def _merge(
    base: Extensions,
    registry: PluginRegistry,
    owners: Mapping[str, str],
    reserved: Iterable[str],
) -> Extensions:
    """base with the registry's parts; PluginConflict when another plugin set
    one of its single parts or a channel kind of that name exists."""
    taken = sorted(part for part in registry.single if part in owners)
    if taken:
        first = owners[taken[0]]
        raise PluginConflict(f"{', '.join(taken)} is already set by plugin {first}")
    clash = sorted(
        (set(base.channel_kinds) | set(reserved)) & set(registry.channel_kinds)
    )
    if clash:
        raise PluginConflict(f"channel kind {', '.join(clash)} already exists")
    single: dict[str, Any] = dict(registry.single)
    return replace(
        base,
        **single,
        auth_providers=base.auth_providers + tuple(registry.auth_providers),
        ticket_sinks=base.ticket_sinks + tuple(registry.ticket_sinks),
        event_subscribers=base.event_subscribers + tuple(registry.event_subscribers),
        channel_kinds={**base.channel_kinds, **registry.channel_kinds},
        result_sources=base.result_sources + tuple(registry.result_sources),
        routers=base.routers + tuple((registry.name, r) for r in registry.routers),
    )


def _label(info: PluginInfo) -> str:
    """The plugin's name with its package and version, for log lines."""
    package = " ".join(part for part in (info.package, info.version) if part)
    return f"{info.name} ({package or 'unknown package'})"


def _refuse(info: PluginInfo, detail: str) -> PluginInfo:
    logger.error(
        "plugin %s refused: %s; Checkorca-CE runs without it", _label(info), detail
    )
    return replace(info, status="refused", detail=detail)


def load_extensions(
    entries: Iterable[metadata.EntryPoint] | None = None,
    *,
    reserved_kinds: Iterable[str] = (),
) -> Extensions:
    """The CE defaults with every acceptable plugin of the group added.

    entries replaces the installed entry points (tests); reserved_kinds are
    the channel kind names CE ships, which no plugin may take. Never raises
    for a plugin: a refused one is logged and listed with its reason.
    """
    found = metadata.entry_points(group=GROUP) if entries is None else entries
    extensions = Extensions.community()
    owners: dict[str, str] = {}
    infos: list[PluginInfo] = []
    reserved = tuple(reserved_kinds)
    for entry in sorted(found, key=lambda item: item.name):
        package, version = _describe(entry)
        info = PluginInfo(entry.name, package, version, None, "refused")
        if PLUGIN_NAME.fullmatch(entry.name) is None:
            infos.append(_refuse(info, "its name is not 1 to 40 of a-z, 0-9, _ and -"))
            continue
        if any(item.name == entry.name for item in infos):
            infos.append(_refuse(info, "another plugin has the same name"))
            continue
        try:
            plugin = entry.load()
        except SystemExit:
            # sys.exit() or argparse at import must not stop Checkorca.
            infos.append(_refuse(info, "it exited during import (SystemExit)"))
            continue
        except Exception as error:
            infos.append(
                _refuse(info, f"it cannot be imported ({type(error).__name__})")
            )
            continue
        level = _level(plugin)
        info = replace(info, extension_api_level=level)
        if level != EXTENSION_API_LEVEL:
            wanted = "no level" if level is None else f"level {level}"
            infos.append(
                _refuse(
                    info,
                    f"it was built for extension API {wanted}; this is level "
                    f"{EXTENSION_API_LEVEL}",
                )
            )
            continue
        register: Callable[[PluginRegistry], object] | None = getattr(
            plugin, "register", None
        )
        if not callable(register):
            infos.append(_refuse(info, "it has no register(registry)"))
            continue
        registry = PluginRegistry(entry.name)
        try:
            register(registry)
            pages = {page.id for item in infos for page in item.ui_extensions}
            again = sorted(pages & {page.id for page in registry.ui_extensions})
            if again or len(registry.ui_extensions) != len(
                {page.id for page in registry.ui_extensions}
            ):
                raise PluginConflict(
                    f"UI extension {', '.join(again) or 'id'} is added twice"
                )
            extensions = _merge(extensions, registry, owners, reserved)
        except PluginConflict as error:
            infos.append(_refuse(info, str(error)))
            continue
        except SystemExit:
            infos.append(_refuse(info, "its register() exited (SystemExit)"))
            continue
        except Exception as error:
            infos.append(
                _refuse(info, f"its register() failed ({type(error).__name__})")
            )
            continue
        owners.update(dict.fromkeys(registry.single, entry.name))
        loaded = replace(
            info, status="loaded", ui_extensions=tuple(registry.ui_extensions)
        )
        logger.info(
            "plugin %s loaded at extension API level %d",
            _label(loaded),
            EXTENSION_API_LEVEL,
        )
        infos.append(loaded)
    return replace(extensions, plugins=tuple(infos))

"""The plugin loader (app/ext/loader.py): the checkorca.plugins group.

CE runs without plugins; the noop plugin loads through a real entry point; a
plugin built for another level, or broken, or in conflict with another, is
refused with one log line and CE keeps running on its defaults; the parts of
an accepted plugin reach the web app and the worker.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from importlib import metadata
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI

from app.access import AllowAllPolicy
from app.ext import EXTENSION_API_LEVEL
from app.ext.entitlements import CommunityEntitlements
from app.ext.loader import GROUP, Extensions, PluginRegistry, load_extensions
from app.ext.tickets import TicketSubscriber
from app.ext.ui import UiExtension
from app.main import create_app
from app.notify.dispatcher import NotificationQueue
from app.notify.registry import default_kinds
from app.settings import load_settings
from app.worker.loop import build_context
from helpers import running

LOG = "app.ext.loader"


@dataclass
class Entry:
    """An entry point of the group, as importlib.metadata gives it."""

    name: str
    plugin: object = None
    error: BaseException | None = None
    dist: Any = None
    value: str = "example_plugin:plugin"
    group: str = GROUP

    def load(self) -> object:
        if self.error is not None:
            raise self.error
        return self.plugin


@dataclass
class Plugin:
    """A plugin object: its level and what its register() does."""

    EXTENSION_API_LEVEL: object = EXTENSION_API_LEVEL
    parts: list[Any] = field(default_factory=list)

    def register(self, registry: PluginRegistry) -> None:
        for part in self.parts:
            part(registry)


class Edition:
    edition = "example"

    def allows(self, feature: str) -> bool:
        return feature == "example-feature"


class Retention:
    def plan(self, row: object, now: datetime) -> object:
        raise NotImplementedError


class Subscriber:
    name = "example"

    async def handle(self, event: object) -> None:
        return None


class Source:
    name = "example"

    async def poll(self, now: datetime) -> list[object]:
        return []


class Connector:
    kind = "imap"

    async def fetch(self, account: object, *, limit: int) -> list[object]:
        return []

    async def acknowledge(self, account: object, refs: object) -> None:
        return None


class Sink:
    name = "example"

    async def flip(self, event: object) -> None:
        return None


class Kind:
    name = "pager"
    secret_label = "Pager key"
    secret_targets = ()
    url_key = None

    def check_config(self, config: Any, *, has_secret: bool) -> dict[str, Any]:
        return dict(config)

    async def send(self, config: Any, secret: Any, message: Any, outbound: Any) -> None:
        return None


def is_community(extensions: Extensions) -> bool:
    """Every part is the CE default (the plugins list aside)."""
    ce = Extensions.community()
    singles = (
        "access_policy",
        "audit_sink",
        "escalation_policy",
        "suppression",
        "pack_source",
        "retention_policy",
        "entitlements",
    )
    same_types = all(
        type(getattr(extensions, name)) is type(getattr(ce, name)) for name in singles
    )
    empty = (
        extensions.auth_providers,
        extensions.ticket_sinks,
        extensions.event_subscribers,
        tuple(extensions.channel_kinds),
        extensions.result_sources,
        extensions.routers,
    )
    return (
        same_types
        and all(item == () for item in empty)
        and extensions.mailbox_connector is None
        and extensions.report_renderer is None
        and extensions.edition == "community"
    )


def test_ce_runs_without_plugins(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=LOG):
        extensions = load_extensions([])
    assert is_community(extensions) and extensions.plugins == ()
    assert extensions.edition == "community"
    assert isinstance(extensions.access_policy, AllowAllPolicy)
    assert isinstance(extensions.entitlements, CommunityEntitlements)
    assert caplog.records == []


def test_the_installed_group_is_read_by_default() -> None:
    """A source checkout installs no plugin: the group is empty."""
    assert list(metadata.entry_points(group=GROUP)) == []
    assert load_extensions().plugins == ()


def test_the_noop_plugin_loads_through_a_real_entry_point(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entry = metadata.EntryPoint(
        name="noop", value="tests.plugins.noop_plugin", group=GROUP
    )
    with caplog.at_level(logging.INFO, logger=LOG):
        extensions = load_extensions([entry])
    (plugin,) = extensions.plugins
    assert (plugin.name, plugin.status, plugin.extension_api_level) == (
        "noop",
        "loaded",
        1,
    )
    assert plugin.detail is None
    assert (
        "plugin noop (unknown package) loaded at extension API level 1" in caplog.text
    )
    # It adds nothing: everything else is CE.
    assert is_community(extensions)


@pytest.mark.parametrize("level", [2, 0, "1", None])
def test_a_plugin_of_another_level_is_refused(
    level: object, caplog: pytest.LogCaptureFixture
) -> None:
    called: list[str] = []
    plugin = Plugin(EXTENSION_API_LEVEL=level, parts=[lambda r: called.append("x")])
    with caplog.at_level(logging.ERROR, logger=LOG):
        extensions = load_extensions([Entry("future", plugin)])
    (info,) = extensions.plugins
    assert info.status == "refused"
    assert called == []
    wanted = f"level {level}" if type(level) is int else "no level"
    assert info.detail == (
        f"it was built for extension API {wanted}; this is level {EXTENSION_API_LEVEL}"
    )
    (line,) = caplog.records
    assert line.levelno == logging.ERROR
    assert line.getMessage() == (
        f"plugin future (unknown package) refused: {info.detail}; "
        "Checkorca-CE runs without it"
    )
    assert is_community(extensions)


def test_a_newer_plugin_next_to_a_good_one_leaves_the_good_one_loaded() -> None:
    good = Plugin(parts=[lambda r: r.set_entitlements(Edition())])
    newer = Plugin(EXTENSION_API_LEVEL=2, parts=[lambda r: r.set_access_policy(None)])
    extensions = load_extensions([Entry("newer", newer), Entry("good", good)])
    assert [(p.name, p.status) for p in extensions.plugins] == [
        ("good", "loaded"),
        ("newer", "refused"),
    ]
    assert extensions.edition == "example"
    assert isinstance(extensions.access_policy, AllowAllPolicy)


def fail(registry: PluginRegistry) -> None:
    registry.set_entitlements(Edition())
    raise RuntimeError("secret detail that must not be shown")


@pytest.mark.parametrize(
    ("entry", "detail"),
    [
        (
            Entry("broken", error=ImportError("x")),
            "it cannot be imported (ImportError)",
        ),
        (
            Entry("bare", object()),
            "it was built for extension API no level; this is level 1",
        ),
        (Entry("noregister", Plugin()), None),
        (Entry("fails", Plugin(parts=[fail])), "its register() failed (RuntimeError)"),
        (Entry("Bad Name", Plugin()), "its name is not 1 to 40 of a-z, 0-9, _ and -"),
        (
            Entry(
                "email", Plugin(parts=[lambda r: r.add_channel_kind(_named("email"))])
            ),
            "channel kind email already exists",
        ),
        (
            Entry("pop", Plugin(parts=[lambda r: r.set_mailbox_connector(_pop())])),
            "no inbox kind 'pop3' is polled",
        ),
        (
            Entry(
                "twice",
                Plugin(
                    parts=[
                        lambda r: r.set_entitlements(Edition()),
                        lambda r: r.set_entitlements(Edition()),
                    ]
                ),
            ),
            "entitlements is set twice",
        ),
        (
            Entry(
                "badpage",
                Plugin(parts=[lambda r: r.add_ui_extension(UiExtension("x", "", "/"))]),
            ),
            "its register() failed (ValueError)",
        ),
    ],
    ids=lambda item: item.name if isinstance(item, Entry) else "",
)
def test_a_broken_plugin_is_refused_and_ce_runs_on(
    entry: Entry, detail: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    if entry.name == "noregister":
        entry.plugin = type("NoRegister", (), {"EXTENSION_API_LEVEL": 1})()
        detail = "it has no register(registry)"
    with caplog.at_level(logging.ERROR, logger=LOG):
        extensions = load_extensions([entry], reserved_kinds=default_kinds())
    (info,) = extensions.plugins
    assert (info.status, info.detail) == ("refused", detail)
    assert "secret detail" not in caplog.text
    assert is_community(extensions)


def _named(name: str) -> Kind:
    kind = Kind()
    kind.name = name
    return kind


def _pop() -> Connector:
    connector = Connector()
    connector.kind = "pop3"
    return connector


def exit_now(registry: PluginRegistry) -> None:
    registry.set_entitlements(Edition())
    raise SystemExit(2)


@pytest.mark.parametrize(
    ("entry", "detail"),
    [
        (
            Entry("argv", error=SystemExit(2)),
            "it exited during import (SystemExit)",
        ),
        (
            Entry("quits", Plugin(parts=[exit_now])),
            "its register() exited (SystemExit)",
        ),
    ],
    ids=["import", "register"],
)
def test_a_plugin_that_exits_is_refused_and_ce_runs_on(
    entry: Entry, detail: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A plugin that parses sys.argv at import, or calls sys.exit() over a
    missing setting, must not stop Checkorca at start-up."""
    good = Entry(
        "zgood", Plugin(parts=[lambda r: r.add_event_subscriber(Subscriber())])
    )
    with caplog.at_level(logging.ERROR, logger=LOG):
        extensions = load_extensions([entry, good])
    assert [(p.name, p.status, p.detail) for p in extensions.plugins] == [
        (entry.name, "refused", detail),
        ("zgood", "loaded", None),
    ]
    assert extensions.edition == "community"
    assert [type(s) for s in extensions.event_subscribers] == [Subscriber]
    assert f"refused: {detail}; Checkorca-CE runs without it" in caplog.text


def test_keyboard_interrupt_still_stops_the_loader() -> None:
    with pytest.raises(KeyboardInterrupt):
        load_extensions([Entry("stop", error=KeyboardInterrupt())])


def test_a_part_set_by_two_plugins_goes_to_the_first() -> None:
    first = Plugin(parts=[lambda r: r.set_entitlements(Edition())])
    second = Plugin(parts=[lambda r: r.set_entitlements(CommunityEntitlements())])
    extensions = load_extensions([Entry("b-second", second), Entry("a-first", first)])
    assert [(p.name, p.status, p.detail) for p in extensions.plugins] == [
        ("a-first", "loaded", None),
        ("b-second", "refused", "entitlements is already set by plugin a-first"),
    ]
    assert extensions.edition == "example"


def test_the_same_name_twice_is_refused_the_second_time() -> None:
    extensions = load_extensions([Entry("dup", Plugin()), Entry("dup", Plugin())])
    assert [p.status for p in extensions.plugins] == ["loaded", "refused"]
    assert extensions.plugins[1].detail == "another plugin has the same name"


def test_a_ui_page_id_is_unique_over_all_plugins() -> None:
    page = UiExtension("reports", "Reports", "/api/v1/ext/a/reports.js")
    first = Plugin(parts=[lambda r: r.add_ui_extension(page)])
    second = Plugin(parts=[lambda r: r.add_ui_extension(page)])
    extensions = load_extensions([Entry("a", first), Entry("b", second)])
    assert extensions.plugins[0].ui_extensions == (page,)
    assert extensions.plugins[1].detail == "UI extension reports is added twice"


def full_plugin(router: APIRouter) -> Plugin:
    return Plugin(
        parts=[
            lambda r: r.set_entitlements(Edition()),
            lambda r: r.set_retention_policy(Retention()),
            lambda r: r.set_mailbox_connector(Connector()),
            lambda r: r.add_event_subscriber(Subscriber()),
            lambda r: r.add_result_source(Source()),
            lambda r: r.add_ticket_sink(Sink()),
            lambda r: r.add_channel_kind(Kind()),
            lambda r: r.add_api_router(router),
            lambda r: r.add_ui_extension(
                UiExtension("reports", "Reports", "/api/v1/ext/example/reports.js")
            ),
        ]
    )


async def test_the_parts_reach_the_web_app_and_the_worker() -> None:
    router = APIRouter()

    @router.get("/hello")
    async def hello() -> dict[str, str]:
        return {"hello": "plugin"}

    extensions = load_extensions(
        [Entry("example", full_plugin(router))], reserved_kinds=default_kinds()
    )
    (info,) = extensions.plugins
    assert info.status == "loaded", info.detail

    application: FastAPI = create_app(
        load_settings(), static_dir=None, extensions=extensions
    )
    services = application.state.services
    assert services.extensions is extensions
    assert set(services.channel_kinds) == {
        "email",
        "slack",
        "teams",
        "webhook",
        "pager",
    }
    async with running(application) as client:
        answer = await client.get("/api/v1/ext/example/hello")
    assert answer.json() == {"hello": "plugin"}

    context = build_context(load_settings(), extensions=extensions)
    try:
        assert isinstance(context.retention, Retention)
        assert isinstance(context.mailbox_connector, Connector)
        assert [type(s) for s in context.result_sources] == [Source]
        assert "pager" in context.kinds
        kinds = [type(s) for s in context.subscribers]
        assert kinds == [NotificationQueue, TicketSubscriber, Subscriber]
    finally:
        await context.engine.dispose()


async def test_ce_web_app_and_worker_run_on_the_defaults() -> None:
    application = create_app(load_settings(), static_dir=None, extensions=Extensions())
    async with running(application) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/api/v1/ext/example/hello")).status_code == 404
    context = build_context(load_settings(), extensions=Extensions())
    try:
        assert [type(s) for s in context.subscribers] == [NotificationQueue]
        assert context.result_sources == ()
        assert context.mailbox_connector is None
    finally:
        await context.engine.dispose()

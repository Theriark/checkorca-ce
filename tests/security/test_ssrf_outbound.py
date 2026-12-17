"""C11-S checklist, SSRF per outbound kind: the webhook, Slack and Teams
channels (create, change and test), channels/check-url and the outbound
heartbeat, each through the app as it runs, not only the guard function
(tests/security/test_ssrf.py has the guard's own table).

Every kind refuses loopback, private, link-local and metadata addresses, the
IPv6 forms that carry them, the numeric spellings a resolver turns into
them, a name whose DNS answer is private, the control characters of #45
(CVE-2026-116566), and follows no redirect. The SMTP relay of an e-mail
channel is not filtered by design (docs/security.md): only admins can set
it, which is asserted here. The IMAP host of an inbox is held to the never
set only (C11-S finding 1, fixed): private mail servers stay allowed. Names
and addresses are synthetic or documentation values; no request leaves the
machine.
"""

import logging
import socket
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI

from app.db.models import AppUser
from app.main import create_app
from app.ops import heartbeat as heartbeat_module
from app.ops.heartbeat import external_heartbeat
from app.settings import load_settings
from app.worker.loop import WorkerContext
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    URL_CANARY,
    FakeClock,
    HttpCapture,
    another_browser,
    running,
    sign_in,
)

URL_KINDS = ("webhook", "slack", "teams")
# URLs no outbound kind may call, with the words of the refusal. The numeric
# host spellings are names to urlsplit; the system resolver turns them into
# 127.0.0.1, and the guard checks what it resolved.
REFUSED = [
    ("http://127.0.0.1/hook", "loopback"),
    ("http://localhost/hook", "loopback"),
    ("http://127.1/hook", "loopback"),
    ("http://2130706433/hook", "loopback"),
    ("http://0x7f000001/hook", "loopback"),
    ("http://0177.0.0.1/hook", "loopback"),
    ("http://[::1]/hook", "loopback"),
    ("http://0.0.0.0/hook", "unspecified"),
    ("http://10.0.0.5/hook", "private"),
    ("http://172.16.4.2/hook", "private"),
    ("https://192.168.1.20/hook", "private"),
    ("http://[fd00::5]/hook", "private"),
    ("http://100.64.0.1/hook", "not public"),
    ("http://169.254.0.1/hook", "link-local"),
    ("http://[fe80::1]/hook", "link-local"),
    ("http://169.254.169.254/latest/meta-data/", "metadata"),
    ("http://169.254.170.2/v2/credentials", "metadata"),
    ("http://100.100.100.200/latest/meta-data/", "metadata"),
    ("http://168.63.129.16/machine", "metadata"),
    ("http://[fd00:ec2::254]/latest/meta-data/", "metadata"),
    # IPv6 forms that carry an IPv4 address: mapped, SIIT, IPv4-compatible,
    # 6to4 and NAT64.
    ("http://[::ffff:127.0.0.1]/hook", "inside an IPv6 address"),
    ("http://[::ffff:0:a00:5]/hook", "inside an IPv6 address"),
    ("http://[::a9fe:a9fe]/hook", "inside an IPv6 address"),
    ("http://[2002:a9fe:a9fe::]/hook", "inside an IPv6 address"),
    ("http://[64:ff9b::a9fe:a9fe]/hook", "inside an IPv6 address"),
    ("http://[fd00:ec2::254%251]/hook", "zone"),
    # The control characters of #45 and their neighbours.
    ("http://localhost\x00.example.com/hook", "control characters"),
    ("http://hooks.example.com\x00@127.0.0.1/hook", "control characters"),
    ("http://hooks.example.com/\r\nX-Injected: 1", "control characters"),
    ("http://hooks.exa\tmple.com/hook", "control characters"),
    ("http://hooks.example.com\x1b/hook", "control characters"),
    ("http://hooks.example.com/ hook", "control characters"),
    ("http://hoöks.example.com/hook", "punycode"),
    ("ftp://hooks.example.com/hook", "http"),
    ("file:///etc/passwd", "http"),
    ("http://user:secret@hooks.example.com/hook", "user name or password"),
]
REFUSED_IDS = [url.encode("unicode_escape").decode()[:48] for url, _ in REFUSED]


@pytest.fixture
def fake_dns(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """socket.getaddrinfo answers from a table for the example names (the
    event loop's resolver calls it); every other name is asked as usual."""
    table: dict[str, str] = {}
    real = socket.getaddrinfo

    def answer(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name in table:
            return real(table[name], port, *args, **kwargs)
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", answer)
    yield table


def outbound_app(clock: FakeClock, **settings: Any) -> FastAPI:
    return create_app(load_settings(**settings), static_dir=None, clock=clock)


async def url_channel(
    client: httpx.AsyncClient, csrf: str, kind: str, url: str
) -> httpx.Response:
    return await client.post(
        "/api/v1/channels",
        json={"kind": kind, "label": "Ops hook", "config": {"url": url}},
        headers={CSRF_HEADER: csrf},
    )


def heartbeat_context(url: str, **settings: Any) -> WorkerContext:
    """What external_heartbeat reads of the worker context: the settings."""
    return cast(
        WorkerContext,
        SimpleNamespace(settings=load_settings(external_heartbeat_url=url, **settings)),
    )


@pytest.mark.parametrize(("url", "words"), REFUSED, ids=REFUSED_IDS)
async def test_every_url_kind_refuses_the_target(
    client: httpx.AsyncClient, admin: AppUser, url: str, words: str
) -> None:
    """Create and change: 422 with a readable reason, nothing stored."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    for kind in URL_KINDS:
        created = await url_channel(client, csrf, kind, url)
        assert created.status_code == 422, (kind, created.text)
        assert words.lower() in created.json()["detail"].lower(), created.text
        assert "/hook" not in created.json()["detail"]
        assert "meta-data" not in created.json()["detail"]
    assert (await client.get("/api/v1/channels")).json()["items"] == []


@pytest.mark.parametrize(("url", "words"), REFUSED, ids=REFUSED_IDS)
async def test_check_url_refuses_the_target(
    client: httpx.AsyncClient, admin: AppUser, url: str, words: str
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    checked = await client.post(
        "/api/v1/channels/check-url", json={"url": url}, headers={CSRF_HEADER: csrf}
    )
    assert checked.status_code == 422, checked.text
    assert words.lower() in checked.json()["detail"].lower()


@pytest.mark.parametrize(("url", "words"), REFUSED, ids=REFUSED_IDS)
async def test_the_heartbeat_refuses_the_target(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    url: str,
    words: str,
) -> None:
    """The dead-man GET never leaves; one warning names the reason, never the
    path of the URL."""

    async def no_request(*args: object, **kwargs: object) -> None:
        pytest.fail("the heartbeat sent a request")

    monkeypatch.setattr(heartbeat_module, "deliver", no_request)
    caplog.set_level(logging.WARNING, logger="app.ops.heartbeat")
    await external_heartbeat(heartbeat_context(url), FakeClock().now())
    [record] = caplog.records
    assert "refused" in record.getMessage()
    assert words.lower() in record.getMessage().lower()
    assert "/hook" not in record.getMessage()


async def test_the_never_set_stays_refused_under_both_settings(
    clock: FakeClock, admin: AppUser
) -> None:
    """ALLOW_PRIVATE_TARGETS and OUTBOUND_ALLOWED_HOSTS open private
    targets, never link-local or metadata addresses, for every kind."""
    application = outbound_app(
        clock,
        allow_private_targets=True,
        outbound_allowed_hosts="169.254.169.254,168.63.129.16",
    )
    never = [
        "http://169.254.169.254/latest/meta-data/",
        "http://168.63.129.16/machine",
        "http://[fe80::1]/hook",
        "http://[::ffff:169.254.169.254]/hook",
        "http://[64:ff9b::a9fe:a9fe]/hook",
    ]
    async with running(application) as api:
        csrf = await sign_in(api, ADMIN_EMAIL, ADMIN_PASSWORD)
        for url in never:
            for kind in URL_KINDS:
                created = await url_channel(api, csrf, kind, url)
                assert created.status_code == 422, (kind, url, created.text)
                assert "never called" in created.json()["detail"]
            checked = await api.post(
                "/api/v1/channels/check-url",
                json={"url": url},
                headers={CSRF_HEADER: csrf},
            )
            assert checked.status_code == 422
    for url in never:
        context = heartbeat_context(
            url,
            allow_private_targets=True,
            outbound_allowed_hosts="169.254.169.254,168.63.129.16",
        )
        await external_heartbeat(context, clock.now())


async def test_a_name_that_resolves_privately_is_refused_everywhere(
    client: httpx.AsyncClient,
    admin: AppUser,
    fake_dns: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_dns["internal.example.com"] = "10.0.0.7"
    fake_dns["meta.example.com"] = "169.254.169.254"
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    for name, words in (
        ("internal.example.com", "resolves to 10.0.0.7, a private address"),
        ("meta.example.com", "resolves to 169.254.169.254, a cloud metadata"),
    ):
        url = f"https://{name}/hook"
        for kind in URL_KINDS:
            created = await url_channel(client, csrf, kind, url)
            assert created.status_code == 422
            assert words in created.json()["detail"]
        checked = await client.post(
            "/api/v1/channels/check-url", json={"url": url}, headers={CSRF_HEADER: csrf}
        )
        assert words in checked.json()["detail"]
        caplog.clear()
        await external_heartbeat(heartbeat_context(url), FakeClock().now())
        assert words in caplog.text


async def test_a_dns_answer_that_turns_private_after_storing_is_refused_on_send(
    clock: FakeClock, admin: AppUser, fake_dns: dict[str, str]
) -> None:
    """DNS rebinding: the channel was stored while its name answered a
    public address; on the test (and on every send) the name is resolved
    and checked again, and the new private answer is never called."""
    application = outbound_app(clock)
    fake_dns["rebind.example.com"] = "93.184.215.14"
    async with running(application) as api:
        csrf = await sign_in(api, ADMIN_EMAIL, ADMIN_PASSWORD)
        ids = []
        for kind in URL_KINDS:
            created = await url_channel(
                api, csrf, kind, "https://rebind.example.com" + URL_CANARY
            )
            assert created.status_code == 201, created.text
            ids.append(created.json()["id"])
        fake_dns["rebind.example.com"] = "127.0.0.1"
        for channel_id in ids:
            tested = await api.post(
                f"/api/v1/channels/{channel_id}/test", headers={CSRF_HEADER: csrf}
            )
            # The test checks the stored target first: a 422 problem.
            assert tested.status_code == 422, tested.text
            detail = tested.json()["detail"]
            assert "resolves to 127.0.0.1, a loopback address" in detail
            assert URL_CANARY not in tested.text


def redirect_to(location: str) -> bytes:
    return (
        "HTTP/1.1 302 Found\r\n"
        f"Location: {location}\r\n"
        "Content-Length: 0\r\nConnection: close\r\n\r\n"
    ).encode()


async def test_no_kind_follows_a_redirect(clock: FakeClock, admin: AppUser) -> None:
    """A 3xx is a failed delivery: the Location (here a metadata address) is
    never requested, for each URL kind and the heartbeat."""
    capture = HttpCapture([redirect_to("http://169.254.169.254/latest/meta-data/")])
    await capture.start()
    try:
        application = outbound_app(clock, outbound_allowed_hosts="127.0.0.1")
        async with running(application) as api:
            csrf = await sign_in(api, ADMIN_EMAIL, ADMIN_PASSWORD)
            for kind in URL_KINDS:
                created = await url_channel(api, csrf, kind, capture.url)
                assert created.status_code == 201, created.text
                tested = await api.post(
                    f"/api/v1/channels/{created.json()['id']}/test",
                    headers={CSRF_HEADER: csrf},
                )
                assert tested.json() == {
                    "ok": False,
                    "detail": "The target answered 302 and redirects are not followed.",
                }
        context = heartbeat_context(capture.url, outbound_allowed_hosts="127.0.0.1")
        await external_heartbeat(context, clock.now())
        # One request per kind and one heartbeat, each to the capture only.
        assert len(capture.requests) == len(URL_KINDS) + 1
        assert all(URL_CANARY in request.line for request in capture.requests)
    finally:
        await capture.stop()


# ---- The SMTP relay of an e-mail channel: admin-only by design ----

EMAIL_CHANNEL = {
    "kind": "email",
    "label": "Night relay",
    "config": {
        "host": "10.0.0.25",
        "port": 25,
        "starttls": False,
        "from_address": "checkorca@example.com",
        "to": ["ops@example.com"],
    },
}


async def test_only_an_admin_sets_or_changes_a_relay(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, technician: AppUser
) -> None:
    """The relay host is not filtered (an MSP's relay is often private, see
    docs/security.md), so who may set it is the control: admins only."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    created = await client.post(
        "/api/v1/channels", json=EMAIL_CHANNEL, headers={CSRF_HEADER: csrf}
    )
    assert created.status_code == 201, created.text
    path = f"/api/v1/channels/{created.json()['id']}"
    async with another_browser(app) as tech:
        tech_csrf = await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        headers = {CSRF_HEADER: tech_csrf}
        attempts = [
            await tech.post("/api/v1/channels", json=EMAIL_CHANNEL, headers=headers),
            await tech.patch(
                path, json={"config": {"host": "169.254.169.254"}}, headers=headers
            ),
            await tech.post(f"{path}/test", headers=headers),
            await tech.delete(path, headers=headers),
        ]
        assert [answer.status_code for answer in attempts] == [403] * 4
        # Technicians read the channel, never change where it sends.
        assert (await tech.get(path)).json()["config"]["host"] == "10.0.0.25"


@pytest.mark.parametrize(
    "host",
    ["relay.example.com\r\nRCPT TO:<x@example.net>", "relay\x00.example.com", "a b"],
)
async def test_a_relay_host_with_control_characters_is_refused(
    client: httpx.AsyncClient, admin: AppUser, host: str
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    body = EMAIL_CHANNEL | {"config": EMAIL_CHANNEL["config"] | {"host": host}}  # type: ignore[operator]
    created = await client.post(
        "/api/v1/channels", json=body, headers={CSRF_HEADER: csrf}
    )
    assert created.status_code == 422
    assert created.json()["errors"][0]["field"] == "body.config.host"


# ---- The IMAP host of an inbox ----

IMAP_SETTINGS = {
    "port": 80,
    "username": "alerts@example.com",
    "password": "Synthetic-imap-0000",
    "tls": False,
}
# Hosts in the never set, in the spellings an inbox may be given, with the
# address and the reason the refusal names.
IMAP_NEVER = [
    ("169.254.169.254", "169.254.169.254 is a cloud metadata address"),
    ("fd00:ec2::254", "fd00:ec2::254 is a cloud metadata address"),
    ("169.254.0.1", "169.254.0.1 is a link-local address"),
    ("fe80::1", "fe80::1 is a link-local address"),
    (
        "::ffff:169.254.169.254",
        "::ffff:169.254.169.254 is a cloud metadata address inside an IPv6 address",
    ),
    ("2852039166", "2852039166 resolves to 169.254.169.254, a cloud metadata address"),
]


def imap_inbox(host: str) -> dict[str, object]:
    return {
        "kind": "imap",
        "label": "Alerts mailbox",
        "imap": {"host": host, **IMAP_SETTINGS},
    }


def assert_never_refused(answer: httpx.Response, words: str) -> None:
    assert answer.status_code == 422, answer.text
    (error,) = answer.json()["errors"]
    assert error["field"] == "body.imap.host"
    assert words in error["message"]
    assert "never connects to a link-local or metadata address" in error["message"]
    assert IMAP_SETTINGS["password"] not in answer.text


@pytest.mark.parametrize(("host", "words"), IMAP_NEVER)
async def test_an_imap_inbox_never_names_a_link_local_or_metadata_host(
    client: httpx.AsyncClient, technician: AppUser, host: str, words: str
) -> None:
    """The never set of the SSRF guard (docs/security.md) holds for the IMAP
    poller too (C11-S finding 1): a technician can create an IMAP inbox, and
    the worker opens a TCP connection to its host every poll. A literal
    address of the set is refused when the inbox is created or changed; a
    name is checked by the poller before it connects (tests/ingest/
    test_imap.py)."""
    csrf = await sign_in(client, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
    headers = {CSRF_HEADER: csrf}
    created = await client.post(
        "/api/v1/inboxes", json=imap_inbox(host), headers=headers
    )
    assert_never_refused(created, words)
    kept = await client.post(
        "/api/v1/inboxes", json=imap_inbox("10.0.0.25"), headers=headers
    )
    assert kept.status_code == 201, kept.text
    changed = await client.patch(
        f"/api/v1/inboxes/{kept.json()['id']}",
        json={"imap": {"host": host, "password": "Synthetic-imap-0000"}},
        headers=headers,
    )
    assert_never_refused(changed, words)
    stored = await client.get(f"/api/v1/inboxes/{kept.json()['id']}")
    assert stored.json()["imap"]["host"] == "10.0.0.25"


@pytest.mark.parametrize(
    "host", ["10.0.0.25", "192.168.1.5", "172.16.0.9", "fd12:3456::7", "127.0.0.1"]
)
async def test_an_imap_inbox_may_name_a_private_mail_server(
    client: httpx.AsyncClient, technician: AppUser, host: str
) -> None:
    """Private addresses stay allowed: an MSP's own mail server."""
    csrf = await sign_in(client, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
    created = await client.post(
        "/api/v1/inboxes", json=imap_inbox(host), headers={CSRF_HEADER: csrf}
    )
    assert created.status_code == 201, created.text
    assert created.json()["imap"]["host"] == host

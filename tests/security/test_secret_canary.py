"""C11-S checklist, the secret canary: a unique canary in every secret, the
flows driven, and no canary in the logs, the API answers, the exports, the
digest, the notification bodies or the error answers.

The secrets: SECRET_KEY, FERNET_KEY, the database password (the real one of
DATABASE_URL, which CI sets; plus a canary password on an unreachable
database), METRICS_TOKEN, EXTERNAL_HEARTBEAT_URL, a webhook channel URL, a
relay password, an IMAP password, a webhook inbox token, API tokens, ping
tokens and a user's password. The flows: sign-in (also a wrong one),
channels and rules, inboxes, tokens, the dashboard scenario of helpers.py
(two nights, flips), a received mail, the dispatcher sending the
notifications to a capture server and a test SMTP relay, the outbound
heartbeat (sent, refused, failed), metrics, and error answers built to hold
a secret. Every log record of the run is formatted with the app's own
redaction (JsonFormatter with known_secrets) and searched too.
"""

import base64
import logging
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import AppUser
from app.evaluator.tick import evaluate_jobs
from app.logging import JsonFormatter, quiet_libraries
from app.main import create_app
from app.notify.dispatcher import dispatch_notifications
from app.ops.heartbeat import external_heartbeat
from app.settings import Settings, known_secrets, load_settings
from app.worker.loop import WorkerContext, build_context
from app.worker.parse import ParseHook
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    DATABASE_URL,
    MAIL_SECRET,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    FakeClock,
    HttpCapture,
    RelayCapture,
    add_user,
    another_browser,
    api_routes,
    build_scenario,
    deliver_mail,
    http_answer,
    running,
    sign_in,
    smtp_relay,
)

SECRET_KEY_CANARY = "Canary-secret-key-" + "k" * 30
FERNET_RAW = b"Canary-fernet-key-0123456789abcd"
FERNET_CANARY = base64.urlsafe_b64encode(FERNET_RAW).decode()
METRICS_CANARY = "Canary-metrics-" + "m" * 24
HEARTBEAT_PATH = "/dead-man/Canary-heartbeat-" + "h" * 16
WEBHOOK_PATH = "/services/Canary-webhook-" + "w" * 16
RELAY_CANARY = "Canary-relay-" + "r" * 20
IMAP_CANARY = "Canary-imap-" + "i" * 20
USER_PASSWORD_CANARY = "Canary-user-password-" + "u" * 12
WRONG_PASSWORD_CANARY = "Canary-wrong-password-" + "x" * 12
DB_PASSWORD_CANARY = "Canary-db-password-" + "d" * 16
DB_PASSWORD = make_url(DATABASE_URL).password
RELAY_USER = "alerts-relay"
assert len(FERNET_RAW) == 32


def canary_settings(**overrides: Any) -> Settings:
    return load_settings(
        secret_key=SECRET_KEY_CANARY,
        fernet_key=FERNET_CANARY,
        metrics_token=METRICS_CANARY,
        outbound_allowed_hosts="127.0.0.1",
        **overrides,
    )


def leaks(where: str, value: str, canaries: dict[str, str]) -> list[str]:
    return [
        f"{name} in {where}" for name, canary in canaries.items() if canary in value
    ]


async def all_get_answers(
    application: FastAPI,
    api: httpx.AsyncClient,
    ids: dict[str, str],
    headers: dict[str, str],
) -> dict[str, str]:
    """Every GET route of the API (read from the router), with the ids of
    the run filled in; the text of each answer."""
    answers: dict[str, str] = {}
    for route in api_routes(application):
        if route.method != "GET" or not route.path.startswith("/api/v1/"):
            continue
        if "/ping/" in route.path:
            continue
        path = route.path
        for name, value in ids.items():
            path = path.replace("{" + name + "}", value)
        if "{" in path:
            continue
        response = await api.get(path, headers=headers)
        answers[f"GET {route.path}"] = response.text
    return answers


@pytest.fixture
def records(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> pytest.LogCaptureFixture:
    """Every record at debug level, with the library levels the app sets in
    production (quiet_libraries: httpx, which the test client uses too, and
    aiosmtpd stay quiet); the levels come back after the test."""
    quiet = ("sqlalchemy", "httpx", "httpcore", "multipart", "python_multipart")
    for name in (*quiet, "mail.log"):
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "level", logger.level)
    caplog.set_level(logging.DEBUG)
    quiet_libraries()
    return caplog


async def test_no_canary_leaves_through_any_surface(
    db_engine: AsyncEngine,
    clock: FakeClock,
    records: pytest.LogCaptureFixture,
) -> None:
    settings = canary_settings()
    await add_user(db_engine, ADMIN_EMAIL, ADMIN_PASSWORD, "admin")
    await add_user(db_engine, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD, "technician")
    application = create_app(settings, static_dir=None, clock=clock)
    worker = build_context(settings, clock)
    capture = HttpCapture([http_answer(200)])
    await capture.start()
    relay = RelayCapture()
    canaries: dict[str, str] = {
        "SECRET_KEY": SECRET_KEY_CANARY,
        "FERNET_KEY": FERNET_CANARY,
        "METRICS_TOKEN": METRICS_CANARY,
        "heartbeat URL": HEARTBEAT_PATH,
        "webhook URL": WEBHOOK_PATH,
        "relay password": RELAY_CANARY,
        "IMAP password": IMAP_CANARY,
        "user password": USER_PASSWORD_CANARY,
        "wrong password": WRONG_PASSWORD_CANARY,
        "mail secret": MAIL_SECRET,
    }
    if DB_PASSWORD:
        canaries["database password"] = DB_PASSWORD
    surfaces: dict[str, str] = {}
    try:
        async with (
            smtp_relay(relay, login=(RELAY_USER, RELAY_CANARY)) as relay_port,
            running(application) as api,
        ):
            csrf = await sign_in(api, ADMIN_EMAIL, ADMIN_PASSWORD)
            headers = {CSRF_HEADER: csrf}
            # A wrong sign-in: the error answer and its audit event.
            async with another_browser(application) as stranger:
                wrong = await stranger.post(
                    "/api/v1/auth/login",
                    json={"email": TECHNICIAN_EMAIL, "password": WRONG_PASSWORD_CANARY},
                )
                surfaces["error: wrong sign-in"] = wrong.text
            # Channels: a webhook URL and a relay password, each with a rule.
            webhook = await api.post(
                "/api/v1/channels",
                json={
                    "kind": "webhook",
                    "label": "Ops hook",
                    "config": {"url": f"http://127.0.0.1:{capture.port}{WEBHOOK_PATH}"},
                },
                headers=headers,
            )
            assert webhook.status_code == 201, webhook.text
            email = await api.post(
                "/api/v1/channels",
                json={
                    "kind": "email",
                    "label": "Night relay",
                    "config": {
                        "host": "127.0.0.1",
                        "port": relay_port,
                        "starttls": False,
                        "username": RELAY_USER,
                        "from_address": "checkorca@example.com",
                        "to": ["ops@example.com"],
                    },
                    "secret": RELAY_CANARY,
                },
                headers=headers,
            )
            assert email.status_code == 201, email.text
            surfaces["answer: channel create"] = webhook.text + email.text
            for channel in (webhook.json(), email.json()):
                rule = await api.post(
                    "/api/v1/channel-rules",
                    json={
                        "channel_id": channel["id"],
                        "events": ["failing", "missed", "warning", "recovered"],
                    },
                    headers=headers,
                )
                assert rule.status_code == 201, rule.text
                tested = await api.post(
                    f"/api/v1/channels/{channel['id']}/test", headers=headers
                )
                assert tested.json()["ok"] is True, tested.text
                surfaces[f"answer: test of {channel['kind']}"] = tested.text
            # Inboxes: an IMAP password, a webhook inbox token.
            imap = await api.post(
                "/api/v1/inboxes",
                json={
                    "kind": "imap",
                    "label": "Shared alert mailbox",
                    "imap": {
                        "host": "imap.example.com",
                        "username": "alerts@example.com",
                        "password": IMAP_CANARY,
                    },
                },
                headers=headers,
            )
            assert imap.status_code == 201, imap.text
            surfaces["answer: imap inbox"] = imap.text
            hook_inbox = await api.post(
                "/api/v1/inboxes",
                json={"kind": "webhook", "label": "Hook"},
                headers=headers,
            )
            canaries["webhook inbox token"] = hook_inbox.json()["webhook_token"]
            rotated = await api.post(
                f"/api/v1/inboxes/{hook_inbox.json()['id']}/token", headers=headers
            )
            canaries["rotated inbox token"] = rotated.json()["webhook_token"]
            # API tokens, and a user with a password.
            read = await api.post(
                "/api/v1/tokens",
                json={"label": "Board", "scope": "read"},
                headers=headers,
            )
            canaries["read token"] = read.json()["token"]
            user = await api.post(
                "/api/v1/users",
                json={
                    "email": "new.tech@example.com",
                    "password": USER_PASSWORD_CANARY,
                    "role": "technician",
                },
                headers=headers,
            )
            assert user.status_code == 201
            surfaces["answer: user create"] = user.text
            # Error answers built to carry a secret back.
            bad_channel = await api.post(
                "/api/v1/channels",
                json={
                    "kind": "email",
                    "label": "x",
                    "config": {"host": RELAY_CANARY + "\n", "to": "not-a-list"},
                    "secret": RELAY_CANARY,
                },
                headers=headers,
            )
            surfaces["error: invalid channel"] = bad_channel.text
            refused = await api.post(
                "/api/v1/channels/check-url",
                json={"url": f"http://10.0.0.5{WEBHOOK_PATH}"},
                headers=headers,
            )
            surfaces["error: refused target"] = refused.text
            weak = await api.post(
                "/api/v1/users",
                json={"email": "x@example.com", "password": RELAY_CANARY[:5]},
                headers=headers,
            )
            surfaces["error: short password"] = weak.text
            unknown_token = await api.get(
                "/api/v1/clients",
                headers={"Authorization": f"Bearer {IMAP_CANARY}"},
            )
            surfaces["error: unknown token"] = unknown_token.text

            # Two nights of the dashboard scenario: flips, then notifications.
            async def tick() -> None:
                await evaluate_jobs(worker, clock.now())

            jobs = await build_scenario(api, csrf, clock, tick)
            for job in jobs.values():
                canaries[f"ping token {job['name']}"] = str(job["ping_url"]).rsplit(
                    "/", 1
                )[1]
            message_id = await deliver_mail(
                api, csrf, lambda: ParseHook()(worker, clock.now())
            )
            await dispatch_notifications(worker, clock.now())
            assert capture.requests, "no webhook notification was sent"
            assert len(relay.messages) >= 2, "no e-mail notification was sent"
            for number, request in enumerate(capture.requests):
                # The request line is the URL itself, the one place it goes.
                surfaces[f"notification webhook {number}"] = "\n".join(
                    request.headers
                ) + str(request.body)
            for number, (_, _, raw) in enumerate(relay.messages):
                surfaces[f"notification e-mail {number}"] = raw.decode(
                    "utf-8", "replace"
                )
            # Every GET of the API, as admin, as technician and with a token.
            ids = {
                "client_id": next(iter(jobs.values()))["client_id"],
                "job_id": next(iter(jobs.values()))["id"],
                "channel_id": webhook.json()["id"],
                "inbox_id": imap.json()["id"],
                "message_id": message_id,
                "pack_id": "generic-keywords",
            }
            for name, text_ in (
                await all_get_answers(application, api, ids, {})
            ).items():
                surfaces[f"admin {name}"] = text_
            bearer = {"Authorization": f"Bearer {canaries['read token']}"}
            async with another_browser(application) as tech:
                await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
                for name, text_ in (
                    await all_get_answers(application, tech, ids, {})
                ).items():
                    surfaces[f"technician {name}"] = text_
            async with another_browser(application) as script:
                for name, text_ in (
                    await all_get_answers(application, script, ids, bearer)
                ).items():
                    surfaces[f"read token {name}"] = text_
            preview = (await api.get("/api/v1/digest/preview")).json()
            assert preview["html"] and preview["text"]
            for export in (
                "/api/v1/exports/day.csv?date=2027-01-05",
                "/api/v1/exports/history.csv?from=2027-01-01&to=2027-01-06",
                f"/api/v1/clients/{ids['client_id']}/export.csv",
                "/api/v1/jobs/export.csv",
                "/api/v1/packs/generic-keywords/export",
            ):
                answer = await api.get(export)
                assert answer.status_code == 200, (export, answer.text)
                surfaces[f"export {export}"] = answer.text
            metrics = await api.get(
                "/metrics", headers={"Authorization": f"Bearer {METRICS_CANARY}"}
            )
            assert metrics.status_code == 200
            surfaces["metrics"] = metrics.text
        # The heartbeat: sent, refused (a private target), failed (closed).
        for url in (
            f"http://127.0.0.1:{capture.port}{HEARTBEAT_PATH}",
            f"http://10.0.0.5{HEARTBEAT_PATH}",
            f"http://127.0.0.1:1{HEARTBEAT_PATH}",
        ):
            context = cast(
                WorkerContext,
                SimpleNamespace(settings=canary_settings(external_heartbeat_url=url)),
            )
            await external_heartbeat(context, clock.now())
        assert any(HEARTBEAT_PATH in r.line for r in capture.requests)
    finally:
        await capture.stop()
        await worker.engine.dispose()
    async with db_engine.connect() as connection:
        audit = await connection.execute(text("SELECT details::text FROM audit_event"))
        surfaces["audit trail"] = "\n".join(str(row[0]) for row in audit)
        notes = await connection.execute(
            text("SELECT coalesce(error, '') FROM notification")
        )
        surfaces["notification errors"] = "\n".join(str(row[0]) for row in notes)
    # The logs: each record as the app writes it (redaction on), and its
    # raw message and extras for the secrets the redaction does not know.
    formatter = JsonFormatter(known_secrets(settings))
    surfaces["logs (formatted)"] = "\n".join(
        formatter.format(record) for record in records.records
    )
    surfaces["logs (raw)"] = "\n".join(
        record.getMessage() + str(vars(record)) for record in records.records
    )
    assert len(records.records) > 20
    # Every GET route answered for three principals, so nothing was missed.
    assert len(surfaces) > 100
    found = [
        hit
        for where, value in surfaces.items()
        for hit in leaks(where, value, canaries)
        # The mail secret is the message's own content: the stored message
        # itself (messages/{id}) may show it to signed-in users and readers.
        if not (hit.startswith("mail secret in") and "/messages/" in where)
        # A job's ping URL is shown to signed-in users by design (docs/auth.md),
        # never to an API token.
        and not (
            hit.startswith("ping token")
            and where.startswith(
                ("admin GET /api/v1/jobs", "technician GET /api/v1/jobs")
            )
        )
    ]
    assert found == [], "\n".join(found)


async def test_the_database_password_stays_out_of_errors_and_logs(
    clock: FakeClock, records: pytest.LogCaptureFixture
) -> None:
    """A database that refuses: the driver's errors repeat connection
    details, so the canary password must stay out of the answers (503, 500)
    and out of every log line as the app writes it."""
    url = f"postgresql+asyncpg://checkorca:{DB_PASSWORD_CANARY}@127.0.0.1:1/x"
    settings = canary_settings(database_url=url)
    application: FastAPI = create_app(settings, static_dir=None, clock=clock)
    async with running(application) as api:
        ready = await api.get("/readyz")
        login = await api.post(
            "/api/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
    assert ready.status_code == 503
    assert login.status_code == 500
    assert DB_PASSWORD_CANARY in known_secrets(settings)
    formatter = JsonFormatter(known_secrets(settings))
    written = "\n".join(formatter.format(record) for record in records.records)
    for answer in (ready.text, login.text, written):
        assert DB_PASSWORD_CANARY not in answer


async def test_a_secret_logged_by_mistake_is_redacted(
    records: pytest.LogCaptureFixture,
) -> None:
    """The second guard of D-6: should a line ever carry a process secret,
    the formatter writes [redacted]. Each of the settings' secrets, plain and
    JSON-escaped."""
    settings = canary_settings(
        database_url=f"postgresql+asyncpg://checkorca:{DB_PASSWORD_CANARY}@db/x",
        external_heartbeat_url="https://hb.example.com" + HEARTBEAT_PATH,
    )
    formatter = JsonFormatter(known_secrets(settings))
    secrets = [
        SECRET_KEY_CANARY,
        FERNET_CANARY,
        METRICS_CANARY,
        DB_PASSWORD_CANARY,
        "https://hb.example.com" + HEARTBEAT_PATH,
    ]
    for secret in secrets:
        record = logging.makeLogRecord(
            {"msg": "oops %s", "args": (secret,), "extra_value": secret}
        )
        line = formatter.format(record)
        assert secret not in line and "[redacted]" in line


@pytest.mark.xfail(
    strict=True,
    reason=(
        "C11-S finding 2: an inbox answers the last four characters of its "
        "IMAP password to technicians and read tokens"
    ),
)
async def test_no_part_of_an_imap_password_is_shown(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser
) -> None:
    """The channel answers show the mask only, because a password chosen by
    a person should not be narrowed down by readers (docs/security.md); the
    inbox answers still show its last four characters."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    created = await client.post(
        "/api/v1/inboxes",
        json={
            "kind": "imap",
            "label": "Shared alert mailbox",
            "imap": {
                "host": "imap.example.com",
                "username": "alerts@example.com",
                "password": IMAP_CANARY + "TAIL",
            },
        },
        headers={CSRF_HEADER: csrf},
    )
    assert created.status_code == 201
    created_token = await client.post(
        "/api/v1/tokens",
        json={"label": "Board", "scope": "read"},
        headers={CSRF_HEADER: csrf},
    )
    bearer = {"Authorization": f"Bearer {created_token.json()['token']}"}
    async with another_browser(app) as reader:
        shown = await reader.get("/api/v1/inboxes", headers=bearer)
    assert shown.status_code == 200
    assert "TAIL" not in shown.text

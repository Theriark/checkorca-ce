"""C11-S checklist, rate and resource limits: the body size of every route
(middleware BODY_LIMITS, declared and streamed), the upload caps, sign-in
rate limiting per client address, the pagination caps, and the CPU and
memory limits of the test bench child.

The SMTP listener's per-source rate, session cap, per-source session cap,
recipient cap, size caps and idle timeout are exercised against a real
listener in tests/ingest/test_smtp.py; test_the_smtp_limits_are_the_documented_ones
pins their values here so a change shows up in this review's checklist.
"""

import math
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.api import middleware
from app.api.middleware import BODY_LIMIT_PREFIXES, BODY_LIMITS, MAX_API_BODY
from app.api.pagination import MAX_CURSOR_LENGTH, MAX_LIMIT
from app.api.v1.jobs_csv import MAX_IMPORT_BYTES
from app.db.models import AppUser
from app.ingest import smtp
from app.ingest.store import MAX_MESSAGE_BYTES
from app.main import LOGIN_RATE, create_app
from app.parsers import bench
from app.security.sessions import UNSAFE_METHODS
from app.settings import load_settings
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    DATABASE_URL,
    TEST_FERNET_KEY,
    TEST_SECRET_KEY,
    FakeClock,
    api_routes,
    sign_in,
)


def build_app() -> FastAPI:
    settings = load_settings(
        secret_key=TEST_SECRET_KEY,
        fernet_key=TEST_FERNET_KEY,
        database_url=DATABASE_URL,
    )
    return create_app(settings, static_dir=None)


APP = build_app()
ROUTES = api_routes(APP)
UNSAFE_API = sorted(
    {
        (route.method, route.path)
        for route in ROUTES
        if route.method in UNSAFE_METHODS and route.path.startswith("/api/")
    }
)


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _: str(uuid.uuid4()), path)


def test_every_body_limit_names_a_route_that_exists() -> None:
    """A stale entry would leave its route at a limit nobody chose."""
    paths = {path for _, path in UNSAFE_API}
    for path in BODY_LIMITS:
        assert path in paths, path
    for prefix, _ in BODY_LIMIT_PREFIXES:
        assert any(path.startswith(prefix) for path in paths), prefix
    # The larger limits are the files the routes take, plus framing.
    assert BODY_LIMITS["/api/v1/messages/upload"] > MAX_MESSAGE_BYTES
    assert BODY_LIMITS["/api/v1/jobs/import.csv"] > MAX_IMPORT_BYTES
    assert dict(BODY_LIMIT_PREFIXES)["/api/v1/ingest/email/"] == MAX_MESSAGE_BYTES
    assert MAX_API_BODY == 64 * 1024


@pytest.mark.parametrize(("method", "path"), UNSAFE_API)
async def test_a_declared_body_past_the_route_limit_answers_413(
    client: httpx.AsyncClient, method: str, path: str
) -> None:
    """Refused from the Content-Length alone, before any credential is read
    or any byte of the body: sign-in and the ingest routes are anonymous."""
    url = concrete(path)
    limit = middleware.body_limit(url, MAX_API_BODY)
    response = await client.request(
        method,
        url,
        content=b"",
        headers={"Content-Length": str(limit + 1), "Content-Type": "application/json"},
    )
    assert response.status_code == 413, response.text
    assert str(limit) in response.json()["detail"]


async def stream(
    total: int, chunk: int = 64 * 1024, head: bytes = b""
) -> AsyncIterator[bytes]:
    """total bytes in chunks, the first of them head (a multipart part
    header, so the form parser keeps reading a file)."""
    if head:
        yield head
    sent = len(head)
    while sent < total:
        part = min(chunk, total - sent)
        sent += part
        yield b"x" * part


MULTIPART = "multipart/form-data; boundary=c11s"
PART_HEAD = (
    b"--c11s\r\n"
    b'Content-Disposition: form-data; name="file"; filename="big.bin"\r\n'
    b"Content-Type: application/octet-stream\r\n\r\n"
)


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/api/v1/clients", "application/json"),
        ("/api/v1/auth/login", "application/json"),
        ("/api/v1/packs/test", "application/json"),
        ("/api/v1/messages/upload", MULTIPART),
        ("/api/v1/jobs/import.csv", MULTIPART),
        ("/api/v1/packs/import", MULTIPART),
    ],
)
async def test_a_streamed_body_without_a_length_is_cut_at_the_limit(
    client: httpx.AsyncClient, admin: AppUser, path: str, kind: str
) -> None:
    """A chunked body declares no length: the middleware counts the bytes
    as they arrive and stops at the route's limit."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    limit = middleware.body_limit(path, MAX_API_BODY)
    response = await client.post(
        path,
        content=stream(limit + 1, head=PART_HEAD if kind == MULTIPART else b""),
        headers={CSRF_HEADER: csrf, "Content-Type": kind},
    )
    assert response.status_code == 413, response.text


async def test_the_upload_caps_hold_inside_the_framing_allowance(
    client: httpx.AsyncClient, admin: AppUser
) -> None:
    """The route limits leave 16 KiB for multipart framing; a file one byte
    over its own cap is still refused by the route."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    headers = {CSRF_HEADER: csrf}
    inbox = await client.post(
        "/api/v1/inboxes", json={"kind": "upload", "label": "Drop"}, headers=headers
    )
    assert inbox.status_code == 201, inbox.text
    eml = await client.post(
        "/api/v1/messages/upload",
        files={"file": ("big.eml", b"x" * (MAX_MESSAGE_BYTES + 1), "message/rfc822")},
        data={"inbox_id": inbox.json()["id"]},
        headers=headers,
    )
    assert eml.status_code == 413, eml.text
    csv = await client.post(
        "/api/v1/jobs/import.csv",
        files={"file": ("jobs.csv", b"x" * (MAX_IMPORT_BYTES + 1), "text/csv")},
        headers=headers,
    )
    assert csv.status_code in {413, 422}, csv.text
    assert str(MAX_IMPORT_BYTES) in csv.text


def address_client(app: FastAPI, address: str) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, client=(address, 40000))
    return httpx.AsyncClient(transport=transport, base_url="https://test")


async def test_sign_in_is_limited_per_address_whatever_x_forwarded_for_says(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, clock: FakeClock
) -> None:
    capacity, seconds = LOGIN_RATE
    body = {"email": ADMIN_EMAIL, "password": "Wrong-0000-0000"}
    async with (
        address_client(app, "203.0.113.5") as first,
        address_client(app, "198.51.100.7") as second,
    ):
        answers = [
            (
                await first.post(
                    "/api/v1/auth/login", json={**body, "email": f"n{i}@example.com"}
                )
            ).status_code
            for i in range(capacity)
        ]
        assert answers == [401] * capacity
        limited = await first.post("/api/v1/auth/login", json=body)
        assert limited.status_code == 429
        assert int(limited.headers["retry-after"]) == math.ceil(seconds / capacity)
        # The client picks X-Forwarded-For; the app never reads it.
        spoofed = await first.post(
            "/api/v1/auth/login",
            json=body,
            headers={"X-Forwarded-For": "192.0.2.44", "X-Real-IP": "192.0.2.45"},
        )
        assert spoofed.status_code == 429
        # First run shares the bucket.
        assert (
            await first.post("/api/v1/auth/first-run", json=body)
        ).status_code == 429
        # Another address has its own bucket.
        assert (
            await second.post(
                "/api/v1/auth/login",
                json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            )
        ).status_code == 200
        # One attempt comes back after seconds / capacity.
        clock.advance(seconds=seconds / capacity)
        assert (await first.post("/api/v1/auth/login", json=body)).status_code == 401
        assert (await first.post("/api/v1/auth/login", json=body)).status_code == 429


def list_routes() -> list[str]:
    """Every GET route of the API that pages with limit and cursor."""
    paths = APP.openapi()["paths"]
    found = []
    for path, operations in paths.items():
        names = {
            parameter["name"]
            for parameter in operations.get("get", {}).get("parameters", [])
        }
        if "limit" in names:
            found.append(path)
    return sorted(found)


LISTS = list_routes()


def test_the_lists_are_found() -> None:
    assert "/api/v1/users" in LISTS and "/api/v1/tokens" in LISTS
    assert len(LISTS) >= 10


@pytest.mark.parametrize("path", LISTS)
async def test_every_list_caps_its_page_size_and_cursor(
    client: httpx.AsyncClient, admin: AppUser, path: str
) -> None:
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    url = concrete(path)
    for params in (
        {"limit": str(MAX_LIMIT + 1)},
        {"limit": "0"},
        {"limit": "-1"},
        {"limit": "1" + "0" * 30},
        {"cursor": "a" * (MAX_CURSOR_LENGTH + 1)},
    ):
        response = await client.get(url, params=params)
        assert response.status_code == 422, (params, response.text)
    at_cap = await client.get(url, params={"limit": str(MAX_LIMIT)})
    assert at_cap.status_code != 422, at_cap.text


def test_the_smtp_limits_are_the_documented_ones() -> None:
    """docs/ingest.md and docs/security.md: 60 messages a minute per source,
    20 sessions, 3 per source, 20 recipients, 10 unknown recipients, 30 s
    idle, 5 MB per message."""
    assert smtp.SOURCE_RATE == (60, 60.0)
    assert smtp.MAX_SESSIONS == 20
    assert smtp.MAX_SESSIONS_PER_SOURCE == 3
    assert smtp.MAX_RECIPIENTS == 20
    assert smtp.MAX_UNKNOWN_RECIPIENTS == 10
    assert smtp.TIMEOUT_SECONDS == 30.0
    assert smtp.MAX_MESSAGE_BYTES == 5 * 1024 * 1024


def test_the_bench_child_runs_under_its_cpu_and_memory_limits() -> None:
    """The limits as the child sets them on itself (never on this process)."""
    probe = (
        "import resource\n"
        "from app.parsers.bench import limit_resources\n"
        "limit_resources()\n"
        "print(resource.getrlimit(resource.RLIMIT_CPU)[0],"
        " resource.getrlimit(resource.RLIMIT_AS)[0])\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    cpu, memory = map(int, done.stdout.split())
    assert cpu == bench.CPU_SECONDS == 20
    assert memory == bench.MEMORY_BYTES == 64 * 1024 * 1024


def test_a_child_that_eats_memory_is_stopped_by_its_limit() -> None:
    probe = (
        "from app.parsers.bench import limit_resources\n"
        "limit_resources()\n"
        "block = bytearray(128 * 1024 * 1024)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60
    )
    assert done.returncode != 0
    assert "MemoryError" in done.stderr

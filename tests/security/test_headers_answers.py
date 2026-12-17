"""C11-S checklist, security headers on HTML, API and error answers.

Every answer the app gives, the web app's HTML, JSON and CSV of the API and
every kind of error (401, 403, 404, 405, 413, 422, 423, 429, 500), carries
the policy of app/security/headers.py exactly once: CSP with frame-ancestors
'none', X-Frame-Options DENY, nosniff and no-referrer. HSTS only when
BASE_URL is https. Every /api/ answer, authenticated ones above all, is
no-store; index.html is no-cache. A route cannot replace these headers.
tests/security/test_headers.py keeps the basic cases.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from app.main import LOGIN_RATE, create_app
from app.security.headers import CONTENT_SECURITY_POLICY
from app.security.sessions import MAX_FAILED_LOGINS
from app.settings import load_settings
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    FakeClock,
    add_user,
    another_browser,
    running,
    sign_in,
)

POLICY = {
    "content-security-policy": CONTENT_SECURITY_POLICY,
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}
HTTPS_SITE = "https://checkorca.example.com"

type Answers = dict[str, httpx.Response]


def assert_policy(name: str, response: httpx.Response, *, hsts: bool) -> None:
    for header, value in POLICY.items():
        assert response.headers.get_list(header) == [value], (name, header)
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert len(response.headers.get_list("x-request-id")) == 1, name
    expected = ["max-age=31536000"] if hsts else []
    assert response.headers.get_list("strict-transport-security") == expected, name


async def collect(
    application: FastAPI, db_engine: AsyncEngine, clock: FakeClock
) -> Answers:
    """One answer of each kind, from an admin, a technician and strangers."""
    await add_user(db_engine, ADMIN_EMAIL, ADMIN_PASSWORD, "admin")
    await add_user(db_engine, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD, "technician")
    answers: Answers = {}
    async with running(application) as admin:
        csrf = await sign_in(admin, ADMIN_EMAIL, ADMIN_PASSWORD)
        answers["html root"] = await admin.get("/")
        answers["html deep link"] = await admin.get("/clients/some-id")
        answers["html index file"] = await admin.get("/index.html")
        answers["healthz"] = await admin.get("/healthz")
        answers["api json"] = await admin.get("/api/v1/auth/me")
        answers["api list"] = await admin.get("/api/v1/users")
        answers["api csv"] = await admin.get("/api/v1/exports/history.csv")
        answers["api delete unknown"] = await admin.delete(
            "/api/v1/tokens/00000000-0000-4000-8000-000000000000",
            headers={CSRF_HEADER: csrf},
        )
        answers["api 403 csrf"] = await admin.post("/api/v1/clients", json={})
        answers["api 404"] = await admin.get("/api/v1/nowhere")
        answers["api 405"] = await admin.put("/api/v1/auth/me")
        answers["api 413 declared"] = await admin.post(
            "/api/v1/clients",
            content=b"x" * (64 * 1024 + 1),
            headers={CSRF_HEADER: csrf, "Content-Type": "application/json"},
        )

        async def stream() -> AsyncIterator[bytes]:
            for _ in range(80):
                yield b"x" * 1024

        answers["api 413 streamed"] = await admin.post(
            "/api/v1/clients",
            content=stream(),
            headers={CSRF_HEADER: csrf, "Content-Type": "application/json"},
        )
        answers["api 422"] = await admin.post(
            "/api/v1/clients", json={"name": ""}, headers={CSRF_HEADER: csrf}
        )
        answers["api 500"] = await admin.get("/api/v1/test-only/boom")
        answers["metrics 401"] = await admin.get("/metrics")
        async with another_browser(application) as tech:
            tech_csrf = await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
            answers["api 403 role"] = await tech.get(
                "/api/v1/users", headers={CSRF_HEADER: tech_csrf}
            )
        async with another_browser(application) as stranger:
            answers["api 401"] = await stranger.get("/api/v1/auth/me")
            for _ in range(MAX_FAILED_LOGINS):
                locked = await stranger.post(
                    "/api/v1/auth/login",
                    json={"email": TECHNICIAN_EMAIL, "password": "Wrong-0000-0000"},
                )
            answers["api 423"] = locked
            for _ in range(LOGIN_RATE[0]):
                limited = await stranger.post(
                    "/api/v1/auth/login",
                    json={"email": "nobody@example.com", "password": "Wrong-0000-0000"},
                )
            answers["api 429"] = limited
    expected = {
        "api delete unknown": 404,
        "api 403 csrf": 403,
        "api 404": 404,
        "api 405": 405,
        "api 413 declared": 413,
        "api 413 streamed": 413,
        "api 422": 422,
        "api 500": 500,
        "metrics 401": 401,
        "api 403 role": 403,
        "api 401": 401,
        "api 423": 423,
        "api 429": 429,
    }
    for name, status in expected.items():
        assert answers[name].status_code == status, (name, answers[name].text)
    return answers


def with_boom(application: FastAPI) -> FastAPI:
    @application.get("/api/v1/test-only/boom")
    async def boom() -> None:
        raise RuntimeError("synthetic failure")

    @application.get("/api/v1/test-only/own-headers")
    async def own_headers() -> PlainTextResponse:
        return PlainTextResponse(
            "<script>window.__pwned = 1</script>",
            headers={
                "X-Frame-Options": "ALLOWALL",
                "Content-Security-Policy": "default-src *",
                "Cache-Control": "public, max-age=3600",
                "Referrer-Policy": "unsafe-url",
            },
        )

    return application


@pytest.fixture
def site(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text(
        '<!doctype html><title>Checkorca-CE</title><script src="/a.js"></script>'
    )
    return tmp_path


Build = Callable[[str], Awaitable[Answers]]


@pytest.fixture
def answers_for(site: Path, db_engine: AsyncEngine, clock: FakeClock) -> Build:
    async def build(base_url: str) -> Answers:
        settings = load_settings(base_url=base_url, metrics_token="m" * 32)
        application = with_boom(create_app(settings, static_dir=site, clock=clock))
        return await collect(application, db_engine, clock)

    return build


@pytest.mark.parametrize("base_url", [HTTPS_SITE, "http://localhost:8080"])
async def test_every_kind_of_answer_carries_the_policy(
    answers_for: Build, base_url: str
) -> None:
    answers = await answers_for(base_url)
    for name, response in answers.items():
        assert_policy(name, response, hsts=base_url.startswith("https://"))


async def test_api_answers_are_never_stored_and_html_is_revalidated(
    answers_for: Build,
) -> None:
    answers = await answers_for(HTTPS_SITE)
    for name, response in answers.items():
        if name.startswith("api"):
            assert response.headers.get_list("cache-control") == ["no-store"], name
    for name in ("html root", "html deep link"):
        assert answers[name].headers["cache-control"] == "no-cache"
        assert answers[name].headers["content-type"].startswith("text/html")


async def test_api_answers_are_never_html(answers_for: Build) -> None:
    """nosniff plus a JSON, problem or CSV type: no API answer can be read
    as a page, even one whose text holds markup."""
    answers = await answers_for(HTTPS_SITE)
    for name, response in answers.items():
        if not name.startswith("api") or response.status_code == 204:
            continue
        kind = response.headers["content-type"]
        assert kind.split(";")[0] in {
            "application/json",
            "application/problem+json",
            "text/csv",
        }, (name, kind)
    csv = answers["api csv"]
    assert csv.headers["content-disposition"].startswith("attachment;")


async def test_the_500_answer_holds_no_error_text(answers_for: Build) -> None:
    answers = await answers_for(HTTPS_SITE)
    failed = answers["api 500"]
    assert "synthetic failure" not in failed.text
    assert "Traceback" not in failed.text
    assert failed.json()["request_id"] == failed.headers["x-request-id"]


async def test_a_route_cannot_replace_the_policy(
    db_engine: AsyncEngine, clock: FakeClock
) -> None:
    application = with_boom(
        create_app(load_settings(base_url=HTTPS_SITE), static_dir=None, clock=clock)
    )
    async with running(application) as api:
        response = await api.get("/api/v1/test-only/own-headers")
    assert_policy("own headers", response, hsts=True)
    assert response.headers.get_list("cache-control") == ["no-store"]

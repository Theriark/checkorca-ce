"""C11-S checklist, CSRF on every unsafe route (POST, PUT, PATCH, DELETE).

The route list and each route's credential come from the app's router
(helpers.api_routes): a route that takes the session cookie carries
require_session, which refuses an unsafe method without the session's token
in X-CSRF-Token. Every unsafe route must either carry that guard or be one
of the classified exceptions below, so a new route without it fails
test_every_unsafe_route_needs_the_csrf_proof. tests/api/test_csrf_api.py
keeps its own hand-checked list; this module derives the same rule from the
guards and adds the cases a cross-site attacker would try.
"""

import re
import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.db.models import AppUser
from app.main import create_app
from app.security.sessions import CSRF_HEADER, SESSION_COOKIE, UNSAFE_METHODS
from app.settings import load_settings
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    DATABASE_URL,
    TEST_FERNET_KEY,
    TEST_SECRET_KEY,
    another_browser,
    api_routes,
    sign_in,
)

# Unsafe routes without a session, and why a cross-site request gains
# nothing there. No session yet (both take a JSON body only, which a
# cross-site form cannot send: tests/api/test_csrf_api.py).
NO_SESSION_YET = {
    "POST /api/v1/auth/login",
    "POST /api/v1/auth/first-run",
}
# The credential is a header a cross-site form cannot set (Bearer), or a
# secret in the path the attacker would have to know already.
NO_COOKIE_CREDENTIAL = {
    "POST /api/v1/results",
    "POST /api/v1/ingest/email/{inbox_code}",
    "POST /api/v1/ping/{ping_token}",
    "POST /api/v1/ping/{ping_token}/{signal}",
}


def build_app() -> FastAPI:
    settings = load_settings(
        secret_key=TEST_SECRET_KEY,
        fernet_key=TEST_FERNET_KEY,
        database_url=DATABASE_URL,
    )
    return create_app(settings, static_dir=None)


UNSAFE = {
    f"{route.method} {route.path}": route
    for route in api_routes(build_app())
    if route.method in UNSAFE_METHODS
}
WITH_SESSION = sorted(key for key, route in UNSAFE.items() if "session" in route.guards)


def concrete(key: str) -> tuple[str, str]:
    method, path = key.split(" ", 1)
    return method, re.sub(r"\{[^}]+\}", lambda _: str(uuid.uuid4()), path)


def test_every_unsafe_route_needs_the_csrf_proof() -> None:
    unguarded = {key for key, route in UNSAFE.items() if "session" not in route.guards}
    assert unguarded == NO_SESSION_YET | NO_COOKIE_CREDENTIAL
    # The admin routes reach require_session through require_admin.
    assert "POST /api/v1/users" in WITH_SESSION
    assert "DELETE /api/v1/tokens/{token_id}" in WITH_SESSION


def test_the_session_routes_take_no_token_credential() -> None:
    """A route that takes the cookie never also takes a Bearer token, which
    would leave a second way in that this rule does not cover."""
    for key in WITH_SESSION:
        assert "token" not in UNSAFE[key].guards, key


@pytest.mark.parametrize("key", WITH_SESSION)
async def test_a_session_request_without_the_proof_is_refused(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, key: str
) -> None:
    """Missing, empty, wrong, another session's, or sent where a form or a
    link could put it (query, form field): 403, and the refusal
    comes before the body is read or the role is checked."""
    async with another_browser(app) as other:
        foreign = await sign_in(other, ADMIN_EMAIL, ADMIN_PASSWORD)
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    method, path = concrete(key)
    attempts: list[dict[str, object]] = [
        {"json": {}},
        {"json": {}, "headers": {CSRF_HEADER: ""}},
        {"json": {}, "headers": {CSRF_HEADER: csrf[:-1]}},
        {"json": {}, "headers": {CSRF_HEADER: foreign}},
        {"json": {}, "params": {"csrf_token": csrf}},
        {"data": {"csrf_token": csrf, CSRF_HEADER: csrf}},
    ]
    for attempt in attempts:
        response = await client.request(method, path, **attempt)  # type: ignore[arg-type]
        assert response.status_code == 403, (attempt, response.text)
        assert response.json()["title"] == "CSRF token missing or invalid"


@pytest.mark.parametrize("key", WITH_SESSION)
async def test_the_right_proof_passes(
    client: httpx.AsyncClient, admin: AppUser, key: str
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    method, path = concrete(key)
    response = await client.request(method, path, headers={CSRF_HEADER: csrf}, json={})
    # Unknown ids or an empty body, never the CSRF refusal.
    assert response.status_code != 403, response.text
    assert response.status_code != 401, response.text


async def test_the_session_cookie_is_not_sent_cross_site(
    client: httpx.AsyncClient, admin: AppUser
) -> None:
    """SameSite=Lax keeps the cookie off cross-site POSTs, a second wall
    behind the token; HttpOnly keeps it from scripts."""
    answer = await client.post(
        "/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert flag in cookie
    # The CSRF token is in the JSON answer only, never in a cookie.
    assert answer.json()["csrf_token"] not in cookie

"""C11-S checklist, auth and lockout: sign-in failures, the lockout and its
expiry, session renewal, sign-out and revocation, a disabled user and a
deleted or revoked API token, and the role matrix of every route.

The matrix is read from the app's router (helpers.api_routes): every method
of every route must be classified in ACCESS below, so a route added later
fails test_every_route_is_classified until someone decides who may use it.
Every value is synthetic.
"""

import re
import uuid
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import AppUser
from app.main import create_app
from app.security.sessions import (
    LOCKOUT,
    MAX_FAILED_LOGINS,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    SESSION_TTL,
    TOUCH_INTERVAL,
)
from app.settings import load_settings
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    DATABASE_URL,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    TEST_FERNET_KEY,
    TEST_SECRET_KEY,
    FakeClock,
    add_user,
    another_browser,
    api_routes,
    sign_in,
)

# Who may use each route. admin: an admin's session; user: any signed-in
# user (admins and technicians); reader: a session or an API token of scope
# read; ingest: an API token of scope ingest; anyone: no credential (sign-in,
# first run, probes); secret-url: the credential is in the path (a ping
# token or an inbox code plus its Bearer token, checked in the route);
# metrics: the METRICS_TOKEN bearer of /metrics.
ACCESS: dict[str, str] = {
    "GET /healthz": "anyone",
    "GET /readyz": "anyone",
    "GET /metrics": "metrics",
    "GET /api/v1/auth/setup-state": "anyone",
    "GET /api/v1/auth/first-run": "anyone",
    "POST /api/v1/auth/first-run": "anyone",
    "POST /api/v1/auth/login": "anyone",
    "POST /api/v1/auth/logout": "user",
    "GET /api/v1/auth/me": "user",
    "GET /api/v1/users": "admin",
    "POST /api/v1/users": "admin",
    "GET /api/v1/users/{user_id}": "admin",
    "PATCH /api/v1/users/{user_id}": "admin",
    "DELETE /api/v1/users/{user_id}": "admin",
    "GET /api/v1/tokens": "admin",
    "POST /api/v1/tokens": "admin",
    "DELETE /api/v1/tokens/{token_id}": "admin",
    "GET /api/v1/clients": "reader",
    "POST /api/v1/clients": "user",
    "GET /api/v1/clients/{client_id}": "reader",
    "PATCH /api/v1/clients/{client_id}": "user",
    "POST /api/v1/clients/{client_id}/archive": "user",
    "DELETE /api/v1/clients/{client_id}": "user",
    "GET /api/v1/clients/{client_id}/export.csv": "reader",
    "GET /api/v1/jobs": "reader",
    "POST /api/v1/jobs": "user",
    "GET /api/v1/jobs/export.csv": "reader",
    "POST /api/v1/jobs/import.csv": "user",
    "GET /api/v1/jobs/{job_id}": "reader",
    "PATCH /api/v1/jobs/{job_id}": "user",
    "POST /api/v1/jobs/{job_id}/pause": "user",
    "POST /api/v1/jobs/{job_id}/resume": "user",
    "POST /api/v1/jobs/{job_id}/archive": "user",
    "POST /api/v1/jobs/{job_id}/acknowledge": "user",
    "GET /api/v1/jobs/{job_id}/results": "reader",
    "GET /api/v1/jobs/{job_id}/occurrences": "reader",
    "POST /api/v1/schedule/preview": "user",
    "GET /api/v1/inboxes": "reader",
    "POST /api/v1/inboxes": "user",
    "GET /api/v1/inboxes/{inbox_id}": "reader",
    "PATCH /api/v1/inboxes/{inbox_id}": "user",
    "POST /api/v1/inboxes/{inbox_id}/token": "user",
    "DELETE /api/v1/inboxes/{inbox_id}": "user",
    "GET /api/v1/messages": "reader",
    "POST /api/v1/messages/upload": "user",
    "GET /api/v1/messages/{message_id}": "reader",
    "DELETE /api/v1/messages/{message_id}": "admin",
    "GET /api/v1/results": "reader",
    "POST /api/v1/results": "ingest",
    "GET /api/v1/flips": "reader",
    "POST /api/v1/ingest/email/{inbox_code}": "secret-url",
    "GET /api/v1/ping/{ping_token}": "secret-url",
    "POST /api/v1/ping/{ping_token}": "secret-url",
    "GET /api/v1/ping/{ping_token}/{signal}": "secret-url",
    "POST /api/v1/ping/{ping_token}/{signal}": "secret-url",
    "GET /api/v1/packs": "reader",
    "POST /api/v1/packs/import": "user",
    "POST /api/v1/packs/test": "user",
    "GET /api/v1/packs/{pack_id}": "reader",
    "PUT /api/v1/packs/{pack_id}": "user",
    "GET /api/v1/packs/{pack_id}/export": "reader",
    "POST /api/v1/packs/{pack_id}/enable": "user",
    "POST /api/v1/packs/{pack_id}/disable": "user",
    "GET /api/v1/unmatched": "reader",
    "POST /api/v1/unmatched/{result_id}/assign": "user",
    "GET /api/v1/unmatched/{result_id}/suggest-schedule": "reader",
    "POST /api/v1/unmatched/{result_id}/create-job": "user",
    "GET /api/v1/system/status": "reader",
    "GET /api/v1/edition": "reader",
    "GET /api/v1/edition/licences": "reader",
    "GET /api/v1/dashboard/today": "reader",
    "GET /api/v1/dashboard/ribbon": "reader",
    "GET /api/v1/dashboard/trend": "reader",
    "GET /api/v1/dashboard/breakdown": "reader",
    "GET /api/v1/activity": "reader",
    "GET /api/v1/digest/preview": "reader",
    "GET /api/v1/exports/day.csv": "reader",
    "GET /api/v1/exports/history.csv": "reader",
    "GET /api/v1/channels": "reader",
    "POST /api/v1/channels": "admin",
    "POST /api/v1/channels/check-url": "admin",
    "GET /api/v1/channels/{channel_id}": "reader",
    "PATCH /api/v1/channels/{channel_id}": "admin",
    "DELETE /api/v1/channels/{channel_id}": "admin",
    "POST /api/v1/channels/{channel_id}/test": "admin",
    "GET /api/v1/channel-rules": "reader",
    "POST /api/v1/channel-rules": "admin",
    "PATCH /api/v1/channel-rules/{rule_id}": "admin",
    "DELETE /api/v1/channel-rules/{rule_id}": "admin",
    "GET /api/v1/notifications": "reader",
    "GET /api/v1/settings": "admin",
    "PATCH /api/v1/settings": "admin",
}
# Credentials that live in the path: no guard dependency, checked in the route.
SECRET_URL_ROUTES = {
    key for key, access in ACCESS.items() if access in {"secret-url", "metrics"}
}


def guarded_as(guards: frozenset[str]) -> str:
    """The access class the guards of a route amount to."""
    if "admin" in guards:
        return "admin"
    if "session" in guards:
        return "user"
    if "reader" in guards:
        return "reader"
    if "token" in guards:
        return "ingest"
    return "anyone"


def build_app() -> FastAPI:
    settings = load_settings(
        secret_key=TEST_SECRET_KEY,
        fernet_key=TEST_FERNET_KEY,
        database_url=DATABASE_URL,
    )
    return create_app(settings, static_dir=None)


ROUTES = {f"{route.method} {route.path}": route for route in api_routes(build_app())}


def routes_of(*classes: str) -> list[str]:
    return sorted(key for key, access in ACCESS.items() if access in classes)


def concrete(key: str) -> tuple[str, str]:
    """The method and the path with a fresh UUID for every path parameter."""
    method, path = key.split(" ", 1)
    return method, re.sub(r"\{[^}]+\}", lambda _: str(uuid.uuid4()), path)


def test_every_route_is_classified() -> None:
    """A route nobody classified, or one whose guard no longer matches its
    class, fails here."""
    assert sorted(set(ROUTES) - set(ACCESS)) == [], "classify these routes"
    assert sorted(set(ACCESS) - set(ROUTES)) == [], "these routes are gone"
    wrong = {
        key: (ACCESS[key], guarded_as(route.guards))
        for key, route in ROUTES.items()
        if key not in SECRET_URL_ROUTES and guarded_as(route.guards) != ACCESS[key]
    }
    assert wrong == {}
    # The secret-url routes carry no session or reader guard either.
    for key in SECRET_URL_ROUTES:
        assert ROUTES[key].guards == frozenset(), key


@pytest.mark.parametrize("key", routes_of("admin"))
async def test_a_technician_gets_403_on_every_admin_route(
    client: httpx.AsyncClient, technician: AppUser, key: str
) -> None:
    csrf = await sign_in(client, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
    method, path = concrete(key)
    response = await client.request(method, path, headers={CSRF_HEADER: csrf}, json={})
    assert response.status_code == 403, response.text
    assert response.json()["title"] == "Admin role required"


@pytest.mark.parametrize("key", routes_of("admin"))
async def test_an_admin_passes_the_role_check_on_every_admin_route(
    client: httpx.AsyncClient, admin: AppUser, key: str
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    method, path = concrete(key)
    response = await client.request(method, path, headers={CSRF_HEADER: csrf}, json={})
    # Unknown ids or an empty body, never a refusal of the role.
    assert response.status_code not in {401, 403}, response.text


@pytest.mark.parametrize("key", routes_of("user", "reader"))
async def test_a_technician_may_use_every_user_route(
    client: httpx.AsyncClient, technician: AppUser, key: str
) -> None:
    csrf = await sign_in(client, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
    method, path = concrete(key)
    response = await client.request(method, path, headers={CSRF_HEADER: csrf}, json={})
    assert response.status_code not in {401, 403}, response.text


@pytest.mark.parametrize("key", routes_of("admin", "user", "reader"))
async def test_without_a_credential_every_guarded_route_answers_401(
    client: httpx.AsyncClient, key: str
) -> None:
    method, path = concrete(key)
    response = await client.request(method, path, json={})
    assert response.status_code == 401, response.text


@pytest.mark.parametrize("key", routes_of("admin", "user"))
async def test_a_read_token_is_no_session(
    client: httpx.AsyncClient, admin: AppUser, key: str
) -> None:
    """An API token never opens a route that needs a session, admin routes
    included (it reads, it does not administer)."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "Board", "scope": "read"},
        headers={CSRF_HEADER: csrf},
    )
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}
    client.cookies.clear()
    method, path = concrete(key)
    response = await client.request(method, path, headers=bearer, json={})
    assert response.status_code == 401, response.text


# ---- Sign-in failures and the lockout ----


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )


async def test_failures_lock_after_max_failed_logins_and_the_lock_expires(
    client: httpx.AsyncClient, admin: AppUser, clock: FakeClock
) -> None:
    for _ in range(MAX_FAILED_LOGINS - 1):
        failed = await login(client, ADMIN_EMAIL, "Wrong-password-0000")
        assert failed.status_code == 401
    locked = await login(client, ADMIN_EMAIL, "Wrong-password-0000")
    assert locked.status_code == 423
    assert int(locked.headers["retry-after"]) == LOCKOUT.total_seconds()
    assert "set-cookie" not in locked.headers
    # The right password does not open a locked account.
    clock.advance(seconds=LOCKOUT.total_seconds() - 1)
    still = await login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    assert still.status_code == 423 and "set-cookie" not in still.headers
    assert int(still.headers["retry-after"]) == 1
    # Expired: the right password signs in, and the count starts again.
    clock.advance(seconds=1)
    assert (await login(client, ADMIN_EMAIL, ADMIN_PASSWORD)).status_code == 200
    for _ in range(MAX_FAILED_LOGINS - 1):
        assert (await login(client, ADMIN_EMAIL, "Wrong-0000-0000")).status_code == 401
    assert (await login(client, ADMIN_EMAIL, ADMIN_PASSWORD)).status_code == 200


async def test_the_lock_does_not_end_a_running_session(
    app: FastAPI, admin: AppUser
) -> None:
    """Locking is about sign-in; a session already open keeps working (the
    lock is no way for an outsider to sign an admin out)."""
    async with another_browser(app) as signed_in:
        await sign_in(signed_in, ADMIN_EMAIL, ADMIN_PASSWORD)
        async with another_browser(app) as outsider:
            for _ in range(MAX_FAILED_LOGINS):
                await login(outsider, ADMIN_EMAIL, "Wrong-password-0000")
            assert (await login(outsider, ADMIN_EMAIL, ADMIN_PASSWORD)).status_code == (
                423
            )
        assert (await signed_in.get("/api/v1/auth/me")).status_code == 200


async def test_unknown_disabled_and_wrong_answer_alike(
    client: httpx.AsyncClient, admin: AppUser, db_engine: AsyncEngine
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(
            text("UPDATE app_user SET disabled = true WHERE email = :email"),
            {"email": ADMIN_EMAIL},
        )
    answers = [
        await login(client, "nobody@example.com", ADMIN_PASSWORD),
        await login(client, ADMIN_EMAIL, ADMIN_PASSWORD),
    ]
    async with db_engine.begin() as connection:
        await connection.execute(text("UPDATE app_user SET disabled = false"))
    answers.append(await login(client, ADMIN_EMAIL, "Wrong-password-0000"))
    bodies = [
        {k: v for k, v in answer.json().items() if k not in {"request_id"}}
        for answer in answers
    ]
    assert [answer.status_code for answer in answers] == [401, 401, 401]
    assert bodies[0] == bodies[1] == bodies[2]


# ---- Sessions: renewal, sign-out, revocation ----


async def test_a_session_renews_while_used_and_ends_when_idle_or_old(
    client: httpx.AsyncClient, admin: AppUser, clock: FakeClock
) -> None:
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    clock.advance(seconds=TOUCH_INTERVAL.total_seconds())
    renewed = await client.get("/api/v1/auth/me")
    assert renewed.status_code == 200
    cookie = renewed.headers["set-cookie"]
    assert f"Max-Age={int(SESSION_TTL.total_seconds())}" in cookie
    for flag in ("HttpOnly", "Secure", "SameSite=lax"):
        assert flag in cookie
    # Within the touch interval the cookie is not sent again.
    assert "set-cookie" not in (await client.get("/api/v1/auth/me")).headers
    # Used every 11 hours it lives, but never past SESSION_MAX_AGE.
    started = clock.now() - TOUCH_INTERVAL
    while clock.now() + timedelta(hours=11) - started < SESSION_MAX_AGE:
        clock.advance(hours=11)
        assert (await client.get("/api/v1/auth/me")).status_code == 200
    clock.advance(seconds=(started + SESSION_MAX_AGE - clock.now()).total_seconds())
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_an_idle_session_ends(
    client: httpx.AsyncClient, admin: AppUser, clock: FakeClock
) -> None:
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    clock.advance(seconds=SESSION_TTL.total_seconds())
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_sign_out_revokes_the_session_on_the_server(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser
) -> None:
    """The cookie of a signed-out session is refused even when it is replayed
    (a copy kept by an attacker), and the answer deletes it."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    secret = client.cookies[SESSION_COOKIE]
    out = await client.post("/api/v1/auth/logout", headers={CSRF_HEADER: csrf})
    assert out.status_code == 204
    assert 'checkorca_session=""' in out.headers["set-cookie"]
    async with another_browser(app) as replay:
        replay.cookies.set(SESSION_COOKIE, secret)
        assert (await replay.get("/api/v1/auth/me")).status_code == 401
        refused = await replay.post("/api/v1/auth/logout", headers={CSRF_HEADER: csrf})
        assert refused.status_code == 401


async def test_sign_in_gives_a_new_session_each_time(
    app: FastAPI, admin: AppUser
) -> None:
    """No session fixation: a cookie chosen before sign-in is never adopted,
    and each sign-in sets a new secret."""
    fixed = "attacker-chosen-value-0000"
    secrets: list[str] = []
    async with another_browser(app) as browser:
        for _ in range(2):
            answer = await browser.post(
                "/api/v1/auth/login",
                json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
                headers={"Cookie": f"{SESSION_COOKIE}={fixed}"},
            )
            assert answer.status_code == 200
            secrets.append(answer.cookies[SESSION_COOKIE])
    assert fixed not in secrets and secrets[0] != secrets[1]
    async with another_browser(app) as attacker:
        attacker.cookies.set(SESSION_COOKIE, fixed)
        assert (await attacker.get("/api/v1/auth/me")).status_code == 401


# ---- A disabled, demoted or deleted user; a revoked or orphaned token ----


async def technician_id(client: httpx.AsyncClient) -> str:
    users = (await client.get("/api/v1/users")).json()["items"]
    return str(next(item["id"] for item in users if item["email"] == TECHNICIAN_EMAIL))


async def test_disabling_a_user_ends_their_sessions_at_once(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, technician: AppUser
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    async with another_browser(app) as tech:
        await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        assert (await tech.get("/api/v1/clients")).status_code == 200
        user_id = await technician_id(client)
        disabled = await client.patch(
            f"/api/v1/users/{user_id}",
            json={"disabled": True},
            headers={CSRF_HEADER: csrf},
        )
        assert disabled.status_code == 200
        assert (await tech.get("/api/v1/clients")).status_code == 401
        # Enabled again, the old session stays gone: a new sign-in is needed.
        await client.patch(
            f"/api/v1/users/{user_id}",
            json={"disabled": False},
            headers={CSRF_HEADER: csrf},
        )
        assert (await tech.get("/api/v1/clients")).status_code == 401


async def test_a_disabled_flag_alone_stops_a_session(
    app: FastAPI, admin: AppUser, technician: AppUser, db_engine: AsyncEngine
) -> None:
    """Even without the session cleanup of the API (a direct change, a later
    code path), the session lookup itself refuses a disabled user."""
    async with another_browser(app) as tech:
        await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        async with db_engine.begin() as connection:
            await connection.execute(
                text("UPDATE app_user SET disabled = true WHERE email = :email"),
                {"email": TECHNICIAN_EMAIL},
            )
        assert (await tech.get("/api/v1/auth/me")).status_code == 401


async def test_a_demoted_admin_loses_the_admin_routes_at_once(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, db_engine: AsyncEngine
) -> None:
    await add_user(db_engine, "second.admin@example.com", ADMIN_PASSWORD, "admin")
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    async with another_browser(app) as second:
        await sign_in(second, "second.admin@example.com", ADMIN_PASSWORD)
        assert (await second.get("/api/v1/users")).status_code == 200
        users = (await client.get("/api/v1/users")).json()["items"]
        second_id = next(
            item["id"] for item in users if item["email"] == "second.admin@example.com"
        )
        demoted = await client.patch(
            f"/api/v1/users/{second_id}",
            json={"role": "technician"},
            headers={CSRF_HEADER: csrf},
        )
        assert demoted.status_code == 200
        assert (await second.get("/api/v1/users")).status_code == 403


async def test_deleting_a_user_ends_their_sessions(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, technician: AppUser
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    async with another_browser(app) as tech:
        await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        user_id = await technician_id(client)
        deleted = await client.delete(
            f"/api/v1/users/{user_id}", headers={CSRF_HEADER: csrf}
        )
        assert deleted.status_code == 200
        assert (await tech.get("/api/v1/auth/me")).status_code == 401


async def test_a_new_password_ends_the_other_sessions(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, technician: AppUser
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    async with another_browser(app) as tech:
        await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        user_id = await technician_id(client)
        changed = await client.patch(
            f"/api/v1/users/{user_id}",
            json={"password": "Synthetic-" + "n" * 12},
            headers={CSRF_HEADER: csrf},
        )
        assert changed.status_code == 200
        assert (await tech.get("/api/v1/auth/me")).status_code == 401
        assert (
            await login(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        ).status_code == 401


async def test_a_revoked_token_stops_at_once(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "Board", "scope": "read"},
        headers={CSRF_HEADER: csrf},
    )
    token = created.json()
    bearer = {"Authorization": f"Bearer {token['token']}"}
    async with another_browser(app) as script:
        assert (await script.get("/api/v1/clients", headers=bearer)).status_code == 200
        revoked = await client.delete(
            f"/api/v1/tokens/{token['id']}", headers={CSRF_HEADER: csrf}
        )
        assert revoked.status_code == 204
        answer = await script.get("/api/v1/clients", headers=bearer)
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"


async def test_the_token_of_a_deleted_or_disabled_creator_keeps_working(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: AppUser,
    db_engine: AsyncEngine,
) -> None:
    """By design (users.py, docs/auth.md) a token belongs to the
    installation, not to the admin who made it: it survives its creator.
    C11-S finding 5 (Info) records the operational consequence: when an
    admin leaves, revoke the tokens they made. Revoking stays the way to
    stop such a token, and it works at once (test above)."""
    await add_user(db_engine, "leaving.admin@example.com", ADMIN_PASSWORD, "admin")
    async with another_browser(app) as leaving:
        csrf = await sign_in(leaving, "leaving.admin@example.com", ADMIN_PASSWORD)
        created = await leaving.post(
            "/api/v1/tokens",
            json={"label": "Board", "scope": "read"},
            headers={CSRF_HEADER: csrf},
        )
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}
    admin_csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    users = (await client.get("/api/v1/users")).json()["items"]
    leaving_id = next(
        item["id"] for item in users if item["email"] == "leaving.admin@example.com"
    )
    await client.delete(
        f"/api/v1/users/{leaving_id}", headers={CSRF_HEADER: admin_csrf}
    )
    client.cookies.clear()
    assert (await client.get("/api/v1/clients", headers=bearer)).status_code == 200

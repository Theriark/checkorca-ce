"""C11-S checklist, amendment 1: the C11-F routes behind /settings/users and
/settings/tokens. Every call needs an admin session and, to change
anything, X-CSRF-Token; a technician gets 403 on each; an API token gets
nothing; a token's value is shown once (the create answer) and never again,
not in a list, an export, the audit trail or a log line; a user's password
never comes back either.

The pages themselves (XSS, the reveal panel, the query cache) are checked in
the browser by frontend/e2e/security.spec.ts and by the Vitest suite
frontend/src/features/settings/access.test.tsx (the value is in no query or
mutation cache after the reveal panel closes).
"""

import hashlib
import logging
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import AppUser
from app.logging import JsonFormatter
from app.security.tokens import API_TOKEN_PREFIX
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    another_browser,
    sign_in,
)

NEW_PASSWORD = "Canary-account-password-" + "p" * 12


def calls(user_id: str, token_id: str) -> list[tuple[str, str, dict[str, Any] | None]]:
    """Every call of the contract (amendment 1), with a valid body."""
    return [
        ("GET", "/api/v1/users", None),
        (
            "POST",
            "/api/v1/users",
            {
                "email": "new.tech@example.com",
                "password": NEW_PASSWORD,
                "role": "technician",
            },
        ),
        ("GET", f"/api/v1/users/{user_id}", None),
        ("PATCH", f"/api/v1/users/{user_id}", {"role": "technician"}),
        ("DELETE", f"/api/v1/users/{user_id}", None),
        ("GET", "/api/v1/tokens", None),
        ("POST", "/api/v1/tokens", {"label": "Board", "scope": "read"}),
        ("DELETE", f"/api/v1/tokens/{token_id}", None),
    ]


CHANGES = {"POST", "PATCH", "DELETE"}
COUNTS = text(
    "SELECT (SELECT count(*) FROM app_user),"
    " (SELECT count(*) FROM api_token WHERE revoked_at IS NULL)"
)
EXPECTED = {"GET": 200, "POST": 201, "PATCH": 200, "DELETE": 204}


async def setup(client: httpx.AsyncClient) -> tuple[str, str, str]:
    """An admin session, a second (target) user and a token to work on."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    headers = {CSRF_HEADER: csrf}
    target = await client.post(
        "/api/v1/users",
        json={
            "email": "target.admin@example.com",
            "password": NEW_PASSWORD,
            "role": "admin",
        },
        headers=headers,
    )
    token = await client.post(
        "/api/v1/tokens", json={"label": "Script", "scope": "ingest"}, headers=headers
    )
    return csrf, target.json()["id"], token.json()["id"]


@pytest.mark.parametrize("index", range(8))
async def test_each_call_needs_the_csrf_proof_and_passes_with_it(
    client: httpx.AsyncClient, admin: AppUser, index: int
) -> None:
    csrf, user_id, token_id = await setup(client)
    method, path, body = calls(user_id, token_id)[index]
    if method in CHANGES:
        for proof in ({}, {CSRF_HEADER: "wrong"}):
            refused = await client.request(method, path, json=body, headers=proof)
            assert refused.status_code == 403, refused.text
            assert refused.json()["title"] == "CSRF token missing or invalid"
    passed = await client.request(method, path, json=body, headers={CSRF_HEADER: csrf})
    # Deleting a user answers 200 with the tokens they leave (C11-S info 4).
    expected = (
        200
        if (method, path) == ("DELETE", f"/api/v1/users/{user_id}")
        else EXPECTED[method]
    )
    assert passed.status_code == expected, passed.text


@pytest.mark.parametrize("index", range(8))
async def test_each_call_is_403_for_a_technician(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: AppUser,
    technician: AppUser,
    db_engine: AsyncEngine,
    index: int,
) -> None:
    _, user_id, token_id = await setup(client)
    async with db_engine.connect() as connection:
        before = (await connection.execute(COUNTS)).one()
    async with another_browser(app) as tech:
        tech_csrf = await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        method, path, body = calls(user_id, token_id)[index]
        answer = await tech.request(
            method, path, json=body, headers={CSRF_HEADER: tech_csrf}
        )
    assert answer.status_code == 403, answer.text
    assert answer.headers["content-type"] == "application/problem+json"
    assert answer.json()["title"] == "Admin role required"
    assert "target.admin@example.com" not in answer.text
    async with db_engine.connect() as connection:
        after = (await connection.execute(COUNTS)).one()
    assert tuple(after) == tuple(before)


@pytest.mark.parametrize("scope", ["read", "ingest"])
@pytest.mark.parametrize("index", range(8))
async def test_an_api_token_opens_none_of_them(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, scope: str, index: int
) -> None:
    csrf, user_id, token_id = await setup(client)
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "x", "scope": scope},
        headers={CSRF_HEADER: csrf},
    )
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}
    async with another_browser(app) as script:
        method, path, body = calls(user_id, token_id)[index]
        answer = await script.request(method, path, json=body, headers=bearer)
    assert answer.status_code == 401, answer.text


async def test_a_token_is_shown_once_and_never_again(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: AppUser,
    db_engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    headers = {CSRF_HEADER: csrf}
    created = await client.post(
        "/api/v1/tokens", json={"label": "Board", "scope": "read"}, headers=headers
    )
    assert created.status_code == 201
    value = created.json()["token"]
    assert value.startswith(API_TOKEN_PREFIX) and len(value) >= 32
    digest = hashlib.sha256(value.encode()).hexdigest()
    # Used once, so last_used_at moves and the row changes.
    async with another_browser(app) as script:
        used = await script.get(
            "/api/v1/clients", headers={"Authorization": f"Bearer {value}"}
        )
        assert used.status_code == 200
    shown = [
        await client.get("/api/v1/tokens"),
        await client.get("/api/v1/tokens", params={"limit": 1}),
        await client.get("/api/v1/activity"),
        await client.get("/api/v1/system/status"),
        await client.get("/api/v1/exports/history.csv"),
        await client.get("/api/v1/jobs/export.csv"),
        await client.delete(f"/api/v1/tokens/{created.json()['id']}", headers=headers),
        await client.get("/api/v1/tokens"),
    ]
    for answer in shown:
        assert answer.status_code in {200, 204}, answer.text
        assert value not in answer.text and digest not in answer.text
    listed = shown[0].json()["items"][0]
    assert "token" not in listed and set(listed) == {
        "id",
        "label",
        "scope",
        "created_by",
        "created_at",
        "last_used_at",
        "revoked_at",
    }
    async with db_engine.connect() as connection:
        stored = (
            await connection.execute(text("SELECT token_sha256 FROM api_token"))
        ).scalar_one()
        audit = (
            await connection.execute(text("SELECT details::text FROM audit_event"))
        ).scalars()
        audit_text = "\n".join(str(row) for row in audit)
    assert stored == digest
    assert value not in audit_text and digest not in audit_text
    formatter = JsonFormatter()
    for record in caplog.records:
        line = formatter.format(record) + record.getMessage()
        assert value not in line and digest not in line


async def test_a_password_never_comes_back(
    client: httpx.AsyncClient,
    admin: AppUser,
    db_engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    headers = {CSRF_HEADER: csrf}
    created = await client.post(
        "/api/v1/users",
        json={
            "email": "new.tech@example.com",
            "password": NEW_PASSWORD,
            "role": "technician",
        },
        headers=headers,
    )
    user_id = created.json()["id"]
    answers = [
        created,
        await client.patch(
            f"/api/v1/users/{user_id}",
            json={"password": NEW_PASSWORD + "2"},
            headers=headers,
        ),
        await client.get("/api/v1/users"),
        await client.get(f"/api/v1/users/{user_id}"),
        # A refused password is not echoed in the 422 either.
        await client.post(
            "/api/v1/users",
            json={"email": "x@example.com", "password": "Canary-short", "role": "x"},
            headers=headers,
        ),
    ]
    for answer in answers:
        assert NEW_PASSWORD not in answer.text and "Canary-short" not in answer.text
        assert "password" not in answer.json() or answer.status_code == 422
    async with db_engine.connect() as connection:
        audit = (
            await connection.execute(text("SELECT details::text FROM audit_event"))
        ).scalars()
        assert all(NEW_PASSWORD not in str(row) for row in audit)
    for record in caplog.records:
        assert NEW_PASSWORD not in JsonFormatter().format(record)

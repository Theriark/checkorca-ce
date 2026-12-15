"""messages, results and system/status: lists, detail, filters, pages and the
worker fields. Mail and names are synthetic (R-11)."""

import platform
import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.access import SYSTEM, AllowAllPolicy
from app.api.pagination import encode_cursor
from app.db.models import (
    AppUser,
    AuditEvent,
    Inbox,
    JobResult,
    JobStateRecord,
    Occurrence,
    RawMessage,
)
from app.ingest.results import ParsedResult, ResultStatus
from app.ingest.store import record_result, store_raw
from app.repos.heartbeat import HeartbeatRepository
from app.repos.inboxes import InboxRepository
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CLIENT_NAMES,
    CSRF_HEADER,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    FakeClock,
    make_client,
    make_job,
    running,
    sign_in,
)

POLICY = AllowAllPolicy()
DENTAL = CLIENT_NAMES[0]
HOSTILE = '<img src=x onerror="alert(1)">'


def mail(number: int, subject: str = "[Failed] Nightly server backup") -> bytes:
    return (
        f"From: Backup Server <backup@example.com>\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Mon, 4 Jan 2027 0{number}:00:00 +0000\r\n"
        f"Message-ID: <run-{number}@backup.example.com>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Job Nightly server backup: Failed ({number})\r\n{HOSTILE}\r\n"
    ).encode()


def iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
async def csrf(client: httpx.AsyncClient, admin: AppUser) -> str:
    return await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)


async def add_inbox(sessions: async_sessionmaker[AsyncSession], label: str) -> Inbox:
    async with sessions() as db:
        inbox, _ = await InboxRepository(db, POLICY).create(
            SYSTEM, kind="smtp", label=label, now=FakeClock().now()
        )
        await db.commit()
    return inbox


async def add_messages(
    sessions: async_sessionmaker[AsyncSession], inbox: Inbox, clock: FakeClock
) -> list[uuid.UUID]:
    """Three messages, one minute apart, oldest first."""
    ids = []
    for number in range(1, 4):
        async with sessions() as db:
            stored = await store_raw(
                db,
                POLICY,
                SYSTEM,
                inbox_id=inbox.id,
                raw=mail(number),
                received_at=clock.now(),
            )
            await db.commit()
        ids.append(stored.id)
        clock.advance(minutes=1)
    return ids


async def add_result(
    sessions: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    status: ResultStatus,
    **where: Any,
) -> uuid.UUID:
    async with sessions() as db:
        found = await record_result(
            db,
            POLICY,
            SYSTEM,
            ParsedResult(status=status, job_name="Nightly server backup"),
            received_at=clock.now(),
            **where,
        )
        await db.commit()
    clock.advance(seconds=30)
    return found


async def test_messages_list_newest_first_with_pages_and_filters(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    inbox = await add_inbox(sessions, "Vendor mail")
    other = await add_inbox(sessions, "Other mail")
    ids = await add_messages(sessions, inbox, clock)
    first = await client.get("/api/v1/messages", params={"limit": 2})
    assert first.status_code == 200
    page = first.json()
    assert [item["id"] for item in page["items"]] == [str(ids[2]), str(ids[1])]
    item = page["items"][0]
    assert item["inbox_id"] == str(inbox.id)
    assert item["message_id"] == "<run-3@backup.example.com>"
    assert item["subject"] == "[Failed] Nightly server backup"
    assert item["sender"] == "Backup Server <backup@example.com>"
    assert item["parse_state"] == "pending"
    assert item["client_id"] is None
    assert item["size"] == len(mail(3))
    rest = await client.get(
        "/api/v1/messages", params={"limit": 2, "cursor": page["next_cursor"]}
    )
    assert [item["id"] for item in rest.json()["items"]] == [str(ids[0])]
    assert rest.json()["next_cursor"] is None

    elsewhere = await client.get("/api/v1/messages", params={"inbox_id": str(other.id)})
    assert elsewhere.json()["items"] == []
    parsed = await client.get("/api/v1/messages", params={"parse_state": "parsed"})
    assert parsed.json()["items"] == []
    bad = await client.get("/api/v1/messages", params={"parse_state": "done"})
    assert bad.status_code == 422
    for at in ("2027-01-04T09:00:00", "yesterday"):
        cursor = encode_cursor({"received_at": at, "id": str(ids[0])})
        refused = await client.get("/api/v1/messages", params={"cursor": cursor})
        assert refused.status_code == 400


async def test_a_message_detail_is_text_with_its_results(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    inbox = await add_inbox(sessions, "Vendor mail")
    ids = await add_messages(sessions, inbox, clock)
    result_id = await add_result(sessions, clock, "failed", raw_message_id=ids[0])
    response = await client.get(f"/api/v1/messages/{ids[0]}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["subject"] == "[Failed] Nightly server backup"
    headers = detail["headers"]
    assert {"name": "Message-ID", "value": "<run-1@backup.example.com>"} in headers
    # Hostile content comes back as plain text for the web app to escape.
    assert detail["text"] == f"Job Nightly server backup: Failed (1)\r\n{HOSTILE}\r\n"
    assert detail["text_truncated"] is False
    assert [result["id"] for result in detail["results"]] == [str(result_id)]
    assert detail["results"][0]["status"] == "failed"
    missing = await client.get(f"/api/v1/messages/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_results_list_and_one_jobs_results(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    dental = await make_client(client, csrf, DENTAL)
    job = await make_job(client, csrf, dental["id"], "Nightly server backup")
    job_id = uuid.UUID(job["id"])
    unmatched = await add_result(sessions, clock, "unknown")
    failed = await add_result(sessions, clock, "failed", job_id=job_id)
    success = await add_result(sessions, clock, "success", job_id=job_id)

    everything = await client.get("/api/v1/results")
    assert [item["id"] for item in everything.json()["items"]] == [
        str(success),
        str(failed),
        str(unmatched),
    ]
    item = everything.json()["items"][0]
    assert item["job_id"] == job["id"]
    assert item["job_name"] == "Nightly server backup"
    assert item["details"] == {}
    only_failed = await client.get("/api/v1/results", params={"status": "failed"})
    assert [item["id"] for item in only_failed.json()["items"]] == [str(failed)]
    first = await client.get(f"/api/v1/jobs/{job['id']}/results", params={"limit": 1})
    assert [item["id"] for item in first.json()["items"]] == [str(success)]
    rest = await client.get(
        f"/api/v1/jobs/{job['id']}/results",
        params={"limit": 1, "cursor": first.json()["next_cursor"]},
    )
    assert [item["id"] for item in rest.json()["items"]] == [str(failed)]
    assert rest.json()["next_cursor"] is None
    unknown_job = await client.get(f"/api/v1/jobs/{uuid.uuid4()}/results")
    assert unknown_job.status_code == 404
    by_job = await client.get("/api/v1/results", params={"job_id": job["id"]})
    assert len(by_job.json()["items"]) == 2


async def test_system_status_shows_the_worker_inboxes_and_queue(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    before = (await client.get("/api/v1/system/status")).json()
    assert before["worker"] == {
        "heartbeat_at": None,
        "age_seconds": None,
        "stale": True,
        "holder": None,
        "started_at": None,
    }
    assert before["inboxes"] == []
    assert before["queue"] == {
        "pending_messages": 0,
        "pending_notifications": 0,
        "failed_notifications": 0,
    }
    assert before["version"] == "27.0.0"
    assert before["extension_api_level"] == 1
    assert before["python"] == platform.python_version()
    # The image runs Python 3.14 (dev-work-plan amendment 2).
    assert before["python"].startswith("3.14.")
    assert before["evaluator_lag_seconds"] == 0

    inbox = await add_inbox(sessions, "Vendor mail")
    await add_messages(sessions, inbox, clock)
    started = clock.now()
    async with sessions() as db:
        await HeartbeatRepository(db, POLICY).beat(
            SYSTEM, at=clock.now(), holder="worker-1 pid 7", started_at=started
        )
        await db.commit()
    clock.advance(seconds=42)
    status = (await client.get("/api/v1/system/status")).json()
    assert status["worker"] == {
        "heartbeat_at": iso(started),
        "age_seconds": 42.0,
        "stale": False,
        "holder": "worker-1 pid 7",
        "started_at": iso(started),
    }
    last = iso(started - timedelta(minutes=1))
    assert status["inboxes"] == [
        {
            "id": str(inbox.id),
            "kind": "smtp",
            "label": "Vendor mail",
            "last_message_at": last,
        }
    ]
    assert status["queue"]["pending_messages"] == 3
    clock.advance(minutes=3)
    late = (await client.get("/api/v1/system/status")).json()
    assert late["worker"]["stale"] is True


async def test_technicians_and_read_tokens_can_read(
    client: httpx.AsyncClient, csrf: str, technician: AppUser
) -> None:
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "Monitoring", "scope": "read"},
        headers={"X-CSRF-Token": csrf},
    )
    token = created.json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    paths = ("/api/v1/messages", "/api/v1/results", "/api/v1/system/status")
    for path in (*paths, "/api/v1/inboxes"):
        assert (await client.get(path, headers=bearer)).status_code == 200
    await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    await sign_in(client, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
    for path in paths:
        assert (await client.get(path)).status_code == 200


async def test_an_admin_deletes_a_message_and_its_results(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    db_engine: AsyncEngine,
) -> None:
    """The admin delete takes the message and the results it produced,
    bound or not; another message and its results stay; the audit row keeps
    only the id and the count."""
    inbox = await add_inbox(sessions, "Vendor mail")
    clock = FakeClock()
    first, second = (await add_messages(sessions, inbox, clock))[:2]
    dental = await make_client(client, csrf, DENTAL)
    nightly = await make_job(client, csrf, dental["id"], "Nightly server backup")
    clock.advance(seconds=30)
    await add_result(sessions, clock, "failed", raw_message_id=first)
    await add_result(
        sessions, clock, "failed", job_id=uuid.UUID(nightly["id"]), raw_message_id=first
    )
    await add_result(sessions, clock, "success", raw_message_id=second)

    gone = await client.delete(f"/api/v1/messages/{first}", headers={CSRF_HEADER: csrf})
    assert gone.status_code == 204
    assert (await client.get(f"/api/v1/messages/{first}")).status_code == 404
    detail = await client.get(f"/api/v1/messages/{second}")
    assert detail.status_code == 200
    assert [item["status"] for item in detail.json()["results"]] == ["success"]

    async with db_engine.connect() as connection:
        query = select(JobResult.raw_message_id)
        left = set((await connection.execute(query)).scalars())
        assert left == {second}
        audit = (
            await connection.execute(
                select(AuditEvent).where(AuditEvent.action == "message.delete")
            )
        ).one()
    assert audit.target_kind == "message"
    assert audit.target_id == str(first)
    assert audit.details == {"results_deleted": 2}

    again = await client.delete(
        f"/api/v1/messages/{first}", headers={CSRF_HEADER: csrf}
    )
    assert again.status_code == 404


async def test_message_delete_is_admin_only(
    app: FastAPI,
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    technician: AppUser,
) -> None:
    """Only an admin session with its X-CSRF-Token deletes: a technician gets
    403, a request without a session 401, an API token (even with the admin
    signed in elsewhere) 401, and the admin without the CSRF header 403. The
    message is still there after every refusal."""
    inbox = await add_inbox(sessions, "Vendor mail")
    found = (await add_messages(sessions, inbox, FakeClock()))[0]
    path = f"/api/v1/messages/{found}"
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "Monitoring", "scope": "read"},
        headers={CSRF_HEADER: csrf},
    )
    token = created.json()["token"]

    no_csrf = await client.delete(path)
    assert no_csrf.status_code == 403

    async with running(app) as fresh:
        unsigned = await fresh.delete(path)
        assert unsigned.status_code == 401
        by_token = await fresh.delete(
            path, headers={"Authorization": f"Bearer {token}"}
        )
        assert by_token.status_code == 401

        tech = await sign_in(fresh, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        refused = await fresh.delete(path, headers={CSRF_HEADER: tech})
        assert refused.status_code == 403

    assert (await client.get(path)).status_code == 200


async def test_deleting_a_message_unlinks_the_occurrence_its_result_decided(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    db_engine: AsyncEngine,
) -> None:
    """An occurrence still names a result of the message: the DELETE answers
    204, the occurrence stays and its result_id becomes NULL."""
    inbox = await add_inbox(sessions, "Vendor mail")
    clock = FakeClock()
    message = (await add_messages(sessions, inbox, clock))[0]
    dental = await make_client(client, csrf, DENTAL)
    nightly = await make_job(client, csrf, dental["id"], "Nightly server backup")
    job_id = uuid.UUID(nightly["id"])
    result = await add_result(
        sessions, clock, "success", job_id=job_id, raw_message_id=message
    )
    due = clock.now()
    async with sessions() as db:
        db.add(
            Occurrence(
                job_id=job_id,
                scheduled_for=due,
                deadline=due + timedelta(hours=8),
                state="verified",
                evaluated_at=due,
                result_id=result,
            )
        )
        await db.commit()

    gone = await client.delete(
        f"/api/v1/messages/{message}", headers={CSRF_HEADER: csrf}
    )
    assert gone.status_code == 204
    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                select(Occurrence.scheduled_for, Occurrence.result_id).where(
                    Occurrence.job_id == job_id
                )
            )
        ).all()
    assert [tuple(row) for row in rows] == [(due, None)]


async def add_state(
    sessions: async_sessionmaker[AsyncSession],
    job_id: uuid.UUID,
    at: datetime,
    *,
    last_success_at: datetime | None,
    verified: dict[datetime, uuid.UUID],
) -> None:
    """The job's evaluator state and one verified occurrence per result."""
    async with sessions() as db:
        db.add(
            JobStateRecord(
                job_id=job_id,
                state="ok",
                since=at,
                last_success_at=last_success_at,
                evaluated_at=at,
                job_updated_at=at,
            )
        )
        for due, result in verified.items():
            db.add(
                Occurrence(
                    job_id=job_id,
                    scheduled_for=due,
                    deadline=due + timedelta(hours=8),
                    state="verified",
                    evaluated_at=at,
                    result_id=result,
                )
            )
        await db.commit()


async def last_success(db_engine: AsyncEngine, job_id: uuid.UUID) -> datetime | None:
    query = select(JobStateRecord.last_success_at).where(
        JobStateRecord.job_id == job_id
    )
    async with db_engine.connect() as connection:
        return (await connection.execute(query)).scalar_one()


async def last_message(db_engine: AsyncEngine, inbox_id: uuid.UUID) -> datetime | None:
    query = select(Inbox.last_message_at).where(Inbox.id == inbox_id)
    async with db_engine.connect() as connection:
        return (await connection.execute(query)).scalar_one()


async def test_a_delete_derives_last_success_and_last_message_again(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    db_engine: AsyncEngine,
) -> None:
    """The newest success goes with its message: the job's last_success_at
    falls back to the newest remaining verified result, and the inbox's
    last_message_at to its newest remaining message. Deleting the last one
    leaves both NULL; a job whose time another result set is untouched."""
    inbox = await add_inbox(sessions, "Vendor mail")
    clock = FakeClock()
    first, second, third = await add_messages(sessions, inbox, clock)
    async with sessions() as db:
        rows = await db.scalars(
            select(RawMessage).where(RawMessage.id.in_((first, second, third)))
        )
        received = {row.id: row.received_at for row in rows}
    assert await last_message(db_engine, inbox.id) == received[third]
    dental = await make_client(client, csrf, DENTAL)
    nightly = await make_job(client, csrf, dental["id"], "Nightly server backup")
    other = await make_job(client, csrf, dental["id"], "Mail archive")
    job_id, other_id = uuid.UUID(nightly["id"]), uuid.UUID(other["id"])
    older = await add_result(
        sessions, clock, "success", job_id=job_id, raw_message_id=first
    )
    newer_at = clock.now()
    newer = await add_result(
        sessions, clock, "success", job_id=job_id, raw_message_id=third
    )
    unrelated_at = clock.now()
    unrelated = await add_result(
        sessions, clock, "success", job_id=other_id, raw_message_id=second
    )
    async with sessions() as db:
        older_row = await db.get(JobResult, older)
        assert older_row is not None
        older_at = older_row.received_at
    day = datetime(2027, 1, 4, tzinfo=newer_at.tzinfo)
    await add_state(
        sessions,
        job_id,
        newer_at,
        last_success_at=newer_at,
        verified={day: older, day + timedelta(days=1): newer},
    )
    await add_state(
        sessions,
        other_id,
        unrelated_at,
        last_success_at=unrelated_at,
        verified={day: unrelated},
    )

    gone = await client.delete(f"/api/v1/messages/{third}", headers={CSRF_HEADER: csrf})
    assert gone.status_code == 204
    assert await last_success(db_engine, job_id) == older_at
    assert await last_success(db_engine, other_id) == unrelated_at
    assert await last_message(db_engine, inbox.id) == received[second]

    # The other job's only success goes: its time becomes NULL.
    gone = await client.delete(
        f"/api/v1/messages/{second}", headers={CSRF_HEADER: csrf}
    )
    assert gone.status_code == 204
    assert await last_message(db_engine, inbox.id) == received[first]
    assert await last_success(db_engine, other_id) is None

    gone = await client.delete(f"/api/v1/messages/{first}", headers={CSRF_HEADER: csrf})
    assert gone.status_code == 204
    assert await last_success(db_engine, job_id) is None
    assert await last_message(db_engine, inbox.id) is None


async def test_a_message_delete_is_shown_as_activity(
    app: FastAPI,
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
    technician: AppUser,
) -> None:
    """Every user sees that an admin deleted a message and how many results
    went with it; no subject or sender, and no link to the gone page."""
    inbox = await add_inbox(sessions, "Vendor mail")
    clock = FakeClock()
    message = (await add_messages(sessions, inbox, clock))[0]
    await add_result(sessions, clock, "failed", raw_message_id=message)
    await add_result(sessions, clock, "failed", raw_message_id=message)
    gone = await client.delete(
        f"/api/v1/messages/{message}", headers={CSRF_HEADER: csrf}
    )
    assert gone.status_code == 204

    async with running(app) as fresh:
        await sign_in(fresh, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        config = await fresh.get("/api/v1/activity", params={"kind": "config"})
    assert config.status_code == 200
    deleted = [
        item for item in config.json()["items"] if item["summary"].startswith("Message")
    ]
    assert len(deleted) == 1
    assert deleted[0]["summary"] == "Message deleted (2 results)"
    assert deleted[0]["ref_kind"] is None and deleted[0]["ref_id"] is None
    assert "Nightly" not in config.text and "backup@example.com" not in config.text


async def test_a_message_shows_the_packs_its_claim_skipped(
    client: httpx.AsyncClient,
    csrf: str,
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """parse_skipped is in the list and the detail: pack, reason and the
    condition's JSON Pointer, nothing of the mail."""
    inbox = await add_inbox(sessions, "Vendor mail")
    first = (await add_messages(sessions, inbox, FakeClock()))[0]
    skipped = {"pack_id": "slow-tool", "reason": "timeout", "path": "/match/all/0"}
    async with sessions() as db:
        row = await db.get(RawMessage, first)
        assert row is not None
        row.parse_skipped = [skipped]
        await db.commit()
    detail = (await client.get(f"/api/v1/messages/{first}")).json()
    assert detail["parse_skipped"] == [skipped]
    listed = (await client.get("/api/v1/messages")).json()["items"]
    by_id = {item["id"]: item["parse_skipped"] for item in listed}
    assert by_id[str(first)] == [skipped]
    assert [] in by_id.values()

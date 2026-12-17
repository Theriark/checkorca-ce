"""/metrics (phase C10): six checkorca_ metrics behind METRICS_TOKEN.

The counters live in the process that does the work; the gauges are read
from the database on every scrape. Without METRICS_TOKEN (the safe default)
or with a wrong token every scrape answers 401.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from prometheus_client import generate_latest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.access import SYSTEM, AllowAllPolicy
from app.ingest.results import ParsedResult
from app.ingest.store import record_result, store_raw
from app.main import create_app
from app.ops import metrics
from app.repos.heartbeat import HeartbeatRepository
from app.repos.inboxes import InboxRepository
from app.settings import load_settings
from helpers import FakeClock, running

TOKEN = "ci-metrics-token-not-a-real-secret"
NOW = datetime(2027, 1, 4, 9, tzinfo=UTC)
MAIL = (
    b"From: Backup Server <backup@example.com>\r\n"
    b"Subject: [Failed] Nightly server backup\r\n"
    b"Message-ID: <metrics-1@backup.example.com>\r\n\r\n"
    b"Job Nightly server backup: Failed\r\n"
)
NAMES = (
    "checkorca_messages_received_total",
    "checkorca_results_total",
    "checkorca_unmatched",
    "checkorca_evaluator_lag_seconds",
    "checkorca_notification_failures_total",
    "checkorca_heartbeat_age_seconds",
)


def test_the_exposition_answers_the_six_metric_names() -> None:
    """The metric name snapshot: exactly the six names with their types,
    nothing else (no process or Python collector). A labelled counter has
    no sample before its first result, so the TYPE lines are the snapshot."""
    text = generate_latest(metrics.registry).decode()
    types = {
        line.split()[2]: line.split()[3]
        for line in text.splitlines()
        if line.startswith("# TYPE ")
    }
    assert types == {
        "checkorca_messages_received_total": "counter",
        "checkorca_results_total": "counter",
        "checkorca_unmatched": "gauge",
        "checkorca_evaluator_lag_seconds": "gauge",
        "checkorca_notification_failures_total": "counter",
        "checkorca_heartbeat_age_seconds": "gauge",
    }
    assert "# TYPE checkorca_results_total counter" in text
    assert {name.removesuffix("_total") for name in NAMES} == {
        metric.name for metric in metrics.registry.collect()
    }


@pytest.fixture
def app(
    db_engine: AsyncEngine,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> FastAPI:
    monkeypatch.setenv("METRICS_TOKEN", TOKEN)
    return create_app(load_settings(), static_dir=None, clock=clock)


async def test_metrics_is_refused_without_a_token() -> None:
    """The safe default: no METRICS_TOKEN in the environment, always 401."""
    async with running(create_app(load_settings(), static_dir=None)) as client:
        plain = await client.get("/metrics")
        assert plain.status_code == 401
        assert plain.headers["www-authenticate"] == "Bearer"
        bearer = await client.get(
            "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
        )
        assert bearer.status_code == 401


async def test_metrics_is_refused_with_a_wrong_token(client) -> None:
    wrong = await client.get(
        "/metrics", headers={"Authorization": "Bearer not-the-token"}
    )
    assert wrong.status_code == 401
    assert wrong.headers["www-authenticate"] == "Bearer"
    assert wrong.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize(
    "authorization",
    [f"Basic {TOKEN}", TOKEN, f"Token {TOKEN}", "Bearer", f"Bearer{TOKEN}"],
)
async def test_metrics_is_refused_without_the_bearer_scheme(
    client, authorization: str
) -> None:
    """The right token under another scheme, or bare, is refused."""
    refused = await client.get("/metrics", headers={"Authorization": authorization})
    assert refused.status_code == 401
    assert TOKEN not in refused.text


async def test_metrics_answers_with_the_token(client) -> None:
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    # C11-S info 7: no browser or proxy keeps the exposition.
    assert response.headers.get_list("cache-control") == ["no-store"]
    body = response.text
    for name in NAMES:
        assert name in body


async def test_the_gauges_read_the_database(
    client,
    db_engine: AsyncEngine,
    clock: FakeClock,
) -> None:
    """One unmatched result makes the gauge 1; a fresh heartbeat has age 0;
    with no job to evaluate the evaluator lag is 0."""
    policy = AllowAllPolicy()
    async with async_sessionmaker(db_engine, expire_on_commit=False)() as db:
        await record_result(
            db,
            policy,
            SYSTEM,
            ParsedResult(status="failed", job_name="Unknown job"),
            received_at=clock.now(),
        )
        await HeartbeatRepository(db, policy).beat(
            SYSTEM,
            at=clock.now(),
            holder="test-host pid 1",
            started_at=clock.now(),
        )
        await db.commit()
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert "checkorca_unmatched 1.0" in response.text
    assert "checkorca_evaluator_lag_seconds 0.0" in response.text
    assert "checkorca_heartbeat_age_seconds 0.0" in response.text


async def test_the_lag_gauge_is_the_age_of_the_oldest_owed_evaluation(
    client,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An evaluation owed for 90 seconds makes the lag gauge 90."""
    owed = clock.now() - timedelta(seconds=90)

    async def oldest_due(self: object, principal: object, *, now: datetime) -> datetime:
        return owed

    monkeypatch.setattr(metrics.DashboardRepository, "oldest_due", oldest_due)
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert "checkorca_evaluator_lag_seconds 90.0" in response.text


async def test_counters_count_stored_results_by_status(
    db_engine: AsyncEngine,
) -> None:
    """record_result moves the per-status counters (store_raw moves the
    message counter on every channel, duplicates included)."""
    before = metrics.registry.get_sample_value(
        "checkorca_results_total", {"status": "failed"}
    )
    policy = AllowAllPolicy()
    async with async_sessionmaker(db_engine, expire_on_commit=False)() as db:
        await record_result(
            db,
            policy,
            SYSTEM,
            ParsedResult(status="failed"),
            received_at=NOW,
        )
        await db.commit()
    after = metrics.registry.get_sample_value(
        "checkorca_results_total", {"status": "failed"}
    )
    assert after == (before or 0.0) + 1.0


async def test_a_scrape_before_any_heartbeat_reports_nan(client) -> None:
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert "checkorca_heartbeat_age_seconds NaN" in response.text


def _received() -> float:
    return metrics.registry.get_sample_value("checkorca_messages_received_total") or 0.0


def _results(status: str) -> float:
    value = metrics.registry.get_sample_value(
        "checkorca_results_total", {"status": status}
    )
    return value or 0.0


async def _add_inbox(db_engine: AsyncEngine) -> uuid.UUID:
    async with async_sessionmaker(db_engine, expire_on_commit=False)() as db:
        inbox, _ = await InboxRepository(db, AllowAllPolicy()).create(
            SYSTEM, kind="smtp", label="Vendor mail", now=NOW
        )
        await db.commit()
    return inbox.id


async def test_messages_received_moves_on_ingest_duplicates_included(
    client, db_engine: AsyncEngine
) -> None:
    """Each committed store_raw counts once, a duplicate too, and the scrape
    shows the new value."""
    inbox_id = await _add_inbox(db_engine)
    before = _received()
    for _ in range(2):
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as db:
            await store_raw(
                db,
                AllowAllPolicy(),
                SYSTEM,
                inbox_id=inbox_id,
                raw=MAIL,
                received_at=NOW,
            )
            await db.commit()
    assert _received() == before + 2
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert f"checkorca_messages_received_total {before + 2}" in response.text


async def test_rolled_back_ingest_is_not_counted(db_engine: AsyncEngine) -> None:
    """A message and a result whose transaction rolls back (or whose session
    closes without a commit) are not counted; the next commit counts only
    its own work."""
    inbox_id = await _add_inbox(db_engine)
    received, failed = _received(), _results("failed")
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sessions() as db:
        await store_raw(
            db, AllowAllPolicy(), SYSTEM, inbox_id=inbox_id, raw=MAIL, received_at=NOW
        )
        await record_result(
            db, AllowAllPolicy(), SYSTEM, ParsedResult(status="failed"), received_at=NOW
        )
        await db.rollback()
        await db.commit()
    async with sessions() as db:
        await record_result(
            db, AllowAllPolicy(), SYSTEM, ParsedResult(status="failed"), received_at=NOW
        )
    assert (_received(), _results("failed")) == (received, failed)
    async with sessions() as db:
        await record_result(
            db, AllowAllPolicy(), SYSTEM, ParsedResult(status="failed"), received_at=NOW
        )
        await db.commit()
    assert (_received(), _results("failed")) == (received, failed + 1)

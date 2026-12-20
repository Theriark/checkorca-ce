"""The ResultSource tick hook (app/worker/sources.py): runs a plugin's source
reports are stored like runs of the results API; a failing source is logged
and the next one goes on. CE has no source, so the hook does nothing."""

import asyncio
import dataclasses
import logging
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models import AppUser, JobResult
from app.ext.ingest import SourcedResult
from app.ext.loader import Extensions
from app.ingest.results import ParsedResult
from app.settings import load_settings
from app.worker import loop, sources
from app.worker.loop import WorkerContext, build_context
from app.worker.sources import poll_result_sources
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    FakeClock,
    make_client,
    make_job,
    sign_in,
)

CLIENT = "Harbour Freight Logistics"
JOB = "Warehouse NAS replication"


class Source:
    def __init__(self, name: str, runs: Sequence[SourcedResult] = ()) -> None:
        self.name = name
        self.runs = list(runs)
        self.polls: list[datetime] = []

    async def poll(self, now: datetime) -> Sequence[SourcedResult]:
        self.polls.append(now)
        return self.runs


class Failing:
    name = "failing"

    async def poll(self, now: datetime) -> Sequence[SourcedResult]:
        raise ConnectionError("vendor API down")


class Slow:
    name = "slow"

    async def poll(self, now: datetime) -> Sequence[SourcedResult]:
        await asyncio.sleep(60)
        return []


@pytest.fixture
async def context(
    db_engine: AsyncEngine, clock: FakeClock
) -> AsyncIterator[WorkerContext]:
    built = build_context(load_settings(), clock, extensions=Extensions())
    yield built
    await built.engine.dispose()


async def results(engine: AsyncEngine) -> list[JobResult]:
    async with async_sessionmaker(engine)() as db:
        query = select(JobResult).order_by(JobResult.job_name)
        return list((await db.scalars(query)).all())


def test_the_hook_runs_before_the_parse() -> None:
    hooks = list(loop.TICK_HOOKS)
    assert hooks.index(poll_result_sources) < hooks.index(loop.parse_messages)


async def test_ce_has_no_source_and_stores_nothing(
    context: WorkerContext, db_engine: AsyncEngine, clock: FakeClock
) -> None:
    assert context.result_sources == ()
    await poll_result_sources(context, clock.now())
    assert await results(db_engine) == []


async def test_runs_are_bound_by_job_id_by_name_or_left_unmatched(
    client: httpx.AsyncClient,
    admin: AppUser,
    context: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    harbour = await make_client(client, csrf, CLIENT)
    job = await make_job(client, csrf, harbour["id"], JOB)
    source = Source(
        "vendor",
        [
            SourcedResult(
                ParsedResult(status="success", job_name="a by id"), uuid.UUID(job["id"])
            ),
            SourcedResult(
                ParsedResult(status="failed", job_name=JOB, client_hint=CLIENT)
            ),
            SourcedResult(ParsedResult(status="warning", job_name="c unknown job")),
            SourcedResult(
                ParsedResult(status="success", job_name="d gone"), uuid.uuid4()
            ),
        ],
    )
    with_source = dataclasses.replace(context, result_sources=(source,))
    await poll_result_sources(with_source, clock.now())
    assert source.polls == [clock.now()]
    stored = {row.job_name: row for row in await results(db_engine)}
    assert str(stored["a by id"].job_id) == job["id"]
    assert str(stored[JOB].job_id) == job["id"]
    assert stored["c unknown job"].job_id is None
    # A job id that does not exist is no binding: the run waits in Unmatched.
    assert stored["d gone"].job_id is None
    assert {row.received_at for row in stored.values()} == {clock.now()}
    assert [row.raw_message_id for row in stored.values()] == [None] * 4


async def test_a_failing_source_is_logged_and_the_next_goes_on(
    context: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sources, "SOURCE_TIMEOUT", 0.05)
    good = Source(
        "good", [SourcedResult(ParsedResult(status="success", job_name="kept"))]
    )
    with_sources = dataclasses.replace(
        context, result_sources=(Failing(), Slow(), good)
    )
    with caplog.at_level(logging.INFO, logger="app.worker.sources"):
        await poll_result_sources(with_sources, clock.now())
    assert [row.job_name for row in await results(db_engine)] == ["kept"]
    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        "result source failing failed",
        "result source slow failed",
        "result source good: 1 runs stored",
    ]
    assert "vendor API down" not in messages[0]


async def test_a_run_the_table_cannot_hold_is_skipped(
    context: WorkerContext,
    db_engine: AsyncEngine,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = Source(
        "vendor",
        [
            SourcedResult(ParsedResult(status="exploded", job_name="bad")),  # type: ignore[arg-type]
            SourcedResult(ParsedResult(status="success", job_name="good")),
        ],
    )
    with caplog.at_level(logging.WARNING, logger="app.worker.sources"):
        await poll_result_sources(
            dataclasses.replace(context, result_sources=(source,)), clock.now()
        )
    assert [row.job_name for row in await results(db_engine)] == ["good"]
    assert (
        "result source vendor: a run was refused: status must be one of" in caplog.text
    )

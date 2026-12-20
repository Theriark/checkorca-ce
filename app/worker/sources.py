"""The ResultSource tick hook (rnd-report-2 5.3): runs that do not arrive as
e-mail, from the sources plugins add (app/ext/loader.py).

On every tick, before the parse, each source is asked for the runs reported
since its previous poll, within SOURCE_TIMEOUT. Each run is stored like a run
from the results API: with its job when the source names one that exists,
else bound by the matcher when it is sure of the job, else left in Unmatched.
The runs of one source are committed together; a source that raises, times
out or hands a run the table cannot hold is logged with its name and the
reason (never the run's content) and the next source goes on. A source must
hand a run again after a failed poll: the hook keeps no state of its own. CE
ships no source, so this hook does nothing there.
"""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Final

from app.access import SYSTEM
from app.ext.ingest import SourcedResult
from app.ingest.store import ResultRejected, record_result
from app.matcher.match import Bound
from app.repos.jobs import JobRepository

if TYPE_CHECKING:
    from app.worker.loop import WorkerContext

# Seconds one source may take for one poll.
SOURCE_TIMEOUT: Final = 30.0

logger = logging.getLogger(__name__)


async def poll_result_sources(context: WorkerContext, now: datetime) -> None:
    """Store the runs of every source; one source's failure stops only it."""
    for source in context.result_sources:
        name = str(getattr(source, "name", type(source).__name__))
        try:
            async with asyncio.timeout(SOURCE_TIMEOUT):
                runs = await source.poll(now)
            stored = await _store(context, runs, now, name)
        except Exception as error:
            logger.error("result source %s failed", name, exc_info=error)
            continue
        if stored:
            logger.info("result source %s: %d runs stored", name, stored)


async def _store(
    context: WorkerContext, runs: Sequence[SourcedResult], now: datetime, name: str
) -> int:
    """Store the runs in one transaction; the number stored."""
    stored = 0
    async with context.sessionmaker() as db:
        jobs = JobRepository(db, context.policy)
        matcher = await jobs.matcher(SYSTEM)
        for run in runs:
            job_id = run.job_id
            if job_id is not None and await jobs.get(SYSTEM, job_id) is None:
                job_id = None
            if job_id is None:
                found = matcher.match(run.result.job_name, run.result.client_hint)
                job_id = found.job_id if isinstance(found, Bound) else None
            try:
                await record_result(
                    db,
                    context.policy,
                    SYSTEM,
                    run.result,
                    received_at=now,
                    job_id=job_id,
                )
            except ResultRejected as error:
                logger.warning("result source %s: a run was refused: %s", name, error)
                continue
            stored += 1
        await db.commit()
    return stored

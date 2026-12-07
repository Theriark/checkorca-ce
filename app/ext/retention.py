"""The RetentionPolicy seam (rnd-report-2 5.3): how long data is kept.

The retention purge (app/ops/retention.py) asks the policy for the cutoffs of
one run. raw_before is the moment a raw message's purge_after must precede
(purge_after is received_at plus settings.retention_raw_days, written at
ingest, docs/ingest.md). A message stored while retention_raw_days was 0
has purge_after KEEP_FOREVER: it goes once its received_at precedes
raw_received_before (now minus the current retention_raw_days), and stays
while that is None. results_before and audit_before are the ages a result
and an audit event must not pass (received_at and at). CE ships
RetainBySettings, which reads the three retention settings of the settings row
(30, 90 and 365 days); EE can hold data longer (a legal hold answers with no
cutoff at all). Frozen in phase C12.

The policy decides only the three cutoffs. What a purge must always keep is
not a policy: open occurrences, each job's newest closed occurrence and the
newest consecutive_failures_to_alert closed ones that are not maintenance,
which the job state still reads (docs/evaluator.md).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from app.db.models import AppSettings

__all__ = ["KEEP_FOREVER", "Retention", "RetainBySettings", "RetentionPolicy"]

# purge_after of a message stored while retention_raw_days is 0 (store_raw).
KEEP_FOREVER: Final = datetime(9999, 12, 31, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Retention:
    """The cutoffs of one purge. None means no row of that kind is purged,
    however old it is."""

    raw_before: datetime | None
    results_before: datetime | None
    audit_before: datetime | None
    # For the messages with purge_after KEEP_FOREVER: the received_at they
    # must precede to go.
    raw_received_before: datetime | None = None


def _cutoff(now: datetime, days: int) -> datetime | None:
    """now minus days; a setting of zero or less keeps everything (None)."""
    return None if days <= 0 else now - timedelta(days=days)


class RetentionPolicy(Protocol):
    """The retention settings of one purge run."""

    def plan(self, row: AppSettings, now: datetime) -> Retention:
        """The cutoffs a purge at now uses for the settings row."""
        ...


class RetainBySettings:
    """CE: the retention settings of the settings row (30, 90 and 365 days).
    Raw messages go by their own purge_after (the setting of the day they
    arrived), those stored under a setting of 0 by the current setting;
    occurrences, flips and notifications follow the results cutoff."""

    def plan(self, row: AppSettings, now: datetime) -> Retention:
        return Retention(
            raw_before=now if row.retention_raw_days > 0 else None,
            results_before=_cutoff(now, row.retention_results_days),
            audit_before=_cutoff(now, row.retention_audit_days),
            raw_received_before=_cutoff(now, row.retention_raw_days),
        )

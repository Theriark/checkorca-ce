"""The results the demo seed made carry a hidden marker (phase C11).

job_result.seed_data (boolean, default false) marks a result the demo seed
made, so python -m app seed demo removes it even when the retention purge
has taken its mail (raw_message_id NULL) and nothing else ties it to the
seed. Only added, with a default, so the previous release keeps running on
this schema (one release back).

Results of an earlier seed are marked here when they are tied to it: their
mail is in the inbox the seed marked (inbox.seed_data), or their job belongs
to a client the seed marked (client.seed_data). An earlier seed's Unmatched
result whose mail the purge already took is tied to nothing any more; it is
marked only when every field is what that seed wrote, and only on an
installation the seed ran on (a marked inbox or client exists): no job, no
mail, job name 'Tape rotation backup' for one of the seed's two archive
clients, host FS-01, received at 05:12:00 UTC, and the run id the seed
derived from that moment (started ten minutes earlier). A real result never
has all of these together.

Revision ID: c12_seed_results
Revises: c12_pack_values
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c12_seed_results"
down_revision: str | None = "c12_pack_values"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What the seed wrote for its Unmatched mails; copied, so the migration does
# not change when the app does.
ORPHAN_JOB = "Tape rotation backup"
ORPHAN_CLIENTS = ("Example Archive Services", "Harrowgate Archive Services")
ORPHAN_HOST = "FS-01"


def upgrade() -> None:
    op.add_column(
        "job_result",
        sa.Column(
            "seed_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.execute(
        "UPDATE job_result SET seed_data = true WHERE "
        "raw_message_id IN (SELECT m.id FROM raw_message m "
        "JOIN inbox i ON i.id = m.inbox_id WHERE i.seed_data) "
        "OR job_id IN (SELECT j.id FROM job j "
        "JOIN client c ON c.id = j.client_id WHERE c.seed_data)"
    )
    op.execute(
        sa.text(
            "UPDATE job_result SET seed_data = true WHERE "
            "raw_message_id IS NULL AND job_id IS NULL "
            "AND job_name = :job AND client_hint IN (:old, :new) "
            "AND details ->> 'host' = :host "
            "AND to_char(received_at AT TIME ZONE 'UTC', 'HH24:MI:SS') = '05:12:00' "
            "AND run_id = 'run-' || to_char("
            "(received_at - interval '10 minutes') AT TIME ZONE 'UTC', "
            "'YYYYMMDD-HH24MI') "
            "AND (EXISTS (SELECT 1 FROM inbox WHERE seed_data) "
            "OR EXISTS (SELECT 1 FROM client WHERE seed_data))"
        ).bindparams(
            job=ORPHAN_JOB,
            old=ORPHAN_CLIENTS[0],
            new=ORPHAN_CLIENTS[1],
            host=ORPHAN_HOST,
        )
    )


def downgrade() -> None:
    op.drop_column("job_result", "seed_data")

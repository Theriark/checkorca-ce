"""Phase C11-B ingest columns: skipped packs, and the demo inbox's marker.

raw_message.parse_skipped (JSONB, default []): each pack the claim left out
for the message, with its reason and the JSON Pointer of the condition.
inbox.seed_data (boolean, default false): true only for the inbox the demo
seed creates, so python -m app seed demo removes that inbox and never a
real one with the same label. An inbox an earlier seed made is marked here
when it is tied to that seed run (the same created_at as its clients).
Both columns are only added, with defaults, so the previous release keeps
running on this schema (one release back) and ignores them.

Revision ID: c11_ingest
Revises: c9_notify
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c11_ingest"
down_revision: str | None = "c9_notify"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What the demo seed of C8-B wrote (app/seed/demo.py INBOX_LABEL and
# SEED_NOTE), copied: a migration must not change when the app does.
DEMO_INBOX_LABEL = "Demo alerts (seed data)"
DEMO_CLIENT_NOTE = "Seed data"


def upgrade() -> None:
    op.add_column(
        "raw_message",
        sa.Column(
            "parse_skipped",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "inbox",
        sa.Column(
            "seed_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    # The demo inbox an earlier seed made (Development, Stage): the smtp
    # inbox with the seed's label whose created_at is that of the seed's
    # clients (the seed creates both at one moment). A real inbox with the
    # same label is not tied to a seed run and stays unmarked.
    op.execute(
        sa.text(
            "UPDATE inbox SET seed_data = true "
            "WHERE kind = 'smtp' AND label = :label "
            "AND created_at IN (SELECT created_at FROM client WHERE notes = :note)"
        ).bindparams(label=DEMO_INBOX_LABEL, note=DEMO_CLIENT_NOTE)
    )


def downgrade() -> None:
    op.drop_column("inbox", "seed_data")
    op.drop_column("raw_message", "parse_skipped")

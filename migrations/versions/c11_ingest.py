"""Phase C11-B ingest columns: skipped packs, and the demo inbox's marker.

raw_message.parse_skipped (JSONB, default []): each pack the claim left out
for the message, with its reason and the JSON Pointer of the condition.
inbox.seed_data (boolean, default false): true only for the inbox the demo
seed creates, so python -m app seed demo removes that inbox and never a
real one with the same label. Both only added, with defaults, so the
previous release keeps running on this schema (one release back) and
ignores them.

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


def downgrade() -> None:
    op.drop_column("inbox", "seed_data")
    op.drop_column("raw_message", "parse_skipped")

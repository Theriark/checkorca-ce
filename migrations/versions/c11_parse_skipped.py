"""The packs a message's claim skipped, kept on the message (phase C11-B).

One column, raw_message.parse_skipped (JSONB, default []): each pack the
claim left out for the message, with its reason and the JSON Pointer of the
condition. Only added, with a default, so the previous release keeps running
on this schema (one release back) and ignores it.

Revision ID: c11_parse_skipped
Revises: c9_notify
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c11_parse_skipped"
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


def downgrade() -> None:
    op.drop_column("raw_message", "parse_skipped")

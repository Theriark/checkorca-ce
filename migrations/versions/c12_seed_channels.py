"""The notification channels the demo seed makes carry a hidden marker
(phase A-1).

channel.seed_data (boolean, default false) marks the three channels the demo
seed creates (Service desk e-mail, Operations Slack, Ticketing webhook), so
python -m app seed demo removes them with the rest of the demo data and
creates them again from the DEV_DEMO_* settings. No existing channel is
marked: channels made by a person stay theirs. Only added, with a default,
so the previous release keeps running on this schema (one release back).

Revision ID: c12_seed_channels
Revises: c12_seed_results
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c12_seed_channels"
down_revision: str | None = "c12_seed_results"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "channel",
        sa.Column(
            "seed_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("channel", "seed_data")

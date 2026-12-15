"""The demo clients' marker becomes a hidden column (phase C11).

client.seed_data (boolean, default false) marks a client the demo seed
made, as inbox.seed_data marks its inbox, so nothing a user sees has to say
where the data came from. A client an earlier seed made is marked here by the
rule the seed itself used: the note 'Seed data' and the seed's created_at
(the seed creates its 20 clients and its inbox at one moment). Then that
note is cleared, and the marked inbox's old label gets a neutral one. A real
client keeps its note and is never marked. Only added, with a default, so
the previous release keeps running on this schema (one release back).

Revision ID: c11_seed_marker
Revises: c11_ingest
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c11_seed_marker"
down_revision: str | None = "c11_ingest"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What the earlier seed wrote, and the inbox label it uses now; copied, so
# the migration does not change when the app does.
OLD_CLIENT_NOTE = "Seed data"
OLD_INBOX_LABEL = "Demo alerts (seed data)"
NEW_INBOX_LABEL = "Backup alerts"
# The earlier seed made this many clients at one created_at.
SEED_CLIENTS = 20


def upgrade() -> None:
    op.add_column(
        "client",
        sa.Column(
            "seed_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.execute(
        sa.text(
            "UPDATE client SET seed_data = true WHERE notes = :note AND ("
            "created_at IN (SELECT created_at FROM inbox WHERE seed_data) "
            "OR created_at IN (SELECT created_at FROM client WHERE notes = :note "
            "GROUP BY created_at HAVING count(*) >= :count))"
        ).bindparams(note=OLD_CLIENT_NOTE, count=SEED_CLIENTS)
    )
    op.execute(
        sa.text(
            "UPDATE client SET notes = '' WHERE seed_data AND notes = :note"
        ).bindparams(note=OLD_CLIENT_NOTE)
    )
    op.execute(
        sa.text(
            "UPDATE inbox SET label = :new WHERE seed_data AND label = :old"
        ).bindparams(new=NEW_INBOX_LABEL, old=OLD_INBOX_LABEL)
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE client SET notes = :note WHERE seed_data AND notes = ''"
        ).bindparams(note=OLD_CLIENT_NOTE)
    )
    op.drop_column("client", "seed_data")

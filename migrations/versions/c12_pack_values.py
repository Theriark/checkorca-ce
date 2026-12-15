"""Neutral pack value names: unverified and public-documentation.

The pack status unverified-synthetic becomes unverified, and the fixture
origin synthetic becomes public-documentation (the pack was written from the
vendor's public documentation). parser_pack.status and its CHECK change, and
the Pack YAML stored in parser_pack.yaml is rewritten to the new names: its
status line and every fixture origin, comments and layout kept. A text that
the line rewrite cannot change is written out again as plain YAML. Built-in
rows are also replaced from the shipped files at the worker's next sync.

No release has shipped the old names, so the previous release does not need
to run on this schema. The loader still reads the old names (a pack exported
before this revision imports as it is) and a save stores the new ones.

Revision ID: c12_pack_values
Revises: c11_seed_marker
Create Date: 2026-12-15
"""

import logging
import re
from collections.abc import Sequence

import sqlalchemy as sa
import yaml
from alembic import op

revision: str = "c12_pack_values"
down_revision: str | None = "c11_seed_marker"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copied from app/parsers (model.py and loader.py): a migration must not
# change when the app does.
OLD_STATUS, NEW_STATUS = "unverified-synthetic", "unverified"
OLD_ORIGIN, NEW_ORIGIN = "synthetic", "public-documentation"

logger = logging.getLogger("migrations.c12_pack_values")


def _status_line(name: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?m)^(status:[ \t]*)(['\"]?){re.escape(name)}\2(?=[ \t]*(?:#.*)?$)"
    )


def _origin(name: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?m)(\borigin:[ \t]*)(['\"]?){re.escape(name)}\2(?=[ \t]*(?:[,}}#]|$))"
    )


def _rename(
    document: object, statuses: dict[str, str], origins: dict[str, str]
) -> object:
    if not isinstance(document, dict):
        return document
    renamed = dict(document)
    status = renamed.get("status")
    if isinstance(status, str) and status in statuses:
        renamed["status"] = statuses[status]
    fixtures = renamed.get("fixtures")
    if isinstance(fixtures, list):
        items: list[object] = []
        for item in fixtures:
            origin = item.get("origin") if isinstance(item, dict) else None
            if isinstance(origin, str) and origin in origins:
                item = {**item, "origin": origins[origin]}
            items.append(item)
        renamed["fixtures"] = items
    return renamed


def _renamed_paths(document: object, renamed: object) -> list[str]:
    """The JSON Pointer of each name _rename changed."""
    if not isinstance(document, dict) or not isinstance(renamed, dict):
        return []
    paths = ["/status"] if document.get("status") != renamed.get("status") else []
    before, after = document.get("fixtures"), renamed.get("fixtures")
    if isinstance(before, list) and isinstance(after, list):
        paths += [
            f"/fixtures/{index}/origin"
            for index, (old, new) in enumerate(zip(before, after, strict=True))
            if old != new
        ]
    return paths


def _log(pack_id: str, paths: list[str], reason: str) -> None:
    """A row the line rewrite did not change in place: the pack id, the
    renamed fields' JSON Pointers and why, never a value or the YAML text."""
    fields = sorted({path.rsplit("/", 1)[-1] for path in paths})
    logger.debug(
        "c12_pack_values: pack %s, fields %s at %s: %s",
        pack_id,
        ", ".join(fields),
        ", ".join(paths),
        reason,
        extra={
            "pack_id": pack_id,
            "fields": fields,
            "paths": paths,
            "reason": reason,
        },
    )


def _rewrite(
    pack_id: str, text: str, status: tuple[str, str], origin: tuple[str, str]
) -> str:
    """The text with the status and origin names changed, or as it is when it
    is not YAML or names neither."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        _log(pack_id, [], "stored text is not YAML, left as it is")
        return text
    renamed = _rename(document, dict([status]), dict([origin]))
    if renamed == document:
        return text
    rewritten = _status_line(status[0]).sub(rf"\g<1>\g<2>{status[1]}\g<2>", text)
    rewritten = _origin(origin[0]).sub(rf"\g<1>\g<2>{origin[1]}\g<2>", rewritten)
    try:
        if yaml.safe_load(rewritten) == renamed:
            return rewritten
        reason = "line rewrite reads differently, written as plain YAML"
    except yaml.YAMLError:
        reason = "line rewrite is not YAML, written as plain YAML"
    _log(pack_id, _renamed_paths(document, renamed), reason)
    return yaml.safe_dump(renamed, sort_keys=False, allow_unicode=True)


def _migrate(status: tuple[str, str], origin: tuple[str, str]) -> None:
    connection = op.get_bind()
    op.drop_constraint(op.f("ck_parser_pack_status"), "parser_pack", type_="check")
    connection.execute(
        sa.text("UPDATE parser_pack SET status = :new WHERE status = :old"),
        {"old": status[0], "new": status[1]},
    )
    rows = connection.execute(
        sa.text(
            "SELECT id, yaml FROM parser_pack WHERE yaml LIKE :old OR yaml LIKE :origin"
        ),
        {"old": f"%{status[0]}%", "origin": f"%{origin[0]}%"},
    ).all()
    for pack_id, text in rows:
        rewritten = _rewrite(pack_id, text, status, origin)
        if rewritten != text:
            connection.execute(
                sa.text("UPDATE parser_pack SET yaml = :yaml WHERE id = :id"),
                {"yaml": rewritten, "id": pack_id},
            )
    op.create_check_constraint(
        op.f("ck_parser_pack_status"),
        "parser_pack",
        f"status IN ('verified', '{status[1]}')",
    )


def upgrade() -> None:
    _migrate((OLD_STATUS, NEW_STATUS), (OLD_ORIGIN, NEW_ORIGIN))


def downgrade() -> None:
    _migrate((NEW_STATUS, OLD_STATUS), (NEW_ORIGIN, OLD_ORIGIN))

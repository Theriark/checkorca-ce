"""Every fixture of every built-in pack gives its expected results.

A pack is app/parsers/packs/<id>.yaml with its fixtures in
app/parsers/packs/fixtures/<id>/: <name>.eml and <name>.expected.json, listed
in the pack. New packs (C6-I) only add files; this module finds them.
"""

import email
import re
from dataclasses import replace
from email import policy
from pathlib import Path

import pytest

from app.parsers.engine import Parsed, apply, mail_from_raw, parse
from app.parsers.loader import (
    FIXTURES_DIR,
    PACKS_DIR,
    Fixture,
    builtin_packs,
    pack_fixtures,
)
from app.parsers.model import Pack
from helpers import giveaways

PACKS = builtin_packs()
# Plan, task and card references of the crew's work (C6-I, dev-work-plan,
# legal R-11, Jira THE-2225, Orca task ids), which mean nothing to an admin.
PLAN_ID = re.compile(
    r"\b(?:C\d+-[A-Z]+|R-\d+|THE-\d+|task_[0-9a-f]{6,})\b|work-plan"
    r"|\bplan amendment\b",
    re.IGNORECASE,
)
FIXTURES = [fixture for pack in PACKS for fixture in pack_fixtures(pack)]


def fixture_id(fixture: Fixture) -> str:
    return f"{fixture.pack_id}/{fixture.name}"


def test_the_generic_keywords_pack_is_built_in() -> None:
    assert "generic-keywords" in {pack.id for pack in PACKS}
    assert len({pack.id for pack in PACKS}) == len(PACKS)


@pytest.mark.parametrize("fixture", FIXTURES, ids=fixture_id)
def test_a_fixture_gives_its_expected_results(fixture: Fixture) -> None:
    outcome = parse(PACKS, mail_from_raw(fixture.raw))
    if not fixture.expected:
        # Mail the pack must not parse: another pack or none claims it.
        assert not (isinstance(outcome, Parsed) and outcome.pack_id == fixture.pack_id)
        return
    assert isinstance(outcome, Parsed), outcome
    assert outcome.pack_id == fixture.pack_id
    got = tuple(replace(result, spans=()) for result in outcome.results)
    assert got == fixture.expected


@pytest.mark.parametrize("fixture", FIXTURES, ids=fixture_id)
def test_a_fixture_belongs_to_its_class(fixture: Fixture) -> None:
    statuses = [result.status for result in fixture.expected]
    if fixture.kind == "unmatched":
        assert statuses == []
    elif fixture.kind == "digest":
        assert len(statuses) > 1
    else:
        assert statuses == [fixture.kind]


@pytest.mark.parametrize("fixture", FIXTURES, ids=fixture_id)
def test_every_span_points_at_its_value(fixture: Fixture) -> None:
    mail = mail_from_raw(fixture.raw)
    pack = next(pack for pack in PACKS if pack.id == fixture.pack_id)
    outcome = apply(pack, mail)
    assert isinstance(outcome, Parsed), outcome
    texts = {"body": mail.body, "subject": mail.subject, "from": mail.sender}
    texts["to"] = mail.to
    for result in outcome.results:
        for span in result.spans:
            found = texts[span.source][span.start : span.end]
            assert found.strip(), span
            if span.field in ("job_name", "client_hint", "run_id"):
                assert " ".join(found.split()) == getattr(result, span.field)


@pytest.mark.parametrize("pack", PACKS, ids=lambda pack: pack.id)
def test_every_fixture_file_is_listed_by_its_pack(pack: Pack) -> None:
    listed = {ref.name for ref in pack.fixtures}
    folder = FIXTURES_DIR / pack.id
    files = {path.name for path in folder.iterdir()} if folder.exists() else set()
    expected = {f"{name}.eml" for name in listed}
    expected |= {f"{name}.expected.json" for name in listed}
    assert files == expected


@pytest.mark.parametrize("pack", PACKS, ids=lambda pack: pack.id)
def test_an_unverified_pack_has_documentation_fixtures_only(pack: Pack) -> None:
    if pack.status == "unverified":
        assert {ref.origin for ref in pack.fixtures} <= {"public-documentation"}


def test_every_fixture_comes_from_documentation_or_real_mail() -> None:
    assert FIXTURES
    assert {fixture.origin for fixture in FIXTURES} <= {"public-documentation", "real"}


def test_no_shipped_pack_file_says_synthetic() -> None:
    """Admins see the pack YAML; nothing shipped reads as test data, in the
    files as written nor in a mail's decoded text (base64, quoted-printable)."""
    found: list[str] = []
    for path in sorted(PACKS_DIR.rglob("*")):
        if not path.is_file():
            continue
        texts = [path.read_text("utf-8")]
        if path.suffix == ".eml":
            mail = email.message_from_bytes(path.read_bytes(), policy=policy.default)
            texts += [
                part.get_content()
                for part in mail.walk()
                if part.get_content_maintype() == "text"
            ]
        if any("synthetic" in text.lower() for text in texts):
            found.append(str(path.relative_to(PACKS_DIR)))
    assert found == []


@pytest.mark.parametrize("path", sorted(PACKS_DIR.glob("*.yaml")), ids=str)
def test_no_shipped_pack_reads_as_test_data(path: Path) -> None:
    """Technicians and admins see each shipped pack's YAML on the pack page,
    comments included: none of #48's giveaway words, and no plan or task id."""
    text = path.read_text("utf-8")
    assert giveaways(path.name, text) == []
    assert PLAN_ID.findall(text) == []


def test_the_pack_check_finds_a_plan_id() -> None:
    assert PLAN_ID.findall("# Vendor X notifications (dev-work-plan C6-I).")
    assert PLAN_ID.findall("# See THE-2225 and legal R-11.")
    assert not PLAN_ID.findall("# MSP360 Managed Backup, ISO-8601 times, NAS-01")

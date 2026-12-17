"""Fail when a pytest JUnit report has a skipped test or no test at all.

A lost DATABASE_URL makes the PostgreSQL tests skip; CI must not read that as a pass.
An expected failure (pytest.mark.xfail) is reported as skipped too, with the type
pytest.xfail. It passes only when its test is on ALLOWED_XFAILS: the C11-S security
findings, each held as an xfail(strict=True) test until its fix lands
(docs/security-review.md). Any other xfail, any unexpected pass of an xfail test
(XPASS) and any other skip fail the job. pyproject.toml sets xfail_strict, so an
XPASS also fails pytest itself.

tests/test_repository_files.py pins ALLOWED_XFAILS to exactly the xfail tests in
tests/: the fix task of a finding removes its entry here together with the test's
xfail mark, in the same change.
Usage: python .github/scripts/no_skips.py <junit.xml>
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Test ids as <JUnit classname>::<function>, without parameters: every
# parametrization of an allowed function is allowed.
ALLOWED_XFAILS = frozenset(
    {
        # C11-S finding 1 (Low, Integration): the IMAP host and the SSRF never set.
        "tests.security.test_ssrf_outbound"
        "::test_an_imap_inbox_never_names_a_link_local_or_metadata_host",
        # C11-S finding 2 (Low, Backend): the last four characters of an IMAP password.
        "tests.security.test_secret_canary::test_no_part_of_an_imap_password_is_shown",
        # C11-S finding 3 (Low, Integration): generic-keywords /status_rules/8.
        "tests.security.test_regex_dos"
        "::test_the_body_keyword_rule_looks_behind_only_after_a_negation",
    }
)
XFAIL_TYPE = "pytest.xfail"
XPASS_MESSAGE = "xfail-marked test passes unexpectedly"


def case_id(case: ET.Element) -> str:
    """The case's classname::function, its parameters dropped."""
    name = case.get("name", "").split("[", 1)[0]
    return f"{case.get('classname', '')}::{name}"


def problems(report: Path) -> list[str]:
    """Each reason the report fails the gate, as an ::error:: line."""
    root = ET.parse(report).getroot()
    cases = list(root.iter("testcase"))
    skipped: list[str] = []
    xpassed: list[str] = []
    unlisted: list[str] = []
    allowed = 0
    for case in cases:
        mark = case.find("skipped")
        if mark is None:
            continue
        ident = case_id(case)
        full = f"{case.get('classname', '')}::{case.get('name', '')}"
        if mark.get("type") == XFAIL_TYPE:
            if ident in ALLOWED_XFAILS:
                allowed += 1
            else:
                unlisted.append(full)
        elif mark.get("message") == XPASS_MESSAGE:
            xpassed.append(full)
        else:
            skipped.append(full)
    print(
        f"pytest: {len(cases)} tests, {len(skipped)} skipped, "
        f"{allowed} allowed expected failures"
    )
    found: list[str] = []
    if skipped:
        found.append(
            f"::error::{len(skipped)} test(s) were skipped; CI requires zero skips "
            f"(is DATABASE_URL set?): {', '.join(skipped)}"
        )
    if unlisted:
        found.append(
            f"::error::{len(unlisted)} xfail test(s) not on ALLOWED_XFAILS "
            f"(.github/scripts/no_skips.py): {', '.join(unlisted)}"
        )
    if xpassed:
        found.append(
            f"::error::{len(xpassed)} xfail test(s) passed unexpectedly; remove the "
            f"xfail mark and its ALLOWED_XFAILS entry: {', '.join(xpassed)}"
        )
    if not cases:
        found.append("::error::no test ran")
    return found


def main(argv: list[str]) -> int:
    found = problems(Path(argv[1]))
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

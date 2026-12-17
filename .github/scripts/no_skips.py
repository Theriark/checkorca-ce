"""Fail when a pytest JUnit report has a skipped test or no test at all.

A lost DATABASE_URL makes the PostgreSQL tests skip; CI must not read that as a pass.
An expected failure (pytest.mark.xfail) is reported as skipped too, with the type
pytest.xfail; it is counted apart and allowed: the security findings of C11-S are
xfail(strict=True) tests, which fail the run once the defect is fixed.
Usage: python .github/scripts/no_skips.py <junit.xml>
"""

import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
cases = list(root.iter("testcase"))
marks = [case.find("skipped") for case in cases]
xfailed = sum(
    1 for mark in marks if mark is not None and mark.get("type") == "pytest.xfail"
)
skipped = sum(1 for mark in marks if mark is not None) - xfailed
print(f"pytest: {len(cases)} tests, {skipped} skipped, {xfailed} expected failures")
if skipped:
    print(
        f"::error::{skipped} test(s) were skipped; "
        "CI requires zero skips (is DATABASE_URL set?)"
    )
    sys.exit(1)
if not cases:
    print("::error::no test ran")
    sys.exit(1)

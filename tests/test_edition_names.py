"""CE carries no other edition's name and no licence gate (phase C12-B, E-1).

The shipped code and web app say "community" only: no paid edition's product
name, no licence key, trial or upgrade prompt. An edition reaches CE only
through the extension API (app/ext), which names editions in general terms.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# What a CE file must never say, case-insensitive.
FORBIDDEN = re.compile(
    r"checkorca[ _-]?(?:ee|enterprise|pro|business|cloud)\b"
    r"|enterprise[ _-]edition"
    r"|licen[cs]e[ _-]?(?:key|server|check)"
    r"|\btrial (?:period|licen[cs]e|ends)"
    r"|upgrade to (?:the )?(?:paid|pro|enterprise|business)"
    r"|\bpaywall",
    re.IGNORECASE,
)
# The shipped parts: the app, the web app's source and the image's files.
SHIPPED = ("app/", "frontend/src/", "frontend/index.html", "Dockerfile", "NOTICE")


def shipped_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", *SHIPPED],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [ROOT / name for name in listed if (ROOT / name).is_file()]


def test_the_shipped_files_are_found() -> None:
    names = {path.relative_to(ROOT).as_posix() for path in shipped_files()}
    assert "app/ext/entitlements.py" in names
    assert any(name.startswith("frontend/src/") for name in names)


def test_no_other_edition_name_or_licence_gate_ships() -> None:
    found = []
    for path in shipped_files():
        if path.suffix in {".png", ".ico", ".woff2", ".svg"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            if FORBIDDEN.search(line):
                found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert found == []


def test_the_check_finds_a_name() -> None:
    for line in (
        "Checkorca EE adds SSO",
        "enter your licence key",
        "upgrade to Enterprise",
        "checkorca_enterprise.plugin",
    ):
        assert FORBIDDEN.search(line), line
    for line in ('edition = "community"', "an edition adds single sign-on"):
        assert not FORBIDDEN.search(line), line

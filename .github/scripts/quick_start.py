"""Print the shell commands of docs/quick-start.md for the compose smoke test.

ci.yml job 9 runs the quick start as a reader does, so the page cannot drift
from what works. Sections:

  install  the sh blocks of steps 1 and 2, without `git clone` and `cd` (CI
           has already checked out the commit under test; a clone would test
           the default branch instead)
  restart  the stop and start lines of "Stop, start, remove"
  remove   the last line of "Stop, start, remove" (everything, the database too)

Usage: python .github/scripts/quick_start.py install|restart|remove
"""

import re
import sys
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "docs" / "quick-start.md"
BLOCK = re.compile(r"^```sh\n(.*?)^```$", re.MULTILINE | re.DOTALL)
SKIPPED = ("git clone ", "cd ")


def section(text: str, heading: str) -> str:
    """The text under the level-2 heading that starts with `heading`."""
    pattern = rf"^## {re.escape(heading)}.*?$(.*?)(?=^## |\Z)"
    match = re.search(pattern, text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise SystemExit(f"docs/quick-start.md has no heading '## {heading}'")
    return match.group(1)


def commands(text: str, heading: str) -> list[str]:
    blocks = BLOCK.findall(section(text, heading))
    if not blocks:
        raise SystemExit(f"'## {heading}' of docs/quick-start.md has no sh block")
    return "".join(blocks).splitlines()


def main(which: str) -> str:
    text = PAGE.read_text(encoding="utf-8")
    if which == "install":
        lines = commands(text, "1. ") + commands(text, "2. ")
        return "\n".join(line for line in lines if not line.startswith(SKIPPED))
    lines = [line for line in commands(text, "Stop, start, remove") if line.strip()]
    if which == "restart":
        return "\n".join(lines[:2])
    if which == "remove":
        return lines[-1]
    raise SystemExit(__doc__)


if __name__ == "__main__":
    print(main(sys.argv[1] if len(sys.argv) == 2 else ""))

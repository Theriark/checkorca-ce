"""The compose smoke test (ci.yml job 9) runs docs/quick-start.md (C11-P).

.github/scripts/quick_start.py takes the commands from the page itself, so a
change to the page changes what CI runs; these tests fail when the page no
longer has the commands the smoke test relies on.
"""

import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "quick_start.py"


def commands(section: str) -> list[str]:
    printed = subprocess.run(
        [sys.executable, str(SCRIPT), section],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return printed.splitlines()


def test_install_is_the_env_file_and_compose_up_of_the_page() -> None:
    lines = commands("install")
    assert lines[0] == "cat > .env <<EOF"
    for key in ("POSTGRES_PASSWORD=", "SECRET_KEY=", "FERNET_KEY=", "BASE_URL="):
        assert any(line.startswith(key) for line in lines), key
    assert "chmod 600 .env" in lines
    assert "docker compose up -d --build --wait" in lines
    assert "curl http://localhost:8080/readyz" in lines
    # CI tests the checked-out commit: no clone of the default branch.
    assert not any(line.startswith(("git clone ", "cd ")) for line in lines)


def test_restart_and_remove_come_from_the_stop_start_section() -> None:
    restart = [line.split("#")[0].strip() for line in commands("restart")]
    assert restart == ["docker compose stop", "docker compose up -d --wait"]
    remove = commands("remove")
    assert len(remove) == 1 and remove[0].startswith("docker compose down -v")


def test_unknown_section_is_refused() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "deploy"], capture_output=True, text=True
    )
    assert done.returncode != 0


def test_compose_smoke_job_runs_the_page() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = yaml.safe_load(workflow)["jobs"]["compose-smoke"]
    script = "\n".join(step.get("run", "") for step in job["steps"])
    for section in ("install", "restart", "remove"):
        assert f".github/scripts/quick_start.py {section}" in script
    assert "bash scripts/smoke.sh" in script
    # The smoke test no longer writes its own .env.
    assert ".env.ci" not in script

"""The skip guard of CI job 2 (.github/scripts/no_skips.py) and its allow-list.

ALLOWED_XFAILS must name exactly the xfail tests in tests/ (today C11-S
finding 2 of docs/security-review.md; findings 1 and 3 are fixed), so adding
or removing an expected failure is a deliberate edit of the script. The fix
task of a finding removes the test's xfail mark and its ALLOWED_XFAILS entry
in the same change; this test fails until both are gone.
"""

import ast
import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "no_skips.py"
TESTS = ROOT / "tests"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("no_skips", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ALLOWED: frozenset[str] = load_script().ALLOWED_XFAILS


def is_xfail(node: ast.expr) -> bool:
    """pytest.mark.xfail, called or not."""
    target = node.func if isinstance(node, ast.Call) else node
    return ast.unparse(target) == "pytest.mark.xfail"


def xfail_tests() -> dict[str, ast.Call | ast.expr]:
    """Every test function marked xfail under tests/, as classname::function
    (the id CI's JUnit report gives it), with its mark."""
    found: dict[str, ast.Call | ast.expr] = {}
    for path in sorted(TESTS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        classname = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                for decorator in node.decorator_list:
                    if is_xfail(decorator):
                        found[f"{classname}::{node.name}"] = decorator
    return found


# The open C11-S findings. Findings 1 (the IMAP host) and 3 (the generic-keywords
# negated-success rule) are fixed: their tests pass and are no longer listed.
OPEN_FINDINGS = frozenset(
    {"tests.security.test_secret_canary::test_no_part_of_an_imap_password_is_shown"}
)


def test_the_allow_list_is_exactly_the_xfail_tests() -> None:
    assert set(xfail_tests()) == set(ALLOWED)
    assert ALLOWED == OPEN_FINDINGS


def test_every_allowed_xfail_is_a_strict_c11s_finding() -> None:
    for name, mark in xfail_tests().items():
        assert isinstance(mark, ast.Call), name
        keywords = {item.arg: item.value for item in mark.keywords}
        # Strict, either by the mark or by xfail_strict; never strict=False.
        strict = keywords.get("strict")
        assert strict is None or ast.literal_eval(strict) is True, name
        reason = ast.literal_eval(keywords["reason"])
        assert reason.startswith("C11-S finding "), name


def test_xfail_is_strict_by_default_and_never_imperative() -> None:
    """xfail_strict makes an unexpected pass a failure; pytest.xfail() inside
    a test would escape the allow-list check above."""
    options = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["pytest"]
    assert options["ini_options"]["xfail_strict"] is True
    for path in sorted(TESTS.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                assert ast.unparse(node.func) != "pytest.xfail", path


def junit(*cases: str) -> str:
    body = "".join(cases)
    return (
        f'<testsuites><testsuite tests="{len(cases)}">{body}</testsuite></testsuites>'
    )


def case(classname: str, name: str, inner: str = "") -> str:
    return f'<testcase classname="{classname}" name="{name}">{inner}</testcase>'


ALLOWED_ID = sorted(ALLOWED)[0]
ALLOWED_CLASS, ALLOWED_NAME = ALLOWED_ID.split("::")
XFAIL = '<skipped type="pytest.xfail" message="C11-S finding" />'
SKIP = '<skipped type="pytest.skip" message="no database">/x.py:1</skipped>'
XPASS = '<skipped message="xfail-marked test passes unexpectedly" />'
PASSED = case("tests.test_cli", "test_ok")


def run_guard(tmp_path: Path, report: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "junit.xml"
    path.write_text(report)
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_an_allowed_xfail_passes(tmp_path: Path) -> None:
    report = junit(PASSED, case(ALLOWED_CLASS, f"{ALLOWED_NAME}[param]", XFAIL))
    done = run_guard(tmp_path, report)
    assert done.returncode == 0, done.stdout
    assert "1 allowed expected failures" in done.stdout
    assert "::error::" not in done.stdout


@pytest.mark.parametrize(
    ("cases", "words"),
    [
        (
            (PASSED, case("tests.test_cli", "test_new_xfail", XFAIL)),
            "not on ALLOWED_XFAILS (.github/scripts/no_skips.py): "
            "tests.test_cli::test_new_xfail",
        ),
        (
            (PASSED, case("tests.api.test_auth_api", "test_login", SKIP)),
            "were skipped; CI requires zero skips (is DATABASE_URL set?): "
            "tests.api.test_auth_api::test_login",
        ),
        (
            (PASSED, case(ALLOWED_CLASS, ALLOWED_NAME, XPASS)),
            f"passed unexpectedly; remove the xfail mark and its ALLOWED_XFAILS "
            f"entry: {ALLOWED_ID}",
        ),
        ((), "::error::no test ran"),
    ],
    ids=["unlisted-xfail", "skip", "xpass", "no-tests"],
)
def test_the_guard_fails(tmp_path: Path, cases: tuple[str, ...], words: str) -> None:
    done = run_guard(tmp_path, junit(*cases))
    assert done.returncode == 1
    assert words in done.stdout

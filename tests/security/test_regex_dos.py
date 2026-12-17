"""C11-S checklist, regex DoS: catastrophic patterns in a pack finish within
the engine's limits (50 ms per pattern, 5 s per mail) and the bench's, or
fail the one mail with a readable reason; the regexes of the shipped packs
stay linear on adversarial input.

Timing: the regex module counts CPU time of the process. The shipped-pack
sweep runs on 32 KiB inputs with the full 50 ms per pattern, several times
the cost a linear pattern has there, and checks the growth from 8 to 32 KiB,
so a slower CI runner does not make it flaky while a backtracking pattern
(quadratic or worse) still fails it. Mail and packs are synthetic.
"""

import re
import time
from math import isqrt
from typing import Any

import httpx
import pytest
import regex
import yaml

from app.db.models import AppUser
from app.ingest.mime import MAX_TEXT
from app.parsers.engine import (
    DEADLINE,
    REGEX_TIMEOUT,
    Mail,
    Parsed,
    ParseFailed,
    Unmatched,
    parse,
)
from app.parsers.loader import builtin_packs, parse_pack
from app.parsers.model import Pack
from helpers import ADMIN_EMAIL, ADMIN_PASSWORD, CSRF_HEADER, sign_in

BUILTIN = builtin_packs()


def prime_below(limit: int) -> int:
    return next(
        n for n in range(limit - 1, 1, -1) if all(n % d for d in range(2, isqrt(n) + 1))
    )


# A run of ones of prime length: ^(11+?)\1+$ tries every divisor first.
RUNAWAY = r"^(11+?)\1+$"
ONES = "1" * prime_below(200_000)
# Classic catastrophic patterns and an input each that makes them backtrack.
CATASTROPHIC = [
    (RUNAWAY, ONES),
    (r"(a+)+$", "a" * 40 + "!"),
    (r"^(a|aa)+$", "a" * 60 + "!"),
    (r"^(a|a?)+b$", "a" * 60),
    (r"^(\w+\s?)*$", "word " * 30 + "!"),
    (r"(.*a){25}", "a" * 30 + "b" * 50_000),
    (r"^(([a-z])+.)+[A-Z]([a-z])+$", "a" * 60 + "!"),
    (r"(?:x+x+)+y", "x" * 5_000),
]
# Seconds a mail may take beyond the engine's deadline (scheduling slack).
SLACK = 1.0


def pack_document(pattern: str, where: str) -> dict[str, Any]:
    """A pack that claims mail from example.com; pattern is a status rule
    (where: record) or its only body condition (where: claim)."""
    document: dict[str, Any] = {
        "id": "hostile-tool",
        "version": 1,
        "vendor": "Hostile Tool",
        "status": "unverified",
        "match": {"all": [{"from": r"@example\.com"}]},
        "status_rules": [{"status": "failed", "regex": "(?i)failed"}],
    }
    if where == "claim":
        document["match"]["all"].append({"body": pattern})
    else:
        document["status_rules"].insert(0, {"status": "failed", "regex": pattern})
    return document


def hostile_pack(pattern: str, where: str) -> Pack:
    return parse_pack(yaml.safe_dump(pack_document(pattern, where)))


def mail(body: str, subject: str = "Report") -> Mail:
    return Mail(sender="alerts@example.com", subject=subject, body=body)


@pytest.mark.parametrize(("pattern", "attack"), CATASTROPHIC)
@pytest.mark.parametrize("where", ["claim", "record"])
def test_a_catastrophic_pattern_ends_within_the_engine_limits(
    pattern: str, attack: str, where: str
) -> None:
    pack = hostile_pack(pattern, where)
    started = time.monotonic()
    outcome = parse([pack, *BUILTIN], mail(attack))
    took = time.monotonic() - started
    assert took < DEADLINE + SLACK
    # A slow claim condition leaves the pack out; a slow pattern of the
    # claiming pack fails this one mail and names the pattern.
    if isinstance(outcome, ParseFailed):
        assert outcome.reason in {"timeout", "deadline", "memory"}
        assert outcome.path.startswith(("/status_rules/", "/match/"))
    else:
        assert isinstance(outcome, Parsed | Unmatched)


def test_the_runaway_pattern_really_runs_away() -> None:
    """The table is hostile: without the limit the runaway pattern needs far
    more than the 50 ms a pattern gets (the regex module defuses some of the
    others itself)."""
    with pytest.raises(TimeoutError):
        regex.compile(RUNAWAY).search(ONES, timeout=REGEX_TIMEOUT)


async def test_the_bench_answers_a_catastrophic_pack_in_time(
    client: httpx.AsyncClient, admin: AppUser
) -> None:
    """packs/test in its child process: the hostile pack fails on its
    pattern, the answer arrives well inside the bench timeout, and the web
    process answers meanwhile."""
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    raw = (
        "From: Backup <alerts@example.com>\r\nTo: x@example.com\r\n"
        "Subject: Report\r\n\r\n" + ONES + "\r\n"
    )
    started = time.monotonic()
    answer = await client.post(
        "/api/v1/packs/test",
        json={
            "raw": raw,
            "pack": yaml.safe_dump(pack_document(RUNAWAY, "record")),
        },
        headers={CSRF_HEADER: csrf},
    )
    took = time.monotonic() - started
    assert answer.status_code == 200, answer.text
    assert took < DEADLINE + 10
    body = answer.json()
    assert body["outcome"] == "error", body
    assert body["reason"] in {"timeout", "deadline"}
    assert body["path"] == "/status_rules/0/regex"
    assert (await client.get("/api/v1/auth/me")).status_code == 200


def shipped_patterns() -> list[tuple[str, regex.Pattern[str]]]:
    found: list[tuple[str, regex.Pattern[str]]] = []
    for pack in BUILTIN:
        for condition in (*pack.match_all, *pack.match_any):
            found.append((f"{pack.id}{condition.path}", condition.pattern))
        if pack.split is not None:
            found.append((f"{pack.id}/split", pack.split))
        for extractor in (*pack.fields, *pack.details):
            if extractor.pattern is not None:
                found.append((f"{pack.id}{extractor.path}", extractor.pattern))
        for rule in pack.status_rules:
            found.append((f"{pack.id}{rule.path}", rule.pattern))
    return found


SHIPPED = shipped_patterns()
# Runs that make a backtracking pattern work: single characters, separators,
# line breaks, the keywords the packs look for, negations, labels.
UNITS = [
    "a",
    " ",
    "\t",
    "\n",
    "\r\n",
    "1",
    ":",
    "-",
    "[",
    "a ",
    "a\t:",
    " :",
    "Job: ",
    "Error: ",
    "Status: ",
    "not ",
    "no errors ",
    "0 errors, ",
    "failed ",
    "successfully ",
    "complete ",
    "x" * 300 + "\n",
]


def adversarial(pattern: regex.Pattern[str]) -> list[str]:
    """The units, plus the words of the pattern itself, as runs."""
    words = re.findall(r"[A-Za-z]{3,}", pattern.pattern)[:12]
    units = [*UNITS, " ".join(words) + " \t: ", "\n".join(f"{w}:" for w in words)]
    return [unit for unit in units if unit]


def run(unit: str, size: int) -> str:
    return (unit * (size // len(unit) + 1))[:size]


def cost(pattern: regex.Pattern[str], text: str) -> float:
    """CPU seconds of one search; a timeout is infinite."""
    started = time.process_time()
    try:
        pattern.search(text, concurrent=True, timeout=REGEX_TIMEOUT)
    except TimeoutError:
        return float("inf")
    return time.process_time() - started


def test_the_shipped_packs_have_patterns() -> None:
    assert len(BUILTIN) >= 8
    assert len(SHIPPED) > 100


@pytest.mark.parametrize(("where", "pattern"), SHIPPED, ids=[w for w, _ in SHIPPED])
def test_every_shipped_pattern_stays_linear_on_adversarial_input(
    where: str, pattern: regex.Pattern[str]
) -> None:
    slow = []
    for unit in adversarial(pattern):
        large = cost(pattern, run(unit, 32 * 1024))
        if large == float("inf"):
            slow.append((unit[:20], "timeout at 32 KiB"))
            continue
        if large < 0.004:
            continue
        small = cost(pattern, run(unit, 8 * 1024))
        if large > 10 * max(small, 0.0004):
            slow.append((unit[:20], f"{small:.4f}s at 8 KiB, {large:.4f}s at 32 KiB"))
    assert slow == []


def top_level_alternatives(pattern: str) -> list[str]:
    """The alternatives of pattern at depth 0 (escapes, groups and character
    classes respected)."""
    parts: list[str] = []
    depth, in_class, start, index = 0, False, 0, 0
    while index < len(pattern):
        char = pattern[index]
        if char == "\\":
            index += 2
            continue
        if in_class:
            in_class = char != "]"
        elif char == "[":
            in_class = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "|" and depth == 0:
            parts.append(pattern[start:index])
            start = index + 1
        index += 1
    parts.append(pattern[start:])
    return parts


LOOK_BEHIND = regex.compile(r"\(\?<[=!]")
# The words a look-behind of the rule may need before a keyword.
NEGATIONS = regex.compile(
    r"(?i)\b(?:not|never|cannot|unable[ \t]+to|\w+n['’]t|no|without|zero|0|did)\b"
)


def look_behinds_run(pattern: regex.Pattern[str], body: str) -> int:
    """How many look-behinds the pattern evaluates on body, counted without a
    clock: each alternative that matches its words first and looks behind
    them after evaluates its look-behind once per match of those words (its
    trigger, the part before the look-behind), whether a negation is there or
    not. Alternatives without a look-behind count nothing."""
    flags, _, rest = pattern.pattern.partition(")")
    assert flags.startswith("(?")
    total = 0
    for alternative in top_level_alternatives(rest):
        found = LOOK_BEHIND.search(alternative)
        if found is None:
            continue
        trigger = regex.compile(f"{flags})" + alternative[: found.start()])
        total += sum(1 for _ in trigger.finditer(body))
    return total


def test_the_look_behind_count_follows_the_words_of_the_body() -> None:
    """The counter itself: a body without the rule's words runs no
    look-behind, each success word runs those of its alternatives."""
    rule = body_keyword_rule()
    assert look_behinds_run(rule, run("backup ", 4096)) == 0
    assert look_behinds_run(rule, "the copy was not completed") == 1
    assert look_behinds_run(rule, "finished successfully") == 3


def body_keyword_rule() -> regex.Pattern[str]:
    generic = next(pack for pack in BUILTIN if pack.id == "generic-keywords")
    return next(
        rule.pattern
        for rule in generic.status_rules
        if rule.path == "/status_rules/8/regex"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "C11-S finding 3: generic-keywords /status_rules/8 runs a look-behind "
        "per success word, about 2.4 times its 50 ms on a 256 KiB body of them"
    ),
)
def test_the_body_keyword_rule_looks_behind_only_after_a_negation() -> None:
    """Finding 3, counted instead of timed. The rule's success alternatives
    match the keyword first and then look behind it for a negation, so every
    success word costs a variable-length look-behind, negation or not. On a
    full-size body (MAX_TEXT) of 'successfully' that is 40,330 look-behinds;
    measured at about 3 microseconds each, about 120 ms of CPU against the 50
    ms each pattern gets, and the mail fails as a timeout. The count does not
    depend on the runner's speed, so this test cannot pass by a faster CPU.

    The fix the review names (docs/security-review.md, finding 3) matches the
    negation first and the keyword after it: then a look-behind, if any, runs
    only where a negation is, the count below is at most the number of
    negations in the body (none here), this test passes, xfail_strict turns
    that into a failure, and the fix task removes the xfail mark and its
    ALLOWED_XFAILS entry (.github/scripts/no_skips.py) together. A different
    fix must make this property hold, or change this test with the review."""
    body = run("successfully ", MAX_TEXT)
    negations = sum(1 for _ in NEGATIONS.finditer(body))
    assert negations == 0
    assert look_behinds_run(body_keyword_rule(), body) <= negations

"""C11-S checklist, regex DoS: catastrophic patterns in a pack finish within
the engine's limits (50 ms per pattern, 5 s per mail) and the bench's, or
fail the one mail with a readable reason; the regexes of the shipped packs
stay linear on adversarial input.

Timing: the regex module counts CPU time of the process. The shipped-pack
sweep runs on 32 KiB inputs with the full 50 ms per pattern, several times
the cost a linear pattern has there, and checks the growth from 8 to 32 KiB,
so a slower CI runner does not make it flaky while a backtracking pattern
(quadratic or worse) still fails it. The built-in patterns are also held
to a cost bound on full-size bodies, as a ratio to a baseline pattern timed
on the same body, so the bound does not depend on the runner's speed. Mail
and packs are synthetic.
"""

import random
import re
import time
from math import isqrt
from pathlib import Path
from typing import Any

import httpx
import pytest
import regex
import yaml

from app.db.models import AppUser
from app.ingest.mime import MAX_DECODED_INPUT, MAX_TEXT
from app.parsers.engine import (
    DEADLINE,
    REGEX_TIMEOUT,
    Mail,
    Parsed,
    ParseFailed,
    Unmatched,
    mail_from_raw,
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


# The cost of every built-in pattern against a baseline on the same body,
# so the bound holds on a slow runner and a fast one alike (finding 3 of
# docs/security-review.md). The baseline does one look-ahead per character
# and finds nothing: about 19 ms of CPU on a full-size body on the reference
# machine (VM-05), where the bound, 1.5, is about 28 ms against the 50 ms each
# pattern gets. A subject is never longer than mime.MAX_DECODED_INPUT, so a
# subject pattern runs on that much of the body and is measured against the
# full-size baseline, like the share of a full search it is.
BASELINE = regex.compile(r"(?s).(?=\x00)")
COST_BOUND = 1.5
FAILURE_WORDS = (
    "fail failed failure failing fails unsuccessful abort aborted error errors "
    "critical warn warning warnings partial partially degraded"
).split()
SUCCESS_WORDS = (
    "success successful successfully succeeded succeed succeeds complete "
    "completed completes finish finished ok done passed run started running"
).split()
NEGATION_WORDS = [
    "not",
    "never",
    "cannot",
    "unable to",
    "no",
    "without",
    "zero",
    "0",
    "did",
    "did not",
    "knot",
    "xnever",
    "xunable to",
]
CONTRACTIONS = ["n't", "'t", "’t", "didn't", "didn’t", "wasn't", "wasn’t", "can't"]
FILLERS = (
    "be been yet fully completely entirely quite always actually properly "
    "correctly recent"
).split()


def cost_units() -> list[str]:
    """Each word of the status rules and each letter alone, then every
    negation followed by every filler (one and two of them) and by the first
    letters of a keyword: the bodies on which a rule starts the most matches
    it cannot finish."""
    singles = [*FAILURE_WORDS, *SUCCESS_WORDS, *NEGATION_WORDS, *CONTRACTIONS]
    letters = list("abcdefghijklmnopqrstuvwxyz")
    units = [f"{word} " for word in [*singles, *FILLERS, *letters]]
    for negation in [*NEGATION_WORDS, *CONTRACTIONS]:
        units += [f"{negation} {filler} " for filler in FILLERS]
        units += [f"{negation} be {filler} " for filler in ("be", "fully", "yet")]
        units += [f"{negation} c ", f"{negation} co ", f"{negation} s "]
    for failure in ("failed", "errors", "warning", "degraded"):
        units += [f"no {failure} ", f"0 {failure} ", f"without {failure} "]
        units += [f"{failure}: 0 "]
    for success in ("successfully", "succeeded", "completed"):
        units += [f"{filler} {success} " for filler in ("be", "been", "fully")]
        units += [f"no {success} ", f"knot {success} "]
    return list(dict.fromkeys(units))


COST_UNITS = cost_units()


def scoped_patterns() -> list[tuple[str, regex.Pattern[str], bool]]:
    """Every pattern of every built-in pack, read from the packs, and whether
    it reads a header (at most MAX_DECODED_INPUT characters)."""
    found: list[tuple[str, regex.Pattern[str], bool]] = []
    for pack in BUILTIN:
        for condition in (*pack.match_all, *pack.match_any):
            found.append(
                (
                    f"{pack.id}{condition.path}",
                    condition.pattern,
                    condition.where in HEADERS,
                )
            )
        if pack.split is not None:
            found.append((f"{pack.id}/split", pack.split, False))
        for extractor in (*pack.fields, *pack.details):
            if extractor.pattern is not None:
                found.append(
                    (
                        f"{pack.id}{extractor.path}",
                        extractor.pattern,
                        extractor.where in HEADERS,
                    )
                )
        for rule in pack.status_rules:
            found.append((f"{pack.id}{rule.path}", rule.pattern, rule.where in HEADERS))
    return found


HEADERS = {"subject", "from", "to"}
SCOPED = scoped_patterns()


def cpu_ms(pattern: regex.Pattern[str], text: str) -> float:
    """CPU milliseconds of one search (the clock of the regex timeout); a
    search past a second counts as infinite."""
    started = time.process_time()
    try:
        pattern.search(text, concurrent=True, timeout=1.0)
    except TimeoutError:
        return float("inf")
    return (time.process_time() - started) * 1000


def best_ratio(pattern: regex.Pattern[str], text: str, body: str) -> float:
    """Best of 5 of the pattern on text over best of 5 of the baseline on
    body, measured in turns so a busy moment touches both alike."""
    mine, base = float("inf"), float("inf")
    for _ in range(5):
        base = min(base, cpu_ms(BASELINE, body))
        mine = min(mine, cpu_ms(pattern, text))
    return mine / base


def test_the_cost_bodies_hold_every_negation_and_filler() -> None:
    assert len(BUILTIN) >= 8 and len(SCOPED) > 150
    generic = next(pack for pack in BUILTIN if pack.id == "generic-keywords")
    assert len(generic.status_rules) >= 20
    for unit in ("not be ", "cannot yet ", "n't fully ", "didn't be be ", "no failed "):
        assert unit in COST_UNITS
    assert len(run("not be ", MAX_TEXT)) == MAX_TEXT


def test_a_subject_is_never_longer_than_the_decoded_input_cap() -> None:
    raw = (
        b"From: a@example.com\r\nSubject: " + b"backup " * 50_000 + b"\r\n\r\nbody\r\n"
    )
    assert len(mail_from_raw(raw).subject) <= MAX_DECODED_INPUT


@pytest.mark.parametrize("unit", COST_UNITS)
def test_every_builtin_pattern_costs_at_most_the_bound_on_a_full_size_body(
    unit: str,
) -> None:
    """Finding 3: on a full-size body (MAX_TEXT) of one word or one negation
    and filler repeated, no pattern of any built-in pack costs more than
    COST_BOUND times the baseline. Up to generic-keywords version 5 the
    negated-success rule cost 3 to 4 times the baseline on bodies such as
    'not ' and "didn't " (60 to 75 ms on VM-05, past the 50 ms timeout)."""
    body = run(unit, MAX_TEXT)
    head = body[:MAX_DECODED_INPUT]
    base = min(cpu_ms(BASELINE, body) for _ in range(3))
    slow = []
    for where, pattern, header in SCOPED:
        text = head if header else body
        if cpu_ms(pattern, text) <= COST_BOUND * base / 2:
            continue
        ratio = best_ratio(pattern, text, body)
        if ratio > COST_BOUND:
            slow.append((where, round(ratio, 2)))
    assert slow == []


@pytest.mark.parametrize(
    ("body", "status", "span"),
    [
        ("the copy was not completed", "failed", "completed"),
        ("The backup could not be fully completed.", "failed", "completed"),
        ("Backup wasn’t finished", "failed", "finished"),
        ("there was no recent successful backup", "failed", "successful"),
        ("the job did not run", "failed", "run"),
        ("the job didn't run", "failed", "run"),
        ("The copy cannot yet be completed", "failed", "completed"),
        ("unable to complete the copy", "failed", "complete"),
        ("the copy never finished", "failed", "finished"),
        ("finished successfully", "success", "finished successfully"),
        ("it should be successful next time", "unknown", None),
        ("not a word about it; completed", "unknown", None),
        ("the casino success", "unknown", None),
        ("knot completed", "unknown", None),
    ],
)
def test_a_negated_success_word_fails_the_mail_on_the_word_itself(
    body: str, status: str, span: str | None
) -> None:
    """The negation rules fail the same mail as generic-keywords 4 did, and
    the span the UI highlights covers only the keyword."""
    outcome = parse(BUILTIN, mail(body, subject="Nightly backup"))
    assert isinstance(outcome, Parsed) and outcome.pack_id == "generic-keywords"
    (result,) = outcome.results
    assert result.status == status
    found = [s for s in result.spans if s.field == "status"]
    assert [body[s.start : s.end] for s in found] == ([span] if span else [])


# generic-keywords version 4, the last version with one combined rule per
# status and scope: its statuses are the reference.
V4 = parse_pack(
    (Path(__file__).parent / "data" / "generic-keywords-v4.yaml").read_text("utf-8")
)
FUZZ_WORDS = [
    *FAILURE_WORDS,
    *SUCCESS_WORDS,
    *NEGATION_WORDS,
    *CONTRACTIONS,
    *FILLERS,
    "casino",
    "the",
    "x",
    "backup",
    "Errors:",
    "Error:",
    "none",
    "no.",
    ",",
    ";",
    ":",
    "=",
    "(",
    ")",
    "Errors: 0",
    "Status: ok",
    "Result: failed",
]


def fuzz_mail(rnd: random.Random) -> Mail:
    words = [rnd.choice(FUZZ_WORDS) for _ in range(rnd.randint(1, 14))]
    gaps = [rnd.choice([" ", " ", " ", "  ", "\t", "\n", ""]) for _ in words]
    subject = " ".join(rnd.choice(FUZZ_WORDS) for _ in range(rnd.randint(0, 6)))
    body = "".join(word + gap for word, gap in zip(words, gaps, strict=True))
    return mail(body, subject=f"Nightly backup {subject}")


@pytest.mark.parametrize("seed", range(4))
def test_the_split_rules_give_the_statuses_of_version_4(seed: int) -> None:
    """Statuses are those of version 4 on every mail. The status span is too,
    except where version 4 found several failures in one text: a rule per
    negation then marks the first failure its rule finds, which version 4
    also matches there, but later in the text than the leftmost one it
    marked."""
    rnd = random.Random(seed)
    generic = next(pack for pack in BUILTIN if pack.id == "generic-keywords")
    moved = 0
    for _ in range(2500):
        sent = fuzz_mail(rnd)
        before = parse([V4], sent)
        after = parse([generic], sent)
        assert isinstance(before, Parsed) and isinstance(after, Parsed)
        (old,), (new,) = before.results, after.results
        assert new.status == old.status, sent
        old_span = [s for s in old.spans if s.field == "status"]
        new_span = [s for s in new.spans if s.field == "status"]
        if new_span == old_span:
            continue
        moved += 1
        (was,), (now,) = old_span, new_span
        text = sent.subject if now.source == "subject" else sent.body
        where = "subject" if now.source == "subject" else "record"
        same = [
            r for r in V4.status_rules if r.status == new.status and r.where == where
        ]
        keyword_rule = same[0] if where == "subject" else same[-1]
        again = keyword_rule.pattern.match(text, now.start)
        assert new.status == "failed" and was.source == now.source, sent
        assert was.start < now.start and again and again.end() == now.end, sent
    assert moved < 100


def test_a_full_size_body_of_success_words_parses_in_time() -> None:
    """The mail of finding 3 now gives a result instead of a timeout."""
    outcome = parse(
        BUILTIN, mail(run("successfully ", MAX_TEXT), subject="Nightly backup")
    )
    assert isinstance(outcome, Parsed), outcome
    assert outcome.pack_id == "generic-keywords"

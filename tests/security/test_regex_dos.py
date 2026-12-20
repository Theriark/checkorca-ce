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
import zlib
from datetime import UTC, datetime
from math import isqrt
from pathlib import Path
from typing import Any

import httpx
import pytest
import regex
import yaml

from app.db.models import AppUser
from app.ingest.mime import MAX_DECODED_INPUT, MAX_HEADER_BYTES, MAX_TEXT
from app.parsers.bench import run as bench_run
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
from app.parsers.loader import builtin_packs, pack_fixtures, parse_pack
from app.parsers.model import Pack
from app.worker.parse import parse_message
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


# Openings of the lines whose rest a built-in status rule reads (Synology's
# "Backup task ... has failed", the "Status:" rows). A body of such lines
# makes a rule that starts at the opening read every line to its end, which
# a body of words alone never does.
LINE_OPENINGS = ("Backup task ", "The data backup task ", "Status: ")
LINE_LENGTH = 255
# Openings a Synology rule's look-behind refuses, so a whole negated phrase
# matches and the look-behind then fails on every line: the slowest path.
NEAR_OPENINGS = (
    "The data backup task ",
    "Data backup task ",
    "x backup task ",
    "Backup taskx ",
)
NEAR_NEGATIONS = ("not", "never", "cannot", "n't", "couldn't")
NEAR_FILLERS = ("", "yet ", "be ", "yet be ", "been ")
NEAR_KEYWORDS = ("complete", "succeeded", "run", "failed", "partially completed")


def line_units() -> list[str]:
    """Lines of LINE_LENGTH characters: an opening, then one word, negation,
    contraction or letter repeated, or a negation and be repeated. Then short
    lines that complete a negated phrase after an opening that fails the
    look-behind."""
    words = [*NEGATION_WORDS, *CONTRACTIONS, *"acfhinprsw"]
    words += ["is", "was", "has been", "failedx", "cancel", "partially"]
    words += [f"{negation} be" for negation in ("not", "never", "cannot", "n't")]
    units = [
        (opening + f"{word} " * LINE_LENGTH)[:LINE_LENGTH] + "\n"
        for opening in LINE_OPENINGS
        for word in words
    ]
    units += [
        f"{opening}{negation} {filler}{keyword}\n"
        for opening in NEAR_OPENINGS
        for negation in NEAR_NEGATIONS
        for filler in NEAR_FILLERS
        for keyword in NEAR_KEYWORDS
    ]
    return units


COST_UNITS = cost_units() + line_units()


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
    lines = [unit for unit in COST_UNITS if unit.startswith("Backup task ")]
    assert any(line.startswith("Backup task n't n't ") for line in lines)
    assert all(len(line) == LINE_LENGTH + 1 and line[-1] == "\n" for line in lines)
    assert "Data backup task cannot yet be run\n" in COST_UNITS
    assert "The data backup task couldn't been partially completed\n" in COST_UNITS


# Subjects longer than MAX_DECODED_INPUT in each form a header can take:
# plain, folded, RFC 2047 words (quoted-printable, base64, empty, glued to
# plain text). A header rule reads only what mail_from_raw keeps.
LONG_SUBJECTS = {
    "plain": "backup " * 30_000,
    "folded": "\r\n ".join(["backup"] * 20_000),
    "quoted-printable": " ".join(["=?utf-8?q?backup=20x?="] * 5_000),
    "base64": " ".join(["=?utf-8?b?YmFja3VwIHh4eA==?="] * 5_000),
    "empty words": "=?x?q??=a" * 10_000,
    "glued words": "a=?utf-8?q?b?=" * 10_000,
}


def long_subject_mail(subject: str, tail: str = "") -> bytes:
    return (
        b"From: alerts@example.com\r\nSubject: "
        + (subject + tail).encode("ascii")
        + b"\r\n\r\nbody\r\n"
    )


@pytest.mark.parametrize("form", LONG_SUBJECTS)
def test_a_subject_is_never_longer_than_the_decoded_input_cap(form: str) -> None:
    raw = long_subject_mail(LONG_SUBJECTS[form])
    assert MAX_DECODED_INPUT < len(raw) < MAX_HEADER_BYTES
    assert len(mail_from_raw(raw).subject) <= MAX_DECODED_INPUT


def marker_pack() -> str:
    """A pack whose only failed rule reads the subject for a word that a long
    subject carries only past MAX_DECODED_INPUT characters."""
    document = pack_document(r"(?i)\bmarkerword\b", "record")
    document["status_rules"] = [
        {"status": "failed", "in": "subject", "regex": r"(?i)\bmarkerword\b"}
    ]
    return yaml.safe_dump(document)


@pytest.mark.parametrize("form", LONG_SUBJECTS)
def test_a_long_subject_is_cut_before_the_rules_run(form: str) -> None:
    """The worker (every receiver: SMTP, IMAP, HTTP raw mail, .eml upload)
    and the test bench (POST packs/test) both read the stored raw mail with
    mail_from_raw, so a header rule never sees past the cap."""
    raw = long_subject_mail(LONG_SUBJECTS[form], " markerword")
    pack = parse_pack(marker_pack())
    worker = parse_message([pack], zlib.compress(raw), datetime.now(UTC))
    assert isinstance(worker, Parsed), worker
    assert [r.status for r in worker.results] == ["unknown"]
    bench_answer = bench_run([], marker_pack(), raw)
    assert len(bench_answer["mail"]["subject"]) <= MAX_DECODED_INPUT
    assert [r["status"] for r in bench_answer["results"]] == ["unknown"]
    short = long_subject_mail("Report", " markerword")
    worker = parse_message([pack], zlib.compress(short), datetime.now(UTC))
    assert isinstance(worker, Parsed)
    assert [r.status for r in worker.results] == ["failed"]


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


# The Synology packs at version 2, the last version with one combined failed
# rule per scope that reads the "backup task" line from its start: their
# statuses are the reference for one rule per negation.
SYNOLOGY_IDS = ("synology-abb", "synology-hyperbackup")
SYNOLOGY_V2 = {
    pack.id: pack
    for pack in (
        parse_pack(
            (Path(__file__).parent / "data" / f"{name}-v2.yaml").read_text("utf-8")
        )
        for name in SYNOLOGY_IDS
    )
}
SYNOLOGY = {pack.id: pack for pack in BUILTIN if pack.id in SYNOLOGY_IDS}
SYNOLOGY_CLAIM = {
    "synology-abb": "Active Backup for Business",
    "synology-hyperbackup": "Hyper Backup",
}
TASK_OPENINGS = [
    "Backup task ",
    "The backup task ",
    "The data backup task ",
    "  backup task ",
    "\tThe  data  backup\ttask ",
    "THE BACKUP TASK ",
    "backup task",
    "Backup taskx ",
    "x backup task ",
]
SYNOLOGY_WORDS = (
    "failed cancelled canceled aborted fail cancel abort not never cannot "
    "can't couldn't wasn't hasn’t n't didn't knot NOT Not yet be been complete "
    "completed COMPLETED succeeded success successful run running partially "
    "PARTIALLY has Has was is task backup The x NAS-01 : - ( ) 0 errors."
).split()
SYNOLOGY_PHRASES = [
    "has partially completed",
    "was partially successful",
    "partially completed",
    "has been completed",
    "was completed",
    "is succeeded",
    "has  been\tcompleted",
]


def negated_completion(rnd: random.Random) -> str:
    negation = rnd.choice(
        ["not", "never", "cannot", "couldn't", "wasn’t", "n't", "did not", "has not"]
    )
    gap = rnd.choice([" ", "  ", "\t"])
    filler = rnd.choice(["", "yet ", "be ", "been ", "yet be ", "yet been ", "be be "])
    word = rnd.choice(["completed", "complete", "succeeded", "successful", "run"])
    return negation + gap + filler + word


def synology_line(rnd: random.Random) -> str:
    if rnd.random() < 0.1:
        dense = ["not be ", "n't be ", "not yet be ", "cannot be ", "never been "]
        dense += ["not ", "n't ", "is ", "has been "]
        words = [rnd.choice(dense) for _ in range(rnd.randint(5, 80))]
        ending = rnd.choice(["completed", "run", "", "failed"])
        return rnd.choice(TASK_OPENINGS) + "".join(words) + ending
    parts = [rnd.choice(TASK_OPENINGS)] if rnd.random() < 0.6 else []
    for _ in range(rnd.randint(0, 14)):
        roll = rnd.random()
        if roll < 0.25:
            parts.append(negated_completion(rnd))
        elif roll < 0.32:
            parts.append(rnd.choice(SYNOLOGY_PHRASES))
        else:
            parts.append(rnd.choice(SYNOLOGY_WORDS))
        parts.append(rnd.choice([" ", " ", "  ", "\t", ""]))
    if rnd.random() < 0.15:
        # Around the 240 characters a rule reads after the opening.
        width = rnd.choice([200, 230, 235, 238, 240, 245, 260])
        parts.insert(1 if parts else 0, "x" * width + " ")
    return "".join(parts)


def synology_mail(rnd: random.Random, pack_id: str) -> Mail:
    claim = SYNOLOGY_CLAIM[pack_id]
    lines = [synology_line(rnd) for _ in range(rnd.randint(1, 8))]
    lines.insert(rnd.randint(0, len(lines)), claim)
    lines.append("Synology DiskStation")
    subject = f"{claim} {synology_line(rnd)[:200]}"
    return Mail(
        sender="nas@example.com",
        subject=subject,
        body=rnd.choice(["\n", "\r\n"]).join(lines),
    )


def status_of(outcome: object) -> tuple[str, list[Any]]:
    assert isinstance(outcome, Parsed), outcome
    (result,) = outcome.results
    return result.status, [s for s in result.spans if s.field == "status"]


@pytest.mark.parametrize("seed", range(4))
def test_the_synology_split_rules_give_the_statuses_of_version_2(seed: int) -> None:
    """Statuses are those of version 2 on every mail, fixtures included. The
    status span ends where version 2's did and starts at the keyword, not at
    the start of the "backup task" line, except where version 2 found
    several failures: a rule per negation then marks the first failure its
    rule finds, which a failed rule of version 2 also matches up to the same
    end."""
    rnd = random.Random(seed)
    sent = [
        (pack_id, mail_from_raw(fixture.raw))
        for pack_id in SYNOLOGY_IDS
        for fixture in pack_fixtures(SYNOLOGY[pack_id])
    ]
    sent += [(SYNOLOGY_IDS[n % 2], None) for n in range(2500)]
    other = 0
    for pack_id, fixed in sent:
        mail_ = fixed or synology_mail(rnd, pack_id)
        old, was = status_of(parse([SYNOLOGY_V2[pack_id]], mail_))
        new, now = status_of(parse([SYNOLOGY[pack_id]], mail_))
        assert new == old, mail_
        if now == was:
            continue
        (before,), (after,) = was, now
        assert before.source == after.source, mail_
        if before.end == after.end and before.start <= after.start:
            continue
        other += 1
        where = "subject" if after.source == "subject" else "record"
        text = mail_.subject if where == "subject" else mail_.body
        start = (
            after.start if where == "subject" else text.rfind("\n", 0, after.start) + 1
        )
        rules = [
            rule
            for rule in SYNOLOGY_V2[pack_id].status_rules
            if rule.status == new and rule.where == where
        ]
        assert new == "failed", mail_
        assert any(r.pattern.fullmatch(text, start, after.end) for r in rules), mail_
    assert other < len(sent) / 2


@pytest.mark.parametrize("pack_id", SYNOLOGY_IDS)
@pytest.mark.parametrize("word", ["not", "n't", "cannot", "not be", "is", "c"])
def test_a_full_size_synology_mail_of_task_lines_parses_in_time(
    pack_id: str, word: str
) -> None:
    """Up to version 2 the body rule read every "Backup task" line from its
    start and timed out on a body of such lines full of negations."""
    claim = SYNOLOGY_CLAIM[pack_id]
    line = (f"Backup task {word} " * LINE_LENGTH)[:LINE_LENGTH] + "\n"
    body = run(f"{claim}\nSynology DiskStation\n" + line * 4, MAX_TEXT)
    sent = Mail(sender="nas@example.com", subject=f"{claim} task", body=body)
    outcome = parse(BUILTIN, sent)
    assert isinstance(outcome, Parsed) and outcome.pack_id == pack_id, outcome


@pytest.mark.parametrize("pack_id", SYNOLOGY_IDS)
@pytest.mark.parametrize(
    ("sentence", "status", "span"),
    [
        ("Backup task Daily could not be completed.", "failed", "not be complete"),
        ("Backup task Daily has failed.", "failed", "failed"),
        ("Backup task Daily couldn’t run.", "failed", "n’t run"),
        (
            "The backup task Daily cannot yet be completed.",
            "failed",
            "cannot yet be complete",
        ),
        (
            "Backup task Daily has partially completed.",
            "warning",
            "partially completed",
        ),
        ("Backup task Daily has been completed.", "success", "completed"),
        ("Backup task Completed Projects has been skipped.", "unknown", None),
        ("Daily was not completed.", "unknown", None),
    ],
)
def test_a_synology_body_rule_marks_the_keyword(
    pack_id: str, sentence: str, status: str, span: str | None
) -> None:
    """The body rules read only a "backup task" line, as version 2 did, and
    the span the UI highlights covers the words that decided the status."""
    claim = SYNOLOGY_CLAIM[pack_id]
    body = f"Dear user,\n\n{sentence}\n\n{claim}\nSynology DiskStation\n"
    outcome = parse(BUILTIN, Mail(sender="nas@example.com", subject=claim, body=body))
    assert isinstance(outcome, Parsed) and outcome.pack_id == pack_id, outcome
    found, spans = status_of(outcome)
    assert found == status
    assert [body[s.start : s.end] for s in spans] == ([span] if span else [])

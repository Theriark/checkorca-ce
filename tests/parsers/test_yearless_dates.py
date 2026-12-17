"""Dates whose format has no year: read in the next, the same and the
previous year of the reference time (received_at, else the Date header,
else now), the latest at most a day after it wins. strptime is never asked
to read a day without a year (Python 3.14 warns, cpython #70647). Mail and
names are synthetic (R-11)."""

import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
import yaml

from app.parsers import bench, model
from app.parsers.engine import YEARLESS_AHEAD, Mail, Parsed, mail_from_raw, parse
from app.parsers.loader import parse_pack
from app.parsers.model import Pack, needs_year, strptime_in_year

# A deprecated strptime call fails the test instead of passing with a warning.
pytestmark = pytest.mark.filterwarnings("error::DeprecationWarning")

PLUS_ONE = timezone(timedelta(hours=1))
DAY_MONTH = "%d %b %H:%M"


def user_pack_text(time_format: str = DAY_MONTH) -> str:
    """A user pack as the packs API or the editor hands it to the loader."""
    document: dict[str, Any] = {
        "id": "example-tool",
        "version": 1,
        "vendor": "Example Tool",
        "status": "unverified-synthetic",
        "match": {"all": [{"from": r"@example\.com"}]},
        "extract": {
            "started_at": {"regex": "Started: (?P<at>[^\\n]+)", "format": time_format}
        },
        "status_rules": [{"status": "success", "regex": "(?i)success"}],
    }
    return yaml.safe_dump(document)


def user_pack(time_format: str = DAY_MONTH) -> Pack:
    return parse_pack(user_pack_text(time_format))


def started(
    value: str,
    received_at: datetime | None,
    time_format: str = DAY_MONTH,
    sent_at: datetime | None = None,
) -> Any:
    alerts = Mail(
        sender="alerts@example.com",
        subject="Backup success",
        body=f"Started: {value}",
        sent_at=sent_at,
        received_at=received_at,
    )
    outcome = parse([user_pack(time_format)], alerts)
    assert isinstance(outcome, Parsed), outcome
    (result,) = outcome.results
    return result.started_at


@pytest.mark.parametrize(
    ("time_format", "yearless"),
    [
        ("%d %b %H:%M", True),
        ("%m/%d", True),
        ("%B", True),
        ("%j %H:%M", True),
        ("%d %b %Y %H:%M", False),
        ("%d/%m/%y", False),
        ("%G-W%V-%u %d", False),
        ("%c", False),
        ("%x %H:%M", False),
        ("%H:%M:%S", False),
        ("%%d %H:%M", False),
    ],
)
def test_needs_year_finds_a_day_or_month_without_a_year(
    time_format: str, yearless: bool
) -> None:
    assert needs_year(time_format) is yearless


def test_a_mid_year_date_takes_the_year_received() -> None:
    received = datetime(2026, 6, 15, 10, tzinfo=UTC)
    expected = datetime(2026, 6, 14, 22, 30, tzinfo=PLUS_ONE)
    sent = datetime(2026, 6, 15, 10, tzinfo=PLUS_ONE)
    assert started("14 Jun 22:30", received, sent_at=sent) == expected


def test_a_mail_of_1_january_about_31_december_is_the_year_before() -> None:
    received = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
    expected = datetime(2026, 12, 31, 23, 50, tzinfo=UTC)
    assert started("31 Dec 23:50", received) == expected


def test_a_mail_of_31_december_about_1_january_is_the_next_year() -> None:
    # The New Year gap: an hour before midnight, 1 January is tomorrow.
    received = datetime(2026, 12, 31, 23, 35, tzinfo=UTC)
    expected = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
    assert started("1 Jan 00:30", received) == expected
    received = datetime(2026, 12, 31, 12, tzinfo=UTC)
    assert started("1 Jan 00:10", received) == datetime(2027, 1, 1, 0, 10, tzinfo=UTC)


def test_1_january_more_than_a_day_ahead_is_the_same_year() -> None:
    received = datetime(2026, 12, 30, 12, tzinfo=UTC)
    assert started("1 Jan 00:10", received) == datetime(2026, 1, 1, 0, 10, tzinfo=UTC)


def test_a_date_up_to_a_day_after_the_mail_is_the_same_year() -> None:
    received = datetime(2026, 12, 30, 23, tzinfo=UTC)
    expected = datetime(2026, 12, 31, 22, tzinfo=UTC)
    assert started("31 Dec 22:00", received) == expected
    # Exactly YEARLESS_AHEAD after the mail still counts as the same year.
    assert started("31 Dec 23:00", received) == received + YEARLESS_AHEAD
    # A minute more is the year before.
    expected = datetime(2025, 12, 31, 23, 1, tzinfo=UTC)
    assert started("31 Dec 23:01", received) == expected


def test_29_february_in_a_leap_year_received() -> None:
    received = datetime(2028, 3, 1, 8, tzinfo=UTC)
    assert started("29 Feb 23:00", received) == datetime(2028, 2, 29, 23, tzinfo=UTC)


def test_29_february_skips_to_the_leap_year_before() -> None:
    received = datetime(2029, 1, 10, 8, tzinfo=UTC)
    assert started("29 Feb 23:00", received) == datetime(2028, 2, 29, 23, tzinfo=UTC)


@pytest.mark.parametrize(
    "received",
    [
        # 2028 is too far ahead, 2027 and 2026 have no 29 February.
        datetime(2027, 3, 1, 8, tzinfo=UTC),
        # 29 February 2028 is more than a day ahead; 2029 and 2027 have none.
        datetime(2028, 1, 15, 8, tzinfo=UTC),
    ],
)
def test_29_february_in_no_year_of_the_rule_is_not_read(received: datetime) -> None:
    assert started("29 Feb 23:00", received) is None


def test_received_at_decides_the_year_not_a_wrong_date_header() -> None:
    # A NAS whose clock says 2020; this server received the mail in 2027.
    received = datetime(2027, 1, 4, 9, tzinfo=UTC)
    sent = datetime(2020, 1, 4, 3, 5, tzinfo=PLUS_ONE)
    found = started("03 Jan 22:00", received, sent_at=sent)
    # The year is received_at's; the zone is still the Date header's.
    assert found == datetime(2027, 1, 3, 22, tzinfo=PLUS_ONE)


def test_a_late_parse_counts_from_received_at_not_from_now() -> None:
    received = datetime(2020, 12, 31, 23, 35, tzinfo=UTC)
    assert started("1 Jan 00:30", received) == datetime(2021, 1, 1, 0, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "value", ["32 Dec 10:00", "31 Foo 10:00", "31 Dec", "soon", "31 Dec 10:00 2026"]
)
def test_a_malformed_yearless_value_is_not_read(value: str) -> None:
    assert started(value, datetime(2026, 6, 15, tzinfo=UTC)) is None


def engine_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.parsers.engine"]


@pytest.mark.parametrize(
    ("value", "time_format", "received"),
    [
        ("32 Dec 10:00", DAY_MONTH, datetime(2026, 6, 15, tzinfo=UTC)),
        ("29 Feb 23:00", DAY_MONTH, datetime(2027, 3, 1, 8, tzinfo=UTC)),
        ("99/99/2026 10:00", "%d/%m/%Y %H:%M", datetime(2026, 6, 15, tzinfo=UTC)),
    ],
)
def test_a_time_not_read_is_logged_once_without_its_value(
    caplog: pytest.LogCaptureFixture,
    value: str,
    time_format: str,
    received: datetime,
) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.parsers.engine"):
        assert started(value, received, time_format) is None
    (record,) = engine_records(caplog)
    assert record.levelno == logging.DEBUG
    assert vars(record)["pack_id"] == "example-tool"
    assert vars(record)["field"] == "started_at"
    assert vars(record)["path"] == "/extract/started_at"
    assert "year" not in vars(record)
    text = record.getMessage() + repr(vars(record))
    assert value not in text and "Started" not in text and "success" not in text
    assert "Feb" not in text and "Dec" not in text


def test_a_year_skipped_before_the_one_that_matches_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 2030 and 2029 have no 29 February; 2028 matches.
    received = datetime(2029, 1, 10, 8, tzinfo=UTC)
    with caplog.at_level(logging.DEBUG, logger="app.parsers.engine"):
        found = started("29 Feb 23:00", received)
    assert found == datetime(2028, 2, 29, 23, tzinfo=UTC)
    assert engine_records(caplog) == []


def test_a_zone_in_the_value_is_kept_and_the_rule_still_holds() -> None:
    # 00:30 +01:00 on 1 January is 23:30 UTC on 31 December 2026.
    received = datetime(2027, 1, 1, 0, 30, tzinfo=PLUS_ONE)
    found = started("31 Dec 23:50 +0000", received, "%d %b %H:%M %z")
    assert found == datetime(2026, 12, 31, 23, 50, tzinfo=UTC)
    assert found.utcoffset() == timedelta(0)


def test_without_received_at_the_date_header_is_the_reference() -> None:
    sent = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
    expected = datetime(2026, 12, 31, 23, 50, tzinfo=UTC)
    assert started("31 Dec 23:50", None, sent_at=sent) == expected


def test_without_received_at_or_date_header_now_is_the_reference() -> None:
    before = datetime.now(UTC) - timedelta(days=2)
    value = before.strftime(DAY_MONTH)
    found = started(value, None)
    assert found == before.replace(second=0, microsecond=0)
    assert found.tzinfo is UTC


def test_a_format_with_a_year_keeps_its_own_year() -> None:
    received = datetime(2030, 6, 15, tzinfo=UTC)
    found = started("14/06/2026 22:30", received, "%d/%m/%Y %H:%M")
    assert found == datetime(2026, 6, 14, 22, 30, tzinfo=UTC)


RAW = (
    b"From: alerts@example.com\r\n"
    b"To: backups@example.net\r\n"
    b"Subject: Backup success\r\n"
    b"Date: Fri, 01 Jan 2027 00:30:00 +0100\r\n"
    b"\r\n"
    b"Started: 31 Dec 23:50\r\n"
)


def test_a_stored_mail_counts_from_received_at() -> None:
    # Received a year after its Date header (stuck in a queue): received_at wins.
    received = datetime(2028, 1, 1, 0, 30, tzinfo=UTC)
    outcome = parse([user_pack()], mail_from_raw(RAW, received))
    assert isinstance(outcome, Parsed), outcome
    (result,) = outcome.results
    assert result.started_at == datetime(2027, 12, 31, 23, 50, tzinfo=PLUS_ONE)


def test_the_bench_counts_from_the_date_header() -> None:
    # A pasted mail has no received_at: the Date header of 1 January 2027.
    answer = bench.run([], user_pack_text(), RAW)
    assert answer["outcome"] == "parsed", answer
    (result,) = answer["results"]
    assert result["started_at"] == "2026-12-31T23:50:00+01:00"


def test_the_bench_without_a_date_header_counts_from_now() -> None:
    before = datetime.now(UTC) - timedelta(days=2)
    raw = RAW.replace(b"Date: Fri, 01 Jan 2027 00:30:00 +0100\r\n", b"").replace(
        b"31 Dec 23:50", before.strftime(DAY_MONTH).encode()
    )
    (result,) = bench.run([], user_pack_text(), raw)["results"]
    assert result["started_at"] == before.replace(second=0, microsecond=0).isoformat()


@pytest.mark.parametrize("time_format", [DAY_MONTH, "%m/%d", "%d.%m. %H:%M"])
def test_a_user_pack_with_a_yearless_format_loads(time_format: str) -> None:
    (field,) = user_pack(time_format).fields
    assert field.time_format == time_format


def test_strptime_never_reads_a_day_without_a_year(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Holds on every Python, also those that do not warn yet.
    formats: list[str] = []

    class Spy(datetime):
        @classmethod
        def strptime(cls, value: str, time_format: str) -> datetime:
            formats.append(time_format)
            return datetime.strptime(value, time_format)

    monkeypatch.setattr(model, "datetime", Spy)
    received = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
    expected = datetime(2026, 12, 31, 23, 50, tzinfo=UTC)
    assert started("31 Dec 23:50", received) == expected
    assert strptime_in_year("29 Feb", "%d %b", 2028) == datetime(2028, 2, 29)
    assert formats
    assert not any(needs_year(time_format) for time_format in formats)

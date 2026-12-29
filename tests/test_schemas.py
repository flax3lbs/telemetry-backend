"""Direct tests of the timestamp parser. test_telemetry.py covers it through the API."""

from datetime import datetime, timezone

import pytest

from app.schemas import parse_iso_datetime

NOON = datetime(2026, 1, 31, 12, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "text",
    [
        "2026-01-31T12:00:00Z",
        "2026-01-31T12:00:00",  # no offset means UTC
        "2026-01-31T14:00:00+02:00",
        "2026-01-31T07:00:00-05:00",
        "20260131T120000Z",
    ],
)
def test_parses_text_to_utc(text):
    parsed = parse_iso_datetime(text)
    assert parsed == NOON
    # Datetimes with different offsets can be equal, so check the time zone as well.
    assert parsed.tzinfo is timezone.utc


def test_keeps_fractions_of_a_second():
    assert parse_iso_datetime("2026-01-31T12:00:00.25Z") == NOON.replace(microsecond=250_000)


def test_returns_a_datetime_unchanged():
    assert parse_iso_datetime(NOON) is NOON


@pytest.mark.parametrize(
    "value",
    [
        "",
        "T",
        "yesterday",
        "2026-01-31",  # no time
        "2026-01-31 12:00:00",  # no "T"
        "2026-02-30T12:00:00Z",  # no such day
        "0001-01-01T00:00:00+14:00",  # overflows when converted to UTC
        1769860800,  # Unix timestamp
        None,
    ],
)
def test_rejects_anything_else(value):
    with pytest.raises(ValueError, match="must be a valid ISO 8601 datetime"):
        parse_iso_datetime(value)

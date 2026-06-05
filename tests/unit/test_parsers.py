"""Pure-function tests for ``src/adp/features/parsers.py``."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from adp.features.parsers import (
    TARGET_IATAS,
    clamp_delay_min,
    normalize_status,
    parse_flight_date,
    parse_local_time_to_utc,
    resolve_iata,
    resolve_origin_destination,
)

# ---------- parse_flight_date --------------------------------------------


def test_parse_flight_date_valid() -> None:
    assert parse_flight_date("18.04.2026") == date(2026, 4, 18)


def test_parse_flight_date_invalid_returns_none() -> None:
    for bad in ("", "2026-04-18", "18/04/2026", "abc", None, "  "):
        assert parse_flight_date(bad) is None


# ---------- parse_local_time_to_utc ---------------------------------------


def test_parse_local_time_to_utc_standard() -> None:
    # Turkey is UTC+3 year-round (no DST since 2016)
    got = parse_local_time_to_utc("21:15", date(2026, 4, 18), tz="Europe/Istanbul")
    assert got == datetime(2026, 4, 18, 18, 15, tzinfo=UTC)


def test_parse_local_time_to_utc_midnight() -> None:
    got = parse_local_time_to_utc("00:30", date(2026, 4, 18), tz="Europe/Istanbul")
    assert got == datetime(2026, 4, 17, 21, 30, tzinfo=UTC)


def test_parse_local_time_to_utc_invalid_returns_none() -> None:
    for bad in ("", "24:00", "9:5", "abc", None):
        assert parse_local_time_to_utc(bad, date(2026, 4, 18), tz="Europe/Istanbul") is None


# ---------- normalize_status ----------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("İNDİ - LANDED", "landed"),
        ("ERKEN GELİŞ-EARLY", "landed"),
        ("KALKTI - DEPARTED", "departed"),
        ("İPTAL-CANCELLED", "cancelled"),
        ("İPTAL - CANCELLED", "cancelled"),
        ("GECİKMELİ - DELAYED", "delayed"),
        ("1 sa 35 dk GECİKME-1 hour 35 min. DELAYED", "delayed"),
        ("2 sa 15 dk GECİKME-2 hour 15 min. DELAYED", "delayed"),
        ("ZAMANINDA - ON TIME", "scheduled"),
        ("KONTUAR ACIK-CHECK-IN OPEN", "scheduled"),
        ("KONTUAR BEKLENİYOR-WAIT FOR COUNTER", "scheduled"),
        ("KAPIYA GİDİNİZ - GO TO GATE", "scheduled"),
        ("KAPI KAPANDI - GATE CLOSED", "scheduled"),
        ("-", "scheduled"),
        ("", "scheduled"),
        ("   ", "scheduled"),
    ],
)
def test_normalize_status(raw: str, expected: str) -> None:
    assert normalize_status(raw) == expected


def test_normalize_status_none_returns_scheduled() -> None:
    assert normalize_status(None) == "scheduled"


def test_normalize_status_unknown_falls_back() -> None:
    # Unknown strings default to scheduled (logged upstream as a DQ warning).
    assert normalize_status("SOME BRAND NEW STATUS") == "scheduled"


def test_normalize_status_is_case_insensitive() -> None:
    assert normalize_status("indi - landed") == "landed"
    assert normalize_status("İNDİ - LANDED") == "landed"


# ---------- resolve_iata --------------------------------------------------


AIRPORTS_FIXTURE = [
    {"iata": "IST", "dhmi_display_names": ["İSTANBUL", "İST"]},
    {
        "iata": "SAW",
        "dhmi_display_names": ["S.GÖKÇEN", "SABİHA GÖKÇEN", "İST-S.GÖKÇEN"],
    },
    {"iata": "ESB", "dhmi_display_names": ["ESENBOĞA", "ANKARA"]},
    {"iata": "AYT", "dhmi_display_names": ["ANTALYA"]},
]


def test_resolve_iata_exact_match() -> None:
    assert resolve_iata("İST-S.GÖKÇEN", AIRPORTS_FIXTURE) == "SAW"
    assert resolve_iata("ANKARA", AIRPORTS_FIXTURE) == "ESB"
    assert resolve_iata("ANTALYA", AIRPORTS_FIXTURE) == "AYT"


def test_resolve_iata_case_insensitive() -> None:
    assert resolve_iata("ankara", AIRPORTS_FIXTURE) == "ESB"
    assert resolve_iata("s.gökçen", AIRPORTS_FIXTURE) == "SAW"


def test_resolve_iata_trims_whitespace() -> None:
    assert resolve_iata("  ANKARA  ", AIRPORTS_FIXTURE) == "ESB"


def test_resolve_iata_unknown_returns_none() -> None:
    for bad in ("VAN", "KAHRAMANMARAŞ", "PARIS CHARLES DE GAULLE", "", None):
        assert resolve_iata(bad, AIRPORTS_FIXTURE) is None


def test_resolve_iata_folds_turkish_diacritics() -> None:
    """DHMİ sometimes returns names with vs. without Turkish diacritics
    (CUKUROVA / ÇUKUROVA, IZMIR / İZMİR). Lookup must match either form.
    """
    fixture = [
        {"iata": "ADA", "dhmi_display_names": ["ÇUKUROVA", "ADANA"]},
        {"iata": "ADB", "dhmi_display_names": ["İZMİR", "İzm"]},
    ]
    assert resolve_iata("CUKUROVA", fixture) == "ADA"
    assert resolve_iata("ÇUKUROVA", fixture) == "ADA"
    assert resolve_iata("cukurova", fixture) == "ADA"
    assert resolve_iata("IZMIR", fixture) == "ADB"
    assert resolve_iata("İzmir", fixture) == "ADB"


def test_resolve_iata_recovers_question_mark_encoding() -> None:
    """DHMİ source occasionally returns ``?`` where a Turkish ``İ`` should
    be (encoding round-trip failure). Treat ``?`` as ``I`` for lookup so
    'AT?NA' resolves to ATİNA's airport.
    """
    fixture = [
        {"iata": "ATH", "dhmi_display_names": ["ATİNA", "ATHENS"]},
        {"iata": "LIS", "dhmi_display_names": ["LİZBON", "LISBON"]},
    ]
    assert resolve_iata("AT?NA", fixture) == "ATH"
    assert resolve_iata("L?ZBON", fixture) == "LIS"


def test_resolve_iata_collapses_whitespace_runs() -> None:
    """Multiple internal spaces should collapse to a single space."""
    fixture = [{"iata": "X", "dhmi_display_names": ["NEW YORK"]}]
    assert resolve_iata("NEW   YORK", fixture) == "X"
    assert resolve_iata(" NEW YORK ", fixture) == "X"


def test_resolve_iata_real_metadata_covers_dhmi_variants() -> None:
    """Regression: real ``data/metadata/airports.json`` resolves all common
    DHMİ display variants observed in production Bronze (incl. the longer
    "İSTANBUL HAVALİMANI" + "İSTANBUL / S. GÖKÇEN" forms added 2026-04-29).
    """
    import json
    from pathlib import Path

    airports = json.loads(Path("data/metadata/airports.json").read_text(encoding="utf-8"))
    cases = {
        "İSTANBUL": "IST",
        "İST": "IST",
        "İSTANBUL HAVALİMANI": "IST",
        "İSTANBUL / S. GÖKÇEN": "SAW",
        "İSTANBUL/S.GÖKÇEN": "SAW",
        "S.GÖKÇEN": "SAW",
        "SABİHA GÖKÇEN": "SAW",
        "ANKARA": "ESB",
        "İZMİR": "ADB",
        "ANTALYA": "AYT",
        "TRABZON": "TZX",
        "GAZİANTEP": "GZT",
        "KAYSERİ": "ASR",
        "BODRUM": "BJV",
        "DALAMAN": "DLM",
    }
    for needle, expected in cases.items():
        assert resolve_iata(needle, airports) == expected, (
            f"{needle!r} should resolve to {expected}"
        )


# ---------- resolve_origin_destination ------------------------------------


def test_resolve_origin_destination_departure_from_target() -> None:
    o, d = resolve_origin_destination(
        scrape_iata="ESB",
        direction="departure",
        location_display="İST-S.GÖKÇEN",
        airports=AIRPORTS_FIXTURE,
    )
    assert o == "ESB"
    assert d == "SAW"


def test_resolve_origin_destination_arrival_at_target() -> None:
    o, d = resolve_origin_destination(
        scrape_iata="ESB",
        direction="arrival",
        location_display="İST-S.GÖKÇEN",
        airports=AIRPORTS_FIXTURE,
    )
    assert o == "SAW"
    assert d == "ESB"


def test_resolve_origin_destination_non_target_scrape() -> None:
    # scrape_iata is a D-prefixed placeholder — not a target
    o, d = resolve_origin_destination(
        scrape_iata="D68",
        direction="departure",
        location_display="İST-S.GÖKÇEN",
        airports=AIRPORTS_FIXTURE,
    )
    assert o is None
    assert d == "SAW"


def test_resolve_origin_destination_unresolvable_display() -> None:
    o, d = resolve_origin_destination(
        scrape_iata="ESB",
        direction="arrival",
        location_display="VAN",
        airports=AIRPORTS_FIXTURE,
    )
    assert o is None
    assert d == "ESB"


# ---------- clamp_delay_min -----------------------------------------------


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (0, 0),
        (15, 15),
        (600, 600),
        (-5, 0),  # clamp small negatives to 0
        (-29, 0),
        (601, None),  # out of range
        (-60, None),  # negative beyond threshold, no midnight-wrap signal
    ],
)
def test_clamp_delay_min(minutes: float, expected: int | None) -> None:
    assert clamp_delay_min(minutes) == expected


def test_clamp_delay_min_handles_midnight_wrap() -> None:
    # Flight scheduled 23:55, estimated 00:10 next day = estimated is -1425 min
    # if same-date-parsed → should wrap to +15.
    assert clamp_delay_min(-1425) == 15


def test_target_iatas_has_ten() -> None:
    assert len(TARGET_IATAS) == 10
    assert "IST" in TARGET_IATAS
    assert "DLM" in TARGET_IATAS

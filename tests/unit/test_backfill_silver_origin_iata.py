"""Tests for ``scripts/backfill_silver_origin_iata.py``.

The script entry-point is bypassed by these tests; we exercise the pure
``compute_backfill_updates`` transform that decides, for each NULL-origin
Silver row, what (origin_iata, destination_iata) to write back.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

# Load the script module without installing it as a package.
_SPEC = importlib.util.spec_from_file_location(
    "backfill_silver_origin_iata",
    Path(__file__).resolve().parents[2] / "scripts" / "backfill_silver_origin_iata.py",
)
assert _SPEC is not None and _SPEC.loader is not None
backfill = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(backfill)
compute_backfill_updates = backfill.compute_backfill_updates


AIRPORTS = [
    {"iata": "IST", "dhmi_display_names": ["İSTANBUL", "İST"]},
    {"iata": "SAW", "dhmi_display_names": ["S.GÖKÇEN", "SABİHA GÖKÇEN"]},
    {"iata": "ADA", "dhmi_display_names": ["ÇUKUROVA", "ADANA"]},
    {"iata": "ESB", "dhmi_display_names": ["ESENBOĞA", "ANKARA"]},
]


def test_recovers_origin_for_null_arrival() -> None:
    rows = [
        {
            "id": 1,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "ÇUKUROVA",
            "origin_iata": None,
            "destination_iata": "IST",
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == [{"id": 1, "origin_iata": "ADA"}]


def test_recovers_origin_with_diacritic_drift() -> None:
    """Encoding drift: ``CUKUROVA`` (no Ç) should resolve via the parser fold."""
    rows = [
        {
            "id": 2,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "CUKUROVA",
            "origin_iata": None,
            "destination_iata": "IST",
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == [{"id": 2, "origin_iata": "ADA"}]


def test_skips_unresolvable_display() -> None:
    """Display string not in airports.json → no update row emitted."""
    rows = [
        {
            "id": 3,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "TIMBUKTU",
            "origin_iata": None,
            "destination_iata": "IST",
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == []


def test_skips_null_location_display() -> None:
    rows = [
        {
            "id": 4,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": None,
            "origin_iata": None,
            "destination_iata": "IST",
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == []


def test_never_overwrites_existing_iata() -> None:
    """Idempotency: rows already populated must not appear in update set."""
    rows = [
        {
            "id": 5,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "ÇUKUROVA",
            "origin_iata": "WRONGCODE",  # already non-NULL — preserve
            "destination_iata": "IST",
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == []


def test_recovers_destination_for_null_departure() -> None:
    """Departures with NULL destination_iata can also be recovered."""
    rows = [
        {
            "id": 6,
            "scrape_airport_iata": "IST",
            "direction": "departure",
            "location_display": "ÇUKUROVA",
            "origin_iata": "IST",
            "destination_iata": None,
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == [{"id": 6, "destination_iata": "ADA"}]


def test_recovers_both_sides_when_both_null() -> None:
    """Edge case where parser yields both — emit both columns in one row."""
    rows = [
        {
            "id": 7,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "ÇUKUROVA",
            "origin_iata": None,
            "destination_iata": None,  # the scrape side wasn't preserved either
        }
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    assert updates == [{"id": 7, "origin_iata": "ADA", "destination_iata": "IST"}]


def test_batch_returns_only_actionable_rows() -> None:
    rows = [
        {
            "id": 10,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "ÇUKUROVA",
            "origin_iata": None,
            "destination_iata": "IST",
        },
        {
            "id": 11,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "TIMBUKTU",  # unknown
            "origin_iata": None,
            "destination_iata": "IST",
        },
        {
            "id": 12,
            "scrape_airport_iata": "IST",
            "direction": "arrival",
            "location_display": "ANKARA",
            "origin_iata": None,
            "destination_iata": "IST",
        },
    ]
    updates = compute_backfill_updates(rows, AIRPORTS)
    ids = {u["id"] for u in updates}
    assert ids == {10, 12}

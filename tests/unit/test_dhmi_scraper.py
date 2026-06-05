"""Pure-function tests for the DHMI scraper (no Playwright, no DB)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from adp.data.dhmi_scraper import Combo, build_combos, parse_flight_record

SAMPLE_RAW = {
    "Number": "PC2672",
    "Date": "18.04.2026",
    "SrcDst": "İST-S.GÖKÇEN",
    "Airline": "Pegasus Airlines",
    "Planned": "21:15",
    "Estimated": "21:25",
    "Gate": "25",
    "Status": "İNDİ - LANDED",
    "ColorCode": "fill-green",
    "Active": 0,
}

SAMPLE_AIRPORTS = [
    {"iata": "IST", "dhmi_id": 57},
    {"iata": "SAW", "dhmi_id": 999},
    {"iata": "ESB", "dhmi_id": 2},
]


@pytest.fixture
def combo_esb_arr_dom() -> Combo:
    return Combo("ESB", 2, "DA", "D")


@pytest.fixture
def scraped_at() -> datetime:
    return datetime(2026, 4, 18, 18, 30, 0, tzinfo=UTC)


def test_combo_arrival_domestic(combo_esb_arr_dom: Combo) -> None:
    assert combo_esb_arr_dom.direction == "arrival"
    assert combo_esb_arr_dom.route_type == "domestic"
    assert combo_esb_arr_dom.api_path == "/Flights/2/DA/D"


def test_combo_departure_international() -> None:
    c = Combo("IST", 57, "DD", "I")
    assert c.direction == "departure"
    assert c.route_type == "international"
    assert c.api_path == "/Flights/57/DD/I"


def test_build_combos_returns_four_per_airport() -> None:
    combos = build_combos(SAMPLE_AIRPORTS)
    assert len(combos) == 12  # 3 airports x 2 directions x 2 routes
    for ap in SAMPLE_AIRPORTS:
        matching = [c for c in combos if c.iata == ap["iata"]]
        assert len(matching) == 4
        assert {(c.direction, c.route_type) for c in matching} == {
            ("arrival", "domestic"),
            ("arrival", "international"),
            ("departure", "domestic"),
            ("departure", "international"),
        }


def test_parse_flight_record_happy_path(combo_esb_arr_dom: Combo, scraped_at: datetime) -> None:
    row = parse_flight_record(SAMPLE_RAW, combo_esb_arr_dom, scraped_at)
    assert row is not None
    assert row["flight_number"] == "PC2672"
    assert row["flight_date_raw"] == "18.04.2026"
    assert row["status_raw"] == "İNDİ - LANDED"
    assert row["airline_name"] == "Pegasus Airlines"
    assert row["location_display"] == "İST-S.GÖKÇEN"
    assert row["scheduled_time_str"] == "21:15"
    assert row["estimated_time_str"] == "21:25"
    assert row["baggage_belt"] == "25"
    assert row["scrape_airport_iata"] == "ESB"
    assert row["direction"] == "arrival"
    assert row["route_type"] == "domestic"
    assert row["scraped_at"] == scraped_at


def test_parse_flight_record_rejects_missing_flight_number(
    combo_esb_arr_dom: Combo, scraped_at: datetime
) -> None:
    for bad in ("", None, "   "):
        raw = {**SAMPLE_RAW, "Number": bad}
        assert parse_flight_record(raw, combo_esb_arr_dom, scraped_at) is None


def test_parse_flight_record_handles_missing_optional_fields(
    combo_esb_arr_dom: Combo, scraped_at: datetime
) -> None:
    row = parse_flight_record({"Number": "XX123"}, combo_esb_arr_dom, scraped_at)
    assert row is not None
    assert row["flight_number"] == "XX123"
    assert row["status_raw"] is None
    assert row["airline_name"] is None
    assert row["scheduled_time_str"] is None

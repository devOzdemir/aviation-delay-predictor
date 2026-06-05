"""Tests for ``src/adp/features/pipeline.bronze_to_silver`` and ``silver_to_gold``."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime

import pytest

from adp.features.pipeline import bronze_to_silver, silver_to_gold, weather_fetch_step

AIRPORTS = [
    {"iata": "IST", "dhmi_display_names": ["İSTANBUL", "İST"]},
    {
        "iata": "SAW",
        "dhmi_display_names": ["S.GÖKÇEN", "SABİHA GÖKÇEN", "İST-S.GÖKÇEN"],
    },
    {"iata": "ESB", "dhmi_display_names": ["ESENBOĞA", "ANKARA"]},
    {"iata": "AYT", "dhmi_display_names": ["ANTALYA"]},
]


def make_bronze(**overrides: object) -> dict:
    base = {
        "scraped_at": datetime(2026, 4, 19, 18, 30, tzinfo=UTC),
        "scrape_airport_iata": "ESB",
        "direction": "arrival",
        "route_type": "domestic",
        "flight_number": "PC2672",
        "flight_date_raw": "19.04.2026",
        "status_raw": "İNDİ - LANDED",
        "airline_name": "Pegasus Airlines",
        "location_display": "İST-S.GÖKÇEN",
        "scheduled_time_str": "21:15",
        "estimated_time_str": "21:25",
        "baggage_belt": "25",
    }
    base.update(overrides)
    return base


def test_bronze_to_silver_happy_path() -> None:
    row = bronze_to_silver(make_bronze(), AIRPORTS)
    assert row is not None
    assert row["flight_number"] == "PC2672"
    assert row["origin_iata"] == "SAW"
    assert row["destination_iata"] == "ESB"
    assert row["status"] == "landed"
    assert row["is_landed"] is True
    assert row["airline_name"] == "Pegasus Airlines"
    # 21:15 Europe/Istanbul (UTC+3) → 18:15 UTC
    assert row["scheduled_departure"].hour == 18
    assert row["scheduled_departure"].minute == 15
    # 10-minute delay
    assert row["departure_delay_min"] == 10


def test_bronze_to_silver_departure_both_targets() -> None:
    row = bronze_to_silver(
        make_bronze(
            scrape_airport_iata="IST",
            direction="departure",
            location_display="ANTALYA",
            status_raw="KALKTI - DEPARTED",
        ),
        AIRPORTS,
    )
    assert row is not None
    assert row["origin_iata"] == "IST"
    assert row["destination_iata"] == "AYT"
    assert row["status"] == "departed"
    assert row["is_landed"] is False


def test_bronze_to_silver_excludes_both_non_target() -> None:
    row = bronze_to_silver(
        make_bronze(
            scrape_airport_iata="D68",
            direction="departure",
            location_display="DİYARBAKIR",
        ),
        AIRPORTS,
    )
    assert row is None


def test_bronze_to_silver_includes_target_only_destination() -> None:
    # Non-target origin, target destination (ESB) via arrival scrape
    row = bronze_to_silver(
        make_bronze(
            location_display="DİYARBAKIR",  # unknown origin
        ),
        AIRPORTS,
    )
    assert row is not None
    assert row["origin_iata"] is None
    assert row["destination_iata"] == "ESB"


def test_bronze_to_silver_cancelled_still_included() -> None:
    row = bronze_to_silver(
        make_bronze(status_raw="İPTAL-CANCELLED"),
        AIRPORTS,
    )
    assert row is not None
    assert row["status"] == "cancelled"
    assert row["is_landed"] is False


def test_bronze_to_silver_missing_estimated_gives_none_delay() -> None:
    row = bronze_to_silver(
        make_bronze(estimated_time_str=None),
        AIRPORTS,
    )
    assert row is not None
    assert row["estimated_departure"] is None
    assert row["departure_delay_min"] is None


def test_bronze_to_silver_bad_date_returns_none() -> None:
    row = bronze_to_silver(
        make_bronze(flight_date_raw="not a date"),
        AIRPORTS,
    )
    assert row is None


def test_bronze_to_silver_bad_scheduled_time_returns_none() -> None:
    row = bronze_to_silver(
        make_bronze(scheduled_time_str=""),
        AIRPORTS,
    )
    assert row is None


@pytest.mark.parametrize("status_raw", ["-", "KONTUAR ACIK-CHECK-IN OPEN", ""])
def test_bronze_to_silver_various_scheduled_statuses(status_raw: str) -> None:
    row = bronze_to_silver(make_bronze(status_raw=status_raw), AIRPORTS)
    assert row is not None
    assert row["status"] == "scheduled"


# ---------- silver_to_gold -----------------------------------------------

TURKISH_IATAS = {"IST", "SAW", "ESB", "ADB", "AYT", "D50", "D68"}


def make_silver(**overrides: object) -> dict:
    base = {
        "id": 42,
        "flight_number": "TK123",
        "flight_date": datetime(2026, 4, 15).date(),
        "direction": "departure",
        "scrape_airport_iata": "IST",
        "airline_name": "Turkish Airlines",
        "origin_iata": "IST",
        "destination_iata": "AYT",
        "status": "landed",
        "scheduled_departure": datetime(2026, 4, 15, 14, 30, tzinfo=UTC),
        "departure_delay_min": 20,
        "is_landed": True,
        "origin_weather_fetched": True,
        "dest_weather_fetched": True,
        "origin_temperature_c": 18.5,
        "origin_wind_speed_kmh": 12.0,
        "origin_wind_direction": 270,
        "origin_precipitation_mm": 0.0,
        "origin_cloud_cover_pct": 40,
        "origin_visibility_m": 10000,
        "origin_weather_code": 2,  # cloudy
        "dest_temperature_c": 22.0,
        "dest_wind_speed_kmh": 8.0,
        "dest_wind_direction": 180,
        "dest_precipitation_mm": 0.0,
        "dest_cloud_cover_pct": 10,
        "dest_visibility_m": 15000,
        "dest_weather_code": 0,  # clear
    }
    base.update(overrides)
    return base


def test_silver_to_gold_happy_path() -> None:
    g = silver_to_gold(make_silver(), TURKISH_IATAS, "v1", "run-1")
    assert g is not None
    assert g["silver_flight_id"] == 42
    assert g["pipeline_run_id"] == "run-1"
    assert g["feature_version"] == "v1"
    assert g["origin_iata"] == "IST"
    assert g["destination_iata"] == "AYT"
    assert g["route_key"] == "IST_AYT"
    assert g["route_type"] == "domestic"
    assert g["origin_weather_category"] == "cloudy"
    assert g["dest_weather_category"] == "clear"
    assert g["is_delayed"] is True  # 20 > 15
    assert g["departure_delay_min"] == 20
    assert g["departure_hour"] == 14
    assert g["departure_season"] == 1  # spring


def test_silver_to_gold_international_route() -> None:
    g = silver_to_gold(
        make_silver(destination_iata="FRA"),  # not in TURKISH_IATAS
        TURKISH_IATAS,
        "v1",
        None,
    )
    assert g is not None
    assert g["route_type"] == "international"


def test_silver_to_gold_accepts_object_like() -> None:
    # gold_promote_step will call with SQLAlchemy row objects
    class SilverRow:
        pass

    row = SilverRow()
    for k, v in make_silver().items():
        setattr(row, k, v)
    g = silver_to_gold(row, TURKISH_IATAS, "v1", None)
    assert g is not None
    assert g["silver_flight_id"] == 42


def test_silver_to_gold_rejects_not_landed() -> None:
    assert (
        silver_to_gold(
            make_silver(is_landed=False, status="scheduled"),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )


def test_silver_to_gold_rejects_cancelled() -> None:
    assert (
        silver_to_gold(
            make_silver(status="cancelled"),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )


def test_silver_to_gold_rejects_missing_weather() -> None:
    assert (
        silver_to_gold(
            make_silver(origin_weather_fetched=False),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )
    assert (
        silver_to_gold(
            make_silver(dest_weather_fetched=False),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )


def test_silver_to_gold_rejects_missing_iata() -> None:
    assert (
        silver_to_gold(
            make_silver(destination_iata=None),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )


def test_silver_to_gold_rejects_null_delay() -> None:
    assert (
        silver_to_gold(
            make_silver(departure_delay_min=None),
            TURKISH_IATAS,
            "v1",
            None,
        )
        is None
    )


def test_silver_to_gold_on_time_flight() -> None:
    g = silver_to_gold(
        make_silver(departure_delay_min=5),
        TURKISH_IATAS,
        "v1",
        None,
    )
    assert g is not None
    assert g["is_delayed"] is False
    assert g["departure_delay_min"] == 5


def test_silver_to_gold_clamps_negative_delay() -> None:
    g = silver_to_gold(
        make_silver(departure_delay_min=-3),
        TURKISH_IATAS,
        "v1",
        None,
    )
    assert g is not None
    assert g["is_delayed"] is False
    assert g["departure_delay_min"] == 0  # clamped


# ---------- weather_fetch_step signature -----------------------------------


def test_weather_fetch_step_default_batch_drains_daily_inflow() -> None:
    """Regression: ``batch_size`` default must be large enough to drain the
    24h Silver inflow (~5–6k rows) within a single 2h DAG cycle. Set to 5000
    after observing the 200-default backlog at 0.77% weather coverage on
    62k Silver rows (2026-04-29).
    """
    sig = inspect.signature(weather_fetch_step)
    assert sig.parameters["batch_size"].default >= 5000


def test_weather_fetch_step_filters_to_fetchable_iatas(monkeypatch) -> None:
    """Regression: query must restrict to rows whose missing side has
    coordinates we can actually look up. The earlier filter pulled any row
    with a missing weather flag; non-hub-to-non-hub rows then clogged the
    batch and starved fetchable hub-to-hub rows of throughput
    (observed 2026-04-30: Gold growth +12 rows in 11h).
    """
    from sqlalchemy import select as sa_select

    from adp.features import pipeline as pipeline_mod

    captured: dict = {}

    class _DummyClient:
        def get_hourly(self, *_a, **_kw):
            return None

        def close(self):
            pass

    monkeypatch.setattr(pipeline_mod, "OpenMeteoClient", lambda: _DummyClient(), raising=False)

    class _ScalarsResult:
        def all(self):
            return []

    class _ExecuteResult:
        def scalars(self):
            return _ScalarsResult()

    class _Session:
        def execute(self, stmt):
            captured["stmt"] = stmt
            return _ExecuteResult()

        def commit(self):
            pass

    weather_fetch_step(_Session(), [{"iata": "IST", "latitude": 1.0, "longitude": 2.0}])
    sql = str(captured["stmt"].compile(compile_kwargs={"literal_binds": True}))
    # Both sides of the OR must reference the IATA whitelist
    assert sql.count("origin_iata IN") == 1
    assert sql.count("destination_iata IN") == 1
    # And both sides must require the weather flag to be False
    assert "origin_weather_fetched" in sql
    assert "dest_weather_fetched" in sql
    # Sanity: the dummy stmt was a SELECT
    assert isinstance(captured["stmt"], type(sa_select(1)))

"""Pure-function tests for ``src/adp/features/engineering.py``."""

from __future__ import annotations

from datetime import UTC, datetime

from adp.features.engineering import (
    build_route_key,
    compute_is_delayed,
    compute_temporal_features,
    wmo_to_category,
)

# ---------- compute_temporal_features ------------------------------------


def test_temporal_features_weekday_daytime() -> None:
    # Wednesday 2026-04-15 14:30 UTC → spring, not weekend, not night
    dt = datetime(2026, 4, 15, 14, 30, tzinfo=UTC)
    got = compute_temporal_features(dt)
    assert got == {
        "departure_hour": 14,
        "departure_day_of_week": 2,  # Wednesday
        "departure_month": 4,
        "departure_season": 1,  # spring
        "is_weekend": False,
        "is_night_flight": False,
    }


def test_temporal_features_weekend_night() -> None:
    # Saturday 2026-01-17 23:45 UTC → winter, weekend, night flight
    dt = datetime(2026, 1, 17, 23, 45, tzinfo=UTC)
    got = compute_temporal_features(dt)
    assert got["departure_hour"] == 23
    assert got["departure_day_of_week"] == 5  # Saturday
    assert got["departure_season"] == 4  # winter
    assert got["is_weekend"] is True
    assert got["is_night_flight"] is True


def test_temporal_features_night_boundaries() -> None:
    # Night = [22:00, 06:00) → 22:00 night, 21:59 not, 05:59 night, 06:00 not
    base = datetime(2026, 6, 10, 0, 0, tzinfo=UTC)  # summer Wed
    assert compute_temporal_features(base.replace(hour=22))["is_night_flight"] is True
    assert compute_temporal_features(base.replace(hour=21, minute=59))["is_night_flight"] is False
    assert compute_temporal_features(base.replace(hour=5, minute=59))["is_night_flight"] is True
    assert compute_temporal_features(base.replace(hour=6))["is_night_flight"] is False


def test_temporal_features_seasons() -> None:
    # 3-5 spring, 6-8 summer, 9-11 autumn, 12/1/2 winter
    def season_of(month: int) -> int:
        return compute_temporal_features(datetime(2026, month, 15, 12, 0, tzinfo=UTC))[
            "departure_season"
        ]

    assert [season_of(m) for m in (3, 4, 5)] == [1, 1, 1]
    assert [season_of(m) for m in (6, 7, 8)] == [2, 2, 2]
    assert [season_of(m) for m in (9, 10, 11)] == [3, 3, 3]
    assert [season_of(m) for m in (12, 1, 2)] == [4, 4, 4]


# ---------- wmo_to_category ----------------------------------------------


def test_wmo_categories() -> None:
    assert wmo_to_category(0) == "clear"
    assert wmo_to_category(1) == "cloudy"
    assert wmo_to_category(3) == "cloudy"
    assert wmo_to_category(45) == "fog"
    assert wmo_to_category(48) == "fog"
    assert wmo_to_category(55) == "rain"
    assert wmo_to_category(67) == "rain"
    assert wmo_to_category(73) == "snow"
    assert wmo_to_category(81) == "showers"
    assert wmo_to_category(86) == "snow_showers"
    assert wmo_to_category(99) == "thunderstorm"


def test_wmo_category_unknown() -> None:
    # None + out-of-range WMO codes fall back to "unknown"
    assert wmo_to_category(None) == "unknown"
    assert wmo_to_category(4) == "unknown"  # gap between cloudy (1-3) and fog (45)
    assert wmo_to_category(200) == "unknown"
    assert wmo_to_category(-1) == "unknown"


# ---------- compute_is_delayed -------------------------------------------


def test_is_delayed_standard() -> None:
    assert compute_is_delayed(0) is False
    assert compute_is_delayed(15) is False  # threshold is strict >
    assert compute_is_delayed(16) is True
    assert compute_is_delayed(120) is True


def test_is_delayed_none_or_negative() -> None:
    # Silver clamps negative to 0; engineering treats None/negative as on-time
    assert compute_is_delayed(None) is False
    assert compute_is_delayed(-5) is False


def test_is_delayed_custom_threshold() -> None:
    assert compute_is_delayed(20, threshold=30) is False
    assert compute_is_delayed(31, threshold=30) is True


# ---------- build_route_key ----------------------------------------------


def test_build_route_key() -> None:
    assert build_route_key("IST", "ADB") == "IST_ADB"
    assert build_route_key("saw", "ayt") == "SAW_AYT"  # upper-cased


def test_build_route_key_unknown_sides() -> None:
    assert build_route_key(None, "IST") == "UNK_IST"
    assert build_route_key("IST", None) == "IST_UNK"
    assert build_route_key(None, None) == "UNK_UNK"

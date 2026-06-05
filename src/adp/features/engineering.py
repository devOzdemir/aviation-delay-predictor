"""Gold feature derivations — pure functions, no DB access.

Derives the model feature set and the Gold column layout.
All computations here are deterministic and stateless so they compose cleanly
into both the Gold-promotion batch path and the online inference path.
"""

from __future__ import annotations

from datetime import datetime

_SPRING_MONTHS = {3, 4, 5}
_SUMMER_MONTHS = {6, 7, 8}
_AUTUMN_MONTHS = {9, 10, 11}

_WMO_CATEGORY_RANGES: tuple[tuple[range, str], ...] = (
    (range(0, 1), "clear"),
    (range(1, 4), "cloudy"),
    (range(45, 49), "fog"),
    (range(51, 68), "rain"),
    (range(71, 78), "snow"),
    (range(80, 83), "showers"),
    (range(85, 87), "snow_showers"),
    (range(95, 100), "thunderstorm"),
)


def compute_temporal_features(scheduled_departure: datetime) -> dict[str, int | bool]:
    """Return the 6 temporal features derived from a scheduled-departure UTC datetime.

    Night flight band is ``[22:00, 06:00)`` UTC.
    """
    month = scheduled_departure.month
    hour = scheduled_departure.hour
    dow = scheduled_departure.weekday()  # 0=Mon … 6=Sun
    return {
        "departure_hour": hour,
        "departure_day_of_week": dow,
        "departure_month": month,
        "departure_season": _month_to_season(month),
        "is_weekend": dow >= 5,
        "is_night_flight": hour >= 22 or hour < 6,
    }


def _month_to_season(month: int) -> int:
    if month in _SPRING_MONTHS:
        return 1
    if month in _SUMMER_MONTHS:
        return 2
    if month in _AUTUMN_MONTHS:
        return 3
    return 4  # 12, 1, 2 → winter


def wmo_to_category(weather_code: int | None) -> str:
    """Map an Open-Meteo WMO code to its categorical bucket.

    Unknown / None / out-of-range codes return
    ``"unknown"`` so downstream OrdinalEncoder can treat them as a
    first-class category rather than failing on missing values.
    """
    if weather_code is None:
        return "unknown"
    for bucket, name in _WMO_CATEGORY_RANGES:
        if weather_code in bucket:
            return name
    return "unknown"


def compute_is_delayed(delay_min: int | None, threshold: int = 15) -> bool:
    """Binary delay label: ``True`` when ``delay_min > threshold``.

    Threshold source: `configs/config.yaml::medallion.delay_threshold_minutes`.
    ``None`` and negative values (early departures) count as on-time.
    """
    if delay_min is None:
        return False
    return delay_min > threshold


def build_route_key(origin: str | None, destination: str | None) -> str:
    """Concatenate origin + destination IATA as a single categorical.

    Missing sides fall back to ``"UNK"`` so the column is NOT NULL in Gold.
    """
    left = (origin or "UNK").upper()
    right = (destination or "UNK").upper()
    return f"{left}_{right}"

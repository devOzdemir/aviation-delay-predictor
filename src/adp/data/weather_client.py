"""Open-Meteo weather client — one HTTP call per ``(airport, date)``.

Open-Meteo is keyless, historical data back to 1940, 10k
req/day free-tier. We only need weather at the ``scheduled_departure`` hour
(UTC), so a single request per ``(airport, date)`` caches all 24 hours.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = (
    "temperature_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    "precipitation",
    "cloud_cover",
    "visibility",
    "weather_code",
)


class OpenMeteoClient:
    """Keyless Open-Meteo client with in-process per-(lat, lon, date) cache."""

    def __init__(self, timeout_s: float = 10.0) -> None:
        self._client = httpx.Client(timeout=timeout_s)
        self._cache: dict[tuple[float, float, date], dict[int, dict[str, Any]] | None] = {}

    def get_hourly(
        self,
        airport: dict[str, Any],
        when: datetime,
    ) -> dict[str, Any] | None:
        """Return the weather dict for the UTC-hour slot that contains ``when``.

        Returns ``None`` when the API fails or the airport lacks coordinates
        (non-target scrape airports have no ``latitude``/``longitude``).
        """
        lat = airport.get("latitude")
        lon = airport.get("longitude")
        if lat is None or lon is None:
            return None
        utc_date = when.astimezone(tz=when.tzinfo).date() if when.tzinfo else when.date()
        key = (float(lat), float(lon), utc_date)
        if key not in self._cache:
            self._cache[key] = self._fetch_day(float(lat), float(lon), utc_date)
        day = self._cache[key]
        if day is None:
            return None
        return day.get(when.hour)

    def _fetch_day(
        self, lat: float, lon: float, when_date: date
    ) -> dict[int, dict[str, Any]] | None:
        params = {
            "latitude": f"{lat}",
            "longitude": f"{lon}",
            "start_date": when_date.isoformat(),
            "end_date": when_date.isoformat(),
            "hourly": ",".join(HOURLY_VARS),
            "timezone": "UTC",
        }
        try:
            resp = self._client.get(BASE_URL, params=params)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning(
                "open-meteo fetch failed for (%s, %s) %s: %s",
                lat,
                lon,
                when_date,
                exc,
            )
            return None
        data = resp.json().get("hourly") or {}
        times = data.get("time") or []
        if not times:
            return None
        hourly: dict[int, dict[str, Any]] = {}
        for idx, ts in enumerate(times):
            hour = datetime.fromisoformat(ts).hour
            hourly[hour] = {var: data.get(var, [None] * len(times))[idx] for var in HOURLY_VARS}
        return hourly

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OpenMeteoClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

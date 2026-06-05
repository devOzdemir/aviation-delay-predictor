"""Integration tests for dual-track prediction endpoints.

Requires the full stack (`make up`). Skips if `$API_BASE_URL` is not set.
"""

from __future__ import annotations

import os

import httpx
import pytest

pytestmark = pytest.mark.integration

API = os.environ.get("API_BASE_URL", "http://localhost:8000")


def _api_up() -> bool:
    try:
        r = httpx.get(f"{API}/health", timeout=3.0)
    except httpx.HTTPError:
        return False
    return r.status_code == 200


if not _api_up():
    pytest.skip(f"FastAPI not reachable at {API}", allow_module_level=True)


SAMPLE_POC = {
    "departure_month": 6,
    "departure_day_of_week": 3,
    "dep_time_blk": "0800-0859",
    "distance_group": 4,
    "segment_number": 2,
    "concurrent_flights": 25,
    "number_of_seats": 143,
    "airline_name": "Southwest Airlines Co.",
    "airport_flights_month": 13056,
    "airline_flights_month": 107363,
    "airline_airport_flights_month": 5873,
    "avg_monthly_pass_airport": 1_903_352,
    "avg_monthly_pass_airline": 13_382_999,
    "flt_attendants_per_pass": 0.000062,
    "ground_serv_per_pass": 0.000099,
    "plane_age": 8,
    "origin_iata": "McCarran International",
    "latitude": 36.08,
    "longitude": -115.152,
    "destination_iata": "Dallas Love Field",
    "origin_precipitation_mm": 0.0,
    "origin_snow_mm": 0.0,
    "origin_snow_depth": 0.0,
    "origin_temperature_c": 65.0,
    "origin_wind_speed_kmh": 2.91,
}


def test_health_reports_poc_ready() -> None:
    r = httpx.get(f"{API}/health", timeout=5.0)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["models"]["poc"] in {"ready", "unavailable"}
    assert body["models"]["live"] in {"ready", "unavailable"}


def test_predict_poc_happy_path() -> None:
    health = httpx.get(f"{API}/health").json()
    if health["models"]["poc"] != "ready":
        pytest.skip("PoC model not loaded in this environment")
    r = httpx.post(f"{API}/predict/poc", json=SAMPLE_POC, timeout=10.0)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["track"] == "poc"
    assert 0 <= body["prediction"]["delay_probability"] <= 1
    assert isinstance(body["prediction_id"], int)
    assert body["prediction_id"] > 0


def test_predict_live_returns_503_when_no_model() -> None:
    health = httpx.get(f"{API}/health").json()
    if health["models"]["live"] == "ready":
        pytest.skip("Live model is ready — this test targets the 503 path")
    r = httpx.post(
        f"{API}/predict/live",
        json={
            "departure_hour": 8,
            "departure_day_of_week": 3,
            "departure_month": 6,
            "departure_season": 2,
            "is_weekend": False,
            "is_night_flight": False,
            "origin_iata": "IST",
            "destination_iata": "ADB",
            "airline_name": "THY",
            "route_key": "IST_ADB",
            "direction": "departure",
            "route_type": "domestic",
            "origin_temperature_c": 20.0,
            "origin_wind_speed_kmh": 10.0,
            "origin_wind_direction": 180,
            "origin_precipitation_mm": 0.0,
            "origin_cloud_cover_pct": 25,
            "origin_visibility_m": 15000,
            "origin_weather_category": "cloudy",
            "dest_temperature_c": 22.0,
            "dest_wind_speed_kmh": 8.0,
            "dest_precipitation_mm": 0.0,
            "dest_cloud_cover_pct": 10,
            "dest_visibility_m": 20000,
            "dest_weather_category": "clear",
        },
        timeout=10.0,
    )
    assert r.status_code == 503
    assert "henüz" in r.json()["detail"].lower()

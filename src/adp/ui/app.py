"""Flask UI — dual-tab prediction gateway.

Routes:
    /               landing with model status
    /poc            Kaggle PoC form
    /poc/predict    POST → FastAPI /predict/poc → result
    /live           DHMI live form (disabled if no live model)
    /live/predict   POST → FastAPI /predict/live → result
    /health         for docker healthcheck

Config:
    API_BASE_URL       FastAPI internal URL (compose default: http://api:8000)
    FLASK_SECRET_KEY   Flask sessions / CSRF
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from flask import Flask, render_template, request

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "dev-secret-key")

API_BASE_URL = os.environ.get("API_BASE_URL", "http://api:8000")
META_DIR = Path(__file__).resolve().parents[3] / "data" / "metadata"
AIRPORTS_PATH = META_DIR / "airports.json"
SCRAPE_SCOPE_PATH = META_DIR / "scrape_scope.json"
AIRPORT_COORDS_PATH = META_DIR / "airport_coords.json"
US_AIRPORTS_PATH = META_DIR / "us_airports_preset.json"


def _api_health() -> dict[str, str]:
    try:
        r = httpx.get(f"{API_BASE_URL}/health", timeout=3.0)
        r.raise_for_status()
        return r.json()["models"]
    except Exception:
        return {"poc": "unavailable", "live": "unavailable"}


def _airports() -> list[dict[str, Any]]:
    """Return all DHMİ airports in scrape_scope, enriched with coordinates.

    Sources (in precedence order):
      1. ``airport_coords.json`` — keyed by IATA, lat/lon/timezone for all 54
         airports (populated by ``scripts/enrich_airport_coords.py``)
      2. ``airports.json`` — rich metadata for the 10 hub airports; supplies
         the display name when scrape_scope's entry is too terse
      3. ``scrape_scope.json`` — authoritative list of IATA codes + names

    Airports without coords (if enrichment hasn't run) still appear in the
    dropdown; JS disables Open-Meteo fetch for them and warns the user.
    """
    coords_by_iata: dict[str, dict[str, Any]] = {}
    if AIRPORT_COORDS_PATH.exists():
        coords_by_iata = json.loads(AIRPORT_COORDS_PATH.read_text(encoding="utf-8"))

    hubs_by_iata: dict[str, dict[str, Any]] = {}
    if AIRPORTS_PATH.exists():
        for entry in json.loads(AIRPORTS_PATH.read_text(encoding="utf-8")):
            hubs_by_iata[entry["iata"]] = entry

    scope: list[dict[str, Any]] = []
    if SCRAPE_SCOPE_PATH.exists():
        scope = json.loads(SCRAPE_SCOPE_PATH.read_text(encoding="utf-8"))

    if not scope:
        return list(hubs_by_iata.values())

    merged: list[dict[str, Any]] = []
    for entry in scope:
        iata = entry.get("iata")
        hub = hubs_by_iata.get(iata, {})
        coords = coords_by_iata.get(iata, {})
        merged.append(
            {
                "iata": iata,
                "name": hub.get("name") or entry.get("name") or iata,
                "latitude": coords.get("latitude"),
                "longitude": coords.get("longitude"),
                "timezone": coords.get("timezone"),
                "is_hub": iata in hubs_by_iata,
            }
        )

    merged.sort(key=lambda a: (not a["is_hub"], a["iata"]))
    return merged


def _us_airports() -> list[dict[str, Any]]:
    if not US_AIRPORTS_PATH.exists():
        return []
    return json.loads(US_AIRPORTS_PATH.read_text(encoding="utf-8"))


def _normalise_poc(form: dict[str, Any]) -> dict[str, Any]:
    """Cast Flask form strings to the types PoCPredictRequest expects."""
    int_fields = (
        "departure_month",
        "departure_day_of_week",
        "distance_group",
        "segment_number",
        "concurrent_flights",
        "number_of_seats",
        "airport_flights_month",
        "airline_flights_month",
        "airline_airport_flights_month",
        "avg_monthly_pass_airport",
        "avg_monthly_pass_airline",
        "plane_age",
    )
    float_fields = (
        "flt_attendants_per_pass",
        "ground_serv_per_pass",
        "latitude",
        "longitude",
        "origin_precipitation_mm",
        "origin_snow_mm",
        "origin_snow_depth",
        "origin_temperature_c",
        "origin_wind_speed_kmh",
    )
    out: dict[str, Any] = dict(form)
    for k in int_fields:
        if k in out:
            out[k] = int(out[k])
    for k in float_fields:
        if k in out:
            out[k] = float(out[k])
    return out


def _normalise_live(form: dict[str, Any]) -> dict[str, Any]:
    int_fields = (
        "departure_hour",
        "departure_day_of_week",
        "departure_month",
        "departure_season",
        "origin_wind_direction",
        "origin_cloud_cover_pct",
        "origin_visibility_m",
        "dest_wind_direction",
        "dest_cloud_cover_pct",
        "dest_visibility_m",
    )
    float_fields = (
        "origin_temperature_c",
        "origin_wind_speed_kmh",
        "origin_precipitation_mm",
        "dest_temperature_c",
        "dest_wind_speed_kmh",
        "dest_precipitation_mm",
    )
    bool_fields = ("is_weekend", "is_night_flight")
    out: dict[str, Any] = {k: v for k, v in form.items() if k != "scheduled_departure"}
    for k in int_fields:
        if k in out:
            out[k] = int(out[k])
    for k in float_fields:
        if k in out:
            out[k] = float(out[k])
    for k in bool_fields:
        if k in out:
            out[k] = out[k] == "true"
    return out


@app.route("/")
def index():
    return render_template("index.html", models=_api_health(), active="home")


@app.route("/poc")
def poc_form():
    return render_template(
        "poc_form.html",
        models=_api_health(),
        us_airports=_us_airports(),
        active="poc",
    )


@app.post("/poc/predict")
def poc_predict():
    payload = _normalise_poc(request.form.to_dict())
    try:
        r = httpx.post(f"{API_BASE_URL}/predict/poc", json=payload, timeout=15.0)
        r.raise_for_status()
        return render_template("result.html", result=r.json(), models=_api_health(), active="poc")
    except httpx.HTTPStatusError as exc:
        return render_template(
            "poc_form.html",
            error=f"API hatası {exc.response.status_code}: {exc.response.text[:200]}",
            models=_api_health(),
            us_airports=_us_airports(),
            active="poc",
        )
    except Exception as exc:
        return render_template(
            "poc_form.html",
            error=f"Bağlantı hatası: {exc}",
            models=_api_health(),
            us_airports=_us_airports(),
            active="poc",
        )


@app.route("/live")
def live_form():
    return render_template(
        "live_form.html",
        models=_api_health(),
        airports=_airports(),
        active="live",
    )


@app.post("/live/predict")
def live_predict():
    payload = _normalise_live(request.form.to_dict())
    try:
        r = httpx.post(f"{API_BASE_URL}/predict/live", json=payload, timeout=15.0)
        r.raise_for_status()
        return render_template("result.html", result=r.json(), models=_api_health(), active="live")
    except httpx.HTTPStatusError as exc:
        detail = (
            exc.response.json().get("detail", exc.response.text[:200])
            if exc.response.headers.get("content-type", "").startswith("application/json")
            else exc.response.text[:200]
        )
        return render_template(
            "live_form.html",
            error=f"API hatası {exc.response.status_code}: {detail}",
            models=_api_health(),
            airports=_airports(),
            active="live",
        )
    except Exception as exc:
        return render_template(
            "live_form.html",
            error=f"Bağlantı hatası: {exc}",
            models=_api_health(),
            airports=_airports(),
            active="live",
        )


@app.route("/admin")
def admin_dashboard():
    """Read-only operational snapshot: pipeline, registry, DAGs, drift."""
    try:
        r = httpx.get(f"{API_BASE_URL}/admin/overview", timeout=30.0)
        r.raise_for_status()
        overview = r.json()
        error = None
    except Exception as exc:
        overview = {}
        error = f"Overview fetch failed: {exc}"
    return render_template(
        "admin.html",
        models=_api_health(),
        overview=overview,
        error=error,
        active="admin",
    )


@app.route("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

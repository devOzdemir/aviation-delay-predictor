"""Pydantic schemas for FastAPI dual-track serving.

Two tracks — `poc` (Kaggle 2019) and `live` (DHMI) — have distinct feature
sets, so each gets its own request model. Response shapes are parallel for
UI consistency.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# --- PoC (Kaggle) ----------------------------------------------------------


class PoCPredictRequest(BaseModel):
    """Features the Kaggle 2019 classifier expects (notebook 05 gold schema)."""

    departure_month: int = Field(ge=1, le=12)
    departure_day_of_week: int = Field(ge=0, le=6, description="0=Monday")
    dep_time_blk: str = Field(pattern=r"^\d{4}-\d{4}$", description="e.g. 0800-0859")
    distance_group: int = Field(ge=1, le=11)
    segment_number: int = Field(ge=1, le=20)
    concurrent_flights: int = Field(ge=0)
    number_of_seats: int = Field(ge=0)
    airline_name: str
    airport_flights_month: int = Field(ge=0)
    airline_flights_month: int = Field(ge=0)
    airline_airport_flights_month: int = Field(ge=0)
    avg_monthly_pass_airport: int = Field(ge=0)
    avg_monthly_pass_airline: int = Field(ge=0)
    flt_attendants_per_pass: float = Field(ge=0)
    ground_serv_per_pass: float = Field(ge=0)
    plane_age: int = Field(ge=0, le=60)
    origin_iata: str = Field(description="Departing airport IATA or name")
    latitude: float
    longitude: float
    destination_iata: str = Field(description="Previous / other airport")
    origin_precipitation_mm: float = Field(ge=0)
    origin_snow_mm: float = Field(ge=0)
    origin_snow_depth: float = Field(ge=0)
    origin_temperature_c: float
    origin_wind_speed_kmh: float = Field(ge=0)


# --- Live (DHMI) -----------------------------------------------------------


class LivePredictRequest(BaseModel):
    """Features the DHMI classifier will expect.

    This track is 503 until a live model is registered as Production.
    """

    departure_hour: int = Field(ge=0, le=23, description="UTC")
    departure_day_of_week: int = Field(ge=0, le=6)
    departure_month: int = Field(ge=1, le=12)
    departure_season: int = Field(ge=1, le=4)
    is_weekend: bool
    is_night_flight: bool
    origin_iata: str
    destination_iata: str
    airline_name: str
    route_key: str
    direction: Literal["arrival", "departure"]
    route_type: Literal["domestic", "international"]
    origin_temperature_c: float
    origin_wind_speed_kmh: float = Field(ge=0)
    origin_wind_direction: int = Field(ge=0, le=360)
    origin_precipitation_mm: float = Field(ge=0)
    origin_cloud_cover_pct: int = Field(ge=0, le=100)
    origin_visibility_m: int = Field(ge=0)
    origin_weather_category: str
    dest_temperature_c: float
    dest_wind_speed_kmh: float = Field(ge=0)
    dest_wind_direction: int = Field(ge=0, le=360)
    dest_precipitation_mm: float = Field(ge=0)
    dest_cloud_cover_pct: int = Field(ge=0, le=100)
    dest_visibility_m: int = Field(ge=0)
    dest_weather_category: str


# --- Responses -------------------------------------------------------------


class PredictionOutput(BaseModel):
    delay_probability: float = Field(ge=0.0, le=1.0)
    is_delayed: bool
    predicted_delay_min: int | None


class ModelInfo(BaseModel):
    name: str
    version: str
    stage: str
    run_id: str | None = None


class ModelBundle(BaseModel):
    classifier: ModelInfo | None
    regressor: ModelInfo | None


class PredictResponse(BaseModel):
    track: Literal["poc", "live"]
    prediction: PredictionOutput
    model_info: ModelBundle
    prediction_id: int
    predicted_at: datetime


class HealthResponse(BaseModel):
    status: str
    models: dict[str, str]

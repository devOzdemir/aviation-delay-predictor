"""SQLAlchemy ORM models for the medallion tables.

Phase C covers Bronze only. Silver and Gold arrive with ETL-01..03.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class BronzeFlightScrape(Base):
    __tablename__ = "bronze_flight_scrapes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scraped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scrape_airport_iata: Mapped[str] = mapped_column(String(5), nullable=False)
    direction: Mapped[str] = mapped_column(String(11), nullable=False)
    route_type: Mapped[str] = mapped_column(String(13), nullable=False)
    flight_number: Mapped[str] = mapped_column(String(10), nullable=False)
    flight_date_raw: Mapped[str | None] = mapped_column(String(12), nullable=True)
    status_raw: Mapped[str | None] = mapped_column(String(60), nullable=True)
    airline_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    location_display: Mapped[str | None] = mapped_column(String(80), nullable=True)
    scheduled_time_str: Mapped[str | None] = mapped_column(String(6), nullable=True)
    estimated_time_str: Mapped[str | None] = mapped_column(String(6), nullable=True)
    # Text, not String(20): DHMİ's "Gate" field can exceed 20 chars (multi-belt
    # strings), which silently broke every Bronze batch insert for ~20h on
    # 2026-05-30/31 (StringDataRightTruncation). Raw Bronze fields must not cap
    # length.
    baggage_belt: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "direction IN ('arrival', 'departure')",
            name="bronze_flight_scrapes_direction_check",
        ),
        CheckConstraint(
            "route_type IN ('domestic', 'international')",
            name="bronze_flight_scrapes_route_type_check",
        ),
        UniqueConstraint(
            "flight_number",
            "flight_date_raw",
            "scraped_at",
            "scrape_airport_iata",
            "direction",
            name="uq_bronze_flight_scrape",
        ),
        Index("ix_bronze_scraped_at", "scraped_at"),
        Index("ix_bronze_flight_lookup", "flight_number", "flight_date_raw"),
    )


class SilverFlight(Base):
    __tablename__ = "silver_flights"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    flight_number: Mapped[str] = mapped_column(String(15), nullable=False)
    flight_date: Mapped[date] = mapped_column(Date, nullable=False)
    direction: Mapped[str] = mapped_column(String(11), nullable=False)
    scrape_airport_iata: Mapped[str] = mapped_column(String(5), nullable=False)

    airline_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    origin_iata: Mapped[str | None] = mapped_column(String(5), nullable=True)
    destination_iata: Mapped[str | None] = mapped_column(String(5), nullable=True)

    status: Mapped[str] = mapped_column(String(12), nullable=False)
    scheduled_departure: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    estimated_departure: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    departure_delay_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_landed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    origin_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_wind_speed_kmh: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_wind_direction: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin_precipitation_mm: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_cloud_cover_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin_visibility_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    origin_weather_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin_weather_fetched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    dest_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_wind_speed_kmh: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_wind_direction: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dest_precipitation_mm: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_cloud_cover_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dest_visibility_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dest_weather_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dest_weather_fetched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    bronze_scrape_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_scraped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "direction IN ('arrival', 'departure')",
            name="silver_flights_direction_check",
        ),
        CheckConstraint(
            "status IN ('scheduled','delayed','departed','landed','cancelled')",
            name="silver_flights_status_check",
        ),
        UniqueConstraint(
            "flight_number",
            "flight_date",
            "direction",
            "scrape_airport_iata",
            name="uq_silver_flight",
        ),
        Index("ix_silver_scheduled", "scheduled_departure"),
    )


class GoldFeature(Base):
    __tablename__ = "gold_features"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    silver_flight_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("silver_flights.id"), nullable=False
    )
    pipeline_run_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    feature_version: Mapped[str] = mapped_column(String(10), nullable=False)

    departure_hour: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    departure_day_of_week: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    departure_month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    departure_season: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_weekend: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_night_flight: Mapped[bool] = mapped_column(Boolean, nullable=False)

    origin_iata: Mapped[str] = mapped_column(String(5), nullable=False)
    destination_iata: Mapped[str] = mapped_column(String(5), nullable=False)
    airline_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    route_key: Mapped[str] = mapped_column(String(12), nullable=False)
    direction: Mapped[str] = mapped_column(String(11), nullable=False)
    route_type: Mapped[str] = mapped_column(String(13), nullable=False)

    origin_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_wind_speed_kmh: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_wind_direction: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin_precipitation_mm: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    origin_cloud_cover_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin_visibility_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    origin_weather_category: Mapped[str] = mapped_column(String(15), nullable=False)

    dest_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_wind_speed_kmh: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_wind_direction: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dest_precipitation_mm: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    dest_cloud_cover_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dest_visibility_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dest_weather_category: Mapped[str] = mapped_column(String(15), nullable=False)

    is_delayed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    departure_delay_min: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "direction IN ('arrival', 'departure')",
            name="gold_features_direction_check",
        ),
        CheckConstraint(
            "route_type IN ('domestic', 'international')",
            name="gold_features_route_type_check",
        ),
        UniqueConstraint(
            "silver_flight_id",
            "feature_version",
            name="uq_gold_feature_version",
        ),
        Index("ix_gold_created_at", "created_at"),
        Index("ix_gold_feature_version", "feature_version"),
    )


class ModelPrediction(Base):
    __tablename__ = "model_predictions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    predicted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    track: Mapped[str] = mapped_column(String(10), nullable=False)
    flight_number: Mapped[str | None] = mapped_column(String(10), nullable=True)
    scheduled_departure: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(60), nullable=False)
    model_version: Mapped[str] = mapped_column(String(10), nullable=False)
    mlflow_run_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    delay_probability: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)
    predicted_delay_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_features: Mapped[dict] = mapped_column(JSONB, nullable=False)
    actual_is_delayed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    actual_delay_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feedback_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint("track IN ('poc', 'live')", name="model_predictions_track_check"),
        Index("ix_predictions_track_time", "track", "predicted_at"),
    )

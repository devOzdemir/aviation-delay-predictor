-- =============================================================================
-- Aviation Delay Predictor — PostgreSQL Initialisation
-- =============================================================================
-- Runs on first container boot inside POSTGRES_DB (aviation_db by default).
-- POSTGRES_DB itself is auto-created by the postgres image from env vars.
-- =============================================================================

-- Airflow metadata DB (host Airflow's own tables separately from app data)
CREATE DATABASE airflow_metadb;

-- =============================================================================
-- Medallion: Bronze — append-only raw DHMI scrapes
-- =============================================================================
-- Every row is one API flight record as observed at scrape time.
-- Silver ETL reads this, never mutates. Bronze retention policy = 90 days.

CREATE TABLE IF NOT EXISTS bronze_flight_scrapes (
    id                    BIGSERIAL PRIMARY KEY,
    scraped_at            TIMESTAMPTZ NOT NULL,
    scrape_airport_iata   VARCHAR(5)  NOT NULL,
    direction             VARCHAR(11) NOT NULL
        CHECK (direction IN ('arrival', 'departure')),
    route_type            VARCHAR(13) NOT NULL
        CHECK (route_type IN ('domestic', 'international')),
    flight_number         VARCHAR(10) NOT NULL,
    flight_date_raw       VARCHAR(12),
    status_raw            VARCHAR(60),
    airline_name          VARCHAR(80),
    location_display      VARCHAR(80),
    scheduled_time_str    VARCHAR(6),
    estimated_time_str    VARCHAR(6),
    baggage_belt          VARCHAR(20),   -- DHMI sometimes returns free text here (e.g. "2 APRON TARAFI")
    CONSTRAINT uq_bronze_flight_scrape UNIQUE (
        flight_number, flight_date_raw, scraped_at,
        scrape_airport_iata, direction
    )
);

CREATE INDEX IF NOT EXISTS ix_bronze_scraped_at
    ON bronze_flight_scrapes (scraped_at DESC);

CREATE INDEX IF NOT EXISTS ix_bronze_flight_lookup
    ON bronze_flight_scrapes (flight_number, flight_date_raw);

-- =============================================================================
-- Medallion: Silver — latest state per flight identity, UTC + weather-enriched
-- =============================================================================
-- Upsert key: (flight_number, flight_date, direction,
-- scrape_airport_iata). Weather columns set once by weather ETL and never
-- overwritten by silver_transform.

CREATE TABLE IF NOT EXISTS silver_flights (
    id                         BIGSERIAL PRIMARY KEY,
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    flight_number              VARCHAR(15) NOT NULL,
    flight_date                DATE NOT NULL,
    direction                  VARCHAR(11) NOT NULL
        CHECK (direction IN ('arrival', 'departure')),
    scrape_airport_iata        VARCHAR(5) NOT NULL,

    airline_name               VARCHAR(120),
    origin_iata                VARCHAR(5),
    destination_iata           VARCHAR(5),

    status                     VARCHAR(12) NOT NULL
        CHECK (status IN ('scheduled','delayed','departed','landed','cancelled')),

    scheduled_departure        TIMESTAMPTZ NOT NULL,
    estimated_departure        TIMESTAMPTZ,
    departure_delay_min        INTEGER,
    is_landed                  BOOLEAN NOT NULL DEFAULT FALSE,

    origin_temperature_c       NUMERIC,
    origin_wind_speed_kmh      NUMERIC,
    origin_wind_direction      SMALLINT,
    origin_precipitation_mm    NUMERIC,
    origin_cloud_cover_pct     SMALLINT,
    origin_visibility_m        INTEGER,
    origin_weather_code        SMALLINT,
    origin_weather_fetched     BOOLEAN NOT NULL DEFAULT FALSE,

    dest_temperature_c         NUMERIC,
    dest_wind_speed_kmh        NUMERIC,
    dest_wind_direction        SMALLINT,
    dest_precipitation_mm      NUMERIC,
    dest_cloud_cover_pct       SMALLINT,
    dest_visibility_m          INTEGER,
    dest_weather_code          SMALLINT,
    dest_weather_fetched       BOOLEAN NOT NULL DEFAULT FALSE,

    bronze_scrape_count        INTEGER NOT NULL DEFAULT 1,
    first_seen_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_scraped_at            TIMESTAMPTZ NOT NULL,

    CONSTRAINT uq_silver_flight UNIQUE (
        flight_number, flight_date, direction, scrape_airport_iata
    )
);

CREATE INDEX IF NOT EXISTS ix_silver_scheduled
    ON silver_flights (scheduled_departure);

CREATE INDEX IF NOT EXISTS ix_silver_weather_pending
    ON silver_flights (origin_weather_fetched, dest_weather_fetched)
    WHERE NOT origin_weather_fetched OR NOT dest_weather_fetched;

CREATE INDEX IF NOT EXISTS ix_silver_gold_ready
    ON silver_flights (is_landed, origin_weather_fetched, dest_weather_fetched)
    WHERE is_landed AND origin_weather_fetched AND dest_weather_fetched;

-- =============================================================================
-- Medallion: Gold — ML-ready feature rows, insert-only
-- =============================================================================
-- Promoted from Silver only when is_landed AND both
-- weather flags AND status != 'cancelled'. Unique on (silver_flight_id,
-- feature_version) so a Silver row can land in Gold once per feature schema.

CREATE TABLE IF NOT EXISTS gold_features (
    id                         BIGSERIAL PRIMARY KEY,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    silver_flight_id           BIGINT NOT NULL REFERENCES silver_flights(id),
    pipeline_run_id            VARCHAR(80),
    feature_version            VARCHAR(10) NOT NULL,

    departure_hour             SMALLINT NOT NULL,
    departure_day_of_week      SMALLINT NOT NULL,
    departure_month            SMALLINT NOT NULL,
    departure_season           SMALLINT NOT NULL,
    is_weekend                 BOOLEAN  NOT NULL,
    is_night_flight            BOOLEAN  NOT NULL,

    origin_iata                VARCHAR(5)  NOT NULL,
    destination_iata           VARCHAR(5)  NOT NULL,
    airline_name               VARCHAR(120),
    route_key                  VARCHAR(12) NOT NULL,
    direction                  VARCHAR(11) NOT NULL
        CHECK (direction IN ('arrival', 'departure')),
    route_type                 VARCHAR(13) NOT NULL
        CHECK (route_type IN ('domestic', 'international')),

    origin_temperature_c       NUMERIC,
    origin_wind_speed_kmh      NUMERIC,
    origin_wind_direction      SMALLINT,
    origin_precipitation_mm    NUMERIC,
    origin_cloud_cover_pct     SMALLINT,
    origin_visibility_m        INTEGER,
    origin_weather_category    VARCHAR(15) NOT NULL,

    dest_temperature_c         NUMERIC,
    dest_wind_speed_kmh        NUMERIC,
    dest_wind_direction        SMALLINT,
    dest_precipitation_mm      NUMERIC,
    dest_cloud_cover_pct       SMALLINT,
    dest_visibility_m          INTEGER,
    dest_weather_category      VARCHAR(15) NOT NULL,

    is_delayed                 BOOLEAN NOT NULL,
    departure_delay_min        INTEGER NOT NULL,

    CONSTRAINT uq_gold_feature_version UNIQUE (silver_flight_id, feature_version)
);

CREATE INDEX IF NOT EXISTS ix_gold_created_at
    ON gold_features (created_at DESC);

CREATE INDEX IF NOT EXISTS ix_gold_feature_version
    ON gold_features (feature_version);

-- =============================================================================
-- Serving: model_predictions — two-track prediction log
-- =============================================================================
-- Dual-track serving. `track='poc'` rows come from Kaggle classifier;
-- `track='live'` rows will come from the DHMI classifier once the live model
-- is registered in Production. input_features stores the full request body as
-- JSONB for drift monitoring and replay.

CREATE TABLE IF NOT EXISTS model_predictions (
    id                    BIGSERIAL PRIMARY KEY,
    predicted_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    track                 VARCHAR(10) NOT NULL
        CHECK (track IN ('poc', 'live')),
    flight_number         VARCHAR(10),
    scheduled_departure   TIMESTAMPTZ,
    model_name            VARCHAR(60) NOT NULL,
    model_version         VARCHAR(10) NOT NULL,
    mlflow_run_id         VARCHAR(50),
    delay_probability     NUMERIC(5,4),
    predicted_delay_min   INTEGER,
    input_features        JSONB NOT NULL,
    actual_is_delayed     BOOLEAN,
    actual_delay_min      INTEGER,
    feedback_recorded_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_predictions_track_time
    ON model_predictions (track, predicted_at DESC);

CREATE INDEX IF NOT EXISTS ix_predictions_flight
    ON model_predictions (flight_number, scheduled_departure)
    WHERE flight_number IS NOT NULL;

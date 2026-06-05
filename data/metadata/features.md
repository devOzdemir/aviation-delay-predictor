# Gold Feature Catalog — `feature_version = v1`

> Column-level catalog of the Gold feature set.
> **Implementation:** `src/adp/features/engineering.py` (derivations) +
> `src/adp/features/pipeline.py::gold_promote_step` (Silver → Gold insert).

This catalog exists so that anyone touching the ML layer — a new teammate,
the drift monitor, or future-us after a long break — can see every feature,
its dtype, its origin, and which spec section is authoritative, without
reverse-engineering it from SQL or pandas.

---

## 1. Feature groups

### 1.1 Identity & metadata

Not used by the model; kept for audit and partitioning.

| Column | Type | Source | Notes |
|---|---|---|---|
| `id` | bigserial | DB | — |
| `created_at` | timestamptz | DB (default `now()`) | Gold insertion time |
| `silver_flight_id` | bigint FK | → `silver_flights.id` | Audit trail back to Silver |
| `pipeline_run_id` | varchar(80) | Airflow `run_id` | Links a Gold row to the DAG run that produced it |
| `feature_version` | varchar(10) | Config — `v1` | Bumped when the schema/derivations change |

### 1.2 Temporal — derived from `silver_flights.scheduled_departure` (UTC)

All six come from `engineering.compute_temporal_features`.

| Column | Type | Derivation |
|---|---|---|
| `departure_hour` | smallint 0–23 | `.hour` |
| `departure_day_of_week` | smallint 0–6 | `.weekday()` — 0=Mon |
| `departure_month` | smallint 1–12 | `.month` |
| `departure_season` | smallint 1–4 | 1=spring (Mar–May), 2=summer, 3=autumn, 4=winter |
| `is_weekend` | boolean | `dow >= 5` |
| `is_night_flight` | boolean | `hour >= 22 OR hour < 6` |

Cyclical encoding (`sin/cos`) is applied at **preprocessing time**, not
persisted in Gold.

### 1.3 Route — passthrough from Silver + one derivation

| Column | Type | Source |
|---|---|---|
| `origin_iata` | varchar(5) | Silver |
| `destination_iata` | varchar(5) | Silver |
| `airline_name` | varchar(120) | Silver (nullable) |
| `direction` | varchar(11) | Silver |
| `route_type` | varchar(13) | **Bronze** — joined at promote time (Silver does not carry `route_type`) |
| `route_key` | varchar(12) | `"{origin}_{destination}"` via `engineering.build_route_key` |

### 1.4 Origin weather — at `scheduled_departure` UTC hour

| Column | Type | Source |
|---|---|---|
| `origin_temperature_c` | numeric | Silver (Open-Meteo) |
| `origin_wind_speed_kmh` | numeric | Silver |
| `origin_wind_direction` | smallint 0–360 | Silver |
| `origin_precipitation_mm` | numeric | Silver |
| `origin_cloud_cover_pct` | smallint 0–100 | Silver |
| `origin_visibility_m` | integer | Silver |
| `origin_weather_category` | varchar(15) | `engineering.wmo_to_category(origin_weather_code)` |

### 1.5 Destination weather — symmetric

Same column set with `dest_` prefix. Same derivations.

### 1.6 Labels

| Column | Type | Derivation |
|---|---|---|
| `is_delayed` | boolean | `departure_delay_min > 15` via `engineering.compute_is_delayed` |
| `departure_delay_min` | integer | Silver — already clamped ≥ 0 in the Silver ETL |

Both labels are populated at promotion time, never retroactively recomputed.

---

## 2. Inclusion rule (who gets into Gold)

A Silver row is eligible when **all** of:

1. `is_landed = TRUE` — ground-truth delay only (no in-progress estimates)
2. `origin_weather_fetched = TRUE`
3. `dest_weather_fetched = TRUE`
4. `status != 'cancelled'` — cancelled flights have no meaningful delay
5. Not already in `gold_features` for this `feature_version`

Rule lives in `pipeline.gold_promote_step`. Rule 5 is enforced by the
`UNIQUE (silver_flight_id, feature_version)` constraint + `ON CONFLICT DO
NOTHING`.

---

## 3. Excluded from the model at training time

Listed here so the exclusion is explicit, not implicit in training code:

| Column | Why excluded |
|---|---|
| `silver_flight_id`, `pipeline_run_id`, `feature_version`, `id`, `created_at` | Identity / audit, not predictive |
| `baggage_belt` (Bronze only, never promoted) | Not known at prediction time |
| `bronze_scrape_count`, `first_seen_at`, `last_scraped_at` (Silver only) | Internal audit |

---

## 4. Changing the feature schema

1. Bump `feature_version` (e.g. `v1` → `v2`) in `configs/config.yaml::medallion.gold_feature_version`
2. Add/rename/remove columns in `docker/postgres/init_db.sql`, `src/adp/db/schema.py::GoldFeature`, and this catalog
3. Run the Gold promotion DAG; the unique constraint lets new-version rows coexist with old-version rows for the same Silver flight
4. Retrain models pointing at the new version
5. Keep this catalog as the diff log so reviewers can see what changed and why

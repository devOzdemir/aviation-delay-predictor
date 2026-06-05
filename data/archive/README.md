# Final Dataset — Aviation Delay Predictor

Frozen export of the production database, taken on **2026-06-04** immediately
after the last ingestion cycle (final scrape tick: 15:07 UTC). All ingestion
was paused first, so the three medallion layers are mutually consistent.

| File | Rows | Columns | Description |
|---|---|---|---|
| `bronze_flight_scrapes.csv.gz` | 5,902,940 | 13 | Append-only raw scrape snapshots of DHMİ live flight boards (54 airports, every 2h, Apr–Jun 2026) |
| `silver_flights.csv.gz` | 273,867 | 33 | One row per flight — latest state, UTC-normalized times, normalized status, origin/destination weather |
| `gold_features.csv.gz` | 61,177 | 33 | ML-ready feature rows (landed ∧ both-side weather present ∧ not cancelled) |
| `model_predictions.csv.gz` | 44 | 14 | Predictions logged by the serving API, with backfilled ground truth |
| `schema.sql` | — | — | Full PostgreSQL DDL (`pg_dump --schema-only`) for all tables above |

## Usage

```python
import pandas as pd
gold = pd.read_csv("gold_features.csv.gz")
```

- CSVs are UTF-8 with a header row (PostgreSQL `COPY ... CSV HEADER`);
  `NULL` values appear as empty fields
- Boolean columns are exported in PostgreSQL text form (`t` / `f`) — map them
  with e.g. `df["is_delayed"].map({"t": 1, "f": 0})`
- All timestamps are `TIMESTAMPTZ` in **UTC**
- To restore into PostgreSQL: create the tables from `schema.sql`, then
  `\copy <table> FROM PROGRAM 'gunzip -c <file>.csv.gz' WITH (FORMAT csv, HEADER)`

## Integrity

```bash
shasum -a 256 -c SHA256SUMS
```

## Sources & attribution

- Flight data: public live departure/arrival boards of DHMİ (Turkish State
  Airports Authority), collected April–June 2026
- Weather data: [Open-Meteo](https://open-meteo.com/) — CC-BY 4.0

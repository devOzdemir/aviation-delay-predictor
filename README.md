# Aviation Delay Predictor

**An end-to-end MLOps system that predicts flight delays for Turkish airports** — live web scraping → medallion data lakehouse → automated training, promotion & drift monitoring → REST API + web UI.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/packaging-uv-DE5FE9)
![Airflow](https://img.shields.io/badge/Airflow-3.2-017CEE?logo=apacheairflow&logoColor=white)
![MLflow](https://img.shields.io/badge/MLflow-2.22-0194E2?logo=mlflow&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## Overview

Roughly one in five flights in Türkiye departs late. Given any upcoming flight, this system answers two questions:

1. **Will it be delayed?** — a binary classifier returns a delay probability
2. **By how much?** — a regressor estimates the delay in minutes

This is not a notebook demo. The full platform ran **24/7 in production on AWS (April–June 2026)**: scraping the live departure/arrival boards of **54 Turkish airports every 2 hours**, enriching each flight with origin/destination weather, retraining daily, auto-promoting champion models, and serving predictions through an API and a web UI. The cloud deployment has since been retired — this repository contains the complete codebase **plus the frozen final dataset (5.9M raw flight records)**, so the entire pipeline can be reproduced locally with Docker.

## Highlights

- **Live data engineering** — Playwright-based scraper that reverse-engineered the DHMİ flight-board API (session-scoped anti-bot token + pure HTTP fan-out: 216 endpoint combinations in ~10s per cycle)
- **Medallion lakehouse on PostgreSQL** — append-only Bronze (5.9M rows) → deduplicated, UTC-normalized Silver (274K flights) → ML-ready Gold (61K samples), all promoted by idempotent, windowed ETL steps
- **Weather enrichment** — Open-Meteo integration with per-(airport, day) caching; one API call covers thousands of flights
- **Automated ML lifecycle** — daily Airflow training DAG runs an Optuna-tuned tournament (XGBoost vs LightGBM vs Random Forest), logs to MLflow, and auto-promotes the champion through Staging → Production gates
- **Production monitoring** — PSI-based feature-drift detector with a cooldown-gated auto-retrain trigger, ground-truth backfill, and live F1/RMSE tracking
- **Dual-track serving** — FastAPI prediction service (`/predict/live` + `/predict/poc`) with hot model reload, fronted by a two-tab Flask UI
- **Engineering discipline** — 4,000+ lines of typed Python across 8 modules, **128 tests**, Ruff-clean, 12-container Docker Compose stack, fully driven by a self-documenting `Makefile`
- **PoC lab included** — 10 sequential notebooks that prototype the whole pipeline on a public 6.5M-row US flights dataset (Kaggle) before the live system was built

## Architecture

![System architecture](assets/system_architecture.png)

The data layer follows the **medallion pattern** on PostgreSQL 16:

| Layer | Table | Contents | Final size |
|---|---|---|---|
| 🥉 Bronze | `bronze_flight_scrapes` | Append-only raw scrape snapshots, every 2h | **5,902,940 rows** |
| 🥈 Silver | `silver_flights` | Latest state per flight — UTC times, normalized status, weather columns | **273,867 flights** |
| 🥇 Gold | `gold_features` | ML-ready feature rows (landed ∧ both-side weather ∧ not cancelled) | **61,177 samples** |

Two independent models are trained on Gold: a **delay classifier** (will this flight be ≥15 min late?) and a **delay regressor** (how many minutes?). Both are selected by Optuna tournaments with promotion gates that only replace the Production model when it is actually beaten.

## Results — 46 days in production

![Model evolution and data growth](assets/metrics_evolution.png)

- **Final Production champions:** XGBoost classifier `v26` (test F1 = 0.327 on a 9.17% positive class) and LightGBM regressor `v45` (test RMSE = 17.9 min) — out of 49 and 45 automatically registered versions
- **The data flywheel is visible:** early versions trained on a few hundred Gold rows swing wildly (tiny test folds); metrics stabilize as the dataset grows. The jump around **May 11** is a parser-coverage expansion that backfilled origin-airport codes and roughly 5×'d daily Gold throughput
- Every point on the top two curves is a daily training-DAG run, logged to MLflow and promoted (or rejected) automatically — no human in the loop

## Tech stack

| Tool | Role |
|---|---|
| **Python 3.12 + uv** | Single locked dependency graph (`uv.lock`), extras per service (`api`, `ml`, `scraper`, `ui`, …) |
| **Playwright** | Headless Chromium — acquires the DHMİ anti-bot session token; the rest is pure HTTP |
| **PostgreSQL 16** | Medallion lakehouse + Airflow metadata + MLflow backend store |
| **Apache Airflow 3.2** | DAG 01: 2-hourly ingestion (scrape → silver → weather → gold → DQ) · DAG 02: daily training · DAG 03: demo |
| **MLflow 2.22** | Experiment tracking + model registry with Staging/Production lifecycle |
| **MinIO** | S3-compatible artifact store for local mode |
| **XGBoost · LightGBM · scikit-learn · Optuna** | Three-algorithm champion tournaments with hyperparameter search |
| **FastAPI** | Prediction API, admin overview, token-gated hot model reload |
| **Flask** | Two-tab UI (US PoC model + live Türkiye model) with client-side weather autofill |
| **Docker Compose** | 12-container local stack, one command up |

## Quick start

Requires Docker Desktop and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this-repo> && cd aviation-delay-predictor
uv sync                      # install the locked dependency graph
cp .env.example .env         # fill in the CHANGE_ME secrets (generator commands are in the file)
make build && make up        # build images, start the 12-container stack
make airflow-init            # first-time Airflow setup
```

Then open:

| Service | URL |
|---|---|
| Flask UI | http://localhost:5001 |
| FastAPI docs | http://localhost:8000/docs |
| Airflow | http://localhost:8080 |
| MLflow | http://localhost:5050 |
| MinIO console | http://localhost:9001 |

Useful targets: `make scrape d=2026-06-01` (manual scrape) · `make etl` · `make train` · `make test` · `make lint` · `make help` for everything else.

> **Note:** the original AWS deployment (EC2 + RDS + S3 behind a zero-trust VPN) has been decommissioned. Everything in this repo targets the local Docker stack and works offline using the bundled dataset.

## Dataset

The final production database was exported on **2026-06-04**, right after the last ingestion cycle, and ships in [`data/archive/`](data/archive/):

```python
import pandas as pd

gold = pd.read_csv("data/archive/gold_features.csv.gz")     #    61,177 ML-ready rows
silver = pd.read_csv("data/archive/silver_flights.csv.gz")  #   273,867 flights
bronze = pd.read_csv("data/archive/bronze_flight_scrapes.csv.gz")  # 5,902,940 raw scrapes
```

- Collected from the public DHMİ live flight boards (54 airports, 2-hour cadence, Apr–Jun 2026); weather by [Open-Meteo](https://open-meteo.com/) (CC-BY 4.0)
- `schema.sql` contains the full DDL; `SHA256SUMS` verifies integrity (`shasum -a 256 -c SHA256SUMS`)
- See [`data/archive/README.md`](data/archive/README.md) for column-level details

## ML pipeline

1. **Feature engineering** (`src/adp/features/engineering.py`) — temporal features (hour, day-of-week, season, night-flight), route features (origin/destination, route key, domestic/international), and 7 weather features per side with WMO weather-category mapping
2. **Training** (`src/adp/models/train.py`) — chronological 70/15/15 split, per-algorithm Optuna studies, full sklearn `Pipeline` logged to MLflow so the API gets calibrated `predict_proba`
3. **Promotion** — metric-gated: a new model reaches Production only if it beats the incumbent on the held-out test fold
4. **Monitoring** (`src/adp/monitoring/`) — PSI drift detection over live feature distributions, ground-truth backfill, live-accuracy tracking, and a cooldown-gated retrain trigger that fires the training DAG via the Airflow REST API

## Project layout

```
├── src/adp/            # installable package
│   ├── api/            #   FastAPI service + routers
│   ├── data/           #   DHMİ scraper + Open-Meteo client
│   ├── db/             #   SQLAlchemy ORM + connector
│   ├── features/       #   parsers, medallion ETL pipeline, feature engineering
│   ├── models/         #   data loading, preprocessing, training, evaluation
│   ├── monitoring/     #   drift detection, performance tracking, retrain trigger
│   ├── ui/             #   Flask app + templates
│   └── utils/          #   config, logging
├── dags/               # Airflow DAGs (ingestion / training / demo)
├── docker/             # one build context per service
├── notebooks/          # 10-step PoC lab on public US flight data
├── data/
│   ├── archive/        # ⭐ frozen final dataset (CSV + schema)
│   └── metadata/       # airport registry, scrape scope, feature catalog
├── tests/              # 128 unit + integration tests
├── configs/            # runtime configuration
└── Makefile            # every dev command
```

## License

[MIT](LICENSE) © 2026 Salih Özdemir

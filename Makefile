# =============================================================================
# Aviation Delay Predictor — Development Makefile
# =============================================================================
# All dev commands live here. Run `make help` to see available targets.
# =============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help
COMPOSE := docker compose

# Load .env so Make targets can reference $(POSTGRES_USER) etc. inline.
# Deliberately NOT exporting to sub-shells: docker compose reads .env itself.
ifneq (,$(wildcard .env))
  include .env
endif

.PHONY: help up up-infra down build logs ps airflow-init scrape etl train \
        notebook test lint format install lock \
        shell-postgres shell-airflow shell-minio

help:           ## Show this help
	@awk 'BEGIN{FS=":.*?## "}; /^[a-zA-Z_-]+:.*?## / {printf "  \033[1m%-18s\033[0m %s\n", $$1, $$2}' $(firstword $(MAKEFILE_LIST))

# -----------------------------------------------------------------------------
# Stack lifecycle
# -----------------------------------------------------------------------------
up:             ## Start full stack (no scraper)
	$(COMPOSE) up -d

up-infra:       ## Start infra only (DB + MinIO + MLflow + Airflow)
	$(COMPOSE) up -d postgres minio minio-init mlflow airflow-apiserver airflow-scheduler airflow-dag-processor airflow-triggerer

down:           ## Stop all services
	$(COMPOSE) down

build:          ## Rebuild all custom images (includes scraper profile)
	$(COMPOSE) --profile scraper build

logs:           ## Stream logs for service s (usage: make logs s=api)
	$(COMPOSE) logs -f $(s)

ps:             ## Show service status
	$(COMPOSE) ps

# -----------------------------------------------------------------------------
# Airflow init + manual pipeline triggers
# -----------------------------------------------------------------------------
airflow-init:   ## Re-run Airflow init service + register aviation_postgres connection
	$(COMPOSE) up airflow-init
	$(COMPOSE) run --rm airflow-apiserver airflow connections add aviation_postgres \
	    --conn-uri "postgresql+psycopg2://$(POSTGRES_USER):$(POSTGRES_PASSWORD)@postgres:5432/$(POSTGRES_DB)" || true

scrape:         ## Manual scrape, e.g. make scrape d=2026-04-01
	$(COMPOSE) --profile scraper run --rm scraper python scripts/run_scraping.py --date=$(d)

etl:            ## Manual ETL run
	$(COMPOSE) run --rm airflow-apiserver python /opt/airflow/scripts/run_etl.py

train:          ## Manual training run
	$(COMPOSE) run --rm airflow-apiserver python /opt/airflow/scripts/run_training.py

# -----------------------------------------------------------------------------
# Code quality + dependency management
# -----------------------------------------------------------------------------
notebook:       ## Launch JupyterLab on notebooks/ (PoC laboratory)
	uv run jupyter lab --notebook-dir=notebooks/ --no-browser --ip=0.0.0.0

test:           ## Run tests with coverage
	uv run pytest

lint:           ## Ruff lint
	uv run ruff check .

format:         ## Ruff format
	uv run ruff format .

install:        ## Install all deps (uv sync --all-extras)
	uv sync --all-extras

lock:           ## Regenerate uv.lock
	uv lock

# -----------------------------------------------------------------------------
# Interactive shells
# -----------------------------------------------------------------------------
shell-postgres: ## psql shell
	$(COMPOSE) exec postgres psql -U $(POSTGRES_USER) -d $(POSTGRES_DB)

shell-airflow:  ## bash inside airflow-apiserver
	$(COMPOSE) exec airflow-apiserver bash

shell-minio:    ## sh inside minio container
	$(COMPOSE) exec minio sh

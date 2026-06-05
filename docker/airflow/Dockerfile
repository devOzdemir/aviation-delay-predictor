# =============================================================================
# Apache Airflow 3.2.0 + Python 3.12 — extended with adp package and
# Postgres + FAB providers. uv binary is copied in from the astral image so
# The "no pip install in any Dockerfile" rule is honoured.
#
# Install runs as root because /usr/python/lib/python3.12/site-packages is
# root-owned in the apache/airflow base image. Runtime switches back to the
# airflow user (UID 50000) as expected by the base entrypoint.
# =============================================================================

FROM apache/airflow:3.2.0-python3.12

USER root

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:python3.12-bookworm-slim /usr/local/bin/uv /usr/local/bin/uv
COPY --from=ghcr.io/astral-sh/uv:python3.12-bookworm-slim /usr/local/bin/uvx /usr/local/bin/uvx

WORKDIR /opt/airflow

COPY --chown=airflow:root pyproject.toml uv.lock README.md ./
COPY --chown=airflow:root src/ ./src/
COPY --chown=airflow:root docker/airflow/requirements.txt ./requirements-airflow.txt

# bronze_scrape uses Playwright-based DHMI scraper, so the Airflow image needs
# Chromium. Install as root (--with-deps needs apt); store browsers in a
# system-wide path so both airflow and root can use them without re-downloading.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

RUN uv pip install --system -e ".[ml,scraper]" \
    && uv pip install --system -r requirements-airflow.txt \
    && playwright install-deps chromium \
    && playwright install chromium \
    && chown -R airflow:root /opt/airflow /opt/playwright

USER airflow

# ENTRYPOINT + CMD inherited from apache/airflow base image

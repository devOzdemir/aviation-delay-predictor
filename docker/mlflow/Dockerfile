# =============================================================================
# MLflow tracking server — rebuilt on the uv base image to honour the
# "no pip install in any Dockerfile" rule.
# =============================================================================

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN uv pip install --system \
    "mlflow==2.22.4" \
    "psycopg2-binary==2.9.11" \
    "boto3>=1.35,<2.0"

EXPOSE 5000

# docker-compose overrides CMD with env-interpolated --backend-store-uri etc.
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000"]

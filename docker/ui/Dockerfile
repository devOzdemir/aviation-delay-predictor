# =============================================================================
# Flask web UI — uv base + [ui] extra.
# =============================================================================

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/

RUN uv sync --extra ui --frozen

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    FLASK_APP=adp.ui.app:app

EXPOSE 5001

CMD ["flask", "run", "--host", "0.0.0.0", "--port", "5001"]

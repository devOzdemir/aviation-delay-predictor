# =============================================================================
# Playwright-based DHMI scraper + Open-Meteo weather client — uv base +
# [scraper] extra + Chromium browser.
# =============================================================================

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY scripts/ ./scripts/

RUN uv sync --extra scraper --frozen

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

# install-deps installs every OS library Chromium needs (must run as root).
RUN playwright install-deps chromium \
    && playwright install chromium

CMD ["python", "scripts/run_scraping.py"]

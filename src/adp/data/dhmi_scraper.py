"""DHMI scraper — Playwright-sniffed ktoken + direct HTTP for every (airport,
direction, route_type) combination.

Discovery scripts: ``scripts/probe_dhmi_ktoken.py``.

Flow:
    1. Launch headless Chromium; navigate to ``TumUcuslar.aspx``.
    2. Intercept the first XHR to ``flightwebsvc.dhmi.gov.tr/api/*`` and read
       the ``ktoken`` header (anti-bot session token set by the main page JS).
    3. Re-use ``context.request`` (cookies + the sniffed ktoken) to GET
       ``/Flights/{airport_id}/{DA|DD}/{D|I}`` for the 10 target airports.
    4. Convert each JSON row to a Bronze dict.

40 combos in ~2s of HTTP + ~5s browser boot.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Browser,
    BrowserContext,
    Request,
    async_playwright,
)
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API_BASE = "https://flightwebsvc.dhmi.gov.tr/api"
ORIGIN = "https://www.dhmi.gov.tr"
REFERER = "https://www.dhmi.gov.tr/"

DIRECTION_MAP = {"DA": "arrival", "DD": "departure"}
ROUTE_MAP = {"D": "domestic", "I": "international"}


@dataclass(frozen=True, slots=True)
class Combo:
    """One of the 40 (airport × direction × route_type) tuples we scrape."""

    iata: str
    dhmi_id: int
    direction_code: str  # "DA" or "DD"
    route_code: str  # "D" or "I"

    @property
    def direction(self) -> str:
        return DIRECTION_MAP[self.direction_code]

    @property
    def route_type(self) -> str:
        return ROUTE_MAP[self.route_code]

    @property
    def api_path(self) -> str:
        return f"/Flights/{self.dhmi_id}/{self.direction_code}/{self.route_code}"


def build_combos(airports: list[dict[str, Any]]) -> list[Combo]:
    return [
        Combo(ap["iata"], ap["dhmi_id"], dcode, rcode)
        for ap in airports
        for dcode in ("DA", "DD")
        for rcode in ("D", "I")
    ]


def parse_flight_record(
    raw: dict[str, Any],
    combo: Combo,
    scraped_at: datetime,
) -> dict[str, Any] | None:
    """Map one DHMI API flight dict to a Bronze insert row.

    Returns ``None`` when the record has no flight number.
    """

    def clean(value: Any) -> str | None:
        if value is None:
            return None
        s = str(value).strip()
        return s or None

    flight_number = clean(raw.get("Number"))
    if not flight_number:
        return None

    return {
        "scraped_at": scraped_at,
        "scrape_airport_iata": combo.iata,
        "direction": combo.direction,
        "route_type": combo.route_type,
        "flight_number": flight_number,
        "flight_date_raw": clean(raw.get("Date")),
        "status_raw": clean(raw.get("Status")),
        "airline_name": clean(raw.get("Airline")),
        "location_display": clean(raw.get("SrcDst")),
        "scheduled_time_str": clean(raw.get("Planned")),
        "estimated_time_str": clean(raw.get("Estimated")),
        "baggage_belt": clean(raw.get("Gate")),
    }


class DHMIScraper:
    def __init__(
        self,
        airports: list[dict[str, Any]],
        request_timeout_ms: int = 15000,
    ) -> None:
        self.airports = airports
        self.combos = build_combos(airports)
        self.request_timeout_ms = request_timeout_ms

    async def scrape_all(self) -> list[dict[str, Any]]:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                context, ktoken = await self._open_session(browser)
                logger.info("captured ktoken (%d chars)", len(ktoken))
                rows = await self._scrape_combos(context, ktoken)
            finally:
                await browser.close()
        logger.info("scrape complete: %d rows from %d combos", len(rows), len(self.combos))
        return rows

    async def _open_session(self, browser: Browser) -> tuple[BrowserContext, str]:
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/129.0.0.0 Safari/537.36"
            )
        )
        page = await context.new_page()
        captured: dict[str, str] = {}

        async def on_request(req: Request) -> None:
            if "flightwebsvc.dhmi" in req.url and "ktoken" not in captured:
                hdrs = await req.all_headers()
                if tok := hdrs.get("ktoken"):
                    captured["ktoken"] = tok

        page.on("request", lambda r: asyncio.create_task(on_request(r)))
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)
        await page.close()

        if "ktoken" not in captured:
            raise RuntimeError("DHMI did not emit ktoken during page load — site layout changed?")
        return context, captured["ktoken"]

    async def _scrape_combos(self, context: BrowserContext, ktoken: str) -> list[dict[str, Any]]:
        headers = {
            "accept": "application/json, text/javascript, */*; q=0.01",
            "ktoken": ktoken,
            "origin": ORIGIN,
            "referer": REFERER,
        }
        rows: list[dict[str, Any]] = []
        for combo in self.combos:
            scraped_at = datetime.now(UTC)
            try:
                raw_rows = await self._fetch_combo(context, combo, headers)
            except Exception as exc:
                logger.warning("combo %s failed: %s — skipping", combo.api_path, exc)
                continue
            parsed = 0
            for raw in raw_rows:
                if row := parse_flight_record(raw, combo, scraped_at):
                    rows.append(row)
                    parsed += 1
            logger.info(
                "  %-20s %3d parsed / %3d raw",
                combo.api_path,
                parsed,
                len(raw_rows),
            )
        return rows

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, max=10),
        reraise=True,
    )
    async def _fetch_combo(
        self,
        context: BrowserContext,
        combo: Combo,
        headers: dict[str, str],
    ) -> list[dict[str, Any]]:
        resp = await context.request.get(
            f"{API_BASE}{combo.api_path}",
            headers=headers,
            timeout=self.request_timeout_ms,
        )
        if resp.status != 200:
            raise RuntimeError(f"non-200 {resp.status} from {combo.api_path}")
        body = await resp.text()
        return json.loads(body)


async def run_scrape(
    airports_path: str | Path = "data/metadata/scrape_scope.json",
) -> list[dict[str, Any]]:
    """Scrape every airport in ``airports_path``.

    Default scope is ``scrape_scope.json`` (all 54 DHMI airports). Our 10
    target hubs keep their real IATA codes; non-target airports are tagged
    ``D{dhmi_id}`` in the Bronze ``scrape_airport_iata`` column. Silver/Gold
    still filter to real-IATA flights.
    """
    airports = json.loads(Path(airports_path).read_text(encoding="utf-8"))
    scraper = DHMIScraper(airports)
    return await scraper.scrape_all()

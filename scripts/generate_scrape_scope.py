"""Generate ``data/metadata/scrape_scope.json`` — the 54 DHMI airports the
Bronze scraper iterates over.

For each airport:
    - if its DHMI id matches one of our 10 target hubs, ``iata`` = real IATA code
    - otherwise ``iata`` = ``D{dhmi_id}`` (e.g. ``D13`` for Adıyaman)

Bronze's ``scrape_airport_iata`` stays NOT NULL and queryable. Silver/Gold
still target the 10 real IATA codes.

Run inside the scraper container so Playwright + ktoken are available:

    docker compose --profile scraper run --rm scraper \\
        python scripts/generate_scrape_scope.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from playwright.async_api import Request, async_playwright

PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API_BASE = "https://flightwebsvc.dhmi.gov.tr/api"
ORIGIN = "https://www.dhmi.gov.tr"
REFERER = "https://www.dhmi.gov.tr/"

# DHMI id → IATA for our 10 hubs (authoritative: data/metadata/airports.json)
TARGET_IATAS: dict[int, str] = {
    57: "IST",
    999: "SAW",
    2: "ESB",
    3: "ADB",
    4: "AYT",
    8: "TZX",
    12: "GZT",
    27: "ASR",
    6: "BJV",
    5: "DLM",
}

OUT_PATH = Path("data/metadata/scrape_scope.json")


async def fetch_airport_catalog() -> list[dict]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        captured: dict[str, str] = {}

        async def grab(req: Request) -> None:
            if "flightwebsvc.dhmi" in req.url and "ktoken" not in captured:
                hdrs = await req.all_headers()
                if tok := hdrs.get("ktoken"):
                    captured["ktoken"] = tok

        page.on("request", lambda r: asyncio.create_task(grab(r)))
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)

        if "ktoken" not in captured:
            await browser.close()
            raise RuntimeError("ktoken not captured")

        headers = {
            "accept": "application/json, text/javascript, */*; q=0.01",
            "ktoken": captured["ktoken"],
            "origin": ORIGIN,
            "referer": REFERER,
        }
        resp = await context.request.get(f"{API_BASE}/Airports", headers=headers)
        body = await resp.text()
        await browser.close()
        return json.loads(body)


def build_scope(catalog: list[dict]) -> list[dict]:
    scope: list[dict] = []
    for ap in catalog:
        dhmi_id = ap["Id"]
        iata = TARGET_IATAS.get(dhmi_id, f"D{dhmi_id}")
        scope.append(
            {
                "iata": iata,
                "dhmi_id": dhmi_id,
                "name": ap["Name"],
                "is_target": dhmi_id in TARGET_IATAS,
            }
        )
    scope.sort(key=lambda s: (not s["is_target"], s["dhmi_id"]))
    return scope


async def main() -> None:
    catalog = await fetch_airport_catalog()
    print(f"fetched {len(catalog)} airports from DHMI")
    scope = build_scope(catalog)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(scope, ensure_ascii=False, indent=2), encoding="utf-8")
    targets = sum(1 for s in scope if s["is_target"])
    print(f"wrote {len(scope)} airports ({targets} targets) → {OUT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

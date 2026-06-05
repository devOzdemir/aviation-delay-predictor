"""Try context.request.get() with explicit Origin/Referer headers.
If this works, production scraper is one httpx-style call per combo —
no DOM interaction at all.
"""

from __future__ import annotations

import asyncio
import json

from playwright.async_api import async_playwright

PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API = "https://flightwebsvc.dhmi.gov.tr/api"
ORIGIN = "https://www.dhmi.gov.tr"


async def run() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        print("[req] loading main page for cookie jar")
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)

        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": ORIGIN,
            "Referer": PAGE_URL,
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
            ),
        }

        for combo in (
            ("Airports", ""),
            ("Flights/2/DA/D", "Ankara arrivals domestic"),
            ("Flights/57/DD/D", "IST departures domestic"),
            ("Flights/57/DD/I", "IST departures international"),
            ("Flights/999/DA/I", "SAW arrivals international"),
        ):
            url = f"{API}/{combo[0]}"
            resp = await context.request.get(url, headers=headers)
            ct = resp.headers.get("content-type", "")
            body = await resp.text()
            try:
                data = json.loads(body)
                n = len(data) if isinstance(data, list) else 1
                print(f"  {combo[0]:<30} {resp.status} {ct[:30]:<30}  rows={n}  {combo[1]}")
            except json.JSONDecodeError:
                print(f"  {combo[0]:<30} {resp.status} {ct[:30]:<30}  NOT JSON: {body[:80]!r}")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(run())

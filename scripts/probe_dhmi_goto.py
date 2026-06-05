"""Can we just `page.goto()` an API URL after loading the main page?
If yes, production scraper becomes trivial (no response interception).
"""

from __future__ import annotations

import asyncio
import json

from playwright.async_api import async_playwright

PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API = "https://flightwebsvc.dhmi.gov.tr/api"


async def run() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        print("[goto] loading main page for session cookies")
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)

        for combo in (
            ("2", "DA", "D"),
            ("57", "DD", "D"),
            ("999", "DD", "I"),
        ):
            url = f"{API}/Flights/{combo[0]}/{combo[1]}/{combo[2]}"
            print(f"[goto] {url}")
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            status = resp.status if resp else "?"
            # page.content() wraps the JSON in <html><body><pre>...</pre></body></html>
            # extract text content
            txt = await page.evaluate("() => document.body.innerText")
            try:
                data = json.loads(txt)
                print(f"   status={status} JSON OK, {len(data)} rows")
                if data:
                    print(f"   first: {json.dumps(data[0], ensure_ascii=False)[:200]}")
            except json.JSONDecodeError:
                print(f"   status={status} NOT JSON, first 200: {txt[:200]!r}")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(run())

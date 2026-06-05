"""Record the exact headers Chromium sends on the API XHR so we can mirror
them with a plain HTTP client.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from playwright.async_api import Request, async_playwright

OUT = Path("/app/data/external/dhmi_discovery")
PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    api_requests: list[dict] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        async def record(req: Request) -> None:
            if "flightwebsvc.dhmi" in req.url:
                api_requests.append(
                    {
                        "url": req.url,
                        "method": req.method,
                        "headers": await req.all_headers(),
                    }
                )

        page.on("request", lambda r: asyncio.create_task(record(r)))

        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)
        # Trigger an extra fetch by changing the airport
        try:
            await page.locator("#airport-select").select_option(index=2)
            await page.wait_for_timeout(2500)
        except Exception:
            pass
        await browser.close()

    print(f"[hdr] captured {len(api_requests)} API requests")
    for r in api_requests[:2]:
        print(f"\n--- {r['method']} {r['url']} ---")
        for k, v in sorted(r["headers"].items()):
            print(f"  {k}: {v}")

    (OUT / "api_headers_full.json").write_text(
        json.dumps(api_requests, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    asyncio.run(run())

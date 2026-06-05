"""Can we (a) sniff ktoken from the first API request and (b) re-use it for
subsequent calls via context.request.get()? If yes, the production scraper
only interacts with the browser once (to obtain ktoken + cookies), then
fires plain HTTP for all 40 combos.
"""

from __future__ import annotations

import asyncio
import json

from playwright.async_api import Request, async_playwright

PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API = "https://flightwebsvc.dhmi.gov.tr/api"
ORIGIN = "https://www.dhmi.gov.tr"


async def run() -> None:
    ktoken: str | None = None

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        async def catch_token(req: Request) -> None:
            nonlocal ktoken
            if "flightwebsvc.dhmi" in req.url and ktoken is None:
                hdrs = await req.all_headers()
                ktoken = hdrs.get("ktoken")
                if ktoken:
                    print(f"[tok] captured ktoken: {ktoken[:30]}...")

        page.on("request", lambda r: asyncio.create_task(catch_token(r)))

        print("[tok] loading main page")
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)

        if not ktoken:
            print("[tok] ERROR: no ktoken captured from page's own calls")
            await browser.close()
            return

        headers = {
            "accept": "application/json, text/javascript, */*; q=0.01",
            "ktoken": ktoken,
            "origin": ORIGIN,
            "referer": "https://www.dhmi.gov.tr/",
        }

        combos = [
            ("Airports", ""),
            ("Flights/2/DA/D", "ESB arrivals domestic"),
            ("Flights/57/DD/I", "IST departures international"),
            ("Flights/999/DA/D", "SAW arrivals domestic"),
            ("Flights/4/DD/D", "AYT departures domestic"),
        ]
        for path, label in combos:
            url = f"{API}/{path}"
            resp = await context.request.get(url, headers=headers)
            body = await resp.text()
            try:
                data = json.loads(body)
                n = len(data) if isinstance(data, list) else 1
                print(f"  {path:<28} {resp.status}  rows={n:>4}   {label}")
            except json.JSONDecodeError:
                print(f"  {path:<28} {resp.status}  NOT JSON ({body[:60]!r})")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(run())

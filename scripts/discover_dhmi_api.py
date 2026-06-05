"""DHMI API body interception.

DHMI's backend API at flightwebsvc.dhmi.gov.tr is CORS-protected from
page.evaluate and 302-redirects when hit without a session. The reliable
approach is to intercept response bodies as the page itself calls the API —
the browser is the only actor with credentials to read these responses.

Outputs → /app/data/external/dhmi_discovery/
    - api_airports.json        body of /api/Airports
    - api_flights_<id>_<dir>_<route>.json  body of /api/Flights/... for each airport+tab combo we trigger
    - api_bodies_summary.txt   what we captured and its status
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from playwright.async_api import Response, async_playwright

OUT = Path("/app/data/external/dhmi_discovery")
PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API_RE = re.compile(r"flightwebsvc\.dhmi\.gov\.tr/api/(Airports|Flights/[\w/]+)")


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    captured: dict[str, dict] = {}  # key = URL path after /api/

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
            )
        )
        page = await context.new_page()

        async def on_response(resp: Response) -> None:
            m = API_RE.search(resp.url)
            if not m:
                return
            key = m.group(1)
            if key in captured:
                return
            try:
                body = await resp.text()
            except Exception as exc:
                captured[key] = {"status": resp.status, "error": str(exc)}
                return
            captured[key] = {
                "status": resp.status,
                "ct": resp.headers.get("content-type", ""),
                "len": len(body),
                "body": body,
            }
            print(f"  captured {key} ({resp.status}, {len(body)} bytes)")

        page.on("response", lambda r: asyncio.create_task(on_response(r)))

        print(f"[api] navigating to {PAGE_URL}")
        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(3000)

        # Change airport dropdown to cycle through options — each change
        # should trigger a fresh /Flights/.../ call
        print("[api] cycling airport dropdown")
        try:
            select = page.locator("#airport-select")
            opt_count = await select.locator("option").count()
            print(f"  {opt_count} airport options")
            for idx in range(1, min(opt_count, 4)):
                await select.select_option(index=idx)
                await page.wait_for_timeout(2500)
        except Exception as exc:
            print(f"  dropdown interaction failed: {exc}")

        # Click through direction + route tabs
        print("[api] clicking tabs")
        for label in ("Gidiş", "Dış Hat", "Geliş", "İç Hat"):
            try:
                loc = page.get_by_text(label, exact=True).first
                if await loc.count():
                    await loc.click()
                    await page.wait_for_timeout(2500)
                    print(f"  clicked {label}")
            except Exception as exc:
                print(f"  {label}: {exc}")

        await browser.close()

    # Write out all captures
    summary_lines: list[str] = []
    for key, info in captured.items():
        filename = key.replace("/", "_") + ".json"
        if "body" in info:
            try:
                parsed = json.loads(info["body"])
                (OUT / filename).write_text(
                    json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                n = len(parsed) if isinstance(parsed, list) else "?"
                summary_lines.append(
                    f"{key:40s} status={info['status']} bytes={info['len']:>7}  rows={n}"
                )
            except json.JSONDecodeError:
                (OUT / (filename + ".txt")).write_text(info["body"][:2000], encoding="utf-8")
                summary_lines.append(f"{key:40s} status={info['status']} NOT JSON ({info['ct']})")
        else:
            summary_lines.append(f"{key:40s} {info}")

    (OUT / "api_bodies_summary.txt").write_text("\n".join(summary_lines), encoding="utf-8")
    print("\n".join(summary_lines))
    print(f"\n[api] {len(captured)} endpoints captured → {OUT}")


if __name__ == "__main__":
    asyncio.run(run())

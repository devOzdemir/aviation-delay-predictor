"""Probe /api/Flights path params by navigating + clicking tabs via JS to bypass
the slide-over overlay that blocks Playwright clicks. We want to learn what
values the second (direction) and third (route type) segments take.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from playwright.async_api import Response, async_playwright

OUT = Path("/app/data/external/dhmi_discovery")
PAGE_URL = "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx"
API_RE = re.compile(r"/api/Flights/(\d+)/(\w+)/(\w+)")


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    seen: set[tuple[str, str, str]] = set()
    lines: list[str] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        def on_response(resp: Response) -> None:
            m = API_RE.search(resp.url)
            if m:
                key = m.groups()
                if key not in seen:
                    seen.add(key)
                    lines.append(f"id={key[0]} p2={key[1]} p3={key[2]} status={resp.status}")
                    print(lines[-1])

        page.on("response", on_response)

        await page.goto(PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)

        # Dismiss any overlays by pressing Escape a few times
        for _ in range(3):
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)

        # Click the tab links using JavaScript (bypasses overlay pointer-events issue)
        print("[probe] clicking tabs via .click() in JS")
        for label in ("Gidiş", "Geliş", "Dış Hat", "İç Hat", "Gidiş", "Dış Hat", "Geliş", "İç Hat"):
            await page.evaluate(
                """
                (txt) => {
                    const el = [...document.querySelectorAll('a')].find(a => a.textContent.trim() === txt);
                    if (el) el.click();
                }
                """,
                label,
            )
            await page.wait_for_timeout(2000)

        # Cycle dropdown — each change + current tab state triggers an API call
        print("[probe] cycling dropdown")
        for idx in range(0, 15):
            try:
                await page.locator("#airport-select").select_option(index=idx)
                await page.wait_for_timeout(1500)
            except Exception:
                pass

        await browser.close()

    (OUT / "param_probe.txt").write_text("\n".join(lines), encoding="utf-8")
    # Summarise unique values for p2 (direction) and p3 (route type)
    p2s = sorted({k[1] for k in seen})
    p3s = sorted({k[2] for k in seen})
    print(f"\n[probe] unique p2 (direction): {p2s}")
    print(f"[probe] unique p3 (route): {p3s}")


if __name__ == "__main__":
    asyncio.run(run())

"""DHMI page discovery — run inside the scraper container.

Goals:
1. Capture every network request during initial load (find backend JSON API if any).
2. Identify CSS selectors for: airport dropdown, arrival/departure tabs,
   domestic/international tabs, flight table rows.
3. Take screenshots so a human can sanity-check what the bot sees.

Outputs → /app/data/external/dhmi_discovery/
    - network_log.jsonl    every request/response (URL, method, status, content-type)
    - dom_initial.html     fully-rendered outerHTML after load
    - dom_after_click.html outerHTML after clicking first airport option
    - screenshot_initial.png
    - screenshot_after_click.png
    - selectors.json       best-guess selectors based on role/text heuristics

Run:
    docker compose --profile scraper run --rm scraper \\
        python scripts/discover_dhmi.py
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from playwright.async_api import Page, Request, Response, async_playwright

DHMI_URL = os.environ.get("DHMI_BASE_URL", "https://www.dhmi.gov.tr/Sayfalar/TumUcuslar.aspx")
OUT = Path("/app/data/external/dhmi_discovery")


async def capture_network(page: Page, log_path: Path) -> list[dict]:
    events: list[dict] = []

    def on_request(req: Request) -> None:
        events.append(
            {
                "kind": "request",
                "method": req.method,
                "url": req.url,
                "resource_type": req.resource_type,
            }
        )

    def on_response(resp: Response) -> None:
        events.append(
            {
                "kind": "response",
                "method": resp.request.method,
                "url": resp.url,
                "status": resp.status,
                "content_type": resp.headers.get("content-type", ""),
            }
        )

    page.on("request", on_request)
    page.on("response", on_response)

    with log_path.open("w") as fh:
        for e in events:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")

    return events


async def snapshot_structure(page: Page) -> dict:
    """Probe likely selectors using role/text heuristics."""
    return await page.evaluate(
        """
        () => {
            const byText = (tag, patt) =>
                [...document.querySelectorAll(tag)]
                    .filter(e => patt.test(e.textContent.trim()))
                    .map(e => ({
                        tag: e.tagName.toLowerCase(),
                        id: e.id, class: e.className,
                        text: e.textContent.trim().slice(0, 60)
                    }));
            return {
                selects: [...document.querySelectorAll('select')].map(s => ({
                    id: s.id, class: s.className, name: s.name,
                    options: s.options.length
                })),
                inputs: [...document.querySelectorAll('input[type="search"],input[role="combobox"],input[aria-controls]')]
                    .map(i => ({id: i.id, class: i.className, placeholder: i.placeholder})),
                gelis_gidis: byText('*', /^(Geli[şs]|Gidi[şs])$/i),
                ic_dis: byText('*', /^(İ?ç ?Hat|Dı?ş ?Hat)$/i),
                tables: [...document.querySelectorAll('table')].map(t => ({
                    id: t.id, class: t.className,
                    rows: t.rows.length,
                    first_head: t.rows[0] ? t.rows[0].innerText.slice(0,200) : null
                })),
                divs_with_table_like: [...document.querySelectorAll('[role="grid"],[role="table"]')]
                    .map(d => ({id: d.id, class: d.className, role: d.getAttribute('role')})),
                title: document.title,
            };
        }
        """
    )


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    log_path = OUT / "network_log.jsonl"
    network: list[dict] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/129.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
        )
        page = await context.new_page()

        page.on(
            "request",
            lambda r: network.append(
                {"kind": "request", "method": r.method, "url": r.url, "type": r.resource_type}
            ),
        )
        page.on(
            "response",
            lambda r: network.append(
                {
                    "kind": "response",
                    "method": r.request.method,
                    "url": r.url,
                    "status": r.status,
                    "ct": r.headers.get("content-type", ""),
                }
            ),
        )

        print(f"[discover] navigating to {DHMI_URL}")
        await page.goto(DHMI_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(3000)

        (OUT / "dom_initial.html").write_text(await page.content(), encoding="utf-8")
        await page.screenshot(path=str(OUT / "screenshot_initial.png"), full_page=True)

        print("[discover] probing structure")
        structure = await snapshot_structure(page)
        (OUT / "selectors.json").write_text(
            json.dumps(structure, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        print("[discover] trying to interact with first dropdown option")
        try:
            select = page.locator("select").first
            if await select.count():
                options = await select.locator("option").all_text_contents()
                if len(options) > 1:
                    await select.select_option(index=1)
                    await page.wait_for_timeout(3000)
            else:
                # Might be a custom combobox — try text search
                for tab in ("Gidiş", "İç Hat"):
                    loc = page.get_by_text(tab, exact=True).first
                    if await loc.count():
                        await loc.click()
                        await page.wait_for_timeout(1500)
        except Exception as exc:
            print(f"[discover] interaction attempt failed: {exc}")

        (OUT / "dom_after_click.html").write_text(await page.content(), encoding="utf-8")
        await page.screenshot(path=str(OUT / "screenshot_after_click.png"), full_page=True)

        with log_path.open("w", encoding="utf-8") as fh:
            for entry in network:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        api_hits = [
            e
            for e in network
            if e["kind"] == "response"
            and "application/json" in e.get("ct", "")
            and "dhmi" in e["url"].lower()
        ]
        print(f"[discover] {len(network)} network events, {len(api_hits)} dhmi JSON responses")
        for hit in api_hits[:10]:
            print(f"  JSON: {hit['status']} {hit['method']} {hit['url']}")

        await browser.close()

    print(f"[discover] artefacts written to {OUT}")


if __name__ == "__main__":
    asyncio.run(run())

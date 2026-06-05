"""Scrape every combo, skip DB, report max length per Bronze field.

Run inside the scraper container:
    docker compose --profile scraper run --rm scraper \\
        python scripts/debug_field_lengths.py
"""

from __future__ import annotations

import asyncio
from collections import defaultdict

from adp.data.dhmi_scraper import run_scrape


async def main() -> None:
    rows = await run_scrape()
    max_len: dict[str, int] = defaultdict(int)
    max_val: dict[str, str] = {}
    for row in rows:
        for k, v in row.items():
            if v is None:
                continue
            s = str(v)
            if len(s) > max_len[k]:
                max_len[k] = len(s)
                max_val[k] = s
    print(f"\nscraped {len(rows)} rows. max lengths:")
    for k in sorted(max_len, key=lambda x: -max_len[x]):
        print(f"  {k:<22} {max_len[k]:>4}  {max_val.get(k, '')[:60]!r}")


if __name__ == "__main__":
    asyncio.run(main())

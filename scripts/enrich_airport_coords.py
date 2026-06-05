"""Enrich airport coordinates for every entry in ``scrape_scope.json``.

The 10 hubs already have coordinates in ``data/metadata/airports.json``; the
remaining DHMİ airports (``D{dhmi_id}`` synthetic codes) are missing lat/lon,
which means the Flask UI's "Open-Meteo'dan Çek" shortcut can't auto-fill
weather for them.

This script produces ``data/metadata/airport_coords.json`` — a flat dict keyed
by the scrape_scope IATA (``IST``, ``D10``, …) with ``latitude``, ``longitude``,
``timezone``, and a ``source`` trace for manual QA:

    - ``airports.json`` → copied from the authoritative hub metadata
    - ``open-meteo-geocoding:<resolved-name>`` → looked up via Open-Meteo's
      free geocoding API (https://geocoding-api.open-meteo.com/v1/search)

The file is committed alongside ``scrape_scope.json`` but is generated, not
hand-maintained. Re-run after DHMİ adds a new airport:

    uv run python scripts/enrich_airport_coords.py

The script is idempotent: existing entries in ``airport_coords.json`` are kept
as-is unless ``--refresh`` is passed. Airports that could not be geocoded are
printed under ``UNRESOLVED`` so a human can fill them in manually.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SCOPE_PATH = ROOT / "data" / "metadata" / "scrape_scope.json"
HUBS_PATH = ROOT / "data" / "metadata" / "airports.json"
OUT_PATH = ROOT / "data" / "metadata" / "airport_coords.json"

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
HTTP_TIMEOUT = 10.0
POLITE_SLEEP = 0.25  # seconds between geocoder calls

# Open-Meteo's geocoder indexes populated places, not airports, and occasionally
# returns a completely wrong city (e.g. "Hatay" resolves to an İzmir district,
# not Hatay province in the south). These overrides pin known-correct airport
# coordinates — sourced from Wikipedia airport infoboxes, which are stable
# public reference data. Apply BEFORE geocoding so overrides always win.
#
# For weather purposes, airport-exact coords are overkill (Open-Meteo's grid
# is ~10 km anyway), but a wrong-province match would produce nonsense forecast.
MANUAL_OVERRIDES: dict[str, dict] = {
    "D10": {
        "latitude": 38.7719,
        "longitude": 34.5344,
        "timezone": "Europe/Istanbul",
        "source": "manual:Kapadokya (Nevşehir) — Open-Meteo couldn't resolve",
    },
    "D54": {
        "latitude": 40.9652,
        "longitude": 38.0810,
        "timezone": "Europe/Istanbul",
        "source": "manual:Ordu-Giresun — Open-Meteo couldn't resolve",
    },
    "D998": {
        "latitude": 40.8274,
        "longitude": 40.9943,
        "timezone": "Europe/Istanbul",
        "source": "manual:Rize-Artvin — Open-Meteo couldn't resolve",
    },
    "D24": {
        "latitude": 36.3626,
        "longitude": 36.2822,
        "timezone": "Europe/Istanbul",
        "source": "manual:Hatay — geocoder returned İzmir by mistake",
    },
    "D68": {
        "latitude": 36.9037,
        "longitude": 35.3932,
        "timezone": "Europe/Istanbul",
        "source": "manual:Çukurova (Adana) — geocoder returned Manisa by mistake",
    },
    "D42": {
        "latitude": 36.2991,
        "longitude": 32.3006,
        "timezone": "Europe/Istanbul",
        "source": "manual:Gazipaşa-Alanya — geocoder was returning Antalya city (180 km off)",
    },
}


def name_variations(name: str) -> list[str]:
    """Produce a fallback chain of search terms for Open-Meteo geocoding.

    Open-Meteo indexes populated places, not airports, so stripping the
    ``Havalimanı`` suffix and falling back to the city/region name usually
    produces a hit with ~city-level precision (good enough for weather).
    """
    variations: list[str] = []
    base = name.strip()
    variations.append(base)

    trimmed = base.replace("Havalimanı", "").replace("Havaalanı", "").strip().rstrip("-").strip()
    if trimmed and trimmed != base:
        variations.append(trimmed)

    parts = [p for p in trimmed.split() if p and p not in {"-", "ve"}]
    for part in parts:
        if part not in variations:
            variations.append(part)
    return variations


def geocode(client: httpx.Client, name: str) -> dict | None:
    """Best-effort geocode using Open-Meteo's free search endpoint.

    Prefers results with ``country_code=="TR"``; falls back to the first hit
    if Open-Meteo only returns non-TR matches (rare for Turkish airports).
    Returns the raw Open-Meteo record on success, ``None`` if nothing hit.
    """
    for query in name_variations(name):
        try:
            r = client.get(
                GEOCODE_URL,
                params={"name": query, "count": 5, "language": "tr"},
                timeout=HTTP_TIMEOUT,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            print(f"    ! geocoder error for {query!r}: {exc}", file=sys.stderr)
            continue

        results = r.json().get("results") or []
        tr_hits = [x for x in results if x.get("country_code") == "TR"]
        if tr_hits:
            return tr_hits[0]
        if results:
            # Last-resort fallback — flag in source trace so reviewer spots it
            return {**results[0], "_non_tr_fallback": True}

    return None


def load_existing(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Re-geocode entries already present in airport_coords.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would change without writing airport_coords.json",
    )
    args = parser.parse_args()

    scope = json.loads(SCOPE_PATH.read_text(encoding="utf-8"))
    hubs = {h["iata"]: h for h in json.loads(HUBS_PATH.read_text(encoding="utf-8"))}
    existing = load_existing(OUT_PATH)

    out: dict[str, dict] = {}
    unresolved: list[tuple[str, str]] = []
    geocoded: list[tuple[str, str, dict]] = []
    from_hub = 0
    from_override = 0
    from_cache = 0

    with httpx.Client() as client:
        for entry in scope:
            iata = entry["iata"]
            name = entry["name"]

            if iata in MANUAL_OVERRIDES:
                out[iata] = dict(MANUAL_OVERRIDES[iata])
                from_override += 1
                continue

            hub = hubs.get(iata)
            if hub and "latitude" in hub and "longitude" in hub:
                out[iata] = {
                    "latitude": hub["latitude"],
                    "longitude": hub["longitude"],
                    "timezone": hub.get("timezone", "Europe/Istanbul"),
                    "source": "airports.json",
                }
                from_hub += 1
                continue

            if not args.refresh and iata in existing:
                out[iata] = existing[iata]
                from_cache += 1
                continue

            print(f"  geocoding {iata:<6} · {name}")
            result = geocode(client, name)
            time.sleep(POLITE_SLEEP)

            if result is None:
                unresolved.append((iata, name))
                continue

            trace = result.get("name", "")
            admin1 = result.get("admin1", "")
            if admin1 and admin1 != trace:
                trace = f"{trace} / {admin1}"
            if result.get("_non_tr_fallback"):
                trace = f"{trace} (NON-TR fallback)"

            out[iata] = {
                "latitude": round(result["latitude"], 4),
                "longitude": round(result["longitude"], 4),
                "timezone": result.get("timezone", "Europe/Istanbul"),
                "source": f"open-meteo-geocoding:{trace}",
            }
            geocoded.append((iata, name, out[iata]))
            print(f"    → {out[iata]['latitude']}, {out[iata]['longitude']}  [{trace}]")

    # Print summary report
    print()
    print(f"Total scope       : {len(scope)}")
    print(f"From airports.json: {from_hub}")
    print(f"From manual override: {from_override}")
    print(f"From cache        : {from_cache}")
    print(f"Newly geocoded    : {len(geocoded)}")
    print(f"Unresolved        : {len(unresolved)}")

    if geocoded:
        print()
        print("=== NEWLY GEOCODED — please review for wrong matches ===")
        for iata, name, rec in geocoded:
            flag = "  ⚠" if "NON-TR" in rec["source"] else "   "
            print(
                f"{flag} {iata:<6} · {name:<45} → {rec['latitude']:>8.4f}, {rec['longitude']:>8.4f}  [{rec['source']}]"
            )

    if unresolved:
        print()
        print("=== UNRESOLVED — fill in manually in airport_coords.json ===")
        for iata, name in unresolved:
            print(f"   {iata:<6} · {name}")

    if args.dry_run:
        print("\n(dry-run: airport_coords.json NOT written)")
        return 0

    OUT_PATH.write_text(
        json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"\nWrote {OUT_PATH.relative_to(ROOT)} ({len(out)} entries).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

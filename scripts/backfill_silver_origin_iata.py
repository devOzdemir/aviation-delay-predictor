"""One-shot backfill for Silver rows with NULL ``origin_iata`` / ``destination_iata``.

Re-runs the parser against the most-recent Bronze ``location_display`` for each
NULL silver row, and writes back any IATA codes the (now-extended) parser can
recover. The Silver upsert never overwrites these columns once written
(see ``pipeline.silver_transform_step``), so rows inserted before metadata
caught up will stay NULL forever without this backfill.

Idempotent and one-way: only NULL → IATA. Never overwrites a non-NULL value.

Requires ``AIRPORTS_PATH`` and DB env vars (see
``adp.db.connector``).

Usage::

    python scripts/backfill_silver_origin_iata.py --dry-run
    python scripts/backfill_silver_origin_iata.py --apply

Always run with ``--dry-run`` first; the apply path logs every changed id to
``logs/backfill_origin_iata_<utc-ts>.json`` so individual rows can be reverted.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("adp.backfill_origin_iata")


def compute_backfill_updates(
    null_silver_rows: list[dict[str, Any]],
    airports: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Decide which rows to UPDATE — pure transform, no I/O.

    Each input row must carry ``id``, ``scrape_airport_iata``, ``direction``,
    ``location_display``, ``origin_iata``, ``destination_iata``. For each row
    the parser is re-run; the output dict contains only the columns whose
    current value is NULL **and** the parser recovered a non-NULL value.
    Rows where nothing is recoverable are omitted from the result.
    """
    from adp.features.parsers import resolve_origin_destination

    out: list[dict[str, Any]] = []
    for row in null_silver_rows:
        origin, dest = resolve_origin_destination(
            scrape_iata=row["scrape_airport_iata"],
            direction=row["direction"],
            location_display=row.get("location_display"),
            airports=airports,
        )
        update: dict[str, Any] = {}
        if row.get("origin_iata") is None and origin is not None:
            update["origin_iata"] = origin
        if row.get("destination_iata") is None and dest is not None:
            update["destination_iata"] = dest
        if update:
            update["id"] = row["id"]
            out.append(update)
    return out


def _fetch_null_rows(session: Any) -> list[dict[str, Any]]:
    """Query Silver rows with at least one NULL IATA, joined to most-recent Bronze."""
    from sqlalchemy import text

    sql = text(
        """
        SELECT s.id,
               s.scrape_airport_iata,
               s.direction,
               s.origin_iata,
               s.destination_iata,
               b.location_display
        FROM silver_flights s
        LEFT JOIN LATERAL (
            SELECT location_display
            FROM bronze_flight_scrapes
            WHERE flight_number = s.flight_number
              AND direction = s.direction
              AND scrape_airport_iata = s.scrape_airport_iata
            ORDER BY scraped_at DESC
            LIMIT 1
        ) b ON TRUE
        WHERE s.origin_iata IS NULL OR s.destination_iata IS NULL
        """
    )
    return [dict(r._mapping) for r in session.execute(sql)]


def _apply_updates(session: Any, updates: list[dict[str, Any]]) -> int:
    """UPDATE silver rows, only setting columns the dict carries."""
    from sqlalchemy import bindparam, text

    if not updates:
        return 0

    rows_with_origin = [u for u in updates if "origin_iata" in u]
    rows_with_dest = [u for u in updates if "destination_iata" in u]

    n = 0
    if rows_with_origin:
        stmt = text(
            "UPDATE silver_flights SET origin_iata = :origin_iata, "
            "updated_at = now() WHERE id = :id AND origin_iata IS NULL"
        ).bindparams(bindparam("origin_iata"), bindparam("id"))
        for u in rows_with_origin:
            r = session.execute(stmt, {"id": u["id"], "origin_iata": u["origin_iata"]})
            n += r.rowcount or 0
    if rows_with_dest:
        stmt = text(
            "UPDATE silver_flights SET destination_iata = :destination_iata, "
            "updated_at = now() WHERE id = :id AND destination_iata IS NULL"
        ).bindparams(bindparam("destination_iata"), bindparam("id"))
        for u in rows_with_dest:
            r = session.execute(stmt, {"id": u["id"], "destination_iata": u["destination_iata"]})
            n += r.rowcount or 0
    session.commit()
    return n


def _write_change_log(updates: list[dict[str, Any]]) -> Path:
    """Persist the planned/applied updates to a JSON file under ``logs/``."""
    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = logs_dir / f"backfill_origin_iata_{ts}.json"
    path.write_text(json.dumps(updates, indent=2, default=str), encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill silver_flights origin/destination IATA.")
    parser.add_argument(
        "--airports",
        type=Path,
        default=Path("data/metadata/airports.json"),
        help="Airports metadata file (default: data/metadata/airports.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Plan only, do not write to DB (default).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually UPDATE the DB (overrides --dry-run).",
    )
    args = parser.parse_args()

    apply_changes = args.apply and not args.dry_run if args.apply else False
    if args.apply:
        apply_changes = True

    airports = json.loads(args.airports.read_text(encoding="utf-8"))
    logger.info("loaded %d airports for IATA resolution", len(airports))

    from adp.db.connector import get_session

    with get_session() as session:
        rows = _fetch_null_rows(session)
        logger.info("fetched %d Silver rows with NULL origin/destination_iata", len(rows))

        updates = compute_backfill_updates(rows, airports)
        logger.info(
            "computed %d actionable updates (origin: %d, dest: %d, both: %d)",
            len(updates),
            sum(1 for u in updates if "origin_iata" in u and "destination_iata" not in u),
            sum(1 for u in updates if "destination_iata" in u and "origin_iata" not in u),
            sum(1 for u in updates if "origin_iata" in u and "destination_iata" in u),
        )

        log_path = _write_change_log(updates)
        logger.info("wrote change-log to %s", log_path)

        if not apply_changes:
            logger.info("DRY-RUN: no DB writes performed. Re-run with --apply to commit.")
            return 0

        n = _apply_updates(session, updates)
        logger.info("applied %d row UPDATEs", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())

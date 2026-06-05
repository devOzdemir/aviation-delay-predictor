"""Bronze → Silver → Gold feature pipeline."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from adp.features.engineering import (
    build_route_key,
    compute_is_delayed,
    compute_temporal_features,
    wmo_to_category,
)
from adp.features.parsers import (
    TARGET_IATAS,
    clamp_delay_min,
    normalize_status,
    parse_flight_date,
    parse_local_time_to_utc,
    resolve_origin_destination,
)

logger = logging.getLogger(__name__)


def bronze_to_silver(
    bronze: dict[str, Any],
    airports: list[dict[str, Any]],
    tz: str = "Europe/Istanbul",
) -> dict[str, Any] | None:
    """Transform a Bronze row into the dict shape of a ``silver_flights`` insert.

    Returns ``None`` when the row fails data-quality gates or is excluded by
    the Silver inclusion rule (neither side is a target hub).
    """
    flight_date = parse_flight_date(bronze.get("flight_date_raw"))
    if flight_date is None:
        logger.debug("skip bronze row: bad flight_date_raw %r", bronze.get("flight_date_raw"))
        return None

    origin_iata, destination_iata = resolve_origin_destination(
        scrape_iata=bronze["scrape_airport_iata"],
        direction=bronze["direction"],
        location_display=bronze.get("location_display"),
        airports=airports,
    )

    if (origin_iata not in TARGET_IATAS) and (destination_iata not in TARGET_IATAS):
        return None

    scheduled = parse_local_time_to_utc(bronze.get("scheduled_time_str"), flight_date, tz=tz)
    if scheduled is None:
        logger.debug(
            "skip bronze row: unparseable scheduled_time_str %r",
            bronze.get("scheduled_time_str"),
        )
        return None

    estimated = parse_local_time_to_utc(bronze.get("estimated_time_str"), flight_date, tz=tz)
    if estimated is not None:
        delay_min = clamp_delay_min((estimated - scheduled).total_seconds() / 60)
    else:
        delay_min = None

    status = normalize_status(bronze.get("status_raw"))

    return {
        "flight_number": bronze["flight_number"],
        "flight_date": flight_date,
        "direction": bronze["direction"],
        "scrape_airport_iata": bronze["scrape_airport_iata"],
        "airline_name": bronze.get("airline_name"),
        "origin_iata": origin_iata,
        "destination_iata": destination_iata,
        "status": status,
        "scheduled_departure": scheduled,
        "estimated_departure": estimated,
        "departure_delay_min": delay_min,
        "is_landed": status == "landed",
    }


def silver_transform_step(
    session: Any,
    airports: list[dict[str, Any]],
    window_hours: int = 5,
) -> tuple[int, int]:
    """Read Bronze rows in the last ``window_hours`` and upsert into Silver.

    Returns ``(attempted, upserted)`` counts.

    Windowed re-processing so a crashed run can be
    safely re-played without missing or duplicating state.
    """
    from sqlalchemy import select, text
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from adp.db.schema import BronzeFlightScrape, SilverFlight

    cutoff = datetime.now(UTC).timestamp() - window_hours * 3600
    # ORDER BY scraped_at ascending so the later row for the same flight
    # identity is processed AFTER earlier ones — Silver upsert keeps the
    # most recent status/delay/estimated_departure deterministically.
    # Without this, iteration order depends on Postgres heap/index scan
    # and a late-arriving "scheduled" row could overwrite a "landed" one.
    stmt = (
        select(BronzeFlightScrape)
        .where(text("EXTRACT(EPOCH FROM scraped_at) >= :cutoff").bindparams(cutoff=cutoff))
        .order_by(BronzeFlightScrape.scraped_at.asc())
    )
    bronze_rows = session.execute(stmt).scalars().all()
    logger.info("silver_transform: %d Bronze rows in %dh window", len(bronze_rows), window_hours)

    upserted = 0
    for bronze in bronze_rows:
        silver_dict = bronze_to_silver(
            {
                "scrape_airport_iata": bronze.scrape_airport_iata,
                "direction": bronze.direction,
                "flight_number": bronze.flight_number,
                "flight_date_raw": bronze.flight_date_raw,
                "status_raw": bronze.status_raw,
                "airline_name": bronze.airline_name,
                "location_display": bronze.location_display,
                "scheduled_time_str": bronze.scheduled_time_str,
                "estimated_time_str": bronze.estimated_time_str,
            },
            airports,
        )
        if silver_dict is None:
            continue
        silver_dict["first_seen_at"] = datetime.now(UTC)
        silver_dict["last_scraped_at"] = bronze.scraped_at
        silver_dict["bronze_scrape_count"] = 1
        silver_dict["updated_at"] = datetime.now(UTC)

        stmt = pg_insert(SilverFlight).values(silver_dict)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_silver_flight",
            set_={
                "status": stmt.excluded.status,
                "estimated_departure": stmt.excluded.estimated_departure,
                "departure_delay_min": stmt.excluded.departure_delay_min,
                "is_landed": stmt.excluded.is_landed,
                "last_scraped_at": stmt.excluded.last_scraped_at,
                "updated_at": stmt.excluded.updated_at,
                "bronze_scrape_count": SilverFlight.bronze_scrape_count + 1,
            },
        )
        session.execute(stmt)
        upserted += 1

    session.commit()
    logger.info("silver_transform: upserted %d rows", upserted)
    return len(bronze_rows), upserted


def weather_fetch_step(
    session: Any,
    airports: list[dict[str, Any]],
    batch_size: int = 5000,
) -> tuple[int, int]:
    """Fill origin/destination weather on Silver rows that are missing it.

    Returns ``(rows_needing_weather, rows_updated)``. Delegates the actual
    Open-Meteo fetch to ``adp.data.weather_client.OpenMeteoClient``, keyed
    per ``(iata, flight_date)`` so each airport-day hits the API at most once.

    ``batch_size=5000`` is sized to drain the per-DAG-cycle inflow (~5–6k new
    Silver rows per 24h with a 2h scrape cadence). With the per-(airport, date)
    cache, ~50 unique API calls cover the whole batch — well below the
    Open-Meteo 10k req/day free-tier ceiling.

    The query filters to rows whose missing side is an IATA we actually have
    coordinates for. Without this, the batch fills up with hub-to-non-hub or
    international flights whose other side has no lat/lon — the row is read,
    skipped silently in the per-row check below, and re-read every cycle
    forever, starving fetchable rows of throughput. Filtering at the SQL
    layer keeps the 5k window full of work the loop can actually complete.
    """
    from sqlalchemy import and_, or_, select

    from adp.data.weather_client import OpenMeteoClient
    from adp.db.schema import SilverFlight

    airports_by_iata = {ap["iata"]: ap for ap in airports}
    fetchable_iatas = list(airports_by_iata.keys())
    client = OpenMeteoClient()

    stmt = (
        select(SilverFlight)
        .where(
            or_(
                and_(
                    SilverFlight.origin_iata.in_(fetchable_iatas),
                    SilverFlight.origin_weather_fetched.is_(False),
                ),
                and_(
                    SilverFlight.destination_iata.in_(fetchable_iatas),
                    SilverFlight.dest_weather_fetched.is_(False),
                ),
            )
        )
        .limit(batch_size)
    )
    rows = session.execute(stmt).scalars().all()
    logger.info("weather_fetch: %d Silver rows need weather", len(rows))

    updated = 0
    for row in rows:
        updated_origin = False
        updated_dest = False
        if not row.origin_weather_fetched and row.origin_iata in airports_by_iata:
            w = client.get_hourly(
                airports_by_iata[row.origin_iata],
                row.scheduled_departure,
            )
            if w is not None:
                _apply_weather(row, w, side="origin")
                updated_origin = True
        if not row.dest_weather_fetched and row.destination_iata in airports_by_iata:
            w = client.get_hourly(
                airports_by_iata[row.destination_iata],
                row.scheduled_departure,
            )
            if w is not None:
                _apply_weather(row, w, side="dest")
                updated_dest = True
        if updated_origin or updated_dest:
            row.updated_at = datetime.now(UTC)
            updated += 1

    session.commit()
    logger.info("weather_fetch: updated %d Silver rows", updated)
    return len(rows), updated


def silver_to_gold(
    silver: Any,
    turkish_iatas: set[str],
    feature_version: str,
    pipeline_run_id: str | None,
) -> dict[str, Any] | None:
    """Project a Silver row into a ``gold_features`` insert dict.

     ``silver`` is any object exposing the Silver columns as attributes
     (SQLAlchemy model *or* a plain dict-like — tests pass dicts). Returns
     ``None`` when the row fails the Gold inclusion rule
    : must be landed, have both-side weather, not be
     cancelled, have both IATAs resolved, and have a non-null delay value.
    """
    g = _as_getter(silver)

    if not g("is_landed"):
        return None
    if g("status") == "cancelled":
        return None
    if not g("origin_weather_fetched") or not g("dest_weather_fetched"):
        return None
    origin_iata = g("origin_iata")
    destination_iata = g("destination_iata")
    if origin_iata is None or destination_iata is None:
        return None
    delay_min = g("departure_delay_min")
    if delay_min is None:
        return None

    scheduled = g("scheduled_departure")
    temporal = compute_temporal_features(scheduled)
    route_type = (
        "domestic"
        if origin_iata in turkish_iatas and destination_iata in turkish_iatas
        else "international"
    )

    return {
        "silver_flight_id": g("id"),
        "pipeline_run_id": pipeline_run_id,
        "feature_version": feature_version,
        **temporal,
        "origin_iata": origin_iata,
        "destination_iata": destination_iata,
        "airline_name": g("airline_name"),
        "route_key": build_route_key(origin_iata, destination_iata),
        "direction": g("direction"),
        "route_type": route_type,
        "origin_temperature_c": g("origin_temperature_c"),
        "origin_wind_speed_kmh": g("origin_wind_speed_kmh"),
        "origin_wind_direction": g("origin_wind_direction"),
        "origin_precipitation_mm": g("origin_precipitation_mm"),
        "origin_cloud_cover_pct": g("origin_cloud_cover_pct"),
        "origin_visibility_m": g("origin_visibility_m"),
        "origin_weather_category": wmo_to_category(g("origin_weather_code")),
        "dest_temperature_c": g("dest_temperature_c"),
        "dest_wind_speed_kmh": g("dest_wind_speed_kmh"),
        "dest_wind_direction": g("dest_wind_direction"),
        "dest_precipitation_mm": g("dest_precipitation_mm"),
        "dest_cloud_cover_pct": g("dest_cloud_cover_pct"),
        "dest_visibility_m": g("dest_visibility_m"),
        "dest_weather_category": wmo_to_category(g("dest_weather_code")),
        "is_delayed": compute_is_delayed(delay_min),
        "departure_delay_min": max(0, int(delay_min)),
    }


def _as_getter(row: Any) -> Any:
    """Return a getter that reads either attrs or mapping keys."""
    if isinstance(row, dict):
        return row.get
    return lambda name: getattr(row, name, None)


def gold_promote_step(
    session: Any,
    turkish_iatas: set[str],
    feature_version: str = "v1",
    pipeline_run_id: str | None = None,
) -> tuple[int, int]:
    """Promote eligible Silver rows to ``gold_features``.

    Returns ``(eligible, inserted)``. Idempotent: the ``(silver_flight_id,
    feature_version)`` unique key + ``ON CONFLICT DO NOTHING`` ensure a
    Silver row only ever lands in Gold once per feature schema version.
    """
    from sqlalchemy import and_, select
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from adp.db.schema import GoldFeature, SilverFlight

    already_promoted = select(GoldFeature.silver_flight_id).where(
        GoldFeature.feature_version == feature_version
    )

    stmt = select(SilverFlight).where(
        and_(
            SilverFlight.is_landed.is_(True),
            SilverFlight.origin_weather_fetched.is_(True),
            SilverFlight.dest_weather_fetched.is_(True),
            SilverFlight.status != "cancelled",
            SilverFlight.origin_iata.isnot(None),
            SilverFlight.destination_iata.isnot(None),
            SilverFlight.departure_delay_min.isnot(None),
            SilverFlight.id.notin_(already_promoted),
        )
    )
    rows = session.execute(stmt).scalars().all()
    logger.info("gold_promote: %d eligible Silver rows", len(rows))

    inserted = 0
    for silver in rows:
        gold_dict = silver_to_gold(silver, turkish_iatas, feature_version, pipeline_run_id)
        if gold_dict is None:
            continue
        insert_stmt = pg_insert(GoldFeature).values(gold_dict)
        insert_stmt = insert_stmt.on_conflict_do_nothing(constraint="uq_gold_feature_version")
        result = session.execute(insert_stmt)
        if result.rowcount:
            inserted += 1

    session.commit()
    logger.info("gold_promote: inserted %d Gold rows", inserted)
    return len(rows), inserted


def bronze_cleanup_step(session: Any, retention_days: int = 90) -> int:
    """Delete Bronze rows older than ``retention_days``.

    Bronze is append-only but not unbounded. Old rows
    past the retention window are already captured in Silver/Gold and
    never re-read by the ETL (Silver windowed reprocessing uses
    ``window_hours`` in pipeline.silver_transform_step, a few hours at most).

    Returns the deleted row count. Idempotent and cheap: an index on
    ``scraped_at`` (DESC) makes the WHERE clause a range scan.
    """
    from datetime import timedelta

    from sqlalchemy import delete

    from adp.db.schema import BronzeFlightScrape

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    stmt = delete(BronzeFlightScrape).where(BronzeFlightScrape.scraped_at < cutoff)
    result = session.execute(stmt)
    session.commit()
    deleted = int(result.rowcount or 0)
    logger.info(
        "bronze_cleanup: deleted %d rows scraped_at < %s (%d-day retention)",
        deleted,
        cutoff.isoformat(),
        retention_days,
    )
    return deleted


def _apply_weather(row: Any, w: dict[str, Any], side: str) -> None:
    prefix = "origin" if side == "origin" else "dest"
    setattr(row, f"{prefix}_temperature_c", w["temperature_2m"])
    setattr(row, f"{prefix}_wind_speed_kmh", w["wind_speed_10m"])
    setattr(row, f"{prefix}_wind_direction", _to_int_or_none(w["wind_direction_10m"]))
    setattr(row, f"{prefix}_precipitation_mm", w["precipitation"])
    setattr(row, f"{prefix}_cloud_cover_pct", _to_int_or_none(w["cloud_cover"]))
    setattr(row, f"{prefix}_visibility_m", _to_int_or_none(w["visibility"]))
    setattr(row, f"{prefix}_weather_code", _to_int_or_none(w["weather_code"]))
    setattr(row, f"{prefix}_weather_fetched", True)


def _to_int_or_none(v: Any) -> int | None:
    if v is None:
        return None
    try:
        return round(float(v))
    except (TypeError, ValueError):
        return None

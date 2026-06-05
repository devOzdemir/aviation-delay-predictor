"""Data-quality + live-performance tracking — all warn-only.

Three DQ checks:
1. IATA lookup success rate ≥ 95% in the last Silver window
2. No null flight_number in the last Bronze window
3. Gold table grew in the last 48h

Plus F-3 additions:
4. Ground-truth backfill: retroactively fill ``actual_*`` on live
   predictions once the flight has landed in Silver.
5. Live accuracy: F1 + RMSE of recent live predictions whose ground
   truth has landed.

Nothing here raises. Return values are dicts merged into the DQ
summary that DAG 01 logs as XCom.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

IATA_RATE_THRESHOLD = 0.95
SILVER_WINDOW_HOURS = 5
GOLD_STALENESS_HOURS = 48


def run_data_quality_check(session: Any) -> dict[str, Any]:
    """Run all 3 checks, return a flat summary dict.

    Returns keys: ``iata_rate``, ``iata_rate_ok``, ``bronze_null_flight_numbers``,
    ``gold_growth_48h``, ``gold_growth_ok``.
    """
    from sqlalchemy import func, select

    from adp.db.schema import BronzeFlightScrape, GoldFeature, SilverFlight

    silver_cutoff = datetime.now(UTC) - timedelta(hours=SILVER_WINDOW_HOURS)
    bronze_cutoff = silver_cutoff
    gold_cutoff = datetime.now(UTC) - timedelta(hours=GOLD_STALENESS_HOURS)

    # 1. IATA rate on recently upserted Silver rows
    recent_silver_total = session.execute(
        select(func.count()).where(SilverFlight.updated_at >= silver_cutoff)
    ).scalar_one()
    recent_silver_with_iata = session.execute(
        select(func.count()).where(
            SilverFlight.updated_at >= silver_cutoff,
            SilverFlight.origin_iata.isnot(None),
            SilverFlight.destination_iata.isnot(None),
        )
    ).scalar_one()
    iata_rate = recent_silver_with_iata / recent_silver_total if recent_silver_total else 1.0
    iata_rate_ok = iata_rate >= IATA_RATE_THRESHOLD
    if recent_silver_total and not iata_rate_ok:
        logger.warning(
            "data_quality: IATA resolve rate %.2f%% (< %.0f%% threshold) on %d recent Silver rows",
            iata_rate * 100,
            IATA_RATE_THRESHOLD * 100,
            recent_silver_total,
        )

    # 2. Null flight_number in recent Bronze (should be 0 — NOT NULL on the col)
    bronze_null_flight = session.execute(
        select(func.count()).where(
            BronzeFlightScrape.scraped_at >= bronze_cutoff,
            BronzeFlightScrape.flight_number.is_(None),
        )
    ).scalar_one()
    if bronze_null_flight:
        logger.warning(
            "data_quality: %d Bronze rows with null flight_number in last %dh",
            bronze_null_flight,
            SILVER_WINDOW_HOURS,
        )

    # 3. Gold growth in the last 48h
    gold_growth_48h = session.execute(
        select(func.count()).where(GoldFeature.created_at >= gold_cutoff)
    ).scalar_one()
    gold_growth_ok = gold_growth_48h > 0
    if not gold_growth_ok:
        logger.warning(
            "data_quality: zero Gold rows inserted in the last %dh", GOLD_STALENESS_HOURS
        )

    summary = {
        "iata_rate": round(float(iata_rate), 4),
        "iata_rate_ok": iata_rate_ok,
        "silver_window_rows": int(recent_silver_total),
        "bronze_null_flight_numbers": int(bronze_null_flight),
        "gold_growth_48h": int(gold_growth_48h),
        "gold_growth_ok": gold_growth_ok,
    }
    logger.info("data_quality summary: %s", summary)
    return summary


def run_full_check(session: Any) -> dict[str, Any]:
    """DQ + ground-truth backfill + live accuracy + drift trigger — one shot.

    This is what DAG 01 calls. Each sub-step is wrapped in
    ``_safe_sub`` so one broken layer doesn't take the task down —
    failures surface as ``{"error": "..."}`` in the summary.
    """
    summary: dict[str, Any] = {}
    summary["dq"] = _safe_sub(lambda: run_data_quality_check(session))
    summary["backfill"] = _safe_sub(lambda: {"filled": backfill_ground_truth(session)})
    summary["live_accuracy"] = _safe_sub(lambda: compute_live_accuracy(session))
    summary["drift_decision"] = _safe_drift(session)
    return summary


def _safe_sub(fn):
    try:
        return fn()
    except Exception as exc:
        logger.warning("full_check sub-step failed: %s", exc)
        return {"error": str(exc)}


def _safe_drift(session: Any) -> dict[str, Any]:
    """Run drift check + maybe-trigger retrain, swallowing errors.

    Config is loaded here so the DAG task callable stays a one-liner.
    """
    try:
        from adp.monitoring.trigger import CooldownActiveError, maybe_trigger_retrain
        from adp.utils.config_loader import load_monitoring
    except ImportError as exc:
        return {"error": f"import: {exc}"}

    try:
        cfg = load_monitoring()
        return maybe_trigger_retrain(
            session,
            drift_threshold=cfg["psi_threshold"],
            cooldown_minutes=cfg["cooldown_minutes"],
        )
    except CooldownActiveError as exc:
        return {"decision": "cooldown", "reason": str(exc)}
    except Exception as exc:
        logger.warning("drift check failed: %s", exc)
        return {"error": str(exc)}


# ---------- Ground-truth backfill + live accuracy (F-3) ------------------


def backfill_ground_truth(session: Any, days: int = 7) -> int:
    """Fill ``actual_is_delayed`` + ``actual_delay_min`` on live predictions
    whose flight has now landed in Silver.

    Match key: ``(flight_number, scheduled_departure)``. A Silver row must
    have ``is_landed = TRUE`` and non-null ``departure_delay_min`` for us to
    claim ground truth. Returns the number of prediction rows updated.
    """
    from sqlalchemy import text

    cutoff = datetime.now(UTC) - timedelta(days=days)
    # One UPDATE ... FROM — single round trip regardless of row count.
    result = session.execute(
        text(
            """
            UPDATE model_predictions p
               SET actual_is_delayed    = (s.departure_delay_min > 15),
                   actual_delay_min     = GREATEST(0, s.departure_delay_min),
                   feedback_recorded_at = NOW()
              FROM silver_flights s
             WHERE p.track = 'live'
               AND p.predicted_at >= :cutoff
               AND p.actual_is_delayed IS NULL
               AND p.flight_number = s.flight_number
               AND p.scheduled_departure = s.scheduled_departure
               AND s.is_landed = TRUE
               AND s.departure_delay_min IS NOT NULL
            """
        ),
        {"cutoff": cutoff},
    )
    session.commit()
    filled = int(result.rowcount or 0)
    if filled:
        logger.info("backfill_ground_truth: filled %d live predictions", filled)
    return filled


def compute_live_accuracy(session: Any, track: str = "live", days: int = 7) -> dict[str, Any]:
    """F1 (classifier) + RMSE (regressor) over backfilled live predictions.

    Only considers predictions whose ``actual_*`` columns are populated —
    ``backfill_ground_truth`` is usually called just before this.
    """
    from sqlalchemy import select

    from adp.db.schema import ModelPrediction
    from adp.models.evaluate import classifier_metrics, regressor_metrics

    cutoff = datetime.now(UTC) - timedelta(days=days)
    rows = (
        session.execute(
            select(ModelPrediction)
            .where(ModelPrediction.track == track)
            .where(ModelPrediction.predicted_at >= cutoff)
            .where(ModelPrediction.actual_is_delayed.isnot(None))
        )
        .scalars()
        .all()
    )

    if not rows:
        return {"n": 0, "classifier": None, "regressor": None}

    y_true_cls = np.array([bool(r.actual_is_delayed) for r in rows], dtype=int)
    y_pred_cls = np.array([(float(r.delay_probability or 0.0) >= 0.5) for r in rows], dtype=int)
    y_proba_cls = np.array([float(r.delay_probability or 0.0) for r in rows])
    clf_metrics = classifier_metrics(y_true_cls, y_pred_cls, y_proba_cls)

    reg_rows = [r for r in rows if r.predicted_delay_min is not None]
    if reg_rows:
        y_true_reg = np.array([int(r.actual_delay_min or 0) for r in reg_rows])
        y_pred_reg = np.array([int(r.predicted_delay_min) for r in reg_rows])
        reg_metrics = regressor_metrics(y_true_reg, y_pred_reg)
    else:
        reg_metrics = None

    summary = {
        "n": len(rows),
        "classifier": {k: round(v, 4) for k, v in clf_metrics.items()},
        "regressor": ({k: round(v, 4) for k, v in reg_metrics.items()} if reg_metrics else None),
    }
    logger.info("live_accuracy (%s, %dd): %s", track, days, summary)
    return summary

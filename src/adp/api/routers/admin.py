"""Admin operations.

Two endpoints:

- ``POST /admin/reload`` — reloads both tracks from MLflow Registry.
  Protected by ``X-Admin-Token`` header (``ADMIN_RELOAD_TOKEN`` env).
  If the env var is unset the endpoint refuses all requests
  (fail-closed).

- ``GET /admin/overview`` — read-only snapshot of pipeline health,
  model registry, recent DAG runs, latest drift decision. Used by
  the Flask ``/admin`` dashboard and anything else that wants one
  JSON blob instead of polling three different services.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from adp.api.model_loader import load_track

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


def _check_token(supplied: str | None) -> None:
    expected = os.environ.get("ADMIN_RELOAD_TOKEN")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="ADMIN_RELOAD_TOKEN not configured — admin endpoints disabled",
        )
    if not supplied or supplied != expected:
        raise HTTPException(status_code=401, detail="invalid or missing X-Admin-Token")


@router.post("/reload")
async def reload_models(
    request: Request,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> dict:
    """Re-fetch both tracks from MLflow and swap onto app.state.

    Swap is two assignments — for a brief window ``poc_models`` may be
    the new value while ``live_models`` is still the old. Requests that
    land in that window use whatever reference was resolved at request
    time. The prior TrackModels objects stay alive until garbage
    collection so in-flight predictions aren't interrupted.
    """
    _check_token(x_admin_token)

    app = request.app
    new_poc = load_track(
        track="poc",
        classifier_name=os.environ.get("POC_CLASSIFIER_NAME", "adp-delay-classifier-poc"),
        regressor_name=os.environ.get("POC_REGRESSOR_NAME", "adp-delay-regressor-poc"),
        stage=os.environ.get("POC_STAGE", "Staging"),
    )
    new_live = load_track(
        track="live",
        classifier_name=os.environ.get("LIVE_CLASSIFIER_NAME", "adp-delay-classifier"),
        regressor_name=os.environ.get("LIVE_REGRESSOR_NAME", "adp-delay-regressor"),
        stage=os.environ.get("LIVE_STAGE", "Production"),
    )

    app.state.poc_models = new_poc
    app.state.live_models = new_live

    info = {
        "poc": _dump(new_poc),
        "live": _dump(new_live),
    }
    logger.info("reload_models: poc=%s live=%s", info["poc"], info["live"])
    return {"reloaded_at": _now_iso(), **info}


def _dump(track) -> dict:
    """Compact serialisation for the response body."""
    return {
        "ready": bool(track and track.ready),
        "classifier": _info(track.classifier) if track and track.classifier else None,
        "regressor": _info(track.regressor) if track and track.regressor else None,
    }


def _info(loaded) -> dict:
    info = loaded.info
    return {
        "name": info.name,
        "version": info.version,
        "stage": info.stage,
        "run_id": info.run_id,
    }


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ---------- GET /admin/overview ------------------------------------------


@router.get("/overview")
def admin_overview() -> dict[str, Any]:
    """One-shot snapshot for the Flask ``/admin`` dashboard.

    Reads Postgres, MLflow Registry, and the Airflow REST API. Any sub-
    section that can't be reached shows up as ``{"error": "..."}`` —
    the dashboard renders what it can without breaking on one bad
    service.
    """
    return {
        "generated_at": _now_iso(),
        "pipeline": _safe(_pipeline_stats),
        "models": _safe(_model_registry),
        "dags": _safe(_recent_dag_runs),
        "drift": _safe(_last_drift_summary),
    }


def _safe(fn):
    try:
        return fn()
    except Exception as exc:
        logger.warning("admin_overview sub-section failed: %s", exc)
        return {"error": str(exc)}


def _pipeline_stats() -> dict[str, Any]:
    from sqlalchemy import func, select

    from adp.db.connector import get_session
    from adp.db.schema import (
        BronzeFlightScrape,
        GoldFeature,
        ModelPrediction,
        SilverFlight,
    )

    with get_session() as s:
        bronze = s.execute(select(func.count()).select_from(BronzeFlightScrape)).scalar_one()
        silver = s.execute(select(func.count()).select_from(SilverFlight)).scalar_one()
        gold = s.execute(select(func.count()).select_from(GoldFeature)).scalar_one()
        delayed = s.execute(
            select(func.count()).where(GoldFeature.is_delayed.is_(True))
        ).scalar_one()
        latest_scrape = s.execute(select(func.max(BronzeFlightScrape.scraped_at))).scalar_one()
        latest_gold = s.execute(select(func.max(GoldFeature.created_at))).scalar_one()
        predictions_7d = s.execute(
            select(func.count()).where(
                ModelPrediction.predicted_at >= datetime.now(UTC) - timedelta(days=7)
            )
        ).scalar_one()
    return {
        "bronze_rows": int(bronze),
        "silver_rows": int(silver),
        "gold_rows": int(gold),
        "gold_delayed_ratio": round(delayed / gold, 4) if gold else 0.0,
        "predictions_last_7d": int(predictions_7d),
        "latest_scrape_at": latest_scrape.isoformat() if latest_scrape else None,
        "latest_gold_at": latest_gold.isoformat() if latest_gold else None,
        "hours_since_last_scrape": (
            round((datetime.now(UTC) - latest_scrape).total_seconds() / 3600, 2)
            if latest_scrape
            else None
        ),
    }


def _model_registry() -> list[dict[str, Any]]:
    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow:5000"))
    client = MlflowClient()
    rows: list[dict[str, Any]] = []
    for name in (
        "adp-delay-classifier",
        "adp-delay-regressor",
        "adp-delay-classifier-poc",
        "adp-delay-regressor-poc",
    ):
        try:
            versions = client.get_latest_versions(name)
        except Exception:
            rows.append({"name": name, "error": "not registered"})
            continue
        for v in versions:
            rows.append(
                {
                    "name": v.name,
                    "version": v.version,
                    "stage": v.current_stage,
                    "run_id": v.run_id,
                    "created": datetime.fromtimestamp(
                        v.creation_timestamp / 1000, tz=UTC
                    ).isoformat(),
                }
            )
    return rows


def _recent_dag_runs() -> dict[str, list[dict[str, Any]]]:
    from adp.monitoring.trigger import airflow_client_from_env

    client = airflow_client_from_env()
    token = client._auth_token()
    import httpx

    base = client.base_url.rstrip("/")
    out: dict[str, list[dict[str, Any]]] = {}
    for dag_id in (
        "01_adp_ingestion_pipeline",
        "02_adp_training_pipeline",
        "03_adp_demo_presentation",
    ):
        try:
            resp = httpx.get(
                f"{base}/api/v2/dags/{dag_id}/dagRuns",
                headers={"Authorization": f"Bearer {token}"},
                params={"order_by": "-start_date", "limit": 5},
                timeout=10.0,
            )
            resp.raise_for_status()
        except Exception as exc:
            out[dag_id] = [{"error": str(exc)}]
            continue
        out[dag_id] = [
            {
                "run_id": r["dag_run_id"],
                "state": r["state"],
                "run_type": r.get("run_type"),
                "start": r.get("start_date"),
                "end": r.get("end_date"),
            }
            for r in resp.json().get("dag_runs", [])
        ]
    return out


def _last_drift_summary() -> dict[str, Any] | None:
    """Latest XCom value from DAG 01's data_quality_check, or None.

    DAG 01 stores a dict with ``drift_decision`` on every run — pull the
    most recent one via Airflow REST rather than querying the metadb
    cross-database.
    """
    from adp.monitoring.trigger import airflow_client_from_env

    client = airflow_client_from_env()
    token = client._auth_token()
    import httpx

    base = client.base_url.rstrip("/")
    runs = httpx.get(
        f"{base}/api/v2/dags/01_adp_ingestion_pipeline/dagRuns",
        headers={"Authorization": f"Bearer {token}"},
        params={"order_by": "-start_date", "limit": 1, "state": "success"},
        timeout=10.0,
    )
    runs.raise_for_status()
    items = runs.json().get("dag_runs", [])
    if not items:
        return None
    run_id = items[0]["dag_run_id"]
    xcom = httpx.get(
        f"{base}/api/v2/dags/01_adp_ingestion_pipeline/dagRuns/{run_id}"
        f"/taskInstances/data_quality_check/xcomEntries/return_value",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10.0,
    )
    if xcom.status_code != 200:
        return None
    value = xcom.json().get("value")
    # XCom value is serialised; Airflow returns it as a JSON string
    if isinstance(value, str):
        import contextlib
        import json as _json

        with contextlib.suppress(Exception):
            value = _json.loads(value.replace("'", '"'))
    return {"run_id": run_id, "summary": value}

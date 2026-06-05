"""Fire DAG 02 via Airflow REST API when drift is detected.

The split of responsibilities:
- ``drift_detector.py`` — pure PSI math
- ``trigger.py`` — DB fetch → PSI call → Airflow API (dependency injection
  everywhere so tests mock cleanly, no live services needed)

Airflow 3 authentication is JWT: ``POST /auth/token`` with basic JSON
credentials returns an ``access_token`` used as ``Authorization: Bearer ...``
on the v2 API.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class CooldownActiveError(Exception):
    """Raised when a retrain was triggered too recently to fire again."""


@dataclass(slots=True)
class AirflowClient:
    base_url: str
    username: str
    password: str
    _http: httpx.Client = None  # type: ignore[assignment]
    _token: str | None = None

    def __post_init__(self) -> None:
        if self._http is None:
            self._http = httpx.Client(timeout=30.0)

    def _auth_token(self) -> str:
        if self._token is not None:
            return self._token
        resp = self._http.post(
            f"{self.base_url.rstrip('/')}/auth/token",
            json={"username": self.username, "password": self.password},
        )
        # Airflow 3 returns 201 Created on the token endpoint; accept both.
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Airflow auth failed: {resp.status_code} {resp.text[:200]}")
        token = resp.json()["access_token"]
        self._token = token
        return token

    def trigger_dag(
        self,
        dag_id: str,
        conf: dict[str, Any] | None = None,
    ) -> str:
        token = self._auth_token()
        # Airflow 3 requires logical_date on the v2 dagRuns POST — we pass
        # "now" so the run shows up immediately and catchup=False on the
        # DAG prevents any backfill weirdness.
        now_iso = datetime.now(UTC).isoformat()
        resp = self._http.post(
            f"{self.base_url.rstrip('/')}/api/v2/dags/{dag_id}/dagRuns",
            headers={"Authorization": f"Bearer {token}"},
            json={"conf": conf or {}, "logical_date": now_iso},
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"Airflow trigger {dag_id} failed: {resp.status_code} {resp.text[:200]}"
            )
        run_id = resp.json()["dag_run_id"]
        logger.info("triggered %s — run_id=%s", dag_id, run_id)
        return run_id

    def latest_manual_run_time(self, dag_id: str) -> datetime | None:
        """Start time of the most recent manual run of ``dag_id``, or None.

        Used as cooldown gate — cross-DB SQL against airflow_metadb
        doesn't work from the app's session, so we go through the
        Airflow REST API instead.
        """
        token = self._auth_token()
        resp = self._http.get(
            f"{self.base_url.rstrip('/')}/api/v2/dags/{dag_id}/dagRuns",
            headers={"Authorization": f"Bearer {token}"},
            params={"run_type": "manual", "order_by": "-start_date", "limit": 1},
        )
        if resp.status_code != 200:
            logger.warning(
                "airflow latest-run lookup failed: %s %s",
                resp.status_code,
                resp.text[:200],
            )
            return None
        runs = resp.json().get("dag_runs", [])
        if not runs:
            return None
        start = runs[0].get("start_date")
        if start is None:
            return None
        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def airflow_client_from_env() -> AirflowClient:
    """Factory — reads base URL + admin creds from env.

    Inside Airflow containers, ``airflow-apiserver:8080`` is the hostname.
    From the host (manual scripts), use ``localhost:${AIRFLOW_PORT}``.
    """
    base = os.environ.get("AIRFLOW_API_URL", "http://airflow-apiserver:8080")
    return AirflowClient(
        base_url=base,
        username=os.environ.get("AIRFLOW_ADMIN_USER", "admin"),
        password=os.environ.get("AIRFLOW_ADMIN_PASSWORD", "admin"),
    )


# ---------- Default data fetchers (replace in tests) ---------------------


def default_drift_fn(session: Any) -> dict[str, float]:
    """Gold (training) vs live predictions PSI on model-seen numeric features.

    Returns empty dict when either side is too small — the caller treats
    that as insufficient data, not as "no drift".
    """
    import pandas as pd
    from sqlalchemy import select

    from adp.db.schema import GoldFeature, ModelPrediction
    from adp.monitoring.drift_detector import feature_psi

    # Training slice: all current Gold v1 rows (simple heuristic — good enough
    # until we start tracking model→training-window metadata explicitly).
    train_rows = (
        session.execute(select(GoldFeature).where(GoldFeature.feature_version == "v1"))
        .scalars()
        .all()
    )

    live_rows = (
        session.execute(
            select(ModelPrediction)
            .where(ModelPrediction.track == "live")
            .where(ModelPrediction.predicted_at >= datetime.now(UTC) - timedelta(days=7))
        )
        .scalars()
        .all()
    )

    min_rows = 50
    if len(train_rows) < min_rows or len(live_rows) < min_rows:
        logger.info(
            "drift: insufficient rows — train=%d live=%d (need ≥%d each)",
            len(train_rows),
            len(live_rows),
            min_rows,
        )
        return {}

    numeric_cols = [
        "departure_hour",
        "origin_temperature_c",
        "origin_wind_speed_kmh",
        "origin_precipitation_mm",
        "origin_cloud_cover_pct",
        "origin_visibility_m",
        "dest_temperature_c",
        "dest_wind_speed_kmh",
        "dest_precipitation_mm",
        "dest_cloud_cover_pct",
        "dest_visibility_m",
    ]

    train_df = pd.DataFrame([{c: getattr(r, c) for c in numeric_cols} for r in train_rows])
    live_df = pd.DataFrame([{c: r.input_features.get(c) for c in numeric_cols} for r in live_rows])
    # numeric coerce — input_features stores JSON so floats may arrive as str
    for c in numeric_cols:
        live_df[c] = pd.to_numeric(live_df[c], errors="coerce")
        train_df[c] = pd.to_numeric(train_df[c], errors="coerce")

    return feature_psi(train_df, live_df, numeric_cols)


def default_last_trigger_fn(airflow: AirflowClient) -> datetime | None:
    """Most recent manual-triggered DAG 02 run via Airflow REST API.

    Returns None when no prior trigger or the API is unreachable —
    callers treat that as "no recent trigger, safe to fire".
    """
    try:
        return airflow.latest_manual_run_time("02_adp_training_pipeline")
    except Exception as exc:
        logger.warning("latest_manual_run_time failed: %s", exc)
        return None


# ---------- Public entry point -------------------------------------------


def maybe_trigger_retrain(
    session: Any,
    airflow: AirflowClient | None = None,
    drift_threshold: float = 0.25,
    cooldown_minutes: int = 30,
    drift_fn: Callable[[Any], dict[str, float]] | None = None,
    last_trigger_fn: Callable[[AirflowClient], datetime | None] | None = None,
) -> dict[str, Any]:
    """Check drift, fire DAG 02 if warranted. Returns a decision dict.

    Separating ``drift_fn`` + ``last_trigger_fn`` makes this testable without
    a live DB or Airflow. Production callers use the defaults.
    """
    drift_fn = drift_fn or default_drift_fn
    last_trigger_fn = last_trigger_fn or default_last_trigger_fn
    client = airflow or airflow_client_from_env()

    psi = drift_fn(session)
    if not psi:
        return {"decision": "insufficient_data", "psi": {}}

    max_feature, max_score = max(psi.items(), key=lambda kv: kv[1])
    summary = {
        "psi": {k: round(v, 4) for k, v in psi.items()},
        "max_feature": max_feature,
        "max_psi": round(max_score, 4),
        "threshold": drift_threshold,
    }

    if max_score < drift_threshold:
        return {**summary, "decision": "no_drift"}

    # Drift detected — check cooldown
    last = last_trigger_fn(client)
    if last is not None and datetime.now(UTC) - last < timedelta(minutes=cooldown_minutes):
        remaining = timedelta(minutes=cooldown_minutes) - (datetime.now(UTC) - last)
        raise CooldownActiveError(
            f"retrain triggered {remaining.total_seconds():.0f}s ago — cooling down"
        )

    run_id = client.trigger_dag(
        "02_adp_training_pipeline",
        conf={"reason": "drift", "max_feature": max_feature, "max_psi": max_score},
    )
    return {**summary, "decision": "triggered", "dag_run_id": run_id}

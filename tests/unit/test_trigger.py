"""Tests for ``src/adp/monitoring/trigger.py``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest

from adp.monitoring.trigger import (
    AirflowClient,
    CooldownActiveError,
    maybe_trigger_retrain,
)

# ---------- AirflowClient -------------------------------------------------


def _token_response(token: str = "tkn-abc", status_code: int = 201) -> httpx.Response:
    # Airflow 3 returns 201 Created; the client accepts 200 too.
    return httpx.Response(status_code, json={"access_token": token})


def _dagrun_response(run_id: str = "manual__2026-01-01T00") -> httpx.Response:
    return httpx.Response(
        200,
        json={"dag_run_id": run_id, "state": "queued", "dag_id": "02_adp_training_pipeline"},
    )


def test_airflow_client_acquires_token_once() -> None:
    client = AirflowClient("http://airflow", "u", "p")
    with patch.object(client._http, "post") as post:
        post.side_effect = [_token_response("first"), _dagrun_response()]
        client.trigger_dag("02_adp_training_pipeline", conf={"reason": "drift"})
        # First POST = /auth/token, second = /api/v2/dags/.../dagRuns
        assert post.call_args_list[0].args[0].endswith("/auth/token")
        assert (
            post.call_args_list[1].args[0].endswith("/api/v2/dags/02_adp_training_pipeline/dagRuns")
        )
        # Authorization header reused from the first response
        bearer = post.call_args_list[1].kwargs["headers"]["Authorization"]
        assert bearer == "Bearer first"


def test_airflow_client_raises_on_auth_failure() -> None:
    client = AirflowClient("http://airflow", "u", "p")
    with patch.object(client._http, "post") as post:
        post.return_value = httpx.Response(401, json={"detail": "bad credentials"})
        with pytest.raises(RuntimeError, match="auth"):
            client.trigger_dag("02_adp_training_pipeline")


def test_airflow_client_raises_on_trigger_failure() -> None:
    client = AirflowClient("http://airflow", "u", "p")
    with patch.object(client._http, "post") as post:
        post.side_effect = [_token_response(), httpx.Response(404, json={})]
        with pytest.raises(RuntimeError, match="trigger"):
            client.trigger_dag("missing-dag")


# ---------- maybe_trigger_retrain ----------------------------------------


def test_maybe_trigger_fires_when_drift_detected() -> None:
    session = MagicMock()
    client = MagicMock(spec=AirflowClient)
    client.trigger_dag.return_value = "manual__2026-01-01"

    drift_fn = MagicMock(return_value={"feat_a": 0.42})
    cooldown_fn = MagicMock(return_value=None)  # no recent trigger

    out = maybe_trigger_retrain(
        session,
        airflow=client,
        drift_threshold=0.25,
        drift_fn=drift_fn,
        last_trigger_fn=cooldown_fn,
    )
    assert out["decision"] == "triggered"
    assert out["dag_run_id"] == "manual__2026-01-01"
    assert out["max_psi"] == pytest.approx(0.42)
    client.trigger_dag.assert_called_once()


def test_maybe_trigger_skips_when_no_drift() -> None:
    client = MagicMock(spec=AirflowClient)
    out = maybe_trigger_retrain(
        MagicMock(),
        airflow=client,
        drift_threshold=0.25,
        drift_fn=lambda _s: {"feat_a": 0.05},
        last_trigger_fn=lambda _s: None,
    )
    assert out["decision"] == "no_drift"
    client.trigger_dag.assert_not_called()


def test_maybe_trigger_respects_cooldown() -> None:
    client = MagicMock(spec=AirflowClient)
    recent = datetime.now(UTC) - timedelta(minutes=5)
    with pytest.raises(CooldownActiveError):
        maybe_trigger_retrain(
            MagicMock(),
            airflow=client,
            drift_threshold=0.25,
            cooldown_minutes=30,
            drift_fn=lambda _s: {"feat_a": 0.99},
            last_trigger_fn=lambda _s: recent,
        )
    client.trigger_dag.assert_not_called()


def test_maybe_trigger_no_data_returns_skip() -> None:
    client = MagicMock(spec=AirflowClient)
    out = maybe_trigger_retrain(
        MagicMock(),
        airflow=client,
        drift_fn=lambda _s: {},  # no features compared → insufficient data
        last_trigger_fn=lambda _s: None,
    )
    assert out["decision"] == "insufficient_data"
    client.trigger_dag.assert_not_called()

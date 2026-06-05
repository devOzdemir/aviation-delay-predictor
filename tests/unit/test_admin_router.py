"""Tests for ``POST /admin/reload`` — header auth + atomic swap.

Uses FastAPI's TestClient with ``load_track`` patched so we don't hit
MLflow. The goal is to prove the auth contract + that state.poc_models /
state.live_models are replaced by the reload call.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def app_with_admin(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("ADMIN_RELOAD_TOKEN", "test-token")
    # Reimport in case the router had already evaluated env at import time
    from adp.api.routers import admin as admin_router

    app = FastAPI()
    app.state.poc_models = _fake_track("poc", ready=False)
    app.state.live_models = _fake_track("live", ready=False)
    app.include_router(admin_router.router)
    return app


def _fake_track(name: str, ready: bool = True):
    t = MagicMock()
    t.ready = ready
    if ready:
        t.classifier = MagicMock()
        t.classifier.info = MagicMock(name=f"{name}-clf", version="1", stage="Staging", run_id="r1")
        t.regressor = MagicMock()
        t.regressor.info = MagicMock(
            name=f"{name}-reg", version="1", stage="Production", run_id="r2"
        )
    else:
        t.classifier = None
        t.regressor = None
    return t


def test_reload_requires_token(app_with_admin: FastAPI) -> None:
    client = TestClient(app_with_admin)
    r = client.post("/admin/reload")
    assert r.status_code == 401


def test_reload_rejects_wrong_token(app_with_admin: FastAPI) -> None:
    client = TestClient(app_with_admin)
    r = client.post("/admin/reload", headers={"X-Admin-Token": "nope"})
    assert r.status_code == 401


def test_reload_swaps_state(app_with_admin: FastAPI) -> None:
    new_poc = _fake_track("poc", ready=True)
    new_live = _fake_track("live", ready=True)
    # load_track is called twice; return new_poc then new_live in order
    with patch("adp.api.routers.admin.load_track", side_effect=[new_poc, new_live]) as loader:
        client = TestClient(app_with_admin)
        r = client.post("/admin/reload", headers={"X-Admin-Token": "test-token"})
        assert r.status_code == 200
        assert r.json()["poc"]["ready"] is True
        assert r.json()["live"]["ready"] is True
        # State was replaced
        assert app_with_admin.state.poc_models is new_poc
        assert app_with_admin.state.live_models is new_live
        assert loader.call_count == 2


def test_reload_disabled_when_env_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADMIN_RELOAD_TOKEN", raising=False)
    from adp.api.routers import admin as admin_router

    app = FastAPI()
    app.state.poc_models = _fake_track("poc", ready=False)
    app.state.live_models = _fake_track("live", ready=False)
    app.include_router(admin_router.router)
    client = TestClient(app)
    r = client.post("/admin/reload", headers={"X-Admin-Token": "whatever"})
    assert r.status_code == 503
    assert "not configured" in r.json()["detail"]

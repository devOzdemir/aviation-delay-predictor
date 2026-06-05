"""FastAPI application entry point — dual-track prediction serving.

On startup, loads MLflow-registered models for both tracks:
- PoC:  ``POC_CLASSIFIER_NAME`` + ``POC_REGRESSOR_NAME`` at ``POC_STAGE`` (default Staging)
- Live: ``LIVE_CLASSIFIER_NAME`` + ``LIVE_REGRESSOR_NAME`` at ``LIVE_STAGE`` (default Production)

Missing models → track set to ``None`` → endpoint returns 503.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from adp.api.model_loader import load_track
from adp.api.routers import admin as admin_router
from adp.api.routers import live as live_router
from adp.api.routers import poc as poc_router
from adp.api.schemas import HealthResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("adp.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.poc_models = load_track(
        track="poc",
        classifier_name=os.environ.get("POC_CLASSIFIER_NAME", "adp-delay-classifier-poc"),
        regressor_name=os.environ.get("POC_REGRESSOR_NAME", "adp-delay-regressor-poc"),
        stage=os.environ.get("POC_STAGE", "Staging"),
    )
    app.state.live_models = load_track(
        track="live",
        classifier_name=os.environ.get("LIVE_CLASSIFIER_NAME", "adp-delay-classifier"),
        regressor_name=os.environ.get("LIVE_REGRESSOR_NAME", "adp-delay-regressor"),
        stage=os.environ.get("LIVE_STAGE", "Production"),
    )
    logger.info(
        "startup: poc=%s live=%s",
        "ready" if app.state.poc_models.ready else "unavailable",
        "ready" if app.state.live_models.ready else "unavailable",
    )
    yield


app = FastAPI(title="ADP Model API", version="0.2.0", lifespan=lifespan)
app.include_router(poc_router.router)
app.include_router(live_router.router)
app.include_router(admin_router.router)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    poc = getattr(app.state, "poc_models", None)
    live = getattr(app.state, "live_models", None)
    return HealthResponse(
        status="ok",
        models={
            "poc": "ready" if poc and poc.ready else "unavailable",
            "live": "ready" if live and live.ready else "unavailable",
        },
    )

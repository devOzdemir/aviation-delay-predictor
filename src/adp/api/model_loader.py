"""Load MLflow Registry models on FastAPI startup.

Each track (poc / live) has its own classifier + regressor. The API loads
whichever stage is configured and holds the pyfunc object in memory.
Missing models → ``None`` → endpoint returns 503.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

import mlflow
from mlflow.tracking import MlflowClient

from adp.api.schemas import ModelInfo

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class LoadedModel:
    model: Any  # pyfunc loaded model
    info: ModelInfo


@dataclass(slots=True)
class TrackModels:
    track: str
    classifier: LoadedModel | None
    regressor: LoadedModel | None

    @property
    def ready(self) -> bool:
        return self.classifier is not None


def _latest_version(client: MlflowClient, name: str, stage: str) -> dict | None:
    """Pick the best version for a track: prefer ``stage`` first; if missing,
    fall back to Production / Staging / latest non-Archived.

    PoC commonly has a mixed state (classifier Staging, regressor Production)
    because promotion thresholds differ per task — this fallback keeps both
    endpoints alive without forcing the caller to hard-code stages.
    """
    # Preferred stage first, then sensible fallbacks
    preferred = [stage] + [s for s in ("Production", "Staging", "None") if s != stage]
    for s in preferred:
        try:
            versions = client.get_latest_versions(name, stages=[s])
        except Exception as exc:
            logger.debug("registry lookup for %s@%s failed: %s", name, s, exc)
            continue
        if versions:
            v = versions[0]
            if s != stage:
                logger.info("falling back for %s: %s → %s", name, stage, s)
            return {
                "name": v.name,
                "version": v.version,
                "stage": v.current_stage,
                "run_id": v.run_id,
            }

    # Final fallback: highest version number regardless of stage (excludes Archived only when explicit)
    try:
        all_versions = client.search_model_versions(f"name='{name}'")
    except Exception as exc:
        logger.info("registry lookup failed for %s: %s", name, exc)
        return None
    live = [v for v in all_versions if v.current_stage != "Archived"]
    if not live:
        return None
    v = max(live, key=lambda x: int(x.version))
    logger.info(
        "falling back for %s: using latest non-archived v%s (%s)", name, v.version, v.current_stage
    )
    return {"name": v.name, "version": v.version, "stage": v.current_stage, "run_id": v.run_id}


def _load_one(client: MlflowClient, name: str, stage: str) -> LoadedModel | None:
    meta = _latest_version(client, name, stage)
    if meta is None:
        logger.warning("no model for %s@%s", name, stage)
        return None
    # Load via sklearn flavour so we get the actual Pipeline object and can call
    # predict_proba on the classifier (pyfunc only exposes predict → class labels).
    try:
        model = mlflow.sklearn.load_model(f"models:/{name}/{meta['version']}")
    except Exception as exc:
        logger.exception("failed to load %s v%s: %s", name, meta["version"], exc)
        return None
    logger.info("loaded model %s v%s (%s)", name, meta["version"], stage)
    return LoadedModel(model=model, info=ModelInfo(**meta))


def load_track(track: str, classifier_name: str, regressor_name: str, stage: str) -> TrackModels:
    """Load classifier + regressor for one track (best-effort)."""
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow:5000"))
    client = MlflowClient()
    clf = _load_one(client, classifier_name, stage)
    reg = _load_one(client, regressor_name, stage)
    return TrackModels(track=track, classifier=clf, regressor=reg)


def fallback_stages(stages: list[str]) -> list[str]:
    """Iterate stages in preference order, skipping None/empty."""
    return [s for s in stages if s]

"""DHMI live prediction track — /predict/live + /models/live.

Live track returns 503 until `adp-delay-classifier@Production` is registered
in MLflow (Phase E). Request schema is defined ahead of time so the UI and
downstream consumers are stable once the model arrives.
"""

from __future__ import annotations

import math

import pandas as pd
from fastapi import APIRouter, HTTPException, Request

from adp.api.logging_service import log_prediction
from adp.api.schemas import (
    LivePredictRequest,
    ModelBundle,
    PredictionOutput,
    PredictResponse,
)
from adp.db.connector import get_session

router = APIRouter(tags=["live"])


def _build_feature_row(req: LivePredictRequest) -> pd.DataFrame:
    data = req.model_dump()
    # Cyclical encodings for hour/dow/month
    h = data["departure_hour"]
    dow = data["departure_day_of_week"]
    month = data["departure_month"]
    data["hour_sin"] = math.sin(2 * math.pi * h / 24)
    data["hour_cos"] = math.cos(2 * math.pi * h / 24)
    data["dow_sin"] = math.sin(2 * math.pi * dow / 7)
    data["dow_cos"] = math.cos(2 * math.pi * dow / 7)
    data["month_sin"] = math.sin(2 * math.pi * month / 12)
    data["month_cos"] = math.cos(2 * math.pi * month / 12)
    return pd.DataFrame([data])


@router.post("/predict/live", response_model=PredictResponse)
def predict_live(payload: LivePredictRequest, request: Request) -> PredictResponse:
    track = request.app.state.live_models
    if track is None or track.classifier is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Canlı DHMİ modeli henüz eğitilmedi. Veri biriktikçe Phase E'de "
                "train + register çalışacak; ardından bu endpoint devreye girer."
            ),
        )

    features = _build_feature_row(payload)
    clf = track.classifier.model
    try:
        if hasattr(clf, "predict_proba"):
            prob = float(clf.predict_proba(features)[0, 1])
        else:
            label = float(clf.predict(features).tolist()[0])
            prob = 0.9 if label == 1 else 0.1
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"predict failed: {exc}") from exc

    predicted_delay: int | None = None
    if track.regressor is not None:
        try:
            predicted_delay = int(track.regressor.model.predict(features).tolist()[0])
        except Exception:
            predicted_delay = None

    with get_session() as session:
        row = log_prediction(
            session=session,
            track="live",
            classifier_info=track.classifier.info.model_dump(),
            input_features=payload.model_dump(),
            delay_probability=prob,
            predicted_delay_min=predicted_delay,
        )
        prediction_id = row.id
        predicted_at = row.predicted_at

    return PredictResponse(
        track="live",
        prediction=PredictionOutput(
            delay_probability=prob,
            is_delayed=prob >= 0.5,
            predicted_delay_min=predicted_delay,
        ),
        model_info=ModelBundle(
            classifier=track.classifier.info,
            regressor=track.regressor.info if track.regressor else None,
        ),
        prediction_id=prediction_id,
        predicted_at=predicted_at,
    )


@router.get("/models/live", response_model=ModelBundle)
def models_live(request: Request) -> ModelBundle:
    track = request.app.state.live_models
    if track is None:
        return ModelBundle(classifier=None, regressor=None)
    return ModelBundle(
        classifier=track.classifier.info if track.classifier else None,
        regressor=track.regressor.info if track.regressor else None,
    )

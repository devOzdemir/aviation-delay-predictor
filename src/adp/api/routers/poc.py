"""Kaggle PoC prediction track — /predict/poc + /models/poc."""

from __future__ import annotations

import math

import pandas as pd
from fastapi import APIRouter, HTTPException, Request

from adp.api.logging_service import log_prediction
from adp.api.schemas import (
    ModelBundle,
    PoCPredictRequest,
    PredictionOutput,
    PredictResponse,
)
from adp.db.connector import get_session

router = APIRouter(tags=["poc"])


def _build_feature_row(req: PoCPredictRequest) -> pd.DataFrame:
    """Materialise a single-row DataFrame matching the gold schema the model was
    trained on (notebook 05 + 06, post-adapter)."""
    data = req.model_dump()
    data["DEP_TIME_BLK"] = data.pop("dep_time_blk")
    data["DISTANCE_GROUP"] = data.pop("distance_group")
    data["SEGMENT_NUMBER"] = data.pop("segment_number")
    data["CONCURRENT_FLIGHTS"] = data.pop("concurrent_flights")
    data["NUMBER_OF_SEATS"] = data.pop("number_of_seats")
    data["AIRPORT_FLIGHTS_MONTH"] = data.pop("airport_flights_month")
    data["AIRLINE_FLIGHTS_MONTH"] = data.pop("airline_flights_month")
    data["AIRLINE_AIRPORT_FLIGHTS_MONTH"] = data.pop("airline_airport_flights_month")
    data["AVG_MONTHLY_PASS_AIRPORT"] = data.pop("avg_monthly_pass_airport")
    data["AVG_MONTHLY_PASS_AIRLINE"] = data.pop("avg_monthly_pass_airline")
    data["FLT_ATTENDANTS_PER_PASS"] = data.pop("flt_attendants_per_pass")
    data["GROUND_SERV_PER_PASS"] = data.pop("ground_serv_per_pass")
    data["PLANE_AGE"] = data.pop("plane_age")
    data["LATITUDE"] = data.pop("latitude")
    data["LONGITUDE"] = data.pop("longitude")
    data["origin_snow_depth"] = data.pop("origin_snow_depth")

    # Cyclical encodings (notebook 05)
    month = data["departure_month"]
    dow = data["departure_day_of_week"]
    data["month_sin"] = math.sin(2 * math.pi * month / 12)
    data["month_cos"] = math.cos(2 * math.pi * month / 12)
    data["dow_sin"] = math.sin(2 * math.pi * dow / 7)
    data["dow_cos"] = math.cos(2 * math.pi * dow / 7)

    return pd.DataFrame([data])


@router.post("/predict/poc", response_model=PredictResponse)
def predict_poc(payload: PoCPredictRequest, request: Request) -> PredictResponse:
    track = request.app.state.poc_models
    if track is None or track.classifier is None:
        raise HTTPException(status_code=503, detail="PoC model henüz yüklenmedi")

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
            track="poc",
            classifier_info=track.classifier.info.model_dump(),
            input_features=payload.model_dump(),
            delay_probability=prob,
            predicted_delay_min=predicted_delay,
        )
        prediction_id = row.id
        predicted_at = row.predicted_at

    return PredictResponse(
        track="poc",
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


@router.get("/models/poc", response_model=ModelBundle)
def models_poc(request: Request) -> ModelBundle:
    track = request.app.state.poc_models
    if track is None:
        raise HTTPException(status_code=503, detail="PoC track not loaded")
    return ModelBundle(
        classifier=track.classifier.info if track.classifier else None,
        regressor=track.regressor.info if track.regressor else None,
    )

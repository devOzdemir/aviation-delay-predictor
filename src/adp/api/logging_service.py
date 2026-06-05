"""Persist each prediction to the ``model_predictions`` table."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from adp.db.schema import ModelPrediction


def log_prediction(
    session: Session,
    track: str,
    classifier_info: dict[str, Any] | None,
    input_features: dict[str, Any],
    delay_probability: float,
    predicted_delay_min: int | None,
    flight_number: str | None = None,
    scheduled_departure: Any = None,
) -> ModelPrediction:
    row = ModelPrediction(
        track=track,
        flight_number=flight_number,
        scheduled_departure=scheduled_departure,
        model_name=(classifier_info or {}).get("name", "unknown"),
        model_version=(classifier_info or {}).get("version", "unknown"),
        mlflow_run_id=(classifier_info or {}).get("run_id"),
        delay_probability=delay_probability,
        predicted_delay_min=predicted_delay_min,
        input_features=input_features,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row

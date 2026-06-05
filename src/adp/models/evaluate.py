"""Evaluation metrics — one place to get both models' numbers.

All functions return plain dicts so MLflow can log them directly. No
plotting here; figure artifacts belong to whatever caller chooses to
render them (notebooks + DAG 02 both have that responsibility).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)


def classifier_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_proba: np.ndarray | None = None,
) -> dict[str, float]:
    """F1 (primary) + precision, recall, ROC-AUC.

    ``y_proba`` is required for ROC-AUC — omit it when only hard labels are
    available and the metric will be left out of the dict.
    """
    m: dict[str, float] = {
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
    }
    if y_proba is not None and len(np.unique(y_true)) == 2:
        m["roc_auc"] = float(roc_auc_score(y_true, y_proba))
    return m


def regressor_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """RMSE (primary) + MAE, R²."""
    rmse = math.sqrt(mean_squared_error(y_true, y_pred))
    return {
        "rmse": float(rmse),
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "r2": float(r2_score(y_true, y_pred)),
    }


def confusion_matrix_dict(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, int]:
    """Flatten 2×2 confusion matrix into scalar keys for MLflow logging."""
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = cm.ravel()
    return {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)}


def meets_classifier_threshold(metrics: dict[str, float], f1_min: float = 0.50) -> bool:
    return metrics.get("f1", 0.0) >= f1_min


def meets_regressor_threshold(
    metrics: dict[str, float],
    rmse_max: float = 25.0,
    r2_min: float = 0.0,
) -> bool:
    """Promote only when RMSE passes AND R² is non-negative.

    R² ≤ 0 means the model is worse than predicting the mean — RMSE alone
    can mask this on low-variance test sets. The default ``r2_min=0.0``
    is the minimum useful gate; tighten later if data warrants it.
    """
    if metrics.get("rmse", float("inf")) > rmse_max:
        return False
    r2 = metrics.get("r2")
    if r2 is None:
        return False
    return r2 >= r2_min


def feature_importance_pairs(model: Any, feature_names: list[str]) -> list[tuple[str, float]]:
    """Return ``[(feature, importance)]`` sorted descending.

    Works for anything exposing ``feature_importances_`` (tree models).
    Silently returns ``[]`` for models that don't.
    """
    importances = getattr(model, "feature_importances_", None)
    if importances is None:
        return []
    pairs = list(zip(feature_names, importances, strict=False))
    return sorted(pairs, key=lambda kv: kv[1], reverse=True)

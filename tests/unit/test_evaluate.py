"""Tests for ``src/adp/models/evaluate.py``."""

from __future__ import annotations

import numpy as np

from adp.models.evaluate import (
    classifier_metrics,
    confusion_matrix_dict,
    feature_importance_pairs,
    meets_classifier_threshold,
    meets_regressor_threshold,
    regressor_metrics,
)


def test_classifier_metrics_perfect() -> None:
    y = np.array([0, 1, 0, 1, 0, 1])
    m = classifier_metrics(y, y, y.astype(float))
    assert m["f1"] == 1.0
    assert m["precision"] == 1.0
    assert m["recall"] == 1.0
    assert m["roc_auc"] == 1.0


def test_classifier_metrics_no_proba() -> None:
    y = np.array([0, 1, 0, 1])
    m = classifier_metrics(y, y)
    assert "roc_auc" not in m  # omitted when proba absent
    assert m["f1"] == 1.0


def test_classifier_metrics_all_negative_prediction() -> None:
    y_true = np.array([0, 0, 1, 1])
    y_pred = np.array([0, 0, 0, 0])
    m = classifier_metrics(y_true, y_pred)
    assert m["f1"] == 0.0
    assert m["recall"] == 0.0


def test_regressor_metrics() -> None:
    y_true = np.array([10.0, 20.0, 30.0])
    y_pred = np.array([11.0, 19.0, 31.0])
    m = regressor_metrics(y_true, y_pred)
    assert m["rmse"] == 1.0
    assert m["mae"] == 1.0
    assert 0.9 < m["r2"] <= 1.0


def test_confusion_matrix_dict_two_class() -> None:
    y_true = np.array([0, 0, 1, 1, 1])
    y_pred = np.array([0, 1, 1, 1, 0])
    cm = confusion_matrix_dict(y_true, y_pred)
    assert cm == {"tn": 1, "fp": 1, "fn": 1, "tp": 2}


def test_threshold_helpers() -> None:
    # Explicit thresholds — not defaults — so the test stays honest
    # regardless of the temporary H-6 relaxation of production defaults.
    assert meets_classifier_threshold({"f1": 0.70}, f1_min=0.65) is True
    assert meets_classifier_threshold({"f1": 0.40}, f1_min=0.65) is False
    assert meets_classifier_threshold({"f1": 0.70}, f1_min=0.80) is False

    assert meets_regressor_threshold({"rmse": 20.0, "r2": 0.2}, rmse_max=25.0) is True
    assert meets_regressor_threshold({"rmse": 30.0, "r2": 0.2}, rmse_max=25.0) is False
    assert meets_regressor_threshold({}, rmse_max=25.0) is False


def test_regressor_threshold_blocks_negative_r2_even_when_rmse_passes() -> None:
    """A regressor with R² ≤ 0 is worse than predicting the mean.
    RMSE alone can pass on a low-variance set — guard with an R² floor.
    """
    bad_r2_good_rmse = {"rmse": 10.0, "r2": -0.01}
    assert meets_regressor_threshold(bad_r2_good_rmse, rmse_max=25.0, r2_min=0.0) is False
    assert meets_regressor_threshold({"rmse": 10.0, "r2": 0.0}, r2_min=0.0) is True
    assert meets_regressor_threshold({"rmse": 10.0}, r2_min=0.0) is False  # missing r2 fails


def test_feature_importance_pairs_tree_model() -> None:
    class DummyTree:
        feature_importances_ = np.array([0.1, 0.5, 0.4])

    pairs = feature_importance_pairs(DummyTree(), ["a", "b", "c"])
    assert pairs[0][0] == "b"
    assert pairs[1][0] == "c"
    assert pairs[2][0] == "a"


def test_feature_importance_pairs_non_tree_returns_empty() -> None:
    class NotATree:
        pass

    assert feature_importance_pairs(NotATree(), ["a", "b"]) == []

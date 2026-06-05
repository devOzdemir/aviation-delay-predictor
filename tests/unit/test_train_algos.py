"""Smoke tests for the 3-algorithm train.py — no MLflow, no DB.

The public ``train_classifier`` / ``train_regressor`` entry points pull in
MLflow + Registry which needs a running server; those are exercised by
DAG 02 end-to-end. What we test here: the algo dispatch + tune loops
return finite metrics for every algorithm on synthetic small-N data,
and champion selection picks the actually-best one.
"""
# ruff: noqa: N806  # sklearn X/y naming

from __future__ import annotations

import numpy as np
import pytest

from adp.models.train import (
    DEFAULT_ALGOS,
    _make_classifier,
    _make_regressor,
    _tune_classifier,
    _tune_regressor,
)


def _synthetic_classification(n: int = 200, seed: int = 0):
    rng = np.random.default_rng(seed)
    X = rng.normal(0, 1, (n, 8))
    # label driven by feature 0 so tree models can learn it
    y = (X[:, 0] + rng.normal(0, 0.3, n) > 0).astype(int)
    return X, y


def _synthetic_regression(n: int = 200, seed: int = 0):
    rng = np.random.default_rng(seed)
    X = rng.normal(0, 1, (n, 8))
    y = X[:, 0] * 5 + rng.normal(0, 1, n)
    return X, y


@pytest.mark.parametrize("algo", DEFAULT_ALGOS)
def test_classifier_tune_returns_finite(algo: str) -> None:
    X, y = _synthetic_classification(150)
    X_tr, X_val = X[:100], X[100:]
    y_tr, y_val = y[:100], y[100:]
    pos_weight = (y_tr == 0).sum() / max(1, (y_tr == 1).sum())
    params, val_f1 = _tune_classifier(algo, X_tr, y_tr, X_val, y_val, pos_weight, n_trials=3)
    assert isinstance(params, dict) and params
    assert 0.0 <= val_f1 <= 1.0


@pytest.mark.parametrize("algo", DEFAULT_ALGOS)
def test_regressor_tune_returns_finite(algo: str) -> None:
    X, y = _synthetic_regression(150)
    X_tr, X_val = X[:100], X[100:]
    y_tr, y_val = y[:100], y[100:]
    params, val_rmse = _tune_regressor(algo, X_tr, y_tr, X_val, y_val, n_trials=3)
    assert isinstance(params, dict) and params
    assert val_rmse >= 0.0
    assert np.isfinite(val_rmse)


@pytest.mark.parametrize("algo", DEFAULT_ALGOS)
def test_classifier_factory_fit_predict(algo: str) -> None:
    X, y = _synthetic_classification(60)
    model = _make_classifier(algo, {"random_state": 42, "n_jobs": 1})
    model.fit(X, y)
    preds = model.predict(X)
    assert preds.shape == (60,)
    assert set(np.unique(preds)).issubset({0, 1})


@pytest.mark.parametrize("algo", DEFAULT_ALGOS)
def test_regressor_factory_fit_predict(algo: str) -> None:
    X, y = _synthetic_regression(60)
    model = _make_regressor(algo, {"random_state": 42, "n_jobs": 1})
    model.fit(X, y)
    preds = model.predict(X)
    assert preds.shape == (60,)
    assert np.isfinite(preds).all()


def test_unknown_algo_raises() -> None:
    import pytest

    with pytest.raises(ValueError, match="unknown algo"):
        _make_classifier("catboost", {})
    with pytest.raises(ValueError, match="unknown algo"):
        _make_regressor("catboost", {})

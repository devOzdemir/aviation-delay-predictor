"""Tests for ``src/adp/models/preprocessing.py``."""

from __future__ import annotations

import numpy as np
import pandas as pd

from adp.models.preprocessing import (
    BOOLEAN_FEATURES,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    build_preprocessor,
    feature_columns,
)


def _synthetic_frame(n: int = 10) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    data: dict[str, object] = {}
    for c in NUMERIC_FEATURES:
        data[c] = rng.normal(size=n)
    for c in BOOLEAN_FEATURES:
        data[c] = rng.integers(0, 2, size=n)
    for c in CATEGORICAL_FEATURES:
        data[c] = rng.choice(["a", "b", "c"], size=n)
    return pd.DataFrame(data)


def test_feature_columns_shape() -> None:
    cols = feature_columns()
    assert len(cols) == len(NUMERIC_FEATURES) + len(BOOLEAN_FEATURES) + len(CATEGORICAL_FEATURES)
    # Duplicate check
    assert len(set(cols)) == len(cols)
    # Numerics come before cats (matches ColumnTransformer order)
    assert cols.index(NUMERIC_FEATURES[0]) < cols.index(CATEGORICAL_FEATURES[0])


def test_preprocessor_fit_transform_shape() -> None:
    df = _synthetic_frame(20)
    pre = build_preprocessor()
    out = pre.fit_transform(df[feature_columns()])
    assert out.shape == (20, len(feature_columns()))
    assert not np.isnan(out).any()


def test_preprocessor_handles_missing_numerics() -> None:
    df = _synthetic_frame(20)
    df.loc[0:2, NUMERIC_FEATURES[0]] = np.nan
    pre = build_preprocessor()
    out = pre.fit_transform(df[feature_columns()])
    # Median-imputed → no NaN in output
    assert not np.isnan(out).any()


def test_preprocessor_handles_unknown_category_at_transform() -> None:
    train = _synthetic_frame(20)
    pre = build_preprocessor()
    pre.fit(train[feature_columns()])

    test = _synthetic_frame(5).copy()
    test[CATEGORICAL_FEATURES[0]] = "never_seen"  # category not in training
    out = pre.transform(test[feature_columns()])
    # Unknown → -1 (per OrdinalEncoder config); no crash
    assert out.shape == (5, len(feature_columns()))

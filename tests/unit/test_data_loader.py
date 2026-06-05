"""Tests for ``src/adp/models/data_loader.py``."""
# ruff: noqa: N806  # X/y pair follows sklearn convention

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from adp.models.data_loader import chronological_split


def _series_frame(n: int) -> pd.DataFrame:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    return pd.DataFrame(
        {
            "created_at": [base + timedelta(hours=i) for i in range(n)],
            "value": list(range(n)),
            "is_delayed": [i % 2 for i in range(n)],
            "departure_delay_min": [i for i in range(n)],
        }
    )


def test_chronological_split_preserves_order() -> None:
    df = _series_frame(100)
    split = chronological_split(df)
    # Oldest in train, newest in test
    assert split.train["value"].iloc[0] == 0
    assert split.test["value"].iloc[-1] == 99
    # No overlap
    train_vals = set(split.train["value"])
    val_vals = set(split.val["value"])
    test_vals = set(split.test["value"])
    assert train_vals.isdisjoint(val_vals)
    assert val_vals.isdisjoint(test_vals)
    assert train_vals.isdisjoint(test_vals)


def test_chronological_split_ratios() -> None:
    df = _series_frame(100)
    split = chronological_split(df)
    assert len(split.train) == 70
    assert len(split.val) == 15
    assert len(split.test) == 15


def test_chronological_split_handles_tiny_data() -> None:
    # 10 rows → val and test get at least 1 each, rest go to train
    df = _series_frame(10)
    split = chronological_split(df)
    assert len(split.train) + len(split.val) + len(split.test) == 10
    assert len(split.val) >= 1
    assert len(split.test) >= 1


def test_chronological_split_requires_order_column() -> None:
    df = pd.DataFrame({"value": [1, 2, 3]})
    with pytest.raises(ValueError, match="created_at"):
        chronological_split(df)


def test_chronological_split_rejects_empty() -> None:
    with pytest.raises(ValueError, match="empty"):
        chronological_split(pd.DataFrame({"created_at": []}))


def test_split_xy_returns_feature_subset() -> None:
    df = _series_frame(20)
    # data_loader expects feature columns to exist; simulate with dummy zeros
    from adp.models.preprocessing import feature_columns

    for col in feature_columns():
        df[col] = 0
    split = chronological_split(df)
    X, y = split.X_y("train", "is_delayed")
    assert list(X.columns) == feature_columns()
    assert (y == df.iloc[: len(split.train)]["is_delayed"]).all()

"""Gold feature loader + chronological split.

One entry point: ``load_and_split`` returns a ready-to-train bundle. DAG 02
and the manual trainer both call this so the split logic lives in exactly
one place.
"""
# ruff: noqa: N802  # X_y helper uses sklearn-style capital X

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from adp.models.preprocessing import (
    BOOLEAN_FEATURES,
    TARGET_CLASSIFIER,
    TARGET_REGRESSOR,
    feature_columns,
)

logger = logging.getLogger(__name__)

_ORDER_COL = "created_at"  # Gold insertion time — monotonic


@dataclass(slots=True)
class Split:
    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame

    @property
    def feature_cols(self) -> list[str]:
        return feature_columns()

    def X_y(self, which: str, target: str) -> tuple[pd.DataFrame, pd.Series]:
        """Return ``(X, y)`` for one split (``"train" | "val" | "test"``)."""
        df = getattr(self, which)
        return df[self.feature_cols], df[target]


def load_gold(session, feature_version: str = "v1") -> pd.DataFrame:
    """SELECT the current Gold feature version into a DataFrame.

    Boolean columns are cast to ``int`` so the numeric preprocessor pipeline
    can scale them alongside the other temporal features.
    """
    from sqlalchemy import select

    from adp.db.schema import GoldFeature

    stmt = (
        select(GoldFeature)
        .where(GoldFeature.feature_version == feature_version)
        .order_by(GoldFeature.created_at)
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame()

    records = [
        {c.name: getattr(row, c.name) for c in GoldFeature.__table__.columns} for row in rows
    ]
    df = pd.DataFrame.from_records(records)
    for col in BOOLEAN_FEATURES:
        if col in df.columns:
            df[col] = df[col].astype(int)
    # Classifier target is also a bool → int for scikit-learn
    if TARGET_CLASSIFIER in df.columns:
        df[TARGET_CLASSIFIER] = df[TARGET_CLASSIFIER].astype(int)
    logger.info("load_gold: %d rows, feature_version=%s", len(df), feature_version)
    return df


def chronological_split(
    df: pd.DataFrame,
    val_frac: float = 0.15,
    test_frac: float = 0.15,
) -> Split:
    """Ordered 70/15/15 split — train = oldest, test = newest.

     Random splits leak future patterns (seasons, schedule changes) into the
     training fold so we always split by time even when the dataset is small
    .
    """
    if _ORDER_COL not in df.columns:
        raise ValueError(f"{_ORDER_COL!r} missing — cannot do chronological split")
    if df.empty:
        raise ValueError("cannot split an empty frame")

    ordered = df.sort_values(_ORDER_COL).reset_index(drop=True)
    n = len(ordered)
    n_test = max(1, int(test_frac * n))
    n_val = max(1, int(val_frac * n))
    train_end = max(1, n - n_test - n_val)

    train = ordered.iloc[:train_end]
    val = ordered.iloc[train_end : train_end + n_val]
    test = ordered.iloc[train_end + n_val :]
    logger.info(
        "chronological_split: train=%d val=%d test=%d (total=%d)",
        len(train),
        len(val),
        len(test),
        n,
    )
    return Split(train=train, val=val, test=test)


def load_and_split(session, feature_version: str = "v1") -> Split:
    df = load_gold(session, feature_version=feature_version)
    if df.empty:
        raise RuntimeError(
            f"gold_features is empty for feature_version={feature_version!r} — "
            "run the ingestion DAG at least once before training"
        )
    return chronological_split(df)


def targets() -> tuple[str, str]:
    return TARGET_CLASSIFIER, TARGET_REGRESSOR

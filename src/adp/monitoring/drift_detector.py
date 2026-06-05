"""Population Stability Index (PSI) — feature-level drift detection.

PSI is the standard MLOps signal for "has the feature distribution changed
enough since training that the model might be wrong?" It's scale-invariant,
interpretable, and doesn't need paired labels.

Rule of thumb:
    PSI < 0.10 → no significant shift
    0.10–0.25 → small shift, investigate
    PSI ≥ 0.25 → significant shift, retrain

All functions here are pure — DB fetching belongs to ``trigger.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Epsilon for proportions that would otherwise be 0 — keeps log() + div finite.
_EPS = 1e-4


def compute_psi(
    expected: Sequence[float] | np.ndarray,
    actual: Sequence[float] | np.ndarray,
    bins: int = 10,
) -> float:
    """PSI between ``expected`` (training) and ``actual`` (live) samples.

    Bins are derived from the expected quantiles so the reference is the
    training distribution — a shift in the live data is what moves the needle.
    """
    expected_arr = np.asarray(expected, dtype=float)
    actual_arr = np.asarray(actual, dtype=float)
    if expected_arr.size == 0 or actual_arr.size == 0:
        raise ValueError("compute_psi requires non-empty expected + actual arrays")

    quantiles = np.linspace(0, 1, bins + 1)
    edges = np.quantile(expected_arr, quantiles)
    # Collapse degenerate bins (all-same values) into a single open bin
    edges = np.unique(edges)
    if edges.size < 2:
        edges = np.array([edges[0] - 0.5, edges[0] + 0.5])
    # Open the outer edges so anything outside the training range still bins
    edges[0] = -np.inf
    edges[-1] = np.inf

    expected_counts, _ = np.histogram(expected_arr, bins=edges)
    actual_counts, _ = np.histogram(actual_arr, bins=edges)
    expected_pct = np.clip(expected_counts / expected_arr.size, _EPS, None)
    actual_pct = np.clip(actual_counts / actual_arr.size, _EPS, None)

    psi = np.sum((actual_pct - expected_pct) * np.log(actual_pct / expected_pct))
    return float(psi)


def feature_psi(
    train_df: pd.DataFrame,
    live_df: pd.DataFrame,
    feature_cols: list[str],
    bins: int = 10,
) -> dict[str, float]:
    """PSI for each numeric feature in ``feature_cols``.

    Non-numeric columns are silently skipped with a warning — ordinal
    categoricals should be encoded by the caller (preprocessing is part of
    the training pipeline, not this monitoring path).
    """
    missing = set(feature_cols) - set(train_df.columns) - set(live_df.columns)
    if missing:
        raise KeyError(f"feature columns missing from both frames: {missing}")

    out: dict[str, float] = {}
    for col in feature_cols:
        if col not in train_df.columns or col not in live_df.columns:
            raise KeyError(f"feature column missing: {col}")
        if not pd.api.types.is_numeric_dtype(train_df[col]) or not pd.api.types.is_numeric_dtype(
            live_df[col]
        ):
            logger.warning("feature_psi: skipping non-numeric column %r", col)
            continue
        t = train_df[col].dropna().to_numpy()
        a = live_df[col].dropna().to_numpy()
        if t.size == 0 or a.size == 0:
            logger.warning("feature_psi: %r has empty side after dropna — skipping", col)
            continue
        out[col] = compute_psi(t, a, bins=bins)
    return out


def drift_detected(psi_scores: dict[str, float], threshold: float = 0.25) -> bool:
    """True when **any** feature's PSI crosses ``threshold``.

    Any-crosses-threshold is intentionally conservative: one drifted feature
    is enough to warrant a retrain, even if the overall distribution is
    stable.
    """
    return any(score >= threshold for score in psi_scores.values())

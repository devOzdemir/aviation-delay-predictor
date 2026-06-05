"""Tests for ``src/adp/monitoring/drift_detector.py``."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from adp.monitoring.drift_detector import (
    compute_psi,
    drift_detected,
    feature_psi,
)

# ---------- compute_psi ---------------------------------------------------


def test_psi_identical_distributions_is_near_zero() -> None:
    rng = np.random.default_rng(42)
    x = rng.normal(0, 1, 2000)
    y = rng.normal(0, 1, 2000)
    assert compute_psi(x, y) < 0.05


def test_psi_shifted_mean_detected() -> None:
    rng = np.random.default_rng(42)
    x = rng.normal(0, 1, 2000)
    y = rng.normal(1.5, 1, 2000)  # shifted mean
    psi = compute_psi(x, y)
    # Spec: 0.1 ≤ PSI < 0.25 → small shift; ≥ 0.25 → significant
    assert psi > 0.1


def test_psi_extreme_shift() -> None:
    rng = np.random.default_rng(42)
    x = rng.normal(0, 1, 2000)
    y = rng.normal(5, 0.1, 2000)  # barely overlapping
    assert compute_psi(x, y) > 0.5


def test_psi_small_sample_does_not_crash() -> None:
    # 3 values in each — PSI returns a finite number, not NaN
    result = compute_psi([1.0, 2.0, 3.0], [1.5, 2.5, 3.5])
    assert np.isfinite(result)


def test_psi_zero_bin_handled() -> None:
    # Live distribution with a bin that's empty in training → log(a/0) would
    # explode without epsilon clipping. PSI should stay finite.
    rng = np.random.default_rng(0)
    expected = rng.uniform(0, 1, 500)
    actual = np.concatenate([rng.uniform(0, 0.2, 250), rng.uniform(5, 6, 250)])
    psi = compute_psi(expected, actual, bins=10)
    assert np.isfinite(psi)
    assert psi > 0.5  # dramatic shift


def test_psi_constant_expected_returns_finite() -> None:
    # Degenerate reference (zero variance) — PSI falls through to the single
    # collapsed bin, both sides 100%, result is 0. Not a drift signal, but
    # also not a crash.
    psi = compute_psi([1.0] * 100, [5.0] * 100, bins=5)
    assert np.isfinite(psi)


def test_psi_empty_input_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        compute_psi([], [1.0, 2.0])
    with pytest.raises(ValueError, match="empty"):
        compute_psi([1.0, 2.0], [])


# ---------- feature_psi ---------------------------------------------------


def test_feature_psi_returns_dict_per_feature() -> None:
    rng = np.random.default_rng(0)
    train = pd.DataFrame(
        {
            "a": rng.normal(0, 1, 500),
            "b": rng.normal(10, 2, 500),
            "c": rng.choice(["x", "y", "z"], 500),  # non-numeric skipped
        }
    )
    live = pd.DataFrame(
        {
            "a": rng.normal(0, 1, 200),
            "b": rng.normal(10, 2, 200),
            "c": rng.choice(["x", "y", "z"], 200),
        }
    )
    psi = feature_psi(train, live, ["a", "b"])
    assert set(psi.keys()) == {"a", "b"}
    assert all(v < 0.1 for v in psi.values())


def test_feature_psi_missing_column_raises() -> None:
    df = pd.DataFrame({"a": [1, 2, 3]})
    with pytest.raises(KeyError):
        feature_psi(df, df, ["a", "missing"])


# ---------- drift_detected -----------------------------------------------


def test_drift_detected_above_threshold() -> None:
    assert drift_detected({"feat_a": 0.30, "feat_b": 0.05}) is True


def test_drift_detected_below_threshold() -> None:
    assert drift_detected({"feat_a": 0.10, "feat_b": 0.05}) is False


def test_drift_detected_custom_threshold() -> None:
    scores = {"feat_a": 0.15}
    assert drift_detected(scores, threshold=0.25) is False
    assert drift_detected(scores, threshold=0.10) is True


def test_drift_detected_empty_returns_false() -> None:
    assert drift_detected({}) is False

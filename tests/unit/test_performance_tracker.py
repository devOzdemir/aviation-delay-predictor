"""Smoke tests for DQ + live-accuracy against a fake session-like object.

The heavy SQL paths are verified integration-style (manual run against
the live DB). Here we verify summary shape, threshold logic, and the
evaluator math on stub sessions.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from adp.monitoring.performance_tracker import (
    compute_live_accuracy,
    run_data_quality_check,
)


class FakeSession:
    """Returns pre-seeded scalars in call order so we don't need a real DB."""

    def __init__(self, values: list[int]) -> None:
        self._values = iter(values)

    def execute(self, _stmt: Any) -> Any:
        m = MagicMock()
        m.scalar_one.return_value = next(self._values)
        return m


def test_dq_all_green() -> None:
    # [silver_total, silver_with_iata, bronze_null, gold_growth]
    session = FakeSession([100, 98, 0, 5])
    out = run_data_quality_check(session)
    assert out["iata_rate"] == 0.98
    assert out["iata_rate_ok"] is True
    assert out["bronze_null_flight_numbers"] == 0
    assert out["gold_growth_48h"] == 5
    assert out["gold_growth_ok"] is True


def test_dq_iata_below_threshold() -> None:
    session = FakeSession([100, 85, 0, 5])
    out = run_data_quality_check(session)
    assert out["iata_rate"] == 0.85
    assert out["iata_rate_ok"] is False


def test_dq_gold_not_growing_warns() -> None:
    session = FakeSession([50, 50, 0, 0])
    out = run_data_quality_check(session)
    assert out["gold_growth_ok"] is False
    assert out["gold_growth_48h"] == 0


def test_dq_empty_silver_does_not_divide_by_zero() -> None:
    session = FakeSession([0, 0, 0, 10])
    out = run_data_quality_check(session)
    assert out["iata_rate"] == 1.0
    assert out["iata_rate_ok"] is True


# ---------- compute_live_accuracy ----------------------------------------


class FakePredRow:
    def __init__(
        self,
        actual_is_delayed: bool,
        delay_probability: float,
        predicted_delay_min: int | None,
        actual_delay_min: int,
    ) -> None:
        self.actual_is_delayed = actual_is_delayed
        self.delay_probability = delay_probability
        self.predicted_delay_min = predicted_delay_min
        self.actual_delay_min = actual_delay_min


class FakeRowsSession:
    """Session stub that returns a fixed list of rows from select().scalars().all()."""

    def __init__(self, rows: list[FakePredRow]) -> None:
        self._rows = rows

    def execute(self, _stmt: Any) -> Any:
        mm = MagicMock()
        mm.scalars.return_value.all.return_value = self._rows
        return mm


def test_live_accuracy_empty_rows() -> None:
    out = compute_live_accuracy(FakeRowsSession([]))
    assert out == {"n": 0, "classifier": None, "regressor": None}


def test_live_accuracy_perfect_predictions() -> None:
    rows = [
        FakePredRow(
            actual_is_delayed=True,
            delay_probability=0.9,
            predicted_delay_min=30,
            actual_delay_min=30,
        ),
        FakePredRow(
            actual_is_delayed=False,
            delay_probability=0.1,
            predicted_delay_min=5,
            actual_delay_min=5,
        ),
        FakePredRow(
            actual_is_delayed=True,
            delay_probability=0.8,
            predicted_delay_min=40,
            actual_delay_min=40,
        ),
    ]
    out = compute_live_accuracy(FakeRowsSession(rows))
    assert out["n"] == 3
    assert out["classifier"]["f1"] == 1.0
    assert out["regressor"]["rmse"] == 0.0


def test_live_accuracy_regressor_none_when_no_predicted_delay() -> None:
    # Predictions saved without predicted_delay_min (classifier-only batch)
    rows = [
        FakePredRow(
            actual_is_delayed=True,
            delay_probability=0.7,
            predicted_delay_min=None,
            actual_delay_min=30,
        ),
    ]
    out = compute_live_accuracy(FakeRowsSession(rows))
    assert out["n"] == 1
    assert out["regressor"] is None
    assert out["classifier"] is not None

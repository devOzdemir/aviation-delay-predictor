"""Tests for ``src/adp/utils/config_loader.py``."""

from __future__ import annotations

from pathlib import Path

import pytest

from adp.utils import config_loader


@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every test gets its own config file + fresh cache."""
    monkeypatch.setenv("CONFIG_PATH", str(tmp_path / "config.yaml"))
    config_loader.reload_config()
    yield
    config_loader.reload_config()


def _write_config(tmp_path: Path, body: str) -> None:
    (tmp_path / "config.yaml").write_text(body, encoding="utf-8")


def test_load_monitoring_defaults_when_missing(tmp_path: Path) -> None:
    _write_config(tmp_path, "api:\n  dummy: 1\n")
    got = config_loader.load_monitoring()
    assert got["psi_threshold"] == 0.25
    assert got["cooldown_minutes"] == 30
    assert got["dag_id"] == "02_adp_training_pipeline"


def test_load_monitoring_from_file(tmp_path: Path) -> None:
    _write_config(
        tmp_path,
        """
monitoring:
  drift:
    psi_threshold: 0.10
    min_live_predictions: 25
  retrain_trigger:
    cooldown_minutes: 60
""",
    )
    got = config_loader.load_monitoring()
    assert got["psi_threshold"] == 0.10
    assert got["min_live_predictions"] == 25
    assert got["cooldown_minutes"] == 60
    # Unspecified keys still get their defaults
    assert got["accuracy_window_days"] == 7


def test_missing_file_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONFIG_PATH", str(tmp_path / "does-not-exist.yaml"))
    config_loader.reload_config()
    with pytest.raises(FileNotFoundError):
        config_loader.load_config()

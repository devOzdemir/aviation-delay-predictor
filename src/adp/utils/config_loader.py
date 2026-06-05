"""Thin YAML loader — lets other modules read ``configs/config.yaml`` without
knowing about the file path.

The config file is mounted at ``/opt/{service}/configs/config.yaml`` inside
each container (see `docker-compose.yml`). ``CONFIG_PATH`` env var overrides.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_DEFAULT_PATHS = (
    Path("/opt/airflow/configs/config.yaml"),
    Path("/opt/api/configs/config.yaml"),
    Path("configs/config.yaml"),
)


def _candidate_paths() -> list[Path]:
    env_path = os.environ.get("CONFIG_PATH", "").strip()
    # When CONFIG_PATH is set explicitly, use only it — otherwise fall back
    # to the well-known container / repo-root locations.
    if env_path:
        return [Path(env_path)]
    return list(_DEFAULT_PATHS)


@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    for p in _candidate_paths():
        if p.is_file():
            return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    raise FileNotFoundError(
        "config.yaml not found — set CONFIG_PATH or mount configs/ into the container"
    )


def load_config() -> dict[str, Any]:
    """Full config dict."""
    return _load()


def load_section(name: str) -> dict[str, Any]:
    """Single top-level section, or empty dict if missing."""
    return _load().get(name, {}) or {}


def load_monitoring() -> dict[str, Any]:
    """Shortcut for the ``monitoring`` section with flat defaults.

    Callers don't need to handle missing sub-keys — every monitoring
    knob has a documented default here that matches ``config.yaml``.
    """
    raw = load_section("monitoring")
    drift = raw.get("drift", {}) or {}
    retrain = raw.get("retrain_trigger", {}) or {}
    perf = raw.get("performance", {}) or {}
    return {
        "psi_threshold": float(drift.get("psi_threshold", 0.25)),
        "live_window_days": int(drift.get("live_window_days", 7)),
        "min_train_rows": int(drift.get("min_train_rows", 50)),
        "min_live_predictions": int(drift.get("min_live_predictions", 50)),
        "cooldown_minutes": int(retrain.get("cooldown_minutes", 30)),
        "dag_id": str(retrain.get("dag_id", "02_adp_training_pipeline")),
        "backfill_window_days": int(perf.get("backfill_window_days", 7)),
        "accuracy_window_days": int(perf.get("accuracy_window_days", 7)),
    }


def reload_config() -> None:
    """Clear the cache — useful when configs are hot-edited during tests."""
    _load.cache_clear()

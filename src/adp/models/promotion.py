"""Production-beats promotion strategy for the classifier.

Scans Staging versions of ``adp-delay-classifier``, picks the highest-F1
model that passes quality filters, and promotes it to Production only if
it beats the current Production F1. If no candidate is strictly better,
the registry is untouched.

The static ``F1 >= 0.50`` gate in ``evaluate.py`` is too strict for the
real class imbalance (~9% positive) so the actual autonomy lever is this
"production-beats" check. Called from DAG 02 (after ``training_summary``)
or manually via ``scripts/promote_best_classifier.py``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

MODEL_NAME = "adp-delay-classifier"
MIN_TEST_N = 1000  # statistically meaningful test floor
MIN_ROC_AUC = 0.60  # require above-random class separation


@dataclass
class _VersionInfo:
    version: int
    stage: str
    f1: float
    roc_auc: float
    precision: float
    recall: float
    test_n: int


def _metrics(client, run_id: str) -> dict | None:
    try:
        m = client.get_run(run_id).data.metrics
        cm_n = int(m.get("cm_tp", 0) + m.get("cm_tn", 0) + m.get("cm_fp", 0) + m.get("cm_fn", 0))
        return {
            "f1": float(m.get("f1", 0)),
            "roc_auc": float(m.get("roc_auc", 0)),
            "precision": float(m.get("precision", 0)),
            "recall": float(m.get("recall", 0)),
            "test_n": cm_n,
        }
    except Exception as exc:  # pragma: no cover — network/MLflow flake
        logger.warning("metrics fetch failed for run %s: %s", run_id, exc)
        return None


def _staging_candidates(client) -> list[_VersionInfo]:
    out: list[_VersionInfo] = []
    for v in client.search_model_versions(f"name='{MODEL_NAME}'"):
        if v.current_stage != "Staging":
            continue
        m = _metrics(client, v.run_id)
        if m is None:
            continue
        if m["test_n"] < MIN_TEST_N or m["roc_auc"] < MIN_ROC_AUC:
            continue
        out.append(_VersionInfo(version=int(v.version), stage=v.current_stage, **m))
    return out


def _production_version(client) -> _VersionInfo | None:
    for v in client.search_model_versions(f"name='{MODEL_NAME}'"):
        if v.current_stage == "Production":
            m = _metrics(client, v.run_id)
            if m is None:
                return None
            return _VersionInfo(version=int(v.version), stage=v.current_stage, **m)
    return None


def promote_best_classifier(dry_run: bool = False) -> dict:
    """Promote the best Staging classifier if it beats current Production.

    Returns a decision dict (suitable for XCom / logs / future audit).
    """
    from mlflow.tracking import MlflowClient

    client = MlflowClient()
    candidates = _staging_candidates(client)
    current = _production_version(client)

    result: dict = {
        "model": MODEL_NAME,
        "candidate_count": len(candidates),
        "current_production": current.version if current else None,
        "current_f1": current.f1 if current else None,
    }

    if not candidates:
        result["decision"] = "no_candidates"
        logger.info("no staging candidate passes quality bar")
        return result

    best = max(candidates, key=lambda v: v.f1)
    result["best_candidate"] = best.version
    result["best_f1"] = best.f1

    if current is not None and best.f1 <= current.f1:
        result["decision"] = "no_improvement"
        logger.info(
            "no promotion: best=v%d F1=%.4f ≤ prod=v%d F1=%.4f",
            best.version,
            best.f1,
            current.version,
            current.f1,
        )
        return result

    if dry_run:
        result["decision"] = "dry_run_would_promote"
        logger.info("[dry-run] would promote v%d → Production", best.version)
        return result

    client.transition_model_version_stage(
        name=MODEL_NAME,
        version=str(best.version),
        stage="Production",
        archive_existing_versions=True,
    )
    result["decision"] = "promoted"
    result["delta_f1"] = best.f1 - (current.f1 if current else 0)
    logger.info("promoted v%d → Production (ΔF1 = +%.4f)", best.version, result["delta_f1"])
    return result

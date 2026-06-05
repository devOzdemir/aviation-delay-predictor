"""Promote the best-performing classifier from Staging to Production.

Scans all Staging versions of ``adp-delay-classifier``, applies a quality filter
(min test set size + min ROC-AUC), and promotes the one with the highest F1.

If a Production version already exists with F1 ≥ candidate, no change is made.

The script is **idempotent and safe**:
  - dry-run with ``--dry-run`` to preview the decision
  - skip when no candidate beats production
  - auto-archive the previous Production on promotion

Usage:
  # check what would happen
  docker exec adp-api-1 python /app/scripts/promote_best_classifier.py --dry-run

  # actually promote
  docker exec adp-api-1 python /app/scripts/promote_best_classifier.py

Scheduling options:
  - run after DAG 02 finishes (Airflow PythonOperator)
  - daily cron on EC2 host
  - manual review (sprint retro)
"""

from __future__ import annotations

import argparse
import logging
import sys

from mlflow.tracking import MlflowClient

MODEL_NAME = "adp-delay-classifier"
MIN_TEST_N = 1000  # exclude small/early test sets (statistical floor)
MIN_ROC_AUC = 0.60  # exclude models that don't separate classes
MIN_F1_IMPROVEMENT = 0.0  # require strict improvement over current Production


def _metrics(client: MlflowClient, run_id: str) -> dict[str, float] | None:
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
    except Exception as exc:
        logging.warning("metrics fetch failed: %s", exc)
        return None


def _candidates(client: MlflowClient) -> list[dict]:
    out = []
    for v in client.search_model_versions(f"name='{MODEL_NAME}'"):
        if v.current_stage != "Staging":
            continue
        m = _metrics(client, v.run_id)
        if m is None:
            continue
        if m["test_n"] < MIN_TEST_N or m["roc_auc"] < MIN_ROC_AUC:
            continue
        out.append({"version": int(v.version), **m})
    return out


def _production(client: MlflowClient) -> dict | None:
    for v in client.search_model_versions(f"name='{MODEL_NAME}'"):
        if v.current_stage == "Production":
            m = _metrics(client, v.run_id)
            if m is None:
                return None
            return {"version": int(v.version), **m}
    return None


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--dry-run", action="store_true", help="Print decision; do not change any model stage."
    )
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    log = logging.getLogger(__name__)

    client = MlflowClient()

    candidates = _candidates(client)
    if not candidates:
        log.info(
            "No staging candidates pass quality bar (test_n≥%d, roc_auc≥%.2f).",
            MIN_TEST_N,
            MIN_ROC_AUC,
        )
        return 0

    best = max(candidates, key=lambda c: c["f1"])
    log.info(
        "Best staging candidate: v%d  F1=%.4f  ROC=%.4f  P=%.3f  R=%.3f  test_n=%d",
        best["version"],
        best["f1"],
        best["roc_auc"],
        best["precision"],
        best["recall"],
        best["test_n"],
    )

    current = _production(client)
    if current is not None:
        log.info(
            "Current Production:    v%d  F1=%.4f  ROC=%.4f  P=%.3f  R=%.3f  test_n=%d",
            current["version"],
            current["f1"],
            current["roc_auc"],
            current["precision"],
            current["recall"],
            current["test_n"],
        )
        if best["f1"] <= current["f1"] + MIN_F1_IMPROVEMENT:
            log.info("No promotion: production already at or above candidate F1.")
            return 0
        delta = best["f1"] - current["f1"]
        log.info("Improvement: ΔF1 = +%.4f", delta)

    if args.dry_run:
        log.info(
            "[dry-run] Would promote v%d → Production (auto-archive existing).", best["version"]
        )
        return 0

    client.transition_model_version_stage(
        name=MODEL_NAME,
        version=str(best["version"]),
        stage="Production",
        archive_existing_versions=True,
    )
    prev = f"v{current['version']}" if current else "N/A"
    log.info("✓ Promoted v%d → Production (previous %s archived).", best["version"], prev)
    return 0


if __name__ == "__main__":
    sys.exit(main())

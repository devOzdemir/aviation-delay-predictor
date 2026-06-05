"""DAG 02 — Training Pipeline.

Runs daily (and on-demand when drift triggers it via REST). Loads
``gold_features``, trains the classifier and regressor in parallel,
logs to MLflow with Staging/Production auto-promotion, emits a
summary.

"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

import pendulum
from airflow.sdk import Variable, dag, task

logger = logging.getLogger(__name__)


@dag(
    dag_id="02_adp_training_pipeline",
    description="Daily retrain: load_gold → train_clf || train_reg → summary",
    start_date=pendulum.datetime(2026, 4, 19, tz="Europe/Istanbul"),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "adp",
        "retries": 1,
        "retry_delay": timedelta(minutes=3),
        "depends_on_past": False,
    },
    tags=["adp", "training", "mlflow"],
)
def training_pipeline():
    @task
    def load_gold_stats() -> dict:
        """Emit Gold table stats as an XCom so the summary + MLflow have it."""
        from adp.db.connector import get_session
        from adp.models.data_loader import load_gold

        with get_session() as session:
            df = load_gold(session, feature_version="v1")
        delayed = int(df["is_delayed"].sum()) if not df.empty else 0
        stats = {
            "rows": len(df),
            "delayed": delayed,
            "delayed_ratio": round(delayed / len(df), 4) if len(df) else 0.0,
            "feature_version": "v1",
        }
        logger.info("load_gold_stats: %s", stats)
        return stats

    @task(retries=0)
    def train_classifier_task(stats: dict) -> dict:
        """Fit + log + register the classifier. Auto-promotion lives inside."""
        from adp.db.connector import get_session
        from adp.models.data_loader import load_and_split
        from adp.models.train import configure_mlflow, train_classifier

        if stats["rows"] < 10:
            logger.warning("train_classifier: only %d rows — skipping", stats["rows"])
            return {"skipped": True, "reason": "insufficient_data"}

        configure_mlflow()
        with get_session() as session:
            split = load_and_split(session, feature_version="v1")
        trials = int(Variable.get("training_trials", default=20))
        result = train_classifier(split, n_trials=trials)
        return {
            "skipped": False,
            "run_id": result.run_id,
            "version": result.registry_version,
            "stage": result.stage,
            "metrics": result.test_metrics,
        }

    @task(retries=0)
    def train_regressor_task(stats: dict) -> dict:
        from adp.db.connector import get_session
        from adp.models.data_loader import load_and_split
        from adp.models.train import configure_mlflow, train_regressor

        if stats["rows"] < 10:
            logger.warning("train_regressor: only %d rows — skipping", stats["rows"])
            return {"skipped": True, "reason": "insufficient_data"}

        configure_mlflow()
        with get_session() as session:
            split = load_and_split(session, feature_version="v1")
        trials = int(Variable.get("training_trials", default=20))
        result = train_regressor(split, n_trials=trials)
        return {
            "skipped": False,
            "run_id": result.run_id,
            "version": result.registry_version,
            "stage": result.stage,
            "metrics": result.test_metrics,
        }

    @task(trigger_rule="all_done")
    def training_summary(stats: dict, clf_result: dict | None, reg_result: dict | None) -> dict:
        summary = {
            "gold_stats": stats,
            "classifier": clf_result,
            "regressor": reg_result,
        }
        logger.info("training_summary:\n%s", json.dumps(summary, indent=2, default=str))
        return summary

    @task(trigger_rule="all_done", retries=1)
    def promote_best_classifier_task(summary: dict) -> dict:
        """Production-beats promotion: promote highest-F1 Staging if it beats current Production.

        Non-critical: errors are swallowed so a failure here cannot block the
        DAG. The static F1≥0.50 gate in train.py is unreachable on our
        imbalanced production data, so this task is the actual autonomy lever.
        """
        try:
            from adp.models.promotion import promote_best_classifier

            result = promote_best_classifier(dry_run=False)
            logger.info("promote_best_classifier: %s", result)
            return result
        except Exception as exc:  # pragma: no cover — defensive
            logger.exception("promote_best_classifier failed (non-critical): %s", exc)
            return {"error": str(exc), "skipped": True}

    stats = load_gold_stats()
    clf = train_classifier_task(stats)
    reg = train_regressor_task(stats)
    summary = training_summary(stats, clf, reg)
    promote_best_classifier_task(summary)


training_pipeline()

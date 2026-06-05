"""Manual training entry point (invoked via ``make train``).

Reads gold_features from Postgres, trains classifier + regressor with
Optuna, logs everything to MLflow, and registers the runs to the live
Registry (``adp-delay-classifier`` / ``adp-delay-regressor``).

Usage from repo root:

    set -a && source .env && set +a
    DATABASE_URL="postgresql+psycopg2://$POSTGRES_USER:$POSTGRES_PASSWORD@\\
localhost:$POSTGRES_PORT/$POSTGRES_DB" \\
    uv run python scripts/run_training.py --trials 20

Auto-promotion is threshold-gated. With tiny data this
first run typically lands in Staging — that's fine: ``model_loader.py``
falls back to Staging so ``/predict/live`` starts returning 200 anyway.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from adp.db.connector import get_session
from adp.models.data_loader import load_and_split
from adp.models.train import configure_mlflow, train_classifier, train_regressor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("adp.train")


def main() -> int:
    parser = argparse.ArgumentParser(description="Train live delay models from gold_features")
    parser.add_argument("--feature-version", default="v1")
    parser.add_argument(
        "--trials",
        type=int,
        default=50,
        help="Optuna trials per task (classifier + regressor)",
    )
    parser.add_argument("--skip-classifier", action="store_true", help="Only train the regressor")
    parser.add_argument("--skip-regressor", action="store_true", help="Only train the classifier")
    args = parser.parse_args()

    configure_mlflow()

    with get_session() as session:
        split = load_and_split(session, feature_version=args.feature_version)

    log.info(
        "dataset: train=%d val=%d test=%d",
        len(split.train),
        len(split.val),
        len(split.test),
    )

    result: dict[str, object] = {}
    if not args.skip_classifier:
        clf = train_classifier(split, n_trials=args.trials)
        result["classifier"] = {
            "run_id": clf.run_id,
            "version": clf.registry_version,
            "stage": clf.stage,
            "metrics": clf.test_metrics,
        }
    if not args.skip_regressor:
        reg = train_regressor(split, n_trials=args.trials)
        result["regressor"] = {
            "run_id": reg.run_id,
            "version": reg.registry_version,
            "stage": reg.stage,
            "metrics": reg.test_metrics,
        }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""3-algorithm training with Optuna + MLflow.

One public call per task:
    train_classifier(split, n_trials=..., algos=("xgb","lgb","rf")) -> RunResult
    train_regressor(split, n_trials=..., algos=("xgb","lgb","rf")) -> RunResult

Each algorithm gets its own Optuna study. The algorithm with the best
validation metric becomes the champion — it's re-fitted on train+val,
evaluated on test, logged to MLflow with an ``algorithm`` tag, registered
and auto-promoted through metric gates.

If the threshold is missed the run lands in Staging. `model_loader.py`
falls back to Staging so the API stays green on first runs.
"""
# ruff: noqa: N803, N806  # X_train / X_val follow sklearn convention

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

import mlflow
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from mlflow.models.signature import infer_signature
from mlflow.tracking import MlflowClient
from optuna import Trial, create_study
from optuna.logging import WARNING as OPTUNA_WARNING
from optuna.logging import set_verbosity
from optuna.samplers import TPESampler
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import f1_score, mean_squared_error
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier, XGBRegressor

from adp.models.data_loader import Split
from adp.models.evaluate import (
    classifier_metrics,
    confusion_matrix_dict,
    feature_importance_pairs,
    meets_classifier_threshold,
    meets_regressor_threshold,
    regressor_metrics,
)
from adp.models.preprocessing import (
    TARGET_CLASSIFIER,
    TARGET_REGRESSOR,
    build_preprocessor,
    feature_columns,
)

logger = logging.getLogger(__name__)

RANDOM_STATE = 42

CLASSIFIER_REGISTRY_NAME = "adp-delay-classifier"
REGRESSOR_REGISTRY_NAME = "adp-delay-regressor"
CLASSIFIER_EXPERIMENT = "adp_delay_classifier"
REGRESSOR_EXPERIMENT = "adp_delay_regressor"

DEFAULT_ALGOS: tuple[str, ...] = ("xgb", "lgb", "rf")


@dataclass(slots=True)
class RunResult:
    run_id: str
    registry_version: str | None
    stage: str  # "Production" | "Staging" | "Skipped"
    algorithm: str  # champion algo (xgb | lgb | rf)
    test_metrics: dict[str, float]


# ---------- Algorithm dispatch -------------------------------------------


def _classifier_params(algo: str, trial: Trial, pos_weight: float) -> dict[str, Any]:
    """Per-algo Optuna search space. Tree-based all three."""
    if algo == "xgb":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "max_depth": trial.suggest_int("max_depth", 3, 8),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "scale_pos_weight": trial.suggest_float(
                "scale_pos_weight",
                max(0.5, pos_weight * 0.5),
                max(1.0, pos_weight * 1.5),
            ),
            "min_child_weight": trial.suggest_int("min_child_weight", 1, 10),
            "tree_method": "hist",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
            "eval_metric": "logloss",
        }
    if algo == "lgb":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "num_leaves": trial.suggest_int("num_leaves", 8, 63),
            "max_depth": trial.suggest_int("max_depth", 3, 10),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "min_child_samples": trial.suggest_int("min_child_samples", 2, 20),
            "is_unbalance": True,
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
            "verbose": -1,
        }
    if algo == "rf":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "max_depth": trial.suggest_int("max_depth", 3, 20),
            "min_samples_split": trial.suggest_int("min_samples_split", 2, 10),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 5),
            "class_weight": "balanced",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
        }
    raise ValueError(f"unknown algo: {algo!r}")


def _regressor_params(algo: str, trial: Trial) -> dict[str, Any]:
    if algo == "xgb":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "max_depth": trial.suggest_int("max_depth", 3, 8),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "tree_method": "hist",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
        }
    if algo == "lgb":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "num_leaves": trial.suggest_int("num_leaves", 8, 63),
            "max_depth": trial.suggest_int("max_depth", 3, 10),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "min_child_samples": trial.suggest_int("min_child_samples", 2, 20),
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
            "verbose": -1,
        }
    if algo == "rf":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "max_depth": trial.suggest_int("max_depth", 3, 20),
            "min_samples_split": trial.suggest_int("min_samples_split", 2, 10),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 5),
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
        }
    raise ValueError(f"unknown algo: {algo!r}")


def _make_classifier(algo: str, params: dict[str, Any]):
    if algo == "xgb":
        return XGBClassifier(**params)
    if algo == "lgb":
        return LGBMClassifier(**params)
    if algo == "rf":
        return RandomForestClassifier(**params)
    raise ValueError(f"unknown algo: {algo!r}")


def _make_regressor(algo: str, params: dict[str, Any]):
    if algo == "xgb":
        return XGBRegressor(**params)
    if algo == "lgb":
        return LGBMRegressor(**params)
    if algo == "rf":
        return RandomForestRegressor(**params)
    raise ValueError(f"unknown algo: {algo!r}")


# ---------- Per-algo Optuna studies --------------------------------------


def _tune_classifier(
    algo: str, X_tr, y_tr, X_val, y_val, pos_weight: float, n_trials: int
) -> tuple[dict[str, Any], float]:
    def objective(trial: Trial) -> float:
        params = _classifier_params(algo, trial, pos_weight)
        model = _make_classifier(algo, params)
        model.fit(X_tr, y_tr)
        return float(f1_score(y_val, model.predict(X_val), zero_division=0))

    study = create_study(direction="maximize", sampler=TPESampler(seed=RANDOM_STATE))
    study.optimize(objective, n_trials=n_trials)
    best_params = study.best_params | _fixed_clf_params(algo, pos_weight)
    return best_params, float(study.best_value)


def _tune_regressor(
    algo: str, X_tr, y_tr, X_val, y_val, n_trials: int
) -> tuple[dict[str, Any], float]:
    def objective(trial: Trial) -> float:
        params = _regressor_params(algo, trial)
        model = _make_regressor(algo, params)
        model.fit(X_tr, y_tr)
        rmse = float(np.sqrt(mean_squared_error(y_val, model.predict(X_val))))
        return rmse

    study = create_study(direction="minimize", sampler=TPESampler(seed=RANDOM_STATE))
    study.optimize(objective, n_trials=n_trials)
    best_params = study.best_params | _fixed_reg_params(algo)
    return best_params, float(study.best_value)


def _fixed_clf_params(algo: str, pos_weight: float) -> dict[str, Any]:
    """Constant per-algo params not sampled by Optuna.

    Merged back onto ``study.best_params`` at fit time so the final
    model carries tree_method / eval_metric / class_weight / etc.
    """
    if algo == "xgb":
        return {
            "tree_method": "hist",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
            "eval_metric": "logloss",
        }
    if algo == "lgb":
        return {"is_unbalance": True, "random_state": RANDOM_STATE, "n_jobs": -1, "verbose": -1}
    if algo == "rf":
        return {"class_weight": "balanced", "random_state": RANDOM_STATE, "n_jobs": -1}
    return {}


def _fixed_reg_params(algo: str) -> dict[str, Any]:
    if algo == "xgb":
        return {"tree_method": "hist", "random_state": RANDOM_STATE, "n_jobs": -1}
    if algo == "lgb":
        return {"random_state": RANDOM_STATE, "n_jobs": -1, "verbose": -1}
    if algo == "rf":
        return {"random_state": RANDOM_STATE, "n_jobs": -1}
    return {}


# ---------- Public entry points ------------------------------------------


def train_classifier(
    split: Split,
    n_trials: int = 50,
    algos: tuple[str, ...] = DEFAULT_ALGOS,
) -> RunResult:
    """Tune every algorithm in ``algos``, pick champion by val F1, register."""
    set_verbosity(OPTUNA_WARNING)
    X_tr, y_tr = split.X_y("train", TARGET_CLASSIFIER)
    X_val, y_val = split.X_y("val", TARGET_CLASSIFIER)
    X_te, y_te = split.X_y("test", TARGET_CLASSIFIER)

    preprocessor = build_preprocessor()
    X_tr_p = preprocessor.fit_transform(X_tr)
    X_val_p = preprocessor.transform(X_val)
    X_te_p = preprocessor.transform(X_te)

    pos_weight = _pos_weight(y_tr)
    logger.info(
        "classifier: %d train / %d val / %d test — pos_weight=%.2f — algos=%s",
        len(y_tr),
        len(y_val),
        len(y_te),
        pos_weight,
        algos,
    )

    # Per-algo tune, record val F1
    per_algo: dict[str, tuple[dict[str, Any], float]] = {}
    for algo in algos:
        params, val_f1 = _tune_classifier(
            algo, X_tr_p, y_tr.values, X_val_p, y_val.values, pos_weight, n_trials
        )
        per_algo[algo] = (params, val_f1)
        logger.info("classifier tune: %s val_f1=%.4f", algo, val_f1)

    champion_algo = max(per_algo, key=lambda a: per_algo[a][1])
    champion_params, champion_val_f1 = per_algo[champion_algo]
    logger.info("classifier champion: %s (val_f1=%.4f)", champion_algo, champion_val_f1)

    mlflow.set_experiment(CLASSIFIER_EXPERIMENT)
    with mlflow.start_run(run_name=f"{champion_algo}_tuned") as run:
        model = _make_classifier(champion_algo, champion_params)
        model.fit(np.vstack([X_tr_p, X_val_p]), np.concatenate([y_tr.values, y_val.values]))

        full_pipeline = Pipeline([("pre", preprocessor), ("model", model)])
        y_pred = model.predict(X_te_p)
        y_proba = _predict_proba(model, X_te_p)

        metrics = classifier_metrics(y_te.values, y_pred, y_proba)
        metrics.update(
            {f"cm_{k}": v for k, v in confusion_matrix_dict(y_te.values, y_pred).items()}
        )
        for algo, (_, val_f1) in per_algo.items():
            metrics[f"val_f1_{algo}"] = round(val_f1, 4)

        mlflow.set_tag("algorithm", champion_algo)
        mlflow.log_params({k: v for k, v in champion_params.items() if not callable(v)})
        mlflow.log_params(
            {
                "algorithm": champion_algo,
                "algos_compared": ",".join(algos),
                "n_train": len(y_tr),
                "n_val": len(y_val),
                "n_test": len(y_te),
                "feature_count": len(feature_columns()),
                "pos_weight_scan": round(pos_weight, 3),
            }
        )
        mlflow.log_metrics(metrics)

        importance_rows = feature_importance_pairs(model, feature_columns())
        if importance_rows:
            fi_df = pd.DataFrame(importance_rows, columns=["feature", "importance"])
            mlflow.log_text(fi_df.to_csv(index=False), "feature_importance.csv")

        signature = infer_signature(X_tr.head(5), full_pipeline.predict(X_tr.head(5)))
        mlflow.sklearn.log_model(sk_model=full_pipeline, artifact_path="model", signature=signature)
        run_id = run.info.run_id
        logger.info("classifier %s run %s — test: %s", champion_algo, run_id[:8], metrics)

    version, stage = _register(
        run_id, CLASSIFIER_REGISTRY_NAME, promote=meets_classifier_threshold(metrics)
    )
    return RunResult(
        run_id=run_id,
        registry_version=version,
        stage=stage,
        algorithm=champion_algo,
        test_metrics=metrics,
    )


def train_regressor(
    split: Split,
    n_trials: int = 50,
    algos: tuple[str, ...] = DEFAULT_ALGOS,
) -> RunResult:
    """Tune every algorithm in ``algos``, pick champion by val RMSE, register."""
    set_verbosity(OPTUNA_WARNING)
    X_tr, y_tr = split.X_y("train", TARGET_REGRESSOR)
    X_val, y_val = split.X_y("val", TARGET_REGRESSOR)
    X_te, y_te = split.X_y("test", TARGET_REGRESSOR)

    preprocessor = build_preprocessor()
    X_tr_p = preprocessor.fit_transform(X_tr)
    X_val_p = preprocessor.transform(X_val)
    X_te_p = preprocessor.transform(X_te)

    logger.info(
        "regressor: %d train / %d val / %d test — algos=%s",
        len(y_tr),
        len(y_val),
        len(y_te),
        algos,
    )

    per_algo: dict[str, tuple[dict[str, Any], float]] = {}
    for algo in algos:
        params, val_rmse = _tune_regressor(
            algo, X_tr_p, y_tr.values, X_val_p, y_val.values, n_trials
        )
        per_algo[algo] = (params, val_rmse)
        logger.info("regressor tune: %s val_rmse=%.2f", algo, val_rmse)

    champion_algo = min(per_algo, key=lambda a: per_algo[a][1])
    champion_params, champion_val_rmse = per_algo[champion_algo]
    logger.info("regressor champion: %s (val_rmse=%.2f)", champion_algo, champion_val_rmse)

    mlflow.set_experiment(REGRESSOR_EXPERIMENT)
    with mlflow.start_run(run_name=f"{champion_algo}_tuned") as run:
        model = _make_regressor(champion_algo, champion_params)
        model.fit(np.vstack([X_tr_p, X_val_p]), np.concatenate([y_tr.values, y_val.values]))

        full_pipeline = Pipeline([("pre", preprocessor), ("model", model)])
        y_pred = model.predict(X_te_p)
        metrics = regressor_metrics(y_te.values, y_pred)
        for algo, (_, val_rmse) in per_algo.items():
            metrics[f"val_rmse_{algo}"] = round(val_rmse, 4)

        mlflow.set_tag("algorithm", champion_algo)
        mlflow.log_params({k: v for k, v in champion_params.items() if not callable(v)})
        mlflow.log_params(
            {
                "algorithm": champion_algo,
                "algos_compared": ",".join(algos),
                "n_train": len(y_tr),
                "n_val": len(y_val),
                "n_test": len(y_te),
                "feature_count": len(feature_columns()),
            }
        )
        mlflow.log_metrics(metrics)

        importance_rows = feature_importance_pairs(model, feature_columns())
        if importance_rows:
            fi_df = pd.DataFrame(importance_rows, columns=["feature", "importance"])
            mlflow.log_text(fi_df.to_csv(index=False), "feature_importance.csv")

        signature = infer_signature(X_tr.head(5), full_pipeline.predict(X_tr.head(5)))
        mlflow.sklearn.log_model(sk_model=full_pipeline, artifact_path="model", signature=signature)
        run_id = run.info.run_id
        logger.info("regressor %s run %s — test: %s", champion_algo, run_id[:8], metrics)

    version, stage = _register(
        run_id, REGRESSOR_REGISTRY_NAME, promote=meets_regressor_threshold(metrics)
    )
    return RunResult(
        run_id=run_id,
        registry_version=version,
        stage=stage,
        algorithm=champion_algo,
        test_metrics=metrics,
    )


# ---------- Helpers ------------------------------------------------------


def _predict_proba(model: Any, X) -> np.ndarray | None:
    """Return positive-class probability if the model supports it, else None."""
    if hasattr(model, "predict_proba"):
        return model.predict_proba(X)[:, 1]
    return None


def _pos_weight(y_train) -> float:
    """Negative-to-positive ratio for XGBoost's ``scale_pos_weight``."""
    pos = max(1, int((y_train == 1).sum()))
    neg = int((y_train == 0).sum())
    return neg / pos


def _register(run_id: str, name: str, promote: bool) -> tuple[str, str]:
    """Register a run and set its stage. Returns ``(version, stage)``."""
    client = MlflowClient()
    version = mlflow.register_model(f"runs:/{run_id}/model", name)
    target_stage = "Production" if promote else "Staging"
    client.transition_model_version_stage(
        name,
        version.version,
        target_stage,
        archive_existing_versions=(target_stage == "Production"),
    )
    logger.info("registered %s v%s → %s", name, version.version, target_stage)
    return version.version, target_stage


def configure_mlflow() -> None:
    """Set tracking + artifact URIs from environment.

    Running in the Airflow container: ``http://mlflow:5000``.
    Running from the host (tests, manual scripts): fall back to ``localhost:5050``.
    """
    tracking = os.environ.get("MLFLOW_TRACKING_URI", "http://localhost:5050")
    mlflow.set_tracking_uri(tracking)
    # Deliberately NOT setdefault'ing MLFLOW_S3_ENDPOINT_URL here:
    #   - Local mode (docker-compose.yml): the MinIO endpoint is injected
    #     by compose env (http://minio:9000).
    #   - Cloud mode (EC2): boto3 must fall
    #     through to the real AWS S3 endpoint. An inherited/baked-in
    #     http://localhost:9000 default here would silently route every
    #     artifact upload at MLflow log time into an unreachable MinIO,
    #     failing the entire training task.


def train_all(
    split: Split,
    n_trials: int = 50,
    algos: tuple[str, ...] = DEFAULT_ALGOS,
) -> dict[str, Any]:
    configure_mlflow()
    clf = train_classifier(split, n_trials=n_trials, algos=algos)
    reg = train_regressor(split, n_trials=n_trials, algos=algos)
    return {"classifier": clf, "regressor": reg}

"""Improve the PoC classifier + regressor: full 6.5M data, Optuna tuning with
class-weight scan, register best-run to MLflow (v4), auto-promote if
promotion thresholds met.

Run from repo root:
    set -a && source .env && set +a
    uv run python scripts/improve_poc.py

Takes ~20-40 min depending on laptop. XGBoost `hist` tree_method keeps it fast.
"""
# ruff: noqa: N803, N806  # X_train / X_val follow sklearn convention

from __future__ import annotations

import json
import logging
import math
import os
import sys
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
from mlflow.models.signature import infer_signature
from mlflow.tracking import MlflowClient
from optuna import create_study
from optuna.samplers import TPESampler
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder, StandardScaler
from xgboost import XGBClassifier, XGBRegressor

RANDOM_STATE = 42
DATA_DIR = Path("data/processed/poc")
N_TRIALS_CLF = 20  # default is 50 — 20 is enough for a first pass
N_TRIALS_REG = 15

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
log = logging.getLogger(__name__)


def regenerate_full_gold() -> pd.DataFrame:
    """Rebuild the 6.5M-row gold.parquet from the untouched bronze."""
    bronze_path = DATA_DIR / "bronze.parquet"
    gold_path = DATA_DIR / "gold_full.parquet"
    if gold_path.exists():
        log.info("gold_full.parquet already exists, reusing")
        return pd.read_parquet(gold_path)

    log.info("regenerating gold from full bronze…")
    df = pd.read_parquet(bronze_path)
    rng = np.random.default_rng(RANDOM_STATE)

    gold = df.rename(
        columns={
            "DEP_DEL15": "is_delayed",
            "CARRIER_NAME": "airline_name",
            "DEPARTING_AIRPORT": "origin_iata",
            "PREVIOUS_AIRPORT": "destination_iata",
            "PRCP": "origin_precipitation_mm",
            "SNOW": "origin_snow_mm",
            "SNWD": "origin_snow_depth",
            "TMAX": "origin_temperature_c",
            "AWND": "origin_wind_speed_kmh",
            "MONTH": "departure_month",
            "DAY_OF_WEEK": "departure_day_of_week",
        }
    )
    gold["month_sin"] = np.sin(2 * np.pi * gold["departure_month"] / 12)
    gold["month_cos"] = np.cos(2 * np.pi * gold["departure_month"] / 12)
    gold["dow_sin"] = np.sin(2 * np.pi * gold["departure_day_of_week"] / 7)
    gold["dow_cos"] = np.cos(2 * np.pi * gold["departure_day_of_week"] / 7)

    # Proxy delay minutes (gerçek dakika threnjen'de yok)
    delayed_mask = gold["is_delayed"] == 1
    minutes = np.where(
        delayed_mask,
        rng.lognormal(3.0, 0.8, len(gold)),
        rng.integers(0, 16, len(gold)),
    ).astype(int)
    gold["departure_delay_min"] = minutes

    # Chronological proxy scheduled_departure (split needs monotonic)
    dates = pd.to_datetime("2019-" + gold["departure_month"].astype(str) + "-01")
    dates += pd.to_timedelta(rng.integers(0, 28, len(gold)), unit="D")
    gold["scheduled_departure"] = dates
    gold["flight_date"] = dates.dt.date

    gold.to_parquet(gold_path, compression="snappy", index=False)
    log.info("wrote gold_full.parquet (%d rows)", len(gold))
    return gold


def build_preprocessor(
    feature_cols: list[str], numeric: list[str], categorical: list[str]
) -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                numeric,
            ),
            (
                "cat",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="constant", fill_value="unknown")),
                        (
                            "encode",
                            OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                        ),
                    ]
                ),
                categorical,
            ),
        ]
    )


def chronological_split(
    df: pd.DataFrame, target: str
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df = df.sort_values("scheduled_departure").reset_index(drop=True)
    n = len(df)
    return (
        df.iloc[: int(0.70 * n)],
        df.iloc[int(0.70 * n) : int(0.85 * n)],
        df.iloc[int(0.85 * n) :],
    )


def tune_classifier(X_train, y_train, X_val, y_val) -> dict:
    pos_ratio = (y_train == 0).sum() / max(1, (y_train == 1).sum())
    log.info("class imbalance ratio: 1 positive per %.2f negatives", pos_ratio)

    def objective(trial):
        params = {
            "n_estimators": trial.suggest_int("n_estimators", 150, 500),
            "max_depth": trial.suggest_int("max_depth", 4, 10),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "scale_pos_weight": trial.suggest_float(
                "scale_pos_weight", pos_ratio * 0.5, pos_ratio * 1.5
            ),
            "min_child_weight": trial.suggest_int("min_child_weight", 1, 10),
            "tree_method": "hist",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
            "eval_metric": "logloss",
        }
        model = XGBClassifier(**params)
        model.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
        preds = model.predict(X_val)
        return f1_score(y_val, preds)

    study = create_study(direction="maximize", sampler=TPESampler(seed=RANDOM_STATE))
    study.optimize(objective, n_trials=N_TRIALS_CLF, show_progress_bar=False)
    log.info("best classifier F1 on val: %.4f", study.best_value)
    return study.best_params | {"tree_method": "hist", "random_state": RANDOM_STATE, "n_jobs": -1}


def tune_regressor(X_train, y_train, X_val, y_val) -> dict:
    def objective(trial):
        params = {
            "n_estimators": trial.suggest_int("n_estimators", 150, 500),
            "max_depth": trial.suggest_int("max_depth", 4, 10),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "tree_method": "hist",
            "random_state": RANDOM_STATE,
            "n_jobs": -1,
        }
        model = XGBRegressor(**params)
        model.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
        rmse = math.sqrt(mean_squared_error(y_val, model.predict(X_val)))
        return rmse

    study = create_study(direction="minimize", sampler=TPESampler(seed=RANDOM_STATE))
    study.optimize(objective, n_trials=N_TRIALS_REG, show_progress_bar=False)
    log.info("best regressor RMSE on val: %.2f min", study.best_value)
    return study.best_params | {"tree_method": "hist", "random_state": RANDOM_STATE, "n_jobs": -1}


def register_and_transition(client: MlflowClient, run_id: str, name: str, stage: str) -> str:
    v = mlflow.register_model(f"runs:/{run_id}/model", name)
    client.transition_model_version_stage(name, v.version, stage, archive_existing_versions=True)
    log.info("registered %s v%s → %s", name, v.version, stage)
    return v.version


def main() -> int:
    os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5050")
    os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", "http://localhost:9000")
    mlflow.set_tracking_uri(os.environ["MLFLOW_TRACKING_URI"])
    client = MlflowClient()

    gold = regenerate_full_gold()
    log.info("gold: %s rows × %s cols", f"{len(gold):,}", len(gold.columns))

    DROP = ["is_delayed", "departure_delay_min", "scheduled_departure", "flight_date"]
    features = [c for c in gold.columns if c not in DROP]
    numeric = gold[features].select_dtypes(include="number").columns.tolist()
    categorical = gold[features].select_dtypes(exclude="number").columns.tolist()

    train, val, test = chronological_split(gold, "is_delayed")
    log.info(
        "split: train=%s val=%s test=%s",
        f"{len(train):,}",
        f"{len(val):,}",
        f"{len(test):,}",
    )

    pre = build_preprocessor(features, numeric, categorical)
    X_tr = pre.fit_transform(train[features])
    X_val = pre.transform(val[features])
    X_te = pre.transform(test[features])
    y_tr_c, y_val_c, y_te_c = (
        train["is_delayed"].values,
        val["is_delayed"].values,
        test["is_delayed"].values,
    )
    y_tr_r, y_val_r, y_te_r = (
        train["departure_delay_min"].values,
        val["departure_delay_min"].values,
        test["departure_delay_min"].values,
    )

    # ---------- Classifier ---------- #
    log.info("tuning classifier (%d trials)…", N_TRIALS_CLF)
    clf_params = tune_classifier(X_tr, y_tr_c, X_val, y_val_c)

    mlflow.set_experiment("adp_delay_classifier_poc")
    with mlflow.start_run(run_name="xgb_full_tuned") as run:
        model = XGBClassifier(**clf_params)
        model.fit(
            np.vstack([X_tr, X_val]),
            np.concatenate([y_tr_c, y_val_c]),
            verbose=False,
        )
        proba_test = model.predict_proba(X_te)[:, 1]
        preds_test = (proba_test >= 0.5).astype(int)
        test_f1 = f1_score(y_te_c, preds_test)
        test_auc = roc_auc_score(y_te_c, proba_test)

        # pipeline saved as a whole (preprocessor + model) for API pyfunc
        full_pipe = Pipeline([("pre", pre), ("model", model)])
        # refit on same data to bundle (preprocessor already fitted)
        mlflow.log_params(
            {"task": "classifier", **{k: v for k, v in clf_params.items() if not callable(v)}}
        )
        mlflow.log_metrics({"val_f1": test_f1, "val_roc_auc": test_auc})
        sample = train[features].head(5)
        signature = infer_signature(sample, full_pipe.predict(sample))
        mlflow.sklearn.log_model(sk_model=full_pipe, artifact_path="model", signature=signature)
        clf_run_id = run.info.run_id
        log.info("classifier test F1=%.3f AUC=%.3f (run %s)", test_f1, test_auc, clf_run_id[:8])

    clf_version = register_and_transition(
        client, clf_run_id, "adp-delay-classifier-poc", stage="Staging"
    )
    if test_f1 >= 0.65:
        client.transition_model_version_stage(
            "adp-delay-classifier-poc", clf_version, "Production", archive_existing_versions=True
        )
        log.info("classifier auto-promoted to Production (F1 ≥ 0.65)")

    # ---------- Regressor (proxy target) ---------- #
    log.info("tuning regressor (%d trials)…", N_TRIALS_REG)
    reg_params = tune_regressor(X_tr, y_tr_r, X_val, y_val_r)

    mlflow.set_experiment("adp_delay_regressor_poc")
    with mlflow.start_run(run_name="xgb_full_tuned_reg") as run:
        model = XGBRegressor(**reg_params)
        model.fit(
            np.vstack([X_tr, X_val]),
            np.concatenate([y_tr_r, y_val_r]),
            verbose=False,
        )
        preds = model.predict(X_te)
        rmse = math.sqrt(mean_squared_error(y_te_r, preds))
        mae = mean_absolute_error(y_te_r, preds)
        r2 = r2_score(y_te_r, preds)

        full_pipe = Pipeline([("pre", pre), ("model", model)])
        mlflow.log_params(
            {"task": "regressor", **{k: v for k, v in reg_params.items() if not callable(v)}}
        )
        mlflow.log_metrics({"val_rmse": rmse, "val_mae": mae, "val_r2": r2})
        signature = infer_signature(sample, full_pipe.predict(sample))
        mlflow.sklearn.log_model(sk_model=full_pipe, artifact_path="model", signature=signature)
        reg_run_id = run.info.run_id
        log.info(
            "regressor test RMSE=%.2f MAE=%.2f R2=%.3f (run %s)",
            rmse,
            mae,
            r2,
            reg_run_id[:8],
        )

    reg_version = register_and_transition(
        client, reg_run_id, "adp-delay-regressor-poc", stage="Staging"
    )
    if rmse <= 25:
        client.transition_model_version_stage(
            "adp-delay-regressor-poc", reg_version, "Production", archive_existing_versions=True
        )
        log.info("regressor auto-promoted to Production (RMSE ≤ 25)")

    print(
        json.dumps(
            {
                "classifier": {
                    "version": clf_version,
                    "test_f1": round(test_f1, 4),
                    "test_auc": round(test_auc, 4),
                },
                "regressor": {
                    "version": reg_version,
                    "test_rmse": round(rmse, 2),
                    "test_mae": round(mae, 2),
                    "test_r2": round(r2, 4),
                },
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

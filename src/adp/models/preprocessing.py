"""Feature-preprocessor factory — shared by classifier and regressor.

The sklearn ``ColumnTransformer`` returned by
``build_preprocessor()`` fits + transforms in one step and serializes with
``mlflow.sklearn.log_model`` so inference path applies identical transforms.
"""

from __future__ import annotations

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder, StandardScaler

# ---------- Feature catalog (authoritative for training) ------------------
# Keep in sync with `data/metadata/features.md` + `configs/model_config.yaml`.
# Exclusion list is implied: anything not listed below is
# not passed to the model.

NUMERIC_FEATURES: list[str] = [
    "departure_hour",
    "departure_day_of_week",
    "departure_month",
    "departure_season",
    "origin_temperature_c",
    "origin_wind_speed_kmh",
    "origin_wind_direction",
    "origin_precipitation_mm",
    "origin_cloud_cover_pct",
    "origin_visibility_m",
    "dest_temperature_c",
    "dest_wind_speed_kmh",
    "dest_wind_direction",
    "dest_precipitation_mm",
    "dest_cloud_cover_pct",
    "dest_visibility_m",
]

# is_weekend / is_night_flight arrive as bools → cast to int (0/1) at load time.
BOOLEAN_FEATURES: list[str] = [
    "is_weekend",
    "is_night_flight",
]

CATEGORICAL_FEATURES: list[str] = [
    "origin_iata",
    "destination_iata",
    "airline_name",
    "route_key",
    "direction",
    "route_type",
    "origin_weather_category",
    "dest_weather_category",
]

TARGET_CLASSIFIER = "is_delayed"
TARGET_REGRESSOR = "departure_delay_min"


def feature_columns() -> list[str]:
    """Ordered list of the columns the model actually sees."""
    return NUMERIC_FEATURES + BOOLEAN_FEATURES + CATEGORICAL_FEATURES


def build_preprocessor() -> ColumnTransformer:
    """ColumnTransformer with median-imputed scaled numerics + ordinal-encoded cats.

    Tree models (XGBoost / LightGBM / RF) handle ordinal-encoded categoricals
    well so we avoid one-hot's dimensionality blow-up. Unknown categories map
    to ``-1`` so inference never crashes on a new airline or route that
    wasn't in the training fold.

    Cyclical encoding for ``departure_hour`` etc. is left to the tree — the
    ordinal representation is good enough with enough trees, and adding
    sin/cos here would force us to maintain parallel column lists. We can
    revisit if feature importance shows the cyclical columns losing signal.
    """
    numeric_pipeline = Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]
    )

    categorical_pipeline = Pipeline(
        [
            ("impute", SimpleImputer(strategy="constant", fill_value="unknown")),
            (
                "encode",
                OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
            ),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("num", numeric_pipeline, NUMERIC_FEATURES + BOOLEAN_FEATURES),
            ("cat", categorical_pipeline, CATEGORICAL_FEATURES),
        ],
        remainder="drop",
    )

import lightgbm as lgb
import pandas as pd
import numpy as np
from typing import Dict, Any
from src.utils.logs import logger
from src.utils.config import config
from src.utils.mlflow_utils import log_params_dict

def train_lgbm(
    df_train: pd.DataFrame,
    df_valid: pd.DataFrame | None = None,
    target: str = "sales",
    objective: str = "poisson",
    params_override: Dict[str, Any] | None = None,
) -> Any:
    """Train a LightGBM model with optional validation + early stopping.

    Early stopping is enabled only when df_valid is provided and non-empty.
    """
    logger.info("Training LGBM (obj=%s)...", objective)

    excludes = [target, "date", "id", "d", "d_int", "wm_yr_wk", "bucket"]
    features = [c for c in df_train.columns if c not in excludes]

    lgb_train = lgb.Dataset(df_train[features], label=df_train[target])

    has_valid = df_valid is not None and not df_valid.empty
    lgb_valid = None
    if has_valid:
        lgb_valid = lgb.Dataset(df_valid[features], label=df_valid[target], reference=lgb_train)

    params = config["model"]["lgbm_params"].copy()
    params["objective"] = objective
    params["metric"] = "rmse"
    if objective == "quantile":
        params["metric"] = "quantile"
    params["verbosity"] = -1

    # Reproducibility
    seed = int(config.get("model", {}).get("seed", 42))
    params.setdefault("seed", seed)
    params.setdefault("feature_fraction_seed", seed)
    params.setdefault("bagging_seed", seed)
    params.setdefault("data_random_seed", seed)

    if params_override:
        params.update(params_override)

    log_params_dict(params)

    num_boost_round = int(config.get("model", {}).get("num_boost_round", 1000))
    early_stopping_rounds = int(config.get("model", {}).get("early_stopping_rounds", 50))
    eval_log_period = int(config.get("model", {}).get("eval_log_period", 100))

    valid_sets = [lgb_train]
    callbacks = [lgb.log_evaluation(period=eval_log_period)]

    if lgb_valid is not None:
        valid_sets.append(lgb_valid)
        if early_stopping_rounds > 0:
            callbacks.insert(0, lgb.early_stopping(stopping_rounds=early_stopping_rounds))

    model = lgb.train(
        params=params,
        train_set=lgb_train,
        num_boost_round=num_boost_round,
        valid_sets=valid_sets,
        callbacks=callbacks,
    )
    return model

def predict_lgbm(model, df: pd.DataFrame) -> np.ndarray:
    model_features = list(model.feature_name())
    missing = [c for c in model_features if c not in df.columns]
    if missing:
        raise ValueError(
            "Missing required feature columns for prediction: "
            + ", ".join(missing)
            + ". "
            "This usually means the feature pipeline/version changed or the input dataframe is incomplete."
        )

    X = df[model_features]
    return model.predict(X)

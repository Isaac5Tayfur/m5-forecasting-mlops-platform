import numpy as np
import pandas as pd


def wape(y_true, y_pred):
    """Weighted Absolute Percentage Error.

    Raises ValueError if sum(y_true) == 0 (metric undefined).
    """
    denom = float(np.sum(y_true))
    if denom == 0.0:
        raise ValueError("WAPE is undefined because sum(y_true) == 0.")
    return float(np.sum(np.abs(y_true - y_pred)) / denom)


def bias_pct(y_true, y_pred):
    """Percentage Bias: (Sum Predicted - Sum Actual) / Sum Actual.

    Raises ValueError if sum(y_true) == 0 (metric undefined).
    """
    denom = float(np.sum(y_true))
    if denom == 0.0:
        raise ValueError("bias_pct is undefined because sum(y_true) == 0.")
    return float((np.sum(y_pred) - np.sum(y_true)) / denom)


def asymmetric_cost(y_true, y_pred, under_cost=3.0, over_cost=1.0):
    """Asymmetric cost penalizing under-forecasting more than over-forecasting."""
    diff = y_pred - y_true
    cost = np.where(diff > 0, diff * over_cost, -diff * under_cost)
    return float(np.mean(cost))


def weighted_error(y_true, y_pred, weights):
    """Weighted Absolute Error (e.g. by price).

    Raises ValueError if sum(weights) == 0 (metric undefined).
    """
    denom = float(np.sum(weights))
    if denom == 0.0:
        raise ValueError("weighted_error is undefined because sum(weights) == 0.")
    return float(np.sum(np.abs(y_true - y_pred) * weights) / denom)


def error_analysis(df: pd.DataFrame, target='sales', pred='yhat', price_col='sell_price'):
    """Compute a small set of business-facing forecast metrics."""
    y_true = df[target].values
    y_pred = df[pred].values

    metrics = {
        'wape': wape(y_true, y_pred),
        'bias_pct': bias_pct(y_true, y_pred),
        'rmse': float(np.sqrt(np.mean((y_true - y_pred) ** 2))),
        'mae': float(np.mean(np.abs(y_true - y_pred))),
    }

    if price_col in df.columns:
        prices = df[price_col].fillna(0).values
        if float(np.sum(prices)) > 0.0:
            metrics['weighted_mae'] = weighted_error(y_true, y_pred, prices)

    return metrics

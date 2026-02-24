"""Streamlit dashboard for forecast inspection.

Usage:
  streamlit run src/dashboard/app.py
or via CLI:
  python -m src.cli dashboard run
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from src.utils.config import config
from src.utils.env import get_project_root


def _outputs_dir(root: Path) -> Path:
    return root / config["paths"]["outputs"]


def _processed_working_long_path(root: Path) -> Path:
    # Backward/forward compatible: config may define "data_processed" but not "data".
    processed_rel = config["paths"].get("data_processed", "data/processed")
    return root / processed_rel / "working_long.parquet"


@st.cache_data(show_spinner=False)
def _load_latest_predictions() -> pd.DataFrame:
    root = get_project_root()
    out_dir = _outputs_dir(root) / "predictions"

    latest = out_dir / "preds_latest.parquet"
    if latest.exists():
        return pd.read_parquet(latest)

    # Fallback: pick newest preds_asof_*.parquet
    candidates = sorted(out_dir.glob("preds_asof_*.parquet"))
    if not candidates:
        return pd.DataFrame()
    return pd.read_parquet(candidates[-1])


@st.cache_data(show_spinner=False)
def _load_recent_actuals(store: str, item: str, as_of_date: str, n_days: int = 90) -> pd.DataFrame:
    """Load recent historical actuals for a given (store, item) up to as_of_date.

    Returns a dataframe with columns: ['date', 'y'] where y = sales.
    """
    root = get_project_root()

    # First choice is config-driven; then we keep a few backward-compatible fallbacks.
    processed_rel = config["paths"].get("data_processed", "data/processed")
    processed_dir = root / processed_rel

    candidates = [
        _processed_working_long_path(root),                 # config-driven default
        processed_dir / "working_long.parquet",             # same as above, explicit
        processed_dir / "working_long_subset.parquet",
        processed_dir / "working_long_stratified.parquet",
    ]
    fpath = next((p for p in candidates if p.exists()), None)
    if fpath is None:
        return pd.DataFrame(columns=["date", "y"])

    cols = ["store_id", "item_id", "date", "sales"]

    # Try pushdown filters (fast). If not supported, fall back to in-memory filtering.
    try:
        df = pd.read_parquet(
            fpath,
            columns=cols,
            filters=[("store_id", "=", store), ("item_id", "=", item)],
        )
    except Exception:
        df = pd.read_parquet(fpath, columns=cols)
        df = df[(df["store_id"] == store) & (df["item_id"] == item)].copy()

    if df.empty:
        return pd.DataFrame(columns=["date", "y"])

    df["date"] = pd.to_datetime(df["date"])
    cutoff = pd.to_datetime(as_of_date)
    start = cutoff - pd.Timedelta(days=int(n_days))

    df = df[(df["date"] >= start) & (df["date"] <= cutoff)].sort_values("date")

    return df[["date", "sales"]].rename(columns={"sales": "y"})


def _plotly_chart(fig) -> None:
    # Streamlit is deprecating `use_container_width` in favor of `width`.
    # We use signature introspection to keep compatibility across versions.
    sig = inspect.signature(st.plotly_chart)
    if "width" in sig.parameters:
        st.plotly_chart(fig, width="stretch")
    else:
        st.plotly_chart(fig, use_container_width=True)


def _dataframe(df: pd.DataFrame) -> None:
    sig = inspect.signature(st.dataframe)
    if "width" in sig.parameters:
        st.dataframe(df, width="stretch", hide_index=True)
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="M5 Forecast Dashboard", layout="wide")
    st.title("M5 Forecast Dashboard")

    preds = _load_latest_predictions()
    if preds.empty:
        st.warning("No predictions found. Run: python -m src.cli predict batch --as-of-date YYYY-MM-DD")
        return

    required = {"store_id", "item_id", "d_int", "date", "yhat"}
    missing = required - set(preds.columns)
    if missing:
        st.error(f"Predictions missing required columns: {sorted(missing)}")
        _dataframe(preds.head(50))
        return

    preds["date"] = pd.to_datetime(preds["date"])

    # Sidebar filters
    st.sidebar.header("Filters")
    stores = sorted(preds["store_id"].dropna().unique().tolist())
    store = st.sidebar.selectbox("Store", stores, index=0)

    items = sorted(preds.loc[preds["store_id"] == store, "item_id"].dropna().unique().tolist())
    item = st.sidebar.selectbox("Item", items, index=0)

    show_actuals = st.sidebar.toggle("Show recent actuals (if available)", value=False)
    actual_days = st.sidebar.slider("Actuals window (days)", min_value=7, max_value=180, value=90, step=1) if show_actuals else 0

    df = preds[(preds["store_id"] == store) & (preds["item_id"] == item)].copy()
    df = df.sort_values("d_int")

    if df.empty:
        st.warning("No predictions available for the selected store/item.")
        st.stop()

    # Resolve as-of date for aligning "recent actuals" window
    if "as_of_date" in df.columns and df["as_of_date"].notna().any():
        as_of_date = str(df["as_of_date"].dropna().iloc[0])
    else:
        # Fallback: end actuals window right before the forecast window starts
        first_forecast_date = pd.to_datetime(df["date"].min())
        as_of_date = str((first_forecast_date - pd.Timedelta(days=1)).date())

    st.subheader(f"Forecast for {store} / {item}")

    # Plot
    cols = [c for c in ["q10", "q50", "q90"] if c in df.columns]
    plot_df = df[["date", "yhat"] + cols].melt(id_vars="date", var_name="variable", value_name="value")

    if show_actuals:
        df_a = _load_recent_actuals(store, item, as_of_date=as_of_date, n_days=int(actual_days))
        if not df_a.empty:
            df_a = df_a.rename(columns={"y": "value"})
            df_a["variable"] = "actual"
            plot_df = pd.concat([df_a[["date", "variable", "value"]], plot_df], ignore_index=True)

    fig = px.line(plot_df, x="date", y="value", color="variable")

    # Cutoff + forecast region (robust: avoid fig.add_vline with pandas Timestamps)
    as_of = pd.to_datetime(as_of_date).to_pydatetime()
    first_fcst = pd.to_datetime(df["date"].min()).to_pydatetime()
    last_fcst = pd.to_datetime(df["date"].max()).to_pydatetime()

    # Theme-friendly styling (neutral grey works well in dark + light)
    shade_color = "rgba(128, 128, 128, 0.12)"
    cutoff_line = dict(dash="dash", width=2, color="rgba(128, 128, 128, 0.9)")

    # Shade forecast window first so it sits behind the lines
    fig.add_shape(
        type="rect",
        x0=first_fcst,
        x1=last_fcst,
        y0=0,
        y1=1,
        xref="x",
        yref="paper",
        line_width=0,
        fillcolor=shade_color,
        layer="below",
    )

    # Vertical cutoff line at as_of_date
    fig.add_shape(
        type="line",
        x0=as_of,
        x1=as_of,
        y0=0,
        y1=1,
        xref="x",
        yref="paper",
        line=cutoff_line,
        layer="above",
    )

    # Annotation slightly above the plot area (avoids covering data)
    fig.add_annotation(
        x=as_of,
        y=1.02,
        xref="x",
        yref="paper",
        text="as_of_date",
        showarrow=False,
        yanchor="bottom",
        font=dict(size=12, color="rgba(128, 128, 128, 0.95)"),
    )

    fig.update_layout(
        legend_title_text="variable",
        margin=dict(l=10, r=10, t=40, b=10),
        hovermode="x unified",
    )
    _plotly_chart(fig)
    st.caption("Shaded area = forecast horizon · Dashed line = as_of_date")

    # KPIs
    k1, k2, k3 = st.columns(3)
    k1.metric("Horizon days", int(df["d_int"].nunique()))
    if "as_of_date" in df.columns and df["as_of_date"].notna().any():
        k2.metric("As-of date", str(df["as_of_date"].dropna().iloc[0]))
    k3.metric("Mean forecast", f"{df['yhat'].mean():.2f}")

    # Raw table
    with st.expander("Show raw prediction rows"):
        _dataframe(df)

    st.caption("Tip: run monitoring with `python -m src.cli monitor run` to validate freshness + drift.")


if __name__ == "__main__":
    main()

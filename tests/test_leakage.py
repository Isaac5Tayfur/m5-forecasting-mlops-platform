import numpy as np
import pandas as pd
import pandas.testing as pdt

from src.features.dynamic import add_dynamic_features


def test_dynamic_features_no_leakage_and_ordering():
    """Lag/rolling features must not leak future data and must be order-invariant."""
    df = pd.DataFrame(
        {
            "store_id": ["A"] * 10 + ["B"] * 10,
            "item_id": ["1"] * 10 + ["2"] * 10,
            "d_int": list(range(1, 11)) + list(range(1, 11)),
            "sales": [float(i) for i in range(1, 11)] + [float(i * 2) for i in range(1, 11)],
        }
    )

    df_shuffled = df.sample(frac=1.0, random_state=42).reset_index(drop=True)
    out = add_dynamic_features(df_shuffled)

    # Output should be sorted by keys (deterministic ordering)
    keys = out[["store_id", "item_id", "d_int"]]
    assert pd.MultiIndex.from_frame(keys).is_monotonic_increasing
    assert out.equals(out.sort_values(["store_id", "item_id", "d_int"]).reset_index(drop=True))

    # Order-invariance: shuffled vs already-sorted input must yield identical results
    df_sorted = df.sort_values(["store_id", "item_id", "d_int"]).reset_index(drop=True)
    out2 = add_dynamic_features(df_sorted)
    pdt.assert_frame_equal(out, out2)

    # Series A-1 checks (sales = 1..10)
    a = out[(out["store_id"] == "A") & (out["item_id"] == "1")].reset_index(drop=True)
    assert a.loc[0, "d_int"] == 1
    assert np.isnan(a.loc[0, "lag_1"])
    assert a.loc[1, "lag_1"] == 1.0
    assert a.loc[9, "lag_1"] == 9.0

    # rolling_mean_7 uses min_periods=7 by default -> NaN until enough history exists
    assert np.isnan(a.loc[1, "rolling_mean_7"])
    assert a.loc[7, "rolling_mean_7"] == 4.0  # d=8 -> mean(1..7)=4
    assert a.loc[9, "rolling_mean_7"] == 6.0  # d=10 -> mean(3..9)=6

    # Series B-2 checks (sales = 2,4,...,20)
    b = out[(out["store_id"] == "B") & (out["item_id"] == "2")].reset_index(drop=True)
    assert np.isnan(b.loc[0, "lag_1"])
    assert b.loc[1, "lag_1"] == 2.0
    assert b.loc[9, "lag_1"] == 18.0
    assert b.loc[7, "rolling_mean_7"] == 8.0  # mean(2..14)=8 at d=8

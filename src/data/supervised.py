import pandas as pd
from src.utils.logs import logger

class SupervisedBuilder:
    def __init__(self, horizon=28):
        self.horizon = horizon
        
    def build_direct(self, df_long: pd.DataFrame, gap_days=7):
        """
        Converts a long-format time series dataset into a supervised learning
        dataset using a Direct strategy (one model per forecast horizon h).

        Temporal alignment:
        - Target and static features (calendar/price) are taken from the target day T.
        - Dynamic features (lags/rolling windows) are taken from the base day (T - h).

        This guarantees that, at prediction time, the model only uses information
        that would have been available at the forecasting origin.
        """
        
        logger.info("Building Supervised Dataset (Direct Strategy)...")
        
        # Define column groups
        all_cols = df_long.columns.tolist()
        static_cols = ['wday', 'month', 'year', 'snap_ca','snap_tx','snap_wi', 
                       'event_name_1', 'event_type_1', 'sell_price', 'bucket']
        target_col = 'sales'
        key_cols = ['store_id', 'item_id', 'd_int']
        
        # Dynamic = All minus (static + key + target + non-feature meta)
        excludes = static_cols + key_cols + [target_col, 'date', 'id', 'wm_yr_wk', 'd']
        dynamic_cols = [c for c in all_cols if c not in excludes]
        
        dfs = []
        
        # Ensure stable ordering before applying group-based shifts
        df_sorted = df_long.sort_values(['store_id', 'item_id', 'd_int'])
        
        for h in range(1, self.horizon + 1):
            # For each forecast horizon h:
            # - Target and static features come from day T
            # - Dynamic features are shifted h steps within each (store_id, item_id) series
            shifted_dynamic = df_sorted.groupby(['store_id', 'item_id'], observed=True)[dynamic_cols].shift(h)
            
            # Keep keys, static features, and target from the target day (T)
            subset = df_sorted[key_cols + static_cols + [target_col]].copy()
            subset['h'] = h
            
            # Combine shifted dynamic features with the target-day data
            combined = pd.concat([subset, shifted_dynamic], axis=1)
            
            # Remove initial rows of each series where shifting introduces NaNs
            combined = combined.dropna(subset=dynamic_cols)
            
            # Optional downsampling based on the forecast origin (T - h)
            if gap_days > 1:
                combined = combined[(combined['d_int'] - h) % gap_days == 0]
            
            dfs.append(combined)
            
        final_df = pd.concat(dfs, ignore_index=True)
        return final_df

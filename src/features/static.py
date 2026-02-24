import pandas as pd

def add_static_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add calendar- and price-related features that are static with respect to sales.
    """
    
    # Convert SNAP indicator columns from boolean to integer (0/1),
    # if they are present in the dataset.
    cols = ['snap_ca','snap_tx','snap_wi']
    for c in cols:
        if c in df.columns:
            df[c] = df[c].astype(int)
            
    # Fill NAs in events
    event_cols = ['event_name_1', 'event_type_1']
    for c in event_cols:
        if c in df.columns:
            df[c] = df[c].fillna("None").astype(str)
            
    return df

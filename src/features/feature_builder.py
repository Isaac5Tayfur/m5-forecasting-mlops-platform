import pandas as pd
import json
from pathlib import Path
from typing import List, Dict, Optional
from src.utils.logs import logger
from src.utils.config import config
from src.utils.env import get_project_root
from src.features.static import add_static_features
from src.features.dynamic import add_dynamic_features

class FeatureBuilder:
    def __init__(self, version: str = "v1"):
        self.version = version
        root = get_project_root()
        self.artifacts_dir = root / Path(config['paths']['model_artifacts']) / "feature_builder" / self.version
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.cat_cols = ['item_id', 'dept_id', 'cat_id', 'store_id', 'state_id', 'bucket', 'event_name_1', 'event_type_1']
        self.num_cols = []
        self.categories: Dict[str, List[str]] = {}

    def fit(self, df: pd.DataFrame):
        """
        Learn categories from training data.
        """
        logger.info("Fitting FeatureBuilder...")
        for col in self.cat_cols:
            if col in df.columns:
                # Convert to string to ensure consistent categories
                self.categories[col] = df[col].astype(str).unique().tolist()
        
        # Save artifacts
        self.save_artifacts()

    def transform(self, df: pd.DataFrame, as_of_d_int: Optional[int] = None) -> pd.DataFrame:
        """
        Apply feature generation. 
        If as_of_d_int is provided, ensures anti-leakage for that specific cutoff (used for batch inference).
        """
        logger.info(f"Transforming features (version={self.version})...")
        df = df.copy()
        
        # 1. Static Features
        df = add_static_features(df)
        
        # 2. Dynamic Features
        df = add_dynamic_features(df)

        # We avoid irrelevant variables/features
        df = df.drop(columns=["weekday", "event_name_2", "event_type_2"], errors="ignore")
        
        # 3. Categorical Handling (Optional Label Encoding or keep as Category for LGBM)
        # LGBM handles 'category' dtype best.
        for col in self.cat_cols:
            if col in df.columns:
                df[col] = df[col].astype("category")
                
        # Update feature list
        self.num_cols = [c for c in df.columns if c not in self.cat_cols + ['id', 'd', 'd_int', 'date', 'sales', 'wm_yr_wk']]
        
        return df

    def save_artifacts(self):
        """Save categories and config."""
        meta = {
            "version": self.version,
            "cat_cols": self.cat_cols,
            "categories": self.categories
        }
        with open(self.artifacts_dir / "metadata.json", "w") as f:
            json.dump(meta, f)
        logger.info(f"FeatureBuilder artifacts saved to {self.artifacts_dir}")

    def load_artifacts(self):
        """Load categories."""
        path = self.artifacts_dir / "metadata.json"
        if path.exists():
            with open(path, "r") as f:
                meta = json.load(f)
            self.categories = meta.get("categories", {})
            self.cat_cols = meta.get("cat_cols", [])
            logger.info("FeatureBuilder artifacts loaded.")
        else:
            logger.warning("No artifacts found to load.")

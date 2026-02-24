from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.features.feature_builder import FeatureBuilder
from src.utils.config import config
from src.utils.env import get_project_root
from src.utils.logs import logger


def build_features_pipeline(version: str = "v1") -> None:
    """Build and persist the feature matrix.

    Parameters
    ----------
    version:
        Feature version tag (e.g., "v1"). The output file will be
        `features_<version>.parquet`.
    """
    logger.info("Starting Feature Build Pipeline (version=%s)...", version)

    root = get_project_root()

    in_path = root / Path(config["paths"]["data_processed"]) / "working_long.parquet"
    if not in_path.exists():
        raise FileNotFoundError(
            f"Input file not found: {in_path}. Run 'python -m src.cli etl build-subset' first."
        )

    logger.info("Loading working dataset from %s", in_path)
    df = pd.read_parquet(in_path)

    fb = FeatureBuilder()
    df_features = fb.transform(df)

    out_dir = root / Path(config["paths"]["data_features"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"features_{version}.parquet"

    logger.info("Saving features to %s", out_path)
    df_features.to_parquet(out_path, index=False)

    logger.info("Feature Build Pipeline complete.")

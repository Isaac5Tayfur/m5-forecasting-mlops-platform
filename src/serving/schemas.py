from __future__ import annotations

from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class SeriesPair(BaseModel):
    store_id: str = Field(..., description="Store ID, e.g. CA_1")
    item_id: str = Field(..., description="Item ID, e.g. FOODS_1_001")

class ForecastRequest(BaseModel):
    as_of_date: str = Field(..., description="Forecast origin date (YYYY-MM-DD) present in raw.calendar.")
    feature_version: str = Field("v1", description="Feature version tag, e.g. v1")
    horizon: int = Field(28, ge=1, le=365, description="Forecast horizon in days.")
    series: List[SeriesPair] = Field(..., min_length=1, description="List of (store_id, item_id) series to forecast.")

class ModelMeta(BaseModel):
    source: str
    stage: Optional[str] = None
    model_name: Optional[str] = None
    model_version: Optional[str] = None
    run_id: Optional[str] = None
    quantile_versions: Optional[Dict[str, str]] = None

class ForecastResponse(BaseModel):
    request_id: str
    model: ModelMeta
    n_rows: int
    predictions: List[Dict[str, Any]]

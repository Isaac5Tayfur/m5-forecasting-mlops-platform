import pandera.pandas as pa
from pandera.typing.pandas import Series

class LongFeatureSchema(pa.DataFrameModel):
    """
    Schema for the final long-format dataset used for training/inference.
    Ensures types and critical columns exist.
    """
    # Keys
    store_id: Series[str] = pa.Field(coerce=True)
    item_id: Series[str] = pa.Field(coerce=True)
    d_int: Series[int] = pa.Field(ge=1, coerce=True)
    
    # Target
    sales: Series[float] = pa.Field(nullable=True, coerce=True) # Nullable for future days
    
    # Static info
    dept_id: Series[str] = pa.Field(coerce=True)
    cat_id: Series[str] = pa.Field(coerce=True)
    state_id: Series[str] = pa.Field(coerce=True)
    
    # Calendar & Price
    wday: Series[int] = pa.Field(ge=1, le=7, coerce=True)
    month: Series[int] = pa.Field(ge=1, le=12, coerce=True)
    year: Series[int] = pa.Field(ge=2011, coerce=True)
    sell_price: Series[float] = pa.Field(ge=0, nullable=True, coerce=True)
    
    # Snap flags
    snap_ca: Series[int] = pa.Field(coerce=True, isin=[0, 1])
    snap_tx: Series[int] = pa.Field(coerce=True, isin=[0, 1])
    snap_wi: Series[int] = pa.Field(coerce=True, isin=[0, 1])

    class Config:
        strict = False 
        coerce = True

    @classmethod
    def validate(cls, check_obj, **kwargs):
        """
        Shim to ensure .validate() works even if API changes slightly, 
        or if we need custom logic.
        """
        # Modern pandera DataFrameModel.validate(df) returns df or raises.
        return super().validate(check_obj, **kwargs)

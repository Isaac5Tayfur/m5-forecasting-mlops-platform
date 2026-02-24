import pandas as pd
import pandera.pandas as pa
from src.data.contracts import LongFeatureSchema

def test_schema_validation():
    """
    Verifies that valid data passes schema and invalid data fails.
    """
    valid_data = pd.DataFrame({
        'store_id': ['A', 'A'],
        'item_id': ['1', '1'],
        'd_int': [1, 2],
        'sales': [10.0, 12.0],
        'dept_id': ['D1', 'D1'],
        'cat_id': ['FOODS', 'FOODS'],
        'state_id': ['CA', 'CA'],
        'wday': [1, 2],
        'month': [1, 1],
        'year': [2011, 2011],
        'sell_price': [2.5, 2.5],
        'snap_ca': [0, 0],
        'snap_tx': [0, 0],
        'snap_wi': [0, 0],
        # Extras allowed?
        'extra': [0, 0]
    })
    
    # Should pass
    LongFeatureSchema.validate(valid_data)
    
    # Invalid data
    invalid_data = valid_data.copy()
    invalid_data.loc[0, 'year'] = 1900 # < 2011
    
    try:
        LongFeatureSchema.validate(invalid_data)
        assert False, "Should have failed validation"
    except pa.errors.SchemaError:
        pass

if __name__ == "__main__":
    test_schema_validation()

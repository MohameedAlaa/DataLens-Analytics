import pandas as pd

def create_synthetic_single_col_df() -> pd.DataFrame:
    """10 rows with single Notes column."""
    return pd.DataFrame({
        "Notes": [f"Sample note {i+1}" for i in range(10)]
    })


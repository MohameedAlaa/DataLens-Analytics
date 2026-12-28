import pandas as pd

def create_empty_df() -> pd.DataFrame:
    """Fixture 4: empty_dataset_schema (0 rows, headers A and B)."""
    return pd.DataFrame({
        "A": pd.Series(dtype="object"),
        "B": pd.Series(dtype="float64")
    })

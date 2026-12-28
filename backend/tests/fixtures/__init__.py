"""Synthetic test fixtures for semantic parser tests."""
from .synthetic_sales import create_synthetic_sales_df
from .synthetic_churn import create_synthetic_churn_df
from .synthetic_single_col import create_synthetic_single_col_df
from .empty_dataset import create_empty_df

__all__ = [
    "create_synthetic_sales_df",
    "create_synthetic_churn_df",
    "create_synthetic_single_col_df",
    "create_empty_df",
]


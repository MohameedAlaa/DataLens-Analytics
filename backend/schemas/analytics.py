"""Typed calculation metadata and trace schemas for DataLens Analytics.

Defines the CalculationTrace contract for Phase 07 (DL-GAP-03: Formula & Calculation Transparency).
All calculations are strictly deterministic server-side computations with verified provenance.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Union
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Canonical supported analytical operations in AnalyticsEngine
SUPPORTED_OPERATIONS = {
    "mean",
    "median",
    "sum",
    "min",
    "max",
    "count",
    "std",
    "variance",
    "percentage",
    "correlation",
    "grouped_max",
    "grouped_min",
    "grouped_sum",
    "grouped_mean",
    "grouped_median",
    "grouped_count",
}

OperationType = Literal[
    "mean",
    "median",
    "sum",
    "min",
    "max",
    "count",
    "std",
    "variance",
    "percentage",
    "correlation",
    "grouped_max",
    "grouped_min",
    "grouped_sum",
    "grouped_mean",
    "grouped_median",
    "grouped_count",
]

OPERATION_LABELS: Dict[str, str] = {
    "mean": "Arithmetic Mean",
    "median": "Median",
    "sum": "Summation",
    "min": "Minimum",
    "max": "Maximum",
    "count": "Count",
    "std": "Sample Standard Deviation",
    "variance": "Sample Variance",
    "percentage": "Percentage",
    "correlation": "Pearson Correlation",
    "grouped_max": "Grouped Maximum",
    "grouped_min": "Grouped Minimum",
    "grouped_sum": "Grouped Summation",
    "grouped_mean": "Grouped Mean",
    "grouped_median": "Grouped Median",
    "grouped_count": "Grouped Count",
}


class CalculationTrace(BaseModel):
    """Typed calculation provenance record capturing the exact deterministic computation.

    Emitted directly by AnalyticsEngine at calculation time to provide verifiable
    transparency for quantitative AI answers without dynamic code execution or LLM hallucinations.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        validate_assignment=True,
    )

    trace_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique UUIDv4 tracking identifier for this calculation trace.",
    )
    schema_version: Literal["1.0.0"] = Field(
        default="1.0.0",
        description="Explicit contract schema version.",
    )
    dataset_id: str = Field(
        ...,
        min_length=1,
        description="Exact dataset associated with the calculation.",
    )
    dataset_version: Optional[str] = Field(
        default=None,
        description="Authoritative dataset revision or timestamp when available.",
    )
    operation: str = Field(
        ...,
        description="Canonical operation identifier matching AnalyticsEngine.",
    )
    operation_label: str = Field(
        ...,
        description="Human-readable title of the operation.",
    )
    target_column: Optional[str] = Field(
        default=None,
        description="Primary column analyzed in the operation.",
    )
    secondary_column: Optional[str] = Field(
        default=None,
        description="Secondary column (for two-column operations such as correlation).",
    )
    group_by_column: Optional[str] = Field(
        default=None,
        description="Grouping column for grouped analytical operations.",
    )
    group_value: Optional[str] = Field(
        default=None,
        description="Target group value identified for grouped operations.",
    )
    target_value: Optional[Any] = Field(
        default=None,
        description="Target categorical value matched for percentage calculations.",
    )
    input_parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Explicit parameters passed to the computation (e.g. ddof, skipna).",
    )
    applied_filters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Normalized snapshot of server-applied filters active during computation.",
    )
    total_row_count: int = Field(
        ...,
        ge=0,
        description="Original dataset row count prior to filter application.",
    )
    filter_row_count: int = Field(
        ...,
        ge=0,
        description="Rows remaining after server-applied filters.",
    )
    sample_size_valid: int = Field(
        ...,
        ge=0,
        description="Actual valid observations used in computing the result.",
    )
    null_count_excluded: int = Field(
        ...,
        ge=0,
        description="Missing observations excluded, under operation-specific semantics.",
    )
    value: Optional[Union[float, int, str, bool, Dict[str, Optional[Union[float, int]]]]] = Field(
        default=None,
        description="Sanitized deterministic calculation result (strictly finite numeric, scalar, or grouped map).",
    )
    formula: str = Field(
        ...,
        min_length=1,
        description="Deterministic mathematical formula representation.",
    )
    equivalent_pandas_expression: str = Field(
        ...,
        min_length=1,
        description="Safe equivalent Pandas expression representing the actual computation.",
    )
    execution_timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="UTC ISO 8601 timestamp captured at calculation time.",
    )
    duration_ms: float = Field(
        ...,
        ge=0.0,
        description="Duration spent inside the deterministic calculation in milliseconds.",
    )
    source_function: str = Field(
        default="AnalyticsEngine.analyze",
        description="Actual source function or operation implementation.",
    )

    @field_validator("trace_id")
    @classmethod
    def validate_trace_id(cls, v: str) -> str:
        try:
            uuid.UUID(str(v))
        except (ValueError, AttributeError, TypeError):
            raise ValueError(f"trace_id '{v}' is not a valid UUID string")
        return str(v)

    @field_validator("operation")
    @classmethod
    def validate_operation(cls, v: str) -> str:
        if v not in SUPPORTED_OPERATIONS:
            raise ValueError(
                f"Unsupported operation '{v}'. Must be one of {sorted(SUPPORTED_OPERATIONS)}"
            )
        return v

    @field_validator("value")
    @classmethod
    def validate_value(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, dict):
            sanitized: Dict[str, Optional[Union[float, int]]] = {}
            for k, item in v.items():
                key_str = str(k)
                if item is None:
                    sanitized[key_str] = None
                elif isinstance(item, bool):
                    raise ValueError("Grouped numeric values must not be booleans")
                elif isinstance(item, (float, np.floating)):
                    if math.isnan(item) or math.isinf(item):
                        raise ValueError("Grouped values must be finite; NaN, +Inf, -Inf are forbidden")
                    sanitized[key_str] = float(round(item, 4))
                elif isinstance(item, (int, np.integer)):
                    sanitized[key_str] = int(item)
                else:
                    raise ValueError(f"Unsupported grouped value type for key '{key_str}'")
            return sanitized
        if isinstance(v, (float, np.floating)):
            if math.isnan(v) or math.isinf(v):
                raise ValueError("value must be finite; NaN, +Inf, -Inf are forbidden")
            return float(round(v, 4))
        if isinstance(v, (int, np.integer)):
            return int(v)
        return v

    @field_validator("execution_timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        try:
            datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except Exception:
            raise ValueError(f"execution_timestamp '{v}' must be a valid ISO 8601 string")
        return str(v)

    @model_validator(mode="after")
    def validate_cross_field_rules(self) -> CalculationTrace:
        if self.operation == "correlation":
            if not self.secondary_column:
                raise ValueError("secondary_column is required for correlation operation")
            if not self.target_column:
                raise ValueError("target_column is required for correlation operation")
        elif self.operation in ("grouped_max", "grouped_min", "grouped_sum", "grouped_mean", "grouped_median"):
            if not self.group_by_column:
                raise ValueError(f"group_by_column is required for '{self.operation}'")
            if not self.target_column:
                raise ValueError(f"target_column is required for '{self.operation}'")
        elif self.operation == "grouped_count":
            if not self.group_by_column:
                raise ValueError(f"group_by_column is required for '{self.operation}'")
        elif self.operation == "percentage":
            if not self.target_column:
                raise ValueError("target_column is required for percentage operation")

        # Row count sanity
        if self.total_row_count > 0 and self.filter_row_count > self.total_row_count:
            raise ValueError("filter_row_count cannot exceed total_row_count")

        # Sample size valid cannot exceed filter_row_count for single column or global count
        if self.sample_size_valid > self.filter_row_count:
            raise ValueError(
                f"sample_size_valid ({self.sample_size_valid}) cannot exceed "
                f"filter_row_count ({self.filter_row_count})"
            )

        return self


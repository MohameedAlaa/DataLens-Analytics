"""Pydantic v2 schemas and payload validators for Analytical Reports and Report Items (WP 5.2 / DL-GAP-04)."""

from __future__ import annotations

from datetime import datetime
import json
import math
from typing import Any, Dict, List, Literal, Optional, Union
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Constants & Boundaries
# ---------------------------------------------------------------------------

MAX_ARTIFACT_PAYLOAD_BYTES = 102400  # 100 KB max per pinned artifact
MAX_PAYLOAD_NESTING_DEPTH = 5
MAX_CHART_DATA_POINTS = 500

SUPPORTED_ITEM_TYPES = {"chart", "insight", "metric", "text"}
SUPPORTED_CHART_TYPES = {
    "trend",
    "histogram",
    "scatter",
    "donut",
    "bar",
    "box",
    "heatmap",
    "radar",
    "line",
    "area",
    "composed",
}
SUPPORTED_INSIGHT_TYPES = {
    "health_score",
    "correlation",
    "outlier",
    "distribution",
    "question",
    "overview",
    "general",
}


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------

DANGEROUS_PATTERNS = (
    "<script",
    "</script>",
    "javascript:",
    "data:text/html",
    "<iframe",
    "<embed",
    "<object",
    "onerror=",
    "onload=",
)


def _validate_safe_text(v: Optional[str], field_name: str) -> Optional[str]:
    """Ensure text fields do not contain executable script or HTML tags."""
    if v is None:
        return None
    lower_v = v.lower()
    for pattern in DANGEROUS_PATTERNS:
        if pattern in lower_v:
            raise ValueError(f"{field_name} contains prohibited executable content or script tag ('{pattern}').")
    return v


def _check_finite_numbers_and_depth(data: Any, current_depth: int = 1) -> None:
    """Recursively ensure that all numbers are finite, nesting depth is bounded, and no script tags exist."""
    if current_depth > MAX_PAYLOAD_NESTING_DEPTH:
        raise ValueError(f"Payload nesting exceeds maximum depth of {MAX_PAYLOAD_NESTING_DEPTH} levels.")

    if isinstance(data, str):
        _validate_safe_text(data, "Payload string")
    elif isinstance(data, float):
        if math.isnan(data) or math.isinf(data):
            raise ValueError("Payload contains invalid non-finite numeric value (NaN or Infinity).")
    elif isinstance(data, dict):
        for k, v in data.items():
            if not isinstance(k, str):
                raise ValueError("Payload dictionary keys must be strings.")
            _validate_safe_text(k, "Payload key")
            _check_finite_numbers_and_depth(v, current_depth + 1)
    elif isinstance(data, (list, tuple)):
        for item in data:
            _check_finite_numbers_and_depth(item, current_depth + 1)


def validate_artifact_payload(item_type: str, payload: Any) -> Dict[str, Any]:
    """Validate artifact snapshot shape, size, depth, and type-specific contracts."""
    if not isinstance(payload, dict):
        raise ValueError("artifact_payload must be a structured JSON object (dict).")

    # 1. Payload size boundary
    try:
        raw_json = json.dumps(payload, default=str)
    except Exception as exc:
        raise ValueError(f"artifact_payload serialization error: {exc}")

    if len(raw_json.encode("utf-8")) > MAX_ARTIFACT_PAYLOAD_BYTES:
        raise ValueError(
            f"artifact_payload exceeds maximum allowed limit of {MAX_ARTIFACT_PAYLOAD_BYTES} bytes (100 KB)."
        )

    # 2. Nesting depth and finite numbers check
    _check_finite_numbers_and_depth(payload)

    # 3. Type-specific contract checks
    if item_type == "chart":
        chart_type = payload.get("chart_type")
        if not chart_type or not isinstance(chart_type, str):
            raise ValueError("Chart artifact_payload requires a non-empty 'chart_type' string.")
        if chart_type.lower() not in SUPPORTED_CHART_TYPES:
            raise ValueError(
                f"Unsupported chart_type '{chart_type}'. Supported types: {sorted(SUPPORTED_CHART_TYPES)}"
            )

        data_points = payload.get("data_points")
        if data_points is not None:
            if not isinstance(data_points, list):
                raise ValueError("'data_points' in chart artifact must be a list.")
            if len(data_points) > MAX_CHART_DATA_POINTS:
                raise ValueError(
                    f"'data_points' exceeds maximum allowed limit of {MAX_CHART_DATA_POINTS} points."
                )

    elif item_type == "insight":
        insight_type = payload.get("insight_type")
        if not insight_type or not isinstance(insight_type, str):
            raise ValueError("Insight artifact_payload requires a non-empty 'insight_type' string.")
        if insight_type.lower() not in SUPPORTED_INSIGHT_TYPES:
            raise ValueError(
                f"Unsupported insight_type '{insight_type}'. Supported types: {sorted(SUPPORTED_INSIGHT_TYPES)}"
            )
        summary = payload.get("summary")
        if not summary or not isinstance(summary, str) or not summary.strip():
            raise ValueError("Insight artifact_payload requires a non-empty 'summary' text.")

    elif item_type == "metric":
        label = payload.get("label")
        if not label or not isinstance(label, str) or not label.strip():
            raise ValueError("Metric artifact_payload requires a non-empty 'label' string.")
        if "value" not in payload:
            raise ValueError("Metric artifact_payload requires a 'value' field.")

    elif item_type == "text":
        content = payload.get("content")
        if not content or not isinstance(content, str) or not content.strip():
            raise ValueError("Text artifact_payload requires a non-empty 'content' string.")
        if len(content) > 10000:
            raise ValueError("Text artifact content exceeds maximum length of 10000 characters.")

    return payload


# ---------------------------------------------------------------------------
# Report Item Schemas
# ---------------------------------------------------------------------------

class ReportItemCreate(BaseModel):
    """Request schema for pinning an artifact into a report."""

    item_type: str = Field(..., description="Artifact category: 'chart', 'insight', 'metric', 'text'")
    title: Optional[str] = Field(None, max_length=255, description="Artifact title")
    caption: Optional[str] = Field(None, max_length=5000, description="User commentary or annotation")
    position: Optional[int] = Field(None, ge=0, description="Target display position; defaults to next index")
    artifact_payload: Dict[str, Any] = Field(..., description="Structured snapshot required to render artifact")

    model_config = ConfigDict(extra="forbid")

    @field_validator("item_type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        clean = v.strip().lower() if isinstance(v, str) else ""
        if clean not in SUPPORTED_ITEM_TYPES:
            raise ValueError(f"Invalid item_type '{v}'. Supported: {sorted(SUPPORTED_ITEM_TYPES)}")
        return clean

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Item title")
                return clean
        return None

    @field_validator("caption")
    @classmethod
    def validate_caption(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Item caption")
                return clean
        return None

    @model_validator(mode="after")
    def validate_payload(self) -> ReportItemCreate:
        self.artifact_payload = validate_artifact_payload(self.item_type, self.artifact_payload)
        return self


class ReportItemUpdate(BaseModel):
    """Request schema for updating an existing pinned artifact."""

    title: Optional[str] = Field(None, max_length=255)
    caption: Optional[str] = Field(None, max_length=5000)
    position: Optional[int] = Field(None, ge=0)
    artifact_payload: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Item title")
                return clean
        return None

    @field_validator("caption")
    @classmethod
    def validate_caption(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Item caption")
                return clean
        return None


class ReportItemResponse(BaseModel):
    """Response schema for a report item."""

    id: uuid.UUID
    report_id: uuid.UUID
    item_type: str
    position: int
    title: Optional[str] = None
    caption: Optional[str] = None
    artifact_payload: Dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportItemsReorderRequest(BaseModel):
    """Request schema for atomically reordering report items."""

    item_ids: List[uuid.UUID] = Field(
        ...,
        min_length=1,
        description="Ordered list of all report item UUIDs belonging to this report",
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("item_ids")
    @classmethod
    def validate_unique_ids(cls, v: List[uuid.UUID]) -> List[uuid.UUID]:
        if len(v) != len(set(v)):
            raise ValueError("item_ids must not contain duplicate identifiers.")
        return v


# ---------------------------------------------------------------------------
# Report Schemas
# ---------------------------------------------------------------------------

class ReportCreate(BaseModel):
    """Request schema for creating an analytical report."""

    title: str = Field(..., min_length=1, max_length=255, description="Report title")
    dataset_id: uuid.UUID = Field(..., description="ID of the dataset backing this report")
    description: Optional[str] = Field(None, max_length=2000, description="Optional report summary")

    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        clean = v.strip() if isinstance(v, str) else ""
        if not clean:
            raise ValueError("Report title cannot be empty or whitespace.")
        _validate_safe_text(clean, "Report title")
        return clean

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Report description")
                return clean
        return None


class ReportUpdate(BaseModel):
    """Request schema for updating report title or description."""

    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)

    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if not clean:
                raise ValueError("Report title cannot be empty or whitespace.")
            _validate_safe_text(clean, "Report title")
            return clean
        return None

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if clean:
                _validate_safe_text(clean, "Report description")
                return clean
        return None


class ReportSummaryResponse(BaseModel):
    """Lightweight report summary for listing views."""

    id: uuid.UUID
    user_id: uuid.UUID
    dataset_id: Optional[uuid.UUID] = None
    dataset_name: Optional[str] = None
    title: str
    description: Optional[str] = None
    item_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportDetailResponse(ReportSummaryResponse):
    """Full report view with all contained items in display order."""

    items: List[ReportItemResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ReportListResponse(BaseModel):
    """Paginated report listing."""

    reports: List[ReportSummaryResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(from_attributes=True)


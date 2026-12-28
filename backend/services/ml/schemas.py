"""Pydantic schemas and typed data contracts for DataLens ML Predictive Engine (Phase 08 / DL-GAP-07)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator


class ProblemType(str, Enum):
    """Supported predictive modeling problem types."""
    REGRESSION = "regression"
    CLASSIFICATION = "classification"
    AUTO = "auto"


class TargetValidationResult(BaseModel):
    """Result of dataset readiness and target column validation."""
    target_column: str
    resolved_problem_type: str
    is_valid: bool
    total_rows: int
    usable_rows: int
    missing_target_rows: int
    missing_target_percentage: float
    distinct_classes_count: Optional[int] = None
    classes: Optional[List[Any]] = None
    is_imbalanced: bool = False
    minority_class_percentage: Optional[float] = None
    is_ambiguous: bool = False
    warnings: List[str] = Field(default_factory=list)
    error_message: Optional[str] = None


class FeatureScreeningItem(BaseModel):
    """Screening metadata and recommendation for an individual candidate feature."""
    name: str
    inferred_type: str  # "numeric" | "categorical" | "datetime" | "boolean"
    status: str  # "recommended" | "excluded_constant" | "excluded_identifier" | "excluded_high_cardinality" | "excluded_high_missingness" | "excluded_suspected_leakage" | "excluded_direct_leakage" | "excluded_target"
    recommendation_reason: str
    missing_percentage: float
    unique_count: int
    is_constant: bool = False
    is_unique: bool = False
    is_leakage_suspect: bool = False
    is_confirmed_direct_leakage: bool = False
    leakage_metric_value: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    median: Optional[float] = None
    top_categories: Optional[List[str]] = None


class FeatureScreeningResult(BaseModel):
    """Complete dataset feature screening report."""
    target_column: str
    resolved_problem_type: str
    features: List[FeatureScreeningItem]
    recommended_features: List[str]
    warnings: List[str] = Field(default_factory=list)


class ModelCandidateMetrics(BaseModel):
    """Cross-validation and evaluation metrics for a candidate model architecture."""
    algorithm_name: str
    primary_metric_name: str
    cv_primary_metric_mean: float
    cv_primary_metric_std: float
    cv_scores: List[float]
    all_cv_metrics: Dict[str, float] = Field(default_factory=dict)
    test_metrics: Optional[Dict[str, float]] = None


class FeatureDriver(BaseModel):
    """Normalized permutation feature importance score for a primary feature."""
    feature: str
    importance_percentage: float
    raw_score: float


class TrainingEngineResult(BaseModel):
    """Result of complete model training, selection, and validation."""
    target_column: str
    problem_type: str
    selected_features: List[str]
    best_algorithm_name: str
    fitted_pipeline: Any = Field(default=None, exclude=True)
    feature_schema: Dict[str, str]  # feature_name -> "numeric" | "categorical"
    baseline_scenario: Dict[str, Any]
    baseline_prediction: Optional[float] = None
    baseline_predicted_class: Optional[Any] = None
    baseline_probabilities: Optional[Dict[str, float]] = Field(
        default=None,
        description="Predicted class probabilities for the baseline scenario (raw estimator output, not calibrated).",
    )
    candidates: List[ModelCandidateMetrics]
    test_metrics: Dict[str, float]
    feature_drivers: List[FeatureDriver]
    total_training_rows: int
    train_split_rows: int
    test_split_rows: int
    cv_folds_used: int
    warnings: List[str] = Field(default_factory=list)

    model_config = {
        "arbitrary_types_allowed": True
    }


class SinglePredictionResult(BaseModel):
    """Response payload for a single-row interactive inference execution."""
    predicted_value: Optional[float] = None
    predicted_class: Optional[Any] = None
    probabilities: Optional[Dict[str, float]] = Field(
        default=None,
        description="Predicted class probabilities (raw estimator output, not calibrated).",
    )
    baseline_value: Optional[float] = None
    delta_value: Optional[float] = None
    delta_percentage: Optional[float] = None
    latency_ms: float = 0.0


class ModelArtifactMetadata(BaseModel):
    """Metadata describing a persisted ML model artifact inside managed storage.

    Returned by ModelStorageEngine upon saving or inspecting an artifact so that
    higher-level persistence services (e.g. ModelRegistry) can store and supply
    authoritative SHA-256 checksums for verified loading.
    """
    model_id: str = Field(..., description="Canonical lowercase UUIDv4 string of the model.")
    user_id: str = Field(..., description="Canonical lowercase UUID string of the tenant owner.")
    dataset_id: str = Field(..., description="Canonical lowercase UUID string of the dataset.")
    relative_path: str = Field(
        ...,
        description="Managed relative path within storage root (<user_id>/<dataset_id>/<model_id>.joblib).",
    )
    sha256_checksum: str = Field(
        ...,
        min_length=64,
        max_length=64,
        description="64-character lowercase hexadecimal SHA-256 digest of the serialized artifact.",
    )
    artifact_generation: str = Field(
        default="",
        description="Unique artifact generation identity (defaults to the generation-stamped sha256_checksum).",
    )
    size_bytes: int = Field(..., gt=0, description="Exact artifact file size in bytes.")
    created_at: str = Field(..., description="ISO-8601 UTC timestamp when the artifact was persisted.")

    @model_validator(mode="after")
    def _ensure_artifact_generation(self) -> "ModelArtifactMetadata":
        if not self.artifact_generation and self.sha256_checksum:
            self.artifact_generation = self.sha256_checksum.strip().lower()
        return self



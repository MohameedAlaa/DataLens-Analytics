"""SQLAlchemy models for ML model persistence and dataset deletion tombstones (Phase 08 / Mission 02 Step 2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from db.base import Base

if TYPE_CHECKING:
    from db.models.core import Dataset
    from db.models.user import User

# Dialect-agnostic JSONB type (JSONB on PostgreSQL, JSON on SQLite test engine)
JSON_TYPE = JSONB().with_variant(JSON(), "sqlite")

# Canonical SQLite trigger DDL for automatic dataset deletion tombstone recording
SQLITE_TOMBSTONE_TRIGGER_NAME = "trg_datasets_record_storage_tombstone_sqlite"

_SQLITE_NORM_OLD_ID = (
    "CASE WHEN length(CAST(OLD.id AS TEXT)) = 32 THEN "
    "lower("
    "substr(CAST(OLD.id AS TEXT), 1, 8) || '-' || "
    "substr(CAST(OLD.id AS TEXT), 9, 4) || '-' || "
    "substr(CAST(OLD.id AS TEXT), 13, 4) || '-' || "
    "substr(CAST(OLD.id AS TEXT), 17, 4) || '-' || "
    "substr(CAST(OLD.id AS TEXT), 21, 12)"
    ") ELSE lower(CAST(OLD.id AS TEXT)) END"
)

_SQLITE_NORM_OLD_USER_ID = (
    "CASE WHEN OLD.user_id IS NULL THEN NULL "
    "WHEN length(CAST(OLD.user_id AS TEXT)) = 32 THEN "
    "lower("
    "substr(CAST(OLD.user_id AS TEXT), 1, 8) || '-' || "
    "substr(CAST(OLD.user_id AS TEXT), 9, 4) || '-' || "
    "substr(CAST(OLD.user_id AS TEXT), 13, 4) || '-' || "
    "substr(CAST(OLD.user_id AS TEXT), 17, 4) || '-' || "
    "substr(CAST(OLD.user_id AS TEXT), 21, 12)"
    ") ELSE lower(CAST(OLD.user_id AS TEXT)) END"
)

_SQLITE_EXPECTED_DATASET_PATH = (
    f"CASE WHEN OLD.user_id IS NOT NULL THEN ({_SQLITE_NORM_OLD_USER_ID} || '/' || {_SQLITE_NORM_OLD_ID}) "
    f"ELSE {_SQLITE_NORM_OLD_ID} END"
)

_SQLITE_EXPECTED_MODEL_PATH = (
    f"CASE WHEN OLD.user_id IS NOT NULL THEN ({_SQLITE_NORM_OLD_USER_ID} || '/' || {_SQLITE_NORM_OLD_ID}) "
    "ELSE NULL END"
)

SQLITE_CREATE_TOMBSTONE_TRIGGER_SQL = f"""
CREATE TRIGGER IF NOT EXISTS {SQLITE_TOMBSTONE_TRIGGER_NAME}
AFTER DELETE ON datasets
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN (
            (
                CASE
                    WHEN user_id IS NULL THEN NULL
                    WHEN length(CAST(user_id AS TEXT)) = 32 THEN
                        lower(
                            substr(CAST(user_id AS TEXT), 1, 8) || '-' ||
                            substr(CAST(user_id AS TEXT), 9, 4) || '-' ||
                            substr(CAST(user_id AS TEXT), 13, 4) || '-' ||
                            substr(CAST(user_id AS TEXT), 17, 4) || '-' ||
                            substr(CAST(user_id AS TEXT), 21, 12)
                        )
                    ELSE lower(CAST(user_id AS TEXT))
                END
                IS NOT ({_SQLITE_NORM_OLD_USER_ID})
            )
            OR (dataset_storage_path IS NOT ({_SQLITE_EXPECTED_DATASET_PATH}))
            OR (model_storage_path IS NOT ({_SQLITE_EXPECTED_MODEL_PATH}))
            OR (OLD.user_id IS NULL AND models_cleared = 0)
        )
        THEN RAISE(ABORT, 'Dataset storage tombstone conflict: existing tombstone ownership or storage namespace does not match deleted dataset.')
    END
    FROM dataset_storage_tombstones
    WHERE dataset_id = OLD.id;

    INSERT INTO dataset_storage_tombstones (
        dataset_id,
        user_id,
        dataset_storage_path,
        model_storage_path,
        models_cleared,
        dataset_files_cleared,
        vectors_cleared,
        cache_cleared,
        retry_count,
        last_error,
        created_at,
        updated_at
    )
    VALUES (
        OLD.id,
        OLD.user_id,
        {_SQLITE_EXPECTED_DATASET_PATH},
        {_SQLITE_EXPECTED_MODEL_PATH},
        CASE WHEN OLD.user_id IS NOT NULL THEN 0 ELSE 1 END,
        0,
        0,
        0,
        0,
        NULL,
        CURRENT_TIMESTAMP,
        CURRENT_TIMESTAMP
    )
    ON CONFLICT(dataset_id) DO UPDATE SET
        models_cleared = CASE
            WHEN dataset_storage_tombstones.models_cleared = 1 THEN 1
            ELSE excluded.models_cleared
        END,
        dataset_files_cleared = dataset_storage_tombstones.dataset_files_cleared,
        vectors_cleared = dataset_storage_tombstones.vectors_cleared,
        cache_cleared = dataset_storage_tombstones.cache_cleared,
        retry_count = dataset_storage_tombstones.retry_count,
        last_error = dataset_storage_tombstones.last_error,
        updated_at = CURRENT_TIMESTAMP;
END;
"""

SQLITE_DROP_TOMBSTONE_TRIGGER_SQL = f"DROP TRIGGER IF EXISTS {SQLITE_TOMBSTONE_TRIGGER_NAME};"


class MLModel(Base):
    """Persistent metadata record for a trained DataLens Machine Learning model artifact."""

    __tablename__ = "ml_models"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_ml_models_user_id_users",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["user_id", "dataset_id"],
            ["datasets.user_id", "datasets.id"],
            name="fk_ml_models_user_dataset_datasets",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "user_id",
            "dataset_id",
            "idempotency_key",
            name="uq_ml_models_idempotency",
        ),
        CheckConstraint(
            "status IN ('active', 'archived', 'corrupted', 'failed')",
            name="ck_ml_models_status",
        ),
        CheckConstraint(
            "problem_type IN ('regression', 'classification')",
            name="ck_ml_models_problem_type",
        ),
        CheckConstraint(
            "length(artifact_checksum) = 64",
            name="ck_ml_models_artifact_checksum_length",
        ),
        CheckConstraint(
            "length(artifact_path) > 0 AND artifact_path NOT LIKE '/%' AND artifact_path NOT LIKE '\\%' AND artifact_path NOT LIKE '%..%'",
            name="ck_ml_models_artifact_path_relative",
        ),
        CheckConstraint(
            "artifact_size_bytes > 0",
            name="ck_ml_models_artifact_size_positive",
        ),
        Index("ix_ml_models_user_id_dataset_id", "user_id", "dataset_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        index=True,
        nullable=False,
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        default="Trained Model",
        server_default="Trained Model",
        nullable=False,
    )
    target_column: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    problem_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,  # 'regression' | 'classification'
    )
    algorithm_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,  # e.g. 'Ridge', 'RandomForestRegressor', 'LogisticRegression'
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="active",
        server_default="active",
        index=True,
        nullable=False,  # 'active' | 'archived' | 'corrupted'
    )
    artifact_path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,  # Canonical relative path: "<user_id>/<dataset_id>/<model_id>.joblib"
    )
    artifact_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        default=1,
        server_default="1",
        nullable=False,
    )
    artifact_checksum: Mapped[str] = mapped_column(
        String(64),
        nullable=False,  # 64-character lowercase hexadecimal SHA-256 digest
    )
    metrics: Mapped[Dict[str, Any]] = mapped_column(
        JSON_TYPE,
        nullable=False,
    )
    feature_schema: Mapped[Dict[str, str]] = mapped_column(
        JSON_TYPE,
        nullable=False,  # feature_name -> "numeric" | "categorical"
    )
    selected_features: Mapped[List[str]] = mapped_column(
        JSON_TYPE,
        default=list,
        nullable=False,
    )
    feature_drivers: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Normalized permutation importance drivers
    )
    baseline_scenario: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Median/mode feature values for What-If baseline
    )
    baseline_prediction: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,  # Regression baseline numeric prediction
    )
    baseline_predicted_class: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,  # Classification baseline predicted class label
    )
    baseline_probabilities: Mapped[Optional[Dict[str, float]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Classification baseline class probability distribution
    )
    training_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Row splits, CV folds, warnings, hyperparameters
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )
    request_fingerprint: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    user: Mapped[User] = relationship(
        "User",
        back_populates="ml_models",
        foreign_keys=[user_id],
        overlaps="dataset,ml_models",
    )
    dataset: Mapped[Dataset] = relationship(
        "Dataset",
        back_populates="ml_models",
        primaryjoin="and_(MLModel.user_id == Dataset.user_id, MLModel.dataset_id == Dataset.id)",
        foreign_keys=[user_id, dataset_id],
        overlaps="user,ml_models",
    )

    def __init__(self, **kwargs: Any) -> None:
        # Support descriptive alias kwargs while preserving canonical column names
        if "model_type" in kwargs and "algorithm_name" not in kwargs:
            kwargs["algorithm_name"] = kwargs.pop("model_type")
        if "task_type" in kwargs and "problem_type" not in kwargs:
            kwargs["problem_type"] = kwargs.pop("task_type")
        if "feature_importance" in kwargs and "feature_drivers" not in kwargs:
            kwargs["feature_drivers"] = kwargs.pop("feature_importance")
        if "sha256_checksum" in kwargs and "artifact_checksum" not in kwargs:
            kwargs["artifact_checksum"] = kwargs.pop("sha256_checksum")
        if "artifact_sha256" in kwargs and "artifact_checksum" not in kwargs:
            kwargs["artifact_checksum"] = kwargs.pop("artifact_sha256")
        if "selected_features" not in kwargs and isinstance(kwargs.get("feature_schema"), dict):
            kwargs["selected_features"] = list(kwargs["feature_schema"].keys())
        if "name" not in kwargs:
            algo = kwargs.get("algorithm_name", "Model")
            target = kwargs.get("target_column", "target")
            kwargs["name"] = f"{algo}:{target}"
        super().__init__(**kwargs)

    @property
    def model_type(self) -> str:
        """Alias for algorithm_name."""
        return self.algorithm_name

    @model_type.setter
    def model_type(self, value: str) -> None:
        self.algorithm_name = value

    @property
    def task_type(self) -> str:
        """Alias for problem_type."""
        return self.problem_type

    @task_type.setter
    def task_type(self, value: str) -> None:
        self.problem_type = value

    @property
    def feature_importance(self) -> Optional[List[Dict[str, Any]]]:
        """Alias for feature_drivers."""
        return self.feature_drivers

    @feature_importance.setter
    def feature_importance(self, value: Optional[List[Dict[str, Any]]]) -> None:
        self.feature_drivers = value

    @property
    def sha256_checksum(self) -> str:
        """Alias for artifact_checksum."""
        return self.artifact_checksum

    @sha256_checksum.setter
    def sha256_checksum(self, value: str) -> None:
        self.artifact_checksum = value

    @validates("baseline_predicted_class")
    def _normalize_baseline_predicted_class(self, key: str, value: Any) -> Optional[str]:
        if value is None:
            return None
        return str(value)

    @validates("artifact_checksum")
    def _normalize_artifact_checksum(self, key: str, value: Optional[str]) -> Optional[str]:
        if value is None or not isinstance(value, str):
            return value
        return value.strip().lower()


class DatasetStorageTombstone(Base):
    """Durable per-resource recovery tombstone for dataset and ML artifact cleanup.

    Survives deletion of both the Dataset and User rows (no cascading FK on user_id).
    Supports both tenant-owned datasets and legacy Phase 01 unowned datasets (user_id IS NULL).
    """

    __tablename__ = "dataset_storage_tombstones"
    __table_args__ = (
        CheckConstraint(
            "retry_count >= 0",
            name="ck_dataset_storage_tombstones_retry_count_non_negative",
        ),
        CheckConstraint(
            "length(dataset_storage_path) > 0 "
            "AND dataset_storage_path NOT LIKE '/%' "
            "AND dataset_storage_path NOT LIKE '\\%' "
            "AND dataset_storage_path NOT LIKE '%..%' "
            "AND (model_storage_path IS NULL OR ("
            "length(model_storage_path) > 0 "
            "AND model_storage_path NOT LIKE '/%' "
            "AND model_storage_path NOT LIKE '\\%' "
            "AND model_storage_path NOT LIKE '%..%'"
            "))",
            name="ck_dataset_storage_tombstones_paths_relative",
        ),
        CheckConstraint(
            "(user_id IS NOT NULL AND model_storage_path IS NOT NULL) "
            "OR (user_id IS NULL AND model_storage_path IS NULL AND models_cleared = true)",
            name="ck_dataset_storage_tombstones_legacy_coherence",
        ),
    )

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        nullable=False,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        index=True,
        nullable=True,  # Nullable for legacy unowned datasets; NO FK to users.id
    )
    dataset_storage_path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,  # Owned: "<user_id>/<dataset_id>"; Legacy: "<dataset_id>"
    )
    model_storage_path: Mapped[Optional[str]] = mapped_column(
        String(1024),
        nullable=True,  # Owned: "<user_id>/<dataset_id>"; Legacy: NULL
    )
    models_cleared: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=sa.false(),
        nullable=False,
    )
    dataset_files_cleared: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=sa.false(),
        nullable=False,
    )
    vectors_cleared: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=sa.false(),
        nullable=False,
    )
    cache_cleared: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=sa.false(),
        nullable=False,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    last_error: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "parquet_cleared" in kwargs and "dataset_files_cleared" not in kwargs:
            kwargs["dataset_files_cleared"] = kwargs.pop("parquet_cleared")
        super().__init__(**kwargs)

    @property
    def parquet_cleared(self) -> bool:
        """Alias for dataset_files_cleared."""
        return self.dataset_files_cleared

    @parquet_cleared.setter
    def parquet_cleared(self, value: bool) -> None:
        self.dataset_files_cleared = value


def install_sqlite_dataset_tombstone_trigger(connection: sa.engine.Connection) -> None:
    """Install the SQLite AFTER DELETE ON datasets tombstone trigger when both tables exist."""
    if connection.dialect.name != "sqlite":
        return
    tables = {
        row[0]
        for row in connection.execute(
            sa.text(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('datasets', 'dataset_storage_tombstones')"
            )
        ).fetchall()
    }
    if {"datasets", "dataset_storage_tombstones"}.issubset(tables):
        connection.execute(sa.text(SQLITE_CREATE_TOMBSTONE_TRIGGER_SQL))


@event.listens_for(Base.metadata, "after_create")
def _after_create_sqlite_tombstone_trigger(
    target: sa.MetaData, connection: sa.engine.Connection, **kwargs: Any
) -> None:
    install_sqlite_dataset_tombstone_trigger(connection)


import sys as _sys

if __name__ in _sys.modules:
    _sys.modules["db.models.ml_model"] = _sys.modules[__name__]
    _sys.modules["backend.db.models.ml_model"] = _sys.modules[__name__]



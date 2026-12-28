"""Dataset, Conversation, Message, ProcessingJob, and AuditLog models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.elements import conv

from db.base import Base

if TYPE_CHECKING:
    from db.models.ml_model import MLModel
    from db.models.user import User

# Dialect-agnostic JSONB type (JSONB on PostgreSQL, JSON on SQLite test engine)
JSON_TYPE = JSONB().with_variant(JSON(), "sqlite")


class Dataset(Base):
    """Dataset metadata record backing uploaded and analyzed files."""

    __tablename__ = "datasets"
    __table_args__ = (
        UniqueConstraint("user_id", "id", name="uq_datasets_user_id_id"),
        CheckConstraint(
            "indexing_status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED')",
            name=conv("ck_datasets_indexing_status_valid"),
        ),
        CheckConstraint(
            "storage_state IN ('AVAILABLE', 'EPHEMERAL_EXPIRED')",
            name=conv("ck_datasets_storage_state_valid"),
        ),
        CheckConstraint(
            "active_vector_version IS NULL OR length(trim(active_vector_version)) > 0",
            name=conv("ck_datasets_active_vector_version_non_empty"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,  # Nullable for anonymous/unauthenticated datasets in Phase 01
    )
    filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    storage_path: Mapped[Optional[str]] = mapped_column(
        String(1024),
        nullable=True,
    )
    file_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    row_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    column_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    columns_metadata: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(
        JSON_TYPE,
        nullable=True,
    )
    summary_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,
    )
    indexing_status: Mapped[str] = mapped_column(
        String(32),
        default="PENDING",
        server_default="PENDING",
        nullable=False,  # 'PENDING' | 'PROCESSING' | 'READY' | 'FAILED'
    )
    active_vector_version: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,  # Canonical format: v_{job_id.hex}_e{claim_epoch}
    )
    storage_state: Mapped[str] = mapped_column(
        String(32),
        default="AVAILABLE",
        server_default="AVAILABLE",
        nullable=False,  # 'AVAILABLE' | 'EPHEMERAL_EXPIRED'
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    user: Mapped[Optional[User]] = relationship("User", back_populates="datasets")
    conversations: Mapped[List[Conversation]] = relationship(
        "Conversation",
        back_populates="dataset",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    processing_jobs: Mapped[List[ProcessingJob]] = relationship(
        "ProcessingJob",
        back_populates="dataset",
        primaryjoin="and_(Dataset.user_id == ProcessingJob.user_id, Dataset.id == ProcessingJob.dataset_id)",
        foreign_keys="[ProcessingJob.user_id, ProcessingJob.dataset_id]",
        cascade="all, delete-orphan",
        lazy="selectin",
        overlaps="user,processing_jobs",
    )
    reports: Mapped[List[Report]] = relationship(
        "Report",
        back_populates="dataset",
        lazy="selectin",
    )
    ml_models: Mapped[List[MLModel]] = relationship(
        "MLModel",
        back_populates="dataset",
        primaryjoin="and_(Dataset.user_id == MLModel.user_id, Dataset.id == MLModel.dataset_id)",
        foreign_keys="[MLModel.user_id, MLModel.dataset_id]",
        cascade="all, delete-orphan",
        lazy="selectin",
        overlaps="user,ml_models",
    )


class Conversation(Base):
    """Chat conversation history thread scoped to a specific dataset."""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    title: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    dataset: Mapped[Dataset] = relationship("Dataset", back_populates="conversations")
    user: Mapped[Optional[User]] = relationship("User", back_populates="conversations")
    messages: Mapped[List[Message]] = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Message(Base):
    """Individual message turn in a dataset conversation."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,  # e.g., 'user', 'assistant', 'system'
    )
    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    mode: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,  # e.g., 'rag', 'analytics', 'general'
    )
    citations: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Stores array of canonical citation metadata
    )
    analytics: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Stores deterministic analytics payload
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    conversation: Mapped[Conversation] = relationship("Conversation", back_populates="messages")


class ProcessingJob(Base):
    """Background or async processing job for dataset ingestion and analysis."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "dataset_id"],
            ["datasets.user_id", "datasets.id"],
            name="fk_processing_jobs_user_dataset_datasets",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name=conv("ck_processing_jobs_status_valid"),
        ),
        CheckConstraint(
            "length(trim(job_type)) > 0",
            name=conv("ck_processing_jobs_job_type_non_empty"),
        ),
        CheckConstraint(
            "claim_epoch >= 0 AND attempt_count >= 0 "
            "AND max_attempts >= 1 AND shutdown_yield_count >= 0",
            name=conv("ck_processing_jobs_counters_valid"),
        ),
        CheckConstraint(
            "(status = 'processing' "
            "AND locked_by IS NOT NULL "
            "AND length(trim(locked_by)) > 0 "
            "AND locked_at IS NOT NULL "
            "AND lease_expires_at IS NOT NULL "
            "AND lease_expires_at >= locked_at "
            "AND claim_epoch >= 1 "
            "AND completed_at IS NULL) "
            "OR "
            "(status <> 'processing' "
            "AND locked_by IS NULL "
            "AND locked_at IS NULL "
            "AND lease_expires_at IS NULL)",
            name=conv("ck_processing_jobs_lease_coherence"),
        ),
        CheckConstraint(
            "status <> 'pending' OR completed_at IS NULL",
            name=conv("ck_processing_jobs_pending_completed_at_null"),
        ),
        Index(
            "uq_processing_jobs_active_vector_per_dataset",
            "dataset_id",
            unique=True,
            postgresql_where=text(
                "status IN ('pending', 'processing') "
                "AND job_type IN ('ingestion', 'vector_rebuild')"
            ),
            sqlite_where=text(
                "status IN ('pending', 'processing') "
                "AND job_type IN ('ingestion', 'vector_rebuild')"
            ),
        ),
        Index(
            "uq_processing_jobs_active_non_vector_per_dataset_type",
            "dataset_id",
            "job_type",
            unique=True,
            postgresql_where=text(
                "status IN ('pending', 'processing') "
                "AND job_type NOT IN ('ingestion', 'vector_rebuild')"
            ),
            sqlite_where=text(
                "status IN ('pending', 'processing') "
                "AND job_type NOT IN ('ingestion', 'vector_rebuild')"
            ),
        ),
        Index(
            "ix_processing_jobs_pending_claim",
            "job_type",
            "available_at",
            "created_at",
            "id",
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index(
            "ix_processing_jobs_processing_lease",
            "lease_expires_at",
            "id",
            postgresql_where=text("status = 'processing' AND lease_expires_at IS NOT NULL"),
            sqlite_where=text("status = 'processing' AND lease_expires_at IS NOT NULL"),
        ),
        Index("ix_processing_jobs_user_id_dataset_id", "user_id", "dataset_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    job_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,  # e.g., 'ingestion', 'vector_rebuild', 'ml_training'
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="pending",
        server_default="pending",
        index=True,
        nullable=False,  # 'pending', 'processing', 'completed', 'failed'
    )
    claim_epoch: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        server_default="0",
        nullable=False,
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer,
        default=4,
        server_default="4",
        nullable=False,
    )
    shutdown_yield_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    locked_by: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )
    locked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    worker_heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    metadata_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    dataset: Mapped[Dataset] = relationship(
        "Dataset",
        back_populates="processing_jobs",
        primaryjoin="and_(ProcessingJob.user_id == Dataset.user_id, ProcessingJob.dataset_id == Dataset.id)",
        foreign_keys=[user_id, dataset_id],
        overlaps="user,processing_jobs",
    )
    user: Mapped[User] = relationship(
        "User",
        back_populates="processing_jobs",
        foreign_keys=[user_id],
        overlaps="dataset,processing_jobs",
    )


class AuditLog(Base):
    """Immutable audit trail for security events, user operations, and data actions."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    action: Mapped[str] = mapped_column(
        String(100),
        index=True,
        nullable=False,  # e.g., 'auth.login', 'dataset.upload', 'dataset.delete'
    )
    entity_type: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,  # e.g., 'dataset', 'user', 'session'
    )
    entity_id: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(45),
        nullable=True,
    )
    user_agent: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON_TYPE,
        nullable=True,  # Structured metadata; NEVER sensitive secrets or raw datasets
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )

    user: Mapped[Optional[User]] = relationship("User", back_populates="audit_logs")


class Report(Base):
    """Analytical report grouping pinned charts, insights, and commentary."""

    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    dataset_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    dataset_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    user: Mapped[User] = relationship("User", back_populates="reports")
    dataset: Mapped[Optional[Dataset]] = relationship("Dataset", back_populates="reports")
    items: Mapped[List[ReportItem]] = relationship(
        "ReportItem",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportItem.position",
        lazy="selectin",
    )


class ReportItem(Base):
    """Pinned analytical artifact (chart, AI insight, metric, or note) within a report."""

    __tablename__ = "report_items"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reports.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    item_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,  # 'chart', 'insight', 'metric', 'text'
    )
    position: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    title: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    caption: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    artifact_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON_TYPE,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationship
    report: Mapped[Report] = relationship("Report", back_populates="items")

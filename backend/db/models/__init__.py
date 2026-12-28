"""Export all database models for declarative metadata discovery."""

from db.models.core import (
    AuditLog,
    Conversation,
    Dataset,
    Message,
    ProcessingJob,
    Report,
    ReportItem,
)
from db.models.ml_model import DatasetStorageTombstone, MLModel
from db.models.user import Account, OTPChallenge, Session, User

__all__ = [
    "User",
    "Account",
    "Session",
    "OTPChallenge",
    "Dataset",
    "Conversation",
    "Message",
    "ProcessingJob",
    "AuditLog",
    "Report",
    "ReportItem",
    "MLModel",
    "DatasetStorageTombstone",
]

import sys as _sys

if __name__ in _sys.modules:
    _sys.modules["db.models"] = _sys.modules[__name__]
    _sys.modules["backend.db.models"] = _sys.modules[__name__]


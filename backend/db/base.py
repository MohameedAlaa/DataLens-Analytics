"""Declarative Base with standardized constraint naming conventions."""

import sys
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Standardized constraint naming convention for predictable Alembic migrations
POSTGRES_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared declarative base for all DataLens ORM models."""

    metadata = MetaData(naming_convention=POSTGRES_NAMING_CONVENTION)


if __name__ in sys.modules:
    sys.modules["db.base"] = sys.modules[__name__]
    sys.modules["backend.db.base"] = sys.modules[__name__]

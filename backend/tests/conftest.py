"""Shared pytest fixtures for DataLens Analytics backend test suite.

Includes:
- FastAPI TestClient / AsyncClient
- DatasetManager state reset before each test
- Rate limiter disabled for test speed
- Mock AI API calls
- Helper functions to generate synthetic CSV/Excel bytes
"""

import io
import os
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
import pytest
from httpx import ASGITransport, AsyncClient
from fastapi.testclient import TestClient

# Explicit test environment before importing app/config so pytest runs without
# requiring production signing secrets while production code remains fail-closed.
os.environ.setdefault("APP_ENV", "test")

from app import app, limiter
from api_helpers import _context_cache
from db.models.user import User

DEFAULT_TEST_USER_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
default_test_user = User(
    id=DEFAULT_TEST_USER_ID,
    email="testuser@datalens.internal",
    full_name="Test User",
    password_hash="mock_hashed_password",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    """Reset in-memory dataset manager, rate limiter, and chat context cache before every test."""
    from config import settings as app_settings
    monkeypatch.setattr(app_settings, "app_env", "development")
    monkeypatch.setenv("APP_ENV", "development")

    if limiter is not None:
        limiter.enabled = False

    # Ensure hermetic testing: use built-in deterministic pseudo-embeddings instead of live Gemini API
    from services.ai.embeddings.embedding_service import GeminiEmbeddingService
    monkeypatch.setattr(
        GeminiEmbeddingService,
        "_embed_batch",
        lambda self, texts: [self._deterministic_pseudo_embedding(t) for t in texts],
    )

    dataset_manager = app.state.dataset_manager
    from dataset_manager import DiskStorageEngine, InMemoryStorageEngine, dataset_manager as module_dm

    # Guard persistent disk storage: never allow test fixtures to write to or purge non-ephemeral disk directories
    if isinstance(dataset_manager._engine, DiskStorageEngine) and not dataset_manager._engine._is_safe_ephemeral_test_dir():
        monkeypatch.setattr(dataset_manager, "_engine", InMemoryStorageEngine())
    if isinstance(module_dm._engine, DiskStorageEngine) and not module_dm._engine._is_safe_ephemeral_test_dir():
        monkeypatch.setattr(module_dm, "_engine", InMemoryStorageEngine())

    # Clear isolated test datasets
    if hasattr(dataset_manager, "_internal_purge_all_for_testing"):
        dataset_manager._internal_purge_all_for_testing()
    for item in list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID))):
        dataset_id = item["dataset_id"] if isinstance(item, dict) else item
        dataset_manager.delete_dataset(dataset_id, user_id=str(DEFAULT_TEST_USER_ID))

    # Clear context cache
    _context_cache.clear()

    # Isolate database session dependency by default so unit tests never hit live PostgreSQL (datalens_dev)
    from app import get_optional_db_session
    mock_db = _MockTestDBSession()
    app.dependency_overrides[get_optional_db_session] = lambda: mock_db

    yield

    app.dependency_overrides.pop(get_optional_db_session, None)

    # Cleanup isolated test state after test
    if hasattr(dataset_manager, "_internal_purge_all_for_testing"):
        dataset_manager._internal_purge_all_for_testing()
    for item in list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID))):
        dataset_id = item["dataset_id"] if isinstance(item, dict) else item
        dataset_manager.delete_dataset(dataset_id, user_id=str(DEFAULT_TEST_USER_ID))
    _context_cache.clear()


class _MockTestDBSession:
    """Mock database session representing an active authenticated user in unit tests."""
    def __init__(self, user_id=None):
        self.user_id = user_id
        self._items = []

    def _resolve_user_id(self):
        if self.user_id is not None:
            return self.user_id
        from routes.auth import get_current_verified_user, get_current_user
        override = app.dependency_overrides.get(get_current_verified_user) or app.dependency_overrides.get(get_current_user)
        if override:
            try:
                u = override()
                return getattr(u, "id", DEFAULT_TEST_USER_ID)
            except Exception:
                pass
        return DEFAULT_TEST_USER_ID

    def add(self, item):
        self._items.append(item)

    async def execute(self, stmt):
        class _MockResult:
            def __init__(self, uid_resolver):
                self._uid_resolver = uid_resolver
            def scalar_one_or_none(self):
                return self._uid_resolver()
            def scalars(self):
                class _MockScalars:
                    def all(self):
                        return []
                return _MockScalars()
        return _MockResult(self._resolve_user_id)

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def close(self):
        pass


@pytest.fixture
def client():
    """Synchronous TestClient fixture with default authenticated verified user."""
    from routes.auth import get_current_verified_user, get_current_user
    from app import get_optional_db_session
    mock_db = _MockTestDBSession()
    app.dependency_overrides[get_current_verified_user] = lambda: default_test_user
    app.dependency_overrides[get_current_user] = lambda: default_test_user
    app.dependency_overrides[get_optional_db_session] = lambda: mock_db
    try:
        with TestClient(app) as tc:
            yield tc
    finally:
        app.dependency_overrides.pop(get_current_verified_user, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    """Asynchronous AsyncClient fixture with default authenticated verified user."""
    from routes.auth import get_current_verified_user, get_current_user
    from app import get_optional_db_session
    mock_db = _MockTestDBSession()
    app.dependency_overrides[get_current_verified_user] = lambda: default_test_user
    app.dependency_overrides[get_current_user] = lambda: default_test_user
    app.dependency_overrides[get_optional_db_session] = lambda: mock_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as ac:
            yield ac
    finally:
        app.dependency_overrides.pop(get_current_verified_user, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.fixture
def make_csv():
    """Factory fixture to build CSV bytes."""

    def _make_csv(
        content: str = "name,age,city\nAlice,30,New York\nBob,25,London\nCharlie,35,Paris"
    ) -> bytes:
        return content.encode("utf-8")

    return _make_csv


@pytest.fixture
def mock_ai_response(monkeypatch):
    """Mock `generate_chat_response_async` in app module to return a predictable response by default."""
    async def _mock_generate(*args, **kwargs):
        return {"response": "Mocked AI answer about dataset."}

    monkeypatch.setattr("app.generate_chat_response_async", _mock_generate)

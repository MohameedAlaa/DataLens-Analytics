"""Unit tests for file upload, validation, CSV parsing, and upload limits."""

import io
import pytest
import pandas as pd


def test_upload_valid_csv(client, make_csv):
    """Test successful upload of a valid CSV file."""
    csv_bytes = make_csv("id,name,val\n1,Alpha,10.5\n2,Beta,20.0")
    files = {"file": ("test.csv", csv_bytes, "text/csv")}

    response = client.post("/upload", files=files)
    assert response.status_code == 200

    data = response.json()
    assert "dataset_id" in data
    assert data["filename"] == "test.csv"
    assert data["shape"] == [2, 3]
    assert data["columns"] == ["id", "name", "val"]
    assert len(data["preview"]) == 2


def test_upload_valid_excel(client):
    """Test successful upload of a valid Excel (.xlsx) file."""
    df = pd.DataFrame({"colA": [1, 2], "colB": ["x", "y"]})
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
    excel_bytes = out.getvalue()

    files = {
        "file": (
            "test.xlsx",
            excel_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }

    response = client.post("/upload", files=files)
    assert response.status_code == 200

    data = response.json()
    assert "dataset_id" in data
    assert data["filename"] == "test.xlsx"
    assert data["shape"] == [2, 2]


def test_upload_missing_filename(client):
    """Test upload request with missing filename."""
    files = {"file": ("", b"data", "text/csv")}
    response = client.post("/upload", files=files)
    assert response.status_code in (400, 422)


def test_upload_invalid_extension(client):
    """Test upload request with unsupported extension (.txt)."""
    files = {"file": ("test.txt", b"some text content", "text/plain")}
    response = client.post("/upload", files=files)
    assert response.status_code == 400
    data = response.json()
    assert "detail" in data or "error" in data


def test_upload_empty_file_0bytes(client):
    """Test uploading an empty file (0 bytes)."""
    files = {"file": ("empty.csv", b"", "text/csv")}
    response = client.post("/upload", files=files)
    assert response.status_code == 400
    data = response.json()
    assert "empty" in str(data).lower()


def test_upload_empty_csv_no_rows(client):
    """Test uploading a CSV with header only and 0 data rows."""
    files = {"file": ("norows.csv", b"col1,col2\n", "text/csv")}
    response = client.post("/upload", files=files)
    assert response.status_code == 400
    data = response.json()
    assert "no data rows" in str(data).lower() or "empty" in str(data).lower()


def test_upload_duplicate_columns(client):
    """Test uploading a CSV containing duplicate column names."""
    csv_bytes = b"colA,colB,colA\n1,2,3\n4,5,6"
    files = {"file": ("dups.csv", csv_bytes, "text/csv")}
    response = client.post("/upload", files=files)
    assert response.status_code == 400
    assert "duplicate" in str(response.json()).lower()


def test_upload_magic_bytes_blocked_binary(client):
    """Test uploading an executable / binary file spoofed with a .csv extension."""
    # PE Header magic bytes: MZ\x90\x00...
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00"
    files = {"file": ("malicious.csv", fake_exe, "text/csv")}
    response = client.post("/upload", files=files)
    assert response.status_code == 400
    assert "binary" in str(response.json()).lower() or "executable" in str(response.json()).lower()


def test_upload_file_size_exceeded(client, monkeypatch):
    """Test file size limit validation (e.g. 413 error when exceeding max allowed bytes)."""
    from config import settings

    # Set temporary small max upload limit for testing (e.g. 50 bytes)
    monkeypatch.setattr(settings, "max_upload_bytes", 50)

    large_csv = b"col1,col2,col3\n" + b"a,b,c\n" * 10
    files = {"file": ("large.csv", large_csv, "text/csv")}

    response = client.post("/upload", files=files)
    assert response.status_code == 413
    assert "exceeds maximum" in str(response.json()).lower()


@pytest.mark.asyncio
async def test_upload_db_commit_failure_fails_closed_and_blocks_ingestion(async_client, monkeypatch):
    """Test that a database commit failure during upload fails closed with HTTP 500,
    rolls back the transaction, purges in-memory dataset registration, and blocks background ingestion.
    """
    from unittest.mock import AsyncMock, MagicMock
    from app import app, get_optional_db_session
    from services.ai.rag.ingestion_pipeline import ingestion_pipeline
    from dataset_manager import dataset_manager

    # 1. Track whether background ingestion was ever scheduled/called
    ingestion_started = []
    def fake_run_ingestion(*args, **kwargs):
        ingestion_started.append(True)
    monkeypatch.setattr(ingestion_pipeline, "run_ingestion", fake_run_ingestion)

    # 2. Mock database session where commit() raises an exception
    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_execute_result = MagicMock()
    from conftest import DEFAULT_TEST_USER_ID
    mock_execute_result.scalar_one_or_none.return_value = DEFAULT_TEST_USER_ID
    mock_session.execute.return_value = mock_execute_result
    mock_session.commit.side_effect = RuntimeError("Simulated PostgreSQL commit failure (disk full / connection drop)")

    app.dependency_overrides[get_optional_db_session] = lambda: mock_session

    try:
        csv_bytes = b"col1,col2\n10,20\n30,40\n"
        files = {"file": ("test_failure.csv", csv_bytes, "text/csv")}

        response = await async_client.post("/upload", files=files)

        # 3. Must fail closed with HTTP 500 (NOT false HTTP 200)
        assert response.status_code == 500
        assert "Failed to persist dataset to database" in response.json().get("detail", "")

        # 4. Rollback must have been executed on the session
        mock_session.rollback.assert_awaited_once()

        # 5. Background ingestion MUST NOT have started
        assert len(ingestion_started) == 0

        # 6. In-memory dataset manager must not hold any orphaned dataset from this upload
        registered = list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID)))
        assert not any(
            (d.get("filename") if isinstance(d, dict) else "") == "test_failure.csv"
            for d in registered
        )
    finally:
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.mark.asyncio
async def test_upload_db_query_failure_fails_closed_and_blocks_ingestion(async_client, monkeypatch):
    """Test that a database query failure during user verification fails closed with HTTP 500,
    rolls back the transaction, purges in-memory dataset registration, and blocks background ingestion.
    """
    from unittest.mock import AsyncMock
    from app import app, get_optional_db_session
    from services.ai.rag.ingestion_pipeline import ingestion_pipeline
    from dataset_manager import dataset_manager

    # 1. Track whether background ingestion was ever scheduled/called
    ingestion_started = []
    def fake_run_ingestion(*args, **kwargs):
        ingestion_started.append(True)
    monkeypatch.setattr(ingestion_pipeline, "run_ingestion", fake_run_ingestion)

    # 2. Mock database session where execute() raises a query/network exception
    mock_session = AsyncMock()
    mock_session.execute.side_effect = RuntimeError("Simulated PostgreSQL query timeout / connection drop")

    app.dependency_overrides[get_optional_db_session] = lambda: mock_session

    try:
        csv_bytes = b"col1,col2\n10,20\n30,40\n"
        files = {"file": ("test_query_failure.csv", csv_bytes, "text/csv")}

        response = await async_client.post("/upload", files=files)

        # 3. Must fail closed with HTTP 500 (NOT false HTTP 200)
        assert response.status_code == 500
        assert "Database error during upload user verification" in response.json().get("detail", "")

        # 4. Rollback must have been executed on the session
        mock_session.rollback.assert_awaited_once()

        # 5. Background ingestion MUST NOT have started
        assert len(ingestion_started) == 0

        # 6. In-memory dataset manager must not hold any orphaned dataset from this upload
        from conftest import DEFAULT_TEST_USER_ID
        registered = list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID)))
        assert not any(
            (d.get("filename") if isinstance(d, dict) else "") == "test_query_failure.csv"
            for d in registered
        )
    finally:
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.mark.asyncio
async def test_upload_db_none_when_configured_fails_closed_and_blocks_ingestion(async_client, monkeypatch):
    """Test that when database is configured (db_settings.is_configured == True) but db is None,
    the endpoint fails closed with HTTP 503, purges in-memory dataset, and blocks background ingestion.
    """
    from app import app, get_optional_db_session
    from services.ai.rag.ingestion_pipeline import ingestion_pipeline
    from dataset_manager import dataset_manager
    from db.config import db_settings

    # 1. Ensure database is configured
    monkeypatch.setattr(db_settings, "raw_url", "postgresql+asyncpg://mock:mock@localhost:5432/mock_db")
    monkeypatch.setattr(db_settings, "async_url", "postgresql+asyncpg://mock:mock@localhost:5432/mock_db")
    assert db_settings.is_configured is True

    # 2. Track background ingestion
    ingestion_started = []
    def fake_run_ingestion(*args, **kwargs):
        ingestion_started.append(True)
    monkeypatch.setattr(ingestion_pipeline, "run_ingestion", fake_run_ingestion)

    # 3. Force db session dependency to yield None
    app.dependency_overrides[get_optional_db_session] = lambda: None

    try:
        csv_bytes = b"col1,col2\n10,20\n30,40\n"
        files = {"file": ("test_db_none.csv", csv_bytes, "text/csv")}

        response = await async_client.post("/upload", files=files)

        # 4. Must fail closed with HTTP 503 Service Unavailable
        assert response.status_code == 503
        assert "Database session unavailable" in response.json().get("detail", "")

        # 5. Background ingestion MUST NOT have started
        assert len(ingestion_started) == 0

        # 6. In-memory dataset manager must not hold any orphaned dataset from this upload
        from conftest import DEFAULT_TEST_USER_ID
        registered = list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID)))
        assert not any(
            (d.get("filename") if isinstance(d, dict) else "") == "test_db_none.csv"
            for d in registered
        )
    finally:
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.mark.asyncio
async def test_upload_db_clean_none_user_distinguished_from_query_error(async_client, monkeypatch):
    """Test that when the user existence query executes cleanly but returns None (missing user in DB),
    the upload fails closed with HTTP 401, rolls back the transaction, purges the in-memory dataset,
    does not commit Dataset/ProcessingJob records, and blocks background ingestion.
    """
    from unittest.mock import AsyncMock, MagicMock
    from app import app, get_optional_db_session
    from services.ai.rag.ingestion_pipeline import ingestion_pipeline
    from dataset_manager import dataset_manager
    from conftest import DEFAULT_TEST_USER_ID

    # 1. Track background ingestion
    ingestion_started = []
    def fake_run_ingestion(*args, **kwargs):
        ingestion_started.append(True)
    monkeypatch.setattr(ingestion_pipeline, "run_ingestion", fake_run_ingestion)

    # 2. Mock database session where execute() succeeds cleanly and scalar_one_or_none() is None
    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    app.dependency_overrides[get_optional_db_session] = lambda: mock_session

    try:
        csv_bytes = b"col1,col2\n10,20\n30,40\n"
        files = {"file": ("test_clean_none.csv", csv_bytes, "text/csv")}

        response = await async_client.post("/upload", files=files)

        # 3. Response must be non-successful (HTTP 401 Unauthorized)
        assert response.status_code == 401
        assert "not found in database" in response.json().get("detail", "").lower()

        # 4. Rollback must have been executed to clean up the session
        mock_session.rollback.assert_awaited_once()

        # 5. Commit must NOT have been called
        mock_session.commit.assert_not_called()

        # 6. No Dataset or ProcessingJob records added
        mock_session.add.assert_not_called()

        # 7. Background ingestion MUST NOT have started
        assert len(ingestion_started) == 0

        # 8. In-memory dataset manager must not hold any orphaned dataset from this upload
        registered = list(dataset_manager.list_datasets(user_id=str(DEFAULT_TEST_USER_ID)))
        assert not any(
            (d.get("filename") if isinstance(d, dict) else "") == "test_clean_none.csv"
            for d in registered
        )
    finally:
        app.dependency_overrides.pop(get_optional_db_session, None)


@pytest.mark.asyncio
async def test_indexing_runs_one_dataset_at_a_time_and_marks_unloadable_data_failed(monkeypatch):
    """Parallel indexing ran a 512 MB instance out of memory and database connections."""
    import asyncio
    import app as app_module

    running, peak, indexed, updates = 0, 0, [], []

    class Manager:
        def get_dataset(self, dataset_id, user_id=None):
            if dataset_id == "broken":
                raise RuntimeError("storage unavailable")
            return None if dataset_id == "deleted" else f"data of {dataset_id}"

    async def fake_ingestion(dataset_id, df, filename, manager, *, user_id, session_factory):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        indexed.append((dataset_id, df))

    async def fake_update(**kwargs):
        updates.append((kwargs["dataset_id"], kwargs["db_indexing_status"]))

    monkeypatch.setattr(app_module, "_indexing_lock", asyncio.Lock())
    monkeypatch.setattr(app_module.ingestion_pipeline, "run_ingestion_async", fake_ingestion)
    monkeypatch.setattr(app_module, "apply_guarded_dataset_update", fake_update)

    await asyncio.gather(*(
        app_module._index_in_turn(name, "f.csv", Manager(), "user", None)
        for name in ("a", "broken", "b", "deleted", "c")
    ))

    assert peak == 1
    assert indexed == [(name, f"data of {name}") for name in ("a", "b", "c")]
    assert updates == [("broken", "FAILED")]

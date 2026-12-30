# FastAPI backend for DataLens Analytics

import asyncio
from datetime import datetime, timezone
import io
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile, BackgroundTasks, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from api_helpers import (
    AIRateLimitError,
    AIUnavailableError,
    apply_filters,
    calculate_dataset_stats,
    check_dataset_ready,
    classify_columns,
    compute_filter_options,
    detect_csv_encoding,
    generate_chat_response_async,
    invalidate_dataset_context,
    parse_dataset_bytes,
    sanitize_records_for_json,
    search_category_values,
)
from config import settings
from core.auth.config import (
    AuthConfigurationError,
    AuthSettings,
    auth_settings,
    validate_app_env,
    validate_auth_configuration,
)
from db import check_db_health, close_db, init_db


from logging_config import configure_logging
from security import (
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
    create_rate_limiter,
    get_client_ip,
    register_exception_handlers,
    sanitise_filters,
    sanitise_question,
    validate_file_magic,
)
from services.ai.rag.ingestion_pipeline import ingestion_pipeline
from services.analytics import SemanticParser

semantic_parser = SemanticParser()

# ---------------------------------------------------------------------------
# Logging — must be configured before the first log call
# ---------------------------------------------------------------------------
configure_logging()
logger = logging.getLogger(__name__)

from dataset_manager import (
    DatasetManager,
    _make_bound_session_factory,
    apply_guarded_dataset_update,
    dataset_manager,
)
from services.ml.model_storage import ModelStorageEngine
from services.ml.reconciler import ModelReconcilerWorker, ReconcilerConfig, model_reconciler_worker
from routes.admin import router as admin_router
from routes.auth import get_current_verified_user, router as auth_router
from routes.settings import router as settings_router
from routes.reports import router as reports_router
from db.models.user import User
from db.models.core import Dataset, ProcessingJob
from db.models.ml_model import DatasetStorageTombstone
from sqlalchemy.ext.asyncio import AsyncSession, async_object_session


async def get_optional_db_session() -> Any:
    """Dependency yielding an AsyncSession if DB is configured, else None."""
    from db.session import get_session_factory
    factory = get_session_factory()
    if factory is None:
        yield None
        return
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


_upload_parse_lock = asyncio.Lock()


_indexing_lock = asyncio.Lock()


async def _index_in_turn(
    dataset_id: str, filename: str, manager: DatasetManager, user_id: str, session_factory: Any
) -> None:
    """Index one dataset at a time: parallel runs exhaust a small instance's memory, threads and DB pool.

    The DataFrame is loaded only when its turn comes, so waiting uploads hold no data.
    """
    async with _indexing_lock:
        try:
            df = await asyncio.to_thread(manager.get_dataset, dataset_id, user_id=user_id)
        except Exception:
            logger.exception("Could not load dataset '%s' for indexing", dataset_id)
            await apply_guarded_dataset_update(
                session_factory=session_factory,
                dataset_id=dataset_id,
                user_id=user_id,
                dataset_manager=manager,
                metadata_updates={"indexing_status": "FAILED"},
                db_indexing_status="FAILED",
            )
            return
        if df is not None:  # None: deleted while waiting
            await ingestion_pipeline.run_ingestion_async(
                dataset_id, df, filename, manager, user_id=user_id, session_factory=session_factory
            )


async def _release_db_connections(user: User, db: Any) -> None:
    """End open reads before slow work.

    FastAPI closes request sessions only after the response and its background tasks, so a
    waiting chat or a long indexing run would otherwise pin the small connection pool.
    """
    for session in (async_object_session(user), db):
        if session is not None:
            await session.commit()


# ---------------------------------------------------------------------------
# Rate limiter (optional — degrades gracefully if slowapi is not installed)
# ---------------------------------------------------------------------------
limiter = create_rate_limiter()

def validate_startup_config(auth_cfg: Optional[AuthSettings] = None) -> str:
    """Validate APP_ENV and production signing secrets before FastAPI accepts requests.

    Fails closed when APP_ENV is missing, empty, or unsupported, rejects
    import-time vs startup-time APP_ENV drift into production, and in production
    requires independent, cryptographically strong JWT_SECRET_KEY and OTP_HMAC_SECRET.
    """
    resolved_env = validate_app_env(os.getenv("APP_ENV"))
    if resolved_env == "production" and not settings.is_production:
        raise AuthConfigurationError(
            "Startup aborted: APP_ENV resolved to 'production' at startup, but application "
            "settings were initialized in non-production mode. Restart the process with "
            "APP_ENV=production set before import."
        )
    effective_env = "production" if (resolved_env == "production" or settings.is_production) else resolved_env

    if effective_env == "production":
        cfg = auth_cfg if auth_cfg is not None else auth_settings
        jwt_val: Optional[str] = cfg.jwt_secret_key
        if jwt_val == "" and auth_cfg is None and os.getenv("JWT_SECRET_KEY") is None:
            jwt_val = None
        otp_val: Optional[str] = cfg.otp_hmac_secret
        if otp_val == "" and auth_cfg is None and os.getenv("OTP_HMAC_SECRET") is None:
            otp_val = None
        validate_auth_configuration(
            app_env=effective_env,
            jwt_secret_key=jwt_val,
            otp_hmac_secret=otp_val,
        )

    return effective_env


# ---------------------------------------------------------------------------
# Application Lifespan (Startup & Shutdown)
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_startup_config()
    await init_db()
    worker: Optional[ModelReconcilerWorker] = getattr(app.state, "reconciler_worker", None)
    if worker is None or worker is model_reconciler_worker:
        effective_min_age = settings.reconciler_min_artifact_age_seconds
        if settings.is_production and os.getenv("RECONCILER_MIN_ARTIFACT_AGE_SECONDS") is None:
            effective_min_age = max(effective_min_age, 300.0)
        worker = ModelReconcilerWorker(
            dataset_manager=getattr(app.state, "dataset_manager", dataset_manager),
            config=ReconcilerConfig(
                enabled=settings.reconciler_enabled,
                interval_seconds=settings.reconciler_interval_seconds,
                max_datasets_per_cycle=settings.reconciler_max_datasets_per_cycle,
                max_artifacts_per_cycle=settings.reconciler_max_artifacts_per_cycle,
                max_retries=settings.reconciler_max_retries,
                retry_base_backoff_seconds=settings.reconciler_retry_base_backoff_seconds,
                retry_max_backoff_seconds=settings.reconciler_retry_max_backoff_seconds,
                min_artifact_age_seconds=effective_min_age,
                shutdown_timeout_seconds=settings.reconciler_shutdown_timeout_seconds,
            ),
        )
        app.state.reconciler_worker = worker
    await worker.start()
    try:
        yield
    finally:
        try:
            await worker.stop()
        finally:
            try:
                from services.data.vector_store import reset_vector_store
                reset_vector_store()
            except Exception:
                pass
            try:
                dm = getattr(app.state, "dataset_manager", dataset_manager)
                engine = getattr(dm, "_engine", None)
                if engine is not None and hasattr(engine, "close"):
                    engine.close()
            except Exception:
                pass
            await close_db()


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="DataLens Analytics API",
    description="Backend service for data parsing, filtering, statistics, and AI chat analysis.",
    version="1.0.0",
    # Disable automatic /docs and /redoc in production to reduce attack surface
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)


# Application scoped DatasetManager, ModelStorageEngine & ModelReconcilerWorker (overridable in tests/DI)
app.state.dataset_manager = dataset_manager
app.state.model_storage_engine = None
app.state.reconciler_worker = model_reconciler_worker

def get_dataset_manager(request: Request) -> DatasetManager:
    return request.app.state.dataset_manager


def get_model_storage_engine(request: Request) -> ModelStorageEngine:
    """Resolve the active ModelStorageEngine (DI-overridable in isolated tests)."""
    explicit = getattr(request.app.state, "model_storage_engine", None)
    if explicit is not None:
        return explicit
    worker = getattr(request.app.state, "reconciler_worker", None)
    worker_engine = getattr(worker, "_storage_engine", None) if worker is not None else None
    if worker_engine is not None:
        return worker_engine
    engine = ModelStorageEngine(storage_root=settings.model_storage_dir)
    request.app.state.model_storage_engine = engine
    return engine


_VALID_INDEXING_STATUSES = frozenset({"PENDING", "PROCESSING", "READY", "FAILED"})


def _resolve_authoritative_indexing_status(
    db_status: Optional[str],
    rt_meta: Optional[Dict[str, Any]],
    *,
    db_authoritative: bool,
) -> str:
    """Resolve canonical indexing_status without conflicting dual sources (DEF-OR-03).

    When PostgreSQL is authoritative, a valid DB status wins deterministically;
    legacy rows with NULL/empty DB status fall back safely to runtime metadata or READY.
    """
    db_norm = str(db_status).strip().upper() if db_status is not None else ""
    meta_raw = (rt_meta or {}).get("indexing_status")
    meta_norm = str(meta_raw).strip().upper() if meta_raw is not None else ""

    if db_authoritative:
        if db_norm in _VALID_INDEXING_STATUSES:
            return db_norm
        if meta_norm in _VALID_INDEXING_STATUSES:
            return meta_norm
        return "READY"

    if meta_norm in _VALID_INDEXING_STATUSES:
        return meta_norm
    if db_norm in _VALID_INDEXING_STATUSES:
        return db_norm
    return "READY"


async def _verify_dataset_db_authority(
    db: Optional[AsyncSession],
    dataset_id: str,
    user_id: Any,
) -> tuple[bool, Optional[Dataset]]:
    """Verify live DB existence, ownership, and absence of tombstone (DEF-OR-01).

    When a real AsyncSession is active, PostgreSQL is authoritative: any dataset
    missing from `datasets` or present in `dataset_storage_tombstones` is rejected
    even if orphaned files remain on disk.
    """
    if not isinstance(db, AsyncSession):
        return True, None

    import uuid as _uuid
    from sqlalchemy import select

    try:
        ds_uuid = _uuid.UUID(str(dataset_id).strip())
    except ValueError:
        return False, None

    rec = (
        await db.execute(
            select(Dataset).where(Dataset.id == ds_uuid, Dataset.user_id == user_id)
        )
    ).scalar_one_or_none()
    if rec is None:
        return False, None

    tombstone_id = (
        await db.execute(
            select(DatasetStorageTombstone.dataset_id).where(
                DatasetStorageTombstone.dataset_id == ds_uuid
            )
        )
    ).scalar_one_or_none()
    if tombstone_id is not None:
        return False, None

    return True, rec


# ---------------------------------------------------------------------------
# Middleware (applied in reverse registration order — last added runs first)
# ---------------------------------------------------------------------------

# 1. Security headers on every response
app.add_middleware(SecurityHeadersMiddleware)

# 2. Request-ID tracing
app.add_middleware(RequestIDMiddleware)

# 3. CORS — origins loaded from env var CORS_ORIGINS (comma-separated).
#    Defaults to localhost only.  Set CORS_ORIGINS=* only for local dev.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "Authorization", "X-Request-ID"],
)

# 4. Attach rate-limiter state (required by slowapi) — no-op if limiter is None
if limiter is not None:
    from slowapi import _rate_limit_exceeded_handler
    from slowapi.errors import RateLimitExceeded
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# 5. Global structured exception handlers
register_exception_handlers(app)

logger.info(
    "DataLens Analytics API starting",
    extra={
        "env": settings.app_env,
        "cors_origins": settings.cors_origins,
        "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
        "rate_limit_upload": settings.rate_limit_upload,
        "rate_limit_chat": settings.rate_limit_chat,
        "rate_limit_filter": settings.rate_limit_filter,
        "rate_limit_default": settings.rate_limit_default,
        "log_format": settings.log_format,
    },
)


# ---------------------------------------------------------------------------
# Routers (Authentication & Sessions)
app.include_router(auth_router)
app.include_router(auth_router, prefix="/api")
app.include_router(admin_router)
app.include_router(admin_router, prefix="/api")
app.include_router(settings_router)
app.include_router(settings_router, prefix="/api")
app.include_router(reports_router)
app.include_router(reports_router, prefix="/api")


# Helper: decorate endpoint with optional rate limit
# ---------------------------------------------------------------------------
def _rate_limited(limit_string: str):
    """Return a slowapi rate-limit decorator, or a no-op if slowapi is absent."""
    if limiter is not None:
        return limiter.limit(limit_string)
    # No-op decorator
    def _noop(fn):
        return fn
    return _noop


def _exempt(fn):
    """Exempt an endpoint from global default rate limiting."""
    if limiter is not None:
        return limiter.exempt(fn)
    return fn


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

@app.post("/upload")
@app.post("/api/upload")
@_rate_limited(settings.rate_limit_upload)
async def upload_file(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Validate, parse an uploaded dataset file (CSV/Excel), assign a UUID, and store internally.

    Validation pipeline:
      1. Filename present and has allowed extension
      2. Magic-byte check (prevents MIME spoofing / executable uploads)
      3. File-size limit (default 50 MB, set via MAX_UPLOAD_MB)
      4. CSV/Excel parseable
      5. Non-empty (rows and columns)
      6. No duplicate column headers
    """
    request_id = getattr(request.state, "request_id", "?")

    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    logger.info(
        "Upload request received",
        extra={"request_id": request_id, "target_filename": file.filename},
    )

    try:
        # Security: Read in chunks to enforce size limit before memory exhaustion
        contents = bytearray()
        max_bytes = settings.max_upload_bytes
        while chunk := await file.read(1024 * 1024):
            contents.extend(chunk)
            if len(contents) > max_bytes:
                raise ValueError(f"File exceeds maximum allowed limit of {max_bytes // (1024 * 1024)} MB.")
        contents = bytes(contents)

        # Security: magic-byte validation before any parsing
        validate_file_magic(contents, file.filename)

        # Full validation + preview parsing (size, encoding, duplicates, emptiness)
        def _parse() -> tuple[Dict[str, Any], pd.DataFrame]:
            parsed = parse_dataset_bytes(
                contents,
                file.filename,
                preview_limit=settings.upload_preview_limit,
                max_bytes=settings.max_upload_bytes,
            )
            # Re-parse the full DataFrame for storage
            if file.filename.lower().endswith(".csv"):
                return parsed, pd.read_csv(io.BytesIO(contents), encoding=detect_csv_encoding(contents))
            return parsed, pd.read_excel(io.BytesIO(contents))

        # Off the event loop, or /health goes silent and the host restarts the app mid-upload.
        # One at a time, so parallel uploads cannot multiply peak memory.
        await _release_db_connections(current_user, None)  # uploads waiting here must not pin connections
        async with _upload_parse_lock:
            parsed_result, df = await asyncio.to_thread(_parse)

        dataset_id = parsed_result["dataset_id"]
        now_iso = datetime.now(timezone.utc).isoformat()
        extra_meta = {
            "file_size_bytes": len(contents),
            "created_at": now_iso,
            "columns": parsed_result.get("columns", []),
            "dtypes": parsed_result.get("dtypes", {}),
            "shape": parsed_result.get("shape", [df.shape[0], df.shape[1]]),
            "preview": parsed_result.get("preview", []),
            "filter_options": parsed_result.get("filter_options", {}),
            "numeric_columns": parsed_result.get("numeric_columns", []),
            "categorical_columns": parsed_result.get("categorical_columns", []),
            "date_columns": parsed_result.get("date_columns", []),
            "hygiene_score": None,
            "hygiene_status": None,
        }
        dataset_manager.register_dataset(
            df=df,
            filename=file.filename,
            dataset_id=dataset_id,
            extra_meta=extra_meta,
            user_id=str(current_user.id),
        )
        
        # Check database session availability when database persistence is configured
        from db.config import db_settings
        if db is None and db_settings.is_configured:
            try:
                dataset_manager.delete_dataset(dataset_id, user_id=str(current_user.id))
            except Exception:
                pass
            logger.error("Upload failed: database is configured but database session is unavailable.")
            raise HTTPException(
                status_code=503,
                detail="Database session unavailable.",
            )

        if db is not None:
            from sqlalchemy import select
            try:
                user_exists = (await db.execute(select(User.id).where(User.id == current_user.id))).scalar_one_or_none()
            except Exception as query_exc:
                await db.rollback()
                try:
                    dataset_manager.delete_dataset(dataset_id, user_id=str(current_user.id))
                except Exception:
                    pass
                logger.error("Database user verification query failed during upload: %s", query_exc)
                raise HTTPException(
                    status_code=500,
                    detail="Database error during upload user verification.",
                ) from query_exc

            if not user_exists:
                await db.rollback()
                try:
                    dataset_manager.delete_dataset(dataset_id, user_id=str(current_user.id))
                except Exception:
                    pass
                logger.warning(
                    "Upload rejected: Authenticated user %s not found in database.",
                    current_user.id,
                )
                raise HTTPException(
                    status_code=401,
                    detail="Authenticated user not found in database.",
                )

            import uuid
            ds_uuid = uuid.UUID(dataset_id)
            dataset_rec = Dataset(
                id=ds_uuid,
                user_id=current_user.id,
                filename=file.filename,
                file_size_bytes=len(contents),
                row_count=df.shape[0],
                column_count=df.shape[1],
            )
            db.add(dataset_rec)

            job_rec = ProcessingJob(
                user_id=current_user.id,
                dataset_id=ds_uuid,
                job_type="ingestion",
                status="pending",
            )
            db.add(job_rec)

            try:
                await db.commit()
            except Exception as db_exc:
                await db.rollback()
                try:
                    dataset_manager.delete_dataset(dataset_id, user_id=str(current_user.id))
                except Exception:
                    pass
                logger.error("Relational database persistence failed during upload: %s", db_exc)
                raise HTTPException(
                    status_code=500,
                    detail="Failed to persist dataset to database.",
                ) from db_exc

        # Enqueue the synchronized async RAG ingestion pipeline
        upload_session_factory = _make_bound_session_factory(db)
        await _release_db_connections(current_user, db)
        background_tasks.add_task(
            _index_in_turn,
            dataset_id,
            file.filename,
            dataset_manager,
            user_id=str(current_user.id),
            session_factory=upload_session_factory,
        )

        logger.info(
            "Dataset stored and ingestion queued",
            extra={
                "request_id": request_id,
                "target_filename": file.filename,
                "dataset_id": dataset_id,
                "rows": df.shape[0],
                "cols": df.shape[1],
                "size_kb": round(len(contents) / 1024, 1),
            },
        )
        return parsed_result

    except ValueError as exc:
        err_msg = str(exc)
        logger.warning(
            "Upload validation failed",
            extra={"request_id": request_id, "target_filename": file.filename, "reason": err_msg},
        )
        err_status = 413 if "exceeds maximum allowed limit" in err_msg else 400
        raise HTTPException(status_code=err_status, detail=err_msg)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Unexpected upload error",
            extra={"request_id": request_id, "target_filename": file.filename},
        )
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while processing the upload.",
        )


# ---------------------------------------------------------------------------
# Filter
# ---------------------------------------------------------------------------

class FilterRequest(BaseModel):
    filters: Dict[str, Any]
    dataset_id: Optional[str] = None
    filename: Optional[str] = None
    data: Optional[List[Dict[str, Any]]] = None
    limit: Optional[int] = Field(default=None, ge=1, le=50000)
    offset: Optional[int] = Field(default=None, ge=0)

    @model_validator(mode="before")
    @classmethod
    def map_filename(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("dataset_id") and data.get("filename"):
                data["dataset_id"] = data["filename"]
        return data

    @field_validator("filters")
    @classmethod
    def validate_filters(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        return sanitise_filters(v)

    @field_validator("dataset_id", mode="before")
    @classmethod
    def strip_ids(cls, v: Optional[str]) -> Optional[str]:
        return v.strip() if isinstance(v, str) else v


@app.post("/filter")
@app.post("/api/filter")
@_rate_limited(settings.rate_limit_filter)
async def filter_data(
    request: Request, 
    req: FilterRequest,
    limit: Optional[int] = Query(default=None, ge=1, le=50000),
    offset: Optional[int] = Query(default=None, ge=0),
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> JSONResponse:
    """Filter a stored dataset by criteria.

    Supply ``dataset_id`` or inline ``data`` rows.
    Supports bounded pagination via ``limit`` and ``offset`` in request body or query params.
    """
    request_id = getattr(request.state, "request_id", "?")
    lookup_key = req.dataset_id

    if lookup_key:
        user_id = str(current_user.id)
        db_ok, _ = await _verify_dataset_db_authority(db, lookup_key, current_user.id)
        if not db_ok:
            raise HTTPException(
                status_code=404,
                detail="Dataset not found. Provide a valid 'dataset_id' returned from /upload.",
            )
        meta = dataset_manager.get_metadata(lookup_key, user_id=user_id)
        if meta is None:
            raise HTTPException(
                status_code=404,
                detail="Dataset not found. Provide a valid 'dataset_id' returned from /upload.",
            )
        check_dataset_ready(meta)
        
        df = dataset_manager.get_dataset(lookup_key, user_id=user_id)
        if df is None:
            raise HTTPException(
                status_code=404,
                detail="Dataset not found. Provide a valid 'dataset_id' returned from /upload.",
            )
        target_data = df
    elif req.data is not None:
        target_data = req.data
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide 'dataset_id', 'filename', or 'data' to filter.",
        )

    effective_limit = req.limit if req.limit is not None else limit
    effective_offset = req.offset if req.offset is not None else (offset if offset is not None else 0)

    try:
        summary = apply_filters(
            target_data,
            req.filters,
            limit=effective_limit,
            offset=effective_offset,
        )
        return JSONResponse(content=summary)
    except Exception as exc:
        logger.exception(
            "Filter error",
            extra={"request_id": request_id, "lookup_key": lookup_key},
        )
        raise HTTPException(status_code=400, detail="Failed to apply filter criteria.")


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@app.get("/stats/{dataset_id}")
@app.get("/api/stats/{dataset_id}")
@_rate_limited(settings.rate_limit_default)
async def get_stats(
    request: Request, 
    dataset_id: str,
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Retrieve statistical summaries and correlation matrix for a stored dataset."""
    request_id = getattr(request.state, "request_id", "?")

    if not dataset_id or not dataset_id.strip():
        raise HTTPException(status_code=400, detail="dataset_id must not be empty.")

    clean_stats_id = dataset_id.strip()
    db_ok, _ = await _verify_dataset_db_authority(db, clean_stats_id, current_user.id)
    if not db_ok:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset_id}' not found. Provide a valid dataset_id from /upload.",
        )

    meta = dataset_manager.get_metadata(clean_stats_id, user_id=str(current_user.id))
    if meta is None:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset_id}' not found. Provide a valid dataset_id from /upload.",
        )
    
    df = dataset_manager.get_dataset(dataset_id.strip(), user_id=str(current_user.id))
    if df is None:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset_id}' not found. Provide a valid dataset_id from /upload.",
        )

    try:
        return calculate_dataset_stats(df)
    except Exception as exc:
        logger.exception(
            "Stats computation error",
            extra={"request_id": request_id, "dataset_id": dataset_id},
        )
        raise HTTPException(status_code=500, detail="Failed to compute dataset statistics.")


# ---------------------------------------------------------------------------
# Categories (On-demand distinct values search)
# ---------------------------------------------------------------------------

@app.get("/categories")
@app.get("/api/categories")
@_rate_limited(settings.rate_limit_default)
async def get_category_values(
    request: Request,
    dataset_id: str = Query(..., description="Target dataset ID"),
    column: str = Query(..., description="Target categorical column"),
    query: str = Query("", max_length=100, description="Search substring"),
    limit: int = Query(50, ge=1, le=100, description="Max results to return"),
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> JSONResponse:
    """Search distinct values and counts for a dataset column."""
    request_id = getattr(request.state, "request_id", "?")
    lookup_key = dataset_id.strip() if dataset_id else ""

    if not lookup_key:
        raise HTTPException(status_code=400, detail="dataset_id must not be empty.")

    db_ok, _ = await _verify_dataset_db_authority(db, lookup_key, current_user.id)
    if not db_ok:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{lookup_key}' not found. Provide a valid dataset_id from /upload.",
        )

    user_id = str(current_user.id)
    meta = dataset_manager.get_metadata(lookup_key, user_id=user_id)
    if meta is None:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{lookup_key}' not found. Provide a valid dataset_id from /upload.",
        )
    check_dataset_ready(meta)

    df = dataset_manager.get_dataset(lookup_key, user_id=user_id)
    if df is None:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{lookup_key}' not found. Provide a valid dataset_id from /upload.",
        )

    if column not in df.columns:
        raise HTTPException(
            status_code=400,
            detail=f"Column '{column}' not found in dataset.",
        )

    try:
        results = search_category_values(df, column=column, query=query, limit=limit)
        return JSONResponse(content=results)
    except Exception as exc:
        logger.exception(
            "Category search error",
            extra={"request_id": request_id, "lookup_key": lookup_key, "column": column},
        )
        raise HTTPException(status_code=500, detail="Failed to search category values.")


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: str
    content: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        if v not in {"user", "assistant"}:
            raise ValueError("Message role must be 'user' or 'assistant'.")
        return v

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Message content must not be empty.")
        return v.strip()


class ChatRequest(BaseModel):
    question: str
    dataset_id: Optional[str] = None
    filename: Optional[str] = None
    filters: Optional[Dict[str, Any]] = None
    history: List[ChatMessage] = Field(default_factory=list)

    @field_validator("filters")
    @classmethod
    def validate_filters(cls, v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if v is None:
            return v
        from security import sanitise_filters
        return sanitise_filters(v)

    @model_validator(mode="before")
    @classmethod
    def map_filename(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("dataset_id") and data.get("filename"):
                data["dataset_id"] = data["filename"]
        return data

    @field_validator("question")
    @classmethod
    def validate_question(cls, v: str) -> str:
        return sanitise_question(v)

    @field_validator("history")
    @classmethod
    def validate_history(cls, v: List[ChatMessage]) -> List[ChatMessage]:
        if len(v) > 100:
            raise ValueError("History must not exceed 100 messages.")
        return v


@app.post("/chat")
@app.post("/api/chat")
@_rate_limited(settings.rate_limit_chat)
async def chat(
    request: Request, 
    req: ChatRequest,
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Process a natural language question about a stored dataset.

    The dataset is retrieved internally from the DatasetManager by dataset_id.
    The frontend sends only: question, dataset_id, history.
    No dataset rows are transmitted on the wire.
    """
    request_id = getattr(request.state, "request_id", "?")
    lookup_key = req.dataset_id

    if not lookup_key:
        raise HTTPException(
            status_code=400,
            detail="Provide 'dataset_id' to identify the dataset.",
        )

    user_id = str(current_user.id)
    db_ok, _ = await _verify_dataset_db_authority(db, lookup_key, current_user.id)
    if not db_ok:
        raise HTTPException(
            status_code=404,
            detail="Dataset not found. Provide a valid dataset_id returned from /upload.",
        )
    meta = dataset_manager.get_metadata(lookup_key, user_id=user_id)
    if meta is None:
        raise HTTPException(
            status_code=404,
            detail="Dataset not found. Provide a valid dataset_id returned from /upload.",
        )
    check_dataset_ready(meta)

    df = dataset_manager.get_dataset(lookup_key.strip(), user_id=user_id)
    if df is None:
        raise HTTPException(
            status_code=404,
            detail="Dataset not found. Provide a valid dataset_id returned from /upload.",
        )
    original_row_count = len(df)
        
    if req.filters:
        from api_helpers import apply_filters
        try:
            df = pd.DataFrame(apply_filters(df, req.filters)["filtered_data"])
        except Exception as exc:
            logger.exception("Failed to apply filters in chat", extra={"request_id": request_id, "lookup_key": lookup_key})
            raise HTTPException(status_code=400, detail="Failed to apply filter criteria.")

    display_name = meta.get("filename", lookup_key) if meta else lookup_key
    resolved_id = meta.get("dataset_id", lookup_key) if meta else lookup_key
    raw_version = meta.get("version") if meta and meta.get("version") is not None else None
    dataset_version_str = str(raw_version).strip() if raw_version is not None and str(raw_version).strip() else None
    history_dicts = [{"role": msg.role, "content": msg.content} for msg in req.history]

    logger.info(
        "Chat request",
        extra={
            "request_id": request_id,
            "dataset_id": resolved_id,
            "question_length": len(req.question),
            "history_turns": len(history_dicts),
        },
    )

    await _release_db_connections(current_user, db)
    try:
        chat_resp = await generate_chat_response_async(
            question=req.question,
            history=history_dicts,
            data_or_df=df,
            filename=display_name,
            dataset_id=resolved_id,
            filters=req.filters,
            user_id=user_id,
            dataset_version=dataset_version_str,
            total_row_count=original_row_count,
        )
        # DL-GAP-09: Extract deterministic schema-grounded semantic tokens
        client_tz = request.headers.get("X-Client-Timezone")
        try:
            tokens_res = semantic_parser.parse(
                req.question,
                df=df,
                request_timestamp=datetime.now(timezone.utc),
                client_timezone=client_tz,
                dataset_id=resolved_id,
                dataset_version=meta.get("updated_at") or meta.get("created_at") or "v1",
            )
            chat_resp["semantic_tokens"] = tokens_res.model_dump()
        except Exception as p_exc:
            logger.warning("Failed to extract semantic tokens: %s", p_exc)
            chat_resp["semantic_tokens"] = {
                "measures": [],
                "filters": [],
                "temporal_windows": [],
                "unresolved": [],
            }
        return chat_resp
    except AIRateLimitError as exc:
        logger.warning(
            "AI rate limit",
            extra={"request_id": request_id, "dataset_id": resolved_id},
        )
        raise HTTPException(
            status_code=429,
            detail="AI backend is rate limiting requests. Please wait a moment and try again.",
        )
    except AIUnavailableError as exc:
        logger.error(
            "AI backend unavailable",
            extra={"request_id": request_id, "dataset_id": resolved_id},
        )
        raise HTTPException(
            status_code=503,
            detail="AI backend is temporarily unavailable. Please try again shortly.",
        )
    except Exception as exc:
        logger.exception(
            "Unexpected chat error",
            extra={"request_id": request_id, "dataset_id": resolved_id},
        )
        raise HTTPException(status_code=500, detail="Failed to process chat query.")


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Dataset Management & Processing Jobs (User-scoped)
# ---------------------------------------------------------------------------

@app.get("/datasets")
@app.get("/api/datasets")
@_rate_limited(settings.rate_limit_default)
async def list_user_datasets(
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """List datasets owned strictly by the authenticated user."""
    user_id = str(current_user.id)
    datasets = []

    # 1. Authoritative relational database catalog when real AsyncSession is active (DEF-OR-01 / DEF-OR-03).
    # Leftover disk files without an active non-tombstoned DB row are NEVER exposed as ghosts.
    if isinstance(db, AsyncSession):
        try:
            from sqlalchemy import select
            tomb_stmt = select(DatasetStorageTombstone.dataset_id).where(
                DatasetStorageTombstone.user_id == current_user.id
            )
            tomb_ids = {str(tid).lower() for tid in (await db.execute(tomb_stmt)).scalars().all()}

            stmt = select(Dataset).where(Dataset.user_id == current_user.id).order_by(Dataset.created_at.desc())
            result = await db.execute(stmt)
            db_datasets = result.scalars().all()
            for rec in db_datasets:
                ds_id = str(rec.id).lower()
                if ds_id in tomb_ids:
                    continue
                rt_meta = dataset_manager.get_metadata(ds_id, user_id=user_id) or {}
                row_c = rec.row_count if rec.row_count is not None else rt_meta.get("rows", rt_meta.get("row_count", 0))
                col_c = rec.column_count if rec.column_count is not None else rt_meta.get("cols", rt_meta.get("column_count", 0))
                summary_m = rec.summary_metadata or {}
                h_score = rt_meta.get("hygiene_score", summary_m.get("hygiene_score"))
                h_grade = rt_meta.get("hygiene_grade", summary_m.get("hygiene_grade"))
                h_status = rt_meta.get("hygiene_status", summary_m.get("hygiene_status"))
                if h_score is not None and not h_status:
                    h_status = "ready"
                elif h_score is None and not h_status:
                    h_status = "pending"

                datasets.append({
                    "dataset_id": str(rec.id),
                    "filename": rec.filename,
                    "rows": row_c,
                    "row_count": row_c,
                    "cols": col_c,
                    "column_count": col_c,
                    "file_size_bytes": rec.file_size_bytes or rt_meta.get("file_size_bytes", 0),
                    "created_at": rec.created_at.isoformat() if rec.created_at else rt_meta.get("created_at"),
                    "indexing_status": _resolve_authoritative_indexing_status(
                        getattr(rec, "indexing_status", None),
                        rt_meta,
                        db_authoritative=True,
                    ),
                    "hygiene_score": h_score,
                    "hygiene_grade": h_grade,
                    "hygiene_status": h_status,
                    "columns": rt_meta.get("columns", []),
                })
        except HTTPException:
            raise
        except Exception as exc:
            logger.error("Failed authoritative dataset listing query for user %s: %s", user_id, exc)
            raise HTTPException(status_code=503, detail="Unable to load datasets.") from exc

        return {"datasets": datasets, "total": len(datasets)}

    # 2. Non-DB unit-test fallback (`db` is None or mock session without AsyncSession)
    try:
        manager_ids = dataset_manager.list_datasets(user_id=user_id)
        for ds_id in manager_ids:
            meta = dataset_manager.get_metadata(ds_id, user_id=user_id)
            if meta:
                row_c = meta.get("rows", meta.get("row_count", 0))
                col_c = meta.get("cols", meta.get("column_count", 0))
                h_score = meta.get("hygiene_score")
                h_grade = meta.get("hygiene_grade")
                h_status = meta.get("hygiene_status", "ready" if h_score is not None else "pending")
                datasets.append({
                    "dataset_id": ds_id,
                    "filename": meta.get("filename", "dataset"),
                    "rows": row_c,
                    "row_count": row_c,
                    "cols": col_c,
                    "column_count": col_c,
                    "file_size_bytes": meta.get("file_size_bytes", 0),
                    "created_at": meta.get("created_at"),
                    "indexing_status": _resolve_authoritative_indexing_status(
                        None,
                        meta,
                        db_authoritative=False,
                    ),
                    "hygiene_score": h_score,
                    "hygiene_grade": h_grade,
                    "hygiene_status": h_status,
                    "columns": meta.get("columns", []),
                })
    except Exception as exc:
        logger.warning("Error listing datasets from dataset_manager: %s", exc)

    return {"datasets": datasets, "total": len(datasets)}


@app.get("/datasets/{dataset_id}")
@app.get("/api/datasets/{dataset_id}")
@_rate_limited(settings.rate_limit_default)
async def get_dataset_details(
    request: Request,
    dataset_id: str,
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Retrieve full metadata and activation context for a dataset owned by the authenticated user."""
    clean_id = dataset_id.strip() if dataset_id else ""
    user_id = str(current_user.id)

    db_ok, db_rec = await _verify_dataset_db_authority(db, clean_id, current_user.id)
    if not db_ok:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    meta = dataset_manager.get_metadata(clean_id, user_id=user_id)

    # If not in dataset_manager, populate from verified relational database record
    if meta is None and db_rec is not None:
        meta = {
            "dataset_id": str(db_rec.id),
            "filename": db_rec.filename,
            "rows": db_rec.row_count,
            "cols": db_rec.column_count,
            "row_count": db_rec.row_count,
            "column_count": db_rec.column_count,
            "file_size_bytes": db_rec.file_size_bytes,
            "created_at": db_rec.created_at.isoformat() if db_rec.created_at else None,
            "user_id": user_id,
        }

    if meta is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    # Check if complete activation context (preview, filter_options, dtypes) needs derivation
    if "preview" not in meta or "filter_options" not in meta or "dtypes" not in meta:
        df = dataset_manager.get_dataset(clean_id, user_id=user_id)
        if df is not None:
            types = classify_columns(df)
            filter_options = compute_filter_options(df)
            cols = [str(c) for c in df.columns]
            dtypes = {str(c): str(df[c].dtype) for c in df.columns}
            preview_limit = getattr(settings, "upload_preview_limit", 50)
            preview_df = df.head(preview_limit).copy()
            for col in preview_df.select_dtypes(include=["datetime", "datetime64"]).columns:
                preview_df[col] = preview_df[col].apply(lambda x: None if pd.isna(x) else str(x))
            preview = sanitize_records_for_json(preview_df.to_dict(orient="records"))

            enriched_updates = {
                "columns": cols,
                "dtypes": dtypes,
                "shape": [df.shape[0], df.shape[1]],
                "preview": preview,
                "filter_options": filter_options,
                "numeric_columns": types.get("numeric_columns", []),
                "categorical_columns": types.get("categorical_columns", []),
                "date_columns": types.get("date_columns", []),
            }
            meta.update(enriched_updates)

            # Persist enriched context under Lock 2001 SHARED + atomic `.meta.json` update (DEF-OR-02)
            persisted = await apply_guarded_dataset_update(
                session_factory=_make_bound_session_factory(db),
                dataset_id=clean_id,
                user_id=user_id,
                dataset_manager=dataset_manager,
                metadata_updates=enriched_updates,
            )
            if isinstance(db, AsyncSession) and not persisted:
                raise HTTPException(status_code=404, detail="Dataset not found.")

    rows = meta.get("rows", meta.get("shape", [0, 0])[0] if isinstance(meta.get("shape"), list) else 0)
    cols = meta.get("cols", meta.get("shape", [0, 0])[1] if isinstance(meta.get("shape"), list) else 0)
    meta["row_count"] = rows
    meta["column_count"] = cols
    meta["indexing_status"] = _resolve_authoritative_indexing_status(
        getattr(db_rec, "indexing_status", None) if db_rec is not None else None,
        meta,
        db_authoritative=isinstance(db, AsyncSession),
    )
    if "shape" not in meta:
        meta["shape"] = [rows, cols]
    if "hygiene_score" not in meta:
        meta["hygiene_score"] = None
    if "hygiene_grade" not in meta:
        meta["hygiene_grade"] = None
    if "hygiene_status" not in meta:
        meta["hygiene_status"] = "ready" if meta.get("hygiene_score") is not None else "pending"

    return meta


@app.get("/datasets/{dataset_id}/profile")
@app.get("/api/datasets/{dataset_id}/profile")
@_rate_limited(settings.rate_limit_default)
async def get_dataset_profile(
    request: Request,
    dataset_id: str,
    force_refresh: bool = Query(False, description="Re-compute profile even if cached"),
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Retrieve or compute the autonomous data hygiene profile and quality scorecard for a dataset owned by current_user."""
    clean_id = dataset_id.strip() if dataset_id else ""
    if not clean_id:
        raise HTTPException(status_code=400, detail="dataset_id must not be empty.")

    user_id = str(current_user.id)
    db_ok, db_rec = await _verify_dataset_db_authority(db, clean_id, current_user.id)
    if not db_ok:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    meta = dataset_manager.get_metadata(clean_id, user_id=user_id)

    # Fallback to verified database record if metadata not yet materialized locally
    if meta is None and db_rec is not None:
        meta = {
            "dataset_id": str(db_rec.id),
            "filename": db_rec.filename,
            "rows": db_rec.row_count,
            "cols": db_rec.column_count,
            "row_count": db_rec.row_count,
            "column_count": db_rec.column_count,
            "file_size_bytes": db_rec.file_size_bytes,
            "created_at": db_rec.created_at.isoformat() if db_rec.created_at else None,
            "user_id": user_id,
        }

    if meta is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    if not force_refresh and meta.get("profile"):
        return meta["profile"]

    df = dataset_manager.get_dataset(clean_id, user_id=user_id)
    if df is None:
        raise HTTPException(status_code=404, detail="Dataset data not found on disk.")

    from services.analytics.profiler import DataProfilerService
    from starlette.concurrency import run_in_threadpool

    # Offload CPU-bound profiling to threadpool to avoid blocking FastAPI asyncio event loop
    profile_obj = await run_in_threadpool(
        DataProfilerService.profile_dataset,
        df,
        dataset_id=clean_id,
        filename=meta.get("filename", "dataset"),
    )
    profile_dict = profile_obj.model_dump()

    hygiene_status_val = (
        "insufficient_data"
        if profile_obj.quality_scores.status == "insufficient_data" or profile_obj.quality_scores.grade == "N/A"
        else "ready"
    )
    profile_meta_updates = {
        "profile": profile_dict,
        "hygiene_score": profile_obj.quality_scores.overall,
        "hygiene_grade": profile_obj.quality_scores.grade,
        "hygiene_status": hygiene_status_val,
    }
    summary_updates = {
        "hygiene_score": profile_obj.quality_scores.overall,
        "hygiene_grade": profile_obj.quality_scores.grade,
        "hygiene_status": hygiene_status_val,
    }

    # Atomically persist profile & summary_metadata under Lock 2001 SHARED (DEF-OR-02).
    # If dataset was deleted concurrently during profiling, abort cleanly and return 404.
    try:
        persisted = await apply_guarded_dataset_update(
            session_factory=_make_bound_session_factory(db),
            dataset_id=clean_id,
            user_id=user_id,
            dataset_manager=dataset_manager,
            metadata_updates=profile_meta_updates,
            db_summary_updates=summary_updates,
        )
    except Exception as persist_err:
        logger.warning("Could not persist guarded hygiene profile for '%s': %s", clean_id, persist_err)
        persisted = not isinstance(db, AsyncSession)

    if isinstance(db, AsyncSession) and not persisted:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    return profile_dict


def _cleanup_dataset_models_inline(
    model_storage: ModelStorageEngine,
    *,
    current_user_id: Any,
    ds_uuid: Any,
    clean_id: str,
) -> tuple[bool, Optional[str]]:
    """Remove exclusive dataset ML artifacts and verify directory/artifact absence (DEF-OR-04)."""
    import uuid as _uuid

    try:
        user_uuid = _uuid.UUID(str(current_user_id).strip())
    except ValueError:
        # Non-UUID legacy/mock user_id cannot map to canonical ModelStorageEngine namespace
        return True, None

    expected_rel = f"{str(user_uuid).lower()}/{clean_id}"
    try:
        model_storage.delete_dataset_models_directory(
            user_id=user_uuid,
            dataset_id=ds_uuid,
            expected_relative_path=expected_rel,
        )
        if hasattr(model_storage, "list_dataset_artifacts"):
            remaining = model_storage.list_dataset_artifacts(
                user_id=user_uuid,
                dataset_id=ds_uuid,
            )
            if remaining:
                return False, f"ml_artifacts_remaining:{len(remaining)}"
        return True, None
    except Exception as exc:
        logger.warning(
            "Post-commit ML artifact cleanup failed for dataset '%s' (deferred to reconciler): %s",
            clean_id,
            exc,
        )
        return False, f"models_cleanup_error ({type(exc).__name__}): {exc}"


def _execute_physical_cleanup(
    *,
    clean_id: str,
    ds_uuid: Any,
    user_id: str,
    current_user_id: Any,
    dataset_manager: DatasetManager,
    model_storage: ModelStorageEngine,
    already_cleared: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    """Execute physical cleanup across dataset storage, context cache, ChromaDB, and ML storage."""
    prior = already_cleared or {}
    models_cleared = bool(prior.get("models_cleared", False))
    dataset_files_cleared = bool(prior.get("dataset_files_cleared", False))
    vectors_cleared = bool(prior.get("vectors_cleared", False))
    cache_cleared = bool(prior.get("cache_cleared", False))
    errors: List[str] = []

    if not dataset_files_cleared:
        local_deleted = False
        try:
            local_deleted = bool(dataset_manager.delete_dataset(clean_id, user_id=user_id))
            cleanup_report = (
                dataset_manager.pop_last_delete_report(clean_id, user_id=user_id)
                if hasattr(dataset_manager, "pop_last_delete_report")
                else None
            )
            still_exists = (
                bool(dataset_manager.exists(clean_id, user_id=user_id))
                if hasattr(dataset_manager, "exists")
                else False
            )
            dataset_files_cleared = not still_exists
            if not dataset_files_cleared:
                errors.append("dataset_files_still_exist")
            if local_deleted and cleanup_report is not None:
                cache_cleared = bool(cleanup_report.get("cache_cleared", True))
                vectors_cleared = bool(cleanup_report.get("vectors_cleared", True))
                if not vectors_cleared:
                    errors.append(str(cleanup_report.get("vector_error") or "partial_vector_cleanup_failure"))
                if not cache_cleared:
                    errors.append("context_cache_invalidation_failed")
            elif local_deleted:
                cache_cleared = True
                vectors_cleared = True
        except Exception as exc:
            dataset_files_cleared = False
            errors.append(f"dataset_files_cleanup_error ({type(exc).__name__}): {exc}")
            logger.warning(
                "Post-commit dataset storage cleanup failed for dataset '%s' (logical delete committed): %s",
                clean_id,
                exc,
            )

        if not local_deleted:
            if not cache_cleared:
                try:
                    invalidate_dataset_context(dataset_id=clean_id, user_id=user_id)
                    cache_cleared = True
                except Exception as exc:
                    cache_cleared = False
                    errors.append(f"cache_cleanup_error ({type(exc).__name__}): {exc}")
                    logger.warning(
                        "Post-commit context cache invalidation failed for dataset '%s': %s",
                        clean_id,
                        exc,
                    )
            if not vectors_cleared:
                try:
                    store = getattr(dataset_manager, "_vector_store", None)
                    if store is None:
                        from services.data.vector_store import get_vector_store
                        store = get_vector_store()
                    vec_ok = store.delete_dataset(clean_id, user_id=user_id)
                    if vec_ok is False:
                        vectors_cleared = False
                        errors.append("vectors_cleanup_returned_false")
                        logger.warning(
                            "Post-commit vector cleanup returned False for dataset '%s' (deferred to reconciler).",
                            clean_id,
                        )
                    else:
                        vectors_cleared = True
                except Exception as exc:
                    vectors_cleared = False
                    errors.append(f"vectors_cleanup_error ({type(exc).__name__}): {exc}")
                    logger.warning(
                        "Post-commit vector cleanup failed for dataset '%s' (logical delete committed): %s",
                        clean_id,
                        exc,
                    )
    else:
        if not cache_cleared:
            try:
                invalidate_dataset_context(dataset_id=clean_id, user_id=user_id)
                cache_cleared = True
            except Exception as exc:
                cache_cleared = False
                errors.append(f"cache_cleanup_error ({type(exc).__name__}): {exc}")
        if not vectors_cleared:
            try:
                store = getattr(dataset_manager, "_vector_store", None)
                if store is None:
                    from services.data.vector_store import get_vector_store
                    store = get_vector_store()
                vec_ok = store.delete_dataset(clean_id, user_id=user_id)
                vectors_cleared = vec_ok is not False
                if not vectors_cleared:
                    errors.append("vectors_cleanup_returned_false")
            except Exception as exc:
                vectors_cleared = False
                errors.append(f"vectors_cleanup_error ({type(exc).__name__}): {exc}")

    if not models_cleared:
        ml_ok, ml_err = _cleanup_dataset_models_inline(
            model_storage,
            current_user_id=current_user_id,
            ds_uuid=ds_uuid,
            clean_id=clean_id,
        )
        models_cleared = ml_ok
        if ml_err:
            errors.append(ml_err)

    return {
        "models_cleared": bool(models_cleared),
        "dataset_files_cleared": bool(dataset_files_cleared),
        "vectors_cleared": bool(vectors_cleared),
        "cache_cleared": bool(cache_cleared),
        "errors": errors,
    }


async def _persist_tombstone_progress(
    bound_factory: Optional[Any],
    ds_uuid: Any,
    cleanup_res: Dict[str, Any],
) -> tuple[bool, Optional[Dict[str, Any]]]:
    """Persist verified cleanup flags on DatasetStorageTombstone in a short independent session."""
    if bound_factory is None:
        return True, {
            "models_cleared": bool(cleanup_res["models_cleared"]),
            "dataset_files_cleared": bool(cleanup_res["dataset_files_cleared"]),
            "vectors_cleared": bool(cleanup_res["vectors_cleared"]),
            "cache_cleared": bool(cleanup_res["cache_cleared"]),
            "retry_count": 0,
            "retry_exhausted": False,
        }

    from sqlalchemy import select

    try:
        async with bound_factory() as tdb:
            ts = (
                await tdb.execute(
                    select(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id == ds_uuid
                    )
                )
            ).scalar_one_or_none()
            if ts is None:
                await tdb.rollback()
                return True, {
                    "models_cleared": bool(cleanup_res["models_cleared"]),
                    "dataset_files_cleared": bool(cleanup_res["dataset_files_cleared"]),
                    "vectors_cleared": bool(cleanup_res["vectors_cleared"]),
                    "cache_cleared": bool(cleanup_res["cache_cleared"]),
                    "retry_count": 0,
                    "retry_exhausted": False,
                }

            ts.models_cleared = bool(ts.models_cleared or cleanup_res["models_cleared"])
            ts.dataset_files_cleared = bool(ts.dataset_files_cleared or cleanup_res["dataset_files_cleared"])
            ts.vectors_cleared = bool(ts.vectors_cleared or cleanup_res["vectors_cleared"])
            ts.cache_cleared = bool(ts.cache_cleared or cleanup_res["cache_cleared"])
            all_done = bool(
                ts.models_cleared
                and ts.dataset_files_cleared
                and ts.vectors_cleared
                and ts.cache_cleared
            )
            if all_done:
                ts.last_error = None
            elif cleanup_res.get("errors"):
                ts.last_error = "; ".join(cleanup_res["errors"])[:1000]
            ts.updated_at = datetime.now(timezone.utc)
            details = {
                "models_cleared": bool(ts.models_cleared),
                "dataset_files_cleared": bool(ts.dataset_files_cleared),
                "vectors_cleared": bool(ts.vectors_cleared),
                "cache_cleared": bool(ts.cache_cleared),
                "retry_count": int(getattr(ts, "retry_count", 0) or 0),
                "retry_exhausted": (not all_done)
                and int(getattr(ts, "retry_count", 0) or 0) >= settings.reconciler_max_retries,
            }
            await tdb.commit()
            return True, details
    except Exception as exc:
        logger.warning("Failed persisting tombstone cleanup progress for '%s': %s", ds_uuid, exc)
        return False, None


@app.delete("/datasets/{dataset_id}")
@app.delete("/api/datasets/{dataset_id}")
@_rate_limited(settings.rate_limit_default)
async def delete_dataset(
    request: Request,
    dataset_id: str,
    current_user: User = Depends(get_current_verified_user),
    dataset_manager: DatasetManager = Depends(get_dataset_manager),
    model_storage: ModelStorageEngine = Depends(get_model_storage_engine),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Securely delete a dataset under LockNamespace.DATASET (2001) Exclusive before physical cleanup."""
    import uuid
    from sqlalchemy import delete, select, text
    from db.locks import LockHelper

    clean_raw = dataset_id.strip() if dataset_id else ""
    try:
        ds_uuid = uuid.UUID(clean_raw)
    except ValueError:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    clean_id = str(ds_uuid).lower()
    user_id = str(current_user.id)
    bound_factory = _make_bound_session_factory(db)
    is_repeat_retry = False
    already_cleared: Optional[Dict[str, bool]] = None

    # Real relational AsyncSession path (PostgreSQL / SQLite):
    # Acquire Level 2 Exclusive Lock 2001 -> DELETE FROM datasets -> COMMIT -> post-commit cleanup.
    if isinstance(db, AsyncSession):
        bind = getattr(db, "bind", None)
        sync_sess = getattr(db, "sync_session", None)
        if bind is None and sync_sess is not None:
            bind = getattr(sync_sess, "bind", None)
        if bind is None:
            try:
                bind = sync_sess.get_bind() if sync_sess is not None else db.get_bind()
            except Exception:
                bind = None
        is_pg = getattr(getattr(bind, "dialect", None), "name", None) == "postgresql"

        if is_pg:
            await db.execute(text("SET LOCAL lock_timeout = '5000ms'"))
            await db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
            await LockHelper.acquire_exclusive_xact_lock(
                db, LockHelper.make_dataset_identity(ds_uuid)
            )

        stmt = (
            delete(Dataset)
            .where(
                Dataset.id == ds_uuid,
                Dataset.user_id == current_user.id,
            )
            .returning(Dataset.id, Dataset.filename)
        )
        deleted_row = (await db.execute(stmt)).one_or_none()
        if deleted_row is None:
            # Check if the authenticated owner has a pending/incomplete tombstone from an earlier
            # logical deletion (DEF-OR-01). Foreign tombstones and already-completed deletions stay 404.
            existing_ts = (
                await db.execute(
                    select(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id == ds_uuid,
                        DatasetStorageTombstone.user_id == current_user.id,
                    )
                )
            ).scalar_one_or_none()
            if existing_ts is None:
                await db.rollback()
                raise HTTPException(status_code=404, detail="Dataset not found.")

            all_tombstone_cleared = bool(
                existing_ts.models_cleared
                and existing_ts.dataset_files_cleared
                and existing_ts.vectors_cleared
                and existing_ts.cache_cleared
            )
            if all_tombstone_cleared:
                await db.rollback()
                raise HTTPException(status_code=404, detail="Dataset not found.")

            is_repeat_retry = True
            already_cleared = {
                "models_cleared": bool(existing_ts.models_cleared),
                "dataset_files_cleared": bool(existing_ts.dataset_files_cleared),
                "vectors_cleared": bool(existing_ts.vectors_cleared),
                "cache_cleared": bool(existing_ts.cache_cleared),
            }
            await db.rollback()
        else:
            deleted_filename = deleted_row[1]
            from db.models.core import AuditLog

            client_ip = request.client.host if getattr(request, "client", None) else None
            user_agent = (request.headers.get("user-agent") or "")[:500] or None
            db.add(
                AuditLog(
                    user_id=current_user.id,
                    action="dataset.delete",
                    entity_type="dataset",
                    entity_id=clean_id,
                    ip_address=client_ip,
                    user_agent=user_agent,
                    details={"filename": deleted_filename},
                )
            )

            # Commit logical PostgreSQL deletion (cascading processing_jobs, recording AuditLog,
            # and firing the Migration 0004 AFTER DELETE tombstone trigger) and release Lock 2001
            # BEFORE performing any external physical cleanup.
            await db.commit()
    else:
        # Transitional unconfigured / mocked-DB unit-test path (no real AsyncSession)
        meta = dataset_manager.get_metadata(clean_id, user_id=user_id)
        if meta is None:
            raise HTTPException(status_code=404, detail="Dataset not found.")

    cleanup_res = _execute_physical_cleanup(
        clean_id=clean_id,
        ds_uuid=ds_uuid,
        user_id=user_id,
        current_user_id=current_user.id,
        dataset_manager=dataset_manager,
        model_storage=model_storage,
        already_cleared=already_cleared,
    )

    if isinstance(db, AsyncSession):
        persisted_ok, persisted_details = await _persist_tombstone_progress(
            bound_factory,
            ds_uuid,
            cleanup_res,
        )
    else:
        persisted_ok = True
        persisted_details = {
            "models_cleared": cleanup_res["models_cleared"],
            "dataset_files_cleared": cleanup_res["dataset_files_cleared"],
            "vectors_cleared": cleanup_res["vectors_cleared"],
            "cache_cleared": cleanup_res["cache_cleared"],
            "retry_count": 0,
            "retry_exhausted": False,
        }

    details = persisted_details or {
        "models_cleared": cleanup_res["models_cleared"],
        "dataset_files_cleared": cleanup_res["dataset_files_cleared"],
        "vectors_cleared": cleanup_res["vectors_cleared"],
        "cache_cleared": cleanup_res["cache_cleared"],
        "retry_count": 0,
        "retry_exhausted": False,
    }
    all_cleared = bool(
        persisted_ok
        and details["models_cleared"]
        and details["dataset_files_cleared"]
        and details["vectors_cleared"]
        and details["cache_cleared"]
    )
    cleanup_status = "completed" if all_cleared else "deferred_to_reconciler"

    if is_repeat_retry:
        if all_cleared:
            msg = "Dataset was already deleted; remaining physical cleanup completed."
        elif details.get("retry_exhausted"):
            msg = (
                "Dataset was already deleted; automatic reconciler retries are exhausted "
                "and physical cleanup requires recovery."
            )
        else:
            msg = "Dataset was already deleted; physical cleanup remains deferred to background reconciler."
        logger.info(
            "Repeated delete recovery for dataset '%s' (cleanup_status=%s, details=%s)",
            clean_id,
            cleanup_status,
            details,
        )
        return {
            "status": "already_deleted",
            "message": msg,
            "dataset_id": clean_id,
            "cleanup_status": cleanup_status,
            "cleanup_details": details,
        }

    logger.info("Dataset '%s' deleted (cleanup_status=%s, details=%s)", clean_id, cleanup_status, details)

    return {
        "status": "success",
        "message": "Dataset deleted successfully.",
        "dataset_id": clean_id,
        "cleanup_status": cleanup_status,
        "cleanup_details": details,
    }


@app.get("/jobs/{job_id}")
@app.get("/api/jobs/{job_id}")
@_rate_limited(settings.rate_limit_default)
async def get_job_status(
    request: Request,
    job_id: str,
    current_user: User = Depends(get_current_verified_user),
    db: Optional[AsyncSession] = Depends(get_optional_db_session),
) -> Dict[str, Any]:
    """Retrieve background job status scoped strictly to the authenticated owner."""
    if db is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    import uuid
    try:
        job_uuid = uuid.UUID(job_id.strip())
    except ValueError:
        raise HTTPException(status_code=404, detail="Job not found.")

    from sqlalchemy import select
    stmt = select(ProcessingJob).where(
        ProcessingJob.id == job_uuid,
        ProcessingJob.user_id == current_user.id,
    )
    result = await db.execute(stmt)
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    return {
        "id": str(job.id),
        "dataset_id": job.dataset_id,
        "job_type": job.job_type,
        "status": job.status,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health")
@app.get("/api/health")
@_exempt
async def health(dataset_manager: DatasetManager = Depends(get_dataset_manager)) -> Dict[str, Any]:
    """Liveness probe reporting application and database connectivity status."""
    db_health = await check_db_health(timeout=2.0)
    return {
        "status": "ok",
        "env": settings.app_env,
        "datasets_loaded": 0,
        "database": db_health["status"],
    }


@app.get("/ready")
@app.get("/api/ready")
@_exempt
async def ready(response: Response) -> Dict[str, str]:
    """Readiness probe: 503 until PostgreSQL answers.

    For monitoring and release checks. The hosting platform restarts the app when its own
    health check fails, so that check uses /health, which stays 200 during a database outage.
    """
    database = (await check_db_health(timeout=2.0))["status"]
    if database != "connected":
        response.status_code = 503
        return {"status": "not_ready", "database": database}
    return {"status": "ready", "database": database}

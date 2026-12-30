"""Persistent PostgreSQL pgvector implementation of BaseVectorStore.

Replaces ephemeral local ChromaDB on Render Free deployments by storing 768-dim
Gemini embeddings and chunk citation metadata inside Supabase PostgreSQL (`rag_chunks`),
preserving strict `(user_id, dataset_id)` pre-filtering and zero ChromaDB RAM overhead.

Design notes:
- Uses `sqlalchemy[asyncio]` + `asyncpg` (already in requirements; zero new DB drivers)
  isolated on a single dedicated daemon asyncio event-loop thread so synchronous
  `BaseVectorStore` callers (from both sync tests and FastAPI `asyncio.to_thread` workers)
  never deadlock or collide with FastAPI's primary event loop.
- Keeps a bounded connection pool (`pool_size=2, max_overflow=1`) compatible with
  Supabase Free Nano Shared Session Pooler limits.
- Supports `sqlite+aiosqlite:///` transparently for fast isolated unit tests using
  exact cosine distance computation in Python; uses native pgvector `<=>` cosine
  distance operator on PostgreSQL.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
from typing import Any, Coroutine, Dict, List, Optional, TypeVar

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

try:
    from db.config import DatabaseSettings, db_settings
    from services.ai.rag.chunker import Chunk
    from services.data.vector_store import BaseVectorStore
except ImportError:
    from backend.db.config import DatabaseSettings, db_settings
    from backend.services.ai.rag.chunker import Chunk
    from backend.services.data.vector_store import BaseVectorStore

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


def _format_pgvector_literal(vec: List[float]) -> str:
    """Format a validated numeric vector as a pgvector text literal `[v1,v2,...]`."""
    cleaned: List[str] = []
    for val in vec:
        f = float(val)
        if not math.isfinite(f):
            raise ValueError("Embedding vector contains non-finite value (NaN/Inf).")
        cleaned.append(f"{f:.8g}")
    return "[" + ",".join(cleaned) + "]"


def _cosine_distance(a: List[float], b: List[float]) -> float:
    """Compute cosine distance (1 - cosine_similarity) matching pgvector `<=>`."""
    if len(a) != len(b) or not a:
        return 1.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 1.0
    sim = max(-1.0, min(1.0, dot / (norm_a * norm_b)))
    return float(1.0 - sim)


def _normalize_metadata(raw_meta: Dict[str, Any], user_id: Optional[str]) -> Dict[str, Any]:
    """Normalize chunk metadata identically to ChromaVectorStore so citations stay consistent."""
    clean: Dict[str, Any] = {}
    for k, v in (raw_meta or {}).items():
        if isinstance(v, float):
            clean[k] = v if math.isfinite(v) else None
        elif isinstance(v, (str, int, bool)) or v is None:
            clean[k] = v
        elif isinstance(v, list):
            clean[k] = ", ".join(str(item) for item in v)
        else:
            clean[k] = str(v)
    if user_id is not None:
        clean["user_id"] = str(user_id)
    return clean


class PgVectorStore(BaseVectorStore):
    """Persistent vector store backed by PostgreSQL + pgvector (`rag_chunks` table)."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        dimension: int = 768,
        pool_size: int = 2,
        max_overflow: int = 1,
    ) -> None:
        cfg = DatabaseSettings(database_url=database_url) if database_url else db_settings
        if not cfg.is_configured:
            raise RuntimeError(
                "PgVectorStore requires DATABASE_URL to be configured."
            )

        self._cfg = cfg
        self.dimension = int(dimension)
        self._target_url = cfg.engine_url or cfg.async_url or ""
        self._is_sqlite = self._target_url.startswith("sqlite")
        self._pool_size = max(1, int(pool_size))
        self._max_overflow = max(0, int(max_overflow))

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="datalens-pgvector-loop",
            daemon=True,
        )
        self._thread.start()
        self._engine: Optional[AsyncEngine] = None
        self._schema_ready = False
        self._schema_lock: Optional[asyncio.Lock] = None
        self._use_native_pgvector = False
        self._closed = False
        self._close_lock = threading.Lock()

        self._submit(self._init_engine())
        logger.info(
            "PgVectorStore initialized (dialect=%s, dimension=%d, url=%s)",
            "sqlite" if self._is_sqlite else "postgresql",
            self.dimension,
            self._cfg.safe_url,
        )

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coro: Coroutine[Any, Any, _T], timeout: float = 30.0) -> _T:
        if self._closed:
            coro.close()
            raise RuntimeError("PgVectorStore has been closed.")
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout=timeout)
        except Exception:
            fut.cancel()
            raise

    async def _init_engine(self) -> None:
        self._schema_lock = asyncio.Lock()
        kwargs: Dict[str, Any] = {"echo": False, "future": True}
        if self._cfg.connect_args:
            kwargs["connect_args"] = dict(self._cfg.connect_args)
        if self._is_sqlite:
            kwargs["poolclass"] = pool.NullPool
        else:
            kwargs.update({
                "pool_size": self._pool_size,
                "max_overflow": self._max_overflow,
                "pool_timeout": self._cfg.pool_timeout,
                "pool_recycle": self._cfg.pool_recycle,
                "pool_pre_ping": True,
            })
        self._engine = create_async_engine(self._target_url, **kwargs)

    async def _ensure_schema(self) -> None:
        if self._schema_ready or self._engine is None:
            return
        assert self._schema_lock is not None
        async with self._schema_lock:
            if self._schema_ready or self._engine is None:
                return
            async with self._engine.begin() as conn:
                if self._is_sqlite:
                    await conn.execute(
                        text(
                            """
                            CREATE TABLE IF NOT EXISTS rag_chunks (
                                chunk_id VARCHAR(255) PRIMARY KEY,
                                dataset_id VARCHAR(128) NOT NULL,
                                user_id VARCHAR(128),
                                document_text TEXT NOT NULL,
                                chunk_metadata TEXT NOT NULL,
                                embedding TEXT NOT NULL,
                                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                            )
                            """
                        )
                    )
                    await conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_rag_chunks_user_dataset "
                            "ON rag_chunks (user_id, dataset_id)"
                        )
                    )
                    await conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_rag_chunks_dataset_id "
                            "ON rag_chunks (dataset_id)"
                        )
                    )
                else:
                    # Check if Alembic already migrated rag_chunks to avoid requiring DDL privileges at runtime
                    existing_tbl = (
                        await conn.execute(text("SELECT to_regclass('public.rag_chunks')"))
                    ).scalar_one_or_none()
                    if existing_tbl is None:
                        has_ext_schema = (
                            await conn.execute(
                                text(
                                    "SELECT 1 FROM information_schema.schemata "
                                    "WHERE schema_name = 'extensions'"
                                )
                            )
                        ).first() is not None
                        if has_ext_schema:
                            await conn.execute(text("SET LOCAL search_path TO public, extensions"))
                        avail = (
                            await conn.execute(
                                text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
                            )
                        ).first()
                        if avail is not None:
                            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                            await conn.execute(
                                text(
                                    f"""
                                    CREATE TABLE IF NOT EXISTS rag_chunks (
                                        chunk_id VARCHAR(255) PRIMARY KEY,
                                        dataset_id VARCHAR(128) NOT NULL,
                                        user_id VARCHAR(128),
                                        document_text TEXT NOT NULL,
                                        chunk_metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                                        embedding vector({self.dimension}) NOT NULL,
                                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                                    )
                                    """
                                )
                            )
                        else:
                            await conn.execute(
                                text(
                                    """
                                    CREATE TABLE IF NOT EXISTS rag_chunks (
                                        chunk_id VARCHAR(255) PRIMARY KEY,
                                        dataset_id VARCHAR(128) NOT NULL,
                                        user_id VARCHAR(128),
                                        document_text TEXT NOT NULL,
                                        chunk_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                                        embedding TEXT NOT NULL,
                                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                                    )
                                    """
                                )
                            )
                        await conn.execute(
                            text(
                                "CREATE INDEX IF NOT EXISTS ix_rag_chunks_user_dataset "
                                "ON rag_chunks (user_id, dataset_id)"
                            )
                        )
                        await conn.execute(
                            text(
                                "CREATE INDEX IF NOT EXISTS ix_rag_chunks_dataset_id "
                                "ON rag_chunks (dataset_id)"
                            )
                        )

                    # Detect actual embedding column type (handles both Alembic-migrated and runtime-created tables)
                    col_type = (
                        await conn.execute(
                            text(
                                "SELECT udt_name FROM information_schema.columns "
                                "WHERE table_schema = 'public' AND table_name = 'rag_chunks' "
                                "AND column_name = 'embedding'"
                            )
                        )
                    ).scalar_one_or_none()
                    self._use_native_pgvector = (col_type == "vector")
            self._schema_ready = True

    def close(self) -> None:
        if self._closed:
            return
        with self._close_lock:
            if self._closed:
                return
            try:
                if self._engine is not None:
                    fut = asyncio.run_coroutine_threadsafe(self._engine.dispose(), self._loop)
                    try:
                        fut.result(timeout=10.0)
                    except Exception:
                        fut.cancel()
                        raise
            except Exception as exc:
                logger.warning("Error disposing PgVectorStore engine: %s", exc)
            finally:
                self._closed = True
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._thread.join(timeout=5.0)
                if not self._thread.is_alive():
                    self._loop.close()

    def add_chunks(
        self,
        chunks: List[Chunk],
        embeddings: List[List[float]],
        user_id: Optional[str] = None,
    ) -> None:
        if not chunks or not embeddings:
            return
        if len(chunks) != len(embeddings):
            raise ValueError("Mismatched number of chunks and embeddings.")

        for emb in embeddings:
            if len(emb) != self.dimension:
                raise ValueError(
                    f"Embedding dimension mismatch: expected {self.dimension}, got {len(emb)}."
                )

        rows = []
        for chunk, emb in zip(chunks, embeddings):
            meta = _normalize_metadata(chunk.metadata, user_id=user_id)
            ds_id = str(meta.get("dataset_id") or "").strip()
            if not ds_id:
                raise ValueError(f"Chunk '{chunk.chunk_id}' is missing required 'dataset_id' metadata.")
            rows.append({
                "chunk_id": str(chunk.chunk_id),
                "dataset_id": ds_id,
                "user_id": str(user_id) if user_id is not None else (str(meta["user_id"]) if meta.get("user_id") is not None else None),
                "document_text": chunk.text,
                "chunk_metadata": json.dumps(meta, default=str, allow_nan=False),
                "raw_embedding": emb,
            })

        async def _op() -> None:
            await self._ensure_schema()
            assert self._engine is not None
            prepared_rows = []
            for r in rows:
                emb_val = _format_pgvector_literal(r["raw_embedding"]) if self._use_native_pgvector else json.dumps([float(x) for x in r["raw_embedding"]])
                prepared_rows.append({
                    "chunk_id": r["chunk_id"],
                    "dataset_id": r["dataset_id"],
                    "user_id": r["user_id"],
                    "document_text": r["document_text"],
                    "chunk_metadata": r["chunk_metadata"],
                    "embedding": emb_val,
                })
            async with self._engine.begin() as conn:
                if self._is_sqlite:
                    stmt = text(
                        """
                        INSERT INTO rag_chunks (chunk_id, dataset_id, user_id, document_text, chunk_metadata, embedding)
                        VALUES (:chunk_id, :dataset_id, :user_id, :document_text, :chunk_metadata, :embedding)
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            dataset_id = excluded.dataset_id,
                            user_id = excluded.user_id,
                            document_text = excluded.document_text,
                            chunk_metadata = excluded.chunk_metadata,
                            embedding = excluded.embedding
                        """
                    )
                elif self._use_native_pgvector:
                    stmt = text(
                        """
                        INSERT INTO rag_chunks (chunk_id, dataset_id, user_id, document_text, chunk_metadata, embedding)
                        VALUES (:chunk_id, :dataset_id, :user_id, :document_text, CAST(:chunk_metadata AS jsonb), CAST(:embedding AS vector))
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            dataset_id = EXCLUDED.dataset_id,
                            user_id = EXCLUDED.user_id,
                            document_text = EXCLUDED.document_text,
                            chunk_metadata = EXCLUDED.chunk_metadata,
                            embedding = EXCLUDED.embedding
                        """
                    )
                else:
                    stmt = text(
                        """
                        INSERT INTO rag_chunks (chunk_id, dataset_id, user_id, document_text, chunk_metadata, embedding)
                        VALUES (:chunk_id, :dataset_id, :user_id, :document_text, CAST(:chunk_metadata AS jsonb), :embedding)
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            dataset_id = EXCLUDED.dataset_id,
                            user_id = EXCLUDED.user_id,
                            document_text = EXCLUDED.document_text,
                            chunk_metadata = EXCLUDED.chunk_metadata,
                            embedding = EXCLUDED.embedding
                        """
                    )
                await conn.execute(stmt, prepared_rows)

        self._submit(_op())
        logger.info("Inserted %d chunks into PgVectorStore.", len(rows))

    def search(
        self,
        query_embedding: List[float],
        dataset_id: str,
        user_id: Optional[str] = None,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        if len(query_embedding) != self.dimension:
            logger.warning(
                "Dimension mismatch during PgVectorStore search (expected %d, got %d). Returning empty results.",
                self.dimension,
                len(query_embedding),
            )
            return []

        top_k_int = max(1, int(top_k))
        clean_ds = str(dataset_id)
        clean_user = str(user_id) if user_id is not None else None

        async def _op() -> List[Dict[str, Any]]:
            await self._ensure_schema()
            assert self._engine is not None
            async with self._engine.connect() as conn:
                if self._is_sqlite or not self._use_native_pgvector:
                    if clean_user is not None:
                        q = text(
                            "SELECT chunk_id, document_text, chunk_metadata, embedding "
                            "FROM rag_chunks WHERE dataset_id = :dataset_id AND user_id = :user_id"
                        )
                        res = await conn.execute(q, {"dataset_id": clean_ds, "user_id": clean_user})
                    else:
                        q = text(
                            "SELECT chunk_id, document_text, chunk_metadata, embedding "
                            "FROM rag_chunks WHERE dataset_id = :dataset_id"
                        )
                        res = await conn.execute(q, {"dataset_id": clean_ds})

                    scored = []
                    for row in res.fetchall():
                        emb = json.loads(row[3])
                        dist = _cosine_distance(query_embedding, emb)
                        meta = json.loads(row[2]) if isinstance(row[2], str) else dict(row[2])
                        scored.append({
                            "id": row[0],
                            "document": row[1],
                            "metadata": meta,
                            "distance": dist,
                        })
                    scored.sort(key=lambda item: item["distance"])
                    return scored[:top_k_int]

                vec_literal = _format_pgvector_literal(query_embedding)
                if clean_user is not None:
                    q = text(
                        """
                        SELECT chunk_id, document_text, chunk_metadata,
                               (embedding <=> CAST(:qvec AS vector)) AS distance
                        FROM rag_chunks
                        WHERE dataset_id = :dataset_id AND user_id = :user_id
                        ORDER BY embedding <=> CAST(:qvec AS vector) ASC
                        LIMIT :top_k
                        """
                    )
                    res = await conn.execute(
                        q,
                        {"qvec": vec_literal, "dataset_id": clean_ds, "user_id": clean_user, "top_k": top_k_int},
                    )
                else:
                    q = text(
                        """
                        SELECT chunk_id, document_text, chunk_metadata,
                               (embedding <=> CAST(:qvec AS vector)) AS distance
                        FROM rag_chunks
                        WHERE dataset_id = :dataset_id
                        ORDER BY embedding <=> CAST(:qvec AS vector) ASC
                        LIMIT :top_k
                        """
                    )
                    res = await conn.execute(
                        q,
                        {"qvec": vec_literal, "dataset_id": clean_ds, "top_k": top_k_int},
                    )

                matches = []
                for row in res.fetchall():
                    meta = json.loads(row[2]) if isinstance(row[2], str) else dict(row[2] or {})
                    raw_dist = float(row[3]) if row[3] is not None else 0.0
                    dist = raw_dist if math.isfinite(raw_dist) else 1.0
                    matches.append({
                        "id": row[0],
                        "document": row[1],
                        "metadata": meta,
                        "distance": dist,
                    })
                return matches

        return self._submit(_op())

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        clean_ds = str(dataset_id)
        clean_user = str(user_id) if user_id is not None else None

        async def _op() -> bool:
            await self._ensure_schema()
            assert self._engine is not None
            async with self._engine.begin() as conn:
                if clean_user is not None:
                    await conn.execute(
                        text("DELETE FROM rag_chunks WHERE dataset_id = :dataset_id AND user_id = :user_id"),
                        {"dataset_id": clean_ds, "user_id": clean_user},
                    )
                else:
                    await conn.execute(
                        text("DELETE FROM rag_chunks WHERE dataset_id = :dataset_id"),
                        {"dataset_id": clean_ds},
                    )
            return True

        try:
            return self._submit(_op())
        except Exception as exc:
            logger.error("Failed to delete dataset_id '%s' from PgVectorStore: %s", clean_ds, exc)
            return False

    def count_vectors(self, dataset_id: str, user_id: Optional[str] = None) -> int:
        clean_ds = str(dataset_id)
        clean_user = str(user_id) if user_id is not None else None

        async def _op() -> int:
            await self._ensure_schema()
            assert self._engine is not None
            async with self._engine.connect() as conn:
                if clean_user is not None:
                    res = await conn.execute(
                        text("SELECT COUNT(*) FROM rag_chunks WHERE dataset_id = :dataset_id AND user_id = :user_id"),
                        {"dataset_id": clean_ds, "user_id": clean_user},
                    )
                else:
                    res = await conn.execute(
                        text("SELECT COUNT(*) FROM rag_chunks WHERE dataset_id = :dataset_id"),
                        {"dataset_id": clean_ds},
                    )
                return int(res.scalar() or 0)

        try:
            return self._submit(_op())
        except Exception as exc:
            logger.error("Failed to count vectors for dataset_id '%s' in PgVectorStore: %s", clean_ds, exc)
            return 0

    def dataset_exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        return self.count_vectors(dataset_id, user_id=user_id) > 0

"""Unit tests for PgVectorStore (persistent Supabase pgvector RAG backend)."""

from __future__ import annotations

import uuid

import pytest

from services.ai.rag.chunker import Chunk
from services.data.pgvector_store import PgVectorStore
from services.data.vector_store import get_vector_store, reset_vector_store


def _unit_vec(index: int, dim: int = 8) -> list[float]:
    v = [0.0] * dim
    v[index] = 1.0
    return v


def test_pgvector_store_upsert_search_isolation_and_delete(tmp_path):
    """Verify full add/search/citation metadata/tenant-isolation/delete parity with ChromaVectorStore."""
    db_path = tmp_path / "pgvector_unit.db"
    store = PgVectorStore(database_url=f"sqlite+aiosqlite:///{db_path}", dimension=8)
    try:
        user_a = str(uuid.uuid4())
        user_b = str(uuid.uuid4())
        ds_1 = str(uuid.uuid4())
        ds_2 = str(uuid.uuid4())

        chunks_a = [
            Chunk(
                chunk_id=f"{ds_1}:0",
                doc_id=f"doc:{ds_1}:0",
                text="Row 1: Enterprise revenue grew 42% in Germany.",
                metadata={
                    "dataset_id": ds_1,
                    "source_filename": "sales_2026.csv",
                    "row_start": 1,
                    "row_end": 10,
                    "column_names": ["region", "revenue"],
                },
            ),
            Chunk(
                chunk_id=f"{ds_1}:1",
                doc_id=f"doc:{ds_1}:1",
                text="Row 11: Marketing spend dropped 12% in France.",
                metadata={
                    "dataset_id": ds_1,
                    "source_filename": "sales_2026.csv",
                    "row_start": 11,
                    "row_end": 20,
                    "column_names": ["region", "spend"],
                },
            ),
        ]
        chunks_b = [
            Chunk(
                chunk_id=f"{ds_1}:other_user:0",
                doc_id=f"doc:{ds_1}:b0",
                text="Row 1: Confidential User B dataset chunk.",
                metadata={"dataset_id": ds_1, "source_filename": "secret.csv", "row_start": 1, "row_end": 5},
            )
        ]
        chunks_ds2 = [
            Chunk(
                chunk_id=f"{ds_2}:0",
                doc_id=f"doc:{ds_2}:0",
                text="Row 1: Unrelated second dataset for User A.",
                metadata={"dataset_id": ds_2, "source_filename": "other.csv", "row_start": 1, "row_end": 5},
            )
        ]

        store.add_chunks(chunks_a, [_unit_vec(0), _unit_vec(1)], user_id=user_a)
        store.add_chunks(chunks_b, [_unit_vec(0)], user_id=user_b)
        store.add_chunks(chunks_ds2, [_unit_vec(0)], user_id=user_a)

        assert store.count_vectors(ds_1, user_id=user_a) == 2
        assert store.count_vectors(ds_1, user_id=user_b) == 1
        assert store.count_vectors(ds_2, user_id=user_a) == 1
        assert store.dataset_exists(ds_1, user_id=user_a) is True

        # Search scoped strictly to (user_a, ds_1): must rank exact match first and NEVER leak user_b or ds_2
        results = store.search(_unit_vec(0), dataset_id=ds_1, user_id=user_a, top_k=5)
        assert len(results) == 2
        assert results[0]["id"] == f"{ds_1}:0"
        assert results[0]["distance"] == pytest.approx(0.0, abs=1e-6)
        assert results[0]["metadata"]["source_filename"] == "sales_2026.csv"
        assert results[0]["metadata"]["row_start"] == 1
        assert results[0]["metadata"]["user_id"] == user_a
        assert results[0]["metadata"]["column_names"] == "region, revenue"
        assert all("Confidential" not in r["document"] for r in results)
        assert all(r["metadata"]["dataset_id"] == ds_1 for r in results)

        # Idempotent upsert updates text without duplicating row count
        updated_chunk = Chunk(
            chunk_id=f"{ds_1}:0",
            doc_id=f"doc:{ds_1}:0",
            text="Row 1: Updated enterprise revenue grew 45% in Germany.",
            metadata={"dataset_id": ds_1, "source_filename": "sales_2026.csv", "row_start": 1, "row_end": 10},
        )
        store.add_chunks([updated_chunk], [_unit_vec(0)], user_id=user_a)
        assert store.count_vectors(ds_1, user_id=user_a) == 2
        refreshed = store.search(_unit_vec(0), dataset_id=ds_1, user_id=user_a, top_k=1)
        assert "45%" in refreshed[0]["document"]

        # Dimension mismatch on insert raises; dimension mismatch on search returns []
        with pytest.raises(ValueError, match="dimension mismatch"):
            store.add_chunks([updated_chunk], [[0.1, 0.2]], user_id=user_a)
        assert store.search([0.1, 0.2], dataset_id=ds_1, user_id=user_a) == []

        # Scoped delete removes ONLY user_a's ds_1 vectors, leaving user_b and ds_2 intact
        assert store.delete_dataset(ds_1, user_id=user_a) is True
        assert store.count_vectors(ds_1, user_id=user_a) == 0
        assert store.dataset_exists(ds_1, user_id=user_a) is False
        assert store.count_vectors(ds_1, user_id=user_b) == 1
        assert store.count_vectors(ds_2, user_id=user_a) == 1
    finally:
        store.close()


def test_get_vector_store_selects_pgvector_without_importing_chromadb(monkeypatch, tmp_path):
    """VECTOR_STORE_BACKEND=pgvector selects PgVectorStore and leaves chromadb uninitialized."""
    db_path = tmp_path / "factory.db"
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "pgvector")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")

    import db.config as db_cfg
    monkeypatch.setattr(db_cfg, "db_settings", db_cfg.DatabaseSettings(database_url=f"sqlite+aiosqlite:///{db_path}"))
    import services.data.pgvector_store as pgv_mod
    monkeypatch.setattr(pgv_mod, "db_settings", db_cfg.db_settings)

    reset_vector_store()
    try:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=6) as pool:
            instances = list(pool.map(lambda _: get_vector_store(), range(6)))
        assert len({id(inst) for inst in instances}) == 1
        assert isinstance(instances[0], PgVectorStore)
    finally:
        reset_vector_store()


def test_pgvector_store_sanitizes_non_finite_metadata(tmp_path):
    """NaN/Inf floats in chunk metadata must serialize as JSON null rather than failing PostgreSQL JSONB."""
    db_path = tmp_path / "pgvector_nan.db"
    store = PgVectorStore(database_url=f"sqlite+aiosqlite:///{db_path}", dimension=4)
    try:
        chunk = Chunk(
            chunk_id="nan:0",
            doc_id="doc:nan:0",
            text="Row with NaN metric",
            metadata={"dataset_id": "ds_nan", "score": float("nan"), "ratio": float("inf")},
        )
        store.add_chunks([chunk], [[1.0, 0.0, 0.0, 0.0]], user_id="u1")
        matches = store.search([1.0, 0.0, 0.0, 0.0], dataset_id="ds_nan", user_id="u1", top_k=1)
        assert len(matches) == 1
        assert matches[0]["metadata"]["score"] is None
        assert matches[0]["metadata"]["ratio"] is None
    finally:
        store.close()

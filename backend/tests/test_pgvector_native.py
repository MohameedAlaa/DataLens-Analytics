"""Configured Gemini embedding model against a real pgvector `vector(768)` column.

Needs PostgreSQL with the pgvector extension (CI uses pgvector/pgvector:pg16); skipped elsewhere.
The live Gemini call is opt-in: set DATALENS_LIVE_GEMINI_KEY to a free-tier key.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import re
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from db.base import Base
from services.ai.embeddings import embedding_service
from services.ai.embeddings.embedding_service import GeminiEmbeddingService
from services.ai.rag.chunker import Chunk
from services.data.pgvector_store import PgVectorStore

PG_TEST_URL = (
    os.getenv("TEST_DATABASE_URL")
    or os.getenv("DATABASE_TEST_URL")
    or "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"
)
# conftest replaces this method in every test; keep the shipped one.
_REAL_EMBED_BATCH = GeminiEmbeddingService._embed_batch

DOCUMENTS = [
    "Enterprise revenue grew in Germany during the third quarter",
    "Marketing spend dropped in France after the campaign ended",
    "Warehouse temperature sensors reported a cooling failure",
]
QUERY = "How much did revenue grow in Germany?"


def _load_migration(name: str):
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_sql(*statements, commit: bool = False):
    """Run statements in one transaction and return the last result's rows."""

    async def _op():
        engine = create_async_engine(PG_TEST_URL, poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                rows = []
                for sql, params in statements:
                    res = await conn.execute(text(sql), params)
                    rows = res.fetchall() if res.returns_rows else []
                await (conn.commit() if commit else conn.rollback())
                return rows
        finally:
            await engine.dispose()

    return asyncio.run(_op())


@pytest.fixture
def pg():
    try:
        _run_sql(("SELECT 1", {}))
    except Exception as exc:
        pytest.skip(f"PostgreSQL datalens_test unavailable: {exc}")


@pytest.fixture
def native_store(pg):
    column = _run_sql((
        "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
        "WHERE attrelid = to_regclass('public.rag_chunks') AND attname = 'embedding'", {},
    ))
    if not column or not column[0][0].endswith(")"):
        pytest.skip("rag_chunks has no native pgvector column (extension not installed)")
    assert column[0][0].split(".")[-1] == "vector(768)"
    store = PgVectorStore(database_url=PG_TEST_URL)
    yield store
    store.close()


def _fake_gemini(monkeypatch, dimension: int) -> list[dict]:
    """Serve batchEmbedContents with word-overlap vectors, unnormalized like the real 768-dim output."""
    requests: list[dict] = []

    def _values(content: str) -> list[float]:
        vec = [0.001] * dimension
        for word in re.findall(r"[a-z]{4,}", content.lower()):
            vec[int(hashlib.sha256(word[:4].encode()).hexdigest(), 16) % dimension] += 3.0
        return vec

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append({"url": str(request.url), "body": body})
        texts = [r["content"]["parts"][0]["text"] for r in body["requests"]]
        return httpx.Response(200, json={"embeddings": [{"values": _values(t)} for t in texts]})

    real_client = httpx.Client
    monkeypatch.setattr(GeminiEmbeddingService, "_embed_batch", _REAL_EMBED_BATCH)
    monkeypatch.setattr(
        embedding_service.httpx, "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(_handler), **kw),
    )
    return requests


def _configured_service(monkeypatch, api_key: str = "mock-key") -> GeminiEmbeddingService:
    monkeypatch.setattr(embedding_service, "_global_embedding_service", None)
    service = embedding_service.get_embedding_service()
    monkeypatch.setattr(service, "api_key", api_key)
    return service


def _assert_insert_and_search(store: PgVectorStore, service: GeminiEmbeddingService) -> None:
    dataset_id, owner, other = (str(uuid.uuid4()) for _ in range(3))
    chunks = [
        Chunk(chunk_id=f"{dataset_id}:{i}", doc_id=dataset_id, text=doc, metadata={"dataset_id": dataset_id})
        for i, doc in enumerate(DOCUMENTS)
    ]
    try:
        store.add_chunks(chunks, service.embed_documents(DOCUMENTS), user_id=owner)
        stored = _run_sql((
            "SELECT DISTINCT vector_dims(embedding) FROM rag_chunks WHERE dataset_id = :d", {"d": dataset_id},
        ))
        assert stored == [(768,)]

        query = service.embed_documents([QUERY])[0]
        matches = store.search(query, dataset_id=dataset_id, user_id=owner, top_k=3)
        assert [m["document"] for m in matches][0] == DOCUMENTS[0]
        distances = [m["distance"] for m in matches]
        assert len(distances) == 3 and distances == sorted(distances) and distances[0] < distances[1]
        assert store.search(query, dataset_id=dataset_id, user_id=other) == []
    finally:
        store.delete_dataset(dataset_id)


def test_configured_model_store_and_migration_agree_on_dimension(monkeypatch):
    service = _configured_service(monkeypatch)
    assert isinstance(service, GeminiEmbeddingService)
    assert service.model_name == "gemini-embedding-001"
    migration = _load_migration("0006_pgvector_rag_chunks")
    assert service.dimension == migration.VECTOR_DIMENSION == 768


def test_configured_model_insert_and_similarity_search(monkeypatch, native_store):
    requests = _fake_gemini(monkeypatch, dimension=768)
    _assert_insert_and_search(native_store, _configured_service(monkeypatch))
    assert all(r["url"].endswith("/models/gemini-embedding-001:batchEmbedContents") for r in requests)
    assert {item["outputDimensionality"] for r in requests for item in r["body"]["requests"]} == {768}


@pytest.mark.parametrize("dimension", [384, 3072])
def test_service_rejects_wrong_dimension_from_api(monkeypatch, dimension):
    """384 is the old all-MiniLM-L6-v2 size, 3072 the Gemini default: never store or cut either."""
    _fake_gemini(monkeypatch, dimension=dimension)
    with pytest.raises(RuntimeError, match=f"expected 768.*{dimension}"):
        _configured_service(monkeypatch).embed_documents(DOCUMENTS)


def test_database_rejects_384_dimensional_vector(native_store):
    chunk = Chunk(chunk_id="minilm:0", doc_id="minilm", text="x", metadata={"dataset_id": "minilm"})
    with pytest.raises(ValueError, match="expected 768, got 384"):
        native_store.add_chunks([chunk], [[0.1] * 384])
    with pytest.raises(DBAPIError, match="expected 768 dimensions, not 384"):
        _run_sql((
            "INSERT INTO rag_chunks (chunk_id, dataset_id, document_text, embedding) "
            "VALUES ('minilm:0', 'minilm', 'x', CAST(CAST(:v AS text) AS vector))",
            {"v": json.dumps([0.1] * 384)},
        ))


@pytest.mark.skipif(not os.getenv("DATALENS_LIVE_GEMINI_KEY"), reason="live Gemini call is opt-in")
def test_live_gemini_insert_and_similarity_search(monkeypatch, native_store):
    monkeypatch.setattr(GeminiEmbeddingService, "_embed_batch", _REAL_EMBED_BATCH)
    _assert_insert_and_search(
        native_store, _configured_service(monkeypatch, os.environ["DATALENS_LIVE_GEMINI_KEY"])
    )


def test_supabase_public_api_roles_lose_access_to_every_table(pg):
    """Rolled back at the end, so the test database keeps its roles and grants."""
    lockdown = _load_migration("0007_supabase_data_api_lockdown").LOCKDOWN_SQL
    create_role = (
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{0}') "
        "THEN CREATE ROLE {0} NOLOGIN; END IF; END $$"
    )
    readable = (
        "SELECT c.relname FROM pg_class c, unnest(ARRAY['anon', 'authenticated']) AS r "
        "WHERE c.relnamespace = CAST('public' AS regnamespace) AND c.relkind = 'r' "
        "AND has_table_privilege(CAST(r AS name), c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')"
    )
    setup = [
        (create_role.format("anon"), {}),
        (create_role.format("authenticated"), {}),
        ("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated", {}),
        ("GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated", {}),
    ]
    before = {row[0] for row in _run_sql(*setup, (readable, {}))}
    assert set(Base.metadata.tables) | {"rag_chunks"} <= before

    after = _run_sql(*setup, (lockdown, {}), ("CREATE TABLE added_later (id int)", {}), (readable, {}))
    assert after == []

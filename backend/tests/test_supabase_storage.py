"""Unit & recovery tests for SupabaseStorageEngine (zero-cost persistent dataset storage)."""

from __future__ import annotations

import json
from typing import Dict
import uuid

import httpx
import pandas as pd
import pytest

from services.storage.supabase_storage import (
    SUPABASE_FREE_MAX_OBJECT_BYTES,
    SupabaseStorageEngine,
)


def _make_mock_supabase_transport(objects: Dict[str, bytes], *, fail_meta_upload: bool = False):
    """In-memory mock of Supabase Storage REST API v1."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-service-role-key"
        assert request.headers.get("apikey") == "test-service-role-key"
        path = request.url.path

        # Bulk delete: DELETE /storage/v1/object/<bucket>
        if request.method == "DELETE" and path == "/storage/v1/object/datalens-datasets":
            payload = json.loads(request.content.decode("utf-8"))
            for key in payload.get("prefixes", []):
                objects.pop(key, None)
            return httpx.Response(200, json=[])

        # List: POST /storage/v1/object/list/<bucket>
        if request.method == "POST" and path == "/storage/v1/object/list/datalens-datasets":
            payload = json.loads(request.content.decode("utf-8"))
            prefix = payload.get("prefix", "")
            seen = set()
            for key in objects:
                if key.startswith(prefix):
                    rest = key[len(prefix):]
                    head = rest.split("/", 1)[0]
                    if head:
                        seen.add(head)
            return httpx.Response(200, json=[{"name": name} for name in sorted(seen)])

        obj_prefix = "/storage/v1/object/datalens-datasets/"
        if path.startswith(obj_prefix):
            obj_key = path[len(obj_prefix):]
            if request.method == "POST":
                if fail_meta_upload and obj_key.endswith("/meta.json"):
                    return httpx.Response(500, json={"error": "simulated failure"})
                objects[obj_key] = bytes(request.content)
                return httpx.Response(200, json={"Key": f"datalens-datasets/{obj_key}"})
            if request.method == "GET":
                if obj_key not in objects:
                    return httpx.Response(404, json={"statusCode": "404", "error": "not_found"})
                return httpx.Response(200, content=objects[obj_key])

        return httpx.Response(404, json={"error": "unknown route"})

    return httpx.MockTransport(handler)


def test_supabase_storage_roundtrip_and_cold_start_recovery():
    """Datasets written before a Render restart must hydrate cleanly in a fresh engine instance."""
    bucket_objects: Dict[str, bytes] = {}
    client = httpx.Client(transport=_make_mock_supabase_transport(bucket_objects))
    engine1 = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        http_client=client,
    )

    user_a = str(uuid.uuid4())
    user_b = str(uuid.uuid4())
    ds_id = str(uuid.uuid4())
    df = pd.DataFrame({"region": ["EU", "US"], "revenue": [100.5, 250.0]})
    meta = {"dataset_id": ds_id, "filename": "sales.csv", "rows": 2, "cols": 2, "indexing_status": "PENDING"}

    engine1.store(ds_id, df, meta, user_id=user_a)
    assert f"{user_a}/{ds_id}/data.parquet" in bucket_objects
    assert f"{user_a}/{ds_id}/meta.json" in bucket_objects

    # Simulate Render 15-minute spin-down / cold restart: brand-new engine with empty RAM cache
    engine2 = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        http_client=client,
    )

    assert engine2.exists(ds_id, user_id=user_a) is True
    recovered_meta = engine2.get_metadata(ds_id, user_id=user_a)
    assert recovered_meta is not None
    assert recovered_meta["filename"] == "sales.csv"
    assert recovered_meta["storage_backend"] == "supabase"

    recovered_df = engine2.get(ds_id, user_id=user_a)
    assert recovered_df is not None
    pd.testing.assert_frame_equal(recovered_df, df)

    # Strict cross-tenant isolation: user_b cannot see, read, list, update, or delete user_a's dataset
    assert engine2.exists(ds_id, user_id=user_b) is False
    assert engine2.get(ds_id, user_id=user_b) is None
    assert engine2.get_metadata(ds_id, user_id=user_b) is None
    assert engine2.list_ids(user_id=user_b) == []
    assert engine2.list_ids(user_id=None) == []
    assert engine2.delete(ds_id, user_id=user_b) is False
    assert engine2.update_metadata_if_exists(ds_id, {"indexing_status": "READY"}, user_id=user_b) is False

    # Authorized metadata update & listing
    assert engine2.list_ids(user_id=user_a) == [ds_id]
    assert engine2.update_metadata_if_exists(ds_id, {"indexing_status": "READY", "vector_count": 12}, user_id=user_a) is True
    assert engine2.get_metadata(ds_id, user_id=user_a)["indexing_status"] == "READY"
    assert engine2.get_metadata(ds_id, user_id=user_a)["vector_count"] == 12

    # Authorized delete removes both objects from Supabase Storage
    assert engine2.delete(ds_id, user_id=user_a) is True
    assert bucket_objects == {}
    assert engine2.exists(ds_id, user_id=user_a) is False
    assert engine2.get(ds_id, user_id=user_a) is None


def test_supabase_storage_compensates_partial_upload_on_meta_failure():
    """If meta.json upload fails, data.parquet must be deleted so no orphaned file remains."""
    bucket_objects: Dict[str, bytes] = {}
    client = httpx.Client(transport=_make_mock_supabase_transport(bucket_objects, fail_meta_upload=True))
    engine = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        http_client=client,
    )
    user_id = str(uuid.uuid4())
    ds_id = str(uuid.uuid4())
    with pytest.raises(RuntimeError, match="upload failed"):
        engine.store(ds_id, pd.DataFrame({"a": [1, 2]}), {"filename": "x.csv"}, user_id=user_id)
    assert bucket_objects == {}


def test_supabase_storage_rejects_traversal_and_oversized_objects():
    """Rejects path traversal identifiers and files exceeding Supabase Free 50 MB single-object cap."""
    bucket_objects: Dict[str, bytes] = {}
    client = httpx.Client(transport=_make_mock_supabase_transport(bucket_objects))
    engine = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        max_object_bytes=1024,
        http_client=client,
    )
    assert engine.max_object_bytes == 1024
    assert SUPABASE_FREE_MAX_OBJECT_BYTES == 50 * 1024 * 1024

    with pytest.raises(ValueError):
        engine.store("../escape", pd.DataFrame({"a": [1]}), {}, user_id="user-1")
    with pytest.raises(ValueError):
        engine.store("ds-1", pd.DataFrame({"a": [1]}), {}, user_id=None)
    assert engine.get("../escape", user_id="user-1") is None
    assert engine.get("ds-1", user_id="../evil") is None

    # Exceeding configured single-object size limit raises clear ValueError before network call
    big_df = pd.DataFrame({"txt": [f"row-{i}-" + ("x" * 64) for i in range(500)]})
    with pytest.raises(ValueError, match="single-file limit"):
        engine.store("ds-big", big_df, {"filename": "big.csv"}, user_id="user-1")
    assert bucket_objects == {}

    # Percent-encoded traversal, query injection, and fragment injection are rejected
    for bad_id in ("%2e%2e%2fsecret", "ds%2Fother", "ds?foo=bar", "ds#frag", "ds space"):
        with pytest.raises(ValueError):
            engine.store(bad_id, pd.DataFrame({"a": [1]}), {}, user_id="user-1")
        assert engine.get(bad_id, user_id="user-1") is None


def test_supabase_storage_failed_delete_does_not_tombstone_and_preserves_retry():
    """If Supabase DELETE returns HTTP 500, dataset must remain visible so reconciler retries cleanup."""
    bucket_objects: Dict[str, bytes] = {}
    state = {"fail_delete": True}

    base_transport = _make_mock_supabase_transport(bucket_objects)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE" and state["fail_delete"]:
            return httpx.Response(500, json={"error": "upstream storage outage"})
        return base_transport.handle_request(request)

    engine = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    user_id = str(uuid.uuid4())
    ds_id = str(uuid.uuid4())
    engine.store(ds_id, pd.DataFrame({"v": [1, 2]}), {"filename": "retry.csv"}, user_id=user_id)

    # First delete fails -> must return False and NOT falsely mark dataset gone
    assert engine.delete(ds_id, user_id=user_id) is False
    assert engine.exists(ds_id, user_id=user_id) is True
    assert f"{user_id}/{ds_id}/data.parquet" in bucket_objects

    # Retry succeeds once upstream recovers
    state["fail_delete"] = False
    assert engine.delete(ds_id, user_id=user_id) is True
    assert engine.exists(ds_id, user_id=user_id) is False
    assert bucket_objects == {}


def test_supabase_storage_cleanup_enforces_expected_relative_path():
    """cleanup_dataset_files must reject mismatched expected_relative_path with StorageSecurityError."""
    from dataset_manager import StorageSecurityError

    bucket_objects: Dict[str, bytes] = {}
    engine = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        http_client=httpx.Client(transport=_make_mock_supabase_transport(bucket_objects)),
    )
    user_id = str(uuid.uuid4())
    ds_id = str(uuid.uuid4())
    engine.store(ds_id, pd.DataFrame({"x": [1]}), {"filename": "a.csv"}, user_id=user_id)

    with pytest.raises(StorageSecurityError):
        engine.cleanup_dataset_files(ds_id, user_id=user_id, expected_relative_path=f"other-user/{ds_id}")
    assert f"{user_id}/{ds_id}/data.parquet" in bucket_objects

    assert engine.cleanup_dataset_files(ds_id, user_id=user_id, expected_relative_path=f"{user_id}/{ds_id}") is True
    assert bucket_objects == {}


def test_supabase_storage_mixed_type_parquet_fallback_and_safe_overwrite():
    """Mixed-type object columns serialize cleanly and failed overwrite preserves existing parquet."""
    bucket_objects: Dict[str, bytes] = {}
    state = {"fail_meta": False}
    base_transport = _make_mock_supabase_transport(bucket_objects)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and state["fail_meta"] and request.url.path.endswith("/meta.json"):
            return httpx.Response(500, json={"error": "meta write failed"})
        return base_transport.handle_request(request)

    engine = SupabaseStorageEngine(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-role-key",
        bucket="datalens-datasets",
        max_cache_bytes=16,  # Force byte-cap eviction behavior check too
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    user_id = str(uuid.uuid4())
    ds_id = str(uuid.uuid4())
    mixed_df = pd.DataFrame({"mixed": [1, "two", 3.5, None]})
    engine.store(ds_id, mixed_df, {"filename": "mixed.xlsx"}, user_id=user_id)
    assert engine._df_cache == {}  # Larger than 16-byte cache cap -> not retained in RAM
    loaded = engine.get(ds_id, user_id=user_id)
    assert loaded is not None and len(loaded) == 4

    # Failed overwrite must NOT delete the pre-existing data.parquet
    state["fail_meta"] = True
    with pytest.raises(RuntimeError, match="upload failed"):
        engine.store(ds_id, pd.DataFrame({"mixed": ["new"]}), {"filename": "mixed.xlsx"}, user_id=user_id)
    assert f"{user_id}/{ds_id}/data.parquet" in bucket_objects

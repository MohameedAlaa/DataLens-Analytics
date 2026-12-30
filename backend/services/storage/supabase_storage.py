"""Supabase Storage adapter implementing BaseStorageEngine for Render Free deployments.

Persists uploaded datasets (`data.parquet`) and metadata (`meta.json`) in a private
Supabase Storage bucket over HTTPS via `httpx`, eliminating reliance on Render's
ephemeral local filesystem while preserving strict `<user_id>/<dataset_id>` isolation.

Supabase Free Plan limits enforced/respected:
- 1 GB total file storage, 50 MB max single file upload, no credit card required.
- Bounded in-memory LRU cache (`max_cache_items` AND `max_cache_bytes`, default 4 / 64 MB)
  keeps Render Free 512 MB RAM safe while transparently hydrating from Supabase Storage
  after 15-minute idle spin-downs and deploys.
- Network I/O is NEVER executed while holding `self._lock`, preventing cross-tenant
  serialization during storage roundtrips.
"""

from __future__ import annotations

from collections import OrderedDict
import io
import json
import logging
import re
import threading
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import quote
import uuid

import httpx
import pandas as pd
import pyarrow as pa

try:
    from dataset_manager import BaseStorageEngine, StorageSecurityError, _validate_safe_identifier
except ImportError:
    from backend.dataset_manager import BaseStorageEngine, StorageSecurityError, _validate_safe_identifier

logger = logging.getLogger(__name__)

# Supabase Free plan hard limit per single uploaded file (50 MB)
SUPABASE_FREE_MAX_OBJECT_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_CACHE_BYTES = 64 * 1024 * 1024  # 64 MB RAM ceiling for cached DataFrames
MAX_DELETED_TOMBSTONES = 1024

# Strict allowlist for Supabase object path segments (blocks %, ?, #, whitespace, slashes, traversal)
_SAFE_OBJECT_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class SupabaseStorageEngine(BaseStorageEngine):
    """Persistent dataset storage engine backed by a private Supabase Storage bucket."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        bucket: str = "datalens-datasets",
        *,
        timeout: float = 30.0,
        max_cache_items: int = 4,
        max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
        max_object_bytes: int = SUPABASE_FREE_MAX_OBJECT_BYTES,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        clean_url = (supabase_url or "").strip().rstrip("/")
        clean_key = (service_role_key or "").strip()
        clean_bucket = (bucket or "").strip().strip("/")

        if not clean_url or not clean_url.startswith(("https://", "http://")):
            raise ValueError("SupabaseStorageEngine requires a valid SUPABASE_URL.")
        if not clean_key:
            raise ValueError("SupabaseStorageEngine requires a non-empty SUPABASE_SERVICE_ROLE_KEY.")
        if not clean_bucket or ".." in clean_bucket or not _SAFE_OBJECT_SEGMENT_RE.match(clean_bucket):
            raise ValueError(f"Invalid SUPABASE_STORAGE_BUCKET '{bucket}'.")

        self.supabase_url = clean_url
        self._service_role_key = clean_key
        self.bucket = clean_bucket
        self.timeout = max(1.0, float(timeout))
        self.max_cache_items = max(0, int(max_cache_items))
        self.max_cache_bytes = max(0, int(max_cache_bytes))
        self.max_object_bytes = max(1024, int(max_object_bytes))

        self._lock = threading.RLock()
        self._df_cache: "OrderedDict[Tuple[str, str], Tuple[pd.DataFrame, int]]" = OrderedDict()
        self._df_cache_bytes: int = 0
        self._meta_cache: "OrderedDict[Tuple[str, str], Dict[str, Any]]" = OrderedDict()
        self._deleted_tombstones: "OrderedDict[Tuple[str, str], None]" = OrderedDict()
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=self.timeout)

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def _auth_headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._service_role_key}",
            "apikey": self._service_role_key,
        }
        if extra:
            headers.update(extra)
        return headers

    def _encoded_bucket(self) -> str:
        return quote(self.bucket, safe="")

    def _object_url(self, object_path: str) -> str:
        encoded_path = "/".join(quote(seg, safe="") for seg in object_path.split("/"))
        return f"{self.supabase_url}/storage/v1/object/{self._encoded_bucket()}/{encoded_path}"

    def _list_url(self) -> str:
        return f"{self.supabase_url}/storage/v1/object/list/{self._encoded_bucket()}"

    def _bulk_delete_url(self) -> str:
        return f"{self.supabase_url}/storage/v1/object/{self._encoded_bucket()}"

    @staticmethod
    def _validate_segment(value: str, field_name: str) -> str:
        cleaned = _validate_safe_identifier(value, field_name)
        if ".." in cleaned or not _SAFE_OBJECT_SEGMENT_RE.match(cleaned):
            raise ValueError(f"Unsafe storage path segment for {field_name}.")
        return cleaned

    @classmethod
    def _clean_pair(cls, dataset_id: str, user_id: Optional[str]) -> Optional[Tuple[str, str]]:
        if not user_id or not str(user_id).strip():
            return None
        try:
            clean_user = cls._validate_segment(str(user_id).strip(), "user_id")
            clean_ds = cls._validate_segment(str(dataset_id).strip(), "dataset_id")
        except ValueError:
            return None
        return clean_user, clean_ds

    @staticmethod
    def _parquet_key(clean_user: str, clean_ds: str) -> str:
        return f"{clean_user}/{clean_ds}/data.parquet"

    @staticmethod
    def _meta_key(clean_user: str, clean_ds: str) -> str:
        return f"{clean_user}/{clean_ds}/meta.json"

    @staticmethod
    def _serialize_parquet(df: pd.DataFrame, dataset_id: str) -> bytes:
        pq_buf = io.BytesIO()
        try:
            df.to_parquet(pq_buf, engine="pyarrow", index=False)
            return pq_buf.getvalue()
        except (pa.ArrowInvalid, getattr(pa, "ArrowTypeError", TypeError)) as exc:
            logger.warning(
                "Standard to_parquet failed for dataset '%s' (%s). Normalizing object columns to strings.",
                dataset_id,
                exc,
            )
            clean_df = df.copy()
            for col in clean_df.select_dtypes(include=["object"]).columns:
                clean_df[col] = clean_df[col].map(lambda x: str(x) if pd.notna(x) else None)
            fallback_buf = io.BytesIO()
            clean_df.to_parquet(fallback_buf, engine="pyarrow", index=False)
            return fallback_buf.getvalue()

    @staticmethod
    def _estimate_df_bytes(df: pd.DataFrame) -> int:
        try:
            return max(1, int(df.memory_usage(deep=True).sum()))
        except Exception:
            return max(1, int(df.size) * 8)

    def _mark_tombstone_locked(self, key: Tuple[str, str]) -> None:
        self._deleted_tombstones[key] = None
        self._deleted_tombstones.move_to_end(key)
        while len(self._deleted_tombstones) > MAX_DELETED_TOMBSTONES:
            self._deleted_tombstones.popitem(last=False)

    def _cache_put_locked(
        self,
        key: Tuple[str, str],
        df: Optional[pd.DataFrame],
        meta: Optional[Dict[str, Any]],
    ) -> None:
        if self.max_cache_items <= 0:
            return
        if df is not None and self.max_cache_bytes > 0:
            df_bytes = self._estimate_df_bytes(df)
            prev = self._df_cache.pop(key, None)
            if prev is not None:
                self._df_cache_bytes = max(0, self._df_cache_bytes - prev[1])
            if df_bytes <= self.max_cache_bytes:
                while (
                    self._df_cache
                    and (
                        len(self._df_cache) >= self.max_cache_items
                        or self._df_cache_bytes + df_bytes > self.max_cache_bytes
                    )
                ):
                    _, (_, evicted_bytes) = self._df_cache.popitem(last=False)
                    self._df_cache_bytes = max(0, self._df_cache_bytes - evicted_bytes)
                self._df_cache[key] = (df, df_bytes)
                self._df_cache_bytes += df_bytes
        if meta is not None:
            self._meta_cache[key] = dict(meta)
            self._meta_cache.move_to_end(key)
            while len(self._meta_cache) > max(self.max_cache_items * 4, 16):
                self._meta_cache.popitem(last=False)

    def _cache_evict_locked(self, key: Tuple[str, str]) -> None:
        prev = self._df_cache.pop(key, None)
        if prev is not None:
            self._df_cache_bytes = max(0, self._df_cache_bytes - prev[1])
        self._meta_cache.pop(key, None)

    def _upload_bytes(self, object_path: str, payload: bytes, content_type: str) -> None:
        if len(payload) > self.max_object_bytes:
            raise ValueError(
                f"Serialized object '{object_path}' ({len(payload)} bytes) exceeds Supabase Storage "
                f"single-file limit ({self.max_object_bytes} bytes)."
            )
        resp = self._client.post(
            self._object_url(object_path),
            content=payload,
            headers=self._auth_headers({
                "Content-Type": content_type,
                "x-upsert": "true",
            }),
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"Supabase Storage upload failed for '{object_path}' (HTTP {resp.status_code})."
            )

    def _download_bytes(self, object_path: str) -> Optional[bytes]:
        resp = self._client.get(
            self._object_url(object_path),
            headers=self._auth_headers(),
        )
        if resp.status_code in (400, 404):
            body_l = (resp.text or "").lower()
            if "bucket" in body_l and "not found" in body_l:
                raise RuntimeError(
                    f"Supabase Storage bucket '{self.bucket}' was not found (HTTP {resp.status_code})."
                )
            if resp.status_code == 404 or "not_found" in body_l or "not found" in body_l:
                return None
        if resp.status_code == 200:
            return resp.content
        raise RuntimeError(
            f"Supabase Storage download failed for '{object_path}' (HTTP {resp.status_code})."
        )

    def _delete_objects(self, prefixes: List[str]) -> bool:
        if not prefixes:
            return True
        try:
            resp = self._client.request(
                "DELETE",
                self._bulk_delete_url(),
                json={"prefixes": prefixes},
                headers=self._auth_headers({"Content-Type": "application/json"}),
            )
        except httpx.HTTPError as exc:
            logger.warning("Supabase Storage delete request failed: %s", exc)
            return False

        if resp.status_code in (200, 204):
            return True
        if resp.status_code == 404:
            body_l = (resp.text or "").lower()
            if "bucket" in body_l and "not found" in body_l:
                logger.error(
                    "Supabase Storage delete failed: bucket '%s' not found (HTTP 404).",
                    self.bucket,
                )
                return False
            return True
        logger.warning(
            "Supabase Storage delete returned HTTP %d for %d objects.",
            resp.status_code,
            len(prefixes),
        )
        return False

    def store(
        self,
        dataset_id: str,
        df: pd.DataFrame,
        metadata: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> None:
        effective_user = user_id or (metadata.get("user_id") if isinstance(metadata, dict) else None)
        pair = self._clean_pair(dataset_id, effective_user)
        if pair is None:
            raise ValueError("SupabaseStorageEngine.store requires valid user_id and dataset_id.")
        clean_user, clean_ds = pair

        meta_copy = dict(metadata)
        meta_copy["dataset_id"] = clean_ds
        meta_copy["user_id"] = clean_user
        meta_copy["storage_backend"] = "supabase"
        meta_copy["storage_path"] = f"supabase://{self.bucket}/{clean_user}/{clean_ds}"

        pq_bytes = self._serialize_parquet(df, clean_ds)
        meta_bytes = json.dumps(meta_copy, default=str).encode("utf-8")

        pq_key = self._parquet_key(clean_user, clean_ds)
        meta_key = self._meta_key(clean_user, clean_ds)

        # Check existence prior to overwrite so failed overwrite never deletes pre-existing parquet
        existed_before = self.exists(clean_ds, user_id=clean_user)

        self._upload_bytes(pq_key, pq_bytes, "application/octet-stream")
        try:
            self._upload_bytes(meta_key, meta_bytes, "application/json")
        except Exception:
            if not existed_before:
                # Compensate partial create so orphaned parquet never lingers without metadata
                try:
                    self._delete_objects([pq_key])
                except Exception:
                    logger.warning("Failed compensating Supabase parquet upload '%s'", pq_key)
            with self._lock:
                self._cache_evict_locked(pair)
            raise

        with self._lock:
            self._deleted_tombstones.pop(pair, None)
            self._cache_put_locked(pair, df, meta_copy)

    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        pair = self._clean_pair(dataset_id, user_id)
        if pair is None:
            return None
        clean_user, clean_ds = pair

        with self._lock:
            if pair in self._deleted_tombstones:
                return None
            cached = self._df_cache.get(pair)
            if cached is not None:
                self._df_cache.move_to_end(pair)
                return cached[0]

        raw = self._download_bytes(self._parquet_key(clean_user, clean_ds))
        if raw is None:
            return None
        df = pd.read_parquet(io.BytesIO(raw), engine="pyarrow")
        with self._lock:
            if pair in self._deleted_tombstones:
                return None
            self._cache_put_locked(pair, df, None)
        return df

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        pair = self._clean_pair(dataset_id, user_id)
        if pair is None:
            return None
        clean_user, clean_ds = pair

        with self._lock:
            if pair in self._deleted_tombstones:
                return None
            cached = self._meta_cache.get(pair)
            if cached is not None:
                self._meta_cache.move_to_end(pair)
                return dict(cached)

        raw = self._download_bytes(self._meta_key(clean_user, clean_ds))
        if raw is None:
            return None
        try:
            meta = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            logger.warning("Corrupt metadata JSON in Supabase Storage for '%s': %s", clean_ds, exc)
            return None

        if not isinstance(meta, dict) or str(meta.get("user_id") or "").strip() != clean_user:
            return None

        with self._lock:
            if pair in self._deleted_tombstones:
                return None
            self._cache_put_locked(pair, None, meta)
        return dict(meta)

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        pair = self._clean_pair(dataset_id, user_id)
        if pair is None:
            return False
        clean_user, clean_ds = pair

        existed = self.exists(clean_ds, user_id=clean_user)
        if not existed:
            return False

        ok = self._delete_objects([
            self._parquet_key(clean_user, clean_ds),
            self._meta_key(clean_user, clean_ds),
        ])
        if ok:
            with self._lock:
                self._mark_tombstone_locked(pair)
                self._cache_evict_locked(pair)
            return True
        # Leave remote state visible on failure so caller/reconciler retries cleanup
        return False

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        return self.get_metadata(dataset_id, user_id=user_id) is not None

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        if not user_id or not str(user_id).strip():
            return []
        try:
            clean_user = self._validate_segment(str(user_id).strip(), "user_id")
        except ValueError:
            return []

        ids: List[str] = []
        offset = 0
        page_size = 1000
        with self._lock:
            tombstones = set(self._deleted_tombstones.keys())

        while True:
            try:
                resp = self._client.post(
                    self._list_url(),
                    json={"prefix": f"{clean_user}/", "limit": page_size, "offset": offset},
                    headers=self._auth_headers({"Content-Type": "application/json"}),
                )
            except httpx.HTTPError as exc:
                logger.warning("Supabase Storage list failed for user '%s': %s", clean_user, exc)
                return ids

            if resp.status_code != 200:
                logger.warning("Supabase Storage list failed for user '%s' (HTTP %d).", clean_user, resp.status_code)
                return ids

            entries = resp.json()
            if not isinstance(entries, list) or not entries:
                break

            for item in entries:
                name = (item.get("name") or "").strip().strip("/") if isinstance(item, dict) else ""
                if not name or name.startswith("."):
                    continue
                try:
                    clean_ds = self._validate_segment(name, "dataset_id")
                except ValueError:
                    continue
                if (clean_user, clean_ds) not in tombstones:
                    ids.append(clean_ds)

            if len(entries) < page_size:
                break
            offset += page_size

        return ids

    def cleanup_dataset_files(
        self,
        dataset_id: Union[str, uuid.UUID],
        user_id: Optional[Union[str, uuid.UUID]] = None,
        expected_relative_path: Optional[str] = None,
    ) -> bool:
        pair = self._clean_pair(str(dataset_id), str(user_id) if user_id is not None else None)
        if pair is None:
            return False
        clean_user, clean_ds = pair

        actual_rel = f"{clean_user}/{clean_ds}"
        if expected_relative_path is not None:
            expected_norm = str(expected_relative_path).strip().strip("/").replace("\\", "/")
            if expected_norm != actual_rel:
                raise StorageSecurityError(
                    f"Refusing Supabase cleanup: expected_relative_path '{expected_relative_path}' "
                    f"does not match resolved path '{actual_rel}'."
                )

        ok = self._delete_objects([
            self._parquet_key(clean_user, clean_ds),
            self._meta_key(clean_user, clean_ds),
        ])
        if ok:
            with self._lock:
                self._mark_tombstone_locked(pair)
                self._cache_evict_locked(pair)
            return True
        return False

    def update_metadata_if_exists(
        self,
        dataset_id: str,
        updates: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> bool:
        pair = self._clean_pair(dataset_id, user_id)
        if pair is None:
            return False
        clean_user, clean_ds = pair

        with self._lock:
            if pair in self._deleted_tombstones:
                return False

        current = self.get_metadata(clean_ds, user_id=clean_user)
        if current is None:
            return False

        merged = dict(current)
        merged.update(updates)
        merged["dataset_id"] = clean_ds
        merged["user_id"] = clean_user
        meta_bytes = json.dumps(merged, default=str).encode("utf-8")

        self._upload_bytes(self._meta_key(clean_user, clean_ds), meta_bytes, "application/json")
        with self._lock:
            if pair in self._deleted_tombstones:
                return False
            self._cache_put_locked(pair, None, merged)
        return True

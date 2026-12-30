import abc
import asyncio
from datetime import datetime, timezone
import inspect
import json
import logging
import os
import shutil
import stat
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import pandas as pd
import pyarrow as pa

try:
    from services.ml.model_storage import StorageSecurityError
except ImportError:
    try:
        from backend.services.ml.model_storage import StorageSecurityError
    except ImportError:
        class StorageSecurityError(RuntimeError):  # type: ignore[no-redef]
            """Raised when a symlink, reparse point, or path traversal violation is detected."""


_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _is_symlink_or_reparse_point(st: os.stat_result) -> bool:
    """Detect POSIX/Windows symlinks as well as Windows NTFS junctions and mount points."""
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    if file_attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    reparse_tag = getattr(st, "st_reparse_tag", 0)
    if reparse_tag != 0:
        return True
    return False

logger = logging.getLogger(__name__)


def _validate_safe_identifier(val: str, field_name: str = "identifier") -> str:
    """Validate that an identifier string is safe against path traversal and special character injection."""
    if not val or not isinstance(val, str):
        raise ValueError(f"Invalid {field_name}: must be a non-empty string.")
    val_clean = val.strip()
    if not val_clean:
        raise ValueError(f"Invalid {field_name}: must be a non-empty string.")
    if ".." in val_clean or "/" in val_clean or "\\" in val_clean or "\x00" in val_clean:
        raise ValueError(f"Invalid {field_name} '{val_clean}': path traversal or control characters detected.")
    return val_clean


def _resolve_valid_owner(user_id: Optional[str]) -> Optional[str]:
    """Validate and normalize an owner user_id context.

    Returns the cleaned non-empty identifier if valid and safe,
    or None if missing, empty, non-string, or malformed (fail-closed).
    """
    if user_id is None or not isinstance(user_id, str):
        return None
    clean = user_id.strip()
    if not clean:
        return None
    try:
        return _validate_safe_identifier(clean, "user_id")
    except ValueError:
        return None


class BaseStorageEngine(abc.ABC):
    """Abstract base class for pluggable dataset storage engines.
    
    Implementations include:
    - InMemoryStorageEngine (ephemeral in-memory dictionary)
    - DiskStorageEngine (persistent Parquet + JSON filesystem storage)
    - DuckDBStorageEngine / RedisStorageEngine (distributed external stores)
    """

    @abc.abstractmethod
    def store(self, dataset_id: str, df: pd.DataFrame, metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        """Store dataset DataFrame and metadata under a unique dataset_id, optionally user-scoped."""
        pass

    @abc.abstractmethod
    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id. Fails closed (returns None) if user_id is missing or invalid."""
        pass

    @abc.abstractmethod
    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id. Fails closed (returns None) if user_id is missing or invalid."""
        pass

    @abc.abstractmethod
    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete stored dataset by dataset_id. Fails closed (returns False) if user_id is missing or invalid."""
        pass

    @abc.abstractmethod
    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage. Fails closed (returns False) if user_id is missing or invalid."""
        pass

    @abc.abstractmethod
    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs. Fails closed (returns empty list) if user_id is missing or invalid."""
        pass

    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only."""
        return []

    def cleanup_dataset_files(
        self,
        dataset_id: Union[str, uuid.UUID],
        user_id: Optional[Union[str, uuid.UUID]] = None,
        expected_relative_path: Optional[str] = None,
    ) -> bool:
        """Clean up dataset storage files for owned or legacy unowned datasets and verify absence."""
        return False

    def update_metadata_if_exists(
        self,
        dataset_id: str,
        updates: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> bool:
        """Atomically update metadata in-place if and only if dataset exists and is not deleted."""
        return False


class InMemoryStorageEngine(BaseStorageEngine):
    """Thread-safe in-memory storage engine with user ownership isolation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, pd.DataFrame] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._deleted_tombstones: set[Tuple[str, str]] = set()

    def store(self, dataset_id: str, df: pd.DataFrame, metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        effective_user_id = user_id or metadata.get("user_id")
        clean_user: Optional[str] = None
        if effective_user_id is not None:
            clean_user = _validate_safe_identifier(str(effective_user_id).strip(), "user_id")
            metadata["user_id"] = clean_user
        with self._lock:
            if clean_user is not None:
                self._deleted_tombstones.discard((clean_user, clean_ds))
            self._data[clean_ds] = df
            self._metadata[clean_ds] = metadata

    def update_metadata_if_exists(
        self,
        dataset_id: str,
        updates: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> bool:
        """Atomically update metadata in-place if dataset exists and has not been tombstoned."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        with self._lock:
            if (clean_user, clean_ds) in self._deleted_tombstones:
                return False
            meta = self._metadata.get(clean_ds)
            if not meta or clean_ds not in self._data:
                return False
            meta_owner = meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return False
            merged = dict(meta)
            merged.update(updates)
            merged["user_id"] = clean_user
            merged["dataset_id"] = clean_ds
            self._metadata[clean_ds] = merged
            return True

    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id.

        Enforces tenant isolation:
        - Missing, empty, or malformed user_id fails closed (returns None).
        - Owned datasets are strictly accessible only by their verified owner user_id.
        - Authenticated tenants cannot access unowned resources (quarantined).
        """
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        with self._lock:
            meta = self._metadata.get(clean_ds)
            if not meta:
                return None
            meta_owner = meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return None
            return self._data.get(clean_ds)

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id. Fails closed for unauthorized or missing owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        with self._lock:
            meta = self._metadata.get(clean_ds)
            if not meta:
                return None
            meta_owner = meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return None
            return dict(meta)

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete stored dataset by dataset_id. Fails closed for unauthorized or missing owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        with self._lock:
            self._deleted_tombstones.add((clean_user, clean_ds))
            meta = self._metadata.get(clean_ds)
            if not meta:
                return False
            meta_owner = meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return False
            self._metadata.pop(clean_ds, None)
            self._data.pop(clean_ds, None)
            return True

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage. Fails closed for unauthorized or missing owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        with self._lock:
            meta = self._metadata.get(clean_ds)
            if not meta:
                return False
            meta_owner = meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return False
            return clean_ds in self._data

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs for user_id. Fails closed (returns []) when user_id is missing or invalid."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return []
        with self._lock:
            return [
                ds_id for ds_id, meta in self._metadata.items()
                if meta.get("user_id") is not None and str(meta.get("user_id")) == clean_user
            ]

    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only.

        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        with self._lock:
            return [
                ds_id for ds_id, meta in self._metadata.items()
                if meta.get("user_id") is None
            ]

    def count_total_datasets_internal(self) -> int:
        """Internal telemetry method returning total count of loaded datasets without exposing IDs or data."""
        with self._lock:
            return len(self._data)

    def get_unowned_quarantined_dataset_internal(self, dataset_id: str) -> Optional[pd.DataFrame]:
        """Privileged internal maintenance method to retrieve unowned legacy resources only.

        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        with self._lock:
            meta = self._metadata.get(clean_ds)
            if not meta or meta.get("user_id") is not None:
                return None
            return self._data.get(clean_ds)

    def _internal_purge_all(self) -> None:
        """Privileged internal test fixture reset method."""
        with self._lock:
            self._data.clear()
            self._metadata.clear()
            self._deleted_tombstones.clear()

    def cleanup_dataset_files(
        self,
        dataset_id: Union[str, uuid.UUID],
        user_id: Optional[Union[str, uuid.UUID]] = None,
        expected_relative_path: Optional[str] = None,
    ) -> bool:
        clean_ds = _validate_safe_identifier(str(dataset_id), "dataset_id")
        clean_user = (
            _validate_safe_identifier(str(user_id), "user_id")
            if user_id is not None
            else None
        )
        canonical_rel = f"{clean_user}/{clean_ds}" if clean_user is not None else clean_ds
        if expected_relative_path is not None and expected_relative_path != canonical_rel:
            raise StorageSecurityError(
                f"Tombstone dataset_storage_path '{expected_relative_path}' does not match '{canonical_rel}'."
            )
        with self._lock:
            if clean_user is not None:
                self._deleted_tombstones.add((clean_user, clean_ds))
            meta = self._metadata.get(clean_ds)
            if meta is not None:
                meta_owner = meta.get("user_id")
                if clean_user is None and meta_owner is not None:
                    raise StorageSecurityError(
                        f"Refusing unowned cleanup for owned dataset '{clean_ds}'."
                    )
                if clean_user is not None and (meta_owner is None or str(meta_owner) != clean_user):
                    raise StorageSecurityError(
                        f"Ownership mismatch during cleanup for dataset '{clean_ds}'."
                    )
                self._metadata.pop(clean_ds, None)
                self._data.pop(clean_ds, None)
            return clean_ds not in self._data and clean_ds not in self._metadata


class DiskStorageEngine(BaseStorageEngine):
    """Persistent filesystem storage engine for DataFrames and metadata.

    Persists datasets as Parquet files and JSON metadata to a configured directory.
    Enables cross-process persistence and surviving process restarts.
    """

    def __init__(self, storage_dir: Union[str, Path] = "./dataset_storage") -> None:
        raw_path = Path(storage_dir)
        if raw_path.exists() or self._lstat_exists(raw_path):
            st_raw = os.lstat(raw_path)
            if _is_symlink_or_reparse_point(st_raw):
                raise StorageSecurityError(
                    f"Dataset storage root '{raw_path}' cannot be a symlink or reparse point."
                )
        self.storage_dir = raw_path.resolve()
        try:
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            st_root = os.lstat(self.storage_dir)
            if _is_symlink_or_reparse_point(st_root) or not stat.S_ISDIR(st_root.st_mode):
                raise StorageSecurityError(
                    f"Dataset storage root '{self.storage_dir}' is not a valid real directory."
                )
            self._root_dev = st_root.st_dev
            self._root_ino = st_root.st_ino
            # Probe write permissions to fail fast if persistent storage is misconfigured/read-only
            # Unique per call: workers sharing a volume must not touch or unlink each other's probe.
            # Not `tempfile`: on Windows it retries endlessly when the directory denies writes.
            probe_file = self.storage_dir / f".write_probe_{uuid.uuid4().hex}"
            try:
                probe_file.touch(exist_ok=False)
            finally:
                probe_file.unlink(missing_ok=True)
        except StorageSecurityError:
            raise
        except Exception as exc:
            raise RuntimeError(
                f"DiskStorageEngine failed to initialize writable directory at '{self.storage_dir}': {exc}"
            ) from exc
        self._lock = threading.Lock()
        self._deleted_tombstones: set[Tuple[str, str]] = set()

    @staticmethod
    def _lstat_exists(path: Path) -> bool:
        try:
            os.lstat(path)
            return True
        except FileNotFoundError:
            return False

    def _verify_storage_root(self) -> None:
        try:
            st = os.lstat(self.storage_dir)
        except FileNotFoundError as exc:
            raise StorageSecurityError(
                f"Dataset storage root '{self.storage_dir}' no longer exists."
            ) from exc
        if _is_symlink_or_reparse_point(st) or not stat.S_ISDIR(st.st_mode):
            raise StorageSecurityError(
                f"Dataset storage root '{self.storage_dir}' was replaced by a symlink or non-directory."
            )
        if (st.st_dev, st.st_ino) != (self._root_dev, self._root_ino):
            raise StorageSecurityError(
                f"Dataset storage root '{self.storage_dir}' identity changed after initialization."
            )

    def _verify_containment(self, target_path: Path) -> Path:
        try:
            resolved_target = target_path.resolve()
            common = os.path.commonpath([str(resolved_target), str(self.storage_dir)])
        except (ValueError, OSError) as exc:
            raise StorageSecurityError(
                f"Path containment check failed for '{target_path}': {exc}"
            ) from exc
        if os.path.normcase(common) != os.path.normcase(str(self.storage_dir)):
            raise StorageSecurityError(
                f"Path '{target_path}' escapes dataset storage root '{self.storage_dir}'."
            )
        return resolved_target

    def _verify_no_symlink_or_reparse(
        self, path: Path, *, allow_dir: bool = False
    ) -> Optional[os.stat_result]:
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return None
        if _is_symlink_or_reparse_point(st):
            raise StorageSecurityError(
                f"Symlink or Windows junction/reparse point rejected at '{path.name}'."
            )
        if allow_dir:
            if not stat.S_ISDIR(st.st_mode):
                raise StorageSecurityError(
                    f"Expected directory at '{path.name}', found non-directory."
                )
        else:
            if not stat.S_ISREG(st.st_mode):
                raise StorageSecurityError(
                    f"Expected regular file at '{path.name}', found non-regular entry."
                )
        self._verify_containment(path)
        return st

    def _unlink_verified_regular_file(self, path: Path) -> bool:
        st = self._verify_no_symlink_or_reparse(path, allow_dir=False)
        if st is None:
            return False
        try:
            os.unlink(str(path))
        except OSError as exc:
            raise RuntimeError(
                f"Failed to unlink dataset file '{path.name}': {exc}"
            ) from exc
        if self._lstat_exists(path):
            raise RuntimeError(
                f"Deletion verification failed: '{path.name}' still detected via lstat."
            )
        return True

    def _df_path(self, dataset_id: str, user_id: Optional[str] = None, *, create_dir: bool = True) -> Path:
        self._verify_storage_root()
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        if user_id is not None:
            clean_user = _validate_safe_identifier(str(user_id), "user_id")
            user_dir = self.storage_dir / clean_user
            if create_dir:
                user_dir.mkdir(parents=True, exist_ok=True)
            if self._lstat_exists(user_dir):
                self._verify_no_symlink_or_reparse(user_dir, allow_dir=True)
            return user_dir / f"{clean_ds}.parquet"
        return self.storage_dir / f"{clean_ds}.parquet"

    def _meta_path(self, dataset_id: str, user_id: Optional[str] = None, *, create_dir: bool = True) -> Path:
        self._verify_storage_root()
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        if user_id is not None:
            clean_user = _validate_safe_identifier(str(user_id), "user_id")
            user_dir = self.storage_dir / clean_user
            if create_dir:
                user_dir.mkdir(parents=True, exist_ok=True)
            if self._lstat_exists(user_dir):
                self._verify_no_symlink_or_reparse(user_dir, allow_dir=True)
            return user_dir / f"{clean_ds}.meta.json"
        return self.storage_dir / f"{clean_ds}.meta.json"

    def store(self, dataset_id: str, df: pd.DataFrame, metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        effective_user_id = user_id or metadata.get("user_id")
        clean_user_norm: Optional[str] = None
        if effective_user_id is not None:
            clean_user_norm = _validate_safe_identifier(str(effective_user_id).strip(), "user_id")
            metadata["user_id"] = clean_user_norm
        clean_ds_norm = _validate_safe_identifier(dataset_id, "dataset_id")
        with self._lock:
            if clean_user_norm is not None:
                self._deleted_tombstones.discard((clean_user_norm, clean_ds_norm))
            df_path = self._df_path(dataset_id, user_id=effective_user_id)
            meta_path = self._meta_path(dataset_id, user_id=effective_user_id)
            base_dir = df_path.parent
            base_dir.mkdir(parents=True, exist_ok=True)

            # Write to temporary files with non-.parquet extensions to prevent glob collisions
            tmp_suffix = f".tmp_{uuid.uuid4().hex}"
            tmp_df_path = base_dir / f"{dataset_id}.parquet{tmp_suffix}"
            tmp_meta_path = base_dir / f"{dataset_id}.meta.json{tmp_suffix}"

            bak_suffix = f".bak_{uuid.uuid4().hex}"
            bak_df_path = base_dir / f"{dataset_id}.parquet{bak_suffix}"
            bak_meta_path = base_dir / f"{dataset_id}.meta.json{bak_suffix}"

            df_backed_up = False
            meta_backed_up = False
            df_committed = False
            meta_committed = False

            try:
                # 1. Write payload to temporary files
                try:
                    df.to_parquet(tmp_df_path, index=False)
                except (pa.ArrowInvalid, getattr(pa, "ArrowTypeError", TypeError)) as e:
                    # Fallback for mixed-type object columns (e.g. numeric and string in Excel uploads)
                    # where PyArrow cannot infer a homogeneous physical type for an 'object' column.
                    logger.warning(
                        "Standard to_parquet failed for dataset '%s' (%s). Normalizing object columns to strings.",
                        dataset_id,
                        e,
                    )
                    if tmp_df_path.is_file():
                        tmp_df_path.unlink()
                    clean_df = df.copy()
                    for col in clean_df.select_dtypes(include=["object"]).columns:
                        clean_df[col] = clean_df[col].map(lambda x: str(x) if pd.notna(x) else None)
                    clean_df.to_parquet(tmp_df_path, index=False)

                with open(tmp_meta_path, "w", encoding="utf-8") as f:
                    json.dump(metadata, f, indent=2)

                # 2. Back up existing dataset files if present before modifying destinations
                if df_path.is_file():
                    os.replace(df_path, bak_df_path)
                    df_backed_up = True
                if meta_path.is_file():
                    os.replace(meta_path, bak_meta_path)
                    meta_backed_up = True

                # 3. Two-phase replacement with full rollback protection
                os.replace(tmp_df_path, df_path)
                df_committed = True

                os.replace(tmp_meta_path, meta_path)
                meta_committed = True

                # 4. Clean up backups on complete commit success
                if df_backed_up and bak_df_path.is_file():
                    bak_df_path.unlink()
                if meta_backed_up and bak_meta_path.is_file():
                    bak_meta_path.unlink()

            except Exception:
                # Rollback destination files to previous valid state if any replacement occurred.
                if meta_committed:
                    if meta_backed_up:
                        try:
                            os.replace(bak_meta_path, meta_path)
                        except Exception as e:
                            logger.critical(
                                "CRITICAL RECOVERY FAILURE: Failed to restore metadata backup '%s' -> '%s': %s. "
                                "Surviving backup preserved on disk.",
                                bak_meta_path,
                                meta_path,
                                e,
                            )
                    elif meta_path.is_file():
                        try:
                            meta_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                elif meta_backed_up:
                    try:
                        os.replace(bak_meta_path, meta_path)
                    except Exception as e:
                        logger.critical(
                            "CRITICAL RECOVERY FAILURE: Failed to restore metadata backup '%s' -> '%s': %s. "
                            "Surviving backup preserved on disk.",
                            bak_meta_path,
                            meta_path,
                            e,
                        )

                if df_committed:
                    if df_backed_up:
                        try:
                            os.replace(bak_df_path, df_path)
                        except Exception as e:
                            logger.critical(
                                "CRITICAL RECOVERY FAILURE: Failed to restore Parquet backup '%s' -> '%s': %s. "
                                "Surviving backup preserved on disk.",
                                bak_df_path,
                                df_path,
                                e,
                            )
                    elif df_path.is_file():
                        try:
                            df_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                elif df_backed_up:
                    try:
                        os.replace(bak_df_path, df_path)
                    except Exception as e:
                        logger.critical(
                            "CRITICAL RECOVERY FAILURE: Failed to restore Parquet backup '%s' -> '%s': %s. "
                            "Surviving backup preserved on disk.",
                            bak_df_path,
                            df_path,
                            e,
                        )

                # Clean up ONLY temporary staging files; NEVER delete unrestored backups on failure
                for p in (tmp_df_path, tmp_meta_path):
                    if p.is_file():
                        try:
                            p.unlink()
                        except OSError:
                            pass
                raise

    def update_metadata_if_exists(
        self,
        dataset_id: str,
        updates: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> bool:
        """Atomically update only `.meta.json` under `_lock` if and only if both `.parquet` and `.meta.json` exist.

        Never creates directories, never recreates missing `.parquet` or `.meta.json` files,
        and never rewrites deleted/tombstoned datasets.
        """
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False

        with self._lock:
            if (clean_user, clean_ds) in self._deleted_tombstones:
                return False
            self._verify_storage_root()

            user_dir = self.storage_dir / clean_user
            df_p: Optional[Path] = None
            meta_p: Optional[Path] = None

            if self._lstat_exists(user_dir):
                self._verify_no_symlink_or_reparse(user_dir, allow_dir=True)
                cand_df = user_dir / f"{clean_ds}.parquet"
                cand_meta = user_dir / f"{clean_ds}.meta.json"
                if self._lstat_exists(cand_df) and self._lstat_exists(cand_meta):
                    self._verify_no_symlink_or_reparse(cand_df, allow_dir=False)
                    self._verify_no_symlink_or_reparse(cand_meta, allow_dir=False)
                    df_p = cand_df
                    meta_p = cand_meta

            if meta_p is None:
                # Legacy root fallback ONLY when both files exist and metadata declares matching owner
                root_df = self.storage_dir / f"{clean_ds}.parquet"
                root_meta = self.storage_dir / f"{clean_ds}.meta.json"
                if self._lstat_exists(root_df) and self._lstat_exists(root_meta):
                    self._verify_no_symlink_or_reparse(root_df, allow_dir=False)
                    self._verify_no_symlink_or_reparse(root_meta, allow_dir=False)
                    df_p = root_df
                    meta_p = root_meta

            if meta_p is None or df_p is None:
                return False

            try:
                with open(meta_p, "r", encoding="utf-8") as f:
                    current_meta = json.load(f)
            except Exception as exc:
                logger.warning("Failed reading metadata JSON during atomic update for '%s': %s", clean_ds, exc)
                return False

            if not isinstance(current_meta, dict):
                return False
            meta_owner = current_meta.get("user_id")
            if meta_owner is None or str(meta_owner) != clean_user:
                return False

            merged_meta = dict(current_meta)
            merged_meta.update(updates)
            merged_meta["user_id"] = clean_user
            merged_meta["dataset_id"] = clean_ds

            tmp_meta_path = meta_p.parent / f"{clean_ds}.meta.json.tmp_{uuid.uuid4().hex}"
            try:
                with open(tmp_meta_path, "w", encoding="utf-8") as f:
                    json.dump(merged_meta, f, indent=2)
                os.replace(tmp_meta_path, meta_p)
            finally:
                if self._lstat_exists(tmp_meta_path):
                    try:
                        tmp_meta_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            return True

    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id.

        Enforces strict fail-closed tenant isolation:
        - Missing, empty, or malformed user_id fails closed (returns None).
        - Owned datasets are strictly accessible only by their verified owner.
        - Unowned root-level legacy datasets are quarantined and inaccessible via get().
        """
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        with self._lock:
            p = self._df_path(clean_ds, user_id=clean_user)
            meta_p = self._meta_path(clean_ds, user_id=clean_user)
            if p.is_file() and meta_p.is_file():
                try:
                    with open(meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    meta_owner = meta.get("user_id")
                    if meta_owner is not None and str(meta_owner) == clean_user:
                        return pd.read_parquet(p)
                    return None
                except Exception as e:
                    logger.error("Failed to read dataset '%s' from disk: %s", clean_ds, e)
                    return None
            elif p.is_file():
                # Support atomic rollback edge-case within the verified tenant's own directory
                user_dir = self.storage_dir / clean_user
                for bak in user_dir.glob(f"{clean_ds}.meta.json.bak_*"):
                    try:
                        with open(bak, "r", encoding="utf-8") as f:
                            bak_owner = json.load(f).get("user_id")
                            if bak_owner is not None and str(bak_owner) != clean_user:
                                return None
                    except Exception:
                        pass
                try:
                    return pd.read_parquet(p)
                except Exception as e:
                    logger.error("Failed to read tenant dataset '%s' parquet from disk: %s", clean_ds, e)
                    return None

            # Check root directory only for legacy datasets explicitly owned by clean_user
            root_meta_p = self._meta_path(clean_ds, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        root_df_p = self._df_path(clean_ds, user_id=None)
                        if root_df_p.is_file():
                            return pd.read_parquet(root_df_p)
                except Exception:
                    pass
            return None

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id. Fails closed for unauthorized, missing, or invalid owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        with self._lock:
            meta_p = self._meta_path(clean_ds, user_id=clean_user)
            if meta_p.is_file():
                try:
                    with open(meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    meta_owner = meta.get("user_id")
                    if meta_owner is not None and str(meta_owner) == clean_user:
                        return meta
                except Exception as e:
                    logger.error("Failed to read metadata for '%s' from disk: %s", clean_ds, e)
                    return None
            root_meta_p = self._meta_path(clean_ds, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        return meta
                except Exception:
                    pass
            return None

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete stored dataset by dataset_id. Fails closed for unauthorized, missing, or invalid owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        with self._lock:
            self._deleted_tombstones.add((clean_user, clean_ds))
            self._verify_storage_root()
            existed = False
            user_dir = self.storage_dir / clean_user
            if self._lstat_exists(user_dir):
                self._verify_no_symlink_or_reparse(user_dir, allow_dir=True)
                df_p = user_dir / f"{clean_ds}.parquet"
                meta_p = user_dir / f"{clean_ds}.meta.json"
                # Pre-verify both target files before unlinking either
                self._verify_no_symlink_or_reparse(df_p, allow_dir=False)
                self._verify_no_symlink_or_reparse(meta_p, allow_dir=False)
                if self._unlink_verified_regular_file(df_p):
                    existed = True
                if self._unlink_verified_regular_file(meta_p):
                    existed = True

            # Also check root if explicitly owned by clean_user
            root_meta_p = self.storage_dir / f"{clean_ds}.meta.json"
            if self._lstat_exists(root_meta_p):
                self._verify_no_symlink_or_reparse(root_meta_p, allow_dir=False)
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        root_df_p = self.storage_dir / f"{clean_ds}.parquet"
                        if self._lstat_exists(root_df_p):
                            self._verify_no_symlink_or_reparse(root_df_p, allow_dir=False)
                        self._unlink_verified_regular_file(root_meta_p)
                        self._unlink_verified_regular_file(root_df_p)
                        existed = True
                except StorageSecurityError:
                    raise
                except Exception:
                    pass
            return existed

    def cleanup_dataset_files(
        self,
        dataset_id: Union[str, uuid.UUID],
        user_id: Optional[Union[str, uuid.UUID]] = None,
        expected_relative_path: Optional[str] = None,
    ) -> bool:
        """Harden dataset Parquet and metadata cleanup for tombstone reconciliation.

        Supports both owned datasets (<user_id>/<dataset_id>) and legacy Phase 01
        unowned datasets (<dataset_id> in root when user_id is None):
        - Rejects symlinks, broken symlinks, and Windows junctions/reparse points
          with StorageSecurityError.
        - Rejects mismatched expected_relative_path or path traversal attempts.
        - Prevents unowned legacy cleanup from deleting root files owned by a tenant.
        - Verifies post-deletion absence of .parquet and .meta.json via os.lstat
          before returning True (idempotent when already absent).
        """
        if dataset_id is None or (isinstance(dataset_id, str) and not dataset_id.strip()):
            raise ValueError("dataset_id is required for cleanup_dataset_files.")
        clean_ds = _validate_safe_identifier(str(dataset_id), "dataset_id")
        clean_user: Optional[str] = None
        if user_id is not None:
            clean_user = _validate_safe_identifier(str(user_id), "user_id")

        canonical_rel = f"{clean_user}/{clean_ds}" if clean_user is not None else clean_ds
        if expected_relative_path is not None:
            if (
                not isinstance(expected_relative_path, str)
                or expected_relative_path != canonical_rel
            ):
                raise StorageSecurityError(
                    f"Tombstone dataset_storage_path '{expected_relative_path}' does not match "
                    f"canonical dataset storage path '{canonical_rel}'."
                )

        with self._lock:
            if clean_user is not None:
                self._deleted_tombstones.add((clean_user, clean_ds))
            self._verify_storage_root()

            if clean_user is not None:
                user_dir = self.storage_dir / clean_user
                if self._lstat_exists(user_dir):
                    self._verify_no_symlink_or_reparse(user_dir, allow_dir=True)
                    df_p = user_dir / f"{clean_ds}.parquet"
                    meta_p = user_dir / f"{clean_ds}.meta.json"
                    staging_siblings = [
                        p
                        for pattern in (
                            f"{clean_ds}.parquet.tmp_*",
                            f"{clean_ds}.parquet.bak_*",
                            f"{clean_ds}.meta.json.tmp_*",
                            f"{clean_ds}.meta.json.bak_*",
                        )
                        for p in user_dir.glob(pattern)
                    ]
                    # Pass 1: Verify all target files via lstat before unlinking
                    for target in (df_p, meta_p, *staging_siblings):
                        if self._lstat_exists(target):
                            self._verify_no_symlink_or_reparse(target, allow_dir=False)

                    # Pass 2: Unlink verified regular files
                    for target in (df_p, meta_p, *staging_siblings):
                        self._unlink_verified_regular_file(target)

                    if self._lstat_exists(df_p) or self._lstat_exists(meta_p):
                        raise RuntimeError(
                            f"Dataset file cleanup verification failed for '{canonical_rel}'."
                        )

                # Also clean up legacy root-level copy if explicitly owned by clean_user
                root_meta_p = self.storage_dir / f"{clean_ds}.meta.json"
                if self._lstat_exists(root_meta_p):
                    self._verify_no_symlink_or_reparse(root_meta_p, allow_dir=False)
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        root_df_p = self.storage_dir / f"{clean_ds}.parquet"
                        if self._lstat_exists(root_df_p):
                            self._verify_no_symlink_or_reparse(root_df_p, allow_dir=False)
                        self._unlink_verified_regular_file(root_df_p)
                        self._unlink_verified_regular_file(root_meta_p)

                return True

            # Unowned legacy Phase 01 dataset cleanup (user_id is None)
            root_df_p = self.storage_dir / f"{clean_ds}.parquet"
            root_meta_p = self.storage_dir / f"{clean_ds}.meta.json"
            root_siblings = [
                p
                for pattern in (
                    f"{clean_ds}.parquet.tmp_*",
                    f"{clean_ds}.parquet.bak_*",
                    f"{clean_ds}.meta.json.tmp_*",
                    f"{clean_ds}.meta.json.bak_*",
                )
                for p in self.storage_dir.glob(pattern)
            ]

            for target in (root_df_p, root_meta_p, *root_siblings):
                if self._lstat_exists(target):
                    self._verify_no_symlink_or_reparse(target, allow_dir=False)

            if self._lstat_exists(root_meta_p):
                with open(root_meta_p, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                if meta.get("user_id") is not None:
                    raise StorageSecurityError(
                        f"Refusing unowned legacy dataset cleanup on '{clean_ds}': "
                        f"metadata declares owner user_id='{meta.get('user_id')}'."
                    )

            for target in (root_df_p, root_meta_p, *root_siblings):
                self._unlink_verified_regular_file(target)

            if self._lstat_exists(root_df_p) or self._lstat_exists(root_meta_p):
                raise RuntimeError(
                    f"Legacy dataset file cleanup verification failed for '{clean_ds}'."
                )
            return True

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage. Fails closed for unauthorized, missing, or invalid owner context."""
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        with self._lock:
            p = self._df_path(clean_ds, user_id=clean_user)
            meta_p = self._meta_path(clean_ds, user_id=clean_user)
            if p.is_file() and meta_p.is_file():
                try:
                    with open(meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    meta_owner = meta.get("user_id")
                    return meta_owner is not None and str(meta_owner) == clean_user
                except Exception:
                    return False
            elif p.is_file():
                user_dir = self.storage_dir / clean_user
                for bak in user_dir.glob(f"{clean_ds}.meta.json.bak_*"):
                    try:
                        with open(bak, "r", encoding="utf-8") as f:
                            bak_owner = json.load(f).get("user_id")
                            if bak_owner is not None and str(bak_owner) != clean_user:
                                return False
                    except Exception:
                        pass
                return True
            root_meta_p = self._meta_path(clean_ds, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        return self._df_path(clean_ds, user_id=None).is_file()
                except Exception:
                    pass
            return False

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs for user_id. Fails closed (returns []) when user_id is missing or invalid."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return []
        with self._lock:
            active_ids = []
            user_dir = self.storage_dir / clean_user
            if user_dir.is_dir():
                for p in user_dir.glob("*.parquet"):
                    if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                        continue
                    ds_id = p.stem
                    meta_p = user_dir / f"{ds_id}.meta.json"
                    if meta_p.is_file():
                        try:
                            with open(meta_p, "r", encoding="utf-8") as f:
                                meta = json.load(f)
                            if meta.get("user_id") is not None and str(meta.get("user_id")) == clean_user:
                                active_ids.append(ds_id)
                        except Exception:
                            pass
            # Also include any matching owned dataset in root
            for p in self.storage_dir.glob("*.parquet"):
                if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                    continue
                ds_id = p.stem
                meta_p = self.storage_dir / f"{ds_id}.meta.json"
                if meta_p.is_file():
                    try:
                        with open(meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        if meta.get("user_id") is not None and str(meta.get("user_id")) == clean_user:
                            if ds_id not in active_ids:
                                active_ids.append(ds_id)
                    except Exception:
                        pass
            return active_ids

    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only.

        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        with self._lock:
            unowned_ids = []
            for p in self.storage_dir.glob("*.parquet"):
                if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                    continue
                ds_id = p.stem
                meta_p = self.storage_dir / f"{ds_id}.meta.json"
                if meta_p.is_file():
                    try:
                        with open(meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        if meta.get("user_id") is None:
                            unowned_ids.append(ds_id)
                    except Exception:
                        pass
            return unowned_ids

    def count_total_datasets_internal(self) -> int:
        """Internal telemetry method returning total count of loaded datasets without exposing IDs or data."""
        with self._lock:
            count = 0
            for p in self.storage_dir.glob("*.parquet"):
                if not p.name.startswith(".") and ".tmp_" not in p.name and ".bak_" not in p.name:
                    count += 1
            for d in self.storage_dir.iterdir():
                if d.is_dir() and not d.name.startswith("."):
                    for p in d.glob("*.parquet"):
                        if not p.name.startswith(".") and ".tmp_" not in p.name and ".bak_" not in p.name:
                            count += 1
            return count

    def get_unowned_quarantined_dataset_internal(self, dataset_id: str) -> Optional[pd.DataFrame]:
        """Privileged internal maintenance method to retrieve unowned legacy resources only.

        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        try:
            clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
        except ValueError:
            return None
        with self._lock:
            root_meta_p = self.storage_dir / f"{clean_ds}.meta.json"
            root_df_p = self.storage_dir / f"{clean_ds}.parquet"
            if root_meta_p.is_file() and root_df_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    if meta.get("user_id") is None:
                        return pd.read_parquet(root_df_p)
                except Exception:
                    return None
            return None

    def _is_safe_ephemeral_test_dir(self) -> bool:
        """Verify that storage_dir is an ephemeral temporary directory and NOT persistent storage."""
        try:
            import sys as _sys
            resolved = self.storage_dir.resolve()
            candidate_settings = []
            for mod_name in ("config", "backend.config"):
                mod = _sys.modules.get(mod_name)
                if mod is not None and getattr(mod, "settings", None) is not None:
                    candidate_settings.append(getattr(mod, "settings"))
            if not candidate_settings:
                try:
                    from config import settings as _s
                    candidate_settings.append(_s)
                except ImportError:
                    try:
                        from backend.config import settings as _s
                        candidate_settings.append(_s)
                    except ImportError:
                        pass
            for _settings in candidate_settings:
                if _settings and getattr(_settings, "dataset_storage_dir", None):
                    persistent_dir = Path(_settings.dataset_storage_dir).resolve()
                    if resolved == persistent_dir or persistent_dir in resolved.parents:
                        return False
            default_data_dir = Path("./data/datasets").resolve()
            if resolved == default_data_dir or default_data_dir in resolved.parents:
                return False
            tmp_root = Path(tempfile.gettempdir()).resolve()
            return resolved == tmp_root or tmp_root in resolved.parents
        except Exception:
            return False

    def _internal_purge_all(self) -> None:
        """Privileged internal test fixture reset method. Refuses to purge persistent storage directories."""
        if not self._is_safe_ephemeral_test_dir():
            logger.warning(
                "Refusing to purge DiskStorageEngine at '%s': directory is not an ephemeral temp directory.",
                self.storage_dir,
            )
            return
        with self._lock:
            self._deleted_tombstones.clear()
            for p in self.storage_dir.glob("*.parquet"):
                p.unlink(missing_ok=True)
            for p in self.storage_dir.glob("*.meta.json"):
                p.unlink(missing_ok=True)
            for d in self.storage_dir.iterdir():
                if d.is_dir() and not d.name.startswith("."):
                    shutil.rmtree(d, ignore_errors=True)


class DatasetManager:
    """Central Dataset Manager handling UUID assignment, internal storage, and retrieval.
    
    Supports pluggable storage engines for in-memory, disk Parquet, DuckDB, and Redis.
    """

    def __init__(self, engine: Optional[BaseStorageEngine] = None, vector_store: Optional[Any] = None) -> None:
        self._engine: BaseStorageEngine = engine or InMemoryStorageEngine()
        self._vector_store = vector_store

    def set_engine(self, engine: BaseStorageEngine) -> None:
        """Switch storage engine (e.g. DiskStorageEngine, RedisStorageEngine)."""
        logger.info("Switching DatasetManager storage engine to %s", engine.__class__.__name__)
        self._engine = engine

    def register_dataset(
        self,
        df: pd.DataFrame,
        filename: str,
        dataset_id: Optional[str] = None,
        extra_meta: Optional[Dict[str, Any]] = None,
        user_id: Optional[str] = None,
    ) -> str:
        """Assign a unique UUID to dataset, store internally, and return dataset_id.

        Args:
            df: The full pandas DataFrame to store.
            filename: Original upload filename.
            dataset_id: Optional pre-generated UUID.
            extra_meta: Additional key/value pairs to merge into the stored metadata dict.
            user_id: Optional owner user_id string for tenant isolation.

        Returns:
            The dataset_id string under which the dataset is stored.
        """
        if dataset_id is None:
            dataset_id = str(uuid.uuid4())
        else:
            _validate_safe_identifier(dataset_id, "dataset_id")

        effective_user_id = user_id
        if effective_user_id is None and extra_meta and "user_id" in extra_meta:
            effective_user_id = extra_meta["user_id"]
        if effective_user_id is not None:
            effective_user_id = _validate_safe_identifier(str(effective_user_id).strip(), "user_id")

        metadata: Dict[str, Any] = {
            "dataset_id": dataset_id,
            "filename": filename,
            "rows": df.shape[0],
            "cols": df.shape[1],
            "columns": [str(c) for c in df.columns],
            "indexing_status": "PENDING",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if effective_user_id is not None:
            metadata["user_id"] = str(effective_user_id)
        if extra_meta:
            metadata.update(extra_meta)

        self._engine.store(dataset_id, df, metadata, user_id=effective_user_id)
        try:
            from api_helpers import invalidate_dataset_context
            invalidate_dataset_context(dataset_id, user_id=effective_user_id)
        except Exception:
            pass
        try:
            vs = self._vector_store
            if vs is None:
                try:
                    from backend.services.data.vector_store import get_vector_store
                except ImportError:
                    from services.data.vector_store import get_vector_store
                vs = get_vector_store()
            if vs is not None and effective_user_id is not None:
                vec_cleared = vs.delete_dataset(dataset_id, user_id=effective_user_id)
                if vec_cleared is False:
                    logger.warning(
                        "Vector store returned False when clearing prior vectors during registration for dataset '%s'.",
                        dataset_id,
                    )
        except Exception as e:
            logger.warning("Failed to clean up prior vectors on dataset registration for '%s': %s", dataset_id, e)
        logger.info(
            "Registered dataset '%s' with UUID '%s' (Owner: %s, Shape: %s, Status: PENDING)",
            filename,
            dataset_id,
            effective_user_id,
            df.shape,
        )
        return dataset_id

    def update_metadata_if_exists(
        self,
        dataset_id: str,
        updates: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> bool:
        """Atomically update dataset metadata in-place iff dataset still exists and matches owner."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        return bool(self._engine.update_metadata_if_exists(dataset_id, updates, user_id=clean_user))

    def update_indexing_status(self, dataset_id: str, status: str, user_id: Optional[str] = None) -> bool:
        """Update the indexing status of a dataset (PENDING, PROCESSING, READY, FAILED). Fails closed if user_id is missing/invalid."""
        updated = self.update_metadata_if_exists(dataset_id, {"indexing_status": status}, user_id=user_id)
        if updated:
            logger.info("Dataset '%s' indexing status updated to %s (user: %s)", dataset_id, status, str(user_id).strip())
        else:
            logger.info("Skipped indexing status update (%s) for absent/deleted dataset '%s'", status, dataset_id)
        return updated

    def update_rag_metadata(self, dataset_id: str, rag_metadata: Dict[str, Any], user_id: Optional[str] = None) -> bool:
        """Update RAG specific metadata for a dataset. Fails closed if user_id is missing/invalid."""
        updated = self.update_metadata_if_exists(dataset_id, rag_metadata, user_id=user_id)
        if updated:
            logger.info("Dataset '%s' RAG metadata updated: %s (user: %s)", dataset_id, list(rag_metadata.keys()), str(user_id).strip())
        else:
            logger.info("Skipped RAG metadata update for absent/deleted dataset '%s'", dataset_id)
        return updated

    def get_dataset(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve dataset DataFrame by dataset_id, scoped to user_id. Fails closed for unauthorized or missing owner access."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        return self._engine.get(dataset_id_or_filename, user_id=clean_user)

    def get_metadata(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve dataset metadata by dataset_id, scoped to user_id. Fails closed for unauthorized or missing owner access."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return None
        return self._engine.get_metadata(dataset_id_or_filename, user_id=clean_user)

    def delete_dataset_with_report(self, dataset_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        """Remove dataset by dataset_id and report cache/vector cleanup outcomes."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return {
                "deleted": False,
                "cache_cleared": False,
                "vectors_cleared": False,
                "vector_error": None,
            }
        res = self._engine.delete(dataset_id, user_id=clean_user)
        if not res:
            return {
                "deleted": False,
                "cache_cleared": False,
                "vectors_cleared": False,
                "vector_error": None,
            }

        cache_cleared = True
        try:
            from api_helpers import invalidate_dataset_context
            invalidate_dataset_context(dataset_id, user_id=clean_user)
        except Exception as e:
            cache_cleared = False
            logger.warning("Failed to invalidate dataset context for '%s': %s", dataset_id, e)

        vectors_cleared = True
        vector_error: Optional[str] = None
        try:
            vs = self._vector_store
            if vs is None:
                try:
                    from backend.services.data.vector_store import get_vector_store
                except ImportError:
                    from services.data.vector_store import get_vector_store
                vs = get_vector_store()
            if vs is not None:
                vec_res = vs.delete_dataset(dataset_id, user_id=clean_user)
                if vec_res is False:
                    vectors_cleared = False
                    vector_error = "vector_store_returned_false"
                    logger.warning(
                        "Partial cleanup failure: dataset '%s' deleted from primary storage, but vector store delete_dataset returned False.",
                        dataset_id,
                    )
        except Exception as e:
            vectors_cleared = False
            vector_error = str(e)
            logger.error(
                "Partial cleanup failure: dataset '%s' deleted from primary storage, but vector cleanup encountered an error: %s",
                dataset_id,
                e,
            )

        return {
            "deleted": True,
            "cache_cleared": cache_cleared,
            "vectors_cleared": vectors_cleared,
            "vector_error": vector_error,
        }

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Remove dataset by dataset_id, scoped to user_id. Fails closed for unauthorized or missing owner access."""
        report = self.delete_dataset_with_report(dataset_id, user_id=user_id)
        self._last_delete_report = (str(user_id) if user_id is not None else "", str(dataset_id), report)
        return bool(report["deleted"])

    def pop_last_delete_report(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Consume the structured cleanup report recorded by the latest delete_dataset() call."""
        last = getattr(self, "_last_delete_report", None)
        if not last:
            return None
        uid_key = str(user_id) if user_id is not None else ""
        if last[0] == uid_key and last[1] == str(dataset_id):
            self._last_delete_report = None
            return last[2]
        return None

    def exists(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset exists by dataset_id, scoped to user_id. Fails closed for unauthorized or missing owner access."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return False
        return self._engine.exists(dataset_id_or_filename, user_id=clean_user)

    def list_datasets(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs, scoped to user_id. Fails closed (returns empty list) if user_id is missing or invalid."""
        clean_user = _resolve_valid_owner(user_id)
        if clean_user is None:
            return []
        return self._engine.list_ids(user_id=clean_user)

    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only."""
        if hasattr(self._engine, "list_unowned_quarantined_datasets_internal"):
            return self._engine.list_unowned_quarantined_datasets_internal()
        return []

    def count_total_datasets_internal(self) -> int:
        """Internal telemetry method returning total count of loaded datasets without exposing IDs or data."""
        if hasattr(self._engine, "count_total_datasets_internal"):
            return self._engine.count_total_datasets_internal()
        return 0

    def get_unowned_quarantined_dataset_internal(self, dataset_id: str) -> Optional[pd.DataFrame]:
        """Privileged internal maintenance method to retrieve unowned legacy resources only."""
        if hasattr(self._engine, "get_unowned_quarantined_dataset_internal"):
            return self._engine.get_unowned_quarantined_dataset_internal(dataset_id)
        return None

    def cleanup_dataset_files(
        self,
        dataset_id: Union[str, uuid.UUID],
        user_id: Optional[Union[str, uuid.UUID]] = None,
        expected_relative_path: Optional[str] = None,
    ) -> bool:
        """Delegate verified dataset file cleanup to the active storage engine."""
        return self._engine.cleanup_dataset_files(
            dataset_id=dataset_id,
            user_id=user_id,
            expected_relative_path=expected_relative_path,
        )

    def _internal_purge_all_for_testing(self) -> None:
        """Privileged internal test fixture reset method."""
        if hasattr(self._engine, "_internal_purge_all"):
            self._engine._internal_purge_all()
        if self._vector_store and hasattr(self._vector_store, "reset_for_testing"):
            try:
                self._vector_store.reset_for_testing()
            except Exception:
                pass


def _resolve_session_bind(session: Any) -> Any:
    """Resolve SQLAlchemy engine/bind from an AsyncSession cleanly."""
    bind = getattr(session, "bind", None)
    sync_sess = getattr(session, "sync_session", None)
    if bind is None and sync_sess is not None:
        bind = getattr(sync_sess, "bind", None)
    if bind is None:
        try:
            bind = sync_sess.get_bind() if sync_sess is not None else session.get_bind()
        except Exception:
            bind = None
    return bind


def _is_postgresql_session(session: Any) -> bool:
    """Return True if the session is bound to PostgreSQL."""
    bind = _resolve_session_bind(session)
    return getattr(getattr(bind, "dialect", None), "name", None) == "postgresql"


def _make_bound_session_factory(session: Any) -> Optional[Any]:
    """Create an async_sessionmaker bound to the same engine as `session`."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    if not isinstance(session, AsyncSession):
        return None
    bind = _resolve_session_bind(session)
    if bind is None:
        return None
    return async_sessionmaker(bind=bind, class_=AsyncSession, expire_on_commit=False)


async def check_dataset_live_in_db(
    *,
    session_factory: Optional[Any],
    dataset_id: str,
    user_id: Optional[str],
    dataset_manager: Optional[DatasetManager] = None,
) -> bool:
    """Return True iff the dataset is live, owned by user_id, and has no tombstone."""
    clean_user = _resolve_valid_owner(user_id)
    if clean_user is None:
        return False

    if session_factory is None:
        return bool(dataset_manager.exists(dataset_id, user_id=clean_user)) if dataset_manager is not None else True

    try:
        ds_uuid = uuid.UUID(str(dataset_id).strip())
        user_uuid = uuid.UUID(clean_user)
    except ValueError:
        return False

    try:
        from sqlalchemy import select
        try:
            from db.models.core import Dataset
            from db.models.ml_model import DatasetStorageTombstone
        except ImportError:
            from backend.db.models.core import Dataset
            from backend.db.models.ml_model import DatasetStorageTombstone

        async with session_factory() as db:
            ds_exists = (
                await db.execute(
                    select(Dataset.id).where(Dataset.id == ds_uuid, Dataset.user_id == user_uuid)
                )
            ).scalar_one_or_none()
            if ds_exists is None:
                return False
            tomb_exists = (
                await db.execute(
                    select(DatasetStorageTombstone.dataset_id).where(
                        DatasetStorageTombstone.dataset_id == ds_uuid
                    )
                )
            ).scalar_one_or_none()
            return tomb_exists is None
    except Exception as exc:
        logger.warning("Failed checking dataset liveness for '%s': %s", dataset_id, exc)
        return False


async def apply_guarded_dataset_update(
    *,
    session_factory: Optional[Any],
    dataset_id: str,
    user_id: Optional[str],
    dataset_manager: DatasetManager,
    metadata_updates: Optional[Dict[str, Any]] = None,
    db_indexing_status: Optional[str] = None,
    db_summary_updates: Optional[Dict[str, Any]] = None,
    pre_write_hook: Optional[Callable[[], Any]] = None,
) -> bool:
    """Synchronized DB + metadata persistence under Lock 2001 SHARED (DEF-OR-02 / DEF-OR-03).

    Acquires Level 2 LockNamespace.DATASET (2001) SHARED on PostgreSQL, verifies Dataset
    existence/ownership and absence of DatasetStorageTombstone inside the locked
    transaction, updates PostgreSQL fields (`indexing_status`, `summary_metadata`), and
    performs atomic `.meta.json` update inside DiskStorageEngine._lock without ever
    recreating deleted files.
    """
    clean_user = _resolve_valid_owner(user_id)
    if clean_user is None:
        return False

    if session_factory is None:
        if pre_write_hook is not None:
            res = pre_write_hook()
            if inspect.isawaitable(res):
                await res
        if metadata_updates is not None:
            return dataset_manager.update_metadata_if_exists(dataset_id, metadata_updates, user_id=clean_user)
        return dataset_manager.exists(dataset_id, user_id=clean_user)

    try:
        ds_uuid = uuid.UUID(str(dataset_id).strip())
        user_uuid = uuid.UUID(clean_user)
    except ValueError:
        return False

    from sqlalchemy import select, text
    try:
        from db.locks import LockHelper
        from db.models.core import Dataset
        from db.models.ml_model import DatasetStorageTombstone
    except ImportError:
        from backend.db.locks import LockHelper
        from backend.db.models.core import Dataset
        from backend.db.models.ml_model import DatasetStorageTombstone

    clean_ds_str = str(ds_uuid).lower()
    clean_user_str = str(user_uuid).lower()

    async with session_factory() as db:
        try:
            if _is_postgresql_session(db):
                await db.execute(text("SET LOCAL lock_timeout = '5000ms'"))
                await db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
                await LockHelper.acquire_shared_xact_lock(
                    db, LockHelper.make_dataset_identity(ds_uuid)
                )

            if pre_write_hook is not None:
                hook_res = pre_write_hook()
                if inspect.isawaitable(hook_res):
                    await hook_res

            rec = (
                await db.execute(
                    select(Dataset).where(Dataset.id == ds_uuid, Dataset.user_id == user_uuid)
                )
            ).scalar_one_or_none()
            tombstone = (
                await db.execute(
                    select(DatasetStorageTombstone.dataset_id).where(
                        DatasetStorageTombstone.dataset_id == ds_uuid
                    )
                )
            ).scalar_one_or_none()

            if rec is None or tombstone is not None:
                await db.rollback()
                logger.info(
                    "Aborted guarded update for deleted/tombstoned dataset '%s' (user: %s).",
                    clean_ds_str,
                    clean_user_str,
                )
                return False

            if db_indexing_status is not None:
                rec.indexing_status = db_indexing_status

            if db_summary_updates:
                merged_summary = dict(getattr(rec, "summary_metadata", None) or {})
                merged_summary.update(db_summary_updates)
                rec.summary_metadata = merged_summary

            if metadata_updates is not None:
                await asyncio.to_thread(
                    dataset_manager.update_metadata_if_exists,
                    clean_ds_str,
                    metadata_updates,
                    user_id=clean_user_str,
                )

            await db.commit()
            return True
        except Exception:
            await db.rollback()
            raise


def create_default_dataset_manager() -> DatasetManager:
    try:
        from backend.config import settings
    except ImportError:
        try:
            from config import settings
        except ImportError:
            settings = None

    storage_kind = getattr(settings, "storage_engine", "memory") if settings else "memory"
    if settings and storage_kind == "supabase":
        try:
            from services.storage.supabase_storage import SupabaseStorageEngine
        except ImportError:
            from backend.services.storage.supabase_storage import SupabaseStorageEngine

        engine = SupabaseStorageEngine(
            supabase_url=settings.supabase_url,
            service_role_key=settings.supabase_service_role_key,
            bucket=settings.supabase_storage_bucket,
            timeout=settings.supabase_storage_timeout_seconds,
            max_cache_items=settings.supabase_storage_cache_items,
        )
        logger.info(
            "Initializing DatasetManager with SupabaseStorageEngine (bucket='%s', cache_items=%d)",
            settings.supabase_storage_bucket,
            settings.supabase_storage_cache_items,
        )
    elif settings and storage_kind in ("disk", "filesystem"):
        engine = DiskStorageEngine(storage_dir=settings.dataset_storage_dir)
        logger.info("Initializing DatasetManager with DiskStorageEngine at '%s'", settings.dataset_storage_dir)
    else:
        if settings and getattr(settings, "is_production", False):
            logger.warning(
                "PRODUCTION WARNING: DatasetManager running with InMemoryStorageEngine (STORAGE_ENGINE='%s'). "
                "Dataset state will NOT persist across process restarts or multi-instance deployments. "
                "Configure STORAGE_ENGINE=supabase (or disk with persistent volume) for production.",
                storage_kind,
            )
        engine = InMemoryStorageEngine()
    return DatasetManager(engine=engine)


# ---------------------------------------------------------------------------
# Default singleton instance (used by serverless api/ and default app state)
# ---------------------------------------------------------------------------
dataset_manager = create_default_dataset_manager()

import sys
# Alias module in sys.modules to prevent duplicate instances when imported as both 'dataset_manager' and 'backend.dataset_manager'
if __name__ in sys.modules:
    sys.modules["backend.dataset_manager"] = sys.modules[__name__]
    sys.modules["dataset_manager"] = sys.modules[__name__]




"""Secure, database-independent filesystem storage engine for DataLens ML model artifacts (Phase 08 / Mission 02 Step 1).

Responsibilities:
1. Strict canonical UUID identifier validation and namespace isolation:
   <storage_root>/<user_id>/<dataset_id>/<model_id>.joblib
2. Descriptor-relative, no-follow filesystem operations on POSIX (dir_fd + O_NOFOLLOW + O_DIRECTORY)
   and defense-in-depth lstat/reparse-point/fstat FileIndex verification on Windows.
3. Atomic no-overwrite artifact publication via os.link() hard-link publication from an
   exclusively created same-filesystem temporary file (.tmp_<model_id>_<hex>.tmp).
4. Mandatory SHA-256 checksum computation on save and mandatory pre-deserialization
   checksum verification before calling joblib.load().
5. Strict DataLens scikit-learn Pipeline structural and fitted-state validation on both
   save and load.
6. Symlink-safe, lstat-verified individual model artifact deletion.

Trust Boundary & Coordination Contract (Mission 02 Architecture):
- ModelStorageEngine provides filesystem namespace isolation and integrity verification ONLY.
- It is intentionally independent of SQLAlchemy and PostgreSQL and CANNOT independently
  prove tenant ownership of a dataset or model.
- Callers (e.g. ModelRegistry / API route coordinators in subsequent Mission 02 steps) MUST:
  a) Authenticate the user and verify dataset/model ownership in PostgreSQL before calling
     any storage method.
  b) Acquire the approved hierarchical PostgreSQL advisory locks via LockHelper
     (Level 1 Dataset Lock -> Level 2 Model Save Lock) before invoking save_model() or
     delete_model().
  c) Persist the returned ModelArtifactMetadata (specifically sha256_checksum and
     relative_path) in PostgreSQL and pass the authoritative expected_checksum into
     load_model().
"""

from __future__ import annotations

import copy
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import hmac
import io
import logging
import os
from pathlib import Path
import re
import stat
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union
import uuid

try:
    import fcntl as _fcntl
except ImportError:
    _fcntl = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from sklearn.pipeline import Pipeline

# Heavy ML packages (`joblib`, `scikit-learn`, `scipy`) are loaded lazily on first
# save/load/validation call to keep FastAPI startup RSS well within Render Free's 512 MB limit.
_SKLEARN_DEPS_CACHE: Optional[Tuple[Any, ...]] = None
_JOBLIB_MODULE: Any = None


def _get_joblib() -> Any:
    global _JOBLIB_MODULE
    if _JOBLIB_MODULE is None:
        import joblib as _joblib
        _JOBLIB_MODULE = _joblib
    return _JOBLIB_MODULE


def _get_sklearn_deps() -> Tuple[Any, ...]:
    global _SKLEARN_DEPS_CACHE
    if _SKLEARN_DEPS_CACHE is None:
        from sklearn.base import BaseEstimator
        from sklearn.compose import ColumnTransformer
        from sklearn.ensemble import (
            HistGradientBoostingClassifier,
            HistGradientBoostingRegressor,
            RandomForestClassifier,
            RandomForestRegressor,
        )
        from sklearn.exceptions import NotFittedError
        from sklearn.linear_model import LogisticRegression, Ridge
        from sklearn.pipeline import Pipeline
        from sklearn.utils.validation import check_is_fitted

        allowed = (
            Ridge,
            RandomForestRegressor,
            HistGradientBoostingRegressor,
            LogisticRegression,
            RandomForestClassifier,
            HistGradientBoostingClassifier,
        )
        _SKLEARN_DEPS_CACHE = (
            BaseEstimator,
            ColumnTransformer,
            NotFittedError,
            Pipeline,
            check_is_fitted,
            allowed,
        )
    return _SKLEARN_DEPS_CACHE


def __getattr__(name: str) -> Any:
    if name == "ALLOWED_DATALENS_ESTIMATORS":
        return _get_sklearn_deps()[5]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

try:
    from config import settings
    from services.ml.schemas import ModelArtifactMetadata
except ImportError:
    from backend.config import settings
    from backend.services.ml.schemas import ModelArtifactMetadata

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants & Platform Capability Detection
# ---------------------------------------------------------------------------

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_CANONICAL_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_HASH_CHUNK_SIZE = 65536  # 64 KiB streaming chunks
_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

# Allowed canonical estimator classes are resolved lazily via `_get_sklearn_deps()` / `__getattr__`
# so importing ModelStorageEngine at FastAPI startup does not eagerly import scikit-learn.

# Detect whether full POSIX dir_fd descriptor-relative operations are supported
SUPPORTS_POSIX_DIR_FD: bool = (
    os.name == "posix"
    and hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
    and (os.open in getattr(os, "supports_dir_fd", set()))
    and (os.stat in getattr(os, "supports_dir_fd", set()))
    and (os.unlink in getattr(os, "supports_dir_fd", set()))
    and (os.link in getattr(os, "supports_dir_fd", set()))
    and (os.mkdir in getattr(os, "supports_dir_fd", set()))
)

_ORIG_OS_UNLINK = os.unlink
_ORIG_OS_RENAME = os.rename
_ORIG_OS_LINK = os.link
_ORIG_OS_OPEN = os.open
_ORIG_OS_FSTAT = os.fstat

# Windows NT Handle-Bound Deletion and Read Primitives (CreateFileW / ReadFile / SetFileInformationByHandle)
_WIN32_GENERIC_READ = 0x80000000
_WIN32_DELETE = 0x00010000
_WIN32_FILE_SHARE_ALL = 0x00000001 | 0x00000002 | 0x00000004
_WIN32_FILE_SHARE_READ_DELETE = 0x00000001 | 0x00000004
_WIN32_OPEN_EXISTING = 3
_WIN32_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN32_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN32_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_WIN32_FILE_DISPOSITION_INFO_CLASS = 4
_WIN32_FILE_DISPOSITION_INFO_EX_CLASS = 21
_WIN32_FILE_DISPOSITION_DELETE_POSIX = 0x00000001 | 0x00000002
_WIN32_INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
_WIN32_ERROR_MISSING_CODES = frozenset({2, 3})
_WIN32_ERROR_CREATEFILE_RETRY_CODES = frozenset({5, 32})
_WIN32_ERROR_SECURITY_CODES = frozenset({267, 1314, 1920, 1921, 4392, 4393})
_WIN32_ERROR_HANDLE_ACCESS_CODES = frozenset({5})
_WIN32_ERROR_LOCK_VIOLATION = 33
_WIN32_ERROR_HANDLE_EOF = 38
_WIN32_ERROR_BROKEN_PIPE = 109
_WIN32_FILETIME_UNIX_EPOCH_TICKS = 116_444_736_000_000_000
_WIN32_TICKS_PER_SECOND = 10_000_000
_WIN32_READ_RETRY_ATTEMPTS = 10
_WIN32_READ_RETRY_SLEEP_SECONDS = 0.01


class _WIN32_BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


class _WIN32_FILE_DISPOSITION_INFO_EX(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD)]


class _WIN32_FILE_DISPOSITION_INFO(ctypes.Structure):
    _fields_ = [("DeleteFile", wintypes.BOOL)]


_WIN32_KERNEL32 = (
    ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
)


def _configure_win32_kernel32(kernel32: Any) -> None:
    """Explicitly declare pointer-width-safe Win32 argtypes and restypes for handle-bound deletion."""
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE

    kernel32.GetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_WIN32_BY_HANDLE_FILE_INFORMATION),
    ]
    kernel32.GetFileInformationByHandle.restype = wintypes.BOOL

    kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPVOID,
    ]
    kernel32.ReadFile.restype = wintypes.BOOL

    kernel32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        wintypes.INT,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    kernel32.SetFileInformationByHandle.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL


def _is_invalid_win32_handle(handle: Any) -> bool:
    """Return True if a Win32 HANDLE represents NULL or INVALID_HANDLE_VALUE."""
    if handle is None:
        return True
    raw = getattr(handle, "value", handle)
    return raw in (None, 0, -1, _WIN32_INVALID_HANDLE_VALUE)


def _format_win32_error(err: int) -> str:
    """Format a Win32 numeric error code without failing on synthetic test codes."""
    try:
        msg = ctypes.FormatError(int(err)).strip()
    except OSError:
        msg = ""
    return msg or "Windows API failure"


def _win32_filetime_to_posix_seconds(
    ft: wintypes.FILETIME, *, fallback_mtime: float
) -> float:
    """Convert a Win32 FILETIME structure to UTC POSIX seconds with 0-sentinel fallback."""
    high = int(ft.dwHighDateTime) & 0xFFFFFFFF
    low = int(ft.dwLowDateTime) & 0xFFFFFFFF
    if high == 0 and low == 0:
        return float(fallback_mtime)
    filetime_ticks = (high << 32) | low
    unix_timestamp = (
        filetime_ticks - _WIN32_FILETIME_UNIX_EPOCH_TICKS
    ) / _WIN32_TICKS_PER_SECOND
    return float(unix_timestamp)


def _strip_win32_dos_extended_prefix(path_str: str) -> str:
    """Strip Windows extended-length prefix (`\\\\?\\`) strictly for DOS drive-letter paths."""
    if os.name != "nt" or not isinstance(path_str, str):
        return path_str
    if not path_str.startswith("\\\\?\\"):
        return path_str
    rest = path_str[4:]
    if len(rest) < 2:
        return path_str
    drive_char = rest[0]
    if not (drive_char.isascii() and drive_char.isalpha()) or rest[1] != ":":
        return path_str
    if len(rest) > 2 and rest[2] not in ("\\", "/"):
        return path_str
    return rest


if _WIN32_KERNEL32 is not None:
    _configure_win32_kernel32(_WIN32_KERNEL32)


# ---------------------------------------------------------------------------
# Custom Exception Hierarchy
# ---------------------------------------------------------------------------


class ModelStorageError(Exception):
    """Base exception for all ModelStorageEngine errors."""


class InvalidArtifactIdentifierError(ModelStorageError, ValueError):
    """Raised when user_id, dataset_id, or model_id is not a valid canonical UUID."""


class StorageSecurityError(ModelStorageError):
    """Raised when a path traversal, symlink, reparse point, or TOCTOU violation is detected."""


class ArtifactAlreadyExistsError(ModelStorageError, FileExistsError):
    """Raised when attempting to publish a model artifact whose model_id already exists."""


class ArtifactNotFoundError(ModelStorageError, FileNotFoundError):
    """Raised when a requested model artifact does not exist in managed storage."""


class ArtifactIntegrityError(ModelStorageError):
    """Raised when an artifact fails SHA-256 verification, is missing a checksum, or is corrupted."""


class IncompatibleArtifactError(ModelStorageError):
    """Raised when a model object does not conform to DataLens fitted Pipeline requirements."""


# ---------------------------------------------------------------------------
# Internal Validation & Low-Level Security Helpers
# ---------------------------------------------------------------------------


def _validate_canonical_uuid(value: Union[str, uuid.UUID], field_name: str) -> str:
    """Validate and normalize an identifier to a strict lowercase 36-char UUID string.

    Rejects None, non-strings/non-UUIDs, path separators, traversal sequences,
    control characters, or strings that do not round-trip to canonical UUID format.
    """
    if value is None or isinstance(value, bool):
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: must be a valid UUID string or UUID object."
        )

    if isinstance(value, uuid.UUID):
        return str(value).lower()

    if not isinstance(value, str):
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: expected str or UUID, got {type(value).__name__}."
        )

    if (
        ".." in value
        or "/" in value
        or "\\" in value
        or "\x00" in value
        or ":" in value
        or any(ord(ch) < 32 or ch.isspace() for ch in value)
    ):
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: path traversal, whitespace, or control characters rejected."
        )

    lowered = value.lower()
    if not _CANONICAL_UUID_RE.match(lowered):
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: must be a canonical 36-character UUID string."
        )

    try:
        parsed = uuid.UUID(lowered)
    except (ValueError, AttributeError, TypeError) as exc:
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: malformed UUID ({exc})."
        ) from exc

    if str(parsed) != lowered:
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: non-canonical UUID representation rejected."
        )

    return lowered


def _validate_sha256_hex(checksum: Optional[str]) -> str:
    """Validate and normalize a required 64-character hexadecimal SHA-256 digest."""
    if checksum is None or not isinstance(checksum, str):
        raise ArtifactIntegrityError(
            "A trusted 64-character SHA-256 expected_checksum is required before loading an artifact."
        )
    cleaned = checksum.strip().lower()
    if not _SHA256_HEX_RE.match(cleaned):
        raise ArtifactIntegrityError(
            "Invalid expected_checksum format: must be a 64-character hexadecimal SHA-256 digest."
        )
    return cleaned


def _is_symlink_or_reparse_point(st: os.stat_result) -> bool:
    """Detect POSIX symlinks as well as Windows NTFS reparse points / directory junctions."""
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    if file_attrs and (file_attrs & _FILE_ATTRIBUTE_REPARSE_POINT):
        return True
    return False


def _validate_datalens_pipeline(model_object: Any) -> "Pipeline":
    """Verify that model_object is a genuine fitted DataLens scikit-learn Pipeline.

    DataLens PredictiveEngine constructs pipelines with:
      steps=[("preprocessor", ColumnTransformer(...)), ("estimator", <AllowedEstimator>)]
    A mere callable .predict() attribute on an arbitrary object is rejected.
    """
    if model_object is None or isinstance(model_object, type):
        raise IncompatibleArtifactError(
            "Model artifact must be a fitted scikit-learn Pipeline instance, not None or a class."
        )

    (
        BaseEstimator,
        ColumnTransformer,
        NotFittedError,
        Pipeline,
        check_is_fitted,
        allowed_estimators,
    ) = _get_sklearn_deps()

    if not isinstance(model_object, Pipeline):
        raise IncompatibleArtifactError(
            f"Unsupported model type '{type(model_object).__name__}': expected sklearn.pipeline.Pipeline."
        )

    named_steps = getattr(model_object, "named_steps", None)
    if not isinstance(named_steps, dict):
        raise IncompatibleArtifactError("Pipeline is missing valid 'named_steps' mapping.")

    if "preprocessor" not in named_steps or "estimator" not in named_steps:
        raise IncompatibleArtifactError(
            "Pipeline must contain DataLens 'preprocessor' and 'estimator' named steps."
        )

    preprocessor = named_steps["preprocessor"]
    estimator = named_steps["estimator"]

    if not isinstance(preprocessor, ColumnTransformer):
        raise IncompatibleArtifactError(
            f"Pipeline 'preprocessor' step must be a ColumnTransformer, got '{type(preprocessor).__name__}'."
        )

    if not isinstance(estimator, BaseEstimator) or not isinstance(
        estimator, allowed_estimators
    ):
        raise IncompatibleArtifactError(
            f"Pipeline 'estimator' step '{type(estimator).__name__}' is not a supported DataLens baseline estimator."
        )

    if not callable(getattr(model_object, "predict", None)):
        raise IncompatibleArtifactError("Pipeline does not expose a callable 'predict' method.")

    try:
        check_is_fitted(model_object)
        check_is_fitted(preprocessor)
        check_is_fitted(estimator)
    except (NotFittedError, AttributeError, TypeError, ValueError) as exc:
        raise IncompatibleArtifactError(
            f"Pipeline or its constituent steps are not fitted: {exc}"
        ) from exc

    return model_object


# ---------------------------------------------------------------------------
# ModelStorageEngine Implementation
# ---------------------------------------------------------------------------


class ModelStorageEngine:
    """Secure filesystem storage layer for trained DataLens ML model artifacts.

    Provides atomic no-overwrite publication, SHA-256 integrity calculation and
    verification, symlink/junction-safe path handling, and verified deletion
    under the managed hierarchy:
        <storage_root>/<user_id>/<dataset_id>/<model_id>.joblib
    """

    def __init__(
        self,
        storage_root: Optional[Union[str, Path]] = None,
        *,
        _force_windows_path_mode: bool = False,
    ) -> None:
        raw_root = storage_root if storage_root is not None else settings.model_storage_dir
        if not raw_root or not isinstance(raw_root, (str, Path)):
            raise ModelStorageError("Invalid storage_root configuration.")

        raw_path = Path(raw_root)
        # If raw_path already exists on disk, inspect via lstat BEFORE resolving
        if self._lstat_exists(raw_path):
            initial_st = os.lstat(raw_path)
            if _is_symlink_or_reparse_point(initial_st):
                raise StorageSecurityError(
                    f"Storage root '{raw_path}' must not be a symbolic link or reparse point."
                )
            if not stat.S_ISDIR(initial_st.st_mode):
                raise StorageSecurityError(
                    f"Storage root '{raw_path}' exists but is not a directory."
                )

        try:
            raw_path.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise ModelStorageError(
                f"Failed to initialize model storage root at '{raw_path}': {exc}"
            ) from exc

        resolved_root = raw_path.resolve()
        root_st = os.lstat(resolved_root)
        if _is_symlink_or_reparse_point(root_st) or not stat.S_ISDIR(root_st.st_mode):
            raise StorageSecurityError(
                f"Resolved storage root '{resolved_root}' is not a valid real directory."
            )

        self._storage_root: Path = resolved_root
        self._root_dev: int = root_st.st_dev
        self._root_ino: int = root_st.st_ino
        self._use_posix_dir_fd: bool = SUPPORTS_POSIX_DIR_FD and not _force_windows_path_mode
        self._locks_guard = threading.Lock()
        self._dataset_locks: Dict[Tuple[str, str], threading.RLock] = {}
        self._artifact_locks: Dict[Tuple[str, str, str], threading.RLock] = {}

    def _get_dataset_lock(
        self, user_uuid: str, dataset_uuid: str
    ) -> threading.RLock:
        key = (user_uuid, dataset_uuid)
        with self._locks_guard:
            lock = self._dataset_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self._dataset_locks[key] = lock
            return lock

    def _get_artifact_lock(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> threading.RLock:
        key = (user_uuid, dataset_uuid, final_filename)
        with self._locks_guard:
            lock = self._artifact_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self._artifact_locks[key] = lock
            return lock

    @property
    def storage_root(self) -> Path:
        """Return the canonical resolved Path of the managed storage root."""
        return self._storage_root

    # -----------------------------------------------------------------------
    # Public Interface
    # -----------------------------------------------------------------------

    def save_model(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        model_object: Any,
    ) -> ModelArtifactMetadata:
        """Atomically serialize and publish a fitted DataLens Pipeline without overwriting.

        Stamps a unique per-publication artifact generation UUID on a shallow copy of
        the validated pipeline prior to serialization so that every published artifact
        generation produces a cryptographically distinct SHA-256 digest (preventing
        ABA / stale deletion races even when re-registering an identical Pipeline).

        Raises:
            InvalidArtifactIdentifierError: If any identifier is not a canonical UUID.
            IncompatibleArtifactError: If model_object is not a fitted DataLens Pipeline.
            ArtifactAlreadyExistsError: If <model_id>.joblib already exists.
            StorageSecurityError: If a symlink, reparse point, or traversal is detected.
            ModelStorageError: On serialization or filesystem I/O failure.
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        validated_pipeline = _validate_datalens_pipeline(model_object)

        # Stamp a unique per-publication generation nonce on a shallow copy so the
        # caller's in-memory Pipeline instance is not mutated, while the serialized
        # byte stream and resulting SHA-256 digest are guaranteed unique per generation.
        pipeline_to_serialize = copy.copy(validated_pipeline)
        setattr(pipeline_to_serialize, "_datalens_artifact_generation", str(uuid.uuid4()))

        final_filename = f"{clean_model}.joblib"
        tmp_filename = f".tmp_{clean_model}_{uuid.uuid4().hex}.tmp"
        rel_path = f"{clean_user}/{clean_dataset}/{final_filename}"

        with self._get_dataset_lock(clean_user, clean_dataset):
            with self._get_artifact_lock(clean_user, clean_dataset, final_filename):
                if self._use_posix_dir_fd:
                    sha256_hex, size_bytes = self._save_posix_dir_fd(
                        clean_user,
                        clean_dataset,
                        final_filename,
                        tmp_filename,
                        pipeline_to_serialize,
                    )
                else:
                    sha256_hex, size_bytes = self._save_windows_safe(
                        clean_user,
                        clean_dataset,
                        final_filename,
                        tmp_filename,
                        pipeline_to_serialize,
                    )

        created_at = datetime.now(timezone.utc).isoformat()
        return ModelArtifactMetadata(
            model_id=clean_model,
            user_id=clean_user,
            dataset_id=clean_dataset,
            relative_path=rel_path,
            sha256_checksum=sha256_hex,
            artifact_generation=sha256_hex,
            size_bytes=size_bytes,
            created_at=created_at,
        )

    def load_model(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        expected_checksum: str,
    ) -> Pipeline:
        """Verify SHA-256 integrity and safely load a DataLens Pipeline from managed storage.

        Requires a trusted 64-character SHA-256 expected_checksum. Verification is
        performed on the in-memory byte buffer read from the validated file descriptor
        BEFORE joblib.load() is ever invoked.

        Raises:
            InvalidArtifactIdentifierError: If any identifier is not a canonical UUID.
            ArtifactIntegrityError: If expected_checksum is missing/invalid, mismatches
                the artifact bytes, or the artifact payload is corrupted.
            ArtifactNotFoundError: If the artifact does not exist.
            StorageSecurityError: If a symlink, reparse point, or TOCTOU swap is detected.
            IncompatibleArtifactError: If the deserialized object is not a valid fitted
                DataLens Pipeline.
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        trusted_checksum = _validate_sha256_hex(expected_checksum)
        final_filename = f"{clean_model}.joblib"

        if self._use_posix_dir_fd:
            raw_bytes = self._read_bytes_posix_dir_fd(
                clean_user, clean_dataset, final_filename
            )
        else:
            raw_bytes = self._read_bytes_windows_safe(
                clean_user, clean_dataset, final_filename
            )

        actual_checksum = hashlib.sha256(raw_bytes).hexdigest()
        if not hmac.compare_digest(actual_checksum, trusted_checksum):
            raise ArtifactIntegrityError(
                f"SHA-256 checksum mismatch for model '{clean_model}': "
                f"expected {trusted_checksum}, computed {actual_checksum}."
            )

        try:
            loaded_obj = _get_joblib().load(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ArtifactIntegrityError(
                f"Failed to deserialize model artifact '{clean_model}': {exc}"
            ) from exc

        return _validate_datalens_pipeline(loaded_obj)

    def verify_checksum(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        expected_checksum: str,
    ) -> bool:
        """Verify whether the stored artifact matches expected_checksum in constant time."""
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        trusted_checksum = _validate_sha256_hex(expected_checksum)
        final_filename = f"{clean_model}.joblib"

        if self._use_posix_dir_fd:
            raw_bytes = self._read_bytes_posix_dir_fd(
                clean_user, clean_dataset, final_filename
            )
        else:
            raw_bytes = self._read_bytes_windows_safe(
                clean_user, clean_dataset, final_filename
            )

        actual_checksum = hashlib.sha256(raw_bytes).hexdigest()
        return hmac.compare_digest(actual_checksum, trusted_checksum)

    def get_artifact_metadata(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
    ) -> ModelArtifactMetadata:
        """Inspect a stored artifact, compute its SHA-256 digest, and return metadata."""
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        final_filename = f"{clean_model}.joblib"
        rel_path = f"{clean_user}/{clean_dataset}/{final_filename}"

        if self._use_posix_dir_fd:
            raw_bytes, mtime_sec = self._read_bytes_and_mtime_posix_dir_fd(
                clean_user, clean_dataset, final_filename
            )
        else:
            raw_bytes, mtime_sec = self._read_bytes_and_mtime_windows_safe(
                clean_user, clean_dataset, final_filename
            )

        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        created_at = datetime.fromtimestamp(mtime_sec, tz=timezone.utc).isoformat()
        return ModelArtifactMetadata(
            model_id=clean_model,
            user_id=clean_user,
            dataset_id=clean_dataset,
            relative_path=rel_path,
            sha256_checksum=sha256_hex,
            artifact_generation=sha256_hex,
            size_bytes=len(raw_bytes),
            created_at=created_at,
        )

    def artifact_exists(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
    ) -> bool:
        """Check whether a valid regular-file model artifact exists in managed storage.

        Uses no-follow lstat semantics: broken or live symlinks/junctions raise
        StorageSecurityError rather than silently returning False or following links.
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        final_filename = f"{clean_model}.joblib"

        if self._use_posix_dir_fd:
            return self._exists_posix_dir_fd(clean_user, clean_dataset, final_filename)
        return self._exists_windows_safe(clean_user, clean_dataset, final_filename)

    def delete_model(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        expected_checksum: Optional[str] = None,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Safely delete an individual model artifact and verify its absence via lstat.

        When `expected_checksum` (artifact generation digest) is provided, the on-disk
        artifact is inspected under a per-artifact lock and verified by handle/inode identity
        before unlinking. If the on-disk file has a different SHA-256 digest or was replaced
        by a newer artifact generation, deletion is skipped and `False` is returned.

        Returns:
            True if the artifact existed, matched expected_checksum (if supplied), and was verified deleted.
            False if the artifact was already absent or belonged to a different artifact generation.

        Raises:
            InvalidArtifactIdentifierError: If any identifier is invalid.
            ArtifactIntegrityError: If expected_checksum is provided but malformed.
            StorageSecurityError: If a symlink, reparse point, or directory is encountered.
            ModelStorageError: If unlinking fails or post-deletion verification detects the entry.
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_model = _validate_canonical_uuid(model_id, "model_id")
        trusted_checksum = (
            _validate_sha256_hex(expected_checksum) if expected_checksum is not None else None
        )
        final_filename = f"{clean_model}.joblib"

        with self._get_dataset_lock(clean_user, clean_dataset):
            with self._get_artifact_lock(clean_user, clean_dataset, final_filename):
                if self._use_posix_dir_fd:
                    return self._delete_posix_dir_fd(
                        clean_user,
                        clean_dataset,
                        final_filename,
                        expected_checksum=trusted_checksum,
                        _test_pause_after_verify=_test_pause_after_verify,
                        _test_pause_before_unlink=_test_pause_before_unlink,
                    )
                return self._delete_windows_safe(
                    clean_user,
                    clean_dataset,
                    final_filename,
                    expected_checksum=trusted_checksum,
                    _test_pause_after_verify=_test_pause_after_verify,
                    _test_pause_before_unlink=_test_pause_before_unlink,
                )

    def list_dataset_artifacts(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
    ) -> List[ModelArtifactMetadata]:
        """List all regular model artifacts stored under `<user_id>/<dataset_id>/`.

        Used by ModelRegistry and Reconciler to discover on-disk artifacts and compare
        their generation digests against PostgreSQL `ml_models` records. Ignores
        in-flight temporary staging files (`.tmp_*.tmp`).
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")

        if self._use_posix_dir_fd:
            dataset_fd = self._open_posix_dataset_dir_fd(clean_user, clean_dataset, create=False)
            if dataset_fd is None:
                return []
            try:
                entry_names = sorted(os.listdir(dataset_fd))
            finally:
                try:
                    os.close(dataset_fd)
                except OSError:
                    pass
        else:
            dataset_dir = self._resolve_verified_dataset_dir_windows(
                clean_user, clean_dataset, create=False
            )
            if dataset_dir is None:
                return []
            try:
                entry_names = sorted(e.name for e in os.scandir(dataset_dir))
            except FileNotFoundError:
                return []

        results: List[ModelArtifactMetadata] = []
        for name in entry_names:
            if name.startswith(".tmp_") and name.endswith(".tmp"):
                continue
            if not name.endswith(".joblib"):
                continue
            stem = name[: -len(".joblib")].lower()
            if not _CANONICAL_UUID_RE.match(stem):
                continue
            try:
                meta = self.get_artifact_metadata(
                    user_id=clean_user,
                    dataset_id=clean_dataset,
                    model_id=stem,
                )
                results.append(meta)
            except ArtifactNotFoundError:
                continue
        return results

    def delete_dataset_models_directory(
        self,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        expected_relative_path: Optional[str] = None,
        only_if_empty: bool = False,
    ) -> bool:
        """Safely delete all model artifacts for a dataset and remove its directory.

        Designed for dataset deletion cleanup and tombstone reconciliation:
        - Enforces canonical UUID validation on user_id and dataset_id.
        - Optionally verifies that expected_relative_path (from DatasetStorageTombstone)
          matches the canonical '<user_id>/<dataset_id>' relative namespace.
        - When `only_if_empty=True`, returns `False` without modifying the directory if
          any file (including `.tmp_*.tmp` staging or quarantine entries) is present.
        - Rejects symlinks, broken symlinks, Windows junctions/reparse points, and
          unexpected subdirectories with StorageSecurityError.
        - Verifies post-deletion absence of the dataset directory via no-follow lstat
          before returning True.

        Returns:
            True if the dataset models directory existed and was verified removed.
            False if the directory was already absent (or non-empty when `only_if_empty=True`).

        Raises:
            InvalidArtifactIdentifierError: If user_id or dataset_id is not a canonical UUID.
            StorageSecurityError: If expected_relative_path mismatches or any symlink,
                reparse point, or non-regular entry is encountered.
            ModelStorageError: If file unlinking, directory removal, or absence
                verification fails.
        """
        clean_user = _validate_canonical_uuid(user_id, "user_id")
        clean_dataset = _validate_canonical_uuid(dataset_id, "dataset_id")
        canonical_rel = f"{clean_user}/{clean_dataset}"

        if expected_relative_path is not None:
            if (
                not isinstance(expected_relative_path, str)
                or expected_relative_path != canonical_rel
            ):
                raise StorageSecurityError(
                    f"Tombstone model_storage_path '{expected_relative_path}' does not match "
                    f"canonical dataset model path '{canonical_rel}'."
                )

        with self._get_dataset_lock(clean_user, clean_dataset):
            if self._use_posix_dir_fd:
                return self._delete_dataset_dir_posix_dir_fd(
                    clean_user, clean_dataset, only_if_empty=only_if_empty
                )
            return self._delete_dataset_dir_windows_safe(
                clean_user, clean_dataset, only_if_empty=only_if_empty
            )

    # -----------------------------------------------------------------------
    # POSIX Descriptor-Relative (dir_fd + O_NOFOLLOW) Implementation
    # -----------------------------------------------------------------------

    def _open_posix_dataset_dir_fd(
        self, user_uuid: str, dataset_uuid: str, *, create: bool
    ) -> Optional[int]:
        """Stepwise open storage_root -> user_id -> dataset_id using O_DIRECTORY | O_NOFOLLOW."""
        dir_flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )

        self._verify_storage_root_identity()
        try:
            root_fd = os.open(str(self._storage_root), dir_flags)
        except OSError as exc:
            raise StorageSecurityError(
                f"Failed to open storage root descriptor Safely: {exc}"
            ) from exc

        user_fd: Optional[int] = None
        dataset_fd: Optional[int] = None
        try:
            root_fstat = os.fstat(root_fd)
            if (root_fstat.st_dev, root_fstat.st_ino) != (self._root_dev, self._root_ino):
                raise StorageSecurityError("Storage root inode/device changed unexpectedly.")

            user_fd = self._open_child_dir_posix(root_fd, user_uuid, dir_flags, create=create)
            if user_fd is None:
                return None

            dataset_fd = self._open_child_dir_posix(
                user_fd, dataset_uuid, dir_flags, create=create
            )
            return dataset_fd
        finally:
            if user_fd is not None:
                try:
                    os.close(user_fd)
                except OSError:
                    pass
            try:
                os.close(root_fd)
            except OSError:
                pass

    def _open_child_dir_posix(
        self, parent_fd: int, name: str, dir_flags: int, *, create: bool
    ) -> Optional[int]:
        if create:
            try:
                os.mkdir(name, 0o700, dir_fd=parent_fd)
            except FileExistsError:
                pass
            except OSError as exc:
                raise ModelStorageError(
                    f"Failed to create directory '{name}': {exc}"
                ) from exc

        try:
            st = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            if not create:
                return None
            raise ModelStorageError(f"Directory '{name}' missing after creation.")

        if _is_symlink_or_reparse_point(st) or not stat.S_ISDIR(st.st_mode):
            raise StorageSecurityError(
                f"Managed directory component '{name}' is a symlink or non-directory."
            )

        try:
            child_fd = os.open(name, dir_flags, dir_fd=parent_fd)
        except FileNotFoundError:
            if not create:
                return None
            raise
        except OSError as exc:
            raise StorageSecurityError(
                f"Refused to open directory component '{name}' with O_NOFOLLOW: {exc}"
            ) from exc

        f_st = os.fstat(child_fd)
        if (f_st.st_dev, f_st.st_ino) != (st.st_dev, st.st_ino):
            os.close(child_fd)
            raise StorageSecurityError(
                f"TOCTOU race detected while opening directory '{name}'."
            )
        return child_fd

    def _save_posix_dir_fd(
        self,
        user_uuid: str,
        dataset_uuid: str,
        final_filename: str,
        tmp_filename: str,
        pipeline: Pipeline,
    ) -> Tuple[str, int]:
        dataset_fd = self._open_posix_dataset_dir_fd(user_uuid, dataset_uuid, create=True)
        assert dataset_fd is not None
        flock_acquired = False
        try:
            # Hold exclusive directory flock across the entire staging lifecycle
            # (pre-check, temp file creation, serialization, checksum, hard-link
            # publication, temp cleanup, and verification) to serialize with directory deletion.
            if os.name == "posix" and _fcntl is not None:
                _fcntl.flock(dataset_fd, _fcntl.LOCK_EX)
                flock_acquired = True

            # Fail fast if final artifact already exists (no-follow check)
            try:
                os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
                raise ArtifactAlreadyExistsError(
                    f"Artifact '{final_filename}' already exists and cannot be overwritten."
                )
            except FileNotFoundError:
                pass

            open_flags = (
                os.O_RDWR
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_CLOEXEC", 0)
            )
            tmp_fd = os.open(tmp_filename, open_flags, 0o600, dir_fd=dataset_fd)
            tmp_created = True
            try:
                with os.fdopen(tmp_fd, "wb+") as tmp_file:
                    try:
                        _get_joblib().dump(pipeline, tmp_file, compress=3)
                        tmp_file.flush()
                        os.fsync(tmp_file.fileno())
                    except Exception as exc:
                        raise ModelStorageError(
                            f"Failed to serialize model artifact '{final_filename}': {exc}"
                        ) from exc

                    tmp_st = os.fstat(tmp_file.fileno())
                    size_bytes = tmp_st.st_size
                    if size_bytes <= 0:
                        raise ModelStorageError("Serialized artifact is empty (0 bytes).")

                    tmp_file.seek(0)
                    hasher = hashlib.sha256()
                    while True:
                        chunk = tmp_file.read(_HASH_CHUNK_SIZE)
                        if not chunk:
                            break
                        hasher.update(chunk)
                    sha256_hex = hasher.hexdigest()

                # Atomic no-overwrite publication via hard link within dataset_fd
                try:
                    os.link(
                        tmp_filename,
                        final_filename,
                        src_dir_fd=dataset_fd,
                        dst_dir_fd=dataset_fd,
                        follow_symlinks=False,
                    )
                except FileExistsError as exc:
                    raise ArtifactAlreadyExistsError(
                        f"Concurrent or duplicate publication rejected for '{final_filename}'."
                    ) from exc
                except OSError as exc:
                    raise ModelStorageError(
                        f"Atomic hard-link publication failed for '{final_filename}': {exc}"
                    ) from exc
            finally:
                if tmp_created:
                    try:
                        os.unlink(tmp_filename, dir_fd=dataset_fd)
                    except OSError:
                        pass

            # Fsync parent directory and verify published file
            try:
                os.fsync(dataset_fd)
            except OSError:
                pass

            final_st = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
            if (
                _is_symlink_or_reparse_point(final_st)
                or not stat.S_ISREG(final_st.st_mode)
                or final_st.st_size != size_bytes
                or (final_st.st_dev, final_st.st_ino) != (tmp_st.st_dev, tmp_st.st_ino)
            ):
                raise StorageSecurityError(
                    f"Post-publication verification failed for '{final_filename}'."
                )

            return sha256_hex, size_bytes
        finally:
            if flock_acquired:
                try:
                    _fcntl.flock(dataset_fd, _fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(dataset_fd)
            except OSError:
                pass

    def _read_bytes_posix_dir_fd(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> bytes:
        raw_bytes, _ = self._read_bytes_and_mtime_posix_dir_fd(
            user_uuid, dataset_uuid, final_filename
        )
        return raw_bytes

    def _read_bytes_and_mtime_posix_dir_fd(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> Tuple[bytes, float]:
        dataset_fd = self._open_posix_dataset_dir_fd(user_uuid, dataset_uuid, create=False)
        if dataset_fd is None:
            raise ArtifactNotFoundError(
                f"Model artifact '{final_filename}' does not exist."
            )
        try:
            try:
                st_before = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
            except FileNotFoundError as exc:
                raise ArtifactNotFoundError(
                    f"Model artifact '{final_filename}' does not exist."
                ) from exc

            if _is_symlink_or_reparse_point(st_before) or not stat.S_ISREG(st_before.st_mode):
                raise StorageSecurityError(
                    f"Artifact '{final_filename}' is a symlink or irregular file."
                )
            if st_before.st_size <= 0:
                raise ArtifactIntegrityError(f"Artifact '{final_filename}' is empty (0 bytes).")

            open_flags = (
                os.O_RDONLY
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_CLOEXEC", 0)
            )
            try:
                fd = os.open(final_filename, open_flags, dir_fd=dataset_fd)
            except OSError as exc:
                raise StorageSecurityError(
                    f"Failed to open artifact '{final_filename}' with O_NOFOLLOW: {exc}"
                ) from exc

            with os.fdopen(fd, "rb") as f:
                f_st = os.fstat(f.fileno())
                if (
                    not stat.S_ISREG(f_st.st_mode)
                    or (f_st.st_dev, f_st.st_ino, f_st.st_size)
                    != (st_before.st_dev, st_before.st_ino, st_before.st_size)
                ):
                    raise StorageSecurityError(
                        f"TOCTOU file replacement detected on '{final_filename}'."
                    )
                raw_bytes = f.read(f_st.st_size + 1)
                if len(raw_bytes) != f_st.st_size:
                    raise ArtifactIntegrityError(
                        f"Artifact size changed during read for '{final_filename}'."
                    )
                return raw_bytes, float(f_st.st_mtime)
        finally:
            try:
                os.close(dataset_fd)
            except OSError:
                pass

    def _exists_posix_dir_fd(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> bool:
        dataset_fd = self._open_posix_dataset_dir_fd(user_uuid, dataset_uuid, create=False)
        if dataset_fd is None:
            return False
        try:
            try:
                st = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
                raise StorageSecurityError(
                    f"Unexpected symlink or non-regular entry at '{final_filename}'."
                )
            return True
        finally:
            try:
                os.close(dataset_fd)
            except OSError:
                pass

    @staticmethod
    def _posix_identity_tuple(st: os.stat_result) -> Tuple[int, int, int, int, int]:
        """Return composite multi-factor POSIX file identity (dev, ino, size, ctime_ns, mtime_ns)."""
        return (st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns)

    def _read_fd_sha256_posix(
        self, fd: int, final_filename: str
    ) -> Tuple[str, os.stat_result]:
        """Compute SHA-256 directly from an open O_NOFOLLOW fd and verify descriptor stability."""
        f_st_start = os.fstat(fd)
        if _is_symlink_or_reparse_point(f_st_start) or not stat.S_ISREG(f_st_start.st_mode):
            raise StorageSecurityError(
                f"Refusing to operate on symlink or non-regular entry '{final_filename}'."
            )

        os.lseek(fd, 0, os.SEEK_SET)
        hasher = hashlib.sha256()
        total_read = 0
        while True:
            chunk = os.read(fd, _HASH_CHUNK_SIZE)
            if not chunk:
                break
            total_read += len(chunk)
            hasher.update(chunk)

        f_st_end = os.fstat(fd)
        if total_read != f_st_start.st_size or self._posix_identity_tuple(
            f_st_end
        ) != self._posix_identity_tuple(f_st_start):
            raise ArtifactIntegrityError(
                f"Artifact '{final_filename}' was concurrently modified during checksum verification."
            )
        return hasher.hexdigest(), f_st_end

    @staticmethod
    def _restore_posix_quarantine_no_overwrite(
        dataset_fd: int,
        quarantine_name: str,
        final_filename: str,
        *,
        source_fd: Optional[int] = None,
    ) -> None:
        """Restore a pinned regular artifact onto final_filename without overwriting or unlinking quarantine.

        Policy B Security Guarantee:
            - Never calls os.rename() (atomic non-overwrite via os.link only).
            - Never calls os.unlink(quarantine_name) during restoration or error recovery,
              eliminating foreign-file deletion races when quarantine ownership is uncertain.
            - On Linux with procfs and unmocked os.link, binds directly to `source_fd` via
              `/proc/self/fd/{source_fd}` (`follow_symlinks=True`) and fails closed without
              falling back to pathname `quarantine_name`.
        """
        if source_fd is not None:
            try:
                src_st = os.fstat(source_fd)
            except OSError:
                return
            if (
                _is_symlink_or_reparse_point(src_st)
                or not stat.S_ISREG(src_st.st_mode)
                or getattr(src_st, "st_nlink", 1) <= 0
            ):
                return

        use_procfs_fd_link = (
            source_fd is not None
            and os.name == "posix"
            and os.path.isdir("/proc/self/fd")
            and os.link is _ORIG_OS_LINK
        )

        if use_procfs_fd_link:
            try:
                os.link(
                    f"/proc/self/fd/{source_fd}",
                    final_filename,
                    dst_dir_fd=dataset_fd,
                    follow_symlinks=True,
                )
            except OSError:
                # Fail closed: never fall back to pathname quarantine_name on Linux procfs
                return
        else:
            # Windows unit-test POSIX adapter (where /proc/self/fd is absent or os.link is mocked)
            # or non-procfs POSIX platforms. Verify target entry is regular before non-overwriting link.
            try:
                os.link(
                    quarantine_name,
                    final_filename,
                    src_dir_fd=dataset_fd,
                    dst_dir_fd=dataset_fd,
                    follow_symlinks=False,
                )
            except OSError:
                return

        try:
            os.fsync(dataset_fd)
        except OSError:
            pass

    @staticmethod
    def _posix_mismatch_action(
        final_filename: str,
        expected_checksum: Optional[str],
        stale_message: str,
    ) -> bool:
        """Return False for generation-guarded stale deletes, else fail closed with StorageSecurityError."""
        if expected_checksum is not None:
            logger.info(stale_message, final_filename)
            return False
        raise StorageSecurityError(
            f"TOCTOU file replacement detected on '{final_filename}' before unlink."
        )

    def _quarantine_and_unlink_posix(
        self,
        dataset_fd: int,
        final_filename: str,
        f_st: os.stat_result,
        fd_locked: Optional[int],
    ) -> bool:
        """Atomically rename final_filename to a private quarantine name, verify inode, and unlink."""
        stem = (
            final_filename[: -len(".joblib")]
            if final_filename.endswith(".joblib")
            else final_filename
        )
        quarantine_name = f".tmp_{stem}_del_{uuid.uuid4().hex}.tmp"
        try:
            os.rename(
                final_filename,
                quarantine_name,
                src_dir_fd=dataset_fd,
                dst_dir_fd=dataset_fd,
            )
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ModelStorageError(
                f"Failed to quarantine artifact '{final_filename}' for deletion: {exc}"
            ) from exc

        # Post-rename quarantine check: on POSIX, fd_locked still pins the verified inode,
        # and os.rename() updates st_ctime_ns on that inode. Match the full 5-tuple against
        # post-rename os.fstat(fd_locked) while checking pre-rename invariants (dev, ino, size,
        # mtime_ns) and non-regressing ctime against pre-rename f_st.
        try:
            st_q = os.stat(quarantine_name, dir_fd=dataset_fd, follow_symlinks=False)
            pinned_st = os.fstat(fd_locked) if fd_locked is not None else f_st
        except FileNotFoundError:
            return False

        pre_rename_invariant = (
            f_st.st_dev,
            f_st.st_ino,
            f_st.st_size,
            f_st.st_mtime_ns,
        )
        quarantine_invariant = (
            st_q.st_dev,
            st_q.st_ino,
            st_q.st_size,
            st_q.st_mtime_ns,
        )
        if (
            _is_symlink_or_reparse_point(st_q)
            or not stat.S_ISREG(st_q.st_mode)
            or self._posix_identity_tuple(st_q) != self._posix_identity_tuple(pinned_st)
            or quarantine_invariant != pre_rename_invariant
            or st_q.st_ctime_ns < f_st.st_ctime_ns
        ):
            if not _is_symlink_or_reparse_point(st_q) and stat.S_ISREG(st_q.st_mode):
                fd_q: Optional[int] = None
                try:
                    fd_q_flags = (
                        os.O_RDONLY
                        | getattr(os, "O_NOFOLLOW", 0)
                        | getattr(os, "O_CLOEXEC", 0)
                    )
                    try:
                        fd_q = os.open(quarantine_name, fd_q_flags, dir_fd=dataset_fd)
                    except OSError:
                        fd_q = None
                    if fd_q is not None:
                        self._restore_posix_quarantine_no_overwrite(
                            dataset_fd,
                            quarantine_name,
                            final_filename,
                            source_fd=fd_q,
                        )
                finally:
                    if fd_q is not None:
                        try:
                            os.close(fd_q)
                        except OSError:
                            pass
            raise StorageSecurityError(
                f"TOCTOU file replacement detected during quarantine of '{final_filename}'."
            )

        try:
            os.unlink(quarantine_name, dir_fd=dataset_fd)
        except FileNotFoundError:
            try:
                st_leftover = os.stat(
                    final_filename, dir_fd=dataset_fd, follow_symlinks=False
                )
                if (st_leftover.st_dev, st_leftover.st_ino) == (
                    f_st.st_dev,
                    f_st.st_ino,
                ):
                    raise ModelStorageError(
                        f"Deletion verification failed: '{final_filename}' still exists."
                    )
            except FileNotFoundError:
                pass
            return False
        except OSError as exc:
            self._restore_posix_quarantine_no_overwrite(
                dataset_fd,
                quarantine_name,
                final_filename,
                source_fd=fd_locked,
            )
            raise ModelStorageError(
                f"Failed to unlink artifact '{final_filename}': {exc}"
            ) from exc

        # Post-unlink verification on quarantine entry and original canonical path
        try:
            os.stat(quarantine_name, dir_fd=dataset_fd, follow_symlinks=False)
            self._restore_posix_quarantine_no_overwrite(
                dataset_fd,
                quarantine_name,
                final_filename,
                source_fd=fd_locked,
            )
            raise ModelStorageError(
                f"Deletion verification failed: '{final_filename}' still exists."
            )
        except FileNotFoundError:
            pass

        try:
            st_post = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
            if (st_post.st_dev, st_post.st_ino) == (f_st.st_dev, f_st.st_ino):
                raise ModelStorageError(
                    f"Deletion verification failed: '{final_filename}' still exists."
                )
        except FileNotFoundError:
            pass

        try:
            os.fsync(dataset_fd)
        except OSError:
            pass
        return True

    @staticmethod
    def _was_benignly_unlinked_during_precheck(
        pre_fd: int,
        dataset_fd: int,
        final_filename: str,
        st_initial: os.stat_result,
        expected_checksum: Optional[str],
    ) -> bool:
        """Return True iff pre-flock ctime/nlink drift matches concurrent rename/unlink, not in-place tampering."""
        try:
            f_st_now = os.fstat(pre_fd)
        except OSError:
            return False

        if (
            f_st_now.st_dev,
            f_st_now.st_ino,
            f_st_now.st_size,
            f_st_now.st_mtime_ns,
        ) != (
            st_initial.st_dev,
            st_initial.st_ino,
            st_initial.st_size,
            st_initial.st_mtime_ns,
        ):
            return False

        try:
            st_dir = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
        except FileNotFoundError:
            return True
        except OSError:
            return False

        if expected_checksum is not None and (st_dir.st_dev, st_dir.st_ino) != (
            st_initial.st_dev,
            st_initial.st_ino,
        ):
            return True
        return False

    def _delete_posix_dir_fd(
        self,
        user_uuid: str,
        dataset_uuid: str,
        final_filename: str,
        *,
        expected_checksum: Optional[str] = None,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        dataset_fd = self._open_posix_dataset_dir_fd(user_uuid, dataset_uuid, create=False)
        if dataset_fd is None:
            return False
        open_flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        flock_acquired = False
        try:
            # Acquire exclusive directory flock up front for standard deletions so concurrent
            # deleters serialize before opening/hashing the file (preventing Linux rename/unlink
            # st_ctime_ns updates from tripping pre-flock integrity checks and avoiding double reads).
            # Only defer flock until after test pause hooks when hooks are explicitly supplied, so
            # cross-process pause tests can publish/delete under flock while Process A is paused.
            has_pause_hook = (
                _test_pause_after_verify is not None
                or _test_pause_before_unlink is not None
            )
            st_initial: Optional[os.stat_result] = None
            initial_digest: Optional[str] = None

            if has_pause_hook:
                try:
                    st_initial = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
                except FileNotFoundError:
                    return False

                if _is_symlink_or_reparse_point(st_initial) or not stat.S_ISREG(st_initial.st_mode):
                    raise StorageSecurityError(
                        f"Refusing to delete symlink or non-regular entry '{final_filename}'."
                    )

                # Open with O_NOFOLLOW and compute initial cryptographic digest directly from fd
                try:
                    pre_fd = os.open(final_filename, open_flags, dir_fd=dataset_fd)
                except FileNotFoundError:
                    return False
                except OSError as exc:
                    raise StorageSecurityError(
                        f"Failed to open artifact '{final_filename}' safely before deletion: {exc}"
                    ) from exc

                try:
                    try:
                        initial_digest, pre_f_st = self._read_fd_sha256_posix(pre_fd, final_filename)
                    except ArtifactIntegrityError:
                        if self._was_benignly_unlinked_during_precheck(
                            pre_fd,
                            dataset_fd,
                            final_filename,
                            st_initial,
                            expected_checksum,
                        ):
                            return False
                        raise
                finally:
                    try:
                        os.close(pre_fd)
                    except OSError:
                        pass

                if self._posix_identity_tuple(pre_f_st) != self._posix_identity_tuple(st_initial):
                    return self._posix_mismatch_action(
                        final_filename,
                        expected_checksum,
                        "Skipping stale artifact deletion for '%s': file identity changed during initial inspection.",
                    )

                if expected_checksum is not None:
                    if not hmac.compare_digest(initial_digest, expected_checksum):
                        logger.info(
                            "Skipping stale artifact deletion for '%s': expected generation %s, found %s.",
                            final_filename,
                            expected_checksum[:12],
                            initial_digest[:12],
                        )
                        return False

                    # Re-verify directory entry still matches after initial checksum verification
                    try:
                        st_after = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        return False

                    if _is_symlink_or_reparse_point(st_after) or not stat.S_ISREG(st_after.st_mode):
                        raise StorageSecurityError(
                            f"Refusing to delete symlink or non-regular entry '{final_filename}'."
                        )

                    if self._posix_identity_tuple(st_after) != self._posix_identity_tuple(st_initial):
                        return self._posix_mismatch_action(
                            final_filename,
                            expected_checksum,
                            "Skipping stale artifact deletion for '%s': file was replaced with newer generation (identity changed).",
                        )

                # Deterministic multiprocess testing hooks: invoked before acquiring directory flock
                if _test_pause_after_verify is not None:
                    _test_pause_after_verify()
                if _test_pause_before_unlink is not None:
                    _test_pause_before_unlink()

            if os.name == "posix" and _fcntl is not None:
                _fcntl.flock(dataset_fd, _fcntl.LOCK_EX)
                flock_acquired = True

            try:
                st_locked = os.stat(final_filename, dir_fd=dataset_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False

            if _is_symlink_or_reparse_point(st_locked) or not stat.S_ISREG(st_locked.st_mode):
                raise StorageSecurityError(
                    f"Refusing to delete symlink or non-regular entry '{final_filename}'."
                )

            if st_initial is not None and (
                self._posix_identity_tuple(st_locked) != self._posix_identity_tuple(st_initial)
            ):
                return self._posix_mismatch_action(
                    final_filename,
                    expected_checksum,
                    "Skipping stale artifact deletion for '%s': file was replaced with newer generation (identity changed).",
                )

            # Pin target inode via O_NOFOLLOW fd inside flock so the kernel cannot recycle
            # the inode during revalidation, quarantine rename, or unlink on POSIX.
            try:
                fd_locked: Optional[int] = os.open(final_filename, open_flags, dir_fd=dataset_fd)
            except FileNotFoundError:
                return False
            except OSError as exc:
                raise StorageSecurityError(
                    f"Refusing to delete artifact '{final_filename}' after unsafe open: {exc}"
                ) from exc

            try:
                assert fd_locked is not None
                locked_digest, f_st = self._read_fd_sha256_posix(fd_locked, final_filename)
                baseline_st = st_initial if st_initial is not None else st_locked
                if self._posix_identity_tuple(f_st) != self._posix_identity_tuple(baseline_st):
                    return self._posix_mismatch_action(
                        final_filename,
                        expected_checksum,
                        "Skipping stale artifact deletion for '%s': descriptor identity changed before unlink.",
                    )

                target_digest = (
                    expected_checksum
                    if expected_checksum is not None
                    else (initial_digest if initial_digest is not None else locked_digest)
                )

                # Cryptographic verification defeats even simultaneous dev/ino/size/timestamp collisions
                if not hmac.compare_digest(locked_digest, target_digest):
                    if expected_checksum is not None:
                        logger.info(
                            "Skipping stale artifact deletion for '%s': generation checksum changed before unlink (expected %s, found %s).",
                            final_filename,
                            target_digest[:12],
                            locked_digest[:12],
                        )
                        return False
                    raise StorageSecurityError(
                        f"TOCTOU file replacement detected on '{final_filename}' before unlink."
                    )

                # Revalidate directory entry immediately prior to quarantine/unlink
                try:
                    st_pre_action = os.stat(
                        final_filename, dir_fd=dataset_fd, follow_symlinks=False
                    )
                except FileNotFoundError:
                    return False
                if _is_symlink_or_reparse_point(st_pre_action) or not stat.S_ISREG(
                    st_pre_action.st_mode
                ):
                    raise StorageSecurityError(
                        f"Refusing to delete symlink or non-regular entry '{final_filename}'."
                    )
                if self._posix_identity_tuple(st_pre_action) != self._posix_identity_tuple(f_st):
                    return self._posix_mismatch_action(
                        final_filename,
                        expected_checksum,
                        "Skipping stale artifact deletion for '%s': directory entry changed immediately before unlink.",
                    )

                # Windows C-runtime os.open lacks FILE_SHARE_DELETE; real Windows deletion uses
                # _delete_windows_handle_bound (FILE_SHARE_ALL), so only Windows unit adapters hit this.
                if os.name != "posix":
                    os.close(fd_locked)
                    fd_locked = None

                supports_dir_fd_rename = (
                    os.rename in getattr(os, "supports_dir_fd", set())
                ) or (os.rename is not _ORIG_OS_RENAME)

                if supports_dir_fd_rename:
                    return self._quarantine_and_unlink_posix(
                        dataset_fd, final_filename, f_st, fd_locked
                    )

                # Fallback when os.rename lacks dir_fd support (e.g., Windows unit adapter without rename)
                try:
                    os.unlink(final_filename, dir_fd=dataset_fd)
                except FileNotFoundError:
                    return False
                except OSError as exc:
                    raise ModelStorageError(
                        f"Failed to unlink artifact '{final_filename}': {exc}"
                    ) from exc

                try:
                    st_post = os.stat(
                        final_filename, dir_fd=dataset_fd, follow_symlinks=False
                    )
                    if (st_post.st_dev, st_post.st_ino) == (f_st.st_dev, f_st.st_ino):
                        raise ModelStorageError(
                            f"Deletion verification failed: '{final_filename}' still exists."
                        )
                    return True
                except FileNotFoundError:
                    return True
            finally:
                if fd_locked is not None:
                    try:
                        os.close(fd_locked)
                    except OSError:
                        pass
        finally:
            if flock_acquired:
                try:
                    _fcntl.flock(dataset_fd, _fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(dataset_fd)
            except OSError:
                pass

    def _delete_dataset_dir_posix_dir_fd(
        self,
        user_uuid: str,
        dataset_uuid: str,
        *,
        only_if_empty: bool = False,
    ) -> bool:
        dir_flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        self._verify_storage_root_identity()
        try:
            root_fd = os.open(str(self._storage_root), dir_flags)
        except OSError as exc:
            raise StorageSecurityError(
                f"Failed to open storage root descriptor safely: {exc}"
            ) from exc

        user_fd: Optional[int] = None
        dataset_fd: Optional[int] = None
        flock_acquired = False
        try:
            root_fstat = os.fstat(root_fd)
            if (root_fstat.st_dev, root_fstat.st_ino) != (self._root_dev, self._root_ino):
                raise StorageSecurityError("Storage root inode/device changed unexpectedly.")

            user_fd = self._open_child_dir_posix(root_fd, user_uuid, dir_flags, create=False)
            if user_fd is None:
                return False

            dataset_fd = self._open_child_dir_posix(
                user_fd, dataset_uuid, dir_flags, create=False
            )
            if dataset_fd is None:
                return False

            if os.name == "posix" and _fcntl is not None:
                _fcntl.flock(dataset_fd, _fcntl.LOCK_EX)
                flock_acquired = True

            dir_fstat = os.fstat(dataset_fd)
            if getattr(dir_fstat, "st_nlink", 1) <= 0:
                return False

            try:
                st_cur_dir = os.stat(dataset_uuid, dir_fd=user_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if (
                _is_symlink_or_reparse_point(st_cur_dir)
                or not stat.S_ISDIR(st_cur_dir.st_mode)
                or (st_cur_dir.st_dev, st_cur_dir.st_ino) != (dir_fstat.st_dev, dir_fstat.st_ino)
            ):
                raise StorageSecurityError(
                    f"TOCTOU directory replacement detected on '{dataset_uuid}'."
                )

            entries = os.listdir(dataset_fd)
            if only_if_empty and entries:
                return False

            # Pass 1: Verify all entries are regular files (no symlinks, junctions, or subdirs)
            for entry_name in entries:
                st = os.stat(entry_name, dir_fd=dataset_fd, follow_symlinks=False)
                if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
                    raise StorageSecurityError(
                        f"Refusing to delete dataset model directory containing symlink or non-regular entry '{entry_name}'."
                    )

            # Pass 2: Unlink all verified regular files
            for entry_name in entries:
                try:
                    os.unlink(entry_name, dir_fd=dataset_fd)
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise ModelStorageError(
                        f"Failed to unlink model artifact '{entry_name}': {exc}"
                    ) from exc

            # Re-verify directory identity right before rmdir while still holding flock
            try:
                st_pre_rmdir = os.stat(dataset_uuid, dir_fd=user_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if (
                _is_symlink_or_reparse_point(st_pre_rmdir)
                or not stat.S_ISDIR(st_pre_rmdir.st_mode)
                or (st_pre_rmdir.st_dev, st_pre_rmdir.st_ino)
                != (dir_fstat.st_dev, dir_fstat.st_ino)
            ):
                raise StorageSecurityError(
                    f"TOCTOU directory replacement detected on '{dataset_uuid}' before rmdir."
                )

            try:
                os.rmdir(dataset_uuid, dir_fd=user_fd)
            except FileNotFoundError:
                return False
            except OSError as exc:
                raise ModelStorageError(
                    f"Failed to remove dataset model directory '{dataset_uuid}': {exc}"
                ) from exc

            try:
                os.stat(dataset_uuid, dir_fd=user_fd, follow_symlinks=False)
                raise ModelStorageError(
                    f"Directory deletion verification failed: '{dataset_uuid}' still exists."
                )
            except FileNotFoundError:
                return True
        finally:
            if flock_acquired and dataset_fd is not None:
                try:
                    _fcntl.flock(dataset_fd, _fcntl.LOCK_UN)
                except OSError:
                    pass
            if dataset_fd is not None:
                try:
                    os.close(dataset_fd)
                except OSError:
                    pass
            if user_fd is not None:
                try:
                    os.close(user_fd)
                except OSError:
                    pass
            try:
                os.close(root_fd)
            except OSError:
                pass

    # -----------------------------------------------------------------------
    # Windows & Cross-Platform Defense-in-Depth Implementation
    # -----------------------------------------------------------------------

    @staticmethod
    def _lstat_exists(path: Path) -> bool:
        """Check whether a filesystem entry (including a broken symlink) exists via lstat."""
        try:
            os.lstat(path)
            return True
        except FileNotFoundError:
            return False

    def _verify_storage_root_identity(self) -> None:
        """Verify that storage_root still exists, is not a symlink/junction, and matches init identity."""
        try:
            st = os.lstat(self._storage_root)
        except FileNotFoundError as exc:
            raise StorageSecurityError(
                f"Storage root '{self._storage_root}' no longer exists."
            ) from exc

        if _is_symlink_or_reparse_point(st) or not stat.S_ISDIR(st.st_mode):
            raise StorageSecurityError(
                f"Storage root '{self._storage_root}' was replaced by a symlink or non-directory."
            )

        if (st.st_dev, st.st_ino) != (self._root_dev, self._root_ino):
            raise StorageSecurityError(
                f"Storage root '{self._storage_root}' identity (dev/ino) changed after initialization."
            )

    def _verify_containment(self, target_path: Path) -> Path:
        """Verify that target_path resolves strictly inside self._storage_root."""
        try:
            resolved_target = target_path.resolve()
            norm_target = _strip_win32_dos_extended_prefix(str(resolved_target))
            norm_root = _strip_win32_dos_extended_prefix(str(self._storage_root))
            common = os.path.commonpath([norm_target, norm_root])
        except (ValueError, OSError) as exc:
            raise StorageSecurityError(
                f"Path containment check failed for '{target_path}': {exc}"
            ) from exc

        if os.path.normcase(common) != os.path.normcase(norm_root):
            raise StorageSecurityError(
                f"Path '{target_path}' escapes managed storage root '{self._storage_root}'."
            )
        return resolved_target

    def _resolve_verified_dataset_dir_windows(
        self, user_uuid: str, dataset_uuid: str, *, create: bool
    ) -> Optional[Path]:
        """Verify storage_root -> user_dir -> dataset_dir component-by-component via lstat."""
        self._verify_storage_root_identity()

        user_dir = self._storage_root / user_uuid
        if not self._ensure_verified_subdir_windows(user_dir, create=create):
            return None

        dataset_dir = user_dir / dataset_uuid
        if not self._ensure_verified_subdir_windows(dataset_dir, create=create):
            return None

        self._verify_containment(dataset_dir)
        return dataset_dir

    def _ensure_verified_subdir_windows(self, dir_path: Path, *, create: bool) -> bool:
        try:
            st = os.lstat(dir_path)
        except FileNotFoundError:
            if not create:
                return False
            try:
                os.mkdir(dir_path, 0o700)
            except FileExistsError:
                pass
            except OSError as exc:
                raise ModelStorageError(
                    f"Failed to create directory '{dir_path.name}': {exc}"
                ) from exc
            try:
                st = os.lstat(dir_path)
            except OSError as exc:
                raise ModelStorageError(
                    f"Failed to stat created directory '{dir_path.name}': {exc}"
                ) from exc

        if _is_symlink_or_reparse_point(st):
            raise StorageSecurityError(
                f"Directory component '{dir_path.name}' is a symbolic link or Windows junction/reparse point."
            )
        if not stat.S_ISDIR(st.st_mode):
            raise StorageSecurityError(
                f"Path component '{dir_path.name}' is not a directory."
            )
        return True

    def _verify_regular_file_lstat_windows(self, artifact_path: Path) -> os.stat_result:
        """Inspect artifact_path via lstat, rejecting symlinks/reparse points and non-regular files."""
        try:
            st = os.lstat(artifact_path)
        except FileNotFoundError as exc:
            raise ArtifactNotFoundError(
                f"Model artifact '{artifact_path.name}' does not exist."
            ) from exc

        if _is_symlink_or_reparse_point(st):
            raise StorageSecurityError(
                f"Artifact '{artifact_path.name}' is a symbolic link or reparse point."
            )
        if not stat.S_ISREG(st.st_mode):
            raise StorageSecurityError(
                f"Artifact '{artifact_path.name}' is not a regular file."
            )

        self._verify_containment(artifact_path)
        return st

    def _save_windows_safe(
        self,
        user_uuid: str,
        dataset_uuid: str,
        final_filename: str,
        tmp_filename: str,
        pipeline: Pipeline,
    ) -> Tuple[str, int]:
        dataset_dir = self._resolve_verified_dataset_dir_windows(
            user_uuid, dataset_uuid, create=True
        )
        assert dataset_dir is not None

        final_path = dataset_dir / final_filename
        tmp_path = dataset_dir / tmp_filename

        # Fail fast if final_path already exists (including broken symlink)
        if self._lstat_exists(final_path):
            st_existing = os.lstat(final_path)
            if _is_symlink_or_reparse_point(st_existing):
                raise StorageSecurityError(
                    f"Existing entry at '{final_filename}' is a symlink or reparse point."
                )
            raise ArtifactAlreadyExistsError(
                f"Artifact '{final_filename}' already exists and cannot be overwritten."
            )

        open_flags = (
            os.O_RDWR
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            tmp_fd = os.open(str(tmp_path), open_flags, 0o600)
        except OSError as exc:
            raise ModelStorageError(
                f"Failed to create exclusive temporary file for '{final_filename}': {exc}"
            ) from exc

        try:
            with os.fdopen(tmp_fd, "wb+") as tmp_file:
                try:
                    _get_joblib().dump(pipeline, tmp_file, compress=3)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                except Exception as exc:
                    raise ModelStorageError(
                        f"Failed to serialize model artifact '{final_filename}': {exc}"
                    ) from exc

                tmp_fstat = os.fstat(tmp_file.fileno())
                size_bytes = tmp_fstat.st_size
                if size_bytes <= 0:
                    raise ModelStorageError("Serialized artifact is empty (0 bytes).")

                tmp_file.seek(0)
                hasher = hashlib.sha256()
                while True:
                    chunk = tmp_file.read(_HASH_CHUNK_SIZE)
                    if not chunk:
                        break
                    hasher.update(chunk)
                sha256_hex = hasher.hexdigest()

            # Verify tmp_path via lstat before atomic hard-link publication
            tmp_lstat = self._verify_regular_file_lstat_windows(tmp_path)
            if (tmp_lstat.st_dev, tmp_lstat.st_ino, tmp_lstat.st_size) != (
                tmp_fstat.st_dev,
                tmp_fstat.st_ino,
                tmp_fstat.st_size,
            ):
                raise StorageSecurityError(
                    "Temporary artifact file identity changed before publication."
                )

            # Re-verify parent directory chain immediately before link publication
            self._resolve_verified_dataset_dir_windows(user_uuid, dataset_uuid, create=False)

            # Atomic no-overwrite publication via os.link (CreateHardLinkW on Windows NTFS)
            with self._get_artifact_lock(user_uuid, dataset_uuid, final_filename):
                try:
                    os.link(str(tmp_path), str(final_path))
                except FileExistsError as exc:
                    raise ArtifactAlreadyExistsError(
                        f"Concurrent or duplicate publication rejected for '{final_filename}'."
                    ) from exc
                except OSError as exc:
                    raise ModelStorageError(
                        f"Atomic hard-link publication failed for '{final_filename}': {exc}"
                    ) from exc
        finally:
            try:
                if self._lstat_exists(tmp_path):
                    os.unlink(str(tmp_path))
            except OSError:
                pass

        # Post-publication verification via lstat
        final_lstat = self._verify_regular_file_lstat_windows(final_path)
        if final_lstat.st_size != size_bytes or (
            final_lstat.st_dev,
            final_lstat.st_ino,
        ) != (tmp_fstat.st_dev, tmp_fstat.st_ino):
            raise StorageSecurityError(
                f"Post-publication verification failed for '{final_filename}'."
            )

        return sha256_hex, size_bytes

    def _read_bytes_windows_safe(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> bytes:
        raw_bytes, _ = self._read_bytes_and_mtime_windows_safe(
            user_uuid, dataset_uuid, final_filename
        )
        return raw_bytes

    @staticmethod
    def _raise_win32_stage_error(
        final_filename: str, stage: str, err: int
    ) -> None:
        """Raise the stage-classified storage exception preserving Win32 stage and error code."""
        detail = _format_win32_error(err)
        if stage == "CreateFileW":
            if err in _WIN32_ERROR_MISSING_CODES:
                raise ArtifactNotFoundError(
                    f"Model artifact '{final_filename}' does not exist "
                    f"(Stage={stage}, WinError {err}: {detail})."
                )
            if err in _WIN32_ERROR_SECURITY_CODES or err in _WIN32_ERROR_HANDLE_ACCESS_CODES:
                raise StorageSecurityError(
                    f"Security/access failure reading artifact '{final_filename}' "
                    f"(Stage={stage}, WinError {err}: {detail})."
                )
        elif err in _WIN32_ERROR_HANDLE_ACCESS_CODES:
            raise StorageSecurityError(
                f"Access denied reading artifact '{final_filename}' "
                f"(Stage={stage}, WinError {err}: {detail})."
            )

        raise ModelStorageError(
            f"Win32 artifact read failed for '{final_filename}' "
            f"(Stage={stage}, WinError {err}: {detail})."
        )

    def _inspect_windows_retry_target(
        self,
        artifact_path: Path,
        expected_dev: int,
        expected_ino: int,
        expected_size: int,
    ) -> str:
        """Classify a pathname after CreateFileW WinError 5/32 before retrying."""
        try:
            st = os.lstat(artifact_path)
        except FileNotFoundError:
            return "MISSING"
        except PermissionError:
            return "SECURITY_VIOLATION"
        except OSError:
            return "UNVERIFIABLE_IO_ERROR"

        if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
            return "SECURITY_VIOLATION"
        try:
            self._verify_containment(artifact_path)
        except StorageSecurityError:
            return "SECURITY_VIOLATION"

        if (st.st_dev, st.st_ino, st.st_size) != (
            expected_dev,
            expected_ino,
            expected_size,
        ):
            return "REPLACED"
        return "SAME_REGULAR_FILE"

    def _open_windows_read_handle_with_retry(
        self,
        artifact_path: Path,
        final_filename: str,
        lstat_before: os.stat_result,
    ) -> Any:
        """Acquire a synchronous Win32 read handle with bounded delete-pending/sharing retry."""
        assert _WIN32_KERNEL32 is not None
        last_err = 0
        for attempt in range(1, _WIN32_READ_RETRY_ATTEMPTS + 1):
            ctypes.set_last_error(0)
            candidate = _WIN32_KERNEL32.CreateFileW(
                str(artifact_path),
                _WIN32_GENERIC_READ,
                _WIN32_FILE_SHARE_READ_DELETE,
                None,
                _WIN32_OPEN_EXISTING,
                _WIN32_FILE_FLAG_BACKUP_SEMANTICS | _WIN32_FILE_FLAG_OPEN_REPARSE_POINT,
                None,
            )
            if not _is_invalid_win32_handle(candidate):
                return candidate

            last_err = ctypes.get_last_error()
            if last_err not in _WIN32_ERROR_CREATEFILE_RETRY_CODES:
                self._raise_win32_stage_error(final_filename, "CreateFileW", last_err)

            probe = self._inspect_windows_retry_target(
                artifact_path=artifact_path,
                expected_dev=lstat_before.st_dev,
                expected_ino=lstat_before.st_ino,
                expected_size=lstat_before.st_size,
            )
            if probe in ("MISSING", "REPLACED"):
                raise ArtifactNotFoundError(
                    f"Model artifact '{final_filename}' is no longer present or was replaced concurrently "
                    f"(Stage=CreateFileW, WinError {last_err})."
                )
            if probe == "SECURITY_VIOLATION":
                raise StorageSecurityError(
                    f"Security violation inspecting '{final_filename}' during Win32 read open "
                    f"(Stage=CreateFileW, WinError {last_err}: {_format_win32_error(last_err)})."
                )
            if probe == "UNVERIFIABLE_IO_ERROR":
                self._raise_win32_stage_error(final_filename, "CreateFileW", last_err)
            if attempt < _WIN32_READ_RETRY_ATTEMPTS:
                time.sleep(_WIN32_READ_RETRY_SLEEP_SECONDS)

        self._raise_win32_stage_error(final_filename, "CreateFileW", last_err)

    def _query_win32_handle_info(
        self, h_file: Any, final_filename: str, stage: str
    ) -> _WIN32_BY_HANDLE_FILE_INFORMATION:
        """Query handle metadata via GetFileInformationByHandle preserving exact stage/WinError."""
        assert _WIN32_KERNEL32 is not None
        info = _WIN32_BY_HANDLE_FILE_INFORMATION()
        ctypes.set_last_error(0)
        ok_info = _WIN32_KERNEL32.GetFileInformationByHandle(
            wintypes.HANDLE(h_file), ctypes.byref(info)
        )
        if not ok_info:
            err = ctypes.get_last_error()
            self._raise_win32_stage_error(final_filename, stage, err)
        return info

    def _read_bytes_and_mtime_win32_handle_bound(
        self,
        artifact_path: Path,
        final_filename: str,
        lstat_before: os.stat_result,
    ) -> Tuple[bytes, float]:
        """Read verified artifact bytes and FILETIME mtime from a synchronous Win32 handle."""
        assert _WIN32_KERNEL32 is not None
        h_file = self._open_windows_read_handle_with_retry(
            artifact_path=artifact_path,
            final_filename=final_filename,
            lstat_before=lstat_before,
        )
        chunks: List[bytes] = []
        try:
            info_before = self._query_win32_handle_info(
                h_file, final_filename, "GetFileInformationByHandle (pre-read)"
            )
            if info_before.dwFileAttributes & (
                _FILE_ATTRIBUTE_REPARSE_POINT | _WIN32_FILE_ATTRIBUTE_DIRECTORY
            ):
                raise StorageSecurityError(
                    f"TOCTOU or reparse/directory target detected on handle for '{final_filename}'."
                )

            h_dev = int(info_before.dwVolumeSerialNumber)
            h_ino = (int(info_before.nFileIndexHigh) << 32) | int(
                info_before.nFileIndexLow
            )
            h_size = (int(info_before.nFileSizeHigh) << 32) | int(
                info_before.nFileSizeLow
            )

            if h_size <= 0 and (h_dev, h_ino) == (
                lstat_before.st_dev,
                lstat_before.st_ino,
            ):
                raise ArtifactIntegrityError(
                    f"Artifact '{final_filename}' is empty (0 bytes)."
                )
            if (h_dev, h_ino, h_size) != (
                lstat_before.st_dev,
                lstat_before.st_ino,
                lstat_before.st_size,
            ):
                raise StorageSecurityError(
                    f"TOCTOU file replacement detected while opening '{final_filename}'."
                )
            if h_size <= 0:
                raise ArtifactIntegrityError(
                    f"Artifact '{final_filename}' is empty (0 bytes)."
                )

            lstat_after = self._verify_regular_file_lstat_windows(artifact_path)
            if (h_dev, h_ino, h_size) != (
                lstat_after.st_dev,
                lstat_after.st_ino,
                lstat_after.st_size,
            ):
                raise StorageSecurityError(
                    f"TOCTOU file replacement detected while opening '{final_filename}'."
                )

            remaining = h_size
            total_read = 0
            buf = ctypes.create_string_buffer(_HASH_CHUNK_SIZE)
            bytes_read = wintypes.DWORD(0)

            while remaining > 0:
                to_read = min(_HASH_CHUNK_SIZE, remaining)
                bytes_read.value = 0
                ctypes.set_last_error(0)
                ok_read = _WIN32_KERNEL32.ReadFile(
                    wintypes.HANDLE(h_file),
                    buf,
                    to_read,
                    ctypes.byref(bytes_read),
                    None,
                )
                if not ok_read:
                    err = ctypes.get_last_error()
                    chunks.clear()
                    self._raise_win32_stage_error(final_filename, "ReadFile", err)

                chunk_len = int(bytes_read.value)
                if chunk_len == 0:
                    chunks.clear()
                    raise ArtifactIntegrityError(
                        f"Artifact '{final_filename}' hit premature synchronous EOF during read "
                        f"(Stage=ReadFile, expected {h_size} bytes, read {total_read})."
                    )
                if chunk_len > to_read:
                    chunks.clear()
                    raise ArtifactIntegrityError(
                        f"Artifact '{final_filename}' returned invalid read length "
                        f"(Stage=ReadFile, requested {to_read}, read {chunk_len})."
                    )

                chunks.append(buf.raw[:chunk_len])
                remaining -= chunk_len
                total_read += chunk_len

            # Synchronous 1-byte EOF probe: ReadFile MUST return TRUE with 0 bytes read
            probe_buf = ctypes.create_string_buffer(1)
            probe_read = wintypes.DWORD(0)
            ctypes.set_last_error(0)
            ok_probe = _WIN32_KERNEL32.ReadFile(
                wintypes.HANDLE(h_file),
                probe_buf,
                1,
                ctypes.byref(probe_read),
                None,
            )
            if not ok_probe:
                err = ctypes.get_last_error()
                chunks.clear()
                self._raise_win32_stage_error(
                    final_filename, "ReadFile (EOF probe)", err
                )
            if int(probe_read.value) > 0:
                chunks.clear()
                raise ArtifactIntegrityError(
                    f"Artifact '{final_filename}' was concurrently appended during read "
                    f"(Stage=ReadFile (EOF probe), expected EOF at {h_size} bytes)."
                )

            info_after = self._query_win32_handle_info(
                h_file, final_filename, "GetFileInformationByHandle (post-read)"
            )
            size_after = (int(info_after.nFileSizeHigh) << 32) | int(
                info_after.nFileSizeLow
            )
            if (
                total_read != h_size
                or size_after != h_size
                or int(info_after.ftLastWriteTime.dwHighDateTime)
                != int(info_before.ftLastWriteTime.dwHighDateTime)
                or int(info_after.ftLastWriteTime.dwLowDateTime)
                != int(info_before.ftLastWriteTime.dwLowDateTime)
            ):
                chunks.clear()
                raise ArtifactIntegrityError(
                    f"Artifact '{final_filename}' was concurrently modified during read."
                )

            raw_bytes = b"".join(chunks)
            mtime_sec = _win32_filetime_to_posix_seconds(
                info_before.ftLastWriteTime,
                fallback_mtime=lstat_before.st_mtime,
            )
            return raw_bytes, mtime_sec
        except Exception:
            chunks.clear()
            raise
        finally:
            ctypes.set_last_error(0)
            ok_close = _WIN32_KERNEL32.CloseHandle(wintypes.HANDLE(h_file))
            if not ok_close:
                close_err = ctypes.get_last_error()
                logger.warning(
                    "CloseHandle failed for '%s' (Stage=CloseHandle, WinError %s: %s).",
                    final_filename,
                    close_err,
                    _format_win32_error(close_err),
                )

    def _read_bytes_and_mtime_windows_safe(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> Tuple[bytes, float]:
        dataset_dir = self._resolve_verified_dataset_dir_windows(
            user_uuid, dataset_uuid, create=False
        )
        if dataset_dir is None:
            raise ArtifactNotFoundError(
                f"Model artifact '{final_filename}' does not exist."
            )

        artifact_path = dataset_dir / final_filename
        lstat_before = self._verify_regular_file_lstat_windows(artifact_path)
        if lstat_before.st_size <= 0:
            raise ArtifactIntegrityError(
                f"Artifact '{final_filename}' is empty (0 bytes)."
            )

        if (
            os.name == "nt"
            and _WIN32_KERNEL32 is not None
            and os.open is _ORIG_OS_OPEN
            and os.fstat is _ORIG_OS_FSTAT
        ):
            return self._read_bytes_and_mtime_win32_handle_bound(
                artifact_path=artifact_path,
                final_filename=final_filename,
                lstat_before=lstat_before,
            )

        open_flags = (
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            fd = os.open(str(artifact_path), open_flags)
        except FileNotFoundError as exc:
            raise ArtifactNotFoundError(
                f"Model artifact '{final_filename}' does not exist."
            ) from exc
        except OSError as exc:
            raise StorageSecurityError(
                f"Failed to open artifact '{final_filename}' safely: {exc}"
            ) from exc

        with os.fdopen(fd, "rb") as f:
            fstat_open = os.fstat(f.fileno())
            lstat_after = self._verify_regular_file_lstat_windows(artifact_path)

            if (
                not stat.S_ISREG(fstat_open.st_mode)
                or _is_symlink_or_reparse_point(fstat_open)
                or (fstat_open.st_dev, fstat_open.st_ino, fstat_open.st_size)
                != (lstat_before.st_dev, lstat_before.st_ino, lstat_before.st_size)
                or (fstat_open.st_dev, fstat_open.st_ino, fstat_open.st_size)
                != (lstat_after.st_dev, lstat_after.st_ino, lstat_after.st_size)
            ):
                raise StorageSecurityError(
                    f"TOCTOU file replacement detected while opening '{final_filename}'."
                )

            raw_bytes = f.read(fstat_open.st_size + 1)
            fstat_end = os.fstat(f.fileno())
            if (
                len(raw_bytes) != fstat_open.st_size
                or fstat_end.st_size != fstat_open.st_size
                or fstat_end.st_mtime_ns != fstat_open.st_mtime_ns
            ):
                raise ArtifactIntegrityError(
                    f"Artifact '{final_filename}' was concurrently modified during read."
                )

            return raw_bytes, float(fstat_open.st_mtime)

    def _exists_windows_safe(
        self, user_uuid: str, dataset_uuid: str, final_filename: str
    ) -> bool:
        dataset_dir = self._resolve_verified_dataset_dir_windows(
            user_uuid, dataset_uuid, create=False
        )
        if dataset_dir is None:
            return False

        artifact_path = dataset_dir / final_filename
        try:
            st = os.lstat(artifact_path)
        except FileNotFoundError:
            return False

        if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
            raise StorageSecurityError(
                f"Unexpected symlink, reparse point, or non-regular entry at '{final_filename}'."
            )
        self._verify_containment(artifact_path)
        return True

    @staticmethod
    def _lstat_same_inode(path: Path, expected_dev: int, expected_ino: int) -> bool:
        """Check whether `path` still exists via lstat and references the exact `(expected_dev, expected_ino)`."""
        try:
            st = os.lstat(path)
            return (st.st_dev, st.st_ino) == (expected_dev, expected_ino)
        except FileNotFoundError:
            return False

    def _delete_windows_safe(
        self,
        user_uuid: str,
        dataset_uuid: str,
        final_filename: str,
        *,
        expected_checksum: Optional[str] = None,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        dataset_dir = self._resolve_verified_dataset_dir_windows(
            user_uuid, dataset_uuid, create=False
        )
        if dataset_dir is None:
            return False

        artifact_path = dataset_dir / final_filename
        try:
            st = os.lstat(artifact_path)
        except FileNotFoundError:
            return False

        if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
            raise StorageSecurityError(
                f"Refusing to delete symlink, reparse point, or non-regular entry '{final_filename}'."
            )

        self._verify_containment(artifact_path)

        # Primary Windows NT path: Handle-bound verification and deletion via
        # CreateFileW(FILE_FLAG_OPEN_REPARSE_POINT) + SetFileInformationByHandle(FileDispositionInfoEx).
        # This eliminates pathname re-resolution at deletion time: the deletion operates
        # strictly on the open kernel File Control Block (FCB) bound to `h_file`, never
        # on whatever file may be linked at `artifact_path` later.
        # Falls back to os.unlink only when unit tests explicitly monkeypatch os.unlink.
        if (
            os.name == "nt"
            and _WIN32_KERNEL32 is not None
            and os.unlink is _ORIG_OS_UNLINK
        ):
            return self._delete_windows_handle_bound(
                artifact_path=artifact_path,
                final_filename=final_filename,
                st_initial=st,
                expected_checksum=expected_checksum,
                _test_pause_after_verify=_test_pause_after_verify,
                _test_pause_before_unlink=_test_pause_before_unlink,
            )

        if expected_checksum is not None:
            try:
                raw_bytes = self._read_bytes_windows_safe(
                    user_uuid, dataset_uuid, final_filename
                )
            except ArtifactNotFoundError:
                return False
            actual_checksum = hashlib.sha256(raw_bytes).hexdigest()
            if not hmac.compare_digest(actual_checksum, expected_checksum):
                logger.info(
                    "Skipping stale artifact deletion for '%s': expected generation %s, found %s.",
                    final_filename,
                    expected_checksum[:12],
                    actual_checksum[:12],
                )
                return False

            # Re-verify that the exact file identity did not change after reading checksum
            try:
                st_after = os.lstat(artifact_path)
            except FileNotFoundError:
                return False
            if (
                _is_symlink_or_reparse_point(st_after)
                or not stat.S_ISREG(st_after.st_mode)
            ):
                raise StorageSecurityError(
                    f"Refusing to delete symlink, reparse point, or non-regular entry '{final_filename}'."
                )
            if (st_after.st_dev, st_after.st_ino, st_after.st_size) != (
                st.st_dev,
                st.st_ino,
                st.st_size,
            ):
                logger.info(
                    "Skipping stale artifact deletion for '%s': file was replaced with newer generation (inode/identity changed).",
                    final_filename,
                )
                return False

        if _test_pause_after_verify is not None:
            _test_pause_after_verify()
        if _test_pause_before_unlink is not None:
            _test_pause_before_unlink()

        try:
            os.unlink(str(artifact_path))
        except FileNotFoundError:
            return False
        except PermissionError:
            for _ in range(10):
                if not self._lstat_exists(artifact_path):
                    return False
                time.sleep(0.01)
            raise ModelStorageError(
                f"Failed to delete model artifact '{final_filename}': access denied and file still exists."
            )
        except OSError as exc:
            raise ModelStorageError(
                f"Failed to delete model artifact '{final_filename}': {exc}"
            ) from exc

        # Authoritative post-deletion verification via no-follow lstat
        if self._lstat_exists(artifact_path):
            raise ModelStorageError(
                f"Deletion verification failed: '{final_filename}' still detected on disk via lstat."
            )
        return True

    def _delete_windows_handle_bound(
        self,
        *,
        artifact_path: Path,
        final_filename: str,
        st_initial: os.stat_result,
        expected_checksum: Optional[str],
        _test_pause_after_verify: Optional[Callable[[], None]],
        _test_pause_before_unlink: Optional[Callable[[], None]],
    ) -> bool:
        """Delete an artifact on Windows NTFS using a handle bound to the verified file's FCB."""
        assert _WIN32_KERNEL32 is not None
        ctypes.set_last_error(0)
        h_file = _WIN32_KERNEL32.CreateFileW(
            str(artifact_path),
            _WIN32_GENERIC_READ | _WIN32_DELETE,
            _WIN32_FILE_SHARE_ALL,
            None,
            _WIN32_OPEN_EXISTING,
            _WIN32_FILE_FLAG_BACKUP_SEMANTICS | _WIN32_FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if _is_invalid_win32_handle(h_file):
            err = ctypes.get_last_error()
            if err in (2, 3):  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
                return False
            if err in (5, 32):  # ERROR_ACCESS_DENIED (STATUS_DELETE_PENDING), ERROR_SHARING_VIOLATION
                for _ in range(10):
                    if not self._lstat_same_inode(
                        artifact_path, st_initial.st_dev, st_initial.st_ino
                    ):
                        return False
                    time.sleep(0.01)
            raise ModelStorageError(
                f"Failed to open artifact '{final_filename}' for handle-bound deletion (WinError {err})."
            )

        try:
            info = _WIN32_BY_HANDLE_FILE_INFORMATION()
            if not _WIN32_KERNEL32.GetFileInformationByHandle(
                wintypes.HANDLE(h_file), ctypes.byref(info)
            ):
                err = ctypes.get_last_error()
                raise ModelStorageError(
                    f"Failed to query file handle information for '{final_filename}' (WinError {err})."
                )

            if info.dwFileAttributes & (
                _FILE_ATTRIBUTE_REPARSE_POINT | _WIN32_FILE_ATTRIBUTE_DIRECTORY
            ):
                raise StorageSecurityError(
                    f"Refusing to delete symlink, reparse point, or directory '{final_filename}'."
                )

            h_dev = int(info.dwVolumeSerialNumber)
            h_ino = (int(info.nFileIndexHigh) << 32) | int(info.nFileIndexLow)
            h_size = (int(info.nFileSizeHigh) << 32) | int(info.nFileSizeLow)

            if (h_dev, h_ino, h_size) != (
                st_initial.st_dev,
                st_initial.st_ino,
                st_initial.st_size,
            ):
                if expected_checksum is not None:
                    logger.info(
                        "Skipping stale artifact deletion for '%s': file identity changed before handle open.",
                        final_filename,
                    )
                    return False
                raise StorageSecurityError(
                    f"TOCTOU file replacement detected while opening '{final_filename}' for deletion."
                )

            if expected_checksum is not None:
                if h_size <= 0:
                    raise ArtifactIntegrityError(
                        f"Artifact '{final_filename}' is empty (0 bytes)."
                    )
                hasher = hashlib.sha256()
                remaining = h_size
                buf = ctypes.create_string_buffer(_HASH_CHUNK_SIZE)
                bytes_read = wintypes.DWORD(0)
                while remaining > 0:
                    to_read = min(_HASH_CHUNK_SIZE, remaining)
                    ok_read = _WIN32_KERNEL32.ReadFile(
                        wintypes.HANDLE(h_file),
                        buf,
                        to_read,
                        ctypes.byref(bytes_read),
                        None,
                    )
                    if not ok_read or bytes_read.value == 0:
                        raise ArtifactIntegrityError(
                            f"Failed to read artifact '{final_filename}' from bound handle during checksum verification."
                        )
                    hasher.update(buf.raw[: bytes_read.value])
                    remaining -= bytes_read.value

                actual_checksum = hasher.hexdigest()
                if not hmac.compare_digest(actual_checksum, expected_checksum):
                    logger.info(
                        "Skipping stale artifact deletion for '%s': expected generation %s, found %s.",
                        final_filename,
                        expected_checksum[:12],
                        actual_checksum[:12],
                    )
                    return False

                # Re-verify path identity via lstat after reading checksum
                try:
                    st_after = os.lstat(artifact_path)
                except FileNotFoundError:
                    return False
                if (
                    _is_symlink_or_reparse_point(st_after)
                    or not stat.S_ISREG(st_after.st_mode)
                ):
                    raise StorageSecurityError(
                        f"Refusing to delete symlink, reparse point, or non-regular entry '{final_filename}'."
                    )
                if (st_after.st_dev, st_after.st_ino, st_after.st_size) != (
                    st_initial.st_dev,
                    st_initial.st_ino,
                    st_initial.st_size,
                ):
                    logger.info(
                        "Skipping stale artifact deletion for '%s': file was replaced with newer generation (inode/identity changed).",
                        final_filename,
                    )
                    return False

            # Deterministic multiprocess testing hooks:
            # Invoked immediately AFTER all stat / lstat / checksum verifications
            # and immediately BEFORE the kernel deletion syscall.
            if _test_pause_after_verify is not None:
                _test_pause_after_verify()
            if _test_pause_before_unlink is not None:
                _test_pause_before_unlink()

            # Execute handle-bound deletion directly on `h_file` (zero pathname resolution).
            disp_ex = _WIN32_FILE_DISPOSITION_INFO_EX(
                Flags=_WIN32_FILE_DISPOSITION_DELETE_POSIX
            )
            ok_del = _WIN32_KERNEL32.SetFileInformationByHandle(
                wintypes.HANDLE(h_file),
                _WIN32_FILE_DISPOSITION_INFO_EX_CLASS,
                ctypes.byref(disp_ex),
                ctypes.sizeof(disp_ex),
            )
            if not ok_del:
                err = ctypes.get_last_error()
                if err in (50, 87):  # ERROR_NOT_SUPPORTED, ERROR_INVALID_PARAMETER
                    disp_legacy = _WIN32_FILE_DISPOSITION_INFO(DeleteFile=True)
                    ok_del = _WIN32_KERNEL32.SetFileInformationByHandle(
                        wintypes.HANDLE(h_file),
                        _WIN32_FILE_DISPOSITION_INFO_CLASS,
                        ctypes.byref(disp_legacy),
                        ctypes.sizeof(disp_legacy),
                    )
                    if not ok_del:
                        err = ctypes.get_last_error()

                if not ok_del:
                    info_now = _WIN32_BY_HANDLE_FILE_INFORMATION()
                    got_now = _WIN32_KERNEL32.GetFileInformationByHandle(
                        wintypes.HANDLE(h_file), ctypes.byref(info_now)
                    )
                    # If another process already unlinked this exact file object (nNumberOfLinks == 0)
                    # or replaced `artifact_path` with a different inode, our target generation is already
                    # unlinked from the directory namespace and any newer generation at `artifact_path`
                    # remains completely untouched.
                    if err in (2, 5, 32):
                        if (got_now and info_now.nNumberOfLinks == 0) or not self._lstat_same_inode(
                            artifact_path, st_initial.st_dev, st_initial.st_ino
                        ):
                            return False
                        for _ in range(10):
                            if not self._lstat_same_inode(
                                artifact_path, st_initial.st_dev, st_initial.st_ino
                            ):
                                return False
                            time.sleep(0.01)
                    raise ModelStorageError(
                        f"Failed to delete model artifact '{final_filename}' via handle disposition (WinError {err})."
                    )
        finally:
            _WIN32_KERNEL32.CloseHandle(wintypes.HANDLE(h_file))

        # Authoritative post-deletion verification: ensure the deleted generation's inode
        # is no longer linked at `artifact_path` (while allowing a newer generation with a
        # distinct inode to exist if published concurrently).
        if self._lstat_same_inode(artifact_path, st_initial.st_dev, st_initial.st_ino):
            raise ModelStorageError(
                f"Deletion verification failed: '{final_filename}' still detected on disk via lstat."
            )
        return True

    def _delete_dataset_dir_windows_safe(
        self,
        user_uuid: str,
        dataset_uuid: str,
        *,
        only_if_empty: bool = False,
    ) -> bool:
        dataset_dir = self._resolve_verified_dataset_dir_windows(
            user_uuid, dataset_uuid, create=False
        )
        if dataset_dir is None:
            return False

        try:
            dir_lstat_before = os.lstat(dataset_dir)
        except FileNotFoundError:
            return False
        if _is_symlink_or_reparse_point(dir_lstat_before) or not stat.S_ISDIR(
            dir_lstat_before.st_mode
        ):
            raise StorageSecurityError(
                f"Refusing to delete non-directory or reparse point '{dataset_dir.name}'."
            )

        entry_paths = []
        try:
            with os.scandir(dataset_dir) as it:
                for entry in it:
                    entry_paths.append(Path(entry.path))
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ModelStorageError(
                f"Failed to scan dataset model directory '{dataset_dir.name}': {exc}"
            ) from exc

        if only_if_empty and entry_paths:
            return False

        # Pass 1: Verify every entry via no-follow lstat before unlinking anything
        for entry_path in entry_paths:
            try:
                st = os.lstat(entry_path)
            except FileNotFoundError:
                continue
            if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
                raise StorageSecurityError(
                    f"Refusing to delete dataset model directory containing symlink, "
                    f"reparse point, or non-regular entry '{entry_path.name}'."
                )
            self._verify_containment(entry_path)

        # Pass 2: Unlink each verified regular file and verify its absence via lstat
        for entry_path in entry_paths:
            try:
                st = os.lstat(entry_path)
            except FileNotFoundError:
                continue
            if _is_symlink_or_reparse_point(st) or not stat.S_ISREG(st.st_mode):
                raise StorageSecurityError(
                    f"TOCTOU entry replacement detected during cleanup at '{entry_path.name}'."
                )
            try:
                os.unlink(str(entry_path))
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise ModelStorageError(
                    f"Failed to delete model artifact '{entry_path.name}': {exc}"
                ) from exc
            if self._lstat_exists(entry_path):
                raise ModelStorageError(
                    f"Deletion verification failed: '{entry_path.name}' still detected via lstat."
                )

        # Re-verify dataset_dir identity before rmdir
        try:
            dir_lstat_after = os.lstat(dataset_dir)
        except FileNotFoundError:
            return False

        if (
            _is_symlink_or_reparse_point(dir_lstat_after)
            or not stat.S_ISDIR(dir_lstat_after.st_mode)
            or (dir_lstat_after.st_dev, dir_lstat_after.st_ino)
            != (dir_lstat_before.st_dev, dir_lstat_before.st_ino)
        ):
            raise StorageSecurityError(
                f"TOCTOU directory replacement detected on '{dataset_dir.name}' before rmdir."
            )

        try:
            os.rmdir(str(dataset_dir))
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ModelStorageError(
                f"Failed to remove dataset model directory '{dataset_dir.name}': {exc}"
            ) from exc

        if self._lstat_exists(dataset_dir):
            raise ModelStorageError(
                f"Directory deletion verification failed: '{dataset_dir.name}' still detected via lstat."
            )
        return True


import sys as _sys

if __name__ in _sys.modules:
    _sys.modules["services.ml.model_storage"] = _sys.modules[__name__]
    _sys.modules["backend.services.ml.model_storage"] = _sys.modules[__name__]




import re

with open("backend/dataset_manager.py", "r", encoding="utf-8") as f:
    text = f.read()

text_lf = text.replace("\r\n", "\n")

# 1. Update BaseStorageEngine docstrings
old_base = '''    @abc.abstractmethod
    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id, enforcing user_id if provided."""
        pass

    @abc.abstractmethod
    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id, enforcing user_id if provided."""
        pass

    @abc.abstractmethod
    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete stored dataset by dataset_id, scoped to user_id if provided."""
        pass

    @abc.abstractmethod
    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage, scoped to user_id if provided."""
        pass

    @abc.abstractmethod
    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs, filtered by user_id if provided."""
        pass'''

new_base = '''    @abc.abstractmethod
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
        pass'''

assert old_base in text_lf, "old_base not found"
text_lf = text_lf.replace(old_base, new_base)

# 2. Replace InMemoryStorageEngine
old_in_memory = '''class InMemoryStorageEngine(BaseStorageEngine):
    """Thread-safe in-memory storage engine with user ownership isolation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, pd.DataFrame] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}

    def store(self, dataset_id: str, df: pd.DataFrame, metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        effective_user_id = user_id or metadata.get("user_id")
        if effective_user_id is not None:
            metadata["user_id"] = str(effective_user_id)
        with self._lock:
            self._data[dataset_id] = df
            self._metadata[dataset_id] = metadata

    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        with self._lock:
            if user_id is not None:
                meta = self._metadata.get(dataset_id)
                if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != str(user_id):
                    return None
            return self._data.get(dataset_id)

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if user_id is not None:
                meta = self._metadata.get(dataset_id)
                if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != str(user_id):
                    return None
            return self._metadata.get(dataset_id)

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        with self._lock:
            if user_id is not None:
                meta = self._metadata.get(dataset_id)
                if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != str(user_id):
                    return False
            if dataset_id in self._data:
                self._metadata.pop(dataset_id, None)
                self._data.pop(dataset_id, None)
                return True
            return False

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        with self._lock:
            if user_id is not None:
                meta = self._metadata.get(dataset_id)
                if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != str(user_id):
                    return False
            return dataset_id in self._data

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        with self._lock:
            if user_id is not None:
                return [
                    ds_id for ds_id, meta in self._metadata.items()
                    if meta.get("user_id") is not None and str(meta.get("user_id")) == str(user_id)
                ]
            return list(self._data.keys())'''

new_in_memory = '''class InMemoryStorageEngine(BaseStorageEngine):
    """Thread-safe in-memory storage engine with user ownership isolation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, pd.DataFrame] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}

    def store(self, dataset_id: str, df: pd.DataFrame, metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        effective_user_id = user_id or metadata.get("user_id")
        if effective_user_id is not None:
            clean_user = _validate_safe_identifier(str(effective_user_id).strip(), "user_id")
            metadata["user_id"] = clean_user
        with self._lock:
            self._data[dataset_id] = df
            self._metadata[dataset_id] = metadata

    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        clean_user = str(user_id).strip()
        with self._lock:
            meta = self._metadata.get(dataset_id)
            if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != clean_user:
                return None
            return self._data.get(dataset_id)

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        clean_user = str(user_id).strip()
        with self._lock:
            meta = self._metadata.get(dataset_id)
            if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != clean_user:
                return None
            return dict(meta)

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete stored dataset by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        clean_user = str(user_id).strip()
        with self._lock:
            meta = self._metadata.get(dataset_id)
            if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != clean_user:
                return False
            self._metadata.pop(dataset_id, None)
            self._data.pop(dataset_id, None)
            return True

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        clean_user = str(user_id).strip()
        with self._lock:
            meta = self._metadata.get(dataset_id)
            if not meta or meta.get("user_id") is None or str(meta.get("user_id")) != clean_user:
                return False
            return dataset_id in self._data

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs for user_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return []
        clean_user = str(user_id).strip()
        with self._lock:
            return [
                ds_id for ds_id, meta in self._metadata.items()
                if meta.get("user_id") is not None and str(meta.get("user_id")) == clean_user
            ]

    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

    def count_total_datasets_internal(self) -> int:
        """Internal telemetry method returning total count of loaded datasets without exposing IDs or data."""
        with self._lock:
            return len(self._data)

    def get_unowned_quarantined_dataset_internal(self, dataset_id: str) -> Optional[pd.DataFrame]:
        """Privileged internal maintenance method to retrieve unowned legacy resources only.
        
        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        with self._lock:
            meta = self._metadata.get(dataset_id)
            if not meta or meta.get("user_id") is not None:
                return None
            return self._data.get(dataset_id)

    def _internal_purge_all(self) -> None:
        """Privileged internal test fixture reset method."""
        with self._lock:
            self._data.clear()
            self._metadata.clear()'''

assert old_in_memory in text_lf, "old_in_memory not found"
text_lf = text_lf.replace(old_in_memory, new_in_memory)

# 3. Replace DiskStorageEngine methods (get, get_metadata, delete, exists, list_ids)
old_disk_methods = '''    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        with self._lock:
            if user_id is not None:
                p = self._df_path(dataset_id, user_id=user_id)
                meta_p = self._meta_path(dataset_id, user_id=user_id)
                if p.is_file() and meta_p.is_file():
                    try:
                        return pd.read_parquet(p)
                    except Exception as e:
                        logger.error("Failed to read dataset '%s' from disk: %s", dataset_id, e)
                        return None
                # Check root directory for legacy/quarantine fallback with owner verification
                root_meta_p = self._meta_path(dataset_id, user_id=None)
                if root_meta_p.is_file():
                    try:
                        with open(root_meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        root_owner = meta.get("user_id")
                        if root_owner is not None and str(root_owner) == str(user_id):
                            root_df_p = self._df_path(dataset_id, user_id=None)
                            if root_df_p.is_file():
                                return pd.read_parquet(root_df_p)
                    except Exception:
                        pass
                return None
            else:
                p = self._df_path(dataset_id, user_id=None)
                if not p.is_file():
                    for user_dir in self.storage_dir.iterdir():
                        if user_dir.is_dir() and not user_dir.name.startswith("."):
                            cand = user_dir / f"{dataset_id}.parquet"
                            if cand.is_file():
                                p = cand
                                break
                if not p.is_file():
                    return None
                try:
                    return pd.read_parquet(p)
                except Exception as e:
                    logger.error("Failed to read dataset '%s' from disk: %s", dataset_id, e)
                    return None

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if user_id is not None:
                meta_p = self._meta_path(dataset_id, user_id=user_id)
                if meta_p.is_file():
                    try:
                        with open(meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        meta_owner = meta.get("user_id")
                        if meta_owner is not None and str(meta_owner) == str(user_id):
                            return meta
                    except Exception as e:
                        logger.error("Failed to read metadata for '%s' from disk: %s", dataset_id, e)
                        return None
                root_meta_p = self._meta_path(dataset_id, user_id=None)
                if root_meta_p.is_file():
                    try:
                        with open(root_meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        root_owner = meta.get("user_id")
                        if root_owner is not None and str(root_owner) == str(user_id):
                            return meta
                    except Exception:
                        pass
                return None
            else:
                p = self._meta_path(dataset_id, user_id=None)
                if not p.is_file():
                    for user_dir in self.storage_dir.iterdir():
                        if user_dir.is_dir() and not user_dir.name.startswith("."):
                            cand = user_dir / f"{dataset_id}.meta.json"
                            if cand.is_file():
                                p = cand
                                break
                if not p.is_file():
                    return None
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception as e:
                    logger.error("Failed to read metadata for '%s' from disk: %s", dataset_id, e)
                    return None

    def delete(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        with self._lock:
            existed = False
            if user_id is not None:
                df_p = self._df_path(dataset_id, user_id=user_id)
                meta_p = self._meta_path(dataset_id, user_id=user_id)
                if df_p.is_file():
                    df_p.unlink()
                    existed = True
                if meta_p.is_file():
                    meta_p.unlink()
                    existed = True
                # Also check root if owned by user
                root_meta_p = self._meta_path(dataset_id, user_id=None)
                if root_meta_p.is_file():
                    try:
                        with open(root_meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        root_owner = meta.get("user_id")
                        if root_owner is not None and str(root_owner) == str(user_id):
                            root_meta_p.unlink()
                            root_df_p = self._df_path(dataset_id, user_id=None)
                            if root_df_p.is_file():
                                root_df_p.unlink()
                            existed = True
                    except Exception:
                        pass
                return existed
            else:
                df_p = self._df_path(dataset_id, user_id=None)
                meta_p = self._meta_path(dataset_id, user_id=None)
                if df_p.is_file():
                    df_p.unlink()
                    existed = True
                if meta_p.is_file():
                    meta_p.unlink()
                    existed = True
                for user_dir in self.storage_dir.iterdir():
                    if user_dir.is_dir() and not user_dir.name.startswith("."):
                        c_df = user_dir / f"{dataset_id}.parquet"
                        c_meta = user_dir / f"{dataset_id}.meta.json"
                        if c_df.is_file():
                            c_df.unlink()
                            existed = True
                        if c_meta.is_file():
                            c_meta.unlink()
                            existed = True
                return existed

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        with self._lock:
            if user_id is not None:
                p = self._df_path(dataset_id, user_id=user_id)
                meta_p = self._meta_path(dataset_id, user_id=user_id)
                if p.is_file() and meta_p.is_file():
                    return True
                root_meta_p = self._meta_path(dataset_id, user_id=None)
                if root_meta_p.is_file():
                    try:
                        with open(root_meta_p, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        root_owner = meta.get("user_id")
                        if root_owner is not None and str(root_owner) == str(user_id):
                            return self._df_path(dataset_id, user_id=None).is_file()
                    except Exception:
                        pass
                return False
            root_ok = self._df_path(dataset_id, user_id=None).is_file() and self._meta_path(dataset_id, user_id=None).is_file()
            if root_ok:
                return True
            for user_dir in self.storage_dir.iterdir():
                if user_dir.is_dir() and not user_dir.name.startswith("."):
                    if (user_dir / f"{dataset_id}.parquet").is_file() and (user_dir / f"{dataset_id}.meta.json").is_file():
                        return True
            return False

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        with self._lock:
            active_ids = []
            if user_id is not None:
                clean_user = _validate_safe_identifier(str(user_id), "user_id")
                user_dir = self.storage_dir / clean_user
                if user_dir.is_dir():
                    for p in user_dir.glob("*.parquet"):
                        if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                            continue
                        ds_id = p.stem
                        if (user_dir / f"{ds_id}.meta.json").is_file():
                            active_ids.append(ds_id)
                return active_ids
            for p in self.storage_dir.glob("*.parquet"):
                if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                    continue
                dataset_id = p.stem
                if (self.storage_dir / f"{dataset_id}.meta.json").is_file():
                    active_ids.append(dataset_id)
            for user_dir in self.storage_dir.iterdir():
                if user_dir.is_dir() and not user_dir.name.startswith("."):
                    for p in user_dir.glob("*.parquet"):
                        if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                            continue
                        ds_id = p.stem
                        if (user_dir / f"{ds_id}.meta.json").is_file() and ds_id not in active_ids:
                            active_ids.append(ds_id)
            return active_ids'''

new_disk_methods = '''    def get(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve stored dataset DataFrame by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        clean_user = _validate_safe_identifier(str(user_id).strip(), "user_id")
        with self._lock:
            p = self._df_path(dataset_id, user_id=clean_user)
            meta_p = self._meta_path(dataset_id, user_id=clean_user)
            if p.is_file() and meta_p.is_file():
                try:
                    return pd.read_parquet(p)
                except Exception as e:
                    logger.error("Failed to read dataset '%s' from disk: %s", dataset_id, e)
                    return None
            # Check root directory for legacy/quarantine fallback with owner verification
            root_meta_p = self._meta_path(dataset_id, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        root_df_p = self._df_path(dataset_id, user_id=None)
                        if root_df_p.is_file():
                            return pd.read_parquet(root_df_p)
                except Exception:
                    pass
            return None

    def get_metadata(self, dataset_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve stored metadata by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        clean_user = _validate_safe_identifier(str(user_id).strip(), "user_id")
        with self._lock:
            meta_p = self._meta_path(dataset_id, user_id=clean_user)
            if meta_p.is_file():
                try:
                    with open(meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    meta_owner = meta.get("user_id")
                    if meta_owner is not None and str(meta_owner) == clean_user:
                        return meta
                except Exception as e:
                    logger.error("Failed to read metadata for '%s' from disk: %s", dataset_id, e)
                    return None
            root_meta_p = self._meta_path(dataset_id, user_id=None)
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
        """Delete stored dataset by dataset_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        clean_user = _validate_safe_identifier(str(user_id).strip(), "user_id")
        with self._lock:
            existed = False
            df_p = self._df_path(dataset_id, user_id=clean_user)
            meta_p = self._meta_path(dataset_id, user_id=clean_user)
            if df_p.is_file():
                df_p.unlink()
                existed = True
            if meta_p.is_file():
                meta_p.unlink()
                existed = True
            # Also check root if owned by user
            root_meta_p = self._meta_path(dataset_id, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        root_meta_p.unlink()
                        root_df_p = self._df_path(dataset_id, user_id=None)
                        if root_df_p.is_file():
                            root_df_p.unlink()
                        existed = True
                except Exception:
                    pass
            return existed

    def exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset_id exists in storage. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        clean_user = _validate_safe_identifier(str(user_id).strip(), "user_id")
        with self._lock:
            p = self._df_path(dataset_id, user_id=clean_user)
            meta_p = self._meta_path(dataset_id, user_id=clean_user)
            if p.is_file() and meta_p.is_file():
                return True
            root_meta_p = self._meta_path(dataset_id, user_id=None)
            if root_meta_p.is_file():
                try:
                    with open(root_meta_p, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    root_owner = meta.get("user_id")
                    if root_owner is not None and str(root_owner) == clean_user:
                        return self._df_path(dataset_id, user_id=None).is_file()
                except Exception:
                    pass
            return False

    def list_ids(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs for user_id. Fails closed if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return []
        clean_user = _validate_safe_identifier(str(user_id).strip(), "user_id")
        with self._lock:
            active_ids = []
            user_dir = self.storage_dir / clean_user
            if user_dir.is_dir():
                for p in user_dir.glob("*.parquet"):
                    if p.name.startswith(".") or ".tmp_" in p.name or ".bak_" in p.name:
                        continue
                    ds_id = p.stem
                    if (user_dir / f"{ds_id}.meta.json").is_file():
                        active_ids.append(ds_id)
            return active_ids

    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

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
        clean_ds = _validate_safe_identifier(dataset_id, "dataset_id")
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

    def _internal_purge_all(self) -> None:
        """Privileged internal test fixture reset method."""
        with self._lock:
            for p in self.storage_dir.glob("*.parquet"):
                p.unlink(missing_ok=True)
            for p in self.storage_dir.glob("*.meta.json"):
                p.unlink(missing_ok=True)
            for d in self.storage_dir.iterdir():
                if d.is_dir() and not d.name.startswith("."):
                    shutil.rmtree(d, ignore_errors=True)'''

assert old_disk_methods in text_lf, "old_disk_methods not found"
text_lf = text_lf.replace(old_disk_methods, new_disk_methods)

# 4. Replace DatasetManager methods
old_dm_methods = '''    def update_indexing_status(self, dataset_id: str, status: str, user_id: Optional[str] = None) -> None:
        """Update the indexing status of a dataset (PENDING, PROCESSING, READY, FAILED)."""
        meta = self.get_metadata(dataset_id, user_id=user_id)
        if meta is not None:
            meta["indexing_status"] = status
            df = self.get_dataset(dataset_id, user_id=user_id)
            if df is not None:
                self._engine.store(dataset_id, df, meta, user_id=user_id)
            logger.info("Dataset '%s' indexing status updated to %s (user: %s)", dataset_id, status, user_id)

    def update_rag_metadata(self, dataset_id: str, rag_metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        """Update RAG specific metadata for a dataset."""
        meta = self.get_metadata(dataset_id, user_id=user_id)
        if meta is not None:
            meta.update(rag_metadata)
            df = self.get_dataset(dataset_id, user_id=user_id)
            if df is not None:
                self._engine.store(dataset_id, df, meta, user_id=user_id)
            logger.info("Dataset '%s' RAG metadata updated: %s (user: %s)", dataset_id, list(rag_metadata.keys()), user_id)

    def get_dataset(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve dataset DataFrame by dataset_id, enforcing user_id if provided."""
        return self._engine.get(dataset_id_or_filename, user_id=user_id)

    def get_metadata(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve dataset metadata by dataset_id, enforcing user_id if provided."""
        return self._engine.get_metadata(dataset_id_or_filename, user_id=user_id)

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Remove dataset by dataset_id, purging primary storage, context cache, and vector store."""
        res = self._engine.delete(dataset_id, user_id=user_id)
        try:
            from api_helpers import invalidate_dataset_context
            invalidate_dataset_context(dataset_id, user_id=user_id)
        except Exception as e:
            logger.warning("Failed to invalidate dataset context for '%s': %s", dataset_id, e)

        try:
            vs = self._vector_store
            if vs is None:
                try:
                    from backend.services.data.vector_store import get_vector_store
                except ImportError:
                    from services.data.vector_store import get_vector_store
                vs = get_vector_store()
            if vs is not None:
                if user_id is not None:
                    vs.delete_dataset(dataset_id, user_id=user_id)
                else:
                    vs.delete_dataset(dataset_id)
        except Exception as e:
            logger.error(
                "Partial cleanup failure: dataset '%s' deleted from primary storage, but vector cleanup encountered an error: %s",
                dataset_id,
                e,
            )

        return res

    def exists(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset exists by dataset_id, enforcing user_id if provided."""
        return self._engine.exists(dataset_id_or_filename, user_id=user_id)

    def list_datasets(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs, filtered by user_id if provided."""
        return self._engine.list_ids(user_id=user_id)'''

new_dm_methods = '''    def update_indexing_status(self, dataset_id: str, status: str, user_id: Optional[str] = None) -> None:
        """Update the indexing status of a dataset (PENDING, PROCESSING, READY, FAILED). Fails closed without user_id."""
        if not user_id or not str(user_id).strip():
            logger.warning("Attempted update_indexing_status for '%s' without valid user_id context; rejecting.", dataset_id)
            return
        meta = self.get_metadata(dataset_id, user_id=user_id)
        if meta is not None:
            meta["indexing_status"] = status
            df = self.get_dataset(dataset_id, user_id=user_id)
            if df is not None:
                self._engine.store(dataset_id, df, meta, user_id=user_id)
            logger.info("Dataset '%s' indexing status updated to %s (user: %s)", dataset_id, status, user_id)

    def update_rag_metadata(self, dataset_id: str, rag_metadata: Dict[str, Any], user_id: Optional[str] = None) -> None:
        """Update RAG specific metadata for a dataset. Fails closed without user_id."""
        if not user_id or not str(user_id).strip():
            logger.warning("Attempted update_rag_metadata for '%s' without valid user_id context; rejecting.", dataset_id)
            return
        meta = self.get_metadata(dataset_id, user_id=user_id)
        if meta is not None:
            meta.update(rag_metadata)
            df = self.get_dataset(dataset_id, user_id=user_id)
            if df is not None:
                self._engine.store(dataset_id, df, meta, user_id=user_id)
            logger.info("Dataset '%s' RAG metadata updated: %s (user: %s)", dataset_id, list(rag_metadata.keys()), user_id)

    def get_dataset(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Retrieve dataset DataFrame by dataset_id, scoped to user_id. Fails closed (returns None) if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        return self._engine.get(dataset_id_or_filename, user_id=str(user_id).strip())

    def get_metadata(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieve dataset metadata by dataset_id, scoped to user_id. Fails closed (returns None) if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return None
        return self._engine.get_metadata(dataset_id_or_filename, user_id=str(user_id).strip())

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Remove dataset by dataset_id, scoped to user_id. Fails closed (returns False) if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        clean_user = str(user_id).strip()
        res = self._engine.delete(dataset_id, user_id=clean_user)
        try:
            from api_helpers import invalidate_dataset_context
            invalidate_dataset_context(dataset_id, user_id=clean_user)
        except Exception as e:
            logger.warning("Failed to invalidate dataset context for '%s': %s", dataset_id, e)

        try:
            vs = self._vector_store
            if vs is None:
                try:
                    from backend.services.data.vector_store import get_vector_store
                except ImportError:
                    from services.data.vector_store import get_vector_store
                vs = get_vector_store()
            if vs is not None:
                vs.delete_dataset(dataset_id, user_id=clean_user)
        except Exception as e:
            logger.error(
                "Partial cleanup failure: dataset '%s' deleted from primary storage, but vector cleanup encountered an error: %s",
                dataset_id,
                e,
            )

        return res

    def exists(self, dataset_id_or_filename: str, user_id: Optional[str] = None) -> bool:
        """Check if dataset exists by dataset_id, scoped to user_id. Fails closed (returns False) if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return False
        return self._engine.exists(dataset_id_or_filename, user_id=str(user_id).strip())

    def list_datasets(self, user_id: Optional[str] = None) -> List[str]:
        """List stored dataset IDs, scoped to user_id. Fails closed (returns empty list) if user_id is missing or invalid."""
        if not user_id or not str(user_id).strip():
            return []
        return self._engine.list_ids(user_id=str(user_id).strip())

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

    def _internal_purge_all_for_testing(self) -> None:
        """Privileged internal test fixture reset method."""
        if hasattr(self._engine, "_internal_purge_all"):
            self._engine._internal_purge_all()
        if self._vector_store and hasattr(self._vector_store, "reset_for_testing"):
            try:
                self._vector_store.reset_for_testing()
            except Exception:
                pass'''

assert old_dm_methods in text_lf, "old_dm_methods not found"
text_lf = text_lf.replace(old_dm_methods, new_dm_methods)

with open("backend/dataset_manager.py", "w", encoding="utf-8", newline="\r\n") as f:
    f.write(text_lf)

print("backend/dataset_manager.py successfully updated to fail-closed!")


with open('backend/dataset_manager.py', 'r', encoding='utf-8') as f:
    text = f.read()

text_lf = text.replace('\r\n', '\n')

# The bad section in InMemoryStorageEngine
bad_inmem = '''    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only.
        
        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        with self._lock:
            return [
                ds_id for ds_id, meta in self._metadata.items()
                if meta.get("user_id") is None
            ]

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
            return unowned_ids'''

good_inmem = '''    def list_unowned_quarantined_datasets_internal(self) -> List[str]:
        """Privileged internal maintenance method to list unowned legacy resources only.
        
        Strictly rejects any dataset that possesses an authoritative user_id owner.
        """
        with self._lock:
            return [
                ds_id for ds_id, meta in self._metadata.items()
                if meta.get("user_id") is None
            ]'''

# The section in DiskStorageEngine where list_unowned_quarantined_datasets_internal should be added
disk_target = '''    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

    def count_total_datasets_internal(self) -> int:'''

disk_replacement = '''    # --- Privileged internal maintenance operations (isolated from tenant API routes) ---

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

    def count_total_datasets_internal(self) -> int:'''

assert bad_inmem in text_lf, 'bad_inmem not found'
assert disk_target in text_lf, 'disk_target not found'

text_lf = text_lf.replace(bad_inmem, good_inmem, 1)
text_lf = text_lf.replace(disk_target, disk_replacement, 1)

with open('backend/dataset_manager.py', 'w', encoding='utf-8', newline='\n') as f:
    f.write(text_lf)

print('Corrected list_unowned_quarantined_datasets_internal in both engines successfully!')

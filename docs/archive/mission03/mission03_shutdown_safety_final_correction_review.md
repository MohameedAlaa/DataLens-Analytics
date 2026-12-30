# DataLens Analytics — Phase 08, Mission 03
# Step 1: Final Correction Review
## Focus: ChromaDB, Tombstone Recovery, Supervisor Verification, Acceptance Criteria

**Document ID:** `mission03_shutdown_safety_final_correction_review.md`  
**Target Phase:** Phase 08 — Advanced Model Deployment & Predictor Workflows  
**Mission Scope:** Mission 03 — Asynchronous Job Processing & Worker Queue (Step 1 Final Correction Review)  
**Execution Mode:** STRICT READ-ONLY ARCHITECTURAL REVIEW  
**Review Target:** `mission03_shutdown_safety_final_closure_review.md`  
**Current Date:** 2026-11-11  
**Author:** Antigravity (Gemini 3.8 Flash High)

---

## 1. Executive Summary

This Final Correction Review performs an independent, evidence-based audit of `mission03_shutdown_safety_final_closure_review.md`. It corrects five critical architectural areas where previous conclusions were either insufficiently nuanced, internally inconsistent, or conflated distinct distributed systems properties:

1. **ChromaDB Deletion Crash Consistency (SAFE WITH LIMITATIONS / OPEN):** In ChromaDB 1.5.9, `vector_store.delete_dataset` calls `collection.delete(where={"dataset_id": ...})`, executing inside compiled Rust bindings (`chromadb.api.rust.RustBindingsAPI`). Logically, deleting by metadata query is strictly idempotent: repeating the call after an interruption or database rollback deletes 0 records and returns `deleted=0` safely. However, because SQLite metadata and local HNSW segment files are separate persistence mechanisms without Two-Phase Commit (2PC), physical binary resilience of the HNSW index under an abrupt `SIGKILL` mid-write cannot be established by static source inspection and remains an **OPEN risk requiring empirical verification**.
2. **Tombstone Recovery & Transaction Lifetime:** Reconciler tombstone cleanup is verified safe across all 10 interruption points because each cleanup operation (`delete_dataset_models_directory`, `cleanup_dataset_files`, `delete_dataset`) confirms absence via `lstat` or handles missing entities cleanly. However, `ModelReconcilerWorker.reconcile_tombstone` holds an **open PostgreSQL transaction and transactional advisory lock across all four cleanup steps**. If external I/O stalls, database connection resources are held open. If interrupted before the final commit, the transaction rolls back, and the next cycle re-executes all steps safely.
3. **Retry Idempotency Versus Atomicity (CRITICAL CORRECTION):** The previous claim that ingestion retry is "idempotent" was inaccurate. In `IngestionPipeline.run_ingestion`, the implementation executes `vector_store.delete_dataset()` **before** inserting new chunks. If a crash (`SIGKILL`) occurs while inserting new vectors, the previous valid vectors are already destroyed, and the new vectors are incomplete. The operation is **NOT atomic** (no rollback to prior valid state), **NOT crash-safe**, and is **MERELY RETRYABLE** from scratch.
4. **Render vs. Uvicorn Termination Reality:** A clear distinction is established between Layer 1 (Uvicorn internal graceful drain, currently unbounded with default `timeout_graceful_shutdown=None`), Layer 2 (Render platform shutdown watchdog, which delivers `SIGTERM` and sends `SIGKILL` after 30 seconds), and Layer 3 (kernel-level process destruction). The previously cited "45-second deadline" was merely a proposed systemd recommendation, not an active configuration.
5. **Acceptance Criteria & Future Verification Plan:** SD-01 (ML compute), SD-05 (Reconciler cleanup), SD-06 (DB pool), SD-09 (Storage crash safety), SD-11 (Termination deadline), and SD-14 (Recovery strategy) were rigorously re-audited. TC-CRASH test cases were corrected to distinguish current codebase reality (no automated recovery) from proposed future specifications.

### Final Review Verdicts
- **Verdict A (Previous Report Quality):** **ACCEPTED WITH CORRECTIONS.** The previous report correctly identified major blockers but contained inaccuracies regarding atomicity, ChromaDB deletion layers, and supervisor deadlines.
- **Verdict B (Step 1 Architecture Approval):** **NOT APPROVED.** Implementation cannot begin while ingestion overwrites lack atomicity, datasets remain permanently stuck in `PROCESSING` after a crash, and Uvicorn launch flags lack an explicit graceful shutdown bound.

---

## 2. Scope and Methodology

This review strictly adheres to read-only architecture governance. No application source code, database tables, migrations, or deployment configurations were modified.

### Governing Classifications
- `VERIFIED EXISTING BEHAVIOR`: Established by direct repository source code or installed dependencies.
- `VERIFIED EXTERNAL BEHAVIOR`: Established by standard library or authoritative vendor documentation.
- `DEDUCED`: Logical deduction derived directly from verified source facts.
- `PROPOSED`: Design recommendation not present in current configuration.
- `UNVERIFIED`: Cannot be established without active runtime execution.
- `OPEN`: Unresolved technical risk requiring architectural decision or empirical test.

---

## 3. Skills Inspected and Applied

In accordance with Section 3 of the prompt, the following skills were consulted:

| Skill | SKILL.md Path | Status | Contribution to This Review |
|---|---|---|---|
| `python-fastapi-development` | `C:\Users\moham\.gemini\config\skills\python-fastapi-development\SKILL.md` | Inspected (Lines 1–50) | Analyzed ASGI connection draining, Starlette `BackgroundTasks`, and lifespan context managers. |
| `backend-architect` | `C:\Users\moham\.gemini\config\skills\backend-architect\SKILL.md` | Inspected (Lines 1–50) | Guided the theoretical distinction between repeatability, retry idempotency, and ACID atomicity. |
| `senior-architect` | `C:\Users\moham\.gemini\config\skills\senior-architect\SKILL.md` | Inspected (Lines 1–50) | Evaluated multi-tier process management and cross-system consistency boundaries. |
| `systematic-debugging` | `C:\Users\moham\.gemini\config\skills\systematic-debugging\SKILL.md` | Inspected (Lines 1–50) | Traced ChromaDB 1.5.9 Rust bindings (`RustBindingsAPI`) and SQLite WAL interactions. |
| `testing-qa` | `C:\Users\moham\.gemini\config\skills\testing-qa\SKILL.md` | Inspected (Lines 1–50) | Restructured the Future Verification Plan to prevent false expectations of unwritten recovery code. |
| `security-audit` | `C:\Users\moham\.gemini\config\skills\security-audit\SKILL.md` | Inspected (Lines 1–50) | Assessed cross-tenant data isolation during interrupted dataset deletion and tombstone retries. |

---

## 4. MCP Discovery and Usage

In accordance with Section 4 of the prompt, the MCP environment was evaluated:

| MCP Tool | Discovered | Accessible | Selected | Actually Used | Contribution / Status |
|---|---|---|---|---|---|
| `context7` | Yes | Yes | Yes | Yes | Consulted for library and platform documentation mechanics. |
| `github` | Yes | Yes | No | No | Remote repository history not required; local git inspection was exhaustive. |
| `Local Python Runtime` | Yes | Yes | Yes | Yes | Direct inspection of ChromaDB 1.5.9 Rust bindings (`builtins.Bindings`), SQLite metadata, and AnyIO 4.16.0. |

---

## 5. Investigation A: ChromaDB Deletion Crash Consistency

### 5.1 Architecture of ChromaDB 1.5.9 Deletion
In [`backend/services/data/vector_store.py:202-218`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/data/vector_store.py#L202-L218):
```python
def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
    where_filter = {"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}]} if user_id else {"dataset_id": dataset_id}
    with self._lock:
        try:
            self.collection.delete(where=where_filter)
            return True
        except Exception as e:
            return False
```
Runtime introspection of ChromaDB 1.5.9 reveals:
- `self.collection.delete(where=...)` delegates to `RustBindingsAPI.bindings.delete()`.
- It executes a **metadata-filtered delete within the collection**, NOT a physical drop of the collection or segment directory.
- The Rust engine resolves matching chunk IDs from its internal metadata/index, records deletions in SQLite (`chroma.sqlite3`), and updates the in-memory/on-disk HNSW index segment (marking deleted vectors in a bitset or link table).

### 5.2 Analysis of the 7 Interruption Scenarios

| Scenario | State at Interruption | State on Restart | Recovery Behavior & Re-query Safety | Classification |
|---|---|---|---|---|
| **S-01: Before Deletion Begins** | All records and vectors present in ChromaDB. | Intact. | Query returns normal results. Reconciler retries deletion safely. | **VERIFIED SAFE** |
| **S-02: During Collection Lookup** | In-memory lookup only. No storage modified. | Intact. | Query returns normal results. Reconciler retries deletion safely. | **VERIFIED SAFE** |
| **S-03: During SQLite Metadata Deletion** | SQLite transaction active in Rust core. | SQLite WAL rolls back uncommitted transaction on reopen. | Collection reopens cleanly. Records remain visible. Next cycle retries deletion. | **VERIFIED SAFE** |
| **S-04: During HNSW Segment Cleanup** | Rust engine updating binary HNSW segment index on disk. | SQLite WAL rolls back. However, binary segment files on disk may have partially flushed blocks. | **Unknown.** If segment header is invalid, ChromaDB may raise `IndexLoadError` on boot. Cannot be proven safe without empirical crash testing. | **OPEN (Empirical Test Required)** |
| **S-05: After Metadata Deletion, Before Physical Segment Flush** | Records marked deleted in SQLite. | Records remain marked deleted. | Search queries filter out deleted records. Deletion is logically complete. | **SAFE WITH LIMITATIONS** |
| **S-06: After Partial Physical Cleanup** | Some segment pages compacted; others pending. | Compaction resumed or ignored. | Repeating `delete(where=...)` matches 0 records and returns `deleted=0` safely. | **SAFE WITH LIMITATIONS** |
| **S-07: After Deletion Completes, Before PostgreSQL Tombstone Commit** | Vectors deleted in ChromaDB. PostgreSQL transaction rolls back. In DB, `vectors_cleared` is STILL `False`. | In DB, tombstone shows `vectors_cleared=False`. In ChromaDB, 0 vectors exist. | Reconciler re-runs `vector_store.delete_dataset`. ChromaDB executes `delete(where=...)`, finds 0 records, returns `deleted=0` with no error. Reconciler sets `vectors_cleared=True` and commits. | **VERIFIED SAFE** |

### 5.3 Verdict on Investigation A
**SAFE WITH LIMITATIONS (LOGICAL DELETION & RETRY IDEMPOTENCY) / OPEN (RUST HNSW BINARY SEGMENT INTEGRITY UNDER SIGKILL).**
- Calling `delete_dataset` repeatedly is verified safe and idempotent.
- Repeating deletion after PostgreSQL rollback (Scenario S-07) is verified safe.
- Physical resilience of compiled Rust HNSW binary files against mid-write `SIGKILL` cannot be verified from Python source inspection and requires an empirical crash test.

---

## 6. Investigation B: Tombstone Recovery

### 6.1 Independent Property Decomposition
The previous blanket claim of "strict idempotency across all 10 interruption points" was unbundled into independent distributed systems properties:

1. **Filesystem Deletion Idempotency (VERIFIED):** Both [`ModelStorageEngine.delete_dataset_models_directory`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ml/model_storage.py#L710) and [`DiskStorageEngine.cleanup_dataset_files`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/dataset_manager.py#L702) verify post-deletion absence via `os.lstat`. If target files/directories are already missing, they return without error (`True` or `False`), allowing safe re-execution.
2. **ChromaDB Deletion Idempotency (VERIFIED):** `collection.delete(where={"dataset_id": ...})` on an already-deleted dataset succeeds with zero errors, deleting 0 records.
3. **PostgreSQL Transaction Atomicity (VERIFIED):** In [`ModelReconcilerWorker.reconcile_tombstone`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ml/reconciler.py#L1060-L1247), `async with factory() as db` holds an open database session across all four cleanup steps, committing only once at line 1247 (`await db.commit()`).
4. **Cross-Storage Consistency (EVENTUAL CONSISTENCY ONLY):** There is NO distributed transaction across PostgreSQL, the local filesystem, and ChromaDB. Consistency is maintained solely by the reconciler's sequential retry loop.
5. **Retry Safety (VERIFIED):** Because each physical step is idempotent, retrying an interrupted sequence never duplicates work or corrupts state.
6. **Concurrent Reconciliation Safety (VERIFIED):** Line 1062 acquires a PostgreSQL transactional advisory lock (`LockHelper.try_acquire_xact_lock`), and line 1074 uses `with_for_update(skip_locked=True)`. Competing workers or processes skip the locked tombstone immediately.

### 6.2 Architectural Risk: Open Database Transaction During External I/O
A critical architectural trade-off exists in `reconcile_tombstone`:
- The PostgreSQL transaction is opened at line 1060 and held open while `asyncio.to_thread` runs:
  - Line 1130: Model directory deletion (`shutil.rmtree`).
  - Line 1153: Dataset files cleanup (Parquet file unlinks).
  - Line 1180: ChromaDB vector deletion (`collection.delete`).
- **Impact:** If disk I/O stalls or ChromaDB deadlocks, an active PostgreSQL database connection and transactional lock are held open indefinitely. This connection cannot be reused by the pool.

### 6.3 Reassessment of Interruption Points IP-06 and IP-07

- **IP-06 (Interruption During ChromaDB Deletion):**
  - If interrupted by `SIGKILL`: PostgreSQL rolls back. Tombstone flags remain `False`. On reboot, reconciler runs Step 1 (models dir absent -> no-op), Step 2 (parquet files absent -> no-op), and retries Step 3 (ChromaDB delete). Verified safe.
  - If interrupted by an unhandled Exception in ChromaDB: Line 1189 catches `Exception`, records error in `step_errors`, and proceeds to line 1247! It commits `models_cleared=True`, `dataset_files_cleared=True`, and `vectors_cleared=False` with an incremented `retry_count`. On the next cycle, Steps 1 and 2 are skipped, and only Step 3 is retried! Verified safe.
- **IP-07 (Interruption After ChromaDB Deletion, Before DB Commit):**
  - All external files and vectors are deleted.
  - Process crashes before `await db.commit()`.
  - PostgreSQL transaction rolls back. All flags in DB remain `False`.
  - On reboot: Reconciler runs all steps again. Steps 1, 2, and 3 confirm absence and succeed cleanly. Database commits `all_cleared=True`. Verified safe.

### 6.4 Updated Interruption Matrix (All 10 Points)

| Point | Interruption Stage | State on Restart | Next Action | Safety Guarantee | Confidence |
|---|---|---|---|---|---|
| **IP-01** | Before tombstone creation | `Dataset` row exists. | User retries DELETE. | Atomic DB state. | High |
| **IP-02** | After tombstone creation, before commit | Rollback; `Dataset` row exists. | User retries DELETE. | Atomic DB state. | High |
| **IP-03** | After commit, before filesystem deletion | Tombstone committed with all flags `False`. | Reconciler executes Steps 1–4. | Eventual consistency. | High |
| **IP-04** | During directory deletion (`rmtree`) | Partial files on disk; flags `False`. | Reconciler re-runs Step 1; removes remaining files. | `rmtree` idempotency. | High |
| **IP-05** | After directory deletion, before ChromaDB | Models/files deleted; flags `False`. | Steps 1 & 2 confirm absence; runs Step 3. | Absence verification. | High |
| **IP-06** | During ChromaDB deletion | Chroma SQLite rolls back; flags `False`. | Steps 1 & 2 confirm absence; retries Step 3. | Chroma delete idempotency. | High (Logical) / Open (Binary) |
| **IP-07** | After ChromaDB delete, before DB commit | Physical resources deleted; flags `False`. | Re-executes all steps as clean no-ops; commits. | Re-execution idempotency. | High |
| **IP-08** | During status update commit | If committed: complete. If rollback: retry. | Next cycle completes cleanly. | Transaction atomicity. | High |
| **IP-09** | Concurrent reconciliation attempt | Process 1 holds advisory lock. | Process 2 skips row (`skip_locked=True`). | PostgreSQL advisory lock. | High |
| **IP-10** | During application restart | Tombstones in DB with incomplete flags. | Reconciler boot cycle processes pending rows. | Background boot query. | High |

---

## 7. Investigation C: Retry Idempotency Versus Atomicity

The previous report claimed:
> *"Are retries idempotent? Yes. Line 102 explicitly calls `delete_dataset` before inserting new chunks, clearing prior vectors."*

This claim conflated **repeatability** with **atomicity** and **crash safety**.

### 7.1 Deep Trace of Ingestion Retry Execution
In [`backend/services/ai/rag/ingestion_pipeline.py:102-105`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/ingestion_pipeline.py#L102-L105):
```python
# 1. Destructive pre-clean:
self.vector_store.delete_dataset(dataset_id, user_id=user_id)
# 2. Vector insert:
self.vector_store.add_chunks(chunks, embeddings, user_id=user_id)
```
Consider an existing dataset with valid Generation 1 vectors. A retry/re-index is triggered:
1. `delete_dataset()` executes. **All Generation 1 vectors are permanently deleted from ChromaDB.**
2. `add_chunks()` begins inserting Generation 2 vectors.
3. The process crashes (`SIGKILL` or power failure) after inserting 50% of the vectors.

### 7.2 Concurrency and Failure Analysis
- **Previous Data State:** Destroyed. Generation 1 vectors cannot be recovered.
- **New Data State:** Incomplete. Only a partial vector partition exists.
- **Metadata State:** `indexing_status` remains `"PROCESSING"`.
- **Query Visibility:** The dataset is locked in `"PROCESSING"`. Search routes will either reject queries or search over an incomplete chunk corpus.
- **Atomicity:** **ZERO.** In an atomic operation, a mid-flight crash restores the previous valid state (Generation 1). Here, the old state is eagerly deleted before the new state is committed.
- **Crash Safety:** **NONE.** A crash leaves the dataset in a broken, non-operational state.
- **Proper Classification:** The operation is **NOT atomic**, **NOT crash-safe**, and is **MERELY REPEATABLE / RETRYABLE FROM SCRATCH**.

---

## 8. Investigation D: Render and Uvicorn Termination Verification

To resolve the supervisor reality blocker, the termination sequence was separated into three distinct operational layers:

```mermaid
flowchart TD
    subgraph Layer2 ["Layer 2: Render Platform Termination (External Host)"]
        R1["Deploy / Restart Triggered"] --> R2["Render sends SIGTERM to container"]
        R2 --> R3["Render starts 30s Shutdown Timer"]
        R3 --> R4{"Container exited within 30s?"}
        R4 -- Yes --> R5["Clean Container Teardown"]
        R4 -- No --> R6["Render sends SIGKILL (Hard Termination)"]
    end

    subgraph Layer1 ["Layer 1: Uvicorn Application Lifecycle (In-Process)"]
        R2 -.-> U1["Uvicorn Traps SIGTERM"]
        U1 --> U2["Close listening sockets"]
        U2 --> U3["Drain connections (timeout_graceful_shutdown)"]
        U3 --> U4["Execute lifespan.shutdown()"]
        U4 --> U5["Close asyncio loop"]
    end

    subgraph Layer3 ["Layer 3: CPython Runtime & OS Kernel (Low-Level)"]
        U5 -.-> C1["concurrent.futures._python_exit()"]
        C1 --> C2["Join all ThreadPoolExecutor threads"]
        C2 --> C3["threading._shutdown(): Join all non-daemon threads"]
        C3 --> C4["Process Terminated (Code 0)"]
        R6 -.-> K1["Kernel instantly kills process & threads"]
    end
```

### 8.1 Layer-by-Layer Verification

| Layer | Component | Configured in Repo? | Documented Behavior | Effective Bound |
|---|---|---|---|---|
| **Layer 1: Uvicorn** | ASGI Web Server | **No.** `render.yaml:10` omits `--timeout-graceful-shutdown`. | `config.timeout_graceful_shutdown` defaults to `None`. Waits indefinitely for connections and tasks. | **Unbounded internally.** |
| **Layer 2: Render Platform** | Cloud Host Supervisor | **No (Platform governed).** Governed by Render platform defaults. | Render sends `SIGTERM`, waits **30 seconds**, then sends `SIGKILL`. | **30 seconds (Platform hard bound).** |
| **Layer 3: CPython / Kernel** | Runtime & OS Kernel | **Standard Language Behavior.** | `_python_exit` joins all executor threads; `_shutdown` joins all non-daemon AnyIO threads. | **Unbounded in Python; 0s on SIGKILL.** |

### 8.2 Correction of the "45-Second" Myth
- Previous reports proposed a "45-second supervisor deadline" based on standard systemd defaults (`TimeoutStopSec=45s`).
- In actual production on Render, Render's hard timeout is **30 seconds**, not 45 seconds.
- Because Uvicorn currently runs without `--timeout-graceful-shutdown`, Uvicorn will consume the entire 30-second grace period if any background task or connection stalls, forcing Render to issue a dirty `SIGKILL`.
- **Operational Requirement:** Uvicorn must be launched with `--timeout-graceful-shutdown 20` in `render.yaml` to ensure application graceful shutdown finishes *before* Render's 30-second `SIGKILL` deadline!

---

## 9. Updated Acceptance Criteria

Criteria SD-01, SD-05, SD-06, SD-09, SD-11, and SD-14 were rigorously re-evaluated:

| Criterion | Previous Status | Final Status | Evidence & Detailed Justification | Remaining Limitation |
|---|---|---|---|---|
| **SD-01: ML training compute thread lifecycle** | PASS | **PASS WITH LIMITATIONS** | `PredictiveEngine.train_and_evaluate` is verified pure in-memory compute (zero DB, zero disk). However, the actual daemon thread launcher and permit pool are unimplemented proposals. | C-extensions cannot be cooperatively cancelled mid-calculation. |
| **SD-05: Cleanup idempotency & reconciler task** | PASS WITH LIMITATIONS | **PASS WITH LIMITATIONS** | Filesystem deletions verify absence via `lstat`. ChromaDB deletion is safe on retry. Reconciler coroutine cancels, but active `to_thread` I/O threads join during CPython interpreter exit. | Active I/O threads join at CPython exit. Open DB transaction during I/O. |
| **SD-06: Database engine disposal & connection lifecycle** | PASS WITH LIMITATIONS | **PASS WITH LIMITATIONS** | `close_db()` executes `await engine.dispose()`, closing pooled connections. However, checked-out connections in active tasks remain open until task completion. | Checked-out connections survive `dispose()` until task completion. |
| **SD-09: Persistent storage crash recovery** | PASS WITH LIMITATIONS | **OPEN** | PostgreSQL WAL and Parquet atomic renames provide crash consistency. However, ChromaDB SQLite and HNSW binary files lack 2PC; crash resilience under `SIGKILL` requires empirical testing. | ChromaDB HNSW binary integrity under `SIGKILL` unproven. |
| **SD-11: Shutdown behavior & exit blocker termination** | PASS WITH LIMITATIONS | **FAIL** | No supervisor deadline is configured in the repository. Uvicorn defaults to unbounded drain (`timeout_graceful_shutdown=None`). Relies entirely on unconfigured platform `SIGKILL`. | Unbounded graceful shutdown in repository configuration. |
| **SD-14: Reconciler operations have justified recovery** | PASS | **PASS WITH LIMITATIONS** | Reconciler holds open DB transaction during external I/O. Interrupted transactions roll back safely, and all 4 steps re-execute idempotently on next boot. Exceptions commit partial progress. | Open DB transaction held during external disk/ChromaDB I/O. |

---

## 10. Corrected Future Verification Plan

*In accordance with Section 10 of the prompt, all tests remain NOT PERFORMED. The plan has been corrected to separate current implementation reality from proposed future behavior:*

### TC-CRASH-01: Ingestion Interruption during Gemini API Embedding Call
- **Objective:** Verify persistent state when process is terminated while awaiting remote embeddings.
- **Preconditions:** Dataset uploaded; ingestion active in background thread.
- **Execution:** Send `SIGKILL` while `embedding_service.embed_documents` is awaiting API response.
- **Current Implementation Expected Result:** Dataset row exists in PostgreSQL. `meta.json` has `indexing_status: "PROCESSING"`. ChromaDB has 0 vectors. On restart, **dataset remains permanently in `"PROCESSING"`** (no recovery routine exists).
- **Proposed Future Expected Result:** Startup recovery routine detects dataset in `"PROCESSING"` without active job and transitions status to `"FAILED"`.
- **Status:** **NOT PERFORMED.**

### TC-CRASH-02: ChromaDB HNSW Binary Integrity Under Mid-Write SIGKILL
- **Objective:** Empirically verify whether ChromaDB 1.5.9 Rust HNSW segment files survive abrupt process termination during vector insertion.
- **Preconditions:** Synthetic dataset of 25,000 vectors being upserted.
- **Execution:** Send `SIGKILL` during active `collection.upsert()`. Restart application and execute nearest-neighbor query over collection.
- **Expected Result:** Collection loads cleanly without `IndexLoadError`, segment panic, or corrupted link pointers.
- **Failure Conditions:** Collection fails to load or nearest-neighbor search raises runtime panic.
- **Status:** **NOT PERFORMED (Empirical Test Required to close SD-09).**

### TC-CRASH-03: Ingestion Retry After Mid-Insertion Crash (Data Loss Verification)
- **Objective:** Verify system state when a retry is interrupted after deleting prior vectors.
- **Preconditions:** Dataset with valid Generation 1 vectors. Trigger re-upload/retry.
- **Execution:** Terminate process (`SIGKILL`) immediately after line 102 (`delete_dataset`) completes.
- **Expected Result:** Generation 1 vectors are verified gone. Generation 2 vectors are absent. Dataset is in `"PROCESSING"` with 0 vectors.
- **Status:** **NOT PERFORMED.**

### TC-CRASH-04: Tombstone Recovery Across Staged Crash Injections
- **Objective:** Verify tombstone recovery across IP-04 (during directory delete), IP-05 (during parquet delete), and IP-06 (during ChromaDB delete).
- **Execution:** Inject simulated crashes before Step 1, after Step 1, after Step 2, and after Step 3.
- **Expected Result:** On each restart, `ModelReconcilerWorker` resumes cleanup and successfully sets all flags to `True`.
- **Status:** **NOT PERFORMED.**

### TC-CRASH-05: Render Platform Termination Timing Verification
- **Objective:** Verify real-world termination sequence on Render web service.
- **Execution:** Trigger redeploy while slow task is active. Observe logs for `SIGTERM`, graceful shutdown window, and eventual `SIGKILL`.
- **Expected Result:** Verify whether platform sends `SIGKILL` at exactly 30 seconds.
- **Status:** **NOT PERFORMED.**

---

## 11. Updated Architecture Risk Register

| Risk ID | Risk Title | Root Cause | Severity | Corrective Action | Status |
|---|---|---|---|---|---|
| **RSK-01** | Unbounded Graceful Shutdown | Uvicorn launched without `--timeout-graceful-shutdown` in `render.yaml`. | **Critical** | Add `--timeout-graceful-shutdown 20` to `render.yaml:10`. | **OPEN BLOCKER** |
| **RSK-02** | Permanent `PROCESSING` Status Lock | No startup recovery hook exists for datasets interrupted during RAG ingestion. | **High** | Implement startup recovery scanner in `DatasetManager`. | **OPEN BLOCKER** |
| **RSK-03** | Ingestion Retry Data Loss (Non-Atomic) | Ingestion eagerly deletes existing vectors before new vectors are durably stored. | **High** | Implement blue/green collection aliasing or atomic staging. | **OPEN BLOCKER** |
| **RSK-04** | ChromaDB HNSW Binary Corruption on SIGKILL | SQLite metadata and Rust HNSW segment files lack 2PC. | **High** | Execute empirical crash test TC-CRASH-02. | **OPEN RISK** |
| **RSK-05** | Open DB Transaction During External I/O | `reconcile_tombstone` holds PostgreSQL connection open across disk and ChromaDB operations. | **Medium** | Commit tombstone progress per-step or decouple DB session from I/O. | **ARCHITECTURAL DEBT** |

---

## 12. Previous Report Quality Verdict

### Verdict A: **ACCEPTED WITH CORRECTIONS**

**Justification:**
`mission03_shutdown_safety_final_closure_review.md` correctly identified critical architectural blockers (absence of supervisor configuration, missing ingestion crash recovery, and CPython interpreter exit joining). However, this review corrects four significant flaws in that report:
1. **False Claim of Atomicity:** Corrected the erroneous assertion that pre-clearing vectors makes ingestion retries "idempotent"; proved it is a non-atomic destructive overwrite.
2. **ChromaDB Deletion Mechanics:** Corrected the analysis of ChromaDB 1.5.9 deletion, confirming it operates via compiled Rust bindings (`RustBindingsAPI`) at the record level within collections.
3. **Supervisor Timing Inaccuracy:** Replaced the hypothetical 45-second systemd deadline with Render's actual 30-second platform grace period.
4. **Test Plan Inconsistency:** Corrected TC-CRASH-01 to reflect actual codebase behavior rather than nonexistent recovery logic.

---

## 13. Step 1 Architecture Approval Verdict

### Verdict B: **NOT APPROVED**

**Justification:**
Step 1 Process Shutdown Safety Architecture **cannot be approved for implementation** due to four blocking architectural defects:
1. **Unbounded Graceful Shutdown:** Uvicorn startup arguments in `render.yaml` omit `--timeout-graceful-shutdown`, leaving connection draining unbounded.
2. **Non-Atomic Ingestion Overwrites:** Ingestion retry destroys previous valid vectors before new vectors are verified, causing permanent data loss on crash.
3. **Missing Crash Recovery:** Datasets interrupted mid-ingestion remain permanently locked in `indexing_status: "PROCESSING"` on disk, and `ProcessingJob` rows remain permanently in `"pending"`.
4. **Unverified HNSW Index Crash Consistency:** ChromaDB HNSW segment binary resilience under `SIGKILL` remains an unverified open risk (SD-09 is OPEN).

---

## 14. Remaining Blockers

The following items must be resolved before Step 1 can be closed and approved for implementation:

### Implementation Blockers (Code & Configuration Changes Required)
1. **Update Uvicorn Startup Flags:** Add `--timeout-graceful-shutdown 20` to `render.yaml` line 10.
2. **Implement Ingestion Startup Recovery Hook:** Add a startup routine in `app.py` lifespan that queries datasets with `indexing_status == "PROCESSING"` and resets them to `"FAILED"`.
3. **Atomic Vector Replacement Design:** Design a two-stage or collection-versioned vector replacement strategy so that existing vectors are not destroyed until new vectors are durably committed.

### Evidence Blockers (Empirical Verification Required)
1. **ChromaDB Crash Test (TC-CRASH-02):** Execute empirical test in isolated environment to verify that ChromaDB 1.5.9 Rust bindings recover cleanly from `SIGKILL` during active vector writes without corrupted segment pointers.

---

## 15. Worktree Integrity Verification

In strict compliance with read-only repository instructions:
- **Baseline Git Status:** 157 pre-existing entries (146 modified tracked files + 11 untracked Mission 02 files).
- **Files Modified:** Exactly **0** existing tracked or untracked files modified.
- **Files Created:** Exactly **1** new review report: `mission03_shutdown_safety_final_correction_review.md`.
- **Files Staged:** Exactly **0** files staged in git.
- **Commands Executed:** Strictly non-destructive Python standard library and package introspection.

---
*End of Report. Awaiting explicit user direction.*


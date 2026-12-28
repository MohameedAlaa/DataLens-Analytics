# DataLens Analytics — Phase 08, Mission 03, Step 1
# Ordered Implementation Roadmap (`Gate 0` + `Steps 1–9`)

**Companion Architecture Authority:** [`mission03_step1_final_architecture_baseline.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_final_architecture_baseline.md)  
**Scope:** Phase 08, Mission 03, Step 1 ONLY (*Process Shutdown Safety & Durable Ingestion Architecture*)  
**Explicit Exclusion:** **Mission 03 Step 2** (`ComputePermitPool`, ML training concurrency limits) MUST NOT start until Step 1 passes **Step 9** verification gates.  
**Execution Status:** **PLANNING ONLY — `D1` (`Render Free, $0/month`) APPROVED; `D1–D6` LOCKED; ZERO IMPLEMENTATION OR TEST EXECUTION PERFORMED**

---

## Global Safeguards & Execution Protocol (Applies to Every Step)

1. **Isolated Test Database Only:** All PostgreSQL integration tests MUST target dedicated `datalens_test`. NEVER run migrations, truncations, or integration fixtures against `datalens_dev`, and NEVER modify deferred bootstrap account `mohamedalaa.eng@gmail.com`.
2. **Additive Contract Discipline & Tenant Isolation:** Existing HTTP response shapes (`POST /upload`, `GET /datasets`, `POST /chat`, `GET /jobs/{job_id}`) stay backward-compatible; new fields are strictly additive unless fixing the invalid `"READY"` default when disk storage is missing (`app.py:853, 883`). Non-owners ALWAYS receive `404 Not Found` (never `410` or existence hints).
3. **Zero Unverified Claims:** All unit, integration (`datalens_test`), system (`512MB` / `SIGTERM` / `SIGKILL` / Python `3.13.5`), frontend, and acceptance (`SD-*` / `ARC-*`) tests listed below are **PLANNED (`NOT EXECUTED`)** until implemented cleanly step-by-step after execution authorization.
4. **Sequential Verification Gate:** Complete every step's code boundary and planned test gate cleanly before starting the next dependent step.

---

## Dependency Order Overview

```mermaid
flowchart LR
    G0["Gate 0: D1 Locked (Free) + PG Quota + datalens_test + Py 3.13.5 Check"] --> S1["Step 1: Alembic 0005 & ORM Models"]
    S1 --> S2["Step 2: PG SKIP LOCKED JobQueueService"]
    S1 --> S3["Step 3: Immutable Parquet & PG Dataset Reads"]
    S2 --> S5["Step 5: IngestionWorkerService & Reconciler Short-TX/Scrubber"]
    S3 --> S4["Step 4: Version-Salted Vectors, Locked Store, Async RAG & Verifier"]
    S4 --> S5
    S5 --> S6["Step 6: Isolated Chroma Preflight & Render Free Boot Reconciliation"]
    S6 --> S7["Step 7: Upload/Jobs API, Signal Shutdown Hook & Expired UI UX"]
    S7 --> S8["Step 8: Legacy api/ 410/503 Guard & Free-Tier render.yaml Alignment"]
    S8 --> S9["Step 9: 50-Run SIGKILL Chaos, 512MB Benchmark & Step 1 Closure Gate"]
```

---

## Gate 0: Pre-Implementation Environment Readiness Check

- **Locked D1 Status:** **APPROVED BY USER — Render Free (`plan: free`, `$0/month`, ephemeral `./dataset_storage` + `./chroma_db`)**. *(No hosting decision remains open; Render Starter+Disk `~$7.25/mo` is rejected.)*
- **Technical Readiness Checks Remaining:**
  1. Verify deployed hosted PostgreSQL `max_connections` (and any intermediate PgBouncer/pooler ceiling) plus all concurrent non-app PostgreSQL clients (Alembic CLI, developer/admin sessions, dashboards) against the proposed shared `AsyncEngine` (`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` -> `12` pooled/container, `24` pooled across brief deploy overlap) plus transient `LockHelper` `NullPool` advisory-lock connections. Do **not** assume headroom prior to Gate 0 verification.
  2. Confirm `DATABASE_URL` test isolation points cleanly to `datalens_test` (never `datalens_dev`) and inspect `alembic/versions/0004_ml_models.py` revision ID.
  3. Confirm Python `3.13.5` CI/Docker container test environment availability (`render.yaml:15`).
- **Boundary:** Zero code or config edits.

---

## Step 1: PostgreSQL Schema Extensions & Alembic Migration `0005`

1. **Objective:** Establish PostgreSQL as the single authoritative state store for job ownership (`claim_epoch`), lease recovery (`available_at`), active vector version pointers (`active_vector_version`), durable storage status (`storage_state`), and Parquet rebuild metadata recipes — strictly at the **schema and ORM layer**.
2. **Exact Expected Components and Files:**
   - **Modify:** `backend/db/models/core.py` (`Dataset`, `ProcessingJob` SQLAlchemy models)
   - **Create:** `backend/alembic/versions/0005_ingestion_queue_and_vector_state.py` *(revising `down_revision = "0004_ml_models"` — verified in `backend/alembic/versions/0004_ml_models.py:26`)*
3. **Dependencies:** Gate 0 (`datalens_test` confirmed).
4. **Implementation Boundaries (Strict Schema-Only Boundary, Pre-Migration Audit & `user_id` Resolution):**
   - Do **not** alter `0001..0004` historical migrations or `ml_models` / `dataset_storage_tombstones` schema.
   - Add `datasets`: `active_vector_version VARCHAR(64) NULL`, `storage_state VARCHAR(32) NOT NULL DEFAULT 'AVAILABLE'`, `embedding_model VARCHAR(128) NULL`, `embedding_dimension INTEGER NULL`, `chunker_config JSONB NULL`, plus `CHECK` constraints (`indexing_status IN ('PENDING','PROCESSING','READY','FAILED')`, `storage_state IN ('AVAILABLE','EPHEMERAL_EXPIRED','REBUILD_REQUIRED')`).
   - Add `processing_jobs`: `locked_by VARCHAR(128) NULL`, `locked_at TIMESTAMPTZ NULL`, `lease_timeout_at TIMESTAMPTZ NULL`, `worker_heartbeat_at TIMESTAMPTZ NULL`, `completed_at TIMESTAMPTZ NULL`, `claim_epoch BIGINT NOT NULL DEFAULT 0`, `attempt_count INTEGER NOT NULL DEFAULT 0`, `max_attempts INTEGER NOT NULL DEFAULT 4` (`CHECK (max_attempts >= 1)`), `shutdown_yield_count INTEGER NOT NULL DEFAULT 0`, `available_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `staged_vector_version VARCHAR(64) NULL`, `CHECK ((status != 'processing') OR (locked_by IS NOT NULL AND lease_timeout_at IS NOT NULL))`, partial unique index `uq_active_job_per_dataset` (`ON processing_jobs (dataset_id, job_type) WHERE status IN ('pending', 'processing')`), and poll index `ix_processing_jobs_claim_sweep` (`(status, available_at, lease_timeout_at) WHERE status IN ('pending', 'processing')`). Do **not** add a `priority` column (`Option 2`: strict FIFO uses existing `(created_at, id)`).
   - **Mandatory Pre-Migration Data Audit & Duplicate Active-Job Handling (`Correction B` — BEFORE `CREATE UNIQUE INDEX uq_active_job_per_dataset`):**
     - **Why Required:** Existing `0001_initial_schema.py:139-151` allows multiple concurrent active `processing_jobs` rows for the same `(dataset_id, job_type)` (`status IN ('pending', 'processing')`); naive `CREATE UNIQUE INDEX uq_active_job_per_dataset` fails with `IntegrityError` if pre-existing duplicates exist.
     - **Grouped Pre-Migration Audit Query (`(dataset_id, job_type)`):** Inside `0005` `upgrade()` before index creation, inspect active groups strictly matching the partial unique index filter: `SELECT dataset_id, job_type, COUNT(*) AS active_count, array_agg(id ORDER BY created_at DESC, id DESC) AS job_ids, array_agg(status ORDER BY created_at DESC, id DESC) AS statuses FROM processing_jobs WHERE status IN ('pending', 'processing') GROUP BY dataset_id, job_type HAVING COUNT(*) > 1;`.
     - **Historical Row Preservation Guarantee:** Historical `'completed'` and `'failed'` rows are outside `WHERE status IN ('pending', 'processing')`, are **never deleted or discarded**, and remain intact across both `upgrade()` and `downgrade()`.
     - **Deterministic Conflict Policy vs. Fail-Closed Hard Stop:**
       1. *Pure-Pending Legacy Duplicates (`0` `'processing'` rows in the duplicate group):* Pre-`0005` `/upload` (`backend/app.py:361-367`) inserted `'pending'` rows without worker lease claims. For a duplicate group whose rows are **exclusively `'pending'`**, deterministically retain only the single newest row (`ORDER BY created_at DESC, id DESC`) and transition older `'pending'` duplicates **non-destructively** to historical `status = 'failed'`, `completed_at = NOW()`, `updated_at = NOW()`, `error_message = 'Superseded during Alembic 0005 pre-migration duplicate active-job audit'` (never `DELETE`).
       2. *In-Flight / Ambiguous Duplicates (`>= 1` `'processing'` row in any duplicate group, or ambiguous active conflict):* **Fail closed** immediately before index creation by raising an actionable `RuntimeError` enumerating every conflicting `(dataset_id, job_type, active_count, job_ids, statuses)` and operator triage/remediation instructions so concurrent/live work is never silently invalidated.
     - **Single-Transaction Execution & Rollback Implications (`backend/alembic/env.py:77-78`):** Alembic runs `do_run_migrations()` inside a single PostgreSQL `with context.begin_transaction(): context.run_migrations()` block (`NullPool`). Therefore, any fail-closed `RuntimeError` or index `IntegrityError` aborts and **rolls back all `0005` DDL/audit updates atomically**, leaving PostgreSQL cleanly at `0004_ml_models` with zero partial schema or mutated rows. On clean `downgrade -1`, `0005` drops `uq_active_job_per_dataset`, `ix_processing_jobs_claim_sweep`, and the new `0005` columns/constraints while preserving historical rows (`'completed'`/`'failed'`) and leaving `0001..0004` untouched.
   - **Verified `user_id` Scope & Expand-Safety Resolution (Correction A):** Repo inspection across all 133 Python files in `backend/` and `api/` confirmed: (a) `ProcessingJob.user_id` (`0002_user_isolation.py:24`, `core.py:237`) and `Dataset.user_id` (`core.py:51`) are `nullable=True` for legacy Phase 01 rows; (b) `backend/app.py:361-367` (`/upload`) is the sole existing `ProcessingJob(...)` insert site (already populating `current_user.id`); and (c) `vector_rebuild` enqueue does not exist yet (introduced in **Step 6**). Therefore, Step 1 executes **zero edits outside `core.py` and `0005`**: `processing_jobs.user_id` stays **`nullable=True` in schema DDL** during `0005` so existing `NULL` rows/fixtures never break migration `0005` and `NULL`-owner negative tests remain valid, while runtime non-null `user_id` enforcement for all **newly created** queue rows is assigned cleanly to **`JobQueueService.enqueue_job()` (Step 2)**, **`vector_rebuild` enqueue (Step 6)**, and **`/upload` + `GET /jobs/{job_id}` (Step 7)**.
5. **Risks:** Pre-existing test/dev rows with unexpected legacy lowercase/NULL status values or duplicate active rows breaking new `CHECK` / `uq_active_job_per_dataset` constraints (`mitigation`: grouped `(dataset_id, job_type)` pre-migration audit, non-destructive pure-`'pending'` supersession + fail-closed `'processing'` conflict halt inside Alembic's single `begin_transaction()` block, status normalization before `CHECK`, reversible `downgrade()`, and unchanged legacy `user_id` nullability).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** SQLAlchemy model validation tests verifying default values, `completed_at`, `CHECK` constraint SQL expressions, and JSONB serialization on `Dataset.chunker_config`.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Alembic `upgrade head` -> `downgrade -1` -> `upgrade head` round-trip exclusively against `datalens_test`, explicitly covering all **5 required migration test cases**:
   1. *No duplicate active jobs:* Clean active rows (`0` or `1` per `(dataset_id, job_type)`) upgrade cleanly and enforce `uq_active_job_per_dataset`.
   2. *Multiple active jobs for same `(dataset_id, job_type)`:* Pure-`'pending'` duplicates supersede older copies non-destructively to `'failed'` retaining the newest `'pending'` row (`ORDER BY created_at DESC, id DESC`); duplicates involving `'processing'` raise fail-closed `RuntimeError` with full diagnostic tuple `(dataset_id, job_type, job_ids, statuses)`.
   3. *Historical `completed` / `failed` jobs:* Multiple `'completed'`/`'failed'` rows for the same `(dataset_id, job_type)` are preserved untouched (zero deletions) and allowed alongside each other and `1` active row.
   4. *Mixed active & historical jobs:* Dataset `(dataset_id, job_type)` containing historical `'completed'`/`'failed'` rows plus one active `'pending'`/`'processing'` row migrates cleanly with historical rows intact; inserting a second active row fails with `IntegrityError` (`uq_active_job_per_dataset`).
   5. *Migration failure & atomic rollback behavior:* Fail-closed duplicate abort or injected `IntegrityError` rolls back Alembic's single `begin_transaction()` block atomically (`alembic_version` remains at `0004_ml_models`, zero added columns/indexes, zero mutated rows), plus reversible `downgrade -1` leaves `0001..0004` and historical rows intact.
8. **System Tests (`PLANNED — NOT EXECUTED`):** None at Step 1 (schema-only foundation).
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Prerequisite schema foundation for `ARC-01`, `ARC-02`, `ARC-06`, `ARC-10`.
10. **Explicit Completion Criteria:** Clean reversible Alembic `0005` (with grouped pre-migration active-job audit, fail-closed unresolvable conflict stop, atomic rollback, and historical preservation) + all 5 migration test cases verified on `datalens_test`; `ProcessingJob` lease invariant `CHECK` and `uq_active_job_per_dataset` enforced by PostgreSQL; **`0` edits outside `backend/db/models/core.py` and `0005_ingestion_queue_and_vector_state.py`**.

---

## Step 2: Fenced PostgreSQL `JobQueueService` (`SKIP LOCKED`, Heartbeat, Yield & Sweeper)

1. **Objective:** Implement centralized fail-closed job enqueueing, atomic PG-clock queue claiming, monotonic `claim_epoch` fencing, heartbeat lease extension with proactive self-fencing, bounded shutdown yield vs exponential backoff requeue, and concurrent `SKIP LOCKED` stale lease sweeping.
2. **Exact Expected Components and Files:**
   - **Create:** `backend/services/queue/__init__.py`, `backend/services/queue/job_queue.py`
3. **Dependencies:** Step 1 (`0005` schema & ORM models).
4. **Implementation Boundaries:**
   - **Fail-Closed Enqueue (`enqueue_job`):** Centralize new `ProcessingJob` insertion in `JobQueueService.enqueue_job(..., user_id: UUID)` and reject `user_id is None` immediately (`ValueError`), guaranteeing all new queue rows from Steps 6–7 carry an explicit non-null owner.
   - **Strict FIFO Queue Ordering (`Option 2` — No Priority Column):** Verify via `core.py:217-270` and `0001_initial_schema.py:139-151` that `processing_jobs` has no priority column and no product requirement for multi-tier priority queues. `claim_next_job()` MUST claim eligible `status = 'pending' AND available_at <= NOW()` jobs in strict deterministic FIFO order using `ORDER BY created_at ASC, id ASC` with `FOR UPDATE SKIP LOCKED` (`id ASC` provides a deterministic tie-breaker when uploads share identical `created_at` timestamps).
   - Strictly pure PostgreSQL short transactions (`NOW()` server timestamps only — never `datetime.now()` for leases).
   - No ChromaDB calls, Parquet calls, or Gemini HTTP calls inside `JobQueueService`.
   - Use existing `LockHelper` Level 2 `LockNamespace.DATASET (2001)` (`backend/db/locks.py`) strictly during final `complete_and_activate_job()` activation commit (`WHERE id = :id AND status = 'processing' AND locked_by = :w AND claim_epoch = :e` plus live `Dataset` `FOR UPDATE` check).
   - Enforce **`max_attempts = 4` total attempts**: Attempt 1 fails -> wait `30s`; Attempt 2 fails -> wait `60s`; Attempt 3 fails -> wait `120s`; Attempt 4 fails (`attempt_count >= 4`) -> terminal `'failed'` (with immediate `'failed'` & `0` retries on `EPHEMERAL_EXPIRED` or permanent input errors).
5. **Risks:** Incorrect `rowcount` checks or accidental missing `claim_epoch` predicate allowing stale updates; holding transaction locks past activation commit (`mitigation`: single atomic activation method owning lock order).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** `enqueue_job(user_id=None)` rejection; SQL query builder verification asserting deterministic FIFO clause `ORDER BY created_at ASC, id ASC` without adding priority parameters; backoff delay curve (`max_attempts = 4`: `30s` after Attempt 1, `60s` after Attempt 2, `120s` after Attempt 3, terminal `failed` on Attempt 4); permanent-failure bypass classification (`EPHEMERAL_EXPIRED`); `yield_count` cap (`max_yields=5`); and proactive self-fence threshold calculation (`lease_expiry - 20s`).
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Multi-task concurrency test on `datalens_test`:
   - Barrier test proving two concurrent `claim_next_job()` calls never claim the same row (`SKIP LOCKED`).
   - **Deterministic FIFO + Tie-Breaker Claim Ordering Test:** Insert eligible `'pending'` jobs with distinct `created_at` timestamps AND two eligible jobs with identical `created_at` timestamps (`id_a < id_b`), plus a future-`available_at` backoff job; verify `claim_next_job()` claims strictly by `created_at ASC, id ASC`, deterministically picking `id_a` before `id_b` and skipping `available_at > NOW()` rows cleanly without adding any priority column.
   - Stale Worker A (`claim_epoch=1`) vs Sweeper -> Worker B (`claim_epoch=2`) commit barrier returning `rowcount == 0` and rolling back without touching `datasets.active_vector_version`.
   - Two concurrent sweepers calling `sweep_stale_processing_jobs()` never double-increment `attempt_count`.
   - Full `4`-attempt exhaustion test verifying exact `available_at` progression (`+30s`, `+60s`, `+120s`) and terminal `'failed'` after Attempt 4.
8. **System Tests (`PLANNED — NOT EXECUTED`):** None (worker runtime wired in Step 5).
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-01`, `ARC-02`, `SD-07`.
10. **Explicit Completion Criteria:** All `datalens_test` queue/fencing/FIFO-ordering/sweeper concurrency tests pass deterministically; zero long-lived DB transactions held.

---

## Step 3: Immutable Parquet Lifecycle & Unified PostgreSQL Dataset Reads

1. **Objective:** Stop rewriting full `.parquet` files during status/metadata transitions, eliminate false `"READY"` defaults in API listing/detail routes, and update `_context_cache` keying and `invalidate_dataset_context()` eviction for version isolation.
2. **Exact Expected Components and Files:**
   - **Modify:** `backend/dataset_manager.py`, `backend/app.py` (`list_user_datasets`, `get_dataset_details`, dataset/chat PG read helpers), `backend/api_helpers.py` (`check_dataset_ready`, `_make_context_cache_key`, `invalidate_dataset_context` versioned prefix/segment eviction)
3. **Dependencies:** Step 1 (`datasets` PG columns), partially Step 2 (readiness contract alignment).
4. **Implementation Boundaries:**
   - Keep `DatasetManager.register_dataset()`'s atomic temp -> `os.replace` Parquet write intact for initial uploads (`dataset_manager.py:435`).
   - Stop `update_indexing_status()` (`1099-1110`) and `update_rag_metadata()` (`1112-1123`) from calling `get_dataset()` + `_engine.store()` when PostgreSQL mode is active (retain `InMemoryStorageEngine` fallback only for non-PG offline unit/serverless harnesses like `test_serverless_lifecycle.py`).
   - Remove hardcoded `"READY"` defaults at `backend/app.py:853, 883` and include explicit `indexing_status`, `storage_state`, and `active_vector_version` in `get_dataset_details` (`920-930`) and `list_user_datasets`.
   - Update `_make_context_cache_key()` and `invalidate_dataset_context()` (`api_helpers.py:514-565`) so cache keys include `active_vector_version` (`{user_id}:{dataset_id}:{active_vector_version or 'none'}`) and `invalidate_dataset_context(dataset_id, user_id=...)` evicts across **all** version suffixes (`f"{user_id}:{dataset_id}:"` prefix and `:{dataset_id}:` / `f"{dataset_id}:"` unscoped matches) rather than only `:none` or `endswith(f":{dataset_id}")`.
   - Update `check_dataset_ready()` (`api_helpers.py:20-39`) and dataset read/query endpoints (`/filter`, `/chat`, `/stats/{id}`, `/categories`, `/profile`): when `Dataset.user_id == current_user.id` and `storage_state == 'EPHEMERAL_EXPIRED'` (missing disk Parquet), fail cleanly with **HTTP `410 Gone`** + structured body (`category: "storage_expired"`, `storage_state: "EPHEMERAL_EXPIRED"`, `retryable: false`, `recovery_actions: [{action: "select_file", label: "Re-upload Dataset"}]`); keep **HTTP `404 Not Found`** for unknown or non-owner `dataset_id`s so tenant isolation never leaks existence.
   - Protect live `READY` status when a dataset already has `active_vector_version IS NOT NULL` during re-indexing.
5. **Risks:** Breaking non-PG unit tests (`test_serverless_lifecycle.py`) that exercise `InMemoryStorageEngine` directly (`mitigation`: gate Parquet bypass cleanly on storage/PG context and run `test_serverless_lifecycle.py` after Step 3).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** Mock `DatasetManager` confirming zero calls to `_engine.store()` / `get_dataset()` during status updates; verify `_context_cache` produces distinct keys for `(u, ds, 'v1')` vs `(u, ds, 'v2')` vs `(u, ds, None)` and `invalidate_dataset_context(ds, user_id=u)` / `(ds, user_id=None)` evicts all cached versions cleanly; verify owner `EPHEMERAL_EXPIRED` returns HTTP `410` and non-owner returns `404` (never `"READY"`).
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Upload CSV -> assert `.parquet` file mtime/inode remains unchanged across `PENDING -> PROCESSING -> READY` transitions; query `GET /datasets` and `GET /datasets/{id}` verifying exact PG parity (`datalens_test`).
8. **System Tests (`PLANNED — NOT EXECUTED`):** Verify zero 2x DataFrame peak RSS spike during status flip.
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-03`, partial `ARC-06`, partial `ARC-10`.
10. **Explicit Completion Criteria:** Status flips never rewrite `.parquet`; `app.py` never returns hardcoded `"READY"` when unindexed or expired; existing `test_serverless_lifecycle.py` stays green.

---

## Step 4: Version-Salted Vector IDs, Thread-Safe `ChromaVectorStore`, Async RAG & Verification Contract

1. **Objective:** Eliminate `'v1'` vector destruction during `'v2'` staging, make `ChromaVectorStore` thread-safe and tenant-safe, remove synchronous event-loop blockers during chat retrieval, and implement the 5-point Verification Contract (including `0`-chunk datasets).
2. **Exact Expected Components and Files:**
   - **Modify:**
     - `backend/services/ai/rag/chunker.py` (preserve logical `chunk_id`; decouple version-salted physical ID helper)
     - `backend/services/data/vector_store.py` (lock `search`, `count_vectors`, `get_by_version`, `delete_version`, module init `get_vector_store`; remove shared `delete_collection()` reset at `140`; enforce `{"$and": [{"dataset_id": ...}, {"user_id": ...}, {"vector_version": ...}]}` search filter; support `{vector_version}:{logical_chunk_id}` primary IDs; stamp numeric UTC epoch `staged_at` metadata in `add_chunks()`)
     - `backend/services/ai/embeddings/embedding_service.py` (add bounded `httpx.AsyncClient(timeout=15.0)` async embed API; validate finite embeddings & exact dim)
     - `backend/services/ai/rag/retriever.py` (add `retrieve_async` offloading Chroma search cleanly with `vector_version` filter)
     - `backend/services/ai/rag/citation_builder.py` (verify/test `metadata["chunk_id"]` citation fidelity)
     - `backend/services/ai/rag/ingestion_pipeline.py` (remove pre-insert `delete_dataset()` at line `102`; add batch interruption checks for `shutdown_event` / `ownership_lost`; implement 5-check Verification Contract + `0`-chunk explicit completion)
     - `backend/api_helpers.py` (`generate_chat_response_async` at `1058` calls `await retriever.retrieve_async(...)`)
3. **Dependencies:** Step 3 (`active_vector_version` read resolution & version-keyed `_context_cache`).
4. **Implementation Boundaries:**
   - Do **not** claim distributed 2PC between PG and Chroma.
   - Preserve synchronous wrapper APIs only where existing offline unit tests call them synchronously without breaking asyncio event-loop safety.
   - Preserve logical `{dataset_id}_chunk_{sha256[:12]}` inside `metadata["chunk_id"]` so `CitationBuilder` citations stay unchanged.
5. **Risks:** Chroma `where={"$and": [...]}` filter edge cases on older test mocks; accidental missing `vector_version` filter letting staged `'v2'` leak into `'v1'` search (`mitigation`: make `vector_version` a required parameter on `search()`, failing closed if missing).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):**
   - `TokenRowChunker` + physical ID formatting (`v2:{chunk_id}` != `v1:{chunk_id}`, same `metadata["chunk_id"]`, intact `CitationBuilder` output).
   - Verification Contract failing cleanly on missing ID, wrong `embedding_dim`, `NaN` vector, mismatched `user_id`/`vector_version`, and passing cleanly on `0`-chunk DataFrame.
   - `GeminiEmbeddingService` async `httpx.AsyncClient` `15s` timeout cancellation test.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Stage `'v1'`, verify live, then stage partial/interrupted `'v2'` -> verify `'v1'` chunk count, embeddings, and `/chat` answers remain 100% intact; upload `0`-chunk CSV -> verify `READY` + `active_vector_version=None` (`datalens_test` + real ephemeral Chroma dir).
8. **System Tests (`PLANNED — NOT EXECUTED`):** Concurrent `/health` latency test (`< 200ms`) while mocked slow Gemini embedding runs inside `generate_chat_response_async`.
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-04`, `ARC-05`, `ARC-06`, `ARC-08`, `SD-18`, `Scenario 13`.
10. **Explicit Completion Criteria:** Pre-insert `delete_dataset()` and shared `delete_collection()` removed; `'v2'` staging leaves 100% of `'v1'` untouched; `/chat` event loop never blocks on synchronous Gemini HTTP calls; `0`-chunk datasets complete cleanly.

---

## Step 5: Cooperative `IngestionWorkerService`, Deletion Lock Order & Reconciler Short-TX / Orphan Scrubber

1. **Objective:** Implement the managed background worker loop consuming PG jobs via `JobQueueService`, refactor `ModelReconcilerWorker` to eliminate long open PG transactions over `asyncio.to_thread` cleanup, serialize `delete_dataset()` vs active ingestion using `LockNamespace.DATASET (2001)` + 5-gate worker fencing (Correction C), and add periodic Chroma orphan vector scrubbing.
2. **Exact Expected Components and Files:**
   - **Create:** `backend/workers/__init__.py`, `backend/workers/ingestion_worker.py` (`IngestionWorkerService` + `20s` heartbeat subtask + `30s` periodic lease sweeper)
   - **Modify:** `backend/services/ml/reconciler.py` (refactor `reconcile_tombstone` `1145-1243` to short PG TXs + pre-thread `stop_event` check + periodic unlinked `vector_version` & deleted-dataset orphan scrubber), `backend/app.py` (`delete_dataset` `1085-1125` replaces the disk-first `get_metadata() is None -> 404` check at `1098-1100` with authoritative PG `Dataset` ownership verification under `LockNS 2001` & commits PG delete *before* cache/disk/Chroma wipe so `EPHEMERAL_EXPIRED` datasets also delete cleanly), `backend/services/ai/rag/ingestion_pipeline.py` (wire the 5 pre-operation fencing checks into worker execution)
3. **Dependencies:** Steps 2 & 4 (`JobQueueService` + versioned `IngestionPipeline` & locked `ChromaVectorStore`).
4. **Implementation Boundaries (`Correction A` — Deletion During Active Ingestion & Non-Atomic Chroma Boundary):**
   - Single-worker cooperative execution per process (`concurrency = 1` per `--workers 1` container); zero `ComputePermitPool` logic (Step 2 scope).
   - **Strict Separation of 3 Guarantees:**
     1. **Immediate Logical Invisibility (`PG Commit`):** `delete_dataset()` acquires `LockNamespace.DATASET (2001)`, verifies authoritative PG ownership (`Dataset.id == ds_uuid AND Dataset.user_id == current_user.id`, returning `404` only if absent/unowned in PG — NOT failing `404` at `app.py:1098-1100` merely because ephemeral disk `.meta.json` is missing on `EPHEMERAL_EXPIRED` rows), deletes the `Dataset` row (firing `trg_datasets_record_storage_tombstone` and cascading `processing_jobs` via `ON DELETE CASCADE`), and explicitly executes `await db.commit()` *before* physical Parquet/Chroma cleanup alongside `invalidate_dataset_context()`. Because `/chat`, `Retriever.retrieve_async()`, `/datasets`, `/filter`, and `/jobs/{id}` resolve `Dataset` existence and `active_vector_version` from PG, deleted datasets become **immediately invisible (`404` / empty search)** at PG commit time regardless of physical cleanup timing.
     2. **Stale Activation and Dataset Resurrection Prevention (5 Worker Fencing Gates; Why `20s` Heartbeat & Pre-Upsert PG Checks Are Bounded):** A `20s` heartbeat detects cascaded deletion (`rowcount == 0` -> `ownership_lost.set()`) only on the next 20s tick, leaving a 0–20s race window where an active worker could advance batches or attempt activation. Therefore, the worker MUST enforce **5 explicit fencing gates** (`ownership_lost` / `shutdown_event` + indexed PG active-epoch/dataset check): **(G1)** before starting a new batch, **(G2)** immediately before entering `ChromaVectorStore.add_chunks` (`self._lock`) for each batch `upsert`, **(G3)** before activating a version (inside `LockNS 2001` TX: `SELECT datasets ... FOR UPDATE` + `UPDATE processing_jobs ... WHERE claim_epoch = :e`), **(G4)** before updating dataset state (`Dataset.indexing_status` / `storage_state` never upserts/recreates a missing row), and **(G5)** before marking a job `'completed'` (`rowcount == 1` only; `0` rows -> unconditional `ROLLBACK` + best-effort `staged_vector_version` cleanup).
        - *Explicit Non-Atomicity Disclosure & Mid-In-Flight I/O Handling:* Checking PG ownership immediately before `collection.upsert()` (`G2`) does **NOT** make the PG check and external ChromaDB write atomic — `DELETE` can still commit in PostgreSQL *after* G2 passes and *before* or *during* native `collection.upsert()` / Gemini `httpx.AsyncClient` I/O (`<= 15s`). That already-running single external operation runs cleanly without OS thread preemption: Gemini output is discarded at the next gate, any straggler physical Chroma chunks write strictly into isolated unqueryable `staged_vector_version` keys (never touching search or live data), and **G1–G5 prevent any further batches, version activation, job completion, or dataset resurrection**.
     3. **Eventual Physical Cleanup:** Immediately after PG commit, `delete_dataset()` performs best-effort synchronous Parquet/Chroma deletion. `ModelReconcilerWorker` executes eventual idempotent cleanup across **all orphan/straggler cases**: (a) straggler physical chunks from in-flight `collection.upsert()` calls completing post-delete, (b) transient physical purge failures in `delete_dataset()` or aborted workers, (c) repeated idempotent retry passes across subsequent `30s` / periodic Reconciler cycles, (d) enforcing a **`>= 5-minute` safety grace period** (`staged_at` UTC epoch metadata, or conservative in-memory `first_seen_unlinked_at` fallback when `staged_at` is absent on legacy chunks), (e) vectors belonging to deleted PG `datasets` (`dataset_storage_tombstones` / absent `datasets` rows), and (f) unlinked/orphaned `staged_vector_version` namespaces absent from both PG `datasets.active_vector_version` and active `processing_jobs.staged_vector_version` (`status IN ('pending', 'processing')`).
   - Heartbeat interval `20s`, lease TTL `120s`, sweeper interval `30s`, `max_attempts = 4` (`30s / 60s / 120s` backoff across retries 1–3, terminal `failed` on Attempt 4), proactive `ownership_lost.set()` past `last_confirmed_expiry - 20s`.
5. **Risks:** Orphan scrubber racing a freshly started worker (`mitigation`: enforce active PG `datasets.active_vector_version` + `processing_jobs.staged_vector_version` ownership check AND deterministic `staged_at` / `first_seen_unlinked_at` 5-minute grace age before delete); holding `LockNS 2001` across slow disk operations (`mitigation`: acquire `LockNS 2001` only inside millisecond PG commit/delete TX).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** Heartbeat `rowcount == 0` -> instant `ownership_lost.set()`; all 5 fencing gates (G1–G5) abort cleanly when `Dataset`/`ProcessingJob` row vanishes (without asserting PG-check/Chroma atomicity); transient PG error past `last_confirmed_expiry - 20s` -> self-fence; `reconciler.stop_event` blocks new `to_thread` dispatches; orphan scrubber skips chunks `< 5m` old (`staged_at` / `first_seen`) and idempotently deletes chunks `>= 5m` old across deleted PG datasets, unlinked staged versions, and repeated retry after simulated physical delete failure.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):**
   - **Barrier Concurrency Test (`test_delete_during_active_ingestion_never_resurrects`, `datalens_test`):** Inject barrier synchronization pausing an active ingestion worker at (a) batch boundary (`G1`), (b) pre-Chroma `upsert` (`G2` — plus controlled post-G2/pre-`upsert` commit race proving non-atomic straggler isolation), (c) inside simulated in-flight Gemini HTTP / `collection.upsert()` call, and (d) immediately pre-activation (`G3–G5`); execute concurrent `DELETE /datasets/{id}`; verify `DELETE` commits PG immediately under `LockNS 2001`, `/chat`, `/datasets`, `/filter`, and `/jobs/{id}` return `404`/empty search **immediately** upon PG commit regardless of Chroma state, **stale worker never activates vectors or resurrects the deleted `Dataset`**, any in-flight `collection.upsert()` straggler chunks remain invisible in isolated `staged_vector_version`, and best-effort purge + Reconciler eventual scrubber (explicitly testing simulated physical-delete failure -> retry on subsequent tick + `>= 5m` grace behavior) removes all residual vectors cleanly; plus verify deleting an `EPHEMERAL_EXPIRED` dataset whose disk files are already missing deletes the PG row cleanly (HTTP `200`, zero false `404`).
   - Stale Epoch 1 writes vs Epoch 2 completion -> scrubber purges Epoch 1 + superseded `'v1'`.
8. **System Tests (`PLANNED — NOT EXECUTED`):** Kill heartbeat / simulate slow worker across `120s` (or configurable test TTL `2s`) -> `SKIP LOCKED` sweeper reclaims -> Epoch 2 completes cleanly.
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-07`, `SD-02`, `SD-05`, `SD-07`, `SD-14`.
10. **Explicit Completion Criteria:** `ModelReconcilerWorker` never holds PG transactions open across `asyncio.to_thread`; deletion mid-ingestion enforces all 5 fencing gates (`G1–G5`), immediate logical `404` search invisibility, zero dataset resurrection or stale activation, and eventual idempotent orphan/tombstone cleanup across purge failures, post-delete straggler upserts, deleted PG datasets, unlinked staged versions, and `>= 5m` grace; worker claims, renews, sweeps, and scrubs cleanly.

---

## Step 6: Process-Isolated Chroma Preflight Probe & Render Free Boot Reconciliation (`D1`)

1. **Objective:** Prevent corrupt `ChromaDB 1.5.9` HNSW/pickle files from crash-looping the serving FastAPI API via a short-lived isolated verification subprocess, and reconcile PG metadata vs ephemeral disk Parquet vs Chroma indexes cleanly at boot on approved **Render Free (`$0/month`)**.
2. **Exact Expected Components and Files:**
   - **Create:** `backend/services/data/vector_preflight.py` (CLI-invokable child subprocess probe + parent quarantine/reconciler coordinator)
   - **Modify:** `backend/config.py` (storage paths / preflight settings), `backend/dataset_manager.py` / `backend/services/ml/reconciler.py` (boot reconciliation helper marking wiped ephemeral datasets `EPHEMERAL_EXPIRED` -> `0` retries, vs enqueueing `REBUILD_REQUIRED` `vector_rebuild` ONLY when source Parquet still exists intact on the live container's ephemeral disk, routing `vector_rebuild` enqueue through `JobQueueService.enqueue_job(..., user_id=dataset.user_id)`)
3. **Dependencies:** Steps 1, 3, 4, 5.
4. **Implementation Boundaries:**
   - Preflight child subprocess MUST exit completely before the parent opens `ChromaVectorStore` in-process (strict single-writer `PersistentClient` discipline).
   - Child probe dynamically reads collection dimensions and tests real sample vectors from active `vector_version`s (zero hardcoded `[0.0]*768` synthetic probes!).
   - Under approved Render Free (`$0/mo`), container restarts, redeploys, and 15m idle spin-downs wipe both `./dataset_storage` and `./chroma_db` -> boot reconciliation transitions missing Parquet datasets strictly to `EPHEMERAL_EXPIRED` with `0` crash retries (never attempting impossible auto-rebuilds). `vector_rebuild` (`REBUILD_REQUIRED`) executes **solely** when source Parquet is verified present on live container disk alongside PG recipe `(embedding_model, embedding_dimension, chunker_config)`, **non-null `dataset.user_id`**, and **no existing active `'ingestion'` or `'vector_rebuild'` job** (`status IN ('pending', 'processing')`) via `JobQueueService.enqueue_job()` (failing closed / logging error without creating unowned queue rows if legacy `dataset.user_id is None`).
5. **Risks:** Subprocess cold start adding latency (`mitigation`: cap probe timeout `<= 10s`, sample representative active vectors so boot stays `< 1–2s`).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** Boot reconciler matrix tests across all combinations of `(PG READY/PENDING, Parquet present/missing, Preflight pass/fail, legacy user_id=None)` verifying exact state transitions (`AVAILABLE`, `EPHEMERAL_EXPIRED`, in-container-only `REBUILD_REQUIRED`, and fail-closed `user_id=None` rebuild skip).
7. **Integration Tests (`PLANNED — NOT EXECUTED`):**
   - Delete Parquet + Chroma while PG rows say `'READY'` (simulating Render Free restart/hibernation wipe): verify clean `EPHEMERAL_EXPIRED` transition (`0` retries), open jobs marked `'failed'` with clear message, zero false `"READY"`.
   - Corrupt `index_metadata.pickle` (truncated EOF bytes) on disk *while live container Parquet exists* (`datalens_test` + real Chroma dir): verify child probe exits non-zero, parent boots healthy (`200`), quarantines corrupt store, marks `REBUILD_REQUIRED`, and re-indexes via `JobQueueService` with `user_id=dataset.user_id`!
8. **System Tests (`PLANNED — NOT EXECUTED`):** Simulate native child abort (`SIGABRT` / `os.kill(SIGSEGV)`) during preflight probe verifying FastAPI parent survives and enters degraded recovery cleanly.
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-09`, `ARC-10`, `SD-09` prerequisites.
10. **Explicit Completion Criteria:** Parent API survives corrupt HNSW without crash-looping; wiped Free-tier disk never causes silent `"READY"`/`404` split-brain; transient live-container Chroma corruption with intact Parquet and valid `dataset.user_id` rebuilds cleanly.

---

## Step 7: `/upload` & `/jobs/{job_id}` Contract, Chained Signal Shutdown (`T+0` -> `T+ε`) & `EPHEMERAL_EXPIRED` Frontend UX

1. **Objective:** Replace `BackgroundTasks` ingestion in `/upload` using `JobQueueService.enqueue_job()`, harden and extend existing `GET /jobs/{job_id}` (`backend/app.py:1128-1166`), apply the unified PG pool configuration (`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` matching `int(...)` in `db/config.py:84`), install main-thread chained signal shutdown coordination (`T+0` schedule -> `T+ε` drain callback + `8.0s` `lifespan` wait cap) accurately reflecting concurrent Uvicorn/worker shutdown ordering (Correction D), and implement frontend job polling & `EPHEMERAL_EXPIRED` re-upload UX.
2. **Exact Expected Components and Files:**
   - **Modify (Backend):** `backend/app.py` (`lifespan`, main-thread chained signal hook, `/upload`, `get_job_status` `/jobs/{job_id}`, `/health`), `backend/db/config.py` (`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` / `pool_timeout=5`)
   - **Modify (Frontend):** `frontend/src/context/DataContext.jsx` (`/api/jobs/{job_id}` polling & expired state handling), `frontend/src/utils/apiClient.js` (`parseApiError` HTTP `410` / `storage_expired` re-upload CTA), `frontend/src/components/Navigation/DatasetNavigator.jsx` & `frontend/src/components/Common/ErrorRecoveryCard.jsx` (`EPHEMERAL_EXPIRED` status badge & re-upload prompt)
3. **Dependencies:** Steps 2, 3, 4, 5, 6.
4. **Implementation Boundaries:**
   - **Upload Wiring (`Issue B`/`C`, Correction A):** Remove `background_tasks.add_task(ingestion_pipeline.run_ingestion, ...)` (`app.py:384-391`); insert `Dataset` + call `JobQueueService.enqueue_job(..., user_id=current_user.id, status="pending", max_attempts=4)` inside single atomic `/upload` PG transaction (non-null `user_id` guaranteed); add `"job_id"`, `"indexing_status"`, `"storage_state"` additively to `/upload` response (`app.py:404`) without breaking existing response keys.
   - **Existing `GET /jobs/{job_id}` Hardening & Extension (`Issue C`, `app.py:1128-1166`):**
     - Fail closed if `ProcessingJob.user_id` is `NULL`; join `Dataset` (`ProcessingJob.dataset_id == Dataset.id`) filtering `ProcessingJob.id == job_uuid AND ProcessingJob.user_id == current_user.id AND Dataset.user_id == current_user.id AND ProcessingJob.user_id.is_not(None)`; preserve non-disclosure `404` on invalid/missing/foreign/`NULL`-owner IDs.
     - Normalize `"dataset_id": str(job.dataset_id)` (line `1159`) and add backward-compatible fields `attempt_count`, `max_attempts`, `available_at`, `shutdown_yield_count`, `dataset_indexing_status`, and `storage_state` while keeping all 7 existing keys intact.
   - **Shutdown Coordinator (`Issue A`, `uvicorn/server.py:281-312, 351-356`, Correction D):** Because Uvicorn `Server.shutdown()` begins closing listening sockets and draining HTTP (`_wait_tasks_to_complete`, `--timeout-graceful-shutdown 8`) **before** calling `self.lifespan.shutdown()`, `lifespan` startup on `threading.main_thread()` captures Uvicorn's `signal.getsignal` (`SIGINT`/`SIGTERM`/`SIGBREAK`) and installs a chained handler. At **`T+0`** (signal receipt, `E1`), the handler calls `loop.call_soon_threadsafe(begin_graceful_drain)` (guaranteeing callback scheduling, not instantaneous execution) and invokes Uvicorn's original `handle_exit` (`should_exit = True`). From `T+0`, **Uvicorn's HTTP drain track (`server.close()` -> `_wait_tasks_to_complete`) and the app's drain track (`E2` `begin_graceful_drain()` -> `E3` worker stops claiming -> `E4` active work yields/completes) run concurrently — NOT in a guaranteed strict `1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7 -> 8` sequential order** (for example, `E5` HTTP drain completion can occur *before* `E4` when HTTP traffic finishes earlier, or *after* `E4` when streaming requests linger). At **`T+ε` (`E2`)**, `begin_graceful_drain()` sets `app.state.shutting_down = True` (best-effort pre-close `/health 503` while PG check keeps `2.0s` timeout), `worker.shutdown_event.set()`, and `reconciler.stop_event.set()`. **Only after `E5` HTTP drain finishes (`server.py:311`)** does `lifespan` `finally:` (`E6`) run (and also handles non-signal `TestClient` teardown sequentially; `TestClient` alone cannot verify OS signal handling or process exit), wrapping worker/reconciler coroutine wait in `asyncio.wait_for(..., timeout=8.0)`, restoring signal handlers, and calling `await close_db()` (`E7`), after which CPython interpreter teardown reaches `E8` (OS process exit). **`asyncio.wait_for()` and task cancellation do NOT terminate running native or AnyIO threads, Uvicorn's graceful shutdown timeout does NOT prove OS process exit, and `E7` (`close_db`) + `E8` (OS exit) must be measured independently.**
   - **Frontend Expired/Polling Contract (`D1`):** Poll `/api/jobs/{job_id}` from `DataContext.jsx` on upload (stopping cleanly on `completed`/`failed`/`EPHEMERAL_EXPIRED`); show clear `"Session Expired — Re-upload Required"` UI banner and `ErrorRecoveryCard` action on `storage_state === 'EPHEMERAL_EXPIRED'` or HTTP `410`.
5. **Risks:** Holding ASGI startup healthchecks while sweeping large queues, or signal handler restoration bugs across repeated test lifespans (`mitigation`: bounded `LIMIT 50` boot sweep inside worker startup, save/restore exact `prev_handler` per signal strictly on main thread).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):**
   - `/upload` mock test verifying additive `job_id` key + non-null `user_id` via `JobQueueService.enqueue_job()` + zero `BackgroundTasks` ingestion scheduling.
   - `GET /jobs/{job_id}` unit/auth tests: valid owner returns all legacy + additive keys with `dataset_id` as string; cross-tenant request returns `404`; `NULL` `user_id` row returns `404`; expired dataset shows `storage_state: "EPHEMERAL_EXPIRED"`.
   - `/health` returning `503` when `app.state.shutting_down = True`; main-thread signal chain test confirming `prev_handler` still runs.
   - Frontend Vitest specs for `apiClient.js` (`410` `storage_expired`), `DataContext.jsx` job polling, and `DatasetNavigator.jsx` expired badge.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):**
   - Full API E2E on `datalens_test`: `POST /upload` -> `GET /jobs/{job_id}` (`pending -> processing -> completed`) -> `POST /chat` returning verified citations!
   - Multi-tenant isolation extension (`test_user_isolation.py` + `GET /jobs/{job_id}` Dataset join + `410` vs `404` boundary).
   - Pool saturation test (`25` concurrent uploads + chats + `/health` under low test `max_connections`) confirming zero deadlocks and `< 2s` `/health`.
8. **System Tests (`PLANNED — NOT EXECUTED`):** Spawn a **real `uvicorn app:app --workers 1 --timeout-graceful-shutdown 8` subprocess** (`TestClient` alone is insufficient) across three load profiles — *(a) active worker + idle HTTP, (b) active worker + slow streaming HTTP request, and (c) blocked AnyIO `get_dataset_profile` thread (`SD-17`)* — send `SIGTERM`, and record an **observable monotonic timestamped timeline (`T+ms`) measuring all 8 shutdown events independently while allowing legitimate concurrency/overlap** rather than assuming sequential `1..8` order: `E1` signal received (`T+0`), `E2` drain callback executed (`T+ε`), `E3` worker stops claiming new jobs, `E4` active work yields/completes (`attempt_count` refunded, `shutdown_yield_count = 1`; may complete before or after `E5`), `E5` HTTP request drain completes (concurrent track with `E2–E4`), `E6` lifespan cleanup executes (strictly after `E5`), `E7` database resources disposed (`close_db()` inside `E6`), and `E8` OS process exits (independently measured PID termination vs platform `SIGKILL` under blocked AnyIO/native thread).
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `SD-02`, `SD-03`, `SD-06`, `SD-08`, `SD-10`, `SD-11`, `SD-17`, `ARC-02`, `ARC-10`, `ARC-11`.
10. **Explicit Completion Criteria:** Zero `BackgroundTasks` ingestion remaining in `app.py`; `/upload -> /jobs/{id} -> /chat` + `GET /jobs/{id}` isolation verified E2E; real Uvicorn subprocess `SIGTERM` captures timestamped evidence for all 8 independent shutdown events (`E1..E8`) with concurrent overlap semantics; frontend handles `/jobs/` & `EPHEMERAL_EXPIRED` `410` cleanly.

---

## Step 8: Legacy `api/` Fail-Closed Guard, Free-Tier `render.yaml` & Documentation Alignment (`D1`, `D6`)

1. **Objective:** Prevent legacy `api/*.py` routes from ever bypassing PostgreSQL in production while keeping offline test harnesses passing, retain Render Free (`plan: free`) in `render.yaml` with `--timeout-graceful-shutdown 8`, and update `DEPLOYMENT_ARCHITECTURE.md` cleanly for `D1`, `GET /jobs/{job_id}`, and `EPHEMERAL_EXPIRED`.
2. **Exact Expected Components and Files:**
   - **Modify:** `api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py` (fail-closed `410/503` dependency when `APP_ENV == "production"` or `DATABASE_URL` configured)
   - **Modify:** `render.yaml` (retain `plan: free`, `STORAGE_ENGINE=disk`, `DATASET_STORAGE_DIR=./dataset_storage`, `CHROMA_PERSIST_DIR=./chroma_db`; append `--timeout-graceful-shutdown 8` to `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1 --timeout-graceful-shutdown 8`), `DEPLOYMENT_ARCHITECTURE.md` (document approved Render Free `$0/mo` `EPHEMERAL_EXPIRED` contract, owner `410`, and `/jobs/{job_id}` polling; remove Starter `/data` mount instructions)
3. **Dependencies:** Step 7 (`D1` already locked at Gate 0).
4. **Implementation Boundaries:**
   - **Never** add Starter plan or `/data` persistent disk mounts to `render.yaml`.
   - **Never** create a root `vercel.json` (`test_deployment_architecture.py:130` explicitly forbids it).
   - **Never** alter non-PG test expectations used by `test_deployment_architecture.py` and `test_serverless_lifecycle.py` when `DATABASE_URL` is unset.
5. **Risks:** Accidentally breaking existing CI tests in `test_serverless_lifecycle.py` via over-broad environment checks (`mitigation`: gate fail-closed block strictly on `APP_ENV == "production"` or non-empty `DATABASE_URL` setting, verified immediately against both existing test files).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** Test `api/index.py` with `APP_ENV=production` and with `DATABASE_URL=postgresql://...` -> assert HTTP `410/503` & `0` `BackgroundTasks` calls.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Re-run unmodified `backend/tests/test_deployment_architecture.py` and `backend/tests/test_serverless_lifecycle.py` in full.
8. **System Tests (`PLANNED — NOT EXECUTED`):** Validate `render.yaml` YAML syntax (`plan == "free"`, `--workers 1 --timeout-graceful-shutdown 8`, `./dataset_storage`, `./chroma_db`).
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Directly advances `ARC-12`, `D1`, `D6`.
10. **Explicit Completion Criteria:** Both existing deployment/serverless test suites pass 100%; production/DB-configured `api/*` fails closed cleanly; `render.yaml` and `DEPLOYMENT_ARCHITECTURE.md` match approved `D1` (`Render Free, $0/mo`).

---

## Step 9: Chaos Fault-Injection (`50-Run SIGKILL`), Python `3.13.5` / `512MB` Container Verification & Step 1 Closure Gate

1. **Objective:** Close all remaining `[UNVERIFIED RISK]` empirical items through automated chaos testing, runtime parity checks, memory ceiling profiling, and full backend + frontend regression verification before authorizing Mission 03 Step 2.
2. **Exact Expected Components and Files:**
   - **Create (Planned Test Modules):** `backend/tests/test_chroma_crash.py`, `backend/tests/test_ingestion_fencing.py`, `backend/tests/test_shutdown_lifecycle.py`
3. **Dependencies:** Steps 1–8 complete.
4. **Implementation Boundaries:**
   - Strictly uses isolated temp vector/parquet directories and `datalens_test` PostgreSQL.
   - Does **not** introduce Mission 03 Step 2 (`ComputePermitPool`) code.
   - All fault-injection, container, and regression runs below remain **`PLANNED, NOT EXECUTED`** until Step 9 execution post-authorization.
5. **Risks:** Discovering real HNSW corruption patterns in `ChromaDB 1.5.9` on Python `3.13.5` or tighter `512MB` RSS headroom (`mitigation`: document exact survival metrics honestly, quarantine and preserve failing test artifacts, verify isolated preflight quarantines corrupt Chroma -> `REBUILD_REQUIRED` when Parquet survives or clean `EPHEMERAL_EXPIRED` when wiped, and tune batch/GC sizes before closure).
6. **Unit Tests (`PLANNED — NOT EXECUTED`):** Clean pass across all backend + frontend unit suites and frontend production lint/build.
7. **Integration Tests (`PLANNED — NOT EXECUTED`):** Full backend `pytest` suite against `datalens_test` (zero skipped/weakened tests).
8. **System / Chaos Tests (`PLANNED — NOT EXECUTED`):**
   - **Bounded 50-Run `SIGKILL` Chroma Experiment (`test_chroma_crash.py`, `PLANNED — NOT EXECUTED`, Correction B):**
     - **Explicit Allocation (`50` Total Runs = `10` Runs × `5` Interruption Points):**
       1. **Vector Insertion (`upsert`) — `10` runs:** `6` staging `'v2'` over live `'v1'` mid-`collection.upsert()`, `4` initial upload `'v1'` mid-`upsert`.
       2. **Version Activation — `10` runs:** `5` pre-PG commit (post-Verification Contract), `5` immediately post-PG `active_vector_version` commit prior to old-version cleanup.
       3. **Dataset Deletion — `10` runs:** `5` post-PG `DELETE` commit during best-effort physical purge, `5` concurrent `DELETE` race against mid-batch active ingestion.
       4. **Index Persistence & Shutdown (`SQLite WAL` / `index_metadata.pickle` / `.bin` HNSW) — `10` runs:** `5` `SIGKILL` mid-`PersistentClient` flush/compaction, `5` `SIGTERM ->` interrupted flush `SIGKILL`.
       5. **Recovery & Reconciliation — `10` runs:** `5` mid-boot reconciliation / `vector_rebuild`, `5` mid-`ModelReconcilerWorker` tombstone / orphan-vector scrub.
     - **Timing Design & Exact Reproducibility Log:** Within each `10`-run scenario, execute **`5` deterministic hook/barrier-aligned `SIGKILL` runs** (exact operation boundaries) plus **`5` seeded pseudo-random millisecond-offset `SIGKILL` runs** (`random.Random(run_seed)` over `[1ms..T_op_ms]`) to probe mid-C++/Rust I/O windows (`25` deterministic + `25` seeded-jitter = `50` total runs). Persist an immutable per-run JSON manifest recording `run_id (1..50)`, `scenario`, `sub_case`, `timing_mode`, `master_seed`, `run_seed`, `jitter_ms`, `dataset_rows`, `chunk_count`, `vector_dim`, `python_version`, `chromadb_version`, `preflight_exit_code`, and `outcome`.
     - **Mandatory 6 Recovery Invariants:** Across every executed run, restart + recovery MUST uphold all 6 invariants: (1) zero false `"READY"` states when vectors/Parquet are missing or corrupt, (2) uncommitted `staged_vector_version` chunks never exposed to search/`/chat`, (3) live `'v1'` remains intact and queryable whenever present and preflight passes, (4) deleted datasets never resurrect or return to search (`404`), (5) isolated `vector_preflight.py` detects SQLite/`pickle`/HNSW `SIGSEGV` corruption without crash-looping the parent FastAPI API (driving `REBUILD_REQUIRED` if Parquet survives in live container or `EPHEMERAL_EXPIRED` if wiped), and (6) repeated recovery/reconciliation after consecutive crashes is idempotent (`attempt_count` not double-incremented; tombstones/orphan scrub resume cleanly).
     - **Formal Outcome Definitions & Corrupt-State Artifact Preservation:**
       - **`PASS`:** All applicable invariants (1–6) hold, parent API boots HTTP `200`, and post-recovery state converges cleanly. Closure gate requires `50/50` targeted fault hits passing with `0` `FAIL` outcomes and `0` unresolved `INCONCLUSIVE` runs.
       - **`FAIL`:** Any violation of Invariants 1–6 (parent API crash-loop, uncommitted staged vectors served, deleted dataset resurrected, silent `'v1'` loss without quarantine/`REBUILD_REQUIRED`, double-incremented attempt, or stuck recovery). On **any `FAIL`** (or unexpected corruption), the harness preserves a read-only artifact bundle (`./chroma_db` copy, `./dataset_storage` snapshot, preflight stderr/exit code, PG table dump, and seed manifest) under `test_artifacts/chroma_crash_failures/<run_id>/` for post-mortem diagnosis rather than deleting it.
       - **`INCONCLUSIVE`:** Infrastructure/timing miss outside system under test (e.g., `SIGKILL` fired after child exited/completed, or test fixture failure). Never counted as `PASS`; harness timing is calibrated and the scenario re-executed until all `50` fault hits land cleanly inside their target windows.
     - **Bounded-Evidence Qualification:** Strictly a **bounded empirical experiment** (50 controlled fault injections under test workloads) providing observable regression confidence — **not** exhaustive proof against every possible `ChromaDB 1.5.9` SQLite WAL / HNSW corruption mode.
   - **Python `3.13.5` + `512MB` Cgroup Container Benchmark (`PLANNED — NOT EXECUTED`):** Run production image on `python:3.13.5-slim` (`--memory=512m`) performing concurrent 25MB CSV upload -> `GET /jobs/{id}` polling -> Parquet write -> Chroma indexing -> `/chat` -> real-Uvicorn-subprocess `SIGTERM`, measuring peak RSS vs `512MB` and capturing independent monotonic timestamps for all 8 shutdown events `(E1..E8)` with legitimate concurrent overlap (`Correction D`) and honest OS exit behavior (`SD-17`).
9. **Acceptance Tests (`SD-*` / `ARC-*`):** Final implementation & verification closure gate across **all `SD-01..SD-18`** (honestly preserving `SD-17` native-thread limitation as `PASS WITH LIMITATIONS`) and **all `ARC-01..ARC-14`**, plus `git diff --check`.
10. **Explicit Completion Criteria:**
    - Architecture Documentation Closure is already complete (`D1–D6`); Implementation and Verification Closure completes **only** after 100% pass across full backend test suite + frontend lint/build/tests + planned integration + `50/50` passing targeted runs in the bounded `SIGKILL` experiment + Python `3.13.5`/`512MB` real-Uvicorn container test (no skipped/relaxed assertions).
    - `git diff --check` clean.
    - Explicit closure sign-off unblocking **Mission 03 Step 2 (`ComputePermitPool`)**.

# DataLens Analytics — Phase 08, Mission 03, Step 1
# Architecture Correction Review & Defensible Revised Plan

**Execution Mode:** STRICT READ-ONLY (Independent Adversarial Architecture Review)  
**Reviewed Document:** [`mission03_step1_architecture_remediation_plan.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_architecture_remediation_plan.md)  
**Deliverable:** [`mission03_step1_architecture_correction_review.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_architecture_correction_review.md)  
**Governance Authority:** `AGENTS.md` (Repository Policy) & Global Agent Skills Protocol  
**Previous Verdict:** `READY WITH OPEN DECISIONS` (Rejected)  
**Corrected Verdict:** **`NOT READY`**

---

### Epistemic Classification Legend

Every consequential statement in this review is tagged explicitly:
- **`[VERIFIED FACT]`**: Directly observed in repository files, Alembic migrations, installed `.venv` runtime dependencies, or Context7 / Render authoritative documentation.
- **`[CONFIRMED DEFECT]`**: Verified contradiction, missing safeguard, silent acceptance-criteria drift, or broken guarantee in `mission03_step1_architecture_remediation_plan.md` or current DataLens source code.
- **`[TECHNICAL INFERENCE]`**: Sound deduction derived directly from verified facts and language/runtime semantics.
- **`[PROPOSED DESIGN]`**: Corrected architectural mechanism, schema, or contract not yet implemented.
- **`[UNVERIFIED RISK]`**: Empirical runtime behavior (C/Rust crash corruption, peak container memory under concurrency, upstream platform timing) unprovable without execution.
- **`[OPEN DECISION]`**: Architectural/product choice requiring explicit user approval before schema migrations or implementation begin.

---

### Methodology: Skills Inspected & MCP Resources Used

1. **Selected Curated Skills (complete `SKILL.md` read prior to review):**
   - `python-fastapi-development` — FastAPI lifespan, async/sync concurrency boundaries, SQLAlchemy session lifecycle.
   - `backend-architect` — API boundaries, queue decoupling, failure isolation, graceful degradation.
   - `database-architect` — PostgreSQL locking (`SKIP LOCKED`), fencing tokens, expand/contract migrations, pool sizing.
   - `senior-architect` — Cross-store consistency analysis, distributed failure modes, tradeoff evaluation.
   - `systematic-debugging` — Root-cause tracing across upload, ingestion, chat, deletion, and shutdown execution paths.
   - `testing-qa` — Fault injection, concurrency, crash recovery, resource exhaustion, and non-executed STLC strategy.
   - `concise-planning` & `writing-plans` — Dependency-gated sequencing and decision-prerequisite ordering.
   - `security-audit` — Tenant isolation invariants (`user_id` scoping), fail-closed metadata/vector filtering, symlink/path-traversal boundaries.
2. **MCP & Documentation Tools:**
   - **Context7 MCP (`resolve-library-id`, `query-docs`):** Verified ChromaDB internal embedded storage components (`SqliteDB`, `SqliteLog`, `LocalHnswIndex`, `RustBindingsAPI`, matching installed `.venv` `chromadb 1.5.9`) and resolved Uvicorn docs (`0.54.0` installed locally).
   - **Render Platform Docs (`search_web` on `render.com`):** Verified Free web service constraints (15-minute idle spin-down, ephemeral local filesystem wiped on spin-down/restart/redeploy, persistent disks excluded from Free tier, `SIGTERM` followed by default `30s` `maxShutdownDelaySeconds` before `SIGKILL`).

---

## 1. Executive Summary

- **`[CONFIRMED DEFECT]` Verdict Rejection:** The prior plan (`mission03_step1_architecture_remediation_plan.md:973`) issued `READY WITH OPEN DECISIONS` while containing at least **seven structural defects**, **four physically impossible/unfounded guarantees**, and **silent alteration of canonical `SD-*` acceptance criteria**. Under this review, the remediation plan is **NOT READY** for implementation approval.
- **`[CONFIRMED DEFECT]` Fatal Bug in Proposed Vector Replacement (Workstream D):** Existing `TokenRowChunker.chunk()` (`backend/services/ai/rag/chunker.py:93-95, 131-133`) generates primary-key ChromaDB IDs from `dataset_id`, `row_start`, and `row_end` **without `vector_version`**. Staging `"v2"` chunks into the shared `datalens_rag_v2` collection (`backend/services/data/vector_store.py:92, 112`) silently **overwrites `"v1"` chunks in place**, destroying the rollback guarantee claimed in Workstream D (`remediation_plan.md:430-487`).
- **`[CONFIRMED DEFECT]` Disproved `<= 20s` / `T+21.0s` Process Exit Guarantee (Workstreams A & G):** Verified Uvicorn `0.54.0` source (`.venv/Lib/site-packages/uvicorn/server.py:281-312`) proves `--timeout-graceful-shutdown 20` governs **only** `_wait_tasks_to_complete()` (HTTP connections & Starlette request tasks), running **before** `await self.lifespan.shutdown()`, which awaits `self.shutdown_event.wait()` with **no timeout** (`uvicorn/lifespan/on.py:64-76`). Moreover, `app.py:1039` uses `run_in_threadpool` -> AnyIO `run_sync(..., abandon_on_cancel=False)` (`CancelScope(shield=True)` on non-daemon `WorkerThread`), `reconciler.py` uses `asyncio.to_thread()` (joined at CPython `_python_exit`), and `api_helpers.py:1058` invokes **synchronous** `Retriever.retrieve()` (ChromaDB + synchronous `httpx.Client(timeout=30.0)`) directly inside `async def chat()`. Uvicorn CLI flags alone cannot guarantee bounded OS process termination when threads block in native code or sync I/O.
- **`[CONFIRMED DEFECT]` Missing Fencing & State Machine Contradictions (Workstreams B & C):** PostgreSQL `FOR UPDATE SKIP LOCKED` + lease expiration provides **at-least-once delivery**, not exactly-once execution. Without monotonically increasing `claim_epoch` fencing tokens, conditional database updates (`WHERE ... AND claim_epoch = :epoch`), and version-isolated side effects, a stalled Worker A resuming after lease expiration corrupts active state (`FS-04` is NOT auto-safe). Additionally, `remediation_plan.md` contradicts itself on states (`CLAIMED` at line `29`, omitted at `353`), references nonexistent `attempts` vs `attempt_count`, omits `available_at` backoff columns, leaves startup sweeper vulnerable to race conditions, and misses `DatasetManager`'s costly full-Parquet rewrites on status updates (`backend/dataset_manager.py:1107-1109, 1120-1122`).
- **`[CONFIRMED DEFECT]` Contradictory Render Free Tier Assumptions (Workstreams E & F):** `DEPLOYMENT_ARCHITECTURE.md:53` and `render.yaml:11-23` confirm `./dataset_storage` and `./chroma_db` share an **ephemeral** container filesystem wiped on 15-minute spin-down, restart, or redeploy. Thus Workstream E's headline recovery claim—rebuilding ChromaDB *"from existing disk Parquet datasets without requiring user re-uploads"* (`remediation_plan.md:528`)—is **impossible across container replacement/spin-down** on Render Free Tier while external PostgreSQL still holds `datasets` rows. Co-locating FastAPI + Parquet + Chroma Rust HNSW + Gemini HTTP + scikit-learn in a single `512MB` RAM Free container also remains an unverified OOM hazard.
- **`[CONFIRMED DEFECT]` Acceptance Criterion Governance Drift:** `mission03_shutdown_safety_final_verification_and_closure.md:328-351` silently redefined `SD-01, SD-05, SD-06, SD-09, SD-11, SD-14, SD-17, SD-18`, and `remediation_plan.md` dropped `SD-06` and `SD-11` while creating unsanctioned `SD-*-A/B/C/D` suffixes. Canonical definitions from `correction_review.md:433-453` and `final_closure_review.md:224-244` are restored verbatim in Section 13 alongside new `ARC-01..ARC-12` IDs.

---

## 2. Previous Review Objections

Every major objection raised against `mission03_step1_architecture_remediation_plan.md` was independently audited against the codebase and runtime packages:

| # | Prior Review Objection | Verification Status | Independent Source Evidence & Corrected Assessment |
|---|---|---|---|
| **1** | Claimed `<= 20s` / `T+21.0s` shutdown guarantee from Uvicorn flag + 15s lifespan budget is false. | **`[CONFIRMED DEFECT]`** | Verified in `.venv/.../uvicorn/server.py:296-312` (`timeout_graceful_shutdown` wraps only `_wait_tasks_to_complete()` BEFORE `lifespan.shutdown()`; lifespan has no Uvicorn timeout) and `uvicorn/lifespan/on.py:70`. Non-daemon AnyIO `WorkerThread`s (`anyio/_backends/_asyncio.py:1081`) and default `asyncio.to_thread` threads block `_python_exit()`. Hard OS termination still relies on supervisor `SIGKILL` (`render` ~30s or external process supervisor). |
| **2** | `FOR UPDATE SKIP LOCKED` + lease without fencing permits split-brain / stale commits (`FS-04`). | **`[CONFIRMED DEFECT]`** | Verified in `remediation_plan.md:268-302`. Lease renewal fails or stalls -> Worker B reclaims job -> Worker A resumes without Epoch check and overwrites `status`, `active_vector_version`, or deletes vectors. Requires monotonic `claim_epoch` + conditional writes + staging-version isolation. |
| **3** | State machine contradicts itself (`CLAIMED`, `READY`, `FAILED`, `attempts`), misses retry delay columns, and relies only on startup sweeping. | **`[CONFIRMED DEFECT]`** | Verified: `remediation_plan.md:29` uses `CLAIMED`; line `292` uses `'processing'`; line `353` uses `[PENDING]->[PROCESSING]->[READY]`; line `389` specifies `30s * 2^(attempt-1)` with zero `available_at` column in DDL (`253-260`). Startup-only sweep fails to reclaim crashed jobs inside long-lived API containers and lacks `SKIP LOCKED` (`365-372`). |
| **4** | `count == len(chunks)` verification & shared-collection Blue-Green design fail under real Chroma semantics. | **`[CONFIRMED DEFECT]`** | **Worse than suspected:** `chunker.py:93-95, 131-133` generates `chunk_id` WITHOUT `vector_version`, so `vector_store.upsert` (`vector_store.py:92, 112`) **overwrites `"v1"` chunks with `"v2"` in place!** Additionally `count()` misses 0-chunk datasets, dimension mismatches, duplicate/colliding IDs, empty vectors, and wrong metadata; `_context_cache` (`api_helpers.py:514-515`) lacks `vector_version`. |
| **5** | Chroma startup probe (`count()` + `[0.0]*768`), global `./chroma_db` quarantine, and "rebuild without re-upload" ignore native crashes and Render Free ephemeral disk. | **`[CONFIRMED DEFECT]`** | Verified: `chromadb 1.5.9` defaults to `RustBindingsAPI` (`chromadb/config.py:120`) + `PersistentData` `pickle.load` (`local_persistent_hnsw.py:74-76`). Corrupt HNSW/pickle inside `lifespan` crashes the entire API container before healthcheck! Quarantine wipes all tenants' vectors; `[0.0]*768` fails/no-ops on empty collections or non-768 models; Parquet rebuild is impossible after Render Free ephemeral container reset (`DEPLOYMENT_ARCHITECTURE.md:53`). |
| **6** | Single-container dual-role topology ignores RAM/CPU/pool/lock hazards on Render Free 512MB RAM and `PYTHON_VERSION` parity. | **`[CONFIRMED DEFECT]`** | Verified: `render.yaml:11` (`plan: free`), `render.yaml:14-15` (`PYTHON_VERSION: "3.13.5"` vs local 3.12), `db/config.py:82-83` (15 conns/engine), synchronous `retriever.retrieve()` on FastAPI event loop (`api_helpers.py:1058`), and `DatasetManager` rewriting full Parquet files on metadata flips (`dataset_manager.py:1107-1122`). |
| **7** | `SD-*` acceptance criteria silently drifted; Roadmap sequenced migrations before resolving topology/storage decisions; missing failure scenarios. | **`[CONFIRMED DEFECT]`** | Verified: canonical `SD-01..SD-18` in `correction_review.md:433-453` was overwritten in `final_verification_and_closure.md:328-351` and fragmented in `remediation_plan.md`. Phase 1 migrations were queued without resolving lease/version/ownership schema gates or topology choice. |

---

## 3. Independent Evidence Verification

| ID | Classification | Component & Exact Evidence Location | Observed Reality & Architectural Consequence |
|---|---|---|---|
| **EV-01** | `[VERIFIED FACT]` | `backend/app.py:89-117` (`lifespan`) | Starts `ModelReconcilerWorker` and calls `init_db()`. On shutdown calls `await worker.stop()` (`shutdown_timeout_seconds=10.0` default in `backend/config.py:107`) then `await close_db()`. Does **not** track or cancel ingestion tasks or `run_in_threadpool` calls. |
| **EV-02** | `[CONFIRMED DEFECT]` | `backend/app.py:297-391, 404` (`upload_file`) | Calls `dataset_manager.register_dataset(...)` (`297`), inserts `Dataset` (`351`) and `ProcessingJob(status="pending")` (`361-367`), commits PG (`370`), queues `background_tasks.add_task(ingestion_pipeline.run_ingestion, ...)` (`384-391`), and returns `parsed_result` **without `job_id`** (`404`). |
| **EV-03** | `[CONFIRMED DEFECT]` | `backend/services/ai/rag/ingestion_pipeline.py:42-142` (`run_ingestion`) | Never touches PostgreSQL (`processing_jobs` stays `'pending'` forever). Calls `vector_store.delete_dataset()` (`102`) **before** `add_chunks()` (`104`). Updates metadata via `dataset_manager.update_rag_metadata` / `update_indexing_status` (`132, 135`). Hardcodes `embedding_model="gemini-embedding-001"` and `embedding_dimension=768` (`124-125`). |
| **EV-04** | `[CONFIRMED DEFECT]` | `backend/services/ai/rag/chunker.py:66-67, 84-95, 131-133` (`TokenRowChunker.chunk`) | Builds `chunk_id = f"{dataset_id}_chunk_{sha256(f'{dataset_id}_{row_start}_{row_end}')[:12]}"` — **no `vector_version` salt**. Thus `ChromaVectorStore.add_chunks()` (`vector_store.py:92, 112`) overwrites prior versions in place on `upsert()`. Also skips oversized rows (`84-86`) and returns `[]` (`66-67`) for empty DataFrames. |
| **EV-05** | `[CONFIRMED DEFECT]` | `backend/dataset_manager.py:1047-1123` (`register_dataset`, `update_indexing_status`, `update_rag_metadata`) | `register_dataset` eagerly calls `vs.delete_dataset()` (`1087`). Both `update_indexing_status()` (`1107-1109`) and `update_rag_metadata()` (`1120-1122`) re-read the entire Parquet DataFrame via `get_dataset()` and call `self._engine.store(...)`, rewriting **both** `.parquet` and `.meta.json` just to mutate metadata. |
| **EV-06** | `[CONFIRMED DEFECT]` | `backend/app.py:853, 883, 920-930` vs `backend/api_helpers.py:24` | Split-brain indexing status defaults: `list_user_datasets` defaults missing `indexing_status` to `"READY"` (`app.py:853, 883`); `get_dataset_details` PG fallback (`920-930`) omits `indexing_status` altogether; `check_dataset_ready()` (`api_helpers.py:24`) defaults missing status to `"PENDING"` -> HTTP 409, while missing `.meta.json` in `chat()` (`app.py:705-709`) yields HTTP 404. |
| **EV-07** | `[CONFIRMED DEFECT]` | `backend/api_helpers.py:1058`, `retriever.py:50-79`, `embedding_service.py:51, 97` | `async def generate_chat_response_async()` calls **synchronous** `retriever.retrieve()` directly on the FastAPI asyncio event loop (`api_helpers.py:1058`), executing synchronous `httpx.Client(timeout=30.0)` calls (`embedding_service.py:97`) and ChromaDB queries (`vector_store.py:174`), blocking the entire server event loop for up to 30s per retrieval! |
| **EV-08** | `[CONFIRMED DEFECT]` | `backend/services/data/vector_store.py:78-80, 135-147, 164-243` (`ChromaVectorStore`) | `add_chunks` (`110`) and `delete_dataset` (`207`) acquire `self._lock`, whereas `search()` (`174`) and `count_vectors()` (`224`) execute **unlocked**. On dimension error with `count == 0`, `add_chunks` deletes and recreates the entire shared collection (`140-141`) across all tenants. `get_vector_store()` (`238-243`) uses an unlocked global singleton. |
| **EV-09** | `[CONFIRMED DEFECT]` | `backend/api_helpers.py:510-560` (`_context_cache`, `_make_context_cache_key`) | Process-local `OrderedDict` keyed solely by `f"{user_id}:{dataset_id}"`. Lacks `active_vector_version` or schema version key; multi-process or re-indexed versions read stale context unless explicitly purged in every process. |
| **EV-10** | `[CONFIRMED DEFECT]` | `backend/app.py:1085-1125` (`delete_dataset`) & `0004_ml_models.py:35-124` | `app.py` deletes vectors (`1109`) and Parquet files (`1114`) **before** PG `DELETE FROM datasets` commits at dependency exit (`app.py:74`). Meanwhile PG `ProcessingJob.dataset_id` cascades delete (`core.py:229`) and `trg_datasets_record_storage_tombstone` writes `dataset_storage_tombstones` (`0004_ml_models.py:120`). Active in-memory ingestion is NOT locked against deletion. |
| **EV-11** | `[VERIFIED FACT]` | `.venv/Lib/site-packages/uvicorn/server.py:281-312` & `uvicorn/lifespan/on.py:64-76` | Installed Uvicorn `0.54.0` (`uvicorn/__init__.py:4`): `shutdown()` closes listening sockets, waits up to `timeout_graceful_shutdown` for `_wait_tasks_to_complete()` (`296-300`), cancels `server_state.tasks` (`306-307`), and **then** awaits `self.lifespan.shutdown()` (`311`) unbounded by `timeout_graceful_shutdown`. |
| **EV-12** | `[VERIFIED FACT]` | `.venv/.../starlette/concurrency.py:32-34`, `anyio/to_thread.py:27-67`, `anyio/_backends/_asyncio.py:1068-1152, 2744` | `app.py:1039` (`get_dataset_profile`) uses `run_in_threadpool` -> `anyio.to_thread.run_sync(..., abandon_on_cancel=False)`, shielding execution (`CancelScope(shield=True)`) on non-daemon `WorkerThread`s (`daemon=False`). Interrupted C-extensions (`DataProfilerService`) block interpreter exit until done. |
| **EV-13** | `[VERIFIED FACT]` | `backend/services/ml/reconciler.py:651, 1153, 1180, 1242` (`ModelReconcilerWorker`) | Uses `LockNamespace.RECONCILER_CLAIM (5001)` (`db/locks.py:63`) on a dedicated `NullPool` engine (`552`), holds open PG transaction during `asyncio.to_thread` cleanup (`651, 1153, 1180`), and idempotently persists tombstone progress flags (`1220-1243`). |
| **EV-14** | `[CONFIRMED DEFECT]` | `api/upload.py:49-64`, `api/chat.py:71-75`, `api/filter.py:27-30` | Legacy Vercel `api/` routers hardcode `user_id="11111111-1111-1111-1111-111111111111"`, bypass PostgreSQL completely, and still schedule Starlette `BackgroundTasks` ingestion. Ignored entirely by `remediation_plan.md`. |
| **EV-15** | `[CONFIRMED DEFECT]` | `render.yaml:10-23`, `DEPLOYMENT_ARCHITECTURE.md:53`, `backend/config.py:85` | `render.yaml` deploys Free plan (`512MB` RAM, ephemeral disk, 15m idle spin-down, default `30s` `maxShutdownDelaySeconds` pre-`SIGKILL`, `PYTHON_VERSION: "3.13.5"` vs `.venv` 3.12). `backend/config.py:85` defaults `storage_engine="memory"` if `STORAGE_ENGINE` env var is absent locally/in tests. |
| **EV-16** | `[VERIFIED FACT]` | `backend/db/models/core.py:34-91, 217-270` & `backend/db/config.py:82-85` | `Dataset` lacks `indexing_status`, `active_vector_version`, `embedding_model`, `embedding_dimension`. `ProcessingJob` lacks lease, worker, epoch, retry/backoff columns. PG pool defaults to `pool_size=5, max_overflow=10` per engine, plus `NullPool` advisory connections (`db/locks.py`). `close_db()` (`db/session.py:92`) disposes idle pool connections only. |

---

## 4. Corrected Current Architecture

Unlike the oversimplified diagram in `remediation_plan.md:103-131`, the actual repository contains **split-brain persistence across PostgreSQL, local disk `.meta.json`+Parquet, ChromaDB Rust/SQLite HNSW, and legacy `api/` handlers**, plus **blocking event-loop sync calls** during RAG retrieval:

```mermaid
flowchart TD
    UI["Client Browser (Vercel React SPA)"] -->|POST /upload, /chat, /datasets/...| Uvicorn["Uvicorn 0.54.0 (workers=1, NO shutdown timeout)"]
    Legacy["Legacy api/upload.py, api/chat.py, api/filter.py"] -.->|"Hardcoded UUID 1111..; Bypasses PG!"| DM["DatasetManager (Disk .parquet + .meta.json / Memory)"]

    subgraph WebContainer ["Render Free Container (512MB RAM, Ephemeral Disk, ~30s SIGTERM->SIGKILL)"]
        Uvicorn --> API["FastAPI 0.162.0 Async Event Loop"]
        API -->|"1. Store .parquet + .meta.json (PENDING)"| DM
        API -->|"2. INSERT Dataset + ProcessingJob('pending') [Not returned!]"| PG[("External PostgreSQL\n(No active_vector_version or queue columns)")]
        API -->|"3. Starlette BackgroundTasks (ASGI task wrapper)"| BT["BackgroundTasks (In-Memory, Untracked by Lifespan)"]
        API -->|"GET /profile: run_in_threadpool"| AnyIO["AnyIO Non-Daemon WorkerThread\n(CancelScope shield=True)"]
        API -->|"POST /chat: SYNC CALL ON EVENT LOOP!"| Ret["Retriever.retrieve() -> Sync httpx (30s) + Chroma.query()"]

        BT -->|"Runs In-Process (Zero PG Updates!)"| Pipe["IngestionPipeline.run_ingestion()"]
        Pipe -->|"Re-reads full Parquet to flip status"| DM
        Pipe -->|"Wipes OLD vectors FIRST (line 102)"| VS["ChromaVectorStore (unlocked search/count, unversioned chunk_id)"]
        Pipe -->|"Upsert chunks + Sync Gemini httpx"| VS

        Lifespan["FastAPI Lifespan"] -->|"Owns ONLY ModelReconcilerWorker (no ingestion awareness)"| Rec["ModelReconcilerWorker\n(9x asyncio.to_thread -> joined on _python_exit)"]
    end

    VS --> ChromaFiles[("Ephemeral ./chroma_db\n(chroma.sqlite3 WAL + HNSW .bin + index_metadata.pickle)")]
    DM --> PQFiles[("Ephemeral ./dataset_storage\n(<user_id>/<dataset_id>.parquet + .meta.json)")]

    EphemeralWipe["Render 15m Spin-Down / Restart / OOM (512MB)"] -.->|"Wipes LOCAL disk ONLY; PG rows orphan!"| PQFiles
    EphemeralWipe -.->|"Wipes LOCAL disk ONLY; SIGKILL risks HNSW!"| ChromaFiles
```

### Key Current Reality Corrections Omitted in `mission03_step1_architecture_remediation_plan.md`
1. `[CONFIRMED DEFECT]` **`api_helpers.py:1058` blocks the asyncio loop:** Chat retrieval (`Retriever.retrieve()` -> `GeminiEmbeddingService._embed_batch()` + `ChromaVectorStore.search()`) runs **synchronously** inside `async def chat()`. Under `SIGTERM`, an in-flight 30s Gemini HTTP block prevents Uvicorn from ticking event-loop coroutines cleanly.
2. `[CONFIRMED DEFECT]` **Full Parquet rewrite tax:** Every status change (`PROCESSING`, `READY`, `FAILED`) in `dataset_manager.py:1107-1122` loads the entire DataFrame into memory and rewrites `.parquet` + `.meta.json`, amplifying 512MB RAM OOM exposure.
3. `[CONFIRMED DEFECT]` **Delete/Re-upload before PG commit:** `app.py:1109-1114` wipes Chroma/Parquet before PG commits dataset deletion, while PG cascades/tombstones do not coordinate with an active ingestion worker.

---

## 5. Corrected Target Architecture

The corrected design removes impossible free-tier guarantees, introduces **fenced PostgreSQL ownership (`claim_epoch`)**, **epoch-and-version-isolated physical Chroma IDs (`{version}:{logical_chunk_id}`)**, **metadata-only state updates (eliminating Parquet rewrites)**, **non-blocking async wrappers**, and **explicit runtime boundaries between in-process vs subprocess execution**:

```mermaid
flowchart TD
    UI["Client Browser"] -->|HTTP POST /upload, GET /jobs/id| Uvicorn["Uvicorn + Health/Drain Gate (HTTP 503 on shutdown)"]

    subgraph PG_Truth ["PostgreSQL — Single Source of Truth (with LockHelper Hierarchy)"]
        DS_DB[("datasets\n+ indexing_status\n+ active_vector_version\n+ embedding_model, embedding_dim, index_config_hash\n+ ephemeral_state_ephemeral/missing flag")]
        PJ_DB[("processing_jobs\n+ status ('pending'|'processing'|'completed'|'failed')\n+ locked_by, locked_at, lease_timeout_at\n+ claim_epoch BIGINT DEFAULT 0\n+ attempt_count, max_attempts, available_at\n+ staged_vector_version, worker_heartbeat_at")]
        Tomb_DB[("dataset_storage_tombstones\n(Trigger AFTER DELETE ON datasets)")]
    end

    Uvicorn -->|"Upload tx: Write temp->atomic Parquet; INSERT Dataset(PENDING) + ProcessingJob(pending)"| PG_Truth
    Uvicorn -->|"Chat: Resolve active_vector_version + Read metadata from PG; offload Retriever via asyncio.to_thread / HttpClient"| QRead["Version-Scoped Read Path\n(Chroma filter: user_id, dataset_id, vector_version)"]

    subgraph WorkerSub ["Worker Runtime [OPEN DECISION D1/D2: Asyncio Loop vs OS Subprocess Supervisor]"]
        Claim["Claim Tx: SELECT ... FOR UPDATE SKIP LOCKED\nSET status='processing', claim_epoch=claim_epoch+1, lease_timeout_at=NOW()+lease"]
        Claim --> HB["Heartbeat Loop:\nUPDATE ... WHERE id=:id AND locked_by=:w AND claim_epoch=:e\nIf rowcount==0 -> set ownership_lost.set() & abort!"]
        HB --> Exec["Stage Vectors in Version-Salted IDs:\nphysical_id = '{staged_version}:{logical_chunk_id}'\n(Chroma 'v1' untouched!)"]
        Exec --> Verify["Strict Verification Contract:\nIDs set == expected AND count == len(chunks)\nAND dim match AND owner/version metadata match\nAND Dataset still exists (not tombstoned)"]
        Verify -->|Pass| FenceCommit["Single Fenced PG Tx (LockNS 2001):\n1. Re-verify job claim_epoch=:e & Dataset row FOR UPDATE\n2. UPDATE datasets SET active_vector_version=:v, indexing_status='READY'\n3. UPDATE processing_jobs SET status='completed'\n(If 0 rows updated -> abort; stage orphan cleaned)"]
        FenceCommit -->|"Async Best-Effort Purge ('v1') -> Reconciler Fallback"| Chroma[("ChromaDB\n(HNSW + SQLite WAL)")]
    end

    PG_Truth <-->|"Fenced Lease Sweeper (Periodic + Boot, SKIP LOCKED)\n+ Orphan Vector / Tombstone Cleanup"| Rec["Coordinator / Reconciler"]
```

> **`[PROPOSED DESIGN]` Core Guarantee Boundary:**
> - **Data consistency guarantee (Logical):** Provided by PostgreSQL `claim_epoch` fencing + version-salted Chroma chunk IDs + PG pointer activation (`v1` stays intact until `v2` is verified complete and dataset non-deleted).
> - **Hard OS termination guarantee (`< 30s`):** Achievable cleanly **only** with either (a) zero blocking native C extensions/non-daemon threads in the API process, OR (b) executing compute/C-extension workloads in an **isolated child worker OS process** terminated by a parent supervisor (`SIGTERM -> grace -> SIGKILL`). Within Render Free Tier's single container + ephemeral disk, cross-restart vector durability remains **UNSUPPORTED** (see Section 14).


---

## 6. Detailed Workstream Corrections

### Workstream A: Shutdown Safety and Process Termination

#### 1. Critical Errors in the Remediation Plan
- **`[CONFIRMED DEFECT]` Misrepresentation of Uvicorn Graceful Shutdown (`remediation_plan.md:574-605, 614, 657`):** The prior plan claimed `--timeout-graceful-shutdown 20` causes Uvicorn to *"forcefully close lingering ASGI connections & exit process"* at `T+20.0s` / `T+21.0s`, even when blocking C-extension worker threads exist (`remediation_plan.md:219, 614`).
- **`[VERIFIED FACT]` Uvicorn `0.54.0` Actual Sequence (`.venv/Lib/site-packages/uvicorn/server.py:281-312`, `uvicorn/lifespan/on.py:64-76`):**
  1. `Server.shutdown()` stops listening sockets (`285-288`) and signals connections (`291-292`).
  2. `asyncio.wait_for(self._wait_tasks_to_complete(), timeout=self.config.timeout_graceful_shutdown)` (`296-300`) waits **only** for active HTTP sockets and ASGI request/background tasks (`server_state.tasks`), cancelling coroutine wrappers on timeout (`306-307`).
  3. **Only after** that wait finishes/times out does `Server.shutdown()` execute `await self.lifespan.shutdown()` (`311`).
  4. `LifespanOn.shutdown()` (`lifespan/on.py:70`) awaits `self.shutdown_event.wait()` with **no Uvicorn timeout**. A stalled FastAPI `lifespan` `finally:` block hangs Uvicorn indefinitely regardless of `--timeout-graceful-shutdown`.
- **`[VERIFIED FACT]` Thread Cancellation & Shielding Traps:**
  - `backend/app.py:1039` (`get_dataset_profile`) uses `starlette.concurrency.run_in_threadpool` (`starlette/concurrency.py:32-34`), which delegates to `anyio.to_thread.run_sync(..., abandon_on_cancel=False)` (`anyio/to_thread.py:27-67`). Inside `anyio/_backends/_asyncio.py:2744`, AnyIO wraps execution in `CancelScope(shield=True)` on a **non-daemon** `WorkerThread(Thread)` (`daemon=False`, `_asyncio.py:1081`). Cancelling the asyncio coroutine does **not** interrupt `context.run(func, *args)` (`_asyncio.py:1124`); `threading._shutdown()` joins that thread until `profile_dataset()` returns!
  - `backend/services/ml/reconciler.py` executes 9 `asyncio.to_thread()` calls (`651, 781, 979, 1008, 1014, 1124, 1130, 1153, 1180`) on CPython's default `ThreadPoolExecutor` (`_threads_queues` joined unconditionally at `_python_exit()`).
  - `backend/api_helpers.py:1058` invokes **synchronous** `Retriever.retrieve()` directly inside `async def chat()` -> `generate_chat_response_async()`, blocking the main asyncio event loop itself for up to 30 seconds on synchronous `httpx.Client(timeout=30.0)` (`embedding_service.py:97`) or Chroma queries (`vector_store.py:174`). Neither `SIGTERM` nor coroutine cancellation preempts a blocked synchronous socket read inside the event loop thread!

#### 2. Seven-Layer Shutdown Separation & Realistic Guarantee Matrix

| Shutdown Layer | Mechanism & Scope | Achievable Bound in Pure Async Python? | Conditions & Actual Termination Behavior |
|---|---|---|---|
| **1. ASGI Connection Draining** | Uvicorn `_wait_tasks_to_complete()` (`server.py:296-300`) | **Yes** (`<= timeout_graceful_shutdown`, e.g., `8s`) | `[VERIFIED FACT]` Cancels ASGI request coroutines and closes HTTP sockets once timeout expires, **except** when a sync handler/loop call (e.g., `api_helpers.py:1058`) freezes the event loop thread. |
| **2. Application Lifespan Completion** | FastAPI `lifespan` `finally:` (`app.py:112-116`) | **Cooperative only** (app must apply `asyncio.wait_for`) | `[CONFIRMED DEFECT]` Uvicorn applies **zero** timeout to `lifespan.shutdown()` (`lifespan/on.py:70`). App must explicitly wrap worker/reconciler shutdown inside `asyncio.wait_for(..., timeout=lifespan_budget)`. |
| **3. Async Task Cancellation** | `task.cancel()` (`CancelledError` injection) | **Yes** at `await` yield points | `[TECHNICAL INFERENCE]` Stops coroutines between async awaits (HTTPX `AsyncClient`, SQLAlchemy `asyncpg`, `asyncio.sleep`). Zero effect between yields or inside sync functions. |
| **4. Thread Cancellation** | `asyncio.to_thread` / AnyIO `WorkerThread` / daemon thread | **No** (CPython threads are not preemptively cancellable) | `[VERIFIED FACT]` `task.cancel()` NEVER stops a running Python thread. Non-daemon executor/AnyIO threads force `_python_exit()` (`threading._shutdown()`) to block until thread function return. |
| **5. Native Computation Termination** | `scikit-learn`, `numpy`, `pyarrow`, `chromadb_rust_bindings`, `hnswlib` | **No** | `[TECHNICAL INFERENCE]` C/Rust FFI executes without Python signal/cancellation checks (sometimes holding or releasing the GIL). Cannot be stopped in-process mid-call without OS process termination. |
| **6. Interpreter Shutdown** | `Py_FinalizeEx()` -> `threading._shutdown()` + atexit | **No** if non-daemon threads remain busy | `[VERIFIED FACT]` If any AnyIO `WorkerThread` or default `ThreadPoolExecutor` thread is still running C/disk/network calls when `uvicorn.run()` returns, Python blocks in `_python_exit()`. |
| **7. OS Process Termination** | Child supervisor (`os.kill(pid, SIGKILL)`) or host (`Render SIGKILL`) | **Yes** (only externally) | `[TECHNICAL INFERENCE]` Only an external/parent supervisor sending `SIGKILL` after grace expiration guarantees hard process termination time regardless of stuck threads or native extensions. |

#### 3. Corrected Workstream A Design (`[PROPOSED DESIGN]`)
1. **Eliminate Blocking Event-Loop Sync Calls:** Convert `Retriever.retrieve()` and `GeminiEmbeddingService` to async I/O (`httpx.AsyncClient` with explicit connect/read timeouts `<= 15s`) or wrap synchronous Chroma operations carefully inside bounded non-event-loop execution. Replace `Starlette BackgroundTasks` in `backend/app.py:384-391` with durable PostgreSQL queue insertion inside the `/upload` transaction.
2. **Isolate Uninterruptible Native Work or Accept Supervisor Bound:**
   - **If Heavy Compute (`ML`, `DataProfilerService`, `Chroma/Parquet` bulk I/O) runs in an isolated child worker OS process:** Parent API process handles HTTP/ASGI + cooperative `asyncpg`/`httpx.AsyncClient` only -> exits cleanly in `<= 10-15s`. Child worker receives `SIGTERM`, gets a bounded cooperative drain (e.g., `8s`), and parent sends `SIGKILL` at deadline so container exit completes well before host `SIGKILL`.
   - **If Heavy Compute remains in-process (`Render Free` single-process mode):** It is **physically impossible** to claim `<= 20s` exit guarantee when profiling/training/HNSW runs in non-daemon threads (`SD-17` remains **UNVERIFIED / SUPERVISOR-BOUNDED**). Reconciler cycle steps must avoid unnecessary thread work during shutdown and inspect `stop_event` before spawning every `asyncio.to_thread` call.

---

### Workstream B: Worker Ownership and Fencing

#### 1. Why Leases + `FOR UPDATE SKIP LOCKED` Do Not Prevent Duplicate Execution
- **`[CONFIRMED DEFECT]` Split-Brain Scenario Trace (`remediation_plan.md:268-308, 327`):**
  1. Worker A claims job `J` at `T=0s` (`status='processing'`, `locked_by='worker-A'`, `lease_timeout_at=T+300s`). `SKIP LOCKED` only serializes the *claim query*; it does **not** hold a transaction lock while Worker A executes embedding/ML for minutes!
  2. At `T=60s..310s`, Worker A's heartbeat coroutine stalls (event loop blocked by GC/CPU, transient network partition to PG, or container CPU starvation).
  3. At `T=301s`, `lease_timeout_at < NOW()`. Worker B queries `claim_next_job()`, acquires `J`, sets `locked_by='worker-B'`, and starts embedding/training `J`.
  4. At `T=305s`, Worker A unblocks without checking ownership, completes chunk insertion, **updates `datasets.active_vector_version` to Worker A's stale version (or worse, runs post-activation delete on Worker B's version)**, and sets `processing_jobs.status = 'completed'`.
- **`[TECHNICAL INFERENCE]` Correct Delivery Semantics:** A PostgreSQL queue with leases yields **at-least-once execution**, NEVER exactly-once execution. Side-effect safety requires **fencing tokens + version-isolated side effects + conditional database commits**.

#### 2. Corrected Fencing Protocol (`[PROPOSED DESIGN]`)
- **Schema Columns on `processing_jobs`:**
  - `locked_by VARCHAR(128) NULL` — unique worker instance ID (`f"{hostname}:{pid}:{boot_uuid[:8]}"`).
  - `locked_at TIMESTAMPTZ NULL`
  - `lease_timeout_at TIMESTAMPTZ NULL`
  - `worker_heartbeat_at TIMESTAMPTZ NULL`
  - `claim_epoch BIGINT NOT NULL DEFAULT 0` — monotonically incremented atomically on every claim/reclaim (`claim_epoch = processing_jobs.claim_epoch + 1`).
  - `staged_vector_version VARCHAR(64) NULL` — bound explicitly to the active claim attempt: e.g., `f"v_{job_id.hex[:8]}_e{claim_epoch}"`.
- **Execution & Ownership Invariants:**
  1. **Atomic Claim:** Single SQL transaction selects via `FOR UPDATE SKIP LOCKED` and returns `(job.id, job.claim_epoch, staged_vector_version)` after incrementing `claim_epoch` and setting `status='processing'`.
  2. **Fenced Heartbeat & Loss Detection:** Every `heartbeat_interval` (e.g., `15s–20s`, cleanly < 1/3 lease duration), heartbeat runs:
     ```sql
     UPDATE processing_jobs
        SET lease_timeout_at = NOW() + make_interval(secs => :lease_seconds),
            worker_heartbeat_at = NOW(),
            updated_at = NOW()
      WHERE id = :job_id
        AND status = 'processing'
        AND locked_by = :worker_id
        AND claim_epoch = :claim_epoch;
     ```
     If `rowcount != 1` (lease reclaimed, dataset deleted/cascaded, or admin cancelled), the heartbeat sets `ownership_lost: asyncio.Event` immediately.
  3. **Cooperative Abort:** Before every external step (chunking, each Gemini batch, each Chroma upsert batch, verification, and activation), the worker checks `if ownership_lost.is_set() or shutdown_event.is_set(): raise OwnershipLostError`.
  4. **Final Fenced Activation Commit:** Inside a single ACID PostgreSQL transaction (acquiring `LockHelper` Level 2 `DATASET (2001)` before updating dataset state):
     - Lock `datasets` row (`FOR UPDATE`). If missing (`deleted` mid-flight), abort and delete **only** `staged_vector_version`.
     - Execute conditional job update: `WHERE id = :job_id AND status = 'processing' AND locked_by = :worker_id AND claim_epoch = :claim_epoch`.
     - If `rowcount != 1`, **ROLL BACK** PG transaction (do NOT touch `datasets.active_vector_version`), delete only `staged_vector_version`, and abort cleanly.
  5. **Important Limitation (`[UNVERIFIED RISK]`):** Monotonic `claim_epoch` guarantees stale Worker A can **never** mutate PostgreSQL state (`processing_jobs`, `datasets.active_vector_version`), and versioned chunk IDs (`{staged_version}:{chunk_id}`) ensure stale Worker A **never** overwrites Worker B's or active `"v1"` Chroma chunks. However, during the brief interval between losing a lease and noticing `ownership_lost`, stale Worker A may still emit redundant outbound Gemini HTTP requests or Chroma writes into its dead `staged_vector_version` until aborted—hence orphan garbage collection is mandatory.

---

### Workstream C: PostgreSQL Job Queue and Recovery State Machine

#### 1. Confirmed Defects in Current Code & Prior Plan
- **`[CONFIRMED DEFECT]` State Contradictions Across `remediation_plan.md`:** Executive summary (`line 29`) writes `PENDING -> CLAIMED -> PROCESSING -> READY / FAILED`; Section 6.C (`line 353`) writes `PENDING -> PROCESSING -> READY / FAILED / RETRY_QUEUED`; SQL (`line 292`) writes `status='processing'` directly on claim (`CLAIMED` does not exist and is redundant because `FOR UPDATE SKIP LOCKED` transitions atomically `'pending' -> 'processing'`).
- **`[CONFIRMED DEFECT]` Missing Retry Delay Scheduling:** `remediation_plan.md:389` mandates exponential backoff `30s * 2^(attempt-1)` (`30s, 60s, 120s`), yet DDL (`253-260`) has no `available_at` column and `claim_next_job()` (`275-282`) does not filter `available_at <= NOW()`. Also `attempts` (`719`) vs `attempt_count` (`257`) collide.
- **`[CONFIRMED DEFECT]` Unsafe Sweeper Concurrency (`remediation_plan.md:362-387`):**
  - `sweep_stale_processing_jobs()` omits `.with_for_update(skip_locked=True)` -> two booting replicas race on the same row, corrupting `attempt_count` (`double increment` skips retries straight to `failed`!).
  - Predicate `or_(lease_timeout_at < now, lease_timeout_at.is_(None))` (`368-369`) is dangerous during rolling upgrades or manual admin states without verifying `claim_epoch` / non-null lease invariant.
  - Running recovery **only at startup** leaves crashed child processes or timed-out asyncio workers stuck indefinitely if the API process does not restart!
- **`[CONFIRMED DEFECT]` Full Parquet Rewrite on Status Update & UI Split-Brain:** `dataset_manager.py:1107-1122` loads and rewrites the whole `.parquet` file just to change `indexing_status`. Meanwhile `app.py:853, 883` returns `"READY"` when `.meta.json` lacks `indexing_status`, whereas `api_helpers.py:24` raises `HTTP 409 ("PENDING")`. `/upload` (`app.py:404`) never returns `job_id` to clients, making `/jobs/{job_id}` (`app.py:1128`) unreachable from upload responses! And legacy `api/upload.py`, `api/chat.py`, `api/filter.py` completely bypass PostgreSQL.

#### 2. Authoritative Corrected State Machine & Recovery Protocol (`[PROPOSED DESIGN]`)

- **Two Explicitly Mapped Entity Lifecycles (Strictly PG-Owned):**
  - **`processing_jobs.status`:** `pending` | `processing` | `completed` | `failed` (`CHECK` constraint).
    - `pending -> processing`: atomic claim (`SKIP LOCKED`, `available_at <= NOW()`, `attempt_count = attempt_count + 1`, `claim_epoch = claim_epoch + 1`, `locked_by`, `lease_timeout_at`).
    - `processing -> completed`: fenced worker commit (`WHERE id=:id AND locked_by=:w AND claim_epoch=:e`), updates parent `Dataset`.
    - `processing -> pending`: transient/recoverable error OR shutdown yield OR expired lease reclamation when `attempt_count < max_attempts`; sets `locked_by=NULL`, `lease_timeout_at=NULL`, `available_at = NOW() + backoff_delay`. (Note: cooperative `SIGTERM` pause/yield should optionally avoid burning a failure retry attempt or enforce bounded `shutdown_yield_count`!)
    - `processing -> failed`: terminal failure (`attempt_count >= max_attempts` OR permanent validation/poison failure), updates parent `Dataset.indexing_status = 'FAILED'`, records diagnostic `error_message`.
  - **`datasets.indexing_status`:** `PENDING` | `PROCESSING` | `READY` | `FAILED` (`CHECK` constraint; `READY` remains protected during re-ingestion once an initial valid `active_vector_version` exists—re-indexing tracks job progress without revoking an already-live `v1` version!).
- **Eliminate Parquet Rewrites:** Remove `dataset_manager.update_indexing_status()` rewriting `.parquet`. PG `datasets` columns (`indexing_status`, `active_vector_version`, `rag_metadata` JSONB) become the sole authoritative truth; `DatasetManager` stores pure immutable tabular `.parquet` + schema extract only, and API reads (`chat`, `list_user_datasets`, `get_dataset_details`) read `indexing_status` and `active_vector_version` from PostgreSQL (removing the `"READY"` fallback in `app.py:853, 883`).
- **Coordinated Periodic + Startup Lease Sweeper:** Runs once during worker readiness check **and** periodically inside the worker loop (not blocking ASGI startup healthchecks!) using:
  - `SELECT ... FROM processing_jobs WHERE status = 'processing' AND lease_timeout_at IS NOT NULL AND lease_timeout_at < NOW() FOR UPDATE SKIP LOCKED LIMIT 50`
  - Every reclaimed job increments `claim_epoch`, transitions either to `pending` (with `available_at = NOW() + backoff`) or `failed` (`Dataset.indexing_status = 'FAILED'`), and preserves any pre-existing `Dataset.active_vector_version` if one was already `READY`.
- **Concurrency & Poison Jobs:** Enforce at most **one active (`pending` or `processing`) ingestion job per `dataset_id`** via a PostgreSQL partial unique index: `CREATE UNIQUE INDEX uq_active_job_per_dataset ON processing_jobs (dataset_id, job_type) WHERE status IN ('pending', 'processing');`. Permanent non-retryable errors (e.g., invalid schema, empty unchunkable corruption, missing Parquet source) bypass retries directly to `'failed'`; DB disconnects trigger exponential worker polling backoff (`1s..30s`) while leaving DB transactions rolled back cleanly.

---

### Workstream D: Atomic Vector Replacement

#### 1. Fatal Uncovered Bug in Existing Chunker & Verifier
- **`[CONFIRMED DEFECT]` Physical Chunk IDs Overwrite `"v1"` During `"v2"` Staging (`chunker.py:93-95, 131-133`, `vector_store.py:92, 112`):**
  In `TokenRowChunker.chunk()`:
  ```python
  chunk_id_str = f"{dataset_id}_{row_start}_{row_end}"
  chunk_hash = hashlib.sha256(chunk_id_str.encode()).hexdigest()[:12]
  chunk_id = f"{dataset_id}_chunk_{chunk_hash}"
  ```
  And `ChromaVectorStore.add_chunks()` calls `self.collection.upsert(ids=[c.chunk_id ...])`. Because `datalens_rag_v2` is a single shared ChromaDB collection across all datasets and versions, inserting `"v2"` chunks with the same `(row_start, row_end)` executes **in-place primary-key replacement over `"v1"` chunks**! Therefore, Workstream D's core safety guarantee in `remediation_plan.md:430-488` is broken before activation even runs!
- **`[CONFIRMED DEFECT]` Unlocked Read/Count & Shared Reset Hazard (`vector_store.py:135-147, 174, 224`):**
  - `search()` and `count_vectors()` do **not** acquire `self._lock`. Concurrent ingestion `add_chunks()` (`110`) vs `search()` (`174`) or global singleton creation `get_vector_store()` (`238-243`) has unsafe thread visibility.
  - On any dimension error when `count == 0`, `add_chunks()` calls `self.client.delete_collection(...)` (`140`), creating a race if two workers concurrently bootstrap or test dimension changes.

#### 2. Corrected Version-Isolated Chunk IDs & Strict Verification Contract (`[PROPOSED DESIGN]`)
1. **Physical vs Logical ID Separation:**
   - **Logical Chunk ID (`chunk.metadata["chunk_id"]`):** Preserved as `{dataset_id}_chunk_{sha256[:12]}` for `CitationBuilder.build()` (`backend/services/ai/rag/citation_builder.py:25`) stability.
   - **Physical Chroma Primary Key (`ids` passed to `upsert`):** `{vector_version}:{logical_chunk_id}` (or `{dataset_id}:{vector_version}:{logical_chunk_id}`), guaranteeing zero primary-key collision between `"v1"`, `"v2"`, and concurrent retry epochs!
   - **Required Chunk Metadata:** `user_id` (UUID string), `dataset_id` (UUID string), `vector_version`, `embedding_model`, `embedding_dim`, `row_start`, `row_end`, `chunk_id`.
2. **Strict Staging Verification Contract (Replacing Naive `count == len(chunks)`):**
   - **Zero-Chunk Explicit Policy:** If `len(chunks) == 0` (e.g., empty DataFrame or every row exceeds `max_tokens=600` at `chunker.py:84-86`), stage **0** vectors intentionally and transition explicitly to `READY` with `active_vector_version = None` (or explicit `empty_index=True` flag) rather than throwing a false mismatch (`ingestion_pipeline.py:76-80` vs `114`) or allowing naive `count == 0` to pass silently when `len(chunks) > 0`.
   - **Non-Empty Dataset Verification before Activation:**
     1. Exact batch completion: all embedding batches have finite vectors matching `expected_dim` (no NaN/Inf/empty `[]` returned from `GeminiEmbeddingService`).
     2. Exact ID set equality in Chroma (`collection.get(where={"$and": [{"dataset_id": ds_id}, {"user_id": u_id}, {"vector_version": staged_ver}]}, include=["metadatas"])`): `set(returned_ids) == expected_physical_ids` and `len(returned_ids) == len(chunks)` (catches hash collisions, partial upserts, and duplicate IDs).
     3. Metadata consistency audit across returned items: 100% match `user_id`, `dataset_id`, `vector_version`, `embedding_model`, `embedding_dim`.
     4. Dataset existence & fence check: verify `Dataset` is not deleted/tombstoned and worker `claim_epoch` is still current.
3. **Search Resolution & Cache Consistency:**
   - **No Distributed ACID (No 2PC):** PG cannot roll back Chroma writes; Chroma cannot roll back PG commits. Atomicity of *visibility* relies strictly on PG's `active_vector_version` commit being the single linearization point!
   - **Read Path Resolution (`api_helpers.py:1058` -> `Retriever.retrieve()`):** Pass `(dataset_id, user_id, active_vector_version)` resolved from PG's committed `Dataset` row. Chroma query filters strictly via `{"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}, {"vector_version": active_vector_version}]}` under reader/writer synchronization.
   - **Context Cache Consistency (`api_helpers.py:510-560`):** Key `_context_cache` as `f"{user_id}:{dataset_id}:{active_vector_version}"` so re-indexed versions never read cached context built from an older upload, and multi-process workers do not serve stale in-memory prompt strings when `active_vector_version` advances in PG.

#### 3. Explicit Recovery Behavior Across All 5 Subcases
1. **Staging insertion fails (network/429/timeout/OOM):** Worker aborts before PG pointer update; `"v1"` remains untouched and queryable in Chroma; partial `"v2"` chunks (`vector_version='v2'`) are deleted cleanly or collected by reconciler orphan sweep.
2. **PostgreSQL pointer activation fails (DB disconnect or conflict):** Worker catches commit error, preserves `"v1"`, cleans up or queues `"v2"` orphan cleanup, and job retries or fails cleanly.
3. **Worker loses lease (`claim_epoch` invalidated) before activation:** Heartbeat or final conditional SQL update sees `rowcount == 0`; transaction rolls back `"v2"` pointer update; Worker B's `"v3"` runs isolated in `"v3"` namespace; stale Worker A deletes only its dead `"v2"` staging chunks if still safe to do so.
4. **Process crashes immediately after PG pointer activation commit:** On restart, `datasets.active_vector_version` already points to `"v2"` (safe, searchable!), while old `"v1"` chunks remain unreferenced in Chroma until the orphan scrubber deletes all `(dataset_id, version != active_vector_version)` chunks cleanly.
5. **Old-version `"v1"` cleanup fails:** `search()` filters strictly by `active_vector_version = 'v2'`, so `"v1"` chunks are invisible to queries. Reconciler scans distinct `(dataset_id, vector_version)` pairs in Chroma metadata and purges any version not matching PG `datasets.active_vector_version` (once grace age passes).
- **Concurrent Ingestion Serialization:** Enforced by PG unique partial index on `processing_jobs (dataset_id, job_type) WHERE status IN ('pending', 'processing')` and `LockNamespace.DATASET (2001)` around register/activation/delete transitions.

---

### Workstream E: ChromaDB Durability and Recovery

#### 1. Separation of Internal ChromaDB 1.5.9 Concerns (`[VERIFIED FACT]` via `.venv` & Context7)
Installed `chromadb 1.5.9` (`RustBindingsAPI` default in `chromadb/config.py:120` alongside Python `PersistentLocalHnswSegment` in `local_persistent_hnsw.py:44-130`) separates persistence into distinct failure domains:
1. **SQLite Metadata (`chroma.sqlite3` `collections`, `segments`, `embeddings`):** Uses SQLite WAL transactions; resilient to mid-write crashes (uncommitted transactions roll back on next open).
2. **SQLite Write-Ahead Log (`chroma.sqlite3-wal` / `-shm`):** Auto-replays on clean SQLite open, **provided** the filesystem did not vanish or lock inconsistently across concurrent OS processes.
3. **Binary HNSW Index (`data_level0.bin`, `header.bin`, `length.bin`, `link_lists.bin`, `index_metadata.pickle`):** Python's `PersistentData.load_from_file()` uses `pickle.load()` (`local_persistent_hnsw.py:74-76`), while Rust/C++ HNSW reads native binary graphs outside SQLite's transaction boundary. There is **no atomic commit across SQLite WAL and binary HNSW files**.
4. **Partial Vector Insertion:** Handled logically via version-salted chunk IDs (`Workstream D`) as long as HNSW itself remains structurally readable.
5. **Logical Deletion vs HNSW Compaction:** Deletions mark HNSW labels deleted / update SQLite log until compaction/flush; crashed compaction can leave orphaned label mappings (`id_to_label`) or truncated binaries.
6. **`SIGKILL` Behavior:** Can leave `SQLite` valid (`count()` succeeds!) while `index_metadata.pickle` is truncated (`EOFError` / `UnpicklingError`) OR binary `hnswlib` segment files are partially written (triggering native Rust panic / C++ `SIGSEGV`!).
7. **Startup Integrity Checks:** Any C++/Rust abort or `SIGSEGV` during `PersistentClient()` initialization or `collection.query()` **terminates the entire OS process immediately** without raising a catchable Python exception (`try/except Exception` in Python NEVER catches `SIGSEGV`!).
8. **Backup & Restore:** None exists on Render Free Tier; local directory lives on ephemeral disk (`./chroma_db`).
9. **Re-indexing From Original Data:** Possible **only if** source Parquet AND immutable indexing recipe (`embedding_model`, `embedding_dimension`, `chunker_version`, `min_tokens`, `max_tokens`) still exist.

#### 2. Critical Defects in the Prior Probe & Rebuild Design
- **`[CONFIRMED DEFECT]` Synthetic Probe (`count()` + `[0.0]*768`) Fallacy (`remediation_plan.md:520-522`):**
  1. When `count == 0`, HNSW query is skipped/empty; when corrupted deeper in HNSW graph layers (disconnected components, corrupt node IDs beyond `n_results=1` near `[0.0]*768`), a single entry-point query can succeed while real user queries segfault or raise runtime errors.
  2. Hardcodes dimension `768`, breaking whenever another collection dimension or `SentenceTransformer` (`384`-dim) is active.
  3. Executing inside the FastAPI API `lifespan` means a corrupt `.pickle`/`.bin` segfault triggers an infinite **API crash-loop** rather than recovery!
- **`[CONFIRMED DEFECT]` Destructive Global Quarantine:** Renaming `./chroma_db` to `./chroma_db_corrupted_<ts>` (`remediation_plan.md:525`) wipes healthy vectors for **all** tenants/datasets, converting single-segment corruption into global downtime and expensive Gemini API re-embedding quotas.
- **`[CONFIRMED DEFECT]` Contradictory Parquet Rebuild Claim on Render Free Tier (`remediation_plan.md:528` vs `DEPLOYMENT_ARCHITECTURE.md:53`):** `./dataset_storage` (Parquet) and `./chroma_db` sit on the **same ephemeral container disk** (`render.yaml:20-23`). After Render Free 15-minute idle spin-down, container crash/redeploy, or instance replacement, **BOTH Parquet and ChromaDB are wiped simultaneously**, while external PostgreSQL retains `datasets` rows! Furthermore, existing `datasets` table in PG (`core.py:34-91`) lacks `embedding_model`, `embedding_dimension`, and chunker parameters—so historical `.meta.json` loss prevents guaranteed identical vector reconstruction even if Parquet survived elsewhere.

#### 3. Corrected ChromaDB Durability & Empirical Validation Plan (`[PROPOSED DESIGN]`)
- **Process-Isolated Preflight Probe:** Run preflight `PersistentClient` open + sample query across sampled/active `vector_version`s inside an **isolated short-lived child verification process** (`subprocess`) *before* opening `PersistentClient` inside the serving runtime (or keep ChromaDB in a worker-owned subprocess / Chroma `HttpClient` server). If the child dies with signal/non-zero exit (`SIGSEGV`/`SIGABRT`), the supervisor parent catches it cleanly, quarantines safely, marks PG datasets missing/needing rebuild (`ephemeral_missing` / `REBUILD_REQUIRED`), and boots the API cleanly for health checks & deterministic analytics!
- **Per-Dataset State Reconciliation on Ephemeral Reset:** On boot, compare PG `datasets` where `indexing_status = 'READY'` against (a) presence of Parquet source file on disk and (b) presence of `active_vector_version` vectors in Chroma. If Parquet is gone (Render Free ephemeral container wipe), **explicitly mark/surface `STORAGE_EPHEMERAL_EXPIRED` / prompt user re-upload** instead of false `"READY"` -> HTTP 404 errors (`app.py:853` vs `712`)! Only when Parquet exists on persistent disk (Paid Render Disk / local volume / S3) can the queue automatically enqueue `vector_rebuild` using stored `(embedding_model, embedding_dim, chunker_version)`.
- **Planned (NOT EXECUTED) Empirical Durability Validation Suite:** Spawn subprocess writer executing batch `upsert` + compaction under real `RustBindingsAPI` load; deliver `SIGKILL` (`os.kill(pid, signal.SIGKILL)`) at random byte/batch intervals (`10%, 50%, 90%`, during `delete` + `upsert` interleaving); spawn isolated probe subprocess to record exact SQLite vs HNSW failure signatures (clean open, WAL replay mismatch, `UnpicklingError`, Rust panic, `SIGSEGV`) across 50 iterations before claiming recovery coverage.

---

### Workstream F: Deployment Topology and Resource Isolation

#### 1. Shared Resource & Runtime Isolation Analysis
- **`[VERIFIED FACT]` Platform & Config Constraints (`render.yaml:10-23`, `backend/db/config.py:82-85`, `backend/config.py:85`):**
  - Free tier specs: `~512MB` RAM, shared/burstable vCPU (typically `0.1–0.5` shared CPU), ephemeral filesystem wiped on `15m` idle spin-down/restart/redeploy, no Render Persistent Disk allowed on Free plan, no free Background Worker service, `PYTHON_VERSION: "3.13.5"` (unverified against local Python `3.12` venv).
  - Default SQLAlchemy engine creates `pool_size=5 + max_overflow=10` (15 connections max per process/engine), plus `LockHelper` transient `NullPool` connections. Free/starter hosted PG tiers commonly cap total connections around `20–97` (and Supabase/Neon transaction limits vary).
  - **ChromaDB Multi-Process Exclusivity Hazard:** Calling `chromadb.PersistentClient(path="./chroma_db")` from **two separate OS processes** simultaneously (`web_process` + `worker_process` inside one container, OR `uvicorn --workers 2`) causes SQLite `database is locked` errors AND HNSW binary corruption (`DEPLOYMENT_ARCHITECTURE.md:54`). Only **one** OS process may own `PersistentClient`, OR both must speak over localhost HTTP to a single `chroma run` server process (`chromadb.HttpClient`)!

#### 2. Topology Comparison Matrix (`[TECHNICAL INFERENCE]`)

| Topology Option | Process / Container Isolation | Shared Failure & Resource Domains | ChromaDB Ownership Model | Fits Render Free Tier? | Achievable Guarantees |
|---|---|---|---|---|---|
| **Option 1: Single Process (API + Asyncio Worker Task)** | Same Python process & GIL; asyncio cooperative loop + threads | Shared 512MB RAM (API + Parquet + Gemini + Chroma + ML), shared PG pool, shared GIL; worker OOM/native crash kills HTTP API & all active chats | Single `PersistentClient` (with `Lock` fixed on `search`/`count`) | **Yes** | Queue persistence across clean restart (if PG up); atomic versioned PG pointer. **CANNOT** bound native thread exit, isolate OOMs, or survive ephemeral disk wipes. |
| **Option 2: Supervisor Container (`API Process` + `Worker Subprocess`)** | 2 OS processes in 1 Render container (lightweight API + isolated worker child) | Shared `512MB` container RAM ceiling (total across both OS processes!); independent Python interpreters & crash domains (worker OOM does NOT kill API process, supervisor restarts worker) | Worker-exclusive `PersistentClient` OR tiny local Chroma HTTP server (**NEVER** 2 `PersistentClient`s!); API reads Chroma via localhost IPC/HTTP worker or `HttpClient` | **Marginal (RAM-constrained)** | **Stronger shutdown bound** (parent can `SIGKILL` worker at `T+15s` so API exits clean `<20s`), worker crash isolation, PG fencing works cleanly. Still suffers 512MB total RAM cap (~180MB API + Chroma overhead leaves tight headroom) and ephemeral disk loss. |
| **Option 3: Separate Render Web + Background Worker Services (+ Render Persistent Disk / S3)** | Distinct containers (`Web Service` + `Worker Service`) | Fully isolated CPU, RAM, Python runtime, shutdown lifecycles; separate PG pools (`max 5` each) | Must use external/shared vector store (`Chroma Client-Server` / `Qdrant` / `pgvector`) + S3/object storage for Parquet | **No** (Paid Render plan: `\$7+/mo` per service + disk) | Full OOM isolation, independent scaling, persistent storage across deploys, true `<= 15s` API graceful shutdown. |
| **Option 4: External Managed Queue + Managed Vector Store (e.g., Redis/ARQ + Qdrant/pgvector)** | Managed external services | Offloads queue/vector crash durability outside app containers | Managed Vector DB (`pgvector` or Qdrant) eliminates SQLite/HNSW local corruption | **No** (adds paid/external infrastructure deps beyond Phase 08 scope) | Highest operational durability; unnecessary for current `<100 datasets/day` queue volume once PG `SKIP LOCKED` is fenced cleanly, though externalizing vectors remains future Phase option. |

> **`[CONFIRMED DEFECT]` Explicit Free-Tier Impossibility Statement:**
> On **Render Free Tier (`plan: free`)**, it is **architecturally impossible** to simultaneously guarantee:
> 1. Durable cross-restart/cross-redeploy Parquet and ChromaDB vector retention ("rebuild without user re-upload").
> 2. Zero-OOM concurrent execution of 50MB dataset Parquet transformations + RAG chunking + scikit-learn fitting inside `512MB` RAM.
> 3. Sub-20-second deterministic OS exit if un-isolated C extensions execute inside the single Python process.

---

### Workstream G: Deployment Timeout Hierarchy

#### 1. Documented Defaults vs Verified Repository & Runtime Configuration

| Layer | Verified Current Config | Documented Platform / Library Default | Effective Production Behavior |
|---|---|---|---|
| **Render Platform Stop** | `render.yaml:10-12` (no `maxShutdownDelaySeconds`) | `30s` default `SIGTERM -> SIGKILL` (`maxShutdownDelaySeconds`, configurable up to `300s` on **paid** Render services only) | `[VERIFIED FACT]` On `SIGTERM`, Render routes traffic away, sends `SIGTERM` to PID 1 / process group, and waits default `30s` before issuing `SIGKILL`. Exact timing on multi-process Free containers is `[UNVERIFIED RISK]`. |
| **Uvicorn HTTP Drain** | `render.yaml:10` (omits `--timeout-graceful-shutdown`) | `None` (`uvicorn/config.py:236`) — waits **forever** for connections & tasks | `[VERIFIED FACT]` Adding `--timeout-graceful-shutdown 10` bounds ONLY `_wait_tasks_to_complete()` (`server.py:296-300`) before lifespan shutdown starts (`311`). |
| **FastAPI Lifespan** | `app.py:112-116` (calls `worker.stop()`, `close_db()`) | Unbounded in `LifespanOn.shutdown()` (`lifespan/on.py:70`) | `[CONFIRMED DEFECT]` Uvicorn imposes **no timeout** on lifespan! Lifespan itself must enforce an internal `asyncio.wait_for(..., timeout=lifespan_budget)` (e.g., `8s`). |
| **Reconciler Shutdown** | `config.py:107` (`10.0s` default) | App setting | `[VERIFIED FACT]` Awaits cancellation up to `10s`, then leaves running `asyncio.to_thread()` threads in executor (`_python_exit()` still joins them!). |
| **Child Worker Supervisor** *(Proposed if Option 2)* | **None** | N/A | `[PROPOSED DESIGN]` If worker runs in child OS process: API catches `SIGTERM` -> signals worker `SIGTERM` -> waits `8s` -> escalates `os.kill(worker_pid, SIGKILL)` -> closes DB -> exits cleanly `<= 20s`. |

#### 2. Maximum Achievable Timeout Guarantee (`[PROPOSED DESIGN]`)
- **Total End-to-End Budget (Under Option 2 Child Supervisor or Async-Only API):**
  - `T+0.0s`: `SIGTERM` arrives; `/health` immediately flips to HTTP `503 {"status": "draining"}`; new `/upload` and `/jobs` mutations return `503`.
  - `T+0.0s .. T+8.0s`: Uvicorn `--timeout-graceful-shutdown 8` drains active HTTP sockets (`_wait_tasks_to_complete`). Simultaneously (via registered signal handler / shutdown hook — NOT waiting `8s` before signalling the worker!), `worker_shutdown` triggers immediately at `T+0.0s` so HTTP drain and worker cooperative yield overlap in parallel rather than stacking sequentially (`8s + 15s = 23s`, nearly breaching `30s`!).
  - `T+8.0s .. T+16.0s`: Lifespan `asyncio.wait_for` (`8s` budget) waits for async DB flushes / worker graceful pause, escalates `SIGKILL` to child compute subprocess (if Option 2), calls `await close_db()`, and exits `lifespan`.
  - `T+16.0s .. T+30.0s`: `~14s` safety margin remains before Render `SIGKILL`.
- **Remaining Hard Limitation (If Option 1 Single-Process Retained):** Removing Option 2 puts AnyIO `WorkerThread`s (`get_dataset_profile` / ML training) and `asyncio.to_thread` threads directly inside the API interpreter: if any native C call runs longer than `14s`, CPython `_python_exit()` blocks until Render fires `SIGKILL` at `T+30s`.


---

## 7. Corrected Architecture Decision Records

Every ADR below replaces the abbreviated ADRs in `remediation_plan.md:628-667` (`[PROPOSED DESIGN]` / `[OPEN DECISION]`).

### ADR-01: Fenced PostgreSQL Job Queue (`SKIP LOCKED` + `claim_epoch` + `available_at`)
- **Context:** DataLens requires durable background execution for RAG ingestion (`backend/app.py:361-391`) without adding paid external broker infrastructure (Redis/RabbitMQ) on low job volumes.
- **Problem:** Prior ADR-01 (`remediation_plan.md:630-635`) relied solely on `FOR UPDATE SKIP LOCKED` and `lease_timeout_at`, which provides at-least-once delivery only and fails silently if a stalled worker resumes after lease expiry and commits stale status/version pointers. It also omitted `available_at` retry scheduling.
- **Alternatives:**
  - *Option A:* Lease-only PostgreSQL queue (rejected — vulnerable to split-brain commit).
  - *Option B:* Redis + ARQ/Celery (rejected for Phase 08 free-tier cost/complexity; still requires PostgreSQL status persistence and version fencing).
  - *Option C (Adopted):* PostgreSQL `processing_jobs` queue with `SKIP LOCKED`, monotonic `claim_epoch BIGINT`, `locked_by`, `lease_timeout_at`, `available_at`, and conditional `WHERE claim_epoch = :e` mutations.
- **Decision:** Every claim/reclaim atomically increments `claim_epoch`, binds `staged_vector_version = f"v_{job.id.hex[:8]}_e{claim_epoch}"`, filters `available_at <= NOW()`, and enforces conditional `rowcount == 1` checks on all heartbeats and final commits.
- **Rationale:** Establishes mathematical ownership fencing across process pauses, network partitions, and concurrent workers using existing PostgreSQL ACID primitives.
- **Tradeoffs:** Adds 6 queue columns + 2 partial indexes to `processing_jobs`; periodic heartbeat writes (`15–30s`) add modest PG tuple churn (bounded by low job count).
- **Failure modes:** Does not preempt outbound Gemini HTTP calls made by a stalled Worker A *between* lease expiry and its next epoch check; mitigated by idempotent version isolation in ChromaDB.
- **Dependencies:** Alembic migration `0005`, `Dataset.active_vector_version` support (ADR-03), Decision Gate on lease/heartbeat intervals (Section 16).
- **Verification requirements:** Fault-injected concurrency test simulating stalled Worker A waking post-expiry after Worker B claims epoch 2 and verifying Worker A commits 0 DB rows (`rowcount == 0`) and never mutates active dataset state.
- **Open questions:** Default lease/heartbeat tuple (`120s/20s` vs `300s/30s`) and max retry cap (`0` vs `3`).

### ADR-02: Elimination of Phantom `CLAIMED` State & Single-Authority PG State (Removing Parquet Rewrites)
- **Context:** Currently `.meta.json` holds `indexing_status` while `processing_jobs` remains permanently `'pending'`; `DatasetManager.update_indexing_status()` (`dataset_manager.py:1107-1109`) re-reads and rewrites the full Parquet file on every status transition, and `app.py:853, 883` defaults missing `indexing_status` to `"READY"` while `api_helpers.py:24` defaults to `"PENDING"`.
- **Problem:** Prior plan introduced `CLAIMED` in Section 1 (`remediation_plan.md:29`) while omitting it in SQL/diagrams (`292, 353`), kept redundant `DatasetManager` Parquet rewrites, and omitted `/upload` returning `job_id`.
- **Alternatives:**
  - *Option A:* Dual-write `processing_jobs` + `.meta.json` via `DatasetManager.update_indexing_status()` (rejected — Parquet rewrites waste RAM/disk and perpetuate split-brain).
  - *Option B (Adopted):* Canonical PG-only state (`processing_jobs.status` in `pending|processing|completed|failed`; `datasets.indexing_status` in `PENDING|PROCESSING|READY|FAILED`).
- **Decision:** Remove `CLAIMED`; treat `datasets.indexing_status`, `datasets.active_vector_version`, and embedding metadata columns in PG as single source of truth; return `job_id` in `/upload` response; eliminate `get_dataset()`/`store()` full Parquet rewrites from status transitions; deprecate/remove PG-bypassing legacy `api/` handlers (`api/upload.py`, `api/chat.py`, `api/filter.py`) or block them in production.
- **Rationale:** Eliminates ~2x DataFrame memory spikes during status changes on 512MB RAM and removes contradictory UI states.
- **Tradeoffs:** Requires Alembic migration on `datasets` and updating read endpoints (`list_user_datasets`, `get_dataset_details`, `chat`) to resolve status from PG when `DB_CONFIGURED=True`; non-DB unit test fixtures using `InMemoryStorageEngine` need a clean compatibility adapter.
- **Failure modes:** When PostgreSQL is unreachable at read time, `chat`/`upload` fail closed cleanly (`503`) rather than misreporting `"READY"`.
- **Dependencies:** ADR-01 schema migration, frontend/test contract check for adding `job_id` to `/upload` payload.
- **Verification requirements:** Verify zero `.parquet` file mtime/inode changes during ingestion status transitions; verify upload response returns valid `job_id` queryable on `GET /jobs/{job_id}`; test missing disk file with PG `READY` returns clear ephemeral-loss error rather than crash.
- **Open questions:** Legacy `api/` Vercel handlers: delete vs guard vs route to PG backend?

### ADR-03: Version-Salted Chroma Physical IDs (`{version}:{logical_id}`) & Verified Pointer Swapping
- **Context:** Current ingestion (`ingestion_pipeline.py:102`) deletes old vectors before inserting new ones; `TokenRowChunker.chunk()` (`chunker.py:93-95, 131-133`) generates chunk IDs without `vector_version`; `vector_store.py:174, 224` executes `search()`/`count_vectors()` unlocked; `_context_cache` (`api_helpers.py:514`) ignores version.
- **Problem:** Staging `"v2"` chunks into shared `datalens_rag_v2` using unversioned chunk IDs **overwrites `"v1"` chunks in place**, destroying rollback safety; `count == len(chunks)` fails on empty chunks and hides collisions/corrupt metadata.
- **Alternatives:**
  - *Option A:* Create separate Chroma collection per `(dataset_id, vector_version)` (rejected — per-collection SQLite/HNSW file overhead doesn't scale across thousands of versions).
  - *Option B:* Distributed 2PC across PG and Chroma (impossible — neither supports XA).
  - *Option C (Adopted):* Version-salted physical IDs `{vector_version}:{logical_chunk_id}` in shared collection + multi-check Staging Verification Contract + single PG pointer commit under `LockNamespace.DATASET (2001)`.
- **Decision:** Keep logical `chunk_id` in chunk metadata for citations (`citation_builder.py:25`), salt physical Chroma `ids` with `staged_vector_version`, validate complete ID-set + dimensionality + owner metadata before committing `datasets.active_vector_version` (under `claim_epoch` + `DATASET` lock), lock `search`/`count` safely, key `_context_cache` by `(user_id, dataset_id, active_vector_version)`, and handle `len(chunks) == 0` explicitly.
- **Rationale:** Prevents staging writes from ever mutating `"v1"` while keeping query filtering single-collection O(log N) / metadata-filtered.
- **Tradeoffs:** Temporary `2x` vector storage during re-indexing and slightly longer ID strings (`~60 bytes`); requires orphan scrubber in Reconciler for failed/abandoned staging tags.
- **Failure modes:** If process crashes *after* PG pointer swap commit (`"v2"` active) before `"v1"` delete finishes, `"v1"` becomes unreachable garbage until reconciler deletes stale versions.
- **Dependencies:** ADR-01 (`claim_epoch`), ADR-02 (`datasets.active_vector_version`), `LockNamespace.DATASET (2001)`.
- **Verification requirements:** Verify `"v1"` vector count and query results remain identical after crashing midway through `"v2"` upserts; verify 0-chunk/oversized-row CSVs reach valid `READY` state without raising verification exceptions.
- **Open questions:** Purge old `"v1"` immediately post-activation vs delayed grace retention (Section 16).

### ADR-04: Explicit Shutdown Timeout Hierarchy & Removal of False `<= 20s` Guarantee
- **Context:** Uvicorn `0.54.0` applies `--timeout-graceful-shutdown` only to `_wait_tasks_to_complete()`, not `lifespan.shutdown()`. Non-daemon AnyIO `WorkerThread`s (`get_dataset_profile`) and `asyncio.to_thread()` (`reconciler.py`) block CPython `_python_exit()`, and `api_helpers.py:1058` blocks the asyncio loop synchronously.
- **Problem:** Prior ADR-04 (`remediation_plan.md:654-658`) claimed Uvicorn `--timeout-graceful-shutdown 20` + 15s lifespan drain guarantees clean exit at `T+20s` before Render `SIGKILL`.
- **Alternatives:**
  - *Option A:* Keep prior claim via `--timeout-graceful-shutdown 20` alone (rejected — factually false).
  - *Option B:* Unconditional daemon threads writing files/SQLite/Chroma (rejected — corrupts disk state).
  - *Option C (Adopted):* Async-clean HTTP loop (`asyncio.to_thread` / async HTTPX around RAG retrieval), immediate shutdown signaling (`/health -> 503` + concurrent worker drain), explicit `asyncio.wait_for` inside `lifespan` (`8s` budget), `--timeout-graceful-shutdown 8`, and honest disclosure that hard OS termination requires parent subprocess `SIGKILL` (ADR-06) or Render host `SIGKILL` (`~30s`).
- **Decision:** Enforce parallel `T+0s` signaling across HTTP drain and worker pause, bound cooperative Python teardown cleanly, and eliminate event-loop sync blockers without claiming pure-CPython native thread cancellation.
- **Rationale:** Aligns architecture guarantees strictly with Uvicorn `0.54.0` and CPython runtime semantics.
- **Tradeoffs:** Long-running native operations that exceed `8s` inside a single process still await completion or supervisor `SIGKILL`.
- **Failure modes:** Stacking sequential HTTP drain + lifespan budgets > `30s` causes host `SIGKILL` during `close_db()`; overlapping signals at `T+0s` leaves `~14s` buffer.
- **Dependencies:** ADR-06 (worker process topology decision).
- **Verification requirements:** Measure exact elapsed shutdown time under simulated idle, active HTTP SSE/JSON, active Gemini `AsyncClient` timeout, and blocked native C call.
- **Open questions:** Adoption of Option 2 subprocess supervisor vs staying in-process on Free Tier (Section 16).

### ADR-05: Process-Isolated Vector Health Probe & Storage-Aware Rebuild Policy
- **Context:** Chroma `1.5.9` mixes SQLite WAL with C++/Rust HNSW binary segments (`data_level0.bin`, `index_metadata.pickle`). On Render Free Tier, `./dataset_storage` and `./chroma_db` share ephemeral disk.
- **Problem:** Prior ADR-03/Workstream E assumed an in-process `[0.0]*768` probe + global directory rename guarantees non-crashing recovery from Parquet without user re-uploads.
- **Alternatives:**
  - *Option A:* In-process startup `count() + query([0.0]*768)` + rename `./chroma_db` (rejected — risks `SIGSEGV` API crash-loop, wipes all tenants, impossible post ephemeral reset).
  - *Option B (Adopted):* Out-of-process preflight health check (or `HttpClient` sidecar) + persistent `embedding_model` / `embedding_dim` / `chunker_version` metadata in PG `datasets` + honest missing-disk state transition (`STORAGE_EPHEMERAL_EXPIRED` vs automated rebuild only when persistent Parquet exists).
- **Decision:** Isolate `PersistentClient` corruption probing into a child subprocess or single vector-owner process; persist indexing configuration in PG; reconcile PG vs Parquet vs Chroma on boot to distinguish rebuildable disk indexes from Render Free ephemeral container resets.
- **Rationale:** Prevents corrupted HNSW binaries from crash-looping the HTTP server and eliminates false `"READY"` states when local files vanish on Free-tier spin-down.
- **Tradeoffs:** Adds ~0.5–1.5s subprocess probe latency on cold startup and requires UX handling when Render Free ephemeral storage resets.
- **Failure modes:** Full multi-tenant corruption in shared local HNSW still affects all local collections if single embedded store is used; long-term immunity requires external Qdrant/`pgvector` (Phase 09 / Paid).
- **Dependencies:** ADR-02 (PG `datasets` columns), ADR-06 (Chroma owner topology).
- **Verification requirements:** Planned (NOT EXECUTED) `SIGKILL` crash injection harness against `RustBindingsAPI` HNSW writes (`test_chroma_crash.py`).
- **Open questions:** Confirm UX contract for datasets whose ephemeral Parquet was wiped after Render Free idle sleep (Section 16).

### ADR-06: Worker Topology & ChromaDB Ownership Boundary
- **Context:** Two OS processes cannot safely open the same `chromadb.PersistentClient` directory (`DEPLOYMENT_ARCHITECTURE.md:54`), while Render Free limits deployers to one container with ~512MB RAM.
- **Problem:** Prior ADR-05 selected single-container dual-role coroutine execution while claiming both OOM/crash isolation readiness and `<= 20s` exit guarantees.
- **Alternatives:**
  - *Option 1:* Single OS process (FastAPI + asyncio worker loop + threadpools).
  - *Option 2:* Single Render container with lightweight FastAPI parent process + supervised Worker child subprocess (communicating over PG queue + localhost Chroma server or worker-owned IPC).
  - *Option 3:* Separate Render Web + Background Worker containers + persistent/external storage (paid tier).
- **Decision:** **OPEN DECISION GATE (Requires User Approval before Worker Implementation).** Keep worker domain logic strictly decoupled behind abstract queue/store interfaces so code is portable across Options 1–3, while forcing explicit user choice between Free-tier single-process Option 1 (retaining shared RAM/native-exit caveats) vs Option 2 subprocess isolation (stronger shutdown/OOM boundary, tighter 512MB overhead via `HttpClient`/IPC) vs Option 3 Paid services.
- **Rationale:** Prevents building incompatible Chroma/locking assumptions (such as dual-process `PersistentClient`) before ownership topology is ratified.
- **Tradeoffs:** Option 2 costs slightly more idle RAM (~80–130MB extra Python/Chroma process RSS inside 512MB); Option 1 risks API outage on worker OOM; Option 3 costs \$14+/mo.
- **Failure modes:** Running two `PersistentClient` processes against `./chroma_db` causes SQLite locking & HNSW corruption.
- **Dependencies:** Memory footprint benchmark on `512MB` container ceiling (Section 15), ADR-04 timeout budget.
- **Verification requirements:** Peak RSS telemetry benchmark running upload + Parquet load + chunking + Chroma query concurrently under `512MB` cgroup memory limit.
- **Open questions:** Primary target deployment topology for Phase 08 (Decision D1 / D2 in Section 16).

### ADR-07: PostgreSQL Connection Pool & Advisory Lock Serialization
- **Context:** Each SQLAlchemy `AsyncEngine` (`backend/db/config.py:82-83`) defaults to `pool_size=5, max_overflow=10` (15 connections), plus `LockHelper` transient `NullPool` connections (`db/locks.py`). `LockNamespace.DATASET (2001)` already exists in the lock hierarchy.
- **Problem:** Co-locating API + Queue Worker + Lease Sweeper + Reconciler risks exhausting hosted PG connection caps or colliding during concurrent dataset re-upload vs deletion vs activation.
- **Alternatives:**
  - *Option A:* Shared unrestricted `15`-conn pool across API and worker jobs + ad-hoc `threading.Lock` (rejected — unsafe across processes and starves HTTP healthchecks).
  - *Option B (Adopted):* Explicit bounded pools (e.g., API `pool_size=4, max_overflow=4`; Worker `pool_size=3, max_overflow=2`) + mandatory `LockNamespace.DATASET (2001)` ordering around dataset delete/register/pointer-activation + dedicated `/health` timeout guard (`2.0s`).
- **Decision:** Bound pool sizes explicitly via settings, acquire `DATASET (2001)` locks strictly inside short DB transactions (never across slow Gemini HTTP calls!), and order tombstone creation after checking/fencing active jobs.
- **Rationale:** Reuses existing proven `LockHelper` hierarchy (`db/locks.py:56-78`) without introducing distributed lock deadlocks or holding DB connections during remote AI calls.
- **Tradeoffs:** Reduces max simultaneous burst queries on API from 15 to 8 per container (well above single Free-tier CPU throughput).
- **Failure modes:** Holding a DB transaction or `DATASET` lock across network I/O would exhaust the smaller pool — strictly prohibited (heartbeat & activation commits are millisecond SQL updates only).
- **Dependencies:** Existing `backend/db/locks.py`, ADR-01, ADR-02.
- **Verification requirements:** Pool saturation test with concurrent uploads, `/health` checks, worker heartbeats, and `delete_dataset` calls confirming zero deadlocks (`LockOrderViolationError`) and `< 2s` health response.
- **Open questions:** Confirm hosted PostgreSQL max connection quota on target environment (Section 15).

---

## 8. Adversarial Failure Scenario Matrix

### 8.1 Summary Table (All 16 Required Scenarios)

> **Governance Rule Enforced:** Zero unimplemented paths are marked `VERIFIED SAFE`. Scenarios marked **`VERIFIED EXISTING (PARTIAL)`** reflect currently inspected safe primitives (e.g., Disk Parquet atomic replace; PG WAL rollback); remediated paths are rated honestly as **`PROPOSED MITIGATION (UNVERIFIED)`**, **`SUPERVISOR-BOUNDED`**, or **`HIGH RESIDUAL RISK`**.

| # | Scenario | Current Status | Corrected Architecture Target Safety Rating | Primary Control Mechanism |
|---|---|---|---|---|
| **1** | `SIGTERM` during embedding | `CONFIRM-BROKEN` | `PROPOSED MITIGATION (UNVERIFIED)` | `shutdown_event` yields between Gemini batches; `"v1"` untouched via versioned physical IDs |
| **2** | `SIGKILL` during ChromaDB insertion | `CONFIRM-BROKEN` | `PARTIALLY MITIGATED / UNVERIFIED HNSW` | Logical `"v1"` protected via versioned IDs; physical HNSW binary crash survival requires isolated probe + empirical test |
| **3** | OOM during ML training | `UNIMPLEMENTED / BROKEN` | `TOPOLOGY-DEPENDENT RISK` | Single-process OOM kills entire container (`SIGKILL`); only Option 2/3 process isolation spares API; PG lease recovers job |
| **4** | Worker A resumes after lease expiration | `SPLIT-BRAIN RISK` | `PROPOSED MITIGATION (UNVERIFIED)` | Monotonic `claim_epoch` + conditional `WHERE` (`rowcount==0` abort) + isolated `staged_vector_version` |
| **5** | Heartbeat failure while computation continues | `SPLIT-BRAIN RISK` | `PROPOSED MITIGATION (UNVERIFIED)` | Heartbeat loss or PG update failure sets `ownership_lost`; worker halts before commit |
| **6** | Database disconnect during job completion | `CONFIRM-BROKEN` | `PROPOSED MITIGATION (UNVERIFIED)` | Transaction rolls back `"v2"` pointer; `"v1"` stays live; backoff retry or fenced resume |
| **7** | Startup sweeper races with a live worker | `RACE DEFECT` (prior plan) | `PROPOSED MITIGATION (UNVERIFIED)` | `FOR UPDATE SKIP LOCKED` + strictly expired `lease_timeout_at < NOW()` + incremented `claim_epoch` |
| **8** | Duplicate job claims | `NO QUEUE` | `PROPOSED MITIGATION (UNVERIFIED)` | `FOR UPDATE SKIP LOCKED` + partial unique active-dataset job index |
| **9** | Partial vector batch insertion | `CONFIRM-BROKEN` | `PROPOSED MITIGATION (UNVERIFIED)` | Staging in `{staged_version}:{chunk_id}` rejected by Verification Contract; `"v1"` untouched |
| **10** | Pointer activation succeeds but response lost | `SPLIT-BRAIN` | `PROPOSED MITIGATION (UNVERIFIED)` | Single PG tx commits `active_vector_version` + `job.status='completed'` together |
| **11** | Old-version cleanup fails | `N/A` (deletes pre-insert) | `PROPOSED MITIGATION (UNVERIFIED)` | Search filters strictly by `active_vector_version`; Reconciler purges unlinked versions |
| **12** | Dataset deletion during ingestion | `RACE DEFECT` | `PROPOSED MITIGATION (UNVERIFIED)` | Tombstone trigger + FK cascade invalidates `claim_epoch`; `staged_version` pruned synchronously/by orphan scrubber |
| **13** | ChromaDB corruption during native index ops | `FATAL CRASH-LOOP` | `HIGH RESIDUAL RISK / ISOLATED PROBE` | Child preflight probe prevents API boot crash-loop; automated rebuild only if Parquet persists |
| **14** | Application restart with stale `PROCESSING` jobs | `CONFIRM-BROKEN` | `PROPOSED MITIGATION (UNVERIFIED)` | Periodic + startup fenced sweeper reclaims expired leases up to `max_attempts` |
| **15** | Database pool exhaustion | `UNBOUNDED RISK` | `PROPOSED MITIGATION (UNVERIFIED)` | Dedicated bounded pools + short SQL transactions (no lock held over HTTP/AI) + `NullPool` advisory locks |
| **16** | API shutdown while native thread remains active | `CONFIRM-BLOCKED` | `TOPOLOGY-DEPENDENT (SUPERVISOR-BOUNDED)` | Pure CPython `_python_exit()` blocks on non-daemon threads; deterministic bound requires isolated child subprocess `SIGKILL` |

---

### 8.2 Detailed Adversarial Scenario Analysis (All 16 Scenarios)

#### Scenario 1: `SIGTERM` during embedding
- **Trigger:** Container receives `SIGTERM` (deploy/scale-down) while worker is running `embed_documents()`.
- **Execution path:** Signal handler sets `shutdown_event` (`T+0.0s`) and flips `/health` to `503`. Worker completes current HTTP batch (or aborts bounded `httpx.AsyncClient` call within `<= 5s`), skips remaining batches upon checking `shutdown_event.is_set()`, releases job back to `'pending'` (`locked_by=NULL`, `lease_timeout_at=NULL`, preserving retry budget if yield-pause rather than fault), and exits loop.
- **System state before failure:** `datasets.active_vector_version = 'v1'` (or `None` on initial upload), `processing_jobs.status = 'processing'`, claim epoch `E`.
- **System state after failure:** `datasets.active_vector_version` unchanged (`'v1'`), `processing_jobs.status = 'pending'`, partial `"v2"` chunks (if any written) unlinked and unreferenced.
- **Data consistency implications:** Queries continue hitting `'v1'` cleanly (`vector_store.search` filters by `active_vector_version`). Zero split-brain.
- **Recovery mechanism:** Next worker claims `'pending'` job under epoch `E+1` and stages fresh `staged_vector_version`.
- **Residual risk:** If `embedding_service` still uses synchronous `httpx.Client(timeout=30.0)` inside an uninterruptible thread (`embedding_service.py:97`), thread outlives `8s` lifespan drain and hits supervisor `SIGKILL`.
- **Required verification:** Async HTTPX timeout / mock `SIGTERM` mid-batch test confirming pause cleanly in `< 5s` and `v1` integrity preserved.

#### Scenario 2: `SIGKILL` during ChromaDB insertion
- **Trigger:** Host issues immediate `SIGKILL` (`T+30s` Render ceiling or manual kill -9) while `collection.upsert()` writes SQLite + HNSW segment files.
- **Execution path:** OS terminates process instantly without running Python signal handlers, `finally` blocks, or `lifespan` cleanup.
- **System state before failure:** PG has `processing_jobs.status = 'processing'`, `active_vector_version = 'v1'`; ChromaDB holds committed `'v1'` plus half-written `'v2'` SQLite WAL / HNSW state.
- **System state after failure:** On restart (assuming Render disk survived, e.g., local/paid volume — NOT Render Free restart which wipes disk completely), PG retains `'processing'` row with stale lease; SQLite replays committed WAL; HNSW segment may be clean or corrupted.
- **Data consistency implications:** Logical `'v1'` pointer is untouched in PG; however, physical HNSW file corruption can render the entire shared Chroma collection unreadable!
- **Recovery mechanism:** Preflight subprocess probe verifies Chroma open + queries `'v1'` integrity; if healthy, stale lease expires and orphan scrubber purges `'v2'`; if HNSW is corrupted, preflight triggers quarantine/rebuild workflow (requires persistent Parquet!).
- **Residual risk:** **High unverified risk** until Chroma `1.5.9` `RustBindingsAPI` `SIGKILL` crash harness executes empirically. Zero cross-restart persistence exists on Render Free Tier anyway.
- **Required verification:** Planned (`NOT EXECUTED`) 50-run `SIGKILL` subprocess crash-test during active `collection.upsert()`.

#### Scenario 3: OOM during ML training
- **Trigger:** Linux OOM killer kills process (`SIGKILL`) while scikit-learn (`PredictiveEngine`) or large Pandas Parquet reload exceeds container `512MB` RAM ceiling.
- **Execution path:** Kernel terminates memory-hogging OS process immediately (`T+0s`).
- **System state before failure:** Job/training running in RAM; PG job row `'processing'` with lease timeout `L`.
- **System state after failure:** **In Option 1 (Single Process):** Web API, Reconciler, and all active HTTP chat sessions die instantly! Render restarts container (wiping ephemeral local disk!). **In Option 2 (Subprocess):** Child worker dies with OOM; Parent API stays alive, detects non-zero OOM exit, immediately marks `attempt_count += 1` / releases lease with diagnostic `"Worker killed by OOM"` without waiting `300s`.
- **Data consistency implications:** PG transactional state remains consistent; ephemeral local files survive only in Option 2 (same container) or Option 3 (persistent disk).
- **Recovery mechanism:** Retry backoff or fast terminal `FAILED` if repeated OOM indicates dataset exceeds Free-tier `512MB` RAM capacity.
- **Residual risk:** Under `512MB` RAM Free Tier, large CSVs (`50MB` raw upload expanding to `250MB+` Pandas DataFrame + Chroma HNSW + API RSS) can OOM both single-process and dual-process containers!
- **Required verification:** Resource exhaustion memory profiling under `512MB` hard cgroup limit (`memory.max=512M`).

#### Scenario 4: Worker A resumes after lease expiration
- **Trigger:** Worker A stalls (long GC / CPU starvation / network pause) past `lease_timeout_at`; Worker B reclaims job (`epoch=2`); Worker A wakes up and attempts progress or completion.
- **Execution path:** Worker A completes embedding/staging for `staged_vector_version = v_..._e1` and tries heartbeat renewal or final pointer activation commit.
- **System state before failure:** PG row now holds `locked_by = 'worker-B'`, `claim_epoch = 2`, `staged_vector_version = 'v_..._e2'`. Worker A still holds `'v_..._e1'` in memory.
- **System state after failure:** Worker A's SQL `UPDATE ... WHERE locked_by='worker-A' AND claim_epoch=1` returns `rowcount = 0`. Worker A rolls back its DB tx, triggers `ownership_lost`, and aborts without touching `datasets.active_vector_version`.
- **Data consistency implications:** Zero overwrite of `datasets.active_vector_version` or Worker B's `processing_jobs` row; zero overwriting of Worker B's Chroma chunks because physical IDs are salted (`v_..._e1:` vs `v_..._e2:`).
- **Recovery mechanism:** Orphan scrubber removes stale `v_..._e1` chunks from Chroma asynchronously. Worker B completes epoch 2 cleanly.
- **Residual risk:** Outbound Gemini API quota consumed twice during the brief window before Worker A checks `ownership_lost` or DB.
- **Required verification:** Concurrency fault-injection test freezing Worker A past short test lease (`2s`), letting Worker B finish epoch 2, resuming Worker A, and asserting epoch 2 state & `"v2"` pointer remain untouched.

#### Scenario 5: Heartbeat failure while computation continues
- **Trigger:** Heartbeat coroutine receives DB disconnect, timeout, or `rowcount == 0` while CPU/embedding loop continues running.
- **Execution path:**
  - *Subcase 5a (`rowcount == 0`):* Immediate `ownership_lost.set()` triggers `OwnershipLostError` at next batch/stage boundary.
  - *Subcase 5b (Transient DB error):* Heartbeat retries with jittered backoff until `T_lease_expiry - safety_margin` (e.g., 15s before expiry); if renewal cannot be confirmed before deadline, worker self-fences (`ownership_lost.set()`) BEFORE lease expires to avoid racing a successor!
- **System state before failure:** Worker running stage work; PG lease approaching expiry.
- **System state after failure:** Worker self-aborts locally before final commit; if DB recovered later, sweeper reclaims expired job once safely after deadline.
- **Data consistency implications:** Prevents stale commits even when DB partition prevents seeing `claim_epoch` bump.
- **Recovery mechanism:** Self-fencing on missed renewal deadline + PG sweeper re-enqueueing expired leases.
- **Residual risk:** If worker is stuck inside a synchronous C-extension (`chromadb` / `pyarrow`), it cannot check `ownership_lost` until that C call returns; final fenced SQL commit still catches and blocks stale state mutation at commit time.
- **Required verification:** Test simulating blocked PG connectivity during active ingestion confirming self-abort occurs before lease deadline expires.

#### Scenario 6: Database disconnect during job completion
- **Trigger:** TCP drop / PG failover / pool timeout occurs inside the final pointer activation transaction (`UPDATE datasets ...; UPDATE processing_jobs ...;`).
- **Execution path:** Worker finished Chroma verification (`v_..._e1` staged); opens PG transaction -> connection drops at `commit()` (or before server acknowledges `COMMIT`).
- **System state before failure:** `'v1'` active in PG; `'v2'` staged cleanly in ChromaDB.
- **System state after failure:**
  - If server rolled back: PG remains `'v1'` and job stays `'processing'` until lease expires -> retry claims epoch 2 and activates safely.
  - If server *committed* before TCP ACK reached client: PG is already `'v2'` and `'completed'`; worker retries connection only to find job already completed (`'completed'`), logs cleanly without corruption!
- **Data consistency implications:** Never exposes half-committed state because `datasets.active_vector_version` and `processing_jobs.status = 'completed'` commit inside ONE PG transaction!
- **Recovery mechanism:** Transaction atomicity + lease expiry fallback + orphan scrubber for unactivated `'v2'` if rollback occurred.
- **Residual risk:** Ambiguous commit-ACK means duplicate work on retry only if failure happened *before* server commit; post-commit lost ACK sees `'completed'` on reconnect.
- **Required verification:** Inject `asyncpg.ConnectionDoesNotExistError` immediately before `await session.commit()` and also wrap proxy timeout right after commit.

#### Scenario 7: Startup sweeper races with a live worker
- **Trigger:** In multi-instance deploy or rolling deploy (old container still winding down; new container booting), startup sweeper scans `'processing'` jobs concurrently with live heartbeats or another sweeper.
- **Execution path:** New container queries `SELECT ... FROM processing_jobs WHERE status='processing' AND lease_timeout_at IS NOT NULL AND lease_timeout_at < NOW() FOR UPDATE SKIP LOCKED LIMIT 50`.
- **System state before failure:** Mix of live jobs (`lease_timeout_at > NOW()`) and genuinely expired jobs (`lease_timeout_at < NOW()`).
- **System state after failure:** Live workers holding valid leases (`lease_timeout_at > NOW()`) are NEVER selected by the predicate! Concurrent sweepers skip locked rows (`SKIP LOCKED`), preventing double `attempt_count` increments or double recovery transitions.
- **Data consistency implications:** Note the crucial correction over `remediation_plan.md:369`: remove `lease_timeout_at.is_(None)` once schema guarantees non-null `lease_timeout_at` for `'processing'` rows via `CHECK (status != 'processing' OR lease_timeout_at IS NOT NULL)`.
- **Recovery mechanism:** Atomic row lock + conditional epoch increment (`claim_epoch = claim_epoch + 1`).
- **Residual risk:** Severe host clock skew between Worker OS and PostgreSQL server if client Python timestamps (`datetime.now(timezone.utc)`) were used instead of PostgreSQL server `NOW()` — **correction: ALWAYS use SQL `NOW()` on all lease predicates and assignments!**
- **Required verification:** Concurrency test launching 3 simultaneous sweeper invocations against mixed live & expired leases validating exact single-reclaim semantics.

#### Scenario 8: Duplicate job claims
- **Trigger:** Two workers poll `claim_next_job()` concurrently at the same millisecond, OR user double-clicks re-index/upload.
- **Execution path:** Worker 1 locks row `R` via `FOR UPDATE SKIP LOCKED`; Worker 2 immediately skips locked row `R` and picks next unlocked `'pending'` row (or `None`). For duplicate dataset job submissions, partial unique index `uq_active_job_per_dataset` rejects duplicate pending/processing job inserts with `IntegrityError` (surfaced cleanly as existing active `job_id` idempotently!).
- **System state before failure:** Multiple pending rows or duplicate trigger on same `dataset_id`.
- **System state after failure:** Distinct workers claim disjoint job rows; single dataset has at most 1 active ingestion job at any instant.
- **Data consistency implications:** Eliminates concurrent conflicting vector staging attempts on the same dataset.
- **Recovery mechanism:** Row-level PG locking (`SKIP LOCKED`) + partial unique constraint.
- **Residual risk:** None inside PostgreSQL concurrency control, provided SQLite test mocks do not falsely simulate `SKIP LOCKED` semantics without real PostgreSQL integration testing!
- **Required verification:** Real PostgreSQL (`datalens_test`) parallel worker stress test (`N=5` async tasks/processes claiming 20 jobs simultaneously).

#### Scenario 9: Partial vector batch insertion
- **Trigger:** Exception (Gemini HTTP 429 rate limit, invalid dimension vector `[]`, network reset, worker abort) occurs after batch 2 of 5 upserts into ChromaDB.
- **Execution path:** Batches 1–2 exist in Chroma with tag `vector_version='v_..._e1'`; Batch 3 raises exception -> `Verification Contract` never runs -> `datasets.active_vector_version` remains `'v1'`.
- **System state before failure:** Dataset `'v1'` active (`100` chunks). Re-indexing writes 40 of 100 `'v2'` chunks.
- **System state after failure:** `datasets.active_vector_version` stays `'v1'`; PG job transitions to `'pending'` (with `available_at` exponential backoff) or `'failed'`; partial `'v2'` chunks cleaned in `except/finally` or reconciler orphan sweep.
- **Data consistency implications:** Queries continue returning complete 100-chunk `'v1'` results; 0 corrupt partial `'v2'` chunks exposed (thanks to version-salted physical IDs fixing the `chunker.py` overwrite bug!).
- **Recovery mechanism:** Verification contract + pointer non-activation + retry under fresh epoch (`e2`).
- **Residual risk:** Orphaned partial chunks consume disk temporarily until deleted.
- **Required verification:** Fault injection throwing exception on batch 2 verifying `'v1'` search results remain 100% intact and Verification Contract rejects partial stage.

#### Scenario 10: Pointer activation succeeds but response is lost
- **Trigger:** Worker executes final fenced commit switching `datasets.active_vector_version = 'v2'` and `processing_jobs.status = 'completed'`; network drops response packet to worker OR user's polling `/jobs/{id}` request drops right after commit.
- **Execution path:** PG commits transaction cleanly (`active_vector_version='v2'`, `job='completed'`). Worker catches connection error during/after commit wait; client retries polling `GET /jobs/{job_id}`.
- **System state before failure:** `'v2'` verified staged in Chroma; final tx committed on PG server.
- **System state after failure:** On reconnect / poll retry, PG deterministically reports `job.status = 'completed'` and `active_vector_version = 'v2'`. Old `'v1'` chunks await async orphan cleanup.
- **Data consistency implications:** Consistent across `/chat`, `/datasets`, and `/jobs/{id}` because `/jobs/{id}` reads PG truth and `_context_cache` is version-keyed (`{user}:{ds}:{active_vector_version}`).
- **Recovery mechanism:** Single-transaction commit of job terminal state + dataset pointer + idempotent status polling + reconciler cleanup of unlinked `'v1'`.
- **Residual risk:** If API process crashed right after commit *before* purging `'v1'`, `'v1'` remains safely ignored until periodic reconciler runs.
- **Required verification:** Simulated commit-success-then-disconnect test asserting client polls return `'completed'` and search serves `'v2'`.

#### Scenario 11: Old-version cleanup fails
- **Trigger:** After `'v2'` activates in PG cleanly, `vector_store.delete(where={dataset_id, vector_version='v1'})` raises Chroma error, timeout, or process restarts before cleanup runs.
- **Execution path:** Best-effort async delete fails; worker logs warning cleanly without failing the already-`completed` job!
- **System state before failure:** `datasets.active_vector_version = 'v2'`, `processing_jobs.status = 'completed'`.
- **System state after failure:** Both `'v1'` and `'v2'` chunks sit in ChromaDB (`'v1'` unused).
- **Data consistency implications:** Zero functional leakage to `/chat` because `Retriever` strictly requires `{"vector_version": active_vector_version}`. Only temporary disk/index bloat results.
- **Recovery mechanism:** Periodic orphan scrubber in Reconciler enumerates `(dataset_id, vector_version)` tags present in ChromaDB vs PostgreSQL `datasets.active_vector_version` / in-flight `processing_jobs.staged_vector_version`, deleting unreferenced tags safely once grace period passes.
- **Residual risk:** Repeated delete failures accumulate stale vectors, increasing RAM/HNSW footprint toward 512MB ceiling.
- **Required verification:** Mock `delete` failure post-activation asserting job succeeds, search hits `'v2'` only, and Reconciler orphan cycle deletes `'v1'`.

#### Scenario 12: Dataset deletion during ingestion
- **Trigger:** User calls `DELETE /datasets/{dataset_id}` (`app.py:1085`) while Worker A is mid-embedding (`embed_documents`) or mid-upsert (`add_chunks`).
- **Execution path:**
  1. `delete_dataset` endpoint acquires `LockNamespace.DATASET (2001)`, deletes Parquet & vectors, and executes `DELETE FROM datasets WHERE id = :id AND user_id = :uid`.
  2. PostgreSQL cascades `ON DELETE CASCADE` (`core.py:229`) removing `processing_jobs` rows AND fires `trg_datasets_record_storage_tombstone` (`0004_ml_models.py:120`) creating a persistent `dataset_storage_tombstones` row!
  3. Worker A wakes from Gemini call: heartbeat sees `rowcount == 0` -> sets `ownership_lost`; OR Worker A finishes batch upsert into Chroma *after* `delete_dataset` returned and then attempts final PG commit -> finds `datasets` row deleted (`rowcount == 0`) -> aborts!
- **System state before failure:** Dataset active; Worker A holds DataFrame + staged vectors in memory.
- **System state after failure:** PostgreSQL dataset row gone; tombstone exists; **race hole in current design:** if Worker A wrote chunks to Chroma *after* Reconciler ran and marked `tombstone.vectors_cleared = True` (`reconciler.py:1186`), zombie chunks remain in Chroma!
- **Data consistency implications:** Dataset no longer accessible via PG `datasets`, so user queries fail closed (`404`); however zombie Chroma vectors violate strict tenant/GDPR purge guarantees unless scrubbed!
- **Recovery mechanism:** Two-layer defense: (a) Worker checks `Dataset` non-deletion + tombstone absence BEFORE calling `add_chunks()` and cleans its own `staged_vector_version` in `except/finally` on abort/deletion; AND (b) Tombstone / Reconciler checks for late-arriving orphaned `(dataset_id, vector_version)` chunks not matching any active `datasets` row (`orphan scrubber` independent of `tombstone.vectors_cleared` boolean!).
- **Residual risk:** Brief window of zombie vectors on disk until abort cleanup or periodic orphan scrubber finishes.
- **Required verification:** Concurrency race test firing `DELETE /datasets/{id}` during mocked slow `embed_documents` AND verifying 0 chunks remain after worker abort + reconciler sweep (extends `test_dataset_deletion_lifecycle.py` scenario 9).

#### Scenario 13: ChromaDB corruption during native index operations
- **Trigger:** Rust/C++ HNSW (`index_metadata.pickle` truncation, segment header corruption, `data_level0.bin` write tear) occurs during native compaction/flush or unclean kill.
- **Execution path:** Subsequent `PersistentClient` initialization or HNSW `query()` throws `UnpicklingError`, Rust panic, or C/C++ `SIGSEGV`.
- **System state before failure:** Metadata catalog or HNSW segment inconsistent on disk.
- **System state after failure:**
  - If opened directly inside API `lifespan`: **unrecoverable API boot crash-loop**.
  - With corrected isolated child preflight probe: child probe process crashes (`returncode != 0`), parent API remains healthy, quarantines corrupted store safely (quarantine by tenant/rebuild tracking), marks affected PG datasets (`REBUILD_REQUIRED` if Parquet intact, or `STORAGE_EPHEMERAL_EXPIRED` if local Parquet was also lost), and queues `vector_rebuild` only for intact Parquet datasets!
- **Data consistency implications:** Deterministic SQL analytics (`/stats`, `/filter`, calculation engine) continue working on intact Parquet even while RAG semantic retrieval degrades/rebuilds!
- **Recovery mechanism:** Process-isolated preflight probe + PG tracking + Parquet-backed `vector_rebuild` (paid persistent disk) or explicit re-upload prompt (Render Free ephemeral wipe).
- **Residual risk:** Multi-tenant shared `./chroma_db` means HNSW segment corruption impacts all datasets co-located in that collection until per-tenant/external vector DB (Qdrant/`pgvector`) is adopted.
- **Required verification:** Inject truncated `index_metadata.pickle` and corrupted `.bin` header in test sandbox verifying isolated probe catches non-zero exit without crashing API process.

#### Scenario 14: Application restart with stale `PROCESSING` jobs
- **Trigger:** Container restarts after crash, Render 15m idle spin-down, or redeploy while `processing_jobs` contains `status = 'processing'` rows (and `datasets.indexing_status = 'PROCESSING'` or `'PENDING'`).
- **Execution path:** Container boots -> isolated storage reconciliation inspects PG + local Parquet + Chroma -> periodic/boot lease sweeper finds expired leases (`lease_timeout_at < NOW()`).
- **System state before failure:** `processing_jobs.status = 'processing'` left behind by dead worker PID.
- **System state after failure:** Sweeper checks if source Parquet file still exists on disk!
  - If Parquet exists AND `attempt_count < max_attempts`: transitions job to `'pending'` (`available_at = NOW() + backoff`, increments `claim_epoch`), worker resumes cleanly.
  - If Parquet is missing (Render Free ephemeral wipe): **DO NOT waste retry attempts!** Immediately mark job `'failed'` / dataset `STORAGE_EPHEMERAL_EXPIRED` with clear UI message requesting re-upload!
  - If `attempt_count >= max_attempts`: marks job `'failed'` (`poison job`) and sets `datasets.indexing_status = 'FAILED'` (preserving `active_vector_version` if an older `'v1'` survived).
- **Data consistency implications:** Eliminates eternal UI loading spinners after restarts AND avoids impossible infinite retry loops on wiped ephemeral containers.
- **Recovery mechanism:** Storage-aware fenced lease sweeper (`SKIP LOCKED`) run safely post-boot and periodically.
- **Residual risk:** Wait latency up to `lease_timeout_at` (`120s–300s`) if API stayed up while an un-monitored worker coroutine died unexpectedly (lessened via Option 2 `waitpid()` instant failure detection or shorter lease).
- **Required verification:** Crash recovery test asserting stale job behavior both (a) with Parquet intact (`retry -> completed`) and (b) with Parquet deleted (`instant non-retryable ephemeral expiry state`).

#### Scenario 15: Database pool exhaustion
- **Trigger:** Concurrent `/chat`, `/upload`, `/health`, heartbeats, sweeper, and `ModelReconcilerWorker` exhaust `AsyncEngine` `pool_size + max_overflow` connections.
- **Execution path:** `asyncpg` / SQLAlchemy `QueuePool` blocks callers up to `pool_timeout=30s` (`db/config.py:84`) -> raises `sqlalchemy.exc.TimeoutError`. Notice `reconciler.py:1145-1243` previously held an open DB transaction across blocking `asyncio.to_thread` disk/Chroma I/O!
- **System state before failure:** Pool connections saturated by slow queries or connections held idle across blocking external I/O.
- **System state after failure:** `/health` probe (`timeout=2.0s` at `db/session.py:121`) times out -> returns `unreachable`; heartbeats miss window; worker polling pauses.
- **Data consistency implications:** No silent corruption (failed claims/commits roll back); however prolonged pool exhaustion causes worker heartbeats to miss renewal deadlines and prematurely lose job leases (`ownership_lost`).
- **Recovery mechanism:** Strictly prohibit holding DB transactions/connections during Gemini HTTP calls, Pandas/Parquet processing, or Chroma operations; refactor Reconciler (separate Phase/ticket check) to keep DB transactions sub-10ms; cap worker/API pool totals (`e.g. API=8, Worker=4`) well below hosted PG limit.
- **Residual risk:** If `DATABASE_URL` points to low-connection free PG tier (~20 max connections) and multiple deploy replicas run briefly during rolling deploy (`2x` containers = 24+ connections + `NullPool` burst), transient exhaustion can still happen.
- **Required verification:** Connection starvation stress test constraining `pool_size=2, max_overflow=0` under concurrent `/health`, upload, and heartbeat loads verifying 0 deadlocks and clean recovery.

#### Scenario 16: API shutdown while a native thread remains active
- **Trigger:** `SIGTERM` arrives while `get_dataset_profile` (`app.py:1039` -> `AnyIO WorkerThread` blocked inside `DataProfilerService` / `numpy`/`pandas`) OR `reconciler.py` (`asyncio.to_thread` blocked in `shutil.rmtree` / SQLite) OR C-extension ML fit is actively executing.
- **Execution path:** Uvicorn closes sockets -> waits `--timeout-graceful-shutdown` -> cancels coroutine tasks (`_wait_tasks_to_complete`) -> awaits `lifespan.shutdown()`. Meanwhile, the AnyIO `WorkerThread` (`daemon=False`) is shielded (`CancelScope(shield=True)` at `anyio/_backends/_asyncio.py:2744`) and keeps running inside C/NumPy/I/O.
- **System state before failure:** Active native C computation on non-daemon Python thread.
- **System state after failure:**
  - **Under Single-Process Option 1:** When `lifespan` exits and `uvicorn.run()` returns, CPython `_python_exit()` (`threading._shutdown()`) **hangs indefinitely** joining that non-daemon thread until native call finishes OR Render fires `SIGKILL` at `T+30s`! (If using a daemon worker thread strictly for zero-I/O pure CPU ML, daemon exits cleanly ONLY if `get_dataset_profile` and `reconciler` threads are also not stuck — which currently `get_dataset_profile` IS non-daemon!).
  - **Under Subprocess Option 2:** Native heavy compute runs inside child worker process; Parent API process executes async HTTP only, drains cleanly in `<= 8s`, sends `SIGTERM -> wait 8s -> SIGKILL` to child worker PID, and Parent API exits cleanly (`exit 0` or controlled status) in `~16s`, well before Render's `30s` deadline!
- **Data consistency implications:** If killed in-flight, PG fencing rolls back uncommitted jobs; ephemeral disk untouched if no partial write in progress (`DiskStorageEngine.store` uses temp rename).
- **Recovery mechanism:** External process supervisor (Render `SIGKILL` or Parent API killing Worker Subprocess) + startup fenced lease recovery.
- **Residual risk:** On Render Free single-process without subprocess isolation (`Option 1`), clean `< 20s` exit **cannot be guaranteed** while `run_in_threadpool` profiling or C-extension calls execute!
- **Required verification:** Shutdown test running blocking C-sleep/tight-CPU loop inside `run_in_threadpool` and comparing Option 1 (proves CPython hangs > grace window) vs Option 2 (proves parent supervisor terminates cleanly within budget).


---

## 9. Corrected Dependency Graph

```mermaid
flowchart TD
    subgraph Gate0 ["Decision Gate 0: Architectural Sign-Off (REQUIRED BEFORE CODE OR MIGRATIONS)"]
        D1["D1: Hosting Tier & Storage Permanence\n(Render Free Ephemeral vs Paid Disk/S3)"]
        D2["D2: Worker Topology & Chroma Ownership\n(Single Process vs Subprocess+HttpClient vs Paid Worker)"]
        D3["D3: Lease / Heartbeat / Retry & PG Pool Budgets"]
        D6["D6: Legacy api/ Deprecation & /upload Contract (job_id)"]
    end

    subgraph Phase1 ["Phase 1: Schema, Fencing & Authoritative State Foundation"]
        M1["Alembic 0005: processing_jobs (+claim_epoch, lease, available_at, staged_version, active-job unique index)"]
        M2["Alembic 0005: datasets (+indexing_status, active_vector_version, embedding_model, embedding_dim, storage_state)"]
        DM_Fix["Refactor DatasetManager & app.py: PG Single Source of Truth\n(Eliminate Parquet rewrites & 'READY' fallback drift; handle api/ legacy)"]
    end

    subgraph Phase2 ["Phase 2: Safe Vector Store & Preflight Health Foundation"]
        V1["TokenRowChunker & VectorStore: Version-Salted Physical IDs ({version}:{logical_id})"]
        V2["VectorStore Thread/Process Locks + Strict Staging Verification Contract"]
        V3["Process-Isolated Preflight Probe & Reconciler Orphan Version Scrubber"]
    end

    subgraph Phase3 ["Phase 3: Fenced Job Queue & Lease Recovery"]
        Q1["JobQueueService: Atomic SKIP LOCKED + Epoch Increment + Backoff"]
        Q2["Fenced Heartbeat Loop & Self-Fencing OwnershipLoss Signaling"]
        Q3["Periodic + Boot Lease Sweeper (SKIP LOCKED, Storage-Aware Expiry)"]
    end

    subgraph Phase4 ["Phase 4: Ingestion, Read Path & Cache Unification"]
        I1["Refactor IngestionPipeline: Stage -> Verify -> Fenced LockNS(2001) Swap -> Async Purge"]
        I2["Unblock Event Loop: Async HTTPX / offloaded Retriever + Version-Keyed _context_cache"]
        I3["Serialize delete_dataset() via LockNS(2001) & Zombie Chunk Scrubbing"]
    end

    subgraph Phase5 ["Phase 5: Shutdown Coordination & Manifest Alignment"]
        S1["Parallel T+0s Shutdown Signaling, /health 503 Drain & Lifespan wait_for Budget"]
        S2["Subprocess Supervisor (if D2=Option 2) & render.yaml Flag Alignment"]
    end

    subgraph Phase6 ["Phase 6: Empirical Verification (NOT EXECUTED IN THIS MISSION)"]
        T1["Real PG Concurrency, Fencing Epoch & Deletion-Race Suites"]
        T2["Chroma SIGKILL Crash Harness & 512MB Cgroup Memory Benchmark"]
        T3["Shutdown Timeline & E2E Acceptance Sign-Off (SD-* + ARC-*)"]
    end

    D1 --> M2
    D2 --> V2
    D2 --> S2
    D3 --> M1
    D6 --> DM_Fix

    M1 --> Q1
    M2 --> DM_Fix
    M2 --> V1

    V1 --> V2
    V2 --> V3
    DM_Fix --> I1
    Q1 --> Q2
    Q1 --> Q3
    Q2 --> I1
    Q3 --> I1
    V3 --> I1
    I1 --> I2
    I1 --> I3

    I2 --> S1
    I3 --> S1
    S1 --> S2

    S2 --> T1
    T1 --> T2
    T2 --> T3
```

### Prerequisite Decisions Required Before Each Downstream Activity

| Downstream Activity | Blocking Decision(s) Required Before Starting | Why Prioritized Sequencing Matters |
|---|---|---|
| **Database schema migrations** | `D1` (ephemeral-state fields), `D2` (worker IDs / heartbeat metadata), `D3` (retry caps / lease defaults) | Prevents throwaway migrations; partial unique indexes and PG `datasets` state columns depend on storage & retry semantics. |
| **Job queue implementation** | `D3` (lease/heartbeat/backoff defaults) + PG pool quota | Determines polling intervals, heartbeat renewal margins, and `AsyncEngine` pool sizing (`ADR-07`). |
| **Worker implementation** | `D2` (Option 1 in-process vs Option 2 subprocess vs Option 3 external service) | Dictates whether worker runs an asyncio loop or owns child OS PID lifecycle, signals, and IPC/HTTP boundaries. |
| **Vector versioning** | `D1` (persistence tier) + `D2` (`PersistentClient` single-owner vs `HttpClient`) + `D5` (`v1` retention window) | Shared local `PersistentClient` crashes under two OS processes; purge timing dictates storage headroom. |
| **Ingestion refactoring** | `D6` (`/upload` `job_id` response & legacy `api/` fate) + Vector ID salting | Changing `/upload` payload or deprecating `api/` affects frontend polling hooks (`useDataset.js`) and CI deployment tests. |
| **Shutdown coordination** | `D2` (in-process vs child subprocess supervisor) + `D1` (paid vs free Render `maxShutdownDelaySeconds`) | Supervisor escalation is only feasible with subprocess isolation; Free Tier fixes hard ceiling at `30s`. |
| **Deployment changes** | `D1`, `D2`, `Python 3.13.5` runtime check (`render.yaml:14-15`) | Avoids deploying incompatible `--timeout-graceful-shutdown` / multi-process commands onto unsupported Free-tier memory/runtime limits. |

---

## 10. Revised Implementation Roadmap

> **Scope Boundary Enforced:** The prior naive 6-phase plan (`remediation_plan.md:779-803`) is replaced below so schema migrations do NOT precede open architectural decisions. **`ComputePermitPool` and Mission 03 Step 2 remain explicitly EXCLUDED.**

| Stage | Objective | Key Deliverables & Target Files | Entry Gate | Exit Gate |
|---|---|---|---|---|
| **Gate 0** | **Decision Approval** | User signs off `D1–D6` (Section 16) + validates target PG connection cap & Python 3.13.5 compatibility | None (Current Gate) | Written approval of `D1–D6` |
| **Stage 1** | **Schema, Fencing & PG Truth** | Alembic `0005` (`processing_jobs` + `datasets` cols + `uq_active_job_per_dataset`); update `core.py`; remove full Parquet rewrites from `dataset_manager.py`; update `app.py` reads/upload `job_id` & legacy `api/` | Gate 0 signed | `alembic upgrade head`; zero Parquet mtime rewrite on status flip; upload returns `job_id` |
| **Stage 2** | **Version-Salted Vectors & Preflight Probe** | Salt physical chunk IDs in `chunker.py`/`vector_store.py`; lock `search`/`count`; build multi-check Verification Contract; create isolated preflight probe + PG/disk boot reconciliation | Stage 1 green | Concurrent staging test proves `"v1"` chunk IDs untouched; isolated probe catches corrupt test pickle |
| **Stage 3** | **Fenced Queue & Recovery Sweeper** | Implement `backend/services/queue/job_queue.py` (`SKIP LOCKED`, `claim_epoch`, `available_at`); heartbeat + self-fencing `ownership_lost`; periodic + startup lease sweeper (`SKIP LOCKED`) | Stage 1 green | Parallel `datalens_test` PG tests confirm 0 stale commits from expired Worker A |
| **Stage 4** | **Ingestion, Read Path & Delete Serialization** | Connect `ingestion_pipeline.py` to queue; fenced `LockNS(2001)` pointer activation; unblock `api_helpers.py:1058` / `GeminiEmbeddingService`; version-key `_context_cache`; delete/ingestion race protection + orphan scrubber | Stages 2 & 3 green | Delete-during-upload race leaves 0 zombie vectors; event loop stays responsive during RAG |
| **Stage 5** | **Shutdown Coordination & Manifest** | Wire parallel `T+0s` `/health -> 503` + worker stop + lifespan `asyncio.wait_for`; implement Option 2 subprocess supervisor (if chosen); align `render.yaml` & `DEPLOYMENT_ARCHITECTURE.md` | Stages 3 & 4 green | Shutdown timing tests confirm clean HTTP drain within configured budget |
| **Stage 6** | **Empirical Verification & Hardening** | Run planned crash, `SIGKILL` HNSW, cgroup `512MB` OOM/memory, and concurrency suites (`STLC` Phase 5) | Stage 5 green | All `SD-01..SD-18` (verified applicable subset) + `ARC-01..ARC-12` pass empirically |

---

## 11. SDLC Plan

1. **Phase 1 — Planning:** Scope strictly restricted to Mission 03 Step 1 prerequisites (shutdown safety, fenced job queue, ingestion recovery, vector atomicity, Chroma durability boundaries). Excludes `ComputePermitPool` / predictive ML queueing (Step 2). Define resource ceilings (`512MB` RAM, `30s` Render kill window, PG connection cap) and unblock Decision Gate 0 (`D1–D6`).
2. **Phase 2 — Requirement Analysis:** Enforce canonical definitions for `SD-01, SD-05, SD-06, SD-09, SD-11, SD-14, SD-17, SD-18` (preserving Step 1 baseline accountability) plus new remediation requirements `ARC-01..ARC-12` covering fencing, chunk salting, Parquet rewrite elimination, and ephemeral reset UX.
3. **Phase 3 — Architecture & Design:** Formalize revised ADRs (`ADR-01..ADR-07`), transactional lock ordering (`LockNamespace.DATASET = 2001`), physical/logical chunk ID separation, and isolated Chroma health verification contracts before modifying any file.
4. **Phase 4 — Implementation Planning:** Execute incremental Stages `1 -> 6` under expand/contract migrations, keeping legacy fallback safety until contract verification passes; eliminate PG-bypassing legacy `api/` divergence; document exact Rollback SQL (`alembic downgrade`).
5. **Phase 5 — Verification Strategy:** Combine PostgreSQL integration (`datalens_test` — never `datalens_dev`), async fault injection, real subprocess `SIGTERM`/`SIGKILL` crash harnesses, and cgroup RAM stress tests. Do NOT substitute SQLite mocks for `FOR UPDATE SKIP LOCKED` verification.
6. **Phase 6 — Release & Deployment Planning:** Validate Python `3.13.5` wheel compatibility in staging first; verify Alembic upgrade succeeds cleanly before container switchover; confirm Render `/health` draining `503` behavior and ephemeral storage warning indicators in UI.
7. **Phase 7 — Maintenance & Recovery Planning:** Document operational runbooks for poisoned jobs (`failed` diagnosis), Chroma quarantine/rebuild recovery on persistent volumes, orphan vector scrub metrics, and connection-pool exhaustion mitigation.

---

## 12. STLC Plan

> **Strict Read-Only Status:** All STLC phases below define the **planned verification strategy and test catalog ONLY**. **Zero tests were modified, created, or executed during this review.**

1. **Requirement Analysis (Testability Mapping):** Map every `SD-*` and `ARC-*` criterion to deterministic pass/fail assertions, explicitly flagging `SD-17` and `SD-18` HNSW crash checks as **empirically non-verifiable via unit mocks alone**.
2. **Test Planning:** Segregate fast unit mocks (`InMemoryStorageEngine`, SQLite test DB for ORM sanity) from mandatory **PostgreSQL-backed (`datalens_test`)** concurrency/locking tests and isolated **`subprocess`/`cgroup`** chaos tests (`pytest`, `pytest-asyncio`, `psycopg`/`asyncpg`, subprocess signal harnesses). Preserve `datalens_dev` untouched.
3. **Test Case Development (Catalog Defined in Section 13.2):** Design test cases across all 10 required disciplines: Unit, Integration, System, Acceptance, Concurrency, Fault Injection, Crash Recovery, Data Consistency, Resource Exhaustion, and Process Lifecycle Testing.
4. **Test Environment Setup (`PLANNED`):** Isolate test artifacts strictly in `tmp_path` (`dataset_storage`, `chroma_db`) and target PostgreSQL `datalens_test` database only; guard test runs with explicit `DATABASE_URL` safety assertions and capped `512MB` container/cgroup harnesses for memory tests.
5. **Test Execution Order (`NOT EXECUTED`):** Stage execution: *(a)* Static lint + existing regression suites (`test_database.py`, `test_lock_helper.py`, `test_dataset_deletion_lifecycle.py`, `test_deployment_architecture.py`), *(b)* Unit & state-machine contracts, *(c)* Real PG `SKIP LOCKED`/fencing integration, *(d)* Deletion-race & fault injection, *(e)* Subprocess `SIGKILL`/HNSW & `512MB` RAM stress tests, *(f)* Production build & UI job-polling E2E.
6. **Defect Reporting & Retesting (`PLANNED`):** Any split-brain commit (`rowcount` leak), `"v1"` vector overwrite during staging, zombie vector surviving deletion, or Python crash-loop on corrupt HNSW is a **release-blocking P0 defect**.
7. **Test Cycle Closure (`PLANNED`):** Gate closure requires 100% pass across PG concurrency, fault-injection, crash-recovery, and empirical HNSW durability metrics, plus updated documentation matching measured exit bounds and RAM ceilings.

---

## 13. Test Strategy and Acceptance Criteria

### 13.1 Planned Multi-Layer Test Strategy Matrix (`[PROPOSED DESIGN] — NOT EXECUTED`)

| Test Discipline | Target System Boundary | Execution Environment | Key Failure Mode Caught |
|---|---|---|---|
| **1. Unit Testing** | Chunk ID generation, Verification Contract, backoff math, state transitions, cache keys | Isolated Python / SQLite | Missing `vector_version` salt, `len(chunks)==0` crash, stale cache key format |
| **2. Integration Testing** | `JobQueueService` + SQLAlchemy + PG `SKIP LOCKED` + `LockHelper` + `ChromaVectorStore` | Real `datalens_test` PG + local `tmp_path` Chroma | `SKIP LOCKED` SQL syntax errors, `claim_epoch` race, `ON DELETE CASCADE` interaction |
| **3. System Testing** | Full `/upload -> job_worker -> Verification -> active pointer swap -> /chat -> DELETE` | Full FastAPI ASGI + Worker process + PG + Chroma | Broken `/upload` -> `/jobs/{id}` -> `/chat` end-to-end contract |
| **4. Acceptance Testing** | Canonical `SD-01..SD-18` + `ARC-01..ARC-12` user/ops guarantees | Staging / full harness | Regression against governance acceptance criteria |
| **5. Concurrency Testing** | Multi-worker job claims, simultaneous sweeper calls, concurrent re-upload/chat | Parallel OS processes / asyncio tasks vs PG `datalens_test` | Duplicate claim, `attempt_count` double increment, `search()`/`add_chunks()` lock clash |
| **6. Fault Injection** | Simulated Gemini 429/timeout on batch N, DB disconnect pre/post commit, expired lease resume | Monkeypatched HTTPX / PG proxy / delayed hooks | Stale Worker A overwriting epoch 2, half-written batch leak, ambiguous commit crash |
| **7. Crash Recovery** | Real `os.kill(pid, SIGKILL)` / `SIGTERM` during `upsert` compaction & ingestion | Real subprocess `uvicorn` / worker harness | Corrupt `index_metadata.pickle` crash-loop, orphaned staging chunks, lost leases |
| **8. Data Consistency** | `"v1"` availability mid-`"v2"` upload; 0 zombie vectors after mid-flight delete; metadata match | Parallel reader + writer + deletion threads/processes | Chunker `"v1"` primary-key overwrite, stale `_context_cache`, late tombstone vectors |
| **9. Resource Exhaustion** | `50MB` CSV upload + profiling + RAG chunking + ML fit under `512MB` RAM limit | Linux Docker `--memory=512m` (no swap) / memory profiler | Parquet double-read OOM, Chroma HNSW + Pandas RSS breach, PG pool timeout |
| **10. Process Lifecycle** | `SIGTERM` during idle, active chat/HTTPX, blocked native C call (Option 1 vs Option 2) | Subprocess signal timing harness | CPython `_python_exit()` hang on AnyIO `WorkerThread`, un-timed `lifespan.shutdown()` |

### 13.2 Planned Test Case Specifications (`PLANNED / NOT EXECUTED`)

- **`TC-FENCE-01` (Concurrency & Fault Injection — Split-Brain Worker A Resume):** Freeze Worker A (`epoch=1`, `staged='v_1_e1'`) after embedding; let lease expire (`1s` test lease) and Worker B claim & commit `epoch=2` (`'v_1_e2'`). Resume Worker A. *Assert:* Worker A heartbeat and final commit match `0` rows, `datasets.active_vector_version == 'v_1_e2'`, Worker A leaves `'v_1_e2'` Chroma chunks intact, and Reconciler purges `'v_1_e1'`.
- **`TC-VEC-01` (Data Consistency — Version-Salted Non-Overwrite):** Upload dataset -> verify `'v1'` `100` chunks live. Start re-ingestion `'v2'` over identical rows and inject fault on batch `2`. *Assert:* Physical Chroma IDs differ (`v1:...` vs `v2:...`), `'v1'` count stays `100`, RAG chat against `'v1'` succeeds 100%, and `0` `'v2'` chunks appear in search.
- **`TC-VEC-02` (Unit/Integration — Zero-Chunk / Oversized-Row Dataset):** Upload CSV whose single row > `600` tokens (`chunker.py:84-86`). *Assert:* Verification Contract recognizes intentional `0`-chunk state cleanly without raising `"0 vectors"` runtime error and transitions explicitly cleanly.
- **`TC-PQ-01` (Resource Efficiency — Zero Parquet Rewrite):** Monitor `.parquet` file `st_mtime_ns` and inode across `'PENDING' -> 'PROCESSING' -> 'READY'`. *Assert:* `.parquet` file is written **exactly once** at initial registration.
- **`TC-DEL-01` (Concurrency & Deletion Race):** Delay mock `embed_documents()` via `asyncio.Event`; fire `DELETE /datasets/{id}` mid-flight; release worker. *Assert:* `LockNS(2001)` + cascade tombstone aborts worker safely, active dataset returns `404`, and `0` zombie Chroma vectors remain after abort/reconciler pass.
- **`TC-CHROMA-01` (Crash Recovery — `SIGKILL` & Isolated Preflight Probe):** Run child writer executing 50 `upsert` cycles under `RustBindingsAPI`, issuing `SIGKILL` (`kill -9`) mid-write; also test truncated `index_metadata.pickle`. *Assert:* Isolated preflight subprocess catches native crash cleanly (`returncode != 0`), parent API still boots to `/health` & SQL analytics without crash-looping, and rebuild triggers cleanly when Parquet persists.
- **`TC-LIFE-01` (Process Lifecycle — Native Thread Shutdown Truth Test):** Inject blocking C/time sleep (`20s`) inside `get_dataset_profile` (`run_in_threadpool`). Send `SIGTERM` with `--timeout-graceful-shutdown 5` and `8s` lifespan budget. *Assert:* Option 1 process hangs `_python_exit()` beyond `15s` (proving `<= 20s` claim false without external kill), whereas Option 2 supervisor `SIGKILL`s child at deadline so API exits cleanly `< 15s`.
- **`TC-MEM-01` (Resource Exhaustion — 512MB Container Budget):** Replay concurrent upload (`25MB` CSV) + profiling + ingestion + RAG chat inside `512MB` RAM cgroup. *Assert:* Measure actual peak RSS and determine whether Option 1 / Option 2 stays under `460MB` watermark or triggers OOM killer.

### 13.3 Acceptance Criteria Restoration (`SD-*`) & New Criteria (`ARC-*`)

#### Canonical `SD-*` Preservation Audit
> **`[CONFIRMED DEFECT]` Governance Exposure:** `mission03_shutdown_safety_final_verification_and_closure.md:328-351` silently reassigned canonical `SD-01, SD-05, SD-06, SD-09, SD-11, SD-14, SD-17, SD-18` from `correction_review.md:433-453` and `final_closure_review.md:224-244`. `remediation_plan.md` then compounded the drift by dropping `SD-06`/`SD-11` and inventing `SD-*-A/B/C/D`. **Canonical definitions and statuses are restored verbatim below:**

| ID | Canonical Definition (`correction_review.md:433-452` & `final_closure_review.md:224-243`) | Drifted Meaning in Prior Docs *(Rejected)* | Current Code Status | Notes for Target Verification |
|---|---|---|---|---|
| **`SD-01`** | **ML training compute thread lifecycle** (`PredictiveEngine` pure compute thread behavior) | Reassigned to "Bounded Process Exit <= 30s" (`SD-01-A <= 20s`) | **PASS WITH LIMITATIONS** (`final_correction_review.md:243`) | In-memory ML compute holds no DB/disk locks, but C-extensions cannot be cooperatively cancelled; thread launcher unimplemented. |
| **`SD-05`** | **Cleanup idempotency & reconciler background task cancellation** | Reassigned to "ThreadPoolExecutor Clean Drain" (`SD-05-A`) | **PASS WITH LIMITATIONS** (`final_closure_review.md:230`) | Tombstone cleanup is idempotent, but reconciler's 9 `asyncio.to_thread` calls join at CPython `_python_exit()`. |
| **`SD-06`** | **Database engine disposal & connection lifecycle** | Reassigned to "Starlette Background Task Draining" then **dropped** | **PASS WITH LIMITATIONS** (`final_closure_review.md:231`) | `close_db()` (`db/session.py:92`) calls `engine.dispose()`, closing idle pooled sockets; checked-out active connections survive until task finish. |
| **`SD-09`** | **Persistent storage crash recovery** (PG WAL, Parquet atomic swap, Chroma HNSW) | Reassigned to "Ingestion Pipeline Crash Consistency" (`SD-09-A..D`) | **OPEN** (`final_correction_review.md:246`) | PG & Parquet swap recover cleanly; Chroma HNSW binary `SIGKILL` survival unverified & lacks persistent Render Free disk. |
| **`SD-11`** | **Shutdown behavior & exit blocker termination** | Reassigned to "Tombstone Reconciler Crash Safety" then **dropped** | **FAIL** (`final_correction_review.md:247`) | No graceful shutdown flags or lifespan timeout exist; AnyIO shielded threads block exit until platform kill. |
| **`SD-14`** | **Reconciler operations have justified cancellation / recovery strategy** | Reassigned to "ChromaDB Index Crash Consistency" (`SD-14-A..B`) | **PASS WITH LIMITATIONS** (`final_correction_review.md:248`) | All 9 `to_thread` sites are read-only or idempotent, though `reconciler.py:1145-1243` holds open PG tx across disk/Chroma I/O. |
| **`SD-17`** | **Process exit guarantee fully supported or explicitly marked UNVERIFIED** | Reassigned to "Render Free-Tier Compatibility" (`SD-17-A..B`) | **PASS (UNVERIFIED AT APP LAYER)** (`final_closure_review.md:242`) | App-layer deterministic exit remains **UNVERIFIED** without OS subprocess isolation / supervisor `SIGKILL`. |
| **`SD-18`** | **Forced termination does not create unrecoverable persistent state** | Reassigned to "Multi-Worker Coordination" (`SD-18-A..B`) | **PASS WITH LIMITATIONS** (`final_closure_review.md:243`) | Active RAG ingestion currently destroys old vectors pre-insert and sticks in `PROCESSING`; needs `ARC-01..ARC-10` fixes. |

#### New Remediation Acceptance Criteria (`ARC-01` .. `ARC-12`)

| New ID | Requirement Title | Target Verification Criterion | Status (`NOT EXECUTED`) |
|---|---|---|---|
| **`ARC-01`** | Monotonic Fencing Tokens (`claim_epoch`) | Expired Worker A committing late gets `rowcount == 0` and cannot alter PG job or dataset version | `PLANNED` |
| **`ARC-02`** | Authoritative PG Queue & Retry Backoff | Claims use `SKIP LOCKED`, `available_at <= NOW()`, max retry cap, and `/upload` returns `job_id` | `PLANNED` |
| **`ARC-03`** | Eliminate Full Parquet Rewrites on Status Change | Dataset status transitions execute purely in PG with zero `.parquet` file rewrite & unified status reads | `PLANNED` |
| **`ARC-04`** | Version-Salted Chroma Physical IDs | Staging `"v2"` uses `{version}:{logical_id}`, preserving 100% of `"v1"` chunks until PG activation commits | `PLANNED` |
| **`ARC-05`** | Strict Staging Verification Contract | Verifies ID set equality, dimensionality, owner metadata, and handles `0`-chunk datasets cleanly | `PLANNED` |
| **`ARC-06`** | Fenced Activation & Safe Version Search + Cache | Search locks collection, filters active version from PG, and keys `_context_cache` with `active_vector_version` | `PLANNED` |
| **`ARC-07`** | Deletion-vs-Ingestion Serialization & Orphan Scrub | Deleting dataset mid-ingestion leaves `0` zombie Chroma vectors via `LockNS(2001)` + orphan scrubber | `PLANNED` |
| **`ARC-08`** | Non-Blocking Event-Loop RAG Retrieval | `Retriever.retrieve()` / Gemini embedding never blocks main asyncio event loop synchronously | `PLANNED` |
| **`ARC-09`** | Process-Isolated Chroma Preflight & Empirical Probe | Preflight probe runs out-of-process (`subprocess`/`HttpClient`), preventing `SIGSEGV` API crash-loops | `PLANNED` |
| **`ARC-10`** | Ephemeral Storage Discrepancy Reconciliation | Lost local disk + surviving PG metadata transitions cleanly to explicit `STORAGE_EPHEMERAL_EXPIRED` | `PLANNED` |
| **`ARC-11`** | Bounded Pool & Coordinated Shutdown Budget | Bounded PG pools; parallel `T+0s` `/health 503` + lifespan `wait_for`; isolated worker `SIGKILL` if Option 2 | `PLANNED` |
| **`ARC-12`** | Legacy `api/` Route Alignment / Deprecation | Legacy Vercel `api/` endpoints cannot bypass PG queue or expose unisolated hardcoded UUID writes | `PLANNED` |

---

## 14. Deployment and Resource Constraints

| Constraint Area | Verified Baseline (`render.yaml`, `config.py`, `db/config.py`, Render Docs) | Operational Impact on Mission 03 Step 1 |
|---|---|---|
| **Memory Budget (Render Free)** | `plan: free` (`render.yaml:11`) -> **`512MB` RAM ceiling** (`[VERIFIED FACT]`), zero swap | Pandas + PyArrow + FastAPI + ChromaDB `RustBindingsAPI` + HNSW graph + 25MB+ CSV buffers compete for `512MB`. Full Parquet rewrites (`dataset_manager.py:1107`) double allocation and invite kernel `SIGKILL` OOM (`Scenario 3`). |
| **Ephemeral Filesystem** | `./dataset_storage` + `./chroma_db` share local container disk (`render.yaml:20-23`, `DEPLOYMENT_ARCHITECTURE.md:53`); wiped on 15m idle sleep, crash, restart, or deploy; no Free persistent disk | Makes automated post-restart Parquet rebuild **impossible** after container reset on Free Tier. External PostgreSQL becomes out-of-sync with empty local disk unless explicit `STORAGE_EPHEMERAL_EXPIRED` state is tracked (`ARC-10`). |
| **Platform Shutdown Window** | Render default `maxShutdownDelaySeconds = 30s` pre-`SIGKILL`; extended shutdown requires paid tier; `render.yaml:10` lacks timeouts | Uvicorn `--timeout-graceful-shutdown` only bounds HTTP drain before `lifespan.shutdown()`. Hard termination still relies on Render `SIGKILL` (Option 1) or parent->child `SIGKILL` (Option 2). |
| **CPU & Free Service Quota** | Burstable shared vCPU; 1 free web service, 0 free background worker services | Heavy CPU profiling/chunking competes with HTTP `/health` and `/chat` latency unless isolated or yielded cleanly. Paid decoupled worker + persistent disk starts at ~`\$7–\$14+/month`. |
| **Runtime Version Parity** | `render.yaml:15` pins `PYTHON_VERSION: "3.13.5"`, while `.venv` runs Python `3.12` | Native wheels (`pyarrow`, `chromadb`, `hnswlib`, `tiktoken`) and CPython `_shutdown` semantics on `3.13.5` remain `[UNVERIFIED RISK]`. |
| **PostgreSQL Connections** | Default `DB_POOL_SIZE=5 + DB_MAX_OVERFLOW=10` per engine (`db/config.py:82-83`) + `NullPool` (`db/locks.py`) | Dual-process architectures (`30+` max potential sockets during rolling deploy overlap) can exhaust entry-level hosted PG limits unless explicitly capped (`ADR-07`). |

---

## 15. Remaining Evidence Gaps

Every item below requires empirical execution outside read-only review before `READY` architectural sign-off:
1. **`[UNVERIFIED RISK]` ChromaDB `1.5.9` `RustBindingsAPI` Crash Behavior:** Exact survival vs corruption modes (`pickle.load` vs `.bin` vs SQLite WAL) under mid-compaction `SIGKILL`.
2. **`[UNVERIFIED RISK]` Actual `512MB` Container Memory Footprint:** Measured peak RSS under Option 1 vs Option 2 (`API + Child Worker` / `HttpClient`) with `25–50MB` Excel/CSV uploads, profiling, embedding batches, and HNSW queries.
3. **`[UNVERIFIED RISK]` Render Actual Multi-Process Signal Delivery:** Whether Render sends `SIGTERM` only to PID 1 or the whole process group, and exact elapsed wall-clock grace seconds observed in production staging.
4. **`[UNVERIFIED RISK]` Python `3.13.5` Runtime & Wheel Parity:** Install/import/GIL/threading parity across `requirements.txt` on Render's Python `3.13.5` target (`render.yaml:15`).
5. **`[UNVERIFIED RISK]` Gemini `batchEmbedContents` Latency & Retry Tail:** Real P95/P99 latency under 100-chunk batches and 429 rate-limit behavior over concurrent dataset uploads.
6. **`[UNVERIFIED RISK]` Hosted PostgreSQL Connection Limit:** Maximum concurrent connections permitted by the target deployment DB provider (`20` vs `60` vs `100+`).

---

## 16. Decisions Requiring User Approval

| Decision ID | Decision Topic | Concrete Options & Engineering Tradeoffs |
|---|---|---|
| **`D1`** | **Target Hosting Tier & Vector/Dataset Persistence Guarantee** | **Option A (Render Free Tier — Ephermeral):** Retain zero infrastructure cost; explicitly drop "crash/redeploy rebuild without re-upload" guarantee across container resets and surface `STORAGE_EPHEMERAL_EXPIRED` UX prompt (`\$0/mo`). <br>**Option B (Paid Persistence Tier — Starter Web + Persistent Disk / S3 + External Vector/Worker):** Guarantees Parquet & vector durability and clean process isolation (`\$7–\$21+/mo`). |
| **`D2`** | **Worker Process & Chroma Ownership Model** | **Option A (In-Process Asyncio Loop + Threadpools):** Minimal baseline RSS; simple deployment; **CANNOT guarantee hard `< 20s` native-thread termination** or OOM isolation inside API container.<br>**Option B (Same-Container Supervisor: Lightweight API + Child Worker Subprocess over PG + Worker-Owned/Local-HTTP Chroma):** Achieves hard parent `SIGKILL` shutdown bound & OOM crash isolation; **requires Empirical `512MB` RAM RSS check first**.<br>**Option C (Separate Render Background Worker Container + Shared Vector DB):** Cleanest separation; requires Paid Render tier (`Option B` under `D1`). |
| **`D3`** | **Lease/Heartbeat Timing & PG Pool Caps** | **Option A (`120s` Lease / `20s` Heartbeat / API Pool `4+4`, Worker Pool `3+2`):** Faster crash recovery (`~2m` vs `5m`), safe margin over `30s` Gemini timeout.<br>**Option B (`300s` Lease / `30s` Heartbeat):** Slower stuck-job recovery (`5m`), lower write rate. |
| **`D4`** | **Retry Budget & Ephemeral Expiry Policy** | **Option A (Max `3` Backoff Retries `30s/60s/120s` for transient faults, `0` Retries when Parquet missing/permanent error):** Prevents crash-loops on missing ephemeral files or malformed CSVs.<br>**Option B (`0` Retries fail-fast on all errors):** Lowest quota burn; requires manual user retry on transient 429s. |
| **`D5`** | **Old Vector Version Cleanup Window** | **Option A (Immediate Best-Effort Post-Activation Purge + Reconciler Scrubber Fallback):** Minimal RAM/disk footprint on `512MB` containers (Recommended for Free Tier).<br>**Option B (Delayed Retention e.g. 24h):** Supports rollback at cost of persistent `2x` vector memory/disk usage. |
| **`D6`** | **Legacy `api/` Handlers & `/upload` Contract** | **Option A (Deprecate/Remove `api/upload.py`, `api/chat.py`, `api/filter.py` from active app routing & return `job_id` in `/upload` response):** Eliminates PG bypass and lets UI poll `/jobs/{job_id}` directly.<br>**Option B (Preserve legacy `api/` Vercel stubs quarantined for non-DB tests only + keep `/upload` additive with optional `job_id`).** |

---

## 17. Explicit Final Verdict

```
================================================================================
EXPLICIT FINAL VERDICT: NOT READY
================================================================================
1. CRITICAL GUARANTEES IN mission03_step1_architecture_remediation_plan.md ARE
   FACTUALLY UNSUPPORTED OR BROKEN:
   - Claimed <= 20s / T+21.0s process exit guarantee is disproved by Uvicorn 0.54.0
     lifespan ordering (no timeout on LifespanOn.shutdown) and un-cancellable
     non-daemon AnyIO WorkerThread / asyncio.to_thread joins on _python_exit().
   - Proposed Blue-Green vector swapping is actively broken because
     TokenRowChunker builds primary-key IDs without vector_version, causing
     staged chunks to overwrite live v1 chunks in place.
   - FOR UPDATE SKIP LOCKED + lease without monotonic claim_epoch allows stale
     workers resuming past lease expiry to commit split-brain updates.
   - "Automated rebuild from Parquet without re-upload" contradicts Render Free
     ephemeral disk reality (where Parquet & Chroma wipe together) and lacks
     persisted embedding/chunker configuration columns.
   - Canonical SD-01..SD-18 criteria suffered silent governance drift (SD-06 &
     SD-11 dropped; remaining IDs redefined).

2. REQUIRED PREREQUISITES BEFORE ANY IMPLEMENTATION OR MIGRATIONS:
   - Resolve Decisions D1–D6 (Section 16) explicitly with user approval.
   - Complete empirical evidence validation (Section 15), notably 512MB RAM
     profiling if Option 2 subprocess topology is chosen and Python 3.13.5 check.

3. REPOSITORY SAFETY COMPLIANCE:
   - Zero source files modified. Zero tests executed. Zero migrations run.
   - ComputePermitPool and Mission 03 Step 2 remain untouched and out of scope.
================================================================================
```

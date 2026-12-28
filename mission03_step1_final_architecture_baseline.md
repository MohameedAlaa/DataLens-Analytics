# DataLens Analytics — Phase 08, Mission 03, Step 1
# Final Architecture Baseline, Decision Lock & Closure Record

**Closure Role:** Final Architecture Consolidation & Decision Lock (Step 1: Process Shutdown Safety Architecture)  
**Scope:** Phase 08, Mission 03, Step 1 ONLY (excludes `ComputePermitPool` and Mission 03 Step 2)  
**Execution Mode:** STRICT READ-ONLY (Documentation Creation Only)  
**Repository Branch:** `fix/engineering-health-check`  
**Prior Authority Reviewed:** [`mission03_step1_architecture_correction_review.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_architecture_correction_review.md), [`mission03_step1_architecture_remediation_plan.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_architecture_remediation_plan.md), and historical `mission03_shutdown_safety_*.md` reports  
**Companion Deliverable:** [`mission03_step1_implementation_roadmap.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_implementation_roadmap.md)  
**Final Verdict:** **`READY WITH EXPLICIT LIMITATIONS`** *(Documentation Closure Complete: D1 user-approved as **Render Free, \$0/month** and D2–D6 locked; Implementation & Verification Closure remains **INCOMPLETE** with `SD-03`, `SD-08`, `SD-11`, `SD-18` currently `FAIL` and `ARC-01..ARC-14` `UNVERIFIED`/planned until Steps 1–9 are implemented and empirically verified)*

---

## Epistemic Classification Legend

Every consequential statement in this document is explicitly classified as one of the five mandatory categories:
- **`[VERIFIED SOURCE FACT]`**: Directly observed in repository files, Alembic migrations, configuration files, or test suites.
- **`[VERIFIED RUNTIME FACT]`**: Directly verified in installed `.venv` package source code (`uvicorn`, `anyio`, `chromadb`, `starlette`, `sqlalchemy`) or authoritative platform documentation.
- **`[ARCHITECTURAL DEDUCTION]`**: Rigorous engineering deduction derived directly from verified facts and language/database concurrency semantics.
- **`[RECOMMENDED DECISION]`**: Selected authoritative architecture decision chosen under Rules A–E.
- **`[UNVERIFIED RISK]`**: Empirical runtime behavior (C++/Rust HNSW `SIGKILL` survival, actual `512MB` peak RSS headroom, Python `3.13.5` wheel parity) requiring post-approval execution during Step 9 verification.

---

## Skills & MCP Verification Log

All core domain skills applied in this documentation correction pass were read in full (`SKILL.md`):
- [`backend-architect`](file:///C:/Users/moham/.gemini/config/skills/backend-architect/SKILL.md) (329 lines): Applied to service boundary definition, Uvicorn concurrent signal-vs-HTTP drain semantics (`E1..E8`), deletion fencing gates, non-blocking I/O isolation, and fail-closed legacy route compatibility.
- [`database-architect`](file:///C:/Users/moham/.gemini/config/skills/database-architect/SKILL.md) (263 lines): Applied to PostgreSQL `FOR UPDATE SKIP LOCKED`, monotonic `claim_epoch` fencing, `max_attempts = 4` retry backoff (`30s/60s/120s`), expand-safe Alembic `0005` schema (retaining nullable `user_id` DDL while enforcing `user_id` at application enqueue gates), partial unique active-job indexing, and bounded pool design.
- [`testing-qa`](file:///C:/Users/moham/.gemini/config/skills/testing-qa/SKILL.md) (230 lines): Applied to canonical `SD-01..SD-18` & `ARC-01..ARC-14` traceability, bounded `50`-run (`10 × 5`) `SIGKILL` experiment allocation with `PASS`/`FAIL`/`INCONCLUSIVE` criteria and corrupt-state artifact preservation, deletion concurrency barrier tests, negative cross-tenant `/jobs/{job_id}` & `410` vs `404` tests, and non-executed STLC planning.
- *(Prior architecture baseline rounds also consulted `senior-architect`, `writing-plans`, `python-fastapi-development`, and earlier `context7`/`search_web` checks; in this correction pass zero MCP tools were executed and `list_plugin_accounts` confirmed no plugin account sign-ins configured or modified.)*

---

## 1. Executive Decision Summary

Mission 03 Step 1 fixes four systemic reliability failures discovered in DataLens Analytics: (1) untracked `BackgroundTasks` ingestion leaving PostgreSQL `processing_jobs` permanently `"pending"` (`backend/app.py:361-391`), (2) destructive vector wipe before replacement combined with unversioned `TokenRowChunker` IDs (`ingestion_pipeline.py:102`, `chunker.py:93-95`), (3) synchronous RAG retrieval blocking the FastAPI event loop and heavy full-Parquet rewrites during status updates (`api_helpers.py:1058`, `dataset_manager.py:1107-1122`), and (4) missing shutdown coordination across Uvicorn, lifespan workers, and legacy routes (`render.yaml:10`, `app.py:89-117`, `api/`).

Rather than over-engineering multi-process IPC or paid distributed brokers that cannot fit `512MB` containers safely, this baseline locks **one coherent, dependency-ordered architecture**:

1. **Co-Located Modular Single-Process Cooperative Runtime (`D2` — No User Approval Needed):** Keep `--workers 1` single-process ownership (`uvicorn app:app`) so `chromadb.PersistentClient` preserves strict single-writer SQLite exclusivity and single-interpreter `512MB` RAM headroom, while extracting a clean `JobQueueService` + `IngestionWorkerService` boundary for future portability. Eliminate event-loop sync blockers via `httpx.AsyncClient(timeout=15.0)` and offloaded search under thread-safe Chroma locks.
2. **Fenced PostgreSQL Job Queue (`D3` — No User Approval Needed):** Use `SELECT ... FOR UPDATE SKIP LOCKED` with monotonic `claim_epoch BIGINT` fencing tokens, `120s` leases, `20s` heartbeats using server `NOW()`, `ownership_lost` cooperative self-fencing, bounded retry backoff (`max_attempts = 4` total attempts: wait `30s` after Attempt 1, `60s` after Attempt 2, `120s` after Attempt 3, terminal `failed` after Attempt 4), and conditional `WHERE claim_epoch = :e` updates.
3. **Single-Authority PostgreSQL State Machine (`D4` — No User Approval Needed):** Eliminate the redundant `CLAIMED` state, eliminate full Parquet rewrites from status updates, unify `/datasets`, `/jobs/{job_id}`, and `/chat` status reads onto PostgreSQL (`PENDING|PROCESSING|READY|FAILED` + `storage_state`), add `job_id` additively to `/upload`, harden/extend existing `GET /jobs/{job_id}` (`backend/app.py:1128-1166`) with strict owner joins & attempt/storage metadata, and run a fenced `SKIP LOCKED` lease sweeper at boot and every `30s`.
4. **Version-Salted Vector Replacement & Process-Isolated Startup Preflight (`D5` — No User Approval Needed):** Separate logical `chunk_id` (citations) from version-salted Chroma primary keys (`{vector_version}:{logical_chunk_id}`), enforce a multi-check Verification Contract prior to single-TX PG `active_vector_version` activation (`LockNamespace.DATASET = 2001`), key `_context_cache` by version, isolate cold-start Chroma HNSW/SQLite corruption probing in a short-lived child verification subprocess, and run a periodic Reconciler orphan scrubber.
5. **Legacy `api/` Production Guard & Test Compatibility (`D6` — No User Approval Needed):** Keep `api/` excluded from production (`backend/app.py`, `render.yaml`, absent root `vercel.json`), fail closed with HTTP `410`/`503` if `APP_ENV=production` or `DATABASE_URL` is configured, and preserve test-harness compatibility for `test_deployment_architecture.py` and `test_serverless_lifecycle.py`.
6. **Ephemeral Render Free Storage Lifecycle & Explicit Re-Upload Contract (`D1` — USER APPROVED: Render Free, `$0/month`):** Retain `plan: free` (`$0/month`, ephemeral `./dataset_storage` and `./chroma_db` in `render.yaml`) as approved by the user. Because Render Free wipes local disk across container restarts, redeployments, and 15-minute idle spin-downs—and external PostgreSQL does **not** hold source file bytes—missing Parquet **cannot** be reconstructed automatically. Instead, boot reconciliation and pre-claim checks transition missing datasets deterministically to `storage_state = 'EPHEMERAL_EXPIRED'`, fail open jobs with `0` retries, never report fake `"READY"`, return owner-scoped HTTP `410 Gone` + explicit UI re-upload guidance, and surface `/jobs/{job_id}` expiration status cleanly.

> **Final Verdict:** **`READY WITH EXPLICIT LIMITATIONS`** — **`D1` (`Render Free, $0/month`)** is approved by the user and **`D2–D6`** are technically locked and aligned across [`mission03_step1_implementation_roadmap.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_implementation_roadmap.md). Implementation remains unstarted pending explicit authorization to proceed into **Gate 0 / Step 1**.

---

## 2. Current Architecture Facts

Every critical baseline fact below was directly inspected in source, migrations, or `.venv` packages:

1. **`[VERIFIED SOURCE FACT]` Lifespan, `/upload` & Existing `/jobs/{job_id}` Disconnection (`backend/app.py:89-117, 361-404, 1128-1166`, `core.py:233-238`):** `lifespan` starts and stops `ModelReconcilerWorker` and calls `await close_db()`. `/upload` writes Parquet via `dataset_manager.register_dataset()` (`297`), inserts `Dataset` and `ProcessingJob(user_id=current_user.id, status="pending")` (`351-367`), commits PG (`370`), enqueues `background_tasks.add_task(ingestion_pipeline.run_ingestion, ...)` (`384-391`), and returns `parsed_result` **without `job_id`** (`app.py:404`). Meanwhile `ingestion_pipeline.run_ingestion()` (`backend/services/ai/rag/ingestion_pipeline.py:42-142`) never imports or updates PostgreSQL, leaving `processing_jobs` stuck at `"pending"` forever. Separately, **`GET /jobs/{job_id}` and `GET /api/jobs/{job_id}` ALREADY EXIST (`backend/app.py:1128-1165`)** with `get_current_verified_user`, UUID validation (`404`), and `ProcessingJob.user_id == current_user.id` filtering (`1148-1155`, covered by `backend/tests/test_user_isolation.py:456-492`) — **however**, `ProcessingJob.user_id` is `nullable=True` (`core.py:237`), `app.py:1159` returns raw `"dataset_id": job.dataset_id` instead of `str(job.dataset_id)`, the query does not join `Dataset.user_id` or return retry/attempt/`storage_state` fields, and `frontend/src/context/DataContext.jsx` neither polls `/jobs/{job_id}` nor handles `EPHEMERAL_EXPIRED`!
2. **`[VERIFIED SOURCE FACT]` Destructive Pre-Insert Delete & Unversioned Chunk IDs (`ingestion_pipeline.py:102-119`, `chunker.py:93-95, 131-133`, `vector_store.py:92, 112`):** `run_ingestion` calls `vector_store.delete_dataset()` (`102`) **before** `add_chunks()` (`104`), wiping live vectors if embedding or upsert fails midway. Worse, `TokenRowChunker.chunk()` computes `chunk_id = f"{dataset_id}_chunk_{sha256(f'{dataset_id}_{row_start}_{row_end}')[:12]}"` without any version salt, and `ChromaVectorStore.add_chunks()` calls `collection.upsert(ids=...)` into a shared `datalens_rag_v2` collection (`vector_store.py:60, 92, 112`), meaning staging `"v2"` without versioned physical IDs overwrites `"v1"` in place.
3. **`[VERIFIED SOURCE FACT]` Event-Loop Blocking Retrieval & Unlocked Chroma Reads (`api_helpers.py:1058`, `embedding_service.py:97`, `vector_store.py:164-243`):** `async def generate_chat_response_async()` invokes **synchronous** `retriever.retrieve()` directly inside the FastAPI asyncio event loop (`api_helpers.py:1058`), executing synchronous `httpx.Client(timeout=30.0)` calls (`embedding_service.py:97`) and unlocked `self.collection.query()` (`vector_store.py:174`). `count_vectors()` (`224`) and `get_vector_store()` (`238-243`) also lack `self._lock`. On dimension mismatch with `count() == 0`, `add_chunks()` deletes and recreates the global shared collection (`140-141`).
4. **`[VERIFIED SOURCE FACT]` Costly Full Parquet Rewrites, Split-Brain Status Defaults & Missing Expired UI (`dataset_manager.py:1099-1124`, `app.py:853, 883, 920-930`, `api_helpers.py:24`, `frontend/src/utils/apiClient.js`, `DatasetNavigator.jsx`):** `update_indexing_status()` and `update_rag_metadata()` re-read the entire `.parquet` file (`get_dataset`) and call `_engine.store()`, rewriting both `.parquet` and `.meta.json` just to flip status. When ephemeral disk is wiped while PostgreSQL retains `datasets`, `list_user_datasets` returns `rt_meta = {}` and **defaults `indexing_status` to `"READY"`** (`app.py:853, 883`), `get_dataset_details` DB fallback omits `indexing_status` and `storage_state` (`920-930`), `check_dataset_ready()` (`api_helpers.py:24`) defaults to `"PENDING"` (HTTP `409`), `chat()`/`filter()` (`app.py:480, 705`) return `404` when `.meta.json` is absent, and `_context_cache` keys only `{user_id}:{dataset_id}` without version. In `frontend/src/`, `DataContext.jsx`, `DatasetNavigator.jsx`, and `parseApiError()` in `apiClient.js` have no `EPHEMERAL_EXPIRED` / HTTP `410` state or `/jobs/` polling support.
5. **`[VERIFIED SOURCE FACT]` Deletion-vs-Ingestion Gap & Lock Hierarchy (`app.py:1085-1125`, `0004_ml_models.py:34-124`, `db/locks.py:56-78`, `reconciler.py:550-558, 1140-1243`):** `LockNamespace` defines `IDEMPOTENCY=1001`, `DATASET=2001`, `MODEL_SLOT=3001`, `MODEL_ID=3002`, and orthogonal `RECONCILER_CLAIM=5001`. PostgreSQL `AFTER DELETE ON datasets` fires `trg_datasets_record_storage_tombstone` creating `dataset_storage_tombstones`, while `ProcessingJob.dataset_id` has `ondelete="CASCADE"` (`core.py:229`). `delete_dataset` removes vectors and Parquet *before* PG commit and does not serialize against active ingestion workers. `ModelReconcilerWorker.reconcile_tombstone` executes idempotent cleanup steps via `asyncio.to_thread` (`1153, 1180`) while holding an open PG transaction until `db.commit()` (`1242`).
6. **`[VERIFIED RUNTIME FACT]` Uvicorn `0.54.0` Signal & Shutdown Order, AnyIO `WorkerThread`, CPython & ChromaDB `1.5.9` Internals:**
   - `.venv/Lib/site-packages/uvicorn/server.py:88-118, 281-312, 331-356`: `Server.serve()` enters `capture_signals()` (`signal.signal(sig, self.handle_exit)` on main thread) **before** `startup()` (`lifespan.startup()`). Upon signal arrival, `handle_exit()` (`351-356`) sets `self.should_exit = True` *only*; it does NOT notify FastAPI. When `main_loop()` exits, `Server.shutdown()` closes listening sockets (`285-286`), calls `connection.shutdown()` (`291-292`), waits `asyncio.wait_for(_wait_tasks_to_complete(), timeout=timeout_graceful_shutdown)` (`296-308`), and **only after HTTP drain finishes** calls `await self.lifespan.shutdown()` (`311`), which awaits `shutdown_event.wait()` (`uvicorn/lifespan/on.py:64-76`) with **no timeout**. Therefore, setting `shutdown_event` solely in `lifespan` `finally:` runs at `T + HTTP_drain`, **not** `T+0s`!
   - `.venv/.../anyio/_backends/_asyncio.py:1068-1152, 2744`: `run_in_threadpool` (used in `get_dataset_profile` at `app.py:1039`) schedules work on non-daemon `WorkerThread`s (`daemon=False`) under `CancelScope(shield=True)`; `asyncio.to_thread()` uses CPython's `ThreadPoolExecutor` joined unconditionally in `_python_exit()`.
   - `.venv/.../chromadb/config.py:120` & `local_persistent_hnsw.py:72-76`: Default `RustBindingsAPI` combines SQLite WAL metadata (`chroma.sqlite3`) with separate binary HNSW segment files and `pickle.load(index_metadata.pickle)` with **zero** cross-store 2PC atomicity.
7. **`[VERIFIED SOURCE FACT]` Deployment, Pool Defaults & Legacy `api/` Routes (`render.yaml:10-23`, `db/config.py:82-85`, `DEPLOYMENT_ARCHITECTURE.md:53-71`, `api/`):**
   - `render.yaml` specifies `plan: free`, `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1` (no `--timeout-graceful-shutdown`), `PYTHON_VERSION: "3.13.5"` (unverified vs local `.venv` Python 3.12), `STORAGE_ENGINE: disk`, `./dataset_storage`, and `./chroma_db` (ephemeral container storage).
   - `DatabaseSettings` defaults `DB_POOL_SIZE=5, DB_MAX_OVERFLOW=10` (`15` per engine) plus `LockHelper` `NullPool` connections.
   - `api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py` hardcode `user_id="11111111-1111-1111-1111-111111111111"`, bypass PG, and schedule `BackgroundTasks`. Production Vercel (`frontend/vercel.json:35-40`) rewrites `/api/*` directly to Render and `test_deployment_architecture.py:130` forbids root `vercel.json`; meanwhile `test_deployment_architecture.py` and `test_serverless_lifecycle.py` actively import `api/` for regression testing.

---

## 3. Deliverable B: Consolidated Decision Register (`D1–D6`)

### 3.1 Decision Summary Table

| ID | Decision Topic | Selected Option (`[RECOMMENDED DECISION]`) | Supporting Evidence | Rejected Alternatives | Key Tradeoffs | User Approval Required? | Final Status |
|---|---|---|---|---|---|---|---|
| **`D1`** | **Hosting & Persistent Storage** | **USER APPROVED: Render Free (`plan: free`, `$0/month`, Ephemeral Local Disk `./dataset_storage`, `./chroma_db`)** + Strict PG `EPHEMERAL_EXPIRED` + HTTP `410` + UI Re-Upload Contract | `render.yaml:11-23`, `DEPLOYMENT_ARCHITECTURE.md:53-71, 186`, `core.py:34-91`, `app.py:853, 883` | **Rejected D1 Paid Alternative:** Render Starter + 1GB Persistent Disk `/data` (`~$7.25/mo`); multi-service S3+Qdrant (`$30+/mo`); unmodified Render Free returning false `"READY"` | **\$0/mo cost**, `512MB` RAM ceiling; 15m idle sleep, restarts & deploys wipe disk -> mandatory user re-upload (`EPHEMERAL_EXPIRED`, never fake `"READY"` or impossible auto-rebuild) | **NO** *(Approved by User: `$0/mo` Free)* | **APPROVED & LOCKED (`Render Free, $0/mo`)** |
| **`D2`** | **Worker Topology** | **Option 1: Co-located Modular Single-Process Cooperative Worker** (`uvicorn --workers 1`, chained signal hook + `asyncio` Queue Worker + bounded I/O; isolated subprocess preflight check at boot only) | `DEPLOYMENT_ARCHITECTURE.md:54`, `512MB` RAM ceiling on Free tier, `uvicorn/server.py:281-312, 331-356`, `anyio/_asyncio.py:1081` | Permanent 2nd OS worker + Chroma HTTP server in `512MB` RAM; paid separate Render worker service (`$14+/mo`) | Maximizes `512MB` headroom & keeps `PersistentClient` single-owner; native C/AnyIO thread overrun still relies on platform `SIGKILL` (`30s`) | **NO** *(Technical constraint)* | **LOCKED** |
| **`D3`** | **Job Ownership & Fencing** | **PG `SKIP LOCKED` + Monotonic `claim_epoch` + `120s/20s` Lease/Heartbeat (PG `NOW()`) + `ownership_lost` + Conditional `WHERE`** (`max_attempts = 4` total attempts, delays `30s/60s/120s`) | `core.py:217-270`, `LockNamespace.DATASET (2001)` (`db/locks.py:60`) | Lease-only queue without epoch fencing; external Redis/Celery broker; claiming exactly-once execution | Cannot abort in-flight Gemini HTTP call between batches (side effects isolated per epoch); `20s` heartbeat adds tiny PG writes | **NO** *(Technical invariant)* | **LOCKED** |
| **`D4`** | **Ingestion State Machine & Recovery** | **PG Single Authority (`pending/processing/completed/failed` + `PENDING/PROCESSING/READY/FAILED` + `storage_state`) + Zero Parquet Rewrites + `GET /jobs/{job_id}` Hardening + Boot/30s `SKIP LOCKED` Sweeper** | `dataset_manager.py:1107-1122`, `app.py:404, 853, 883, 920-930, 1128-1166`, `api_helpers.py:24` | Keeping redundant `CLAIMED` state; rewriting full Parquet files on status flips; returning `"READY"` when ephemeral disk wiped | Requires Alembic `0005`, `InMemoryStorageEngine` test adapter, and owner-scoped `410` + UI re-upload flow; eliminates OOM rewrites & split-brain `"READY"` reads | **NO** *(Technical correctness)* | **LOCKED** |
| **`D5`** | **Atomic Vector Replacement & Chroma Durability** | **Version-Salted IDs (`{version}:{logical_id}`) + Multi-Check Verification Contract + Single-TX PG Activation (`LockNS 2001`) + Process-Isolated Startup Probe + Orphan Scrubber** | `chunker.py:93-133`, `citation_builder.py:25`, `vector_store.py:92, 112, 174`, `local_persistent_hnsw.py:74-76` | Shared unversioned IDs; naive `count == len(chunks)`; in-process `[0.0]*768` probe + global rename | Temporary `2x` chunks during staging; HNSW `SIGKILL` crash resilience remains `[UNVERIFIED RISK]` until Step 9 fault harness | **NO** *(Technical correctness)* | **LOCKED (with Empirical Test Gate)** |
| **`D6`** | **Legacy API Routes (`api/`)** | **Fail-Closed Guard (`APP_ENV=production` or `DB_CONFIGURED=True` -> HTTP `410/503`) + Preserved Test-Harness Shims + Additive `/upload` (`job_id`)** | `api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py`, `frontend/vercel.json`, `test_deployment_architecture.py`, `test_serverless_lifecycle.py` | Deleting `api/` outright (breaks 2 existing test suites); routing production traffic through `api/` | Keeps existing test suites green & avoids breaking `/upload` schema while preventing PG bypass in production | **NO** *(Backwards-compatibility fix)* | **LOCKED** |

---

### 3.2 Complete Resolution Record (`D1`–`D6`)

#### D1. Hosting and Persistent Storage (`[RECOMMENDED DECISION]` — **USER APPROVED: Render Free, `$0/month`**)
1. **Approved Decision:** Retain **Render Free (`plan: free`, `$0/month`)** with local ephemeral container storage (`STORAGE_ENGINE=disk`, `DATASET_STORAGE_DIR=./dataset_storage`, `CHROMA_PERSIST_DIR=./chroma_db`) per explicit user approval. Architect all persistence reconciliation explicitly around external PostgreSQL `datasets.storage_state` (`AVAILABLE | EPHEMERAL_EXPIRED | REBUILD_REQUIRED`) using an **honest ephemeral-expiration & mandatory user re-upload contract** — zero cross-restart data recovery or background Parquet rebuild claims.
2. **Rejected Alternatives:**
   - **Render Starter + 1GB Persistent Disk mounted at `/data` (`~$7.25/month`):** Rejected by user budget/tier approval in `D1`.
   - **Multi-Service S3/R2 + External Qdrant/`pgvector` (`$30+/month`):** Out of Step 1 scope and budget.
   - **Unmodified Render Free Returning False `"READY"` (`app.py:853, 883`):** Rejected due to silent split-brain failures after idle hibernation or deploys.
3. **Supporting Evidence:** `render.yaml:11-23` already defines `plan: free`, `STORAGE_ENGINE: disk`, `./dataset_storage`, and `./chroma_db`; `DEPLOYMENT_ARCHITECTURE.md:53, 71, 186` confirms Render Free wipes both directories on crash, restart, redeploy, or 15-minute idle spin-down and excludes Persistent Disks. External PostgreSQL preserves `datasets`, `processing_jobs`, `ml_models`, and `dataset_storage_tombstones` independently.
4. **Tradeoffs:** Preserves **\$0/month** infrastructure spend and `512MB` single-container simplicity, at the explicit cost that **any container replacement, redeploy, or 15-minute idle hibernation permanently erases local Parquet and ChromaDB files** and requires the user to re-upload affected datasets.
5. **Lifecycle & Failure Behavior Across All 6 Events (`Render Free, $0/mo`):**
   - **(1) Process reload / graceful worker restart within the SAME live container (without filesystem wipe):** `./dataset_storage` and `./chroma_db` remain on container overlay disk; fenced sweeper reclaims interrupted `processing` jobs (`attempt_count < 4`) and resumes cleanly.
   - **(2) Container restart (OOM kill / VM bounce):** Render Free resets container overlay disk -> both `./dataset_storage` and `./chroma_db` are wiped -> boot reconciliation detects missing Parquet and transitions intact PG rows cleanly to `storage_state = 'EPHEMERAL_EXPIRED'`, marks open `processing_jobs` as `'failed'` (`"Source Parquet missing from ephemeral storage — re-upload required"`), executes **`0` wasted retries**, and surfaces explicit re-upload state in API + UI.
   - **(3) Redeployment:** Container replaced -> ephemeral disk wiped -> `EPHEMERAL_EXPIRED` + UI re-upload guidance (never false `"READY"`).
   - **(4) Free-tier 15m idle spin-down:** Container hibernates/resets -> ephemeral disk wiped -> `EPHEMERAL_EXPIRED` -> owner receives HTTP `410 Gone` + UI banner `"Session expired after Render Free inactivity — please re-upload your dataset"` (while non-owners continue receiving `404 Not Found`).
   - **(5) Complete storage loss / disk wipe:** Boot reconciler and pre-claim worker guard detect missing Parquet -> deterministically transition `datasets.storage_state = 'EPHEMERAL_EXPIRED'`.
   - **(6) Partial storage corruption (Chroma HNSW corrupt *while* `./dataset_storage/*.parquet` STILL exists inside the same live container):** Isolated preflight subprocess catches corruption without crashing the API -> quarantines corrupt `./chroma_db` -> marks affected in-container datasets `REBUILD_REQUIRED` and enqueues `vector_rebuild` using PG recipe `(embedding_model, embedding_dimension, chunker_config)` **solely when source Parquet is verified present on disk**, `dataset.user_id` is non-null, and no active `'ingestion'` or `'vector_rebuild'` job already exists; if Parquet is missing at boot or claim time, immediately falls back to `EPHEMERAL_EXPIRED` (`0` retries).
6. **Operational Implications:** Eliminates silent `"READY"` -> `404` split-brain after Render Free hibernation or redeploys without fabricating impossible cross-restart Parquet reconstruction; establishes transparent backend (`410 Gone` + `storage_state`) and frontend re-upload contracts.
7. **User Approval Requirement:** **COMPLETED (No Further Decision Pending).** User explicitly approved `D1 = Render Free ($0/month)`.

#### D2. Worker Topology (`[RECOMMENDED DECISION]` — No User Approval Required)
1. **Recommended Decision:** **Option 1 — Co-Located Modular Single-Process Cooperative Worker.** Run one OS process (`uvicorn app:app --workers 1`) hosting FastAPI HTTP endpoints + managed `IngestionWorkerService` asyncio loop + `ModelReconcilerWorker`, **except** execute cold-start Chroma corruption preflight inside a short-lived terminating subprocess so HNSW `SIGSEGV` cannot crash-loop the serving API process.
2. **Strongest Alternative Considered:** **Option 2** (Parent API + permanent Child Worker subprocess in the same container + local Chroma HTTP/IPC) or **Option 3** (Separate Render Worker Service + Qdrant/pgvector).
3. **Supporting Evidence:**
   - **Process isolation vs Cgroup memory isolation:** On Render Free, container RAM is a single **`512MB` cgroup ceiling**. Running two permanent Python interpreters (API + Worker + optional Chroma server) inside one `512MB` cgroup duplicates Python/NumPy/Pandas/PyArrow/Chroma base RSS (`~180MB x 2` before user data) without granting independent cgroup OOM protection! Worse, `DEPLOYMENT_ARCHITECTURE.md:54` proves two OS processes cannot share `PersistentClient("./chroma_db")` safely without SQLite locks & HNSW corruption.
   - Option 1 preserves single-owner `PersistentClient` (fixing missing `self._lock` in `vector_store.py:164, 216, 238`), preserves maximum `~300MB+` RAM headroom for datasets & scikit-learn inside `512MB`, and isolates queue logic cleanly in `services/queue/job_queue.py` + `workers/ingestion_worker.py` for clean Option 3 migration when scale justifies paid Standard/multi-service tiers.
4. **Tradeoffs:** Cooperative async worker shares event loop & heap with API requests. Therefore: (a) blocking synchronous `Retriever.retrieve()` (`api_helpers.py:1058`) MUST be made non-blocking (`httpx.AsyncClient` + thread-safe short offloaded Chroma queries); (b) worker OOM or uncatchable C-extension segfault during runtime kills the web container (and on Render Free resets ephemeral disk -> `EPHEMERAL_EXPIRED` cleanly on boot rather than retry-looping); (c) CPU-intensive scikit-learn fit (Step 2 future scope) runs without OS-level preemption until worker subprocess/external service split is funded.
5. **Failure & Shutdown Behavior (`Issue A` Resolved):** Because Uvicorn `Server.shutdown()` (`uvicorn/server.py:296-312`) drains HTTP/ASGI tasks **before** calling `self.lifespan.shutdown()`, `lifespan` startup on the main thread installs a **chained signal handler** (`signal.getsignal` -> `loop.call_soon_threadsafe(begin_graceful_drain)` -> delegate to Uvicorn's `handle_exit`). At **`T+0`** (signal receipt), the handler schedules `begin_graceful_drain` on the event loop and immediately sets Uvicorn's `self.should_exit = True`; at **`T+ε`** (event-loop callback execution), `begin_graceful_drain()` sets `app.state.shutting_down = True`, `worker.shutdown_event.set()`, and `reconciler.stop_event.set()`. Keep-alive `/health` probes executed between `T+ε` and Uvicorn `server.close()` receive HTTP `503` (best-effort, not a guaranteed `T+0` behavior). Worker cooperative yield runs in parallel with Uvicorn's `--timeout-graceful-shutdown 8` HTTP coroutine drain, followed by `lifespan` `finally:` running `asyncio.wait_for(shutdown_workers(), 8.0)` + `close_db()`. *(In non-signal ASGI `TestClient` lifespans, `lifespan` `finally:` triggers the same coordinator sequentially; `TestClient` alone cannot verify signal-handling or OS process exit.)* Pure Python/async Gemini HTTP calls cancel at coroutine boundaries, whereas `asyncio.wait_for()` does **not** terminate running AnyIO `WorkerThread`s (`get_dataset_profile` at `app.py:1039`) or native C/Rust calls; actual OS process exit time under blocked native threads remains unverified at the app layer and bounded by Render's `~30s` `SIGKILL` (`SD-17`).
6. **Operational Implications:** Zero new paid worker services (`Render Free` compatible), zero SQLite multi-process lock hazards, simplest debug/deploy path.
7. **User Approval Requirement:** **NO.** Pure engineering resolution dictated by `512MB` cgroup & SQLite single-writer physics.

#### D3. Job Ownership and Fencing (`[RECOMMENDED DECISION]` — No User Approval Required)
1. **Recommended Decision:** Atomic PostgreSQL `FOR UPDATE SKIP LOCKED` claims + monotonic **`claim_epoch BIGINT`** fencing tokens + **`120s` lease / `20s` heartbeat** driven strictly by **PostgreSQL `NOW()`** + **`ownership_lost` (`asyncio.Event`)** + conditional `WHERE claim_epoch = :e` SQL updates inside short ACID transactions.
2. **Strongest Alternative Considered:** Lease-only `SKIP LOCKED` queue without `claim_epoch` (vulnerable to late-waking Worker A split-brain commit) or adding Redis/ARQ (unnecessary external broker dependency).
3. **Supporting Evidence:** `ProcessingJob` (`core.py:217-270`) already exists in PG alongside `LockNamespace.DATASET (2001)` (`db/locks.py:60`). Without `claim_epoch`, `SKIP LOCKED` only serializes initial row selection and cannot reject a paused Worker A resuming after lease expiry.
4. **Exact Execution Rules (All 9 Required Elements):**
   - **PG Claim (`JobQueueService.claim_next_job`):** Single atomic SQL update/CTE selects the oldest eligible (strict FIFO, `ORDER BY created_at ASC, id ASC` — **Option 2:** no priority tier/column required per `ProcessingJob` schema) `status = 'pending' AND available_at <= NOW()` row `FOR UPDATE SKIP LOCKED`, updates `status = 'processing'`, `locked_by = :worker_id` (`hostname:pid:boot_uuid[:8]`), `locked_at = NOW()`, `lease_timeout_at = NOW() + INTERVAL '120 seconds'`, `worker_heartbeat_at = NOW()`, `attempt_count = attempt_count + 1`, `claim_epoch = claim_epoch + 1`, `staged_vector_version = 'v_' || replace(id::text, '-', '')_prefix || '_e' || (claim_epoch + 1)`.
   - **Lease Expiration:** Server clock `lease_timeout_at < NOW()` (`CHECK` constraint guarantees non-null `lease_timeout_at` whenever `status = 'processing'`).
   - **Heartbeat (`every 20s`):** Executes `UPDATE processing_jobs SET lease_timeout_at = NOW() + INTERVAL '120 seconds', worker_heartbeat_at = NOW() WHERE id = :id AND status = 'processing' AND locked_by = :worker_id AND claim_epoch = :epoch`. If `rowcount != 1` -> immediately sets `ownership_lost.set()`. If transient PG errors prevent renewal past `(last_confirmed_lease_expiry - 20s)` -> **worker proactively sets `ownership_lost.set()`** (self-fencing before deadline).
   - **Conditional DB Updates:** Final completion acquires `LockHelper.transaction_lock` Level 2 `LockNamespace.DATASET (2001)` -> locks `datasets` row `FOR UPDATE` -> executes conditional `UPDATE processing_jobs SET status = 'completed' WHERE id = :id AND status = 'processing' AND locked_by = :w AND claim_epoch = :e` -> commits `datasets.active_vector_version` ONLY if both dataset row exists and job `rowcount == 1`; otherwise `ROLLBACK`.
   - **Cooperative Cancellation & Stale Worker Behavior:** Worker checks `ownership_lost.is_set()` and `shutdown_event.is_set()` before chunking, before each Gemini batch, before each Chroma upsert batch, before Verification Contract, and before activation. Late stale Worker A aborts immediately and cleans **only** its own `staged_vector_version` chunks.
   - **External Side Effects & Non-Atomicity Boundary:** Fencing **cannot** claim "exactly-once execution", make PG ownership checks atomic with external ChromaDB/HTTP writes, or retroactively cancel an already-sent TCP request to Gemini or an already-entered `collection.upsert()` mid-flight between batch checks. Every external Chroma write uses `staged_vector_version` salted by `claim_epoch`, ensuring any straggler physical chunks write only into unqueryable staging namespaces until the Reconciler orphan scrubber purges unused staging and deleted-dataset versions.
5. **Tradeoffs:** Brief duplicate Gemini API token/quota spend possible if Worker A loses lease right before batch completion; `20s` heartbeat writes add minimal PG row churn.
6. **User Approval Requirement:** **NO.** Standard distributed fencing invariant.

#### D4. Ingestion State Machine and Recovery (`[RECOMMENDED DECISION]` — No User Approval Required)
1. **Recommended Decision:** Establish PostgreSQL as single source of truth across non-overlapping `ProcessingJob` and `Dataset` state machines, delete the phantom `CLAIMED` state, strip full Parquet rewrites from status updates, and run a **`SKIP LOCKED` lease sweeper** cleanly post-boot reconciliation and every **`30s`** inside the worker loop.
2. **Strongest Alternative Considered:** Retaining dual `.meta.json` Parquet rewrites as fallback source of truth; running unsynchronized startup-only sweeper.
3. **Exact State Machines & Transitions:**
   - **`ProcessingJob.status` (`pending | processing | completed | failed`):**
     - `pending -> processing`: Claimed via `SKIP LOCKED` (`available_at <= NOW()`, `attempt_count += 1`, `claim_epoch += 1`).
     - `processing -> completed`: Fenced activation commit passes verification (`rowcount == 1`).
     - `processing -> pending` (**Clean Shutdown Yield**): On `SIGTERM`, if interrupted cooperatively before PG commit and `shutdown_yield_count < 5`, release lock (`locked_by=NULL, lease_timeout_at=NULL, available_at=NOW()`), increment `shutdown_yield_count += 1`, refund `attempt_count` (`attempt_count - 1`) so planned deploys do not exhaust fault retries (capped at `5` yields to defeat poison-input deploy loops).
     - `processing -> pending` (**Fault / Expired Lease Reclaim**): When `attempt_count < max_attempts (4)` (`3` fault retries after initial Attempt 1): set `locked_by=NULL, lease_timeout_at=NULL, available_at = NOW() + make_interval(secs => 30 * power(2, GREATEST(attempt_count - 1, 0))::int)` -> wait `30s` after Attempt 1 -> `60s` after Attempt 2 -> `120s` after Attempt 3 for Attempt 4.
     - `processing -> failed`: Permanent validation/missing-storage error (`EPHEMERAL_EXPIRED`), OR `attempt_count >= 4` (4 total attempts exhausted), OR `shutdown_yield_count >= 5`.
   - **`Dataset.indexing_status` (`PENDING | PROCESSING | READY | FAILED`) & `Dataset.storage_state` (`AVAILABLE | EPHEMERAL_EXPIRED | REBUILD_REQUIRED`):**
     - Initial upload -> `PENDING` (`active_vector_version=NULL`). Worker claims -> `PROCESSING`. Verification passes -> `READY` (`active_vector_version = staged_ver`). Initial upload exhausts all 4 attempts -> `FAILED`.
     - **Re-index / Live Dataset Protection:** If `datasets.active_vector_version IS NOT NULL` (valid `'v1'` already live), `datasets.indexing_status` **stays `'READY'`** throughout re-ingestion! Active chat queries keep serving `'v1'` cleanly while job status is tracked on `ProcessingJob`; if re-index fails terminally, `'v1'` stays `READY` and searchable!
     - **Zero-Chunk Dataset (`len(chunks) == 0`):** Valid completion -> `Dataset.indexing_status='READY', active_vector_version=NULL` (deterministic SQL analytics remains available, RAG skipped gracefully).
     - **Single Active Job Guarantee:** `CREATE UNIQUE INDEX uq_active_job_per_dataset ON processing_jobs (dataset_id, job_type) WHERE status IN ('pending', 'processing');`.
     - **Zero Parquet Rewrite Elimination & `/jobs/{job_id}` Hardening:** `DatasetManager.update_indexing_status()` and `update_rag_metadata()` cease calling `get_dataset()` + `_engine.store()` when PG is configured; `.parquet` is written **once** at upload/registration (`dataset_manager.py:435`) and never rewritten on status changes. PG fallback in `app.py:853, 883, 920-930` is replaced with explicit PG `indexing_status` and `storage_state` reads (`"PENDING"` default when unset, `EPHEMERAL_EXPIRED` when missing on disk — never hardcoded `"READY"`!). Existing `GET /jobs/{job_id}` / `GET /api/jobs/{job_id}` (`app.py:1128-1166`) is hardened to require non-null `ProcessingJob.user_id` + join `Dataset.user_id == current_user.id` (`404` on unowned/foreign/null IDs), cast `"dataset_id": str(job.dataset_id)`, and return additive retry/dataset/storage fields (`attempt_count`, `max_attempts`, `available_at`, `shutdown_yield_count`, `dataset_indexing_status`, `storage_state`).
     - **Recovery Sweeper Concurrency Protection:** `sweep_stale_processing_jobs()` acquires `FOR UPDATE SKIP LOCKED` strictly for `status = 'processing' AND lease_timeout_at < NOW()`, preventing concurrent deploy replicas from double-incrementing `attempt_count` or touching healthy workers holding valid leases.
4. **User Approval Requirement:** **NO.** Pure correctness fix.

#### D5. Atomic Vector Replacement and ChromaDB Durability (`[RECOMMENDED DECISION]` — No User Approval Required)
1. **Recommended Decision:** Implement **Version-Salted Physical Vector IDs (`{vector_version}:{logical_chunk_id}`)** + **Multi-Check Staging Verification Contract** + **PG Linearized Pointer Activation (`LockNamespace.DATASET = 2001`)** + **Version-Keyed `_context_cache`** + **Process-Isolated Startup Preflight Probe** + **Reconciler Orphan Vector Scrubber**, backed by planned empirical `SIGKILL` HNSW validation tests before Step 9 exit.
2. **Strongest Alternative Considered:** Staging unversioned chunk IDs into the same collection (`broken`), creating per-version Chroma collections (`unbounded HNSW file sprawl`), or trusting in-process `count() + query([0.0]*768)` startup probes (`crash-loop + false negative hazard`).
3. **Key Invariants (Addressing All 11 Elements):**
   - **Logical vs Physical IDs:** Preserve `chunk.metadata["chunk_id"]` for `CitationBuilder` (`citation_builder.py:25`); pass `f"{staged_vector_version}:{chunk.chunk_id}"` as Chroma primary key `ids`. Zero overwrites of `"v1"` during `"v2"` writes or epoch retries!
   - **Verification Contract (Replacing `count == len(chunks)`):** Verify (a) finite `embedding_dim`-length vectors from every batch, (b) `0`-chunk explicit completion policy without raising false mismatch, (c) Chroma `get(where={dataset_id, user_id, vector_version}, include=["metadatas"])` returns `set(ids) == expected_physical_ids` AND `len == len(chunks)`, (d) 100% metadata match (`user_id`, `dataset_id`, `vector_version`, `embedding_model`, `embedding_dim`), (e) dataset still exists in PG & `ownership_lost` is false.
   - **Activation, Search, Cache, Rollback:** Single PG transaction (`LockNS 2001`) swaps `datasets.active_vector_version = staged_ver`. **No distributed 2PC claimed:** PG commit is the strict visibility linearization point. `Retriever` + `ChromaVectorStore.search()` lock `self._lock` and filter strictly `{"$and": [{"dataset_id": ds}, {"user_id": uid}, {"vector_version": active_ver}]}`. `_context_cache` keys on `f"{user_id}:{dataset_id}:{active_vector_version or 'none'}"`. Rollback before PG commit leaves `"v1"` untouched; crash after PG commit serves `"v2"` cleanly while orphan scrubber cleans `"v1"`.
   - **Epoch-Isolated Straggler Writes & Orphan Scrubber:** Stale or post-delete straggler Worker A writes affect only its isolated staging epoch namespace (`v_..._e1:`), are prevented from PG pointer activation by `claim_epoch` and `Dataset` existence checks (`G3–G5`), and are cleaned asynchronously (alongside post-deletion zombie vectors from deletion-vs-ingestion races, transient physical purge failures, repeated idempotent retry passes, deleted PG datasets, and unlinked/orphaned staging versions past the `>= 5m` safety grace period) by `ModelReconcilerWorker`'s periodic Chroma metadata audit (`versions present in Chroma` vs PG `datasets.active_vector_version` and active `processing_jobs.staged_vector_version`).
   - **SQLite WAL vs HNSW Binary Crash Recovery & Fault-Injection Gate:** Explicitly treated as **`[UNVERIFIED RISK]`** because SQLite WAL and `index_metadata.pickle` (`pickle.load` at `local_persistent_hnsw.py:74`) / `.bin` HNSW segments have no atomic commit. Startup preflight runs inside an **isolated child verification subprocess** first: if child exits non-zero/`SIGSEGV`, parent API stays alive (healthchecks & deterministic SQL analytics stay up!), quarantines corrupted store safely, and marks datasets `EPHEMERAL_EXPIRED` when Parquet is missing (standard Render Free restart/wipe outcome -> `0` retries, prompt re-upload) OR `REBUILD_REQUIRED` strictly if source Parquet happens to survive inside that live container (`vector_rebuild` from PG indexing recipe `(embedding_model, embedding_dimension, chunker_config)`). Before Step 9 sign-off, run the **50-iteration (`10 × 5`) `SIGKILL` mid-upsert/compaction fault-injection harness** (`test_chroma_crash.py`).
4. **User Approval Requirement:** **NO.** Pure data safety architecture.

#### D6. Legacy API Routes (`[RECOMMENDED DECISION]` — No User Approval Required)
1. **Recommended Decision:** Keep `api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py` isolated out of production (`root vercel.json` remains forbidden per `test_deployment_architecture.py:130`, `render.yaml` deploys `backend/app.py`), **add a fail-closed guard** inside `api/` returning HTTP `410 Gone` / `503` whenever `APP_ENV=production` or `DATABASE_URL` is configured, preserve non-DB unit/serverless test compatibility (`test_deployment_architecture.py`, `test_serverless_lifecycle.py`), and keep `backend/app.py` `/upload` **strictly additive** (`"job_id"`, `"indexing_status"` added alongside existing keys).
2. **Strongest Alternative Considered:** Deleting `api/` completely (breaks two existing regression test files) or rewiring legacy `api/` to authenticate & persist to PG with hardcoded UUID (violates multi-tenant security and serves no production caller).
3. **Supporting Evidence:** Verified via `api/upload.py:49-62`, `api/chat.py:71-98`, `api/filter.py:27-36` (hardcoded `11111111-...` UUID, zero PG usage, `BackgroundTasks` scheduling) alongside `frontend/vercel.json:35-40` (rewriting `/api/*` directly to Render) and `test_serverless_lifecycle.py:23-167`.
4. **Tradeoffs:** Preserves zero regressions in existing tests while eliminating production PG bypass risk; trivial cleanup footprint.
5. **User Approval Requirement:** **NO.** Pure compatibility safeguard.

---

## 4. Target Architecture, Component Responsibilities & Diagrams (Deliverable C)

### 4.1 Component Responsibilities (`[RECOMMENDED DECISION]`)

| Component / Module | Exact Ownership & Concurrency Boundary | Explicit Prohibition |
|---|---|---|
| **FastAPI API (`backend/app.py`, `api_helpers.py`)** | HTTP auth, upload Parquet atomic write (`register_dataset`), single-TX PG `Dataset` + `JobQueueService.enqueue_job(..., user_id=current_user.id)` creation, additive `job_id` return, hardened/extended owner-scoped `GET /jobs/{job_id}`, async RAG chat (`httpx.AsyncClient` + offloaded locked Chroma search), owner `410` `EPHEMERAL_EXPIRED` vs non-owner `404` isolation, main-thread chained signal hook (`E1` schedule -> `E2` drain callback) + `/health` `503` best-effort pre-close drain gate. | Never runs `ingestion_pipeline` inside Starlette `BackgroundTasks`; never calls synchronous `httpx.Client` on asyncio loop; never returns false `"READY"` on missing status; never relies solely on `lifespan` `finally:` for signal-triggered worker wakeup. |
| **PostgreSQL (`datasets`, `processing_jobs`, `dataset_storage_tombstones`)** | Single source of truth for dataset ownership (`user_id` remains `nullable=True` in `0005` schema DDL for legacy Phase 01 expand-safety, while `JobQueueService.enqueue_job`, `vector_rebuild`, and `/upload` fail closed on `user_id=None` for all new rows), `indexing_status`, `active_vector_version`, `storage_state`, immutable indexing config (`embedding_model`, `embedding_dimension`, `chunker_config`), queue state, leases, `claim_epoch`, `max_attempts = 4`, advisory locks (`LockHelper`). | Never held open across outbound Gemini HTTP calls, Pandas/Parquet processing, or Chroma I/O. |
| **Job Queue Service (`services/queue/job_queue.py`)** | Centralized fail-closed `enqueue_job()` (rejecting `user_id=None`), atomic `FOR UPDATE SKIP LOCKED` claim (`pending -> processing`), fenced heartbeat renewal (`WHERE ... AND claim_epoch = :e`), backoff requeue (`attempt_count < 4`, `30s/60s/120s`), clean shutdown yield, fenced `SKIP LOCKED` lease sweeper (`30s` + boot). | Never commits using Python host `datetime.now()` for lease math; always uses PG `NOW()`. |
| **Ingestion Worker (`workers/ingestion_worker.py` + `ingestion_pipeline.py`)** | Managed coroutine consumer started in `lifespan`, runs heartbeat subtask + ingestion pipeline, enforces all 5 deletion/ownership fencing gates (`G1` pre-batch, `G2` pre-vector write, `G3` pre-activation, `G4` pre-dataset update, `G5` pre-job completion), executes multi-check Verification Contract, performs single-TX fenced activation under `LockNS 2001`. | Never mutates `.parquet` files after initial upload; never deletes live `"v1"` vectors before `"v2"` PG activation commits; never resurrects a deleted `Dataset` row. |
| **Chroma Vector Store (`services/data/vector_store.py`, `chunker.py`, `vector_preflight.py`)** | Exclusive single-process `PersistentClient` with thread-safe `self._lock` covering `add_chunks`, `search`, `count_vectors`, `delete_dataset`; version-salted physical IDs `{version}:{logical_id}`; child-subprocess cold preflight integrity check. | Never executes `delete_collection()` on shared error across tenants; never serves vectors without `(dataset_id, user_id, vector_version)` metadata `$and` filter. |
| **Storage & Model Reconciler (`dataset_manager.py`, `reconciler.py`)** | Boot PG-vs-Parquet-vs-Chroma reconciliation (`EPHEMERAL_EXPIRED` when ephemeral Parquet is gone -> `0` retries; `REBUILD_REQUIRED` only if Parquet survives on live container disk), idempotent tombstone cleanup (`models`, Parquet, vectors, cache) with short DB transactions only, periodic unlinked Chroma version & zombie-vector orphan scrubbing. | Never holds PG transaction open during `asyncio.to_thread()` cleanup I/O; never claims cross-restart rebuilds under approved Render Free ephemeral storage. |
| **Legacy Serverless Compatibility (`api/`)** | Retained strictly for non-PG unit/serverless test harnesses (`APP_ENV != production` and `DATABASE_URL` absent); fails closed (`410`/`503`) otherwise. | Never active in production or connected to live tenant data. |

### 4.2 Deliverable C: Five Core Architecture Diagrams

#### Diagram 1: Target Component Architecture
```mermaid
flowchart TD
    UI["Vercel React SPA (Polls /jobs/{id}, Renders EPHEMERAL_EXPIRED Re-Upload UI)"] -->|"HTTPS /api/* (frontend/vercel.json)"| API["FastAPI App (backend/app.py, uvicorn --workers 1)"]

    subgraph RenderContainer ["Render Free Container (plan: free, $0/mo, Ephemeral ./dataset_storage & ./chroma_db)"]
        API -->|"Upload: Write immutable Parquet temp->replace"| DM["DatasetManager (Parquet once, Zero status rewrites)"]
        API -->|"Chat: Async HTTPX Gemini + Offloaded Search"| Ret["Retriever (Lock-protected VectorStore + Versioned _context_cache)"]
        API -->|"Startup Chained Signal Hook + Lifespan Drain"| Drain["Signal Receipt (T+0) -> Drain Callback (T+ε) + Lifespan Wait (8s cap)"]

        subgraph WorkerRuntime ["Lifespan-Managed Workers (Single Process, Isolated Lifecycle)"]
            IQ["IngestionWorkerService + JobQueueService"]
            HB["Fenced Heartbeat Coroutine (20s -> ownership_lost Event)"]
            Sweep["Fenced Lease Sweeper (Boot + 30s, SKIP LOCKED)"]
            Rec["ModelReconcilerWorker (Short-TX Tombstones + Orphan Vector Scrubber)"]
        end

        BootProbe["Short-Lived Child Subprocess: Chroma Preflight Probe"] -.->|"Verified Safe BEFORE Serving"| Chroma[("ChromaVectorStore (Single PersistentClient, {ver}:{chunk_id})")]
        IQ -->|"Stage -> Verify Contract -> Best-Effort Purge Old"| Chroma
        Ret -->|"Filter: user_id + dataset_id + active_vector_version"| Chroma
        Rec -->|"Orphan Scrub & Tombstone Cleanup"| Chroma
    end

    API -->|"Upload TX, GET /jobs/{id} (Dataset Join), Owner 410 Check"| PG[("External PostgreSQL (Authoritative Source of Truth)")]
    IQ -->|"SKIP LOCKED Claim / Fenced Commit (LockNS 2001) / Shared Pool 6+6 (12) + NullPool"| PG
    Legacy["Legacy api/*.py"] -.->|"Blocked 410/503 if APP_ENV=production or DB_CONFIGURED"| PG
```

#### Diagram 2: ProcessingJob & Dataset State Machines
```mermaid
stateDiagram-v2
    [*] --> Job_pending: Upload commits Dataset(PENDING) + JobQueueService.enqueue_job(pending, user_id enforced non-null)
    Job_pending --> Job_processing: SKIP LOCKED Claim (available_at<=NOW, epoch+1, attempt+1)
    Job_processing --> Job_completed: Verification Contract PASS + Fenced PG Commit (LockNS 2001)
    Job_processing --> Job_pending: SIGTERM Cooperative Yield (yield_count<5, attempt refunded)
    Job_processing --> Job_pending: Transient Fault or Swept Lease (attempt<4, available_at=NOW + 30s/60s/120s)
    Job_processing --> Job_failed: attempt>=4 OR yield_count>=5 OR EPHEMERAL_EXPIRED/Invalid Input
    Job_completed --> [*]
    Job_failed --> [*]

    note right of Job_completed
      Dataset State Coupling (Render Free $0/mo):
      - Initial upload: PENDING -> PROCESSING -> READY (or FAILED after 4th attempt)
      - Re-index when active_vector_version exists: stays READY (v1 live!)
      - 0-chunk valid dataset: READY with active_vector_version=NULL
      - Ephemeral disk wiped / missing Parquet: storage_state=EPHEMERAL_EXPIRED (0 retries, HTTP 410 + UI re-upload)
    end note
```

#### Diagram 3: Worker Claiming, Lease Renewal & Epoch Fencing
```mermaid
sequenceDiagram
    autonumber
    participant PG as PostgreSQL (processing_jobs & datasets)
    participant W1 as Worker A (epoch=1)
    participant S as Sweeper / Worker B (epoch=2)
    participant CH as ChromaDB (datalens_rag_v2)

    W1->>PG: SELECT ... WHERE status='pending' AND available_at<=NOW() FOR UPDATE SKIP LOCKED
    PG-->>W1: Granted job J (claim_epoch=1, staged='v_J_e1')
    Note over W1: Heartbeat pauses / stalls > 120s lease_timeout_at
    S->>PG: UPDATE processing_jobs SET lease_timeout_at=NULL, claim_epoch=2, status='pending' WHERE lease_timeout_at < NOW() FOR UPDATE SKIP LOCKED
    S->>PG: Worker B claims J (claim_epoch=2, staged='v_J_e2')
    W1->>CH: Writes partial/complete 'v_J_e1:{logical_id}' (NEVER collides with 'v_J_e2:')
    W1->>PG: Heartbeat / Final Commit WHERE id=J AND locked_by='W1' AND claim_epoch=1
    PG-->>W1: rowcount = 0 (FENCED!)
    W1->>W1: ownership_lost.set() -> ROLLBACK -> Delete ONLY 'v_J_e1' -> Abort
    S->>CH: Stages 'v_J_e2:{logical_id}' + Passes Verification Contract
    S->>PG: LockNS(2001) + UPDATE datasets.active_vector_version='v_J_e2', job='completed' WHERE claim_epoch=2
    PG-->>S: rowcount = 1 (COMMITTED!)
```


#### Diagram 4: Vector Staging, Verification Contract & PG Pointer Activation
```mermaid
sequenceDiagram
    autonumber
    participant W as Ingestion Worker (epoch=2, staged='v_J_e2')
    participant GM as GeminiEmbeddingService (httpx.AsyncClient 15s)
    participant CH as ChromaVectorStore (self._lock)
    participant PG as PostgreSQL (LockNS 2001)
    participant RC as ModelReconcilerWorker (Orphan Scrubber)

    Note over PG,CH: Prior version 'v1' remains READY & live in both PG & Chroma
    W->>W: Chunk with logical chunk_id preserved; physical key = 'v_J_e2:' + chunk_id
    loop Per batch (interruptible between batches via shutdown_event / ownership_lost)
        W->>GM: Async embed batch (timeout=15s)
        GM-->>W: Finite embeddings (dim validated)
        W->>CH: Acquire self._lock -> upsert(ids=['v_J_e2:...'], metadatas=[..., vector_version='v_J_e2'])
    end
    Note over W,CH: Multi-Check Verification Contract BEFORE PG mutation
    W->>CH: Acquire self._lock -> get(where={dataset_id, user_id, vector_version='v_J_e2'}, include=['metadatas'])
    CH-->>W: Verify exact ID set equality + 100% owner/model/dim metadata (or 0-chunk PASS)
    W->>PG: BEGIN -> Acquire LockNS(2001, dataset_id) -> SELECT dataset FOR UPDATE
    W->>PG: UPDATE processing_jobs SET status='completed' WHERE id=J AND claim_epoch=2
    alt Dataset missing OR rowcount == 0
        W->>PG: ROLLBACK ('v1' untouched if Dataset alive)
        W->>CH: Best-effort delete(where={dataset_id, vector_version='v_J_e2'})
    else rowcount == 1
        W->>PG: UPDATE datasets SET active_vector_version='v_J_e2', indexing_status='READY' -> COMMIT
        W->>CH: Best-effort delete old versions (!='v_J_e2')
        RC-->>CH: Async fallback scrubs any remaining unlinked vector_version orphans
    end
```

#### Diagram 5: Coordinated Shutdown, Isolated Preflight & Storage Recovery
```mermaid
flowchart TD
    Boot["Container / Uvicorn Boot"] --> Probe["Run Isolated Child Subprocess: Chroma Preflight Probe"]
    Probe -->|"Exit 0 (SQLite + HNSW readable)"| ReconcilePG["Reconcile PG datasets vs Ephemeral Disk Parquet vs Chroma active_vector_version"]
    Probe -->|"SIGSEGV / Non-Zero (Corrupt HNSW or Pickle)"| Quarantine["Quarantine corrupt chroma_db + Keep FastAPI API Alive"]
    Quarantine --> ReconcilePG

    ReconcilePG --> CheckParquet{"Parquet exists on live disk?"}
    CheckParquet -->|"No (Render Free Wipe / Idle Sleep / Redeploy)"| MarkExpired["PG: storage_state='EPHEMERAL_EXPIRED', fail open jobs (0 retries), HTTP 410 + UI Re-Upload"]
    CheckParquet -->|"Yes + Chroma Healthy (In-Container Reload)"| SweeperBoot["Run Fenced SKIP LOCKED Lease Sweeper -> Reclaim stale processing jobs"]
    CheckParquet -->|"Yes (Live Disk) + Chroma Missing/Quarantined"| EnqueueRebuild["PG: storage_state='REBUILD_REQUIRED' -> Enqueue vector_rebuild from PG recipe"]

    SweeperBoot --> Serving["Serve HTTP + Cooperative Worker Loop (20s Heartbeat, 30s Sweeper)"]
    EnqueueRebuild --> Serving
    MarkExpired --> Serving

    Serving -->|"SIGTERM / SIGINT Received (E1: T+0)"| SignalHook["Chained Signal Handler (Main Thread): call_soon_threadsafe(begin_graceful_drain)"]
    SignalHook -->|"Track A: Uvicorn handle_exit (should_exit=True)"| HTTPDrain["Concurrent HTTP Drain: server.close() + _wait_tasks_to_complete(timeout=8s) -> E5"]
    SignalHook -->|"Track B: Event Loop (E2: T+ε) -> shutdown_event + /health 503"| WorkerDrain["Concurrent Worker Drain: Stop Claiming (E3) & Yield Active Work (E4)"]
    HTTPDrain -->|"Strict Uvicorn Post-Drain Gate (server.py:311)"| LifespanWait["E6: Lifespan finally -> wait_for(worker_stop, 8.0s) -> E7: close_db()"]
    WorkerDrain -.->|"Overlaps concurrently; E5 may finish before or after E4"| LifespanWait
    LifespanWait --> ExitCheck{"Non-daemon AnyIO / Executor threads finished?"}
    ExitCheck -->|"Yes"| CleanExit["E8: OS Process Exits (Independently Measured in Real Uvicorn Subprocess)"]
    ExitCheck -->|"Blocked Native/Thread > 30s"| HostKill["Platform Supervisor SIGKILL (~30s maxShutdownDelaySeconds)"]
```

---

## 5. Worker and Process Lifecycle & Shutdown Coordination

### 5.1 Chained Signal Shutdown Coordinator (`E1` Schedule -> Concurrent Drain -> Bounded Lifespan `[RECOMMENDED DECISION]`)

**Verified Uvicorn Constraint (`uvicorn/server.py:281-312, 331-356`, `uvicorn/lifespan/on.py:64-76`):**  
Uvicorn `0.54.0`'s `Server.serve()` runs `with self.capture_signals():` (installing `signal.signal(sig, self.handle_exit)` on the main thread) *before* calling `startup()` (`lifespan.startup()`). When `SIGTERM`/`SIGINT` arrives, `handle_exit()` only sets `self.should_exit = True`; it does **not** notify FastAPI. When `main_loop()` exits, `Server.shutdown()` (`server.py:281-312`):
1. Closes listening sockets (`for server in self.servers: server.close()`, `285-286`) and initiates connection shutdown (`291-292`);
2. Awaits `asyncio.wait_for(self._wait_tasks_to_complete(), timeout=self.config.timeout_graceful_shutdown)` (`296-308`); and
3. **Only after `_wait_tasks_to_complete()` finishes**, calls `await self.lifespan.shutdown()` (`311`), which awaits `shutdown_event.wait()` with **no built-in timeout** (`on.py:70`).

Consequently, setting `shutdown_event` *only* inside FastAPI's `lifespan` `finally:` block cannot wake workers when the signal arrives — it executes only after HTTP draining finishes (`server.py:311`).

To initiate worker draining concurrently with Uvicorn's HTTP drain **without breaking CLI `uvicorn app:app --workers 1`** (`test_deployment_architecture.py:151-152`), this baseline enforces a **two-track concurrent coordinator**:

1. **Main-Thread Chained Signal Hook (`E1` at `T+0` -> Concurrent Track A & Track B):**
   - When `threading.current_thread() is threading.main_thread()`, capture Uvicorn's previously installed signal handlers (`prev = signal.getsignal(sig)` for `SIGINT`/`SIGTERM`, plus `SIGBREAK` if present on Windows) after `capture_signals()` has registered `Server.handle_exit`.
   - At **`E1` (`T+0`, signal receipt)**, the thin chained handler: (a) idempotently calls `loop.call_soon_threadsafe(begin_graceful_drain)` (which schedules callback execution on the asyncio loop — it guarantees **callback scheduling**, not instantaneous execution at `T+0`), and (b) immediately invokes `prev(signum, frame)` so Uvicorn's `handle_exit` sets `self.should_exit = True`.
   - From `E1`, **two concurrent tracks** advance on the event loop without a forced global `1..8` linear order:
     - **Track A (Uvicorn `Server.shutdown()`, `server.py:281-308`):** `main_loop()` exits -> closes listening sockets (`server.close()`) -> drains open HTTP connections/ASGI tasks under `--timeout-graceful-shutdown 8` -> reaches **`E5` (`http_drain_completed_at`)**. When few or zero slow HTTP requests are open, **`E5` can complete BEFORE `E4` (or race closely with `E2`/`E3`)**!
     - **Track B (App Drain Coordinator):** Event loop executes `begin_graceful_drain()` (**`E2`, `T+ε`**) -> flips `app.state.shutting_down = True` (best-effort `/health 503` on keep-alive connections before `server.close()`), `worker.shutdown_event.set()`, and `reconciler.stop_event.set()` -> worker loop stops claiming new jobs (**`E3`**) -> active ingestion/reconciliation work cooperatively yields or finishes its current coroutine step (**`E4`**). Track B executes concurrently with Track A HTTP draining (`E4` may finish **before** `E5` if HTTP streams linger, or **after** `E5` inside `lifespan` wait).
2. **HTTP Request Drain Budget (`--timeout-graceful-shutdown 8`):** Configured explicitly on `uvicorn` in `render.yaml`. Cancels lingering ASGI HTTP request coroutines after `8s`; does **not** terminate running native or AnyIO threads and does **not** prove OS process exit within `8s`.
3. **Strict Post-Drain Lifespan Cleanup & Non-Signal Fallback (`E6` -> `E7` -> `E8`):** **Only after `E5` (`_wait_tasks_to_complete()`) finishes**, Uvicorn reaches `await self.lifespan.shutdown()` (`311`), where `lifespan` `finally:` (**`E6`**) idempotently invokes `begin_graceful_drain()` (covering `TestClient`/ASGI harness teardowns where no OS signal fired; `TestClient` alone cannot verify OS signal handling or process exit), awaits `asyncio.wait_for(shutdown_workers_and_reconciler(), timeout=8.0)` (**cancelling coroutines only — never killing native threads**), restores `prev` signal handlers cleanly, and disposes database resources via `await close_db()` (**`E7`**). Only after `Server.serve()` exits and CPython `_python_exit()` / `threading._shutdown()` finishes joining any remaining non-daemon threads does the **OS process actually exit (`E8`)**.

### 5.2 Observable Eight-Event Shutdown Timeline & Partial-Order Matrix (`Correction D`)

> **Critical Ordering Rule (No Guaranteed Linear `1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7 -> 8` Sequence):** Because Uvicorn's `Server.shutdown()` socket close + HTTP drain (`Track A`) and the application's `begin_graceful_drain()` + worker cooperative yield (`Track B`) run **concurrently** on the event loop after `SIGTERM`, the 8 shutdown events obey **partial-order invariants with legitimate overlap**, NOT a strict linear `1..8` total order. Both `E7` (`close_db()`) and `E8` (OS process exit) MUST be measured independently.

| Event ID & Measurement Field | Mechanism / Source | Partial-Order Constraint & Allowed Concurrent Overlap | Verified Constraints & Limitations |
|---|---|---|---|
| **`E1`: Signal Received (`signal_received_at`, `T+0`)** | Main-thread chained handler (`SIGINT`/`SIGTERM`/`SIGBREAK`) | **Causality root:** `E1 <= E2` and `E1 <= Track A start`. | Calls `loop.call_soon_threadsafe(begin_graceful_drain)` and delegates to Uvicorn `prev(signum, frame)`. |
| **`E2`: Drain Callback Executed (`drain_callback_executed_at`, `T+ε`)** | Asyncio loop runs `begin_graceful_drain()` | **Track B start:** `E1 <= E2 <= E3`. May race concurrently with `server.close()` (`Track A`). | Sets `app.state.shutting_down = True` (best-effort pre-close `/health 503`), `worker.shutdown_event`, `reconciler.stop_event`. |
| **`E3`: Worker Stops Claiming (`worker_stopped_claiming_at`)** | `IngestionWorkerService` loop observes `shutdown_event.is_set()` | `E2 <= E3 <= E4`. Overlaps concurrently with `Track A` HTTP draining. | Stops `SKIP LOCKED` claims cleanly on next loop tick. |
| **`E4`: Active Work Yields / Completes (`active_work_done_at`)** | `shutdown_event` + `httpx.AsyncClient(timeout=15.0)` | **`E3 <= E4` AND `E4 <= E6_end` (coroutine bound); MAY occur BEFORE or AFTER `E5`.** | Interrupts cleanly between Gemini/Chroma batches and yields lease (`shutdown_yield_count < 5`). `asyncio.wait_for()` / task cancellation **does not** terminate running native or AnyIO threads (`SD-12`, `SD-17`). |
| **`E5`: HTTP Request Drain Completes (`http_drain_completed_at`)** | Uvicorn `server.close()` + `_wait_tasks_to_complete()` (`server.py:285-308`) | **`E1 <= E5 <= E6_start`; concurrent with `(E2, E3, E4)` (`E5 < E4` when HTTP idle; `E4 < E5` when slow HTTP streams linger).** | Cancels open HTTP ASGI tasks after `--timeout-graceful-shutdown 8`. Does **not** prove worker completion or OS process exit within `8s`. |
| **`E6`: Lifespan Cleanup Executes (`lifespan_started_at .. lifespan_ended_at`)** | `lifespan` `finally:` (`asyncio.wait_for(shutdown_workers(), 8.0)` + restore signals) | **Strictly after `E5`:** `E5 <= E6_start` (`server.py:311`). | Protects `LifespanOn.shutdown()` (`on.py:70` has no timeout). Cancelling the awaited coroutine after `8.0s` does **not** stop underlying thread work. |
| **`E7`: Database Resources Disposed (`db_disposed_at`)** | `await close_db()` (`engine.dispose()`) inside `E6` | **Within `E6`:** `E6_start <= E7 <= E6_end`; measured independently from `E8`. | Closes idle pooled connections cleanly after worker/lifespan wait; checked-out active connections drain briefly. |
| **`E8`: OS Process Exits (`os_process_exited_at`)** | `Py_FinalizeEx()` -> `_python_exit()` vs Render `~30s` `SIGKILL` | **Strictly after `E6_end`:** `E6_end <= E8`; **measured independently** via parent monitor waiting on child PID. | CPython `threading._shutdown()` joins non-daemon `anyio` `WorkerThread`s (`app.py:1039`) / `ThreadPoolExecutor` (`reconciler.py`) unconditionally, and native C/Rust (`pyarrow`, `numpy`, `hnswlib`) ignores Python cancellation. **No hard process-exit time guarantee is claimed at the app layer**; real-process Uvicorn subprocess measurement is mandatory (`SD-03`, `SD-11`, `SD-17`). |

### 5.3 Eliminating Event-Loop Blockers & Heavy I/O Amplification

- **Async Embedding & Offloaded Vector Search:** `GeminiEmbeddingService` adds an async client (`httpx.AsyncClient(timeout=15.0)` alongside bounded sync wrapper if needed by existing callers/tests) and `Retriever.retrieve()` gains an async entrypoint (`retrieve_async()`) called by `generate_chat_response_async()` (`api_helpers.py:1058`), executing Chroma queries cleanly off the event loop under `ChromaVectorStore._lock` rather than freezing Uvicorn HTTP workers and heartbeat coroutines for up to `30s`.
- **Single-Write Immutable Parquet:** Remove `get_dataset()` + `_engine.store()` rewrites from `DatasetManager.update_indexing_status()` and `update_rag_metadata()` (`dataset_manager.py:1099-1123`) when PG is active. `.parquet` is written strictly once during dataset upload/registration (`dataset_manager.py:435`), preventing `2x` Arrow/Pandas RAM spikes during status updates (`Scenario 9` mitigation).
- **Short Reconciler Transactions (`reconciler.py:1145-1243`):** Split tombstone processing so PG row claim + state updates execute in **brief millisecond transactions** while `asyncio.to_thread()` filesystem/Chroma cleanup runs **with zero PG transaction held open**, ending idle-in-transaction lock contention during shutdown or slow disk operations.

### 5.4 Unified PostgreSQL Connection Pool Configuration & Connection Budget

| Consumer / Mechanism | Baseline (`db/config.py:82-83`) | Target Configuration (`[RECOMMENDED DECISION]`) | Connection Budget Accounting (`Pending Gate 0 Verification`) |
|---|---|---|---|
| **Shared Application `AsyncEngine`** (`API`, `JobQueueService`, `IngestionWorkerService`, `ModelReconcilerWorker`) | `pool_size=5, max_overflow=10` (`15`) | **`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` (`pool_timeout=5`)** | Up to **`12`** pooled connections per container across HTTP handlers, worker claims, `20s` heartbeats, `30s` sweeper, and short reconciler TXs (`db/config.py:74,84` parses `int(os.getenv("DB_POOL_TIMEOUT", ...))`). |
| **`LockHelper` Advisory Locks** (`db/locks.py`) | Transient `NullPool` connections | **Transient `NullPool` connections** *(outside main pool)* | Unpooled short-lived connections held only for millisecond `LockNS 2001` activation/deletion/reconciliation TXs (`~1–2` concurrent typical, additive to the `12` pooled cap). |
| **Rolling Deploy Overlap** | 2 containers during deploy swap | **`2 x (12 pooled + transient NullPool)`** | Up to **`24`** pooled connections + transient `NullPool` connections during brief old/new container handoff. |
| **Additional External / CLI Clients** | Migrations, probes, dashboards | **Accounted outside container pool** | Must budget Alembic CLI runs, developer/admin sessions, and Render DB monitoring/external clients alongside container pools. |
| **Healthcheck Guard** (`app.py:1172`) | `timeout=2.0s` | **`timeout=2.0s` + draining `503`** | Uses shared pool under `2.0s` timeout; returns `503` best-effort once `T+ε` drain callback executes. |

> **Gate 0 Connection-Budget Requirement (`[UNVERIFIED RISK]`):** Until the actual deployed PostgreSQL server `max_connections` limit, any intermediate PgBouncer/pooler ceiling, and all concurrent non-app PostgreSQL clients are verified in **Gate 0**, this baseline does **not** assert that the total connection budget is safely within PostgreSQL's `max_connections`. Keep `DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` (`pool_timeout=5`) as the single proposed configuration, and verify deployed quota headroom before Step 1 migration.

---

## 6. Job Ownership, Fencing & Recovery Mechanics (`D3`)

### 6.1 Authoritative Schema Extensions (`alembic/versions/0005_ingestion_queue_and_vector_state.py`)

Target DDL alterations on existing PostgreSQL models (`backend/db/models/core.py`):

1. **On `datasets` table:**
   - `active_vector_version VARCHAR(64) NULL` — strict authoritative visibility pointer; `NULL` when unindexed or valid `0`-chunk dataset.
   - `storage_state VARCHAR(32) NOT NULL DEFAULT 'AVAILABLE'` — `CHECK (storage_state IN ('AVAILABLE', 'EPHEMERAL_EXPIRED', 'REBUILD_REQUIRED'))`.
   - `embedding_model VARCHAR(128) NULL` — persisted recipe required for deterministic Parquet-backed rebuilds.
   - `embedding_dimension INTEGER NULL` — validated output dimensionality persisted alongside dataset.
   - `chunker_config JSONB NULL` — versioned chunking parameters (`chunker_version`, `min_tokens`, `max_tokens`).
   - Existing `indexing_status` constrained cleanly via `CHECK (indexing_status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED'))`.
2. **On `processing_jobs` table:**
   - Existing `status` constrained cleanly via `CHECK (status IN ('pending', 'processing', 'completed', 'failed'))`.
   - Existing `user_id` (`0002_user_isolation.py:24`, `core.py:237`) and `datasets.user_id` (`core.py:51`) remain **`nullable=True` in schema DDL** during Migration `0005` so pre-existing legacy rows never cause destructive backfill or `ALTER TABLE` failures and `NULL`-owner negative tests remain valid; non-null `user_id` is strictly enforced in application code across all **newly created** queue rows (`JobQueueService.enqueue_job()` in Roadmap Step 2, `vector_rebuild` in Roadmap Step 6, and `/upload` in Roadmap Step 7). *(Codebase audit across all 133 `.py` files confirmed `/upload` at `app.py:361-367` is the sole existing `ProcessingJob` creation site today and already supplies `current_user.id`.)*
   - `locked_by VARCHAR(128) NULL` — worker instance identity (`f"{hostname}:{pid}:{boot_uuid[:8]}"`).
   - `locked_at TIMESTAMPTZ NULL`
   - `lease_timeout_at TIMESTAMPTZ NULL`
   - `worker_heartbeat_at TIMESTAMPTZ NULL`
   - `completed_at TIMESTAMPTZ NULL`
   - `claim_epoch BIGINT NOT NULL DEFAULT 0` — monotonic fencing counter (`CHECK (claim_epoch >= 0)`).
   - `attempt_count INTEGER NOT NULL DEFAULT 0` — total execution attempts consumed (`1..4`).
   - `max_attempts INTEGER NOT NULL DEFAULT 4` — (`CHECK (max_attempts >= 1)`) total attempts allowed before terminal failure (1 initial + 3 retries).
   - `shutdown_yield_count INTEGER NOT NULL DEFAULT 0` — bounded cooperative deploy yields (`max_yields = 5`).
   - `available_at TIMESTAMPTZ NOT NULL DEFAULT NOW()` — exponential backoff gate (`30s` after Attempt 1 -> `60s` after Attempt 2 -> `120s` after Attempt 3; fail on Attempt 4).
   - `staged_vector_version VARCHAR(64) NULL` — epoch-bound Staging namespace (`v_{job_id.hex[:8]}_e{claim_epoch}`).
   - **Lease Invariant `CHECK` Constraint:** `CHECK ((status != 'processing') OR (locked_by IS NOT NULL AND lease_timeout_at IS NOT NULL))`.
   - **Single Active Job Partial Unique Index:**
     ```sql
     CREATE UNIQUE INDEX uq_active_job_per_dataset
         ON processing_jobs (dataset_id, job_type)
         WHERE status IN ('pending', 'processing');
     ```
   - **Pre-Migration Duplicate Active-Job Audit, Historical Preservation & Transaction/Rollback Semantics (`Alembic 0005`, `Correction B`):**
     - **Why Required:** Existing `0001_initial_schema.py:139-151` allows duplicate active rows (`status IN ('pending', 'processing')`) for the same `(dataset_id, job_type)`; running `CREATE UNIQUE INDEX uq_active_job_per_dataset` without auditing fails with `IntegrityError`. Historical migrations `0001..0004` MUST NOT be altered, and legacy `processing_jobs.user_id` remains `nullable=True` in `0005` DDL.
     - **Mandatory Grouped Audit Query (Executed in `0005` `upgrade()` BEFORE `CREATE UNIQUE INDEX`):**
       ```sql
       SELECT dataset_id,
              job_type,
              COUNT(*) AS active_count,
              array_agg(id ORDER BY created_at DESC, id DESC) AS job_ids,
              array_agg(status ORDER BY created_at DESC, id DESC) AS statuses
         FROM processing_jobs
        WHERE status IN ('pending', 'processing')
        GROUP BY dataset_id, job_type
       HAVING COUNT(*) > 1;
       ```
     - **Conflict Resolution Policy & Fail-Closed Guard:**
       - *Historical `'completed'` and `'failed'` rows:* Outside `WHERE status IN ('pending', 'processing')`, NEVER deleted or discarded, and multiple historical rows per `(dataset_id, job_type)` continue to be preserved cleanly.
       - *Pure-`'pending'` legacy duplicates (`0` `'processing'` rows in the group):* Retain only the single newest `'pending'` row (`ORDER BY created_at DESC, id DESC`) and mark older duplicate `'pending'` rows non-destructively as historical `status = 'failed'`, `completed_at = NOW()`, `updated_at = NOW()`, `error_message = 'Superseded during Alembic 0005 pre-migration duplicate active-job audit'` (zero `DELETE`s).
       - *In-flight or unresolvable duplicates (`>= 1` `'processing'` row in any group, or ambiguous active state):* **Fail closed** prior to `CREATE UNIQUE INDEX` by raising an actionable `RuntimeError` listing every offending `(dataset_id, job_type, active_count, job_ids, statuses)` and explicit remediation guidance so live/ambiguous work is never silently invalidated.
     - **Alembic Transaction & Rollback Implications (`backend/alembic/env.py:77-78`):** `env.py` executes `do_run_migrations()` inside a single `with context.begin_transaction(): context.run_migrations()` PostgreSQL transaction over `NullPool`. Any audit `RuntimeError` or DDL `IntegrityError` rolls back the entire `0005` migration atomically (`alembic_version` remains `0004_ml_models`, zero partial columns/constraints or mutated rows). Clean `downgrade -1` reverses `uq_active_job_per_dataset`, `ix_processing_jobs_claim_sweep`, and `0005` columns/constraints without touching `0001..0004` or deleting historical job rows.
     - **Mandatory `0005` Migration Tests (`datalens_test`, `PLANNED — NOT EXECUTED`):** Cover (1) no duplicate active jobs, (2) multiple active jobs for same `(dataset_id, job_type)` (pure-`'pending'` deterministic non-destructive supersession AND `'processing'` fail-closed abort), (3) historical `'completed'`/`'failed'` preservation, (4) mixed active + historical jobs (`IntegrityError` on second active insert), and (5) migration failure & atomic rollback + `upgrade head -> downgrade -1 -> upgrade head` round-trip.
   - **Queue Poll / Sweep Index:** `CREATE INDEX ix_processing_jobs_claim_sweep ON processing_jobs (status, available_at, lease_timeout_at) WHERE status IN ('pending', 'processing');`.

### 6.2 Exact Claim, Fenced Heartbeat, Self-Fencing & Completion SQL

All lease and clock calculations use **PostgreSQL `NOW()`** — never local container clocks.

1. **Atomic Claim (`JobQueueService.claim_next_job` — Strict FIFO, Option 2):**
   ```sql
   WITH candidate AS (
       SELECT id
         FROM processing_jobs
        WHERE status = 'pending'
          AND available_at <= NOW()
        ORDER BY created_at ASC, id ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
   )
   UPDATE processing_jobs p
      SET status = 'processing',
          locked_by = :worker_id,
          locked_at = NOW(),
          lease_timeout_at = NOW() + INTERVAL '120 seconds',
          worker_heartbeat_at = NOW(),
          attempt_count = p.attempt_count + 1,
          claim_epoch = p.claim_epoch + 1,
          staged_vector_version = 'v_' || left(replace(p.id::text, '-', ''), 8) || '_e' || (p.claim_epoch + 1)::text,
          updated_at = NOW()
     FROM candidate
    WHERE p.id = candidate.id
   RETURNING p.id, p.dataset_id, p.job_type, p.claim_epoch, p.staged_vector_version, p.attempt_count;
   ```
   - **Ordering Rationale (`Correction C — Option 2: Priority Is Not Required`):** Verified against `backend/db/models/core.py:217-270`, `backend/alembic/versions/0001_initial_schema.py:139-151`, and `backend/app.py:361-367` (`/upload`): `ProcessingJob` contains no `priority` column and the domain defines no multi-tier queue priority. Therefore, adding a `priority` column is unnecessary schema complexity and explicitly omitted; strict FIFO uses `ORDER BY created_at ASC, id ASC` (deterministic UUID `id ASC` tie-breaker when concurrent uploads share identical `created_at` timestamps) alongside `FOR UPDATE SKIP LOCKED`.
   *(If associated `Dataset.active_vector_version IS NULL` and `Dataset.indexing_status == 'PENDING'`, the same worker initialization sets `Dataset.indexing_status = 'PROCESSING'` inside this short claim TX or immediately after; when `active_vector_version IS NOT NULL`, `Dataset.indexing_status` **stays `'READY'`**.)*

2. **Fenced Heartbeat (`every 20s`):**
   ```sql
   UPDATE processing_jobs
      SET lease_timeout_at = NOW() + INTERVAL '120 seconds',
          worker_heartbeat_at = NOW(),
          updated_at = NOW()
    WHERE id = :job_id
      AND status = 'processing'
      AND locked_by = :worker_id
      AND claim_epoch = :claim_epoch
   RETURNING lease_timeout_at;
   ```
   - If `rowcount != 1` (swept lease, dataset deleted/cascaded, or admin transition): immediately set `ownership_lost.set()`.
   - **Proactive Self-Fencing on Transient DB Errors:** If DB exceptions prevent heartbeat renewal continuously past `(last_confirmed_pg_expiry - 20s)` (`~100s` into a `120s` lease), the heartbeat coroutine assumes lease loss and sets `ownership_lost.set()` **before** `lease_timeout_at` expires on the server.

3. **Fenced Activation Commit (Single Short PG Transaction):**
   - Acquire advisory lock `LockHelper` Level 2 `LockNamespace.DATASET (2001)` on `dataset_id`.
   - `SELECT id, active_vector_version, storage_state FROM datasets WHERE id = :dataset_id FOR UPDATE;`
     - If row absent (deleted mid-flight) or `storage_state = 'EPHEMERAL_EXPIRED'`: `ROLLBACK`, clean only `staged_vector_version`, exit.
   - Conditional fenced job update:
     ```sql
     UPDATE processing_jobs
        SET status = 'completed',
            locked_by = NULL,
            lease_timeout_at = NULL,
            updated_at = NOW(),
            completed_at = NOW()
      WHERE id = :job_id
        AND status = 'processing'
        AND locked_by = :worker_id
        AND claim_epoch = :claim_epoch;
     ```
   - If `rowcount != 1`: **`ROLLBACK`** (do **NOT** mutate `datasets`!), purge only `staged_vector_version` in Chroma, abort cleanly.
   - If `rowcount == 1`: `UPDATE datasets SET active_vector_version = :staged_ver, indexing_status = 'READY', storage_state = 'AVAILABLE', embedding_model = :model, embedding_dimension = :dim, chunker_config = :cfg, updated_at = NOW() WHERE id = :dataset_id;` -> **`COMMIT`**.

### 6.3 Yield vs Fault Backoff, Poison Guard & Fenced `SKIP LOCKED` Sweepers

- **Cooperative Shutdown Yield (`SIGTERM` before PG commit):**
  - If `shutdown_yield_count < 5`: `UPDATE processing_jobs SET status = 'pending', locked_by = NULL, lease_timeout_at = NULL, available_at = NOW(), attempt_count = GREATEST(attempt_count - 1, 0), shutdown_yield_count = shutdown_yield_count + 1 WHERE id = :id AND status = 'processing' AND locked_by = :w AND claim_epoch = :e;` (prevents routine deploys from burning failure retries, while capping infinite poison-deploy loops at `5` yields).
  - If `shutdown_yield_count >= 5`: mark `failed` (`"Exceeded max shutdown yield cap"`).
- **Fault Requeue & Exponential Backoff (`max_attempts = 4` Total Attempts):** On recoverable exception:
  - Attempt 1 fails (`attempt_count = 1 < 4`) -> Requeue `status = 'pending'` with `available_at = NOW() + 30s` (`30 * 2^(1 - 1)`) for Attempt 2.
  - Attempt 2 fails (`attempt_count = 2 < 4`) -> Requeue `status = 'pending'` with `available_at = NOW() + 60s` (`30 * 2^(2 - 1)`) for Attempt 3.
  - Attempt 3 fails (`attempt_count = 3 < 4`) -> Requeue `status = 'pending'` with `available_at = NOW() + 120s` (`30 * 2^(3 - 1)`) for Attempt 4.
  - Attempt 4 fails (`attempt_count >= 4`) -> **Terminal `status = 'failed'`** (`Dataset.indexing_status = 'FAILED'` only when `active_vector_version IS NULL`; **no further retry**).
  - Permanent errors (missing storage `EPHEMERAL_EXPIRED`, invalid file/UTF-8 decode corruption, schema mismatch) transition **immediately** to `status = 'failed'` with **`0` wasted retries**.
- **Periodic (`30s`) & Boot Fenced Sweeper:**
  ```sql
  WITH stale AS (
      SELECT id, dataset_id, attempt_count, max_attempts
        FROM processing_jobs
       WHERE status = 'processing'
         AND lease_timeout_at IS NOT NULL
         AND lease_timeout_at < NOW()
       ORDER BY lease_timeout_at ASC
       FOR UPDATE SKIP LOCKED
       LIMIT 50
  ) ...
  ```
  Increments `claim_epoch`: if `attempt_count < max_attempts` (`max_attempts = 4` -> Attempts `1, 2, 3`), transitions to `'pending'` with `available_at = NOW() + make_interval(secs => 30 * power(2, GREATEST(attempt_count - 1, 0))::int)` (`30s / 60s / 120s`); if `attempt_count >= max_attempts` (`>= 4`), transitions to terminal `'failed'` (and sets `Dataset.indexing_status = 'FAILED'` only if `active_vector_version IS NULL`).

### 6.4 Explicit Boundaries of Fencing (`D3` Honesty Clause)

Fencing prevents **stale PostgreSQL commits** and **version-namespace collisions in ChromaDB**, and stops stalled workers at batch boundaries (`ownership_lost`). Fencing **cannot** guarantee exactly-once Gemini embedding execution or preempt an already-dispatched HTTPS request mid-socket between batch checkpoints — duplicate third-party billing/token spend across rare lease splits remains an inherent property of at-least-once leases.

---

## 7. Dataset & ProcessingJob State Machines (`D4`)

### 7.1 Authoritative State Matrix

| Entity | Allowed States | Terminal States | Authoritative Storage | Eliminated Anti-Patterns |
|---|---|---|---|---|
| **`ProcessingJob.status`** | `pending`, `processing`, `completed`, `failed` | `completed`, `failed` | PostgreSQL `processing_jobs` | Phantom `CLAIMED` state removed; `RETRY_QUEUED` merged cleanly into `pending` gated by `available_at`. |
| **`Dataset.indexing_status`** | `PENDING`, `PROCESSING`, `READY`, `FAILED` | `READY`, `FAILED` *(re-indexable)* | PostgreSQL `datasets` | Hardcoded `"READY"` fallback (`app.py:853, 883`) removed; `dataset_manager.py` full `.parquet` rewrite removed. |
| **`Dataset.storage_state`** | `AVAILABLE`, `EPHEMERAL_EXPIRED`, `REBUILD_REQUIRED` | None *(user re-upload or worker rebuild restores `AVAILABLE`)* | PostgreSQL `datasets` | Eliminates false `"READY"` -> HTTP `404` split-brain after Render Free restarts/hibernation. |

### 7.2 Transition Rules & Re-Index Live Availability Invariant

- **Initial Upload (`active_vector_version IS NULL`):** `/upload` commits Parquet atomically once (`register_dataset`) + PG `Dataset(indexing_status='PENDING', storage_state='AVAILABLE')` + `ProcessingJob(status='pending')`, returning **additive** keys (`job_id`, `indexing_status`, `storage_state`) in JSON alongside all legacy response keys.
- **Re-Index While Live `'v1'` Exists (`active_vector_version IS NOT NULL`):** `Dataset.indexing_status` **stays `'READY'`** while the new `ProcessingJob` runs `pending -> processing -> completed/failed`. Chat queries continue hitting `'v1'` without interruption; only `ProcessingJob` status reflects ongoing re-indexing. If re-index fails terminally, `'v1'` stays `READY` & intact.
- **Zero-Chunk Dataset (`len(chunks) == 0`):** Transitions explicitly to `ProcessingJob.status = 'completed'`, `Dataset.indexing_status = 'READY'`, `Dataset.active_vector_version = NULL`. Chat/RAG routes skip vector lookup cleanly rather than raising a mismatch error or leaving the dataset stuck in `PROCESSING`.
- **Missing Storage Discrepancy (`Render Free` Contract):** If Parquet is missing on disk during worker claim, read access, or startup reconciliation, `Dataset.storage_state = 'EPHEMERAL_EXPIRED'` and any open `ProcessingJob` fails immediately with descriptive reason (`"Source Parquet missing from ephemeral storage — re-upload required"`) and `0` retries.

### 7.3 `GET /jobs/{job_id}` Contract, Tenant Isolation & `EPHEMERAL_EXPIRED` Surface (`Issue C` & `D1`)

1. **Existing Route Hardening & Extensions (`GET /jobs/{job_id}` & `GET /api/jobs/{job_id}`, `backend/app.py:1128-1166`):**
   - **Verified Baseline:** Route already exists at `app.py:1128-1165` using `Depends(get_current_verified_user)`, `uuid.UUID(job_id.strip())`, `ProcessingJob.user_id == current_user.id`, and `404` non-disclosure (covered by `test_user_isolation.py:456-492`).
   - **Required Fixes & Additive Fields (Mapped cleanly to Roadmap Steps 1, 2, 6, 7):**
     - **Non-Null Owner Enforcement on New Queue Rows (`Roadmap Steps 2, 6, 7` — Schema Keeps `nullable=True` in `0005`):** `ProcessingJob.user_id` (`core.py:237`) and `Dataset.user_id` (`core.py:51`) remain `nullable=True` in schema DDL for expand-safety over historical rows and `NULL`-owner negative tests; meanwhile `JobQueueService.enqueue_job()` (Roadmap Step 2), `vector_rebuild` enqueue (Roadmap Step 6), and `/upload` (Roadmap Step 7) fail closed whenever `user_id` is `None`.
     - **Verified Dataset Join & Fail-Closed `404`:** Query joins `Dataset` (`ProcessingJob.dataset_id == Dataset.id`) filtering `ProcessingJob.id == job_uuid AND ProcessingJob.user_id == current_user.id AND Dataset.user_id == current_user.id AND ProcessingJob.user_id.is_not(None)`, returning `404 Not Found` (`"Job not found."`) for invalid UUIDs, DB-unavailable, null-owner, non-existent, or cross-tenant IDs (never `403`, preserving non-enumeration parity with `test_user_isolation.py:491`).
     - **Response Serialization & Additive Keys:** Normalize `"dataset_id": str(job.dataset_id)` (fixing raw `UUID` pass-through at `1159`); keep all 7 existing keys (`id`, `dataset_id`, `job_type`, `status`, `error_message`, `created_at`, `updated_at`) and append `attempt_count`, `max_attempts`, `available_at`, `shutdown_yield_count`, `dataset_indexing_status`, and `storage_state`.
2. **Owner-Scoped `EPHEMERAL_EXPIRED` Communication (`app.py`, `api_helpers.py:20-39`, `frontend/src/`):**
   - **Listing & Detail Endpoints (`GET /datasets`, `GET /datasets/{id}`):** Never return hardcoded `"READY"` (`app.py:853, 883`) when disk storage is missing; return explicit `storage_state: "EPHEMERAL_EXPIRED"` alongside persisted metadata (`rows`, `columns`, `created_at`).
   - **Query & Analytics Endpoints (`POST /filter`, `POST /chat`, `GET /stats/{id}`, `GET /categories`, `GET /datasets/{id}/profile`, `check_dataset_ready()`):**
     - If `dataset_id` is unknown or `Dataset.user_id != current_user.id` -> **still return HTTP `404 Not Found`** (zero cross-tenant existence leakage!).
     - Strictly when `Dataset.user_id == current_user.id` AND `storage_state == 'EPHEMERAL_EXPIRED'` (disk Parquet wiped) -> return **HTTP `410 Gone`** with structured recovery JSON `{detail: "Dataset files expired on ephemeral hosting. Please re-upload your file.", category: "storage_expired", storage_state: "EPHEMERAL_EXPIRED", retryable: false, recovery_actions: [{action: "select_file", label: "Re-upload Dataset"}]}`.
   - **Frontend UX (`DataContext.jsx`, `apiClient.js`, `DatasetNavigator.jsx`, `ErrorRecoveryCard.jsx`):** Poll `GET /api/jobs/{job_id}` after `POST /upload` when `job_id` is present; recognize `storage_state === 'EPHEMERAL_EXPIRED'` and HTTP `410` in `parseApiError()` (`retryable: false`, file re-upload CTA) instead of treating expired datasets as broken `"READY"` sessions.

---

## 8. Vector Staging, Activation & ChromaDB Durability (`D5`)

### 8.1 Version-Salted Physical IDs & Metadata Separation

- **Logical Chunk ID (`chunk.metadata["chunk_id"]`):** Remains deterministic `{dataset_id}_chunk_{sha256[:12]}` so `CitationBuilder.build()` (`backend/services/ai/rag/citation_builder.py:25`) preserves existing citation contracts cleanly.
- **Physical Chroma Primary Key (`ids` in `collection.upsert`):** Formatted strictly as **`f"{staged_vector_version}:{chunk.chunk_id}"`** (where `staged_vector_version = f"v_{job_id.hex[:8]}_e{claim_epoch}"`).
- **Required Chroma Metadata Fields:** `user_id` (UUID string), `dataset_id` (UUID string), `vector_version` (`staged_vector_version`), `staged_at` (numeric UTC epoch seconds stamped in `add_chunks()` for deterministic orphan-grace aging), `embedding_model`, `embedding_dim`, `row_start`, `row_end`, `chunk_id`.
- **Safety Impact:** Staging `'v2'` or running Epoch 2 alongside stalled Epoch 1 (`'v_J_e1:...'`) **never overwrites `'v1'` chunks** inside the shared `datalens_rag_v2` collection.

### 8.2 Strict Staging Verification Contract (Replacing Naive `count == len(chunks)`)

Prior to requesting `LockNamespace.DATASET (2001)` activation in PG, the worker executes five mandatory checks:

1. **Zero-Chunk Explicit Gate:** If `len(chunks) == 0`, skip embedding/upsert verification cleanly and commit `active_vector_version = NULL, indexing_status = 'READY'`.
2. **Batch Vector Integrity:** Every vector returned by `GeminiEmbeddingService` is verified finite (no `NaN`/`Inf`) and exact length `expected_dim` before Chroma upsert.
3. **Exact Physical ID Set Equality:** Acquire `vector_store._lock` and fetch all staged entries via `collection.get(where={"$and": [{"dataset_id": dataset_id}, {"user_id": user_id}, {"vector_version": staged_vector_version}]}, include=["metadatas"])`. Assert `len(returned_ids) == len(expected_chunks)` **AND** `set(returned_ids) == set(expected_physical_ids)`.
4. **100% Owner & Recipe Metadata Audit:** Assert every returned metadata record matches `user_id`, `dataset_id`, `vector_version == staged_vector_version`, `embedding_model`, and `embedding_dim`.
5. **Pre-Commit Ownership & Dataset Check:** Verify `not ownership_lost.is_set()` and `not shutdown_event.is_set()`, then perform the single fenced PG transaction.

### 8.3 Search Filtering, Thread Synchronization, Cache & Post-Commit Cleanup

- **Lock Consistency (`vector_store.py`):** Acquire `self._lock` (`RLock`) across **all** Chroma mutations and reads (`add_chunks`, `search`, `count_vectors`, `get_by_version`, `delete_dataset`, `delete_version`), plus initialize `get_vector_store()` safely with a module lock. **Eliminate shared `delete_collection()` (`vector_store.py:140`)** on dimension mismatch so one dataset error cannot wipe other tenants' embeddings!
- **Read-Path Filtering (`Retriever.retrieve_async`):** Read `(active_vector_version, indexing_status, storage_state)` from PostgreSQL. If `active_vector_version is None` or `storage_state != 'AVAILABLE'`, handle deterministically without vector scan; otherwise query strictly:
  ```python
  where_filter = {
      "$and": [
          {"dataset_id": str(dataset_id)},
          {"user_id": str(user_id)},
          {"vector_version": active_vector_version},
      ]
  }
  ```
- **Context Cache Keying & Versioned Invalidation (`api_helpers.py:510-565`):** Key `_context_cache` via `_make_context_cache_key()` as **`f"{user_id}:{dataset_id}:{active_vector_version or 'none'}"`** (or `f"{dataset_id}:{active_vector_version or 'none'}"` when unscoped) so pointer swaps never serve stale v1 prompt snippets, **and** update `invalidate_dataset_context()` (`api_helpers.py:539-565`) to match versioned prefixes/segments (`f"{user_id}:{dataset_id}:"` when `user_id` is given; `f"{dataset_id}:"` / `:{dataset_id}:` when `user_id` is absent) so deletion and reconciliation flush **all** cached versions rather than only `:none` or `endswith(f":{dataset_id}")`.
- **No Claim of Distributed 2PC:** PG and ChromaDB do not share a two-phase commit. Visibility atomicity is achieved strictly because PG's `active_vector_version` update is the sole linearization point:
  - *Crash before PG commit:* Queries continue reading `'v1'`; orphaned `'v2'` chunks stay invisible and get pruned cleanly.
  - *Crash after PG commit:* Queries immediately read `'v2'`; surviving `'v1'` chunks stay invisible and get pruned cleanly by `ModelReconcilerWorker`.

### 8.4 Deletion Semantics During Active Ingestion, 5-Gate Fencing & Eventual Physical Cleanup (`Correction A`)

To resolve dataset deletion vs active ingestion deterministically without hidden races or overclaimed atomicity, the architecture separates **three distinct guarantees** and defines a **complete 7-step lifecycle**:

1. **Three Strictly Separated Guarantees:**
   - **Guarantee 1 — Immediate Logical Invisibility:** At the instant PG commits `DELETE FROM datasets`, all deleted dataset metadata and versions become invisible to `/chat`, `Retriever.retrieve_async()`, `/datasets`, `/filter`, and `/jobs/{id}` (`404` / empty search), completely independent of physical Parquet/Chroma cleanup timing.
   - **Guarantee 2 — Stale Activation and Dataset Resurrection Prevention:** Five mandatory worker fencing gates (`G1–G5`) + `LockNamespace.DATASET (2001)` + `ON DELETE CASCADE` prevent any stale or active ingestion worker from launching new batches/calls after detection, activating a staged vector version, mutating dataset state, marking the job `'completed'`, or resurrecting a deleted `Dataset` row. Checking PG ownership immediately before `collection.upsert()` (`G2`) does **NOT** make PG ownership checks and external Chroma writes atomic: if `DELETE` commits after G2 passes and before/during `collection.upsert()`, straggler physical writes in `staged_vector_version` remain isolated and unqueryable until purged.
   - **Guarantee 3 — Eventual Physical Cleanup:** Synchronous best-effort purge post-PG-commit plus `ModelReconcilerWorker` tombstones and periodic Chroma orphan scrubbing idempotently remove residual Parquet/Chroma chunks — explicitly covering post-delete in-flight `upsert` stragglers, physical purge failures, repeated retry passes, deleted PG `datasets`, and unlinked/orphaned `staged_vector_version` namespaces past the `>= 5m` safety grace period.

2. **Complete 7-Step Lifecycle for `DELETE /datasets/{id}` During Active Ingestion (`app.py:1085-1125`):**
   - **Step 1 (Owner Verification & Lock Acquisition):** `delete_dataset()` (`app.py:1085-1125`) authenticates owner `current_user.id`, replaces the current disk-first `dataset_manager.get_metadata() is None -> 404` gate (`app.py:1098-1100`) with authoritative PostgreSQL `Dataset` ownership verification under `LockHelper` Level 2 `LockNamespace.DATASET (2001)` inside a millisecond PG transaction (so `EPHEMERAL_EXPIRED` datasets lacking disk `.meta.json` still delete cleanly while non-owned/absent rows return `404`, and workers never hold `LockNS 2001` during Gemini/Parquet/Chroma I/O).
   - **Step 2 (PG Delete & Cascade Commit):** Inside that short TX, `DELETE FROM datasets WHERE id = :id AND user_id = :uid` executes and explicitly calls `await db.commit()`: `ON DELETE CASCADE` (`core.py:229`) immediately deletes all `processing_jobs` rows for that dataset, and `AFTER DELETE ON datasets` (`0004_ml_models.py`) inserts `dataset_storage_tombstones`.
   - **Step 3 (Immediate Search/Chat Invisibility & Cache Eviction):** Upon PG commit, `delete_dataset()` calls `invalidate_dataset_context(dataset_id, user_id=...)` clearing `_context_cache` keys (`{user_id}:{dataset_id}:*`). Every query endpoint resolves dataset existence and `active_vector_version` directly from PG, returning `404` / zero vector hits immediately regardless of disk/Chroma state.
   - **Step 4 (Why `20s` Heartbeat Alone Is Insufficient):** Although the `20s` heartbeat detects the deleted `processing_jobs` row (`rowcount == 0` -> `ownership_lost.set()`) within `0..20s`, a worker mid-way between heartbeats could start new batches, invoke external calls, or reach activation during that `0..20s` window. Therefore, heartbeat detection MUST be paired with synchronous pre-operation fencing gates (`Step 5`).
   - **Step 5 (Five Mandatory Worker Fencing Gates + Explicit Non-Atomic I/O Boundary):** Every active worker enforces `ownership_lost` / `shutdown_event` plus an indexed PG active-epoch/dataset existence check at **all 5 gates**:
     - **G1 (Before Starting a New Batch):** Aborts before dispatching outbound Gemini HTTP embedding if PG job row is gone or `claim_epoch` changed.
     - **G2 (Before Entering Vector `upsert`):** Re-checks `ownership_lost` + PG dataset/epoch existence immediately before acquiring `ChromaVectorStore._lock` for each batch `upsert`. *Explicit Non-Atomicity & Mid-In-Flight I/O Behavior:* Because PG and ChromaDB lack distributed atomic transactions, checking PG at G2 does **NOT** guarantee atomic exclusion against a `DELETE` commit occurring *after* G2 passes and *before* or *during* native `collection.upsert()` (or an in-flight Gemini `httpx.AsyncClient.post()` call `<= 15s`). That single in-flight call completes or times out cleanly without thread preemption: Gemini output is discarded at the next gate, any straggler Chroma chunks land strictly under unqueryable `staged_vector_version` keys, and remaining batches abort immediately.
     - **G3 (Before Activating a Version):** Inside `complete_and_activate_job()`, acquires `LockNamespace.DATASET (2001)` -> executes `SELECT id FROM datasets WHERE id = :dataset_id FOR UPDATE` (returns `0` rows!) -> checks job `claim_epoch` (`0` rows!). Transaction executes **`ROLLBACK`** unconditionally.
     - **G4 (Before Updating Dataset State):** Never executes `INSERT`/`UPSERT` or unguarded `UPDATE` on `datasets`; if `Dataset` is missing or fenced `processing_jobs` update yields `rowcount == 0`, rolls back immediately (**deleted dataset is never resurrected**).
     - **G5 (Before Marking Job Successful):** `processing_jobs.status = 'completed'` commits ONLY inside G3 TX when BOTH `Dataset` row exists AND `claim_epoch = :e` matches (`rowcount == 1`). On abort, the worker performs best-effort `vector_store.delete_version(dataset_id, staged_vector_version)` cleanup.
   - **Step 6 (Best-Effort Immediate Physical Purge):** After PG commit, `delete_dataset()` executes best-effort Chroma (`delete_dataset`) and Parquet removal. Even if synchronous purge partially fails or a worker's already-entered `collection.upsert()` writes straggler `staged_vector_version` chunks milliseconds after `delete_dataset()` wiped Chroma, logical visibility stays `0` (`Dataset` gone in PG).
   - **Step 7 (Eventual Idempotent Orphan & Tombstone Cleanup):** `ModelReconcilerWorker` processes `dataset_storage_tombstones` and periodically scans Chroma metadata across subsequent ticks (`30s` / periodic cycle) to delete residual chunks past the **`>= 5-minute` safety grace window** (measured from chunk `staged_at` UTC epoch metadata, or conservative in-memory `first_seen_unlinked_at` fallback for un-timestamped legacy chunks), explicitly handling: (a) post-delete in-flight `collection.upsert()` stragglers, (b) transient physical purge failures, (c) repeated idempotent retry attempts without error accumulation, (d) deleted PG `datasets` (`dataset_id` absent in PG `datasets`), and (e) unlinked/orphaned `staged_vector_version` namespaces absent from both `datasets.active_vector_version` and active `processing_jobs.staged_vector_version` (`status IN ('pending', 'processing')`).
   - *Required Concurrency Integration Test (`PLANNED — NOT EXECUTED`):* Deterministic barrier test (`test_delete_during_active_ingestion_never_resurrects`) pausing worker at G1 (pre-batch), G2 (pre-upsert, plus controlled post-G2/pre-`upsert` commit race), mid-in-flight Gemini/`collection.upsert()`, and pre-G3 activation while executing concurrent `DELETE /datasets/{id}`, asserting immediate `404` search invisibility, isolated toleration of any in-flight physical straggler chunks prior to scrub, zero `Dataset` resurrection or version activation, and eventual idempotent scrubber cleanup including simulated purge-failure -> next-tick retry success.

### 8.5 ChromaDB 1.5.9 Crash Consistency & Planned `50-Run SIGKILL` Empirical Experiment (`[UNVERIFIED RISK]`, `Correction B`)

- **Process-Isolated Startup Preflight (`services/data/vector_preflight.py`):** Because `chromadb 1.5.9` (`RustBindingsAPI` + `pickle.load(index_metadata.pickle)` + native HNSW `.bin` files) can raise fatal `SIGSEGV` / Rust panics outside Python `try/except`, cold startup spawns a **short-lived child verification process** (`subprocess`) to open `PersistentClient`, inspect collections/metadata pickles, and execute real sample vector queries across active `vector_version`s (adapting dynamically to collection dimension, never hardcoding `768`).
  - *If child exits non-zero / `SIGSEGV`:* Parent API logs critical corruption telemetry, moves damaged Chroma files aside safely **only when corrupt**, marks affected datasets in PG as `EPHEMERAL_EXPIRED` when `./dataset_storage` Parquet is missing (standard Render Free restart/wipe outcome -> `0` retries, UI re-upload) OR `REBUILD_REQUIRED` strictly if source Parquet happens to remain intact on the same live container's ephemeral disk, and starts the API healthy for deterministic SQL analytics!
- **Bounded Planned Fault-Injection Experiment (`test_chroma_crash.py`, `PLANNED — NOT EXECUTED`):** Before Step 9 closure, execute a **bounded `50`-run `SIGKILL` empirical experiment** (`10` runs × `5` interruption points = `50` total runs) against live `RustBindingsAPI` child processes:
  1. **Point 1 — Vector Insertion (`upsert`, `10` runs):** `6` staging `'v2'` over live `'v1'` mid-`collection.upsert()`, `4` initial upload `'v1'` mid-`upsert`. *Target Invariant:* live `'v1'` untouched; partial `'v_J_e1'` never activated/exposed.
  2. **Point 2 — Version Activation (`10` runs):** `5` pre-PG commit (post-Verification Contract), `5` immediately post-PG `active_vector_version` commit prior to old-version cleanup. *Target Invariant:* crash pre-commit preserves `'v1'`; crash post-commit serves `'v2'`; zero pointer skew.
  3. **Point 3 — Dataset Deletion (`10` runs):** `5` post-PG `DELETE` commit mid-physical purge, `5` concurrent `DELETE` race against mid-batch active ingestion. *Target Invariant:* dataset stays logically deleted (`404`) and never resurrects; Reconciler retries physical scrub cleanly.
  4. **Point 4 — Index Persistence & Shutdown (`10` runs):** `5` mid-`PersistentClient` SQLite WAL / `index_metadata.pickle` / `.bin` HNSW flush/compaction, `5` `SIGTERM ->` interrupted flush `SIGKILL`. *Target Invariant:* isolated `vector_preflight.py` catches `SIGSEGV`/panic/`UnpicklingError` without crashing parent API; parent boots HTTP `200`, quarantines corrupt store -> `EPHEMERAL_EXPIRED` (Parquet wiped) or `REBUILD_REQUIRED` (live Parquet intact).
  5. **Point 5 — Recovery & Reconciliation (`10` runs):** `5` mid-boot reconciliation / `vector_rebuild`, `5` mid-`ModelReconcilerWorker` tombstone / orphan-vector scrub. *Target Invariant:* idempotent re-run without double-incremented `attempt_count` or corrupting active versions.
- **Timing, Reproducibility, Criteria & Corrupt-Artifact Preservation (`Correction B`):**
  - **Hybrid Timing (`25` deterministic + `25` seeded-jitter = `50`):** Within each `10`-run scenario, run **`5` deterministic hook/barrier-aligned `SIGKILL` injections** (exact syscall/operation boundary) and **`5` seeded pseudo-random millisecond-offset `SIGKILL` injections** (`random.Random(run_seed)` over `[1ms..T_op_ms]`) to exercise intermediate native I/O windows. Log an immutable JSON run manifest (`run_id`, `scenario`, `sub_case`, `timing_mode`, `master_seed`, `run_seed`, `jitter_ms`, `dataset_rows`, `chunk_count`, `vector_dim`, `python_version`, `chromadb_version`, `preflight_exit_code`, `outcome`) for exact reproduction.
  - **6 Mandatory Recovery Invariants:** Every run asserts: (1) zero false `"READY"` with missing/corrupt data, (2) uncommitted staged versions never searchable, (3) live `'v1'` usable whenever present & preflight passes, (4) deleted datasets never resurrect or return to search (`404`), (5) startup Chroma corruption never crash-loops parent FastAPI API (`HTTP 200` + quarantine -> `REBUILD_REQUIRED` / `EPHEMERAL_EXPIRED`), and (6) repeated recovery/reconciliation after consecutive crashes is idempotent (`attempt_count` never double-incremented).
  - **Outcome Classification (`PASS` / `FAIL` / `INCONCLUSIVE`) & Failure Preservation:**
    - **`PASS`:** All applicable invariants (1–6) pass and post-recovery state converges cleanly (`50/50` targeted runs required for Step 9 closure).
    - **`FAIL`:** Any violation of Invariants 1–6 or unhandled non-convergent state. On any `FAIL`, immediately preserve an immutable quarantine bundle (`./chroma_db`, `./dataset_storage`, preflight stderr/exit code, PG dumps, seed manifest) in `test_artifacts/chroma_crash_failures/<run_id>/` for post-mortem analysis.
    - **`INCONCLUSIVE`:** Test harness miss outside system under test (e.g., `SIGKILL` fired after target child already completed/exited, or fixture error). Never counted as `PASS`; harness timing is recalibrated and re-run until `50` in-window fault hits execute cleanly.
  - **Bounded-Evidence Qualification:** Explicitly a **bounded empirical experiment** (`PLANNED, NOT EXECUTED`) over 50 controlled test runs — **not** mathematical or exhaustive proof against every possible `ChromaDB 1.5.9` corruption mode; residual HNSW/WAL durability risk remains `[UNVERIFIED RISK]` / `UNVERIFIED` until Step 9 runs complete.

---

## 9. Storage & Durability Matrix on Approved Render Free Tier (`D1`)

> **Approved Decision `D1`:** **Render Free (`plan: free`, `$0/month`, ephemeral `./dataset_storage` + `./chroma_db`)**. *Rejected D1 paid alternative: Render Starter + 1GB Persistent Disk `/data` (`~$7.25/mo`), documented strictly for historical comparison — not selected.*

| Layer / Event | **Selected Target: Render Free (`plan: free`, `$0/month`, Ephemeral Local Disk)** | Future Paid Upgrade Path *(Out of Step 1 Scope)* |
|---|---|---|
| **PostgreSQL** (`datasets`, `jobs`, `tombstones`) | External managed PG survives **all** events (`WAL` crash safe). | External managed PG. |
| **Parquet Source** | `./dataset_storage` ephemeral container disk (written once atomically via temp -> `os.replace`; wiped on idle/restart/deploy). | S3 / R2 object storage or attached persistent volume. |
| **ChromaDB Index** | `./chroma_db` ephemeral container disk (`PersistentClient` single writer; wiped on idle/restart/deploy). | Qdrant / `pgvector`. |
| **1. In-Container Process Reload** (`uvicorn` restart without disk wipe) | Local disk survives inside same live container; fenced sweeper resumes interrupted `processing` jobs (`attempt_count < 4`). | Independent worker keeps running. |
| **2. Container Restart** (OOM / VM bounce) | Ephemeral disk wiped -> boot reconciliation marks missing datasets `storage_state = 'EPHEMERAL_EXPIRED'`; open jobs fail cleanly (`0` crash-loop retries); HTTP `410` + UI prompts re-upload. | Persistent storage survives cleanly. |
| **3. Redeployment** | Ephemeral disk wiped -> deterministic `EPHEMERAL_EXPIRED` state + `410 Gone` + UI re-upload guidance (never false `"READY"`). | Rolling zero-downtime. |
| **4. 15m Idle Spin-Down** | Render Free hibernates & resets ephemeral disk -> `EPHEMERAL_EXPIRED` replaces silent `"READY"`/`404` split-brain; UI guides user to re-upload. | Eliminated (always-on paid compute). |
| **5. Storage Loss** (disk wipe) | Boot reconciler & worker pre-claim check detect missing Parquet -> set `EPHEMERAL_EXPIRED` deterministically (`0` retries). | Durable object storage. |
| **6. Partial Chroma Corruption** (Parquet STILL present in live container) | Possible **only while that same live container's ephemeral disk remains intact**: child probe quarantines corrupt HNSW -> `REBUILD_REQUIRED` -> `vector_rebuild` from PG recipe. Once container resets and wipes Parquet, falls back deterministically to `EPHEMERAL_EXPIRED` + re-upload. | Managed vector HA / durable disk rebuild. |

---

## 10. Deployment Topology & Legacy Route Compatibility (`D2`, `D6`)

### 10.1 Why Co-Located Single-Process Cooperative Worker (`--workers 1`) Is Locked (`D2`)

1. **Process Isolation != Memory Cgroup Isolation:** Render Free enforces a **single `512MB` cgroup memory limit**. Spawning a permanent parent API + permanent child Worker + Chroma HTTP server duplicates ~150–180MB of Python/FastAPI/PyArrow/Chroma base RSS without granting separate OOM immunity. Worse, `PersistentClient` forbids multi-process disk access (`DEPLOYMENT_ARCHITECTURE.md:54`).
2. **Modular Boundary Kept Clean:** Isolating queue mechanics in `backend/services/queue/job_queue.py` and execution in `backend/workers/ingestion_worker.py` keeps business logic completely independent of deployment topology — enabling effortless extraction to a separate paid Render Worker service when future Step 2+ scale justifies paid compute + Qdrant/`pgvector`.
3. **Honest Step 1 Boundary:** Heavy ML model training concurrency governance (`ComputePermitPool`) and paid worker splitting belong strictly to **Mission 03 Step 2**, never silently pulled into Step 1.

### 10.2 `render.yaml` & Runtime Parity Gate (`[UNVERIFIED RISK]`)

- **Hosting Tier & Storage (`render.yaml:11-23`):** Keep **`plan: free`** (`STORAGE_ENGINE=disk`, `DATASET_STORAGE_DIR=./dataset_storage`, `CHROMA_PERSIST_DIR=./chroma_db`) as approved under **D1** — zero `/data` persistent disk mount.
- **Command Target (`render.yaml:10`):** Add explicit `--timeout-graceful-shutdown 8` alongside `--workers 1` (`uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1 --timeout-graceful-shutdown 8`), preserving `test_deployment_architecture.py:150-152` while pairing with `app.py`'s main-thread chained signal shutdown hook.
- **Python Version Parity:** `render.yaml:15` pins `PYTHON_VERSION: "3.13.5"` while local workspace `.venv` runs Python `3.12`. Stage 4/Step 9 verification explicitly checks build/wheel/signal-shutdown parity (`chromadb 1.5.9`, `hnswlib`, `pyarrow`, `tiktoken`) on Python `3.13.5` (`ARC-13`) before production promotion.

### 10.3 Legacy `api/` Fail-Closed Compatibility Guard (`D6`)

- **Observed Production Topology:** `frontend/vercel.json:35-40` routes `/api/*` directly to `https://datalens-backend-jt3p.onrender.com/$1`, and `test_deployment_architecture.py:130` enforces absence of a root `vercel.json`. Meanwhile `test_deployment_architecture.py` and `test_serverless_lifecycle.py` actively import `api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py` to test non-PG `DatasetManager` readiness (`PENDING -> 409`, `FAILED -> 400`, `READY -> 200`).
- **Locked Resolution:** Keep `api/*.py` runnable for offline/non-DB regression tests, **and** inject an explicit startup/request fail-closed dependency returning HTTP **`410 Gone` / `503 Service Unavailable`** whenever `APP_ENV == "production"` or `DATABASE_URL` is configured, guaranteeing legacy hardcoded-UUID `BackgroundTasks` routes can never execute in production. Simultaneously keep `backend/app.py` `POST /upload` **strictly additive** (appending `job_id`, `indexing_status`, `storage_state` alongside all existing response keys).

---

## 11. Failure Handling & Adversarial Architecture Validation

Every one of the 14 mandatory adversarial scenarios is analyzed conservatively below. Zero scenarios claim unverified safety or impossible guarantees.

### Scenario 1: Worker Loses Its Lease While Gemini Processing Continues
1. **Expected behavior:** At `T > 120s` (or heartbeat failure past `last_confirmed_expiry - 20s`), PG heartbeat returns `rowcount == 0` (or transient error threshold triggers), and the worker sets `ownership_lost.set()`. The worker aborts before starting the next chunk/embed/upsert batch.
2. **Data consistency guarantees:** Prior live version `'v1'` remains untouched in PG (`datasets.active_vector_version = 'v1'`) and ChromaDB (`'v1:...'` primary keys). Any in-progress Epoch 1 writes go solely to `'v_J_e1:{logical_id}'` namespace.
3. **Recovery mechanism:** Sweeper or new worker claims Epoch 2 (`staged_vector_version = 'v_J_e2'`) independently. Dead `'v_J_e1'` chunks are purged synchronously on abort or asynchronously by `ModelReconcilerWorker`'s orphan scrubber.
4. **Remaining limitation:** An already-in-flight `httpx.AsyncClient.post()` request to Gemini finishes or times out (`<= 15s`) before hitting the next `ownership_lost` check; duplicate token usage for that single in-flight batch cannot be prevented (`[ARCHITECTURAL DEDUCTION]`).
5. **Required verification test (`PLANNED`):** Mock slow Gemini batch (`> lease_ttl`), allow sweeper to bump `claim_epoch` to `2`, verify Worker A sets `ownership_lost`, aborts cleanly, and never overwrites PG or `'v_J_e2'`.

### Scenario 2: Stale Worker Attempts a PostgreSQL Update
1. **Expected behavior:** Stale Worker A executes fenced heartbeat or final activation `UPDATE processing_jobs ... WHERE id = :id AND status = 'processing' AND locked_by = :worker_id AND claim_epoch = 1`, which matches `0` rows (`rowcount == 0`). Worker A rolls back immediately without updating `datasets.active_vector_version`.
2. **Data consistency guarantees:** Strong ACID protection — PostgreSQL strictly serializes state transitions via `claim_epoch` and `LockNamespace.DATASET (2001)`, preventing Worker A from regressing `active_vector_version` or marking an active Epoch 2 job `'completed'`.
3. **Recovery mechanism:** Epoch 2 worker proceeds unharmed; Worker A deletes only `'v_J_e1'` and returns to idle/poll.
4. **Remaining limitation:** Assumes all code paths updating `processing_jobs` / `datasets.active_vector_version` strictly include `AND claim_epoch = :e` (enforced by centralizing mutations inside `JobQueueService`).
5. **Required verification test (`PLANNED`):** Real `datalens_test` PostgreSQL integration test forcing concurrent Worker A (`epoch=1`) and Worker B (`epoch=2`) commit races under barrier synchronization.

### Scenario 3: Stale Worker Writes Vectors After a New Worker Takes Ownership
1. **Expected behavior:** Stale Worker A writes remaining batch chunks under physical IDs `f"v_J_e1:{logical_id}"` while Worker B writes under `f"v_J_e2:{logical_id}"`. `ChromaVectorStore._lock` serializes concurrent thread calls into `PersistentClient`.
2. **Data consistency guarantees:** Zero primary-key overwrites (`"v1"` and `"v_J_e2"` remain 100% intact). User chat queries filter strictly by `PG datasets.active_vector_version` (`"v1"` or `"v_J_e2"`), never surfacing `"v_J_e1"`.
3. **Recovery mechanism:** `ModelReconcilerWorker` orphan scrubber detects unlinked `vector_version='v_J_e1'` (absent from PG `active_vector_version` and active `processing` `staged_vector_version` after the `>= 5-minute` grace window from `staged_at` / `first_seen_unlinked_at`) and performs eventual physical deletion under `vector_store._lock` (retrying idempotently on subsequent cycles if deletion fails), while `'v_J_e1'` remains immediately invisible to search.
4. **Remaining limitation:** Brief temporary disk/RAM space usage (~`2x–3x` single-dataset chunks) and redundant Chroma writes occur between lease loss and batch-boundary abort.
5. **Required verification test (`PLANNED`):** Concurrent upsert test writing `'v_J_e1'` and `'v_J_e2'` for the same `dataset_id`, verifying exact ID separation, Verification Contract accuracy on `'v_J_e2'`, and orphan scrubber removal of `'v_J_e1'`.

### Scenario 4: Process Crashes During Vector Staging
1. **Expected behavior:** Container/process terminates abruptly during chunking, embedding, or Chroma batch upsert before PG activation commit runs.
2. **Data consistency guarantees:** PG still holds `'v1'` (if re-indexing) or `'PROCESSING'` (`active_vector_version=NULL` on initial upload). Live `'v1'` search results remain 100% consistent and queryable (`Dataset.indexing_status = 'READY'`).
3. **Recovery mechanism:** Next boot runs isolated Chroma preflight probe -> boot `SKIP LOCKED` lease sweeper detects expired lease (`or reclaims after 120s`) -> increments `claim_epoch` -> fresh retry stages into a new `staged_vector_version` (leaving failed staging chunks for orphan scrubbing) **when container ephemeral disk survived**; on standard Render Free container wipe/replacement, boot reconciliation sets `storage_state = 'EPHEMERAL_EXPIRED'` and fails open jobs cleanly (`0` retries).
4. **Remaining limitation:** Physical HNSW segment integrity in `ChromaDB 1.5.9` after `SIGKILL` mid-upsert remains `[UNVERIFIED RISK]` until Step 9 fault-injection tests complete.
5. **Required verification test (`PLANNED`):** Bounded 50-run `SIGKILL` experiment (`test_chroma_crash.py`) covering interruption during vector insertion -> process restart, preflight verification, lease expiry recovery, and chat search continuity check on `'v1'`.

### Scenario 5: Process Crashes After Vector Verification Before Activation
1. **Expected behavior:** Worker completed all `'v_J_e2'` Chroma upserts and passed all five checks of the Verification Contract, then crashed before committing the single PG `active_vector_version = 'v_J_e2'` transaction.
2. **Data consistency guarantees:** Strict linearization preserved — PG pointer was never updated, so queries continue reading `'v1'` cleanly (or initial upload stays `PROCESSING`). No half-committed dual-pointer skew exists.
3. **Recovery mechanism:** Lease expires -> sweeper requeues Epoch 3 (`'v_J_e3'`) -> worker re-ingests clean namespace while orphan scrubber deletes unreferenced `'v_J_e2'`.
4. **Remaining limitation:** Work from Epoch 2 is recomputed on Epoch 3 (at-least-once semantics trade redundant Gemini work for strict linearization safety).
5. **Required verification test (`PLANNED`):** Fault hook injecting exception/process exit immediately before PG activation commit -> verify `'v1'` intact, sweeper increments attempt cleanly, and final Epoch succeeds.

### Scenario 6: Process Crashes Immediately After Activation
1. **Expected behavior:** PG transaction committed `active_vector_version = 'v_J_e2'`, `indexing_status = 'READY'`, and `processing_jobs.status = 'completed'`, then process died before best-effort deletion of old `'v1'` vectors ran.
2. **Data consistency guarantees:** Fully durable and consistent on restart — every read resolves `'v_J_e2'` from PostgreSQL, which already passed the pre-commit Verification Contract in ChromaDB. Zero queries touch `'v1'`.
3. **Recovery mechanism:** `ModelReconcilerWorker` periodic orphan scrubber detects `'v1'` is neither `active_vector_version` nor an active `staged_vector_version` and removes `'v1'` chunks asynchronously.
4. **Remaining limitation:** Under approved Render Free (`$0/mo`), if container reset wiped local disk simultaneously, boot reconciliation transitions PG to `storage_state = 'EPHEMERAL_EXPIRED'` honestly (requiring user re-upload) instead of serving broken `'v_J_e2'`.
5. **Required verification test (`PLANNED`):** Fault hook killing process immediately after PG activation commit (with container disk preserved) -> verify chat immediately queries `'v_J_e2'`, then trigger Reconciler scrubber to confirm `'v1'` removal; separate disk-wipe boot test confirms `EPHEMERAL_EXPIRED`.

### Scenario 7: Recovery Crashes Repeatedly
1. **Expected behavior:** Poison inputs, corrupted files, OOM datasets, or repeated container bounces fail repeatedly across restarts/sweeps.
2. **Data consistency guarantees:** Retry accounting never loops infinitely: fault retries are bounded by **`max_attempts = 4` total attempts** (`Attempt 1` fails -> `30s` -> `Attempt 2` fails -> `60s` -> `Attempt 3` fails -> `120s` -> `Attempt 4` fails -> terminal `failed`), and clean deploy interruptions are capped separately at `max_yields = 5`.
3. **Recovery mechanism:** Upon hitting `attempt_count >= 4` or `shutdown_yield_count >= 5`, `JobQueueService` marks `processing_jobs.status = 'failed'`. If `Dataset.active_vector_version IS NULL`, `Dataset.indexing_status = 'FAILED'`; if live `'v1'` existed, `Dataset` preserves `indexing_status = 'READY'` while error details remain observable on the failed `ProcessingJob` (`GET /jobs/{job_id}`).
4. **Remaining limitation:** If a poison dataset triggers immediate uncaptured OOM `SIGKILL` before lease expiry (`< 120s`), the process does not finalize until lease timeouts + backoff expire across `4` total attempts (`4 x 120s` leases + `30s + 60s + 120s` backoffs = up to `~11.5 minutes` worst case unless container reset wipes ephemeral disk -> immediate `EPHEMERAL_EXPIRED`).
5. **Required verification test (`PLANNED`):** Inject fatal worker exception across all `4` attempts verifying exact `30s / 60s / 120s` `available_at` progression and terminal `'failed'` on Attempt 4 + inject `5` simulated `SIGTERM` yields verifying shutdown-cap `'failed'` without queue starvation.

### Scenario 8: ChromaDB Metadata and HNSW Files Become Inconsistent
1. **Expected behavior:** `SIGKILL` or partial flush leaves `chroma.sqlite3` readable while `index_metadata.pickle` is truncated (`EOFError`) or `.bin` HNSW segments trigger Rust/C++ `SIGSEGV`.
2. **Data consistency guarantees:** Isolated child verification subprocess (`services/data/vector_preflight.py`) catches the native crash/exception *before* `PersistentClient` loads in the serving FastAPI process — guaranteeing no infinite web server boot crash-loop!
3. **Recovery mechanism:** Supervisor quarantines affected `./chroma_db` store and sets PG `datasets.storage_state`:
   - If source `./dataset_storage/*.parquet` is missing (standard Render Free container restart/wipe): marks **`EPHEMERAL_EXPIRED`**, fails open jobs cleanly (`0` retries), and API (`410`) + UI prompt user re-upload.
   - Only if source Parquet happens to survive inside the same live container: marks **`REBUILD_REQUIRED`** and enqueues `vector_rebuild` using PG-persisted `(embedding_model, embedding_dimension, chunker_config)`.
4. **Remaining limitation:** **`[UNVERIFIED RISK]`** Because local embedded Chroma stores all tenants in shared `./chroma_db` segment structures (`vector_store.py:60`), severe corruption in shared collection files can affect multiple active local datasets (`REBUILD_REQUIRED` recovers only if live-container Parquet remains intact; after ephemeral wipe or `pgvector`/Qdrant absence, `EPHEMERAL_EXPIRED` re-upload applies).
5. **Required verification test (`PLANNED`):** Bounded 50-run `SIGKILL` fault-injection experiment (`test_chroma_crash.py`, covering insertion, activation, deletion, persistence/shutdown, and recovery/reconciliation) + simulated corrupt `index_metadata.pickle` / truncated `.bin` test verifying API boots healthy and triggers `vector_rebuild` (live Parquet intact) or `EPHEMERAL_EXPIRED` (Parquet wiped).

### Scenario 9: API and Worker Compete for Limited Memory
1. **Expected behavior:** Inside Render Free's `512MB` cgroup limit, HTTP upload/profiling/chat runs concurrently with background ingestion chunking/embedding under `--workers 1`.
2. **Data consistency guarantees:** Eliminating full `.parquet` rewrites in `DatasetManager.update_indexing_status()` / `update_rag_metadata()` removes massive double-DataFrame memory spikes. Single-process runtime avoids duplicating ~150–180MB Python/Arrow/Chroma base RSS across a second permanent interpreter (`D2`).
3. **Recovery mechanism:** Bounded single-job worker execution (concurrency = `1` per container), streaming/batch `100`-chunk embedding cadence, and short PG transactions limit working set. If a massive CSV nevertheless breaches `512MB` OS cgroup, kernel OOM killer restarts container -> on Render Free ephemeral wipe, boot reconciliation marks affected datasets `EPHEMERAL_EXPIRED` cleanly with `0` crash retries (never endlessly OOM-looping an expired upload!). If an OOM-reboot leaves disk intact, `120s` PG lease expiry retries up to `max_attempts = 4` leaving `'v1'` intact if previously live.
4. **Remaining limitation:** Render Free shares the tight `512MB` RAM ceiling (`D1`). Peak RSS under realistic 25MB CSV workload remains `[UNVERIFIED RISK]` until Step 9 benchmark; scaling beyond `512MB` RAM requires future paid tier upgrade outside Step 1.
5. **Required verification test (`PLANNED`):** Memory-capped Docker/cgroup benchmark (`--memory=512m`) measuring peak RSS during concurrent CSV upload, Parquet registration, RAG chunking/upsert, and `/chat` queries.

### Scenario 10: Database Connections Are Exhausted by Multiple Processes
1. **Expected behavior:** Running API + Workers + periodic Reconciler/Sweeper + rolling deploy overlap (`old` + `new` container briefly co-existing) + external clients must respect hosted PG connection limits.
2. **Data consistency guarantees:** Single-process runtime uses one shared `AsyncEngine` (`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5` / `pool_timeout=5`, max `12` pooled connections per container) + unpooled short-lived `LockHelper` `NullPool` advisory-lock connections (totaling `24` pooled + transient `NullPool` connections across dual-container deploy overlap, plus external CLI/monitoring clients). Strict rule: **never hold a PG transaction or advisory lock open across Gemini HTTP, Parquet I/O, or Chroma I/O** (`reconciler.py:1145-1243` refactored).
3. **Recovery mechanism:** `DB_POOL_TIMEOUT=5` (`pool_timeout=5` matching `int(...)` in `db/config.py:84`) returns fast HTTP `503` instead of hanging infinitely under extreme saturation; worker poll loop catches transient DB operational errors with exponential `1s..30s` backoff; `close_db()` disposes idle pooled sockets cleanly during shutdown.
4. **Remaining limitation:** **`[UNVERIFIED RISK]`** Deployed PostgreSQL `max_connections` and all concurrent non-app client quotas are **unverified** until **Gate 0** confirms exact hosted PG limits; this baseline does **not** assume total connections fit `max_connections` prior to Gate 0 evidence. If multi-worker scaling is added in Step 2+, an external transaction pooler (PgBouncer) or smaller per-replica caps will be required.
5. **Required verification test (`PLANNED`):** `datalens_test` saturation test issuing 25 concurrent uploads, `/chat`, `/health`, worker claims, and `delete_dataset` calls under artificial `max_connections=20`, asserting zero deadlocks and `< 2s` `/health`.

### Scenario 11: Dataset Storage Disappears While PostgreSQL Metadata Survives
1. **Expected behavior:** Render Free (`$0/mo`, approved `D1`) 15-minute idle spin-down, container replacement, crash restart, or redeploy wipes `./dataset_storage/*.parquet` and `./chroma_db` while external PG preserves `datasets` and `processing_jobs` rows.
2. **Data consistency guarantees:** Zero silent broken `"READY"` states (`app.py:853, 883` fixed)! Boot storage reconciliation (and pre-claim worker check) scans PG `datasets` (`indexing_status IN ('READY', 'PENDING', 'PROCESSING')`) against on-disk Parquet existence. Missing Parquet transitions PG immediately to `storage_state = 'EPHEMERAL_EXPIRED'` and marks any open `processing_jobs` row `'failed'` (`0` retries).
3. **Recovery mechanism:** `GET /datasets`, `GET /datasets/{id}`, and `GET /jobs/{id}` expose `storage_state = 'EPHEMERAL_EXPIRED'` cleanly; query endpoints (`/filter`, `/chat`, `/stats/{id}`, `/categories`, `/profile`) return **owner-scoped HTTP `410 Gone`** (retaining `404` for non-owners), and `DataContext.jsx` / `apiClient.js` / `DatasetNavigator.jsx` / `ErrorRecoveryCard.jsx` surface an explicit **"Session Expired — Please Re-upload"** prompt to guide user recovery.
4. **Remaining limitation:** On approved Render Free (`$0/mo`), wiped ephemeral files **permanently require user re-upload** and **cannot** be reconstructed automatically because no persistent disk or object store holds source bytes (`[ARCHITECTURAL DEDUCTION]`).
5. **Required verification test (`PLANNED`):** Delete Parquet + Chroma directory on disk while PG rows stay `'READY'` -> reboot app -> assert `storage_state == 'EPHEMERAL_EXPIRED'`, open jobs failed cleanly (`0` retries), `/datasets` and `/jobs/{id}` expose expired state, owner `/chat` returns `410`, and foreign-user `/chat` returns `404`.

### Scenario 12: Shutdown Begins While Native Computation Is Running
1. **Expected behavior:** `SIGTERM` arrives (`E1`, `T+0`) while `profile_dataset()` (`anyio.to_thread` non-daemon `WorkerThread` at `app.py:1039`) or C++/Rust Chroma/NumPy work is running mid-call.
2. **Data consistency guarantees:** Main-thread chained signal handler receives `SIGTERM` (`E1`), calls `loop.call_soon_threadsafe(begin_graceful_drain)` (scheduling callback execution), and delegates to Uvicorn's `handle_exit`. **Two concurrent tracks then proceed without a guaranteed `1..8` linear order:** Track A (`Server.shutdown()` socket close + `--timeout-graceful-shutdown 8` -> `E5` HTTP drain completion) runs concurrently with Track B (`E2` `begin_graceful_drain()` at `T+ε` -> `app.state.shutting_down = True` best-effort `/health 503` -> `E3` worker stops claiming -> `E4` active coroutine yields/completes). `E5` may complete before or after `E4`. Only **after** `E5` (`server.py:311`) does `lifespan.shutdown()` (`E6`) run `asyncio.wait_for(..., timeout=8.0)` and `await close_db()` (`E7`), followed independently by CPython interpreter exit (`E8`).
3. **Recovery mechanism:** Active AnyIO/executor native thread finishes inside remaining Render `~30s` grace window if short; if blocked beyond `30s`, Render platform sends `SIGKILL`, terminating the process unconditionally. Any unyielded job is reclaimed after `120s` PG lease expiry cleanly.
4. **Remaining limitation:** **`asyncio.wait_for()` and task cancellation do NOT terminate running native or AnyIO threads, Uvicorn's graceful shutdown timeout does NOT prove OS process exit within `8s`, and `E7` (`close_db`) + `E8` (OS exit) must be measured independently.** App-layer exit time when native/AnyIO non-daemon threads block remains **`UNVERIFIED` / platform `SIGKILL`-bounded (`SD-17`)** because CPython `_python_exit()` (`threading._shutdown()`) waits unconditionally for non-daemon threads (`[VERIFIED RUNTIME FACT]`). Non-signal ASGI/`TestClient` lifespans trigger `lifespan` sequential drain only and cannot verify OS signal handling or process exit.
5. **Required verification test (`PLANNED — NOT EXECUTED`):** **Real Uvicorn subprocess** system test (`TestClient` alone is insufficient) across active-worker/idle-HTTP, slow-HTTP-stream, and blocked AnyIO `profile_dataset()` profiles -> send `SIGTERM` -> record monotonic timestamps (`T+ms`) capturing all 8 independent shutdown events (`E1..E8`) with legitimate concurrent overlap (`Correction D`) and platform `SIGKILL` escalation.

### Scenario 13: A Zero-Chunk Dataset Reaches the Readiness Workflow
1. **Expected behavior:** User uploads a valid CSV/dataset that produces `0` text chunks (`empty DataFrame` or all rows exceed `TokenRowChunker` `max_tokens=600`).
2. **Data consistency guarantees:** Verification Contract explicitly recognizes `len(chunks) == 0` as a valid non-vector state: commits `ProcessingJob.status = 'completed'`, `Dataset.indexing_status = 'READY'`, `Dataset.active_vector_version = NULL` inside fenced PG TX without throwing `count != len(chunks)`.
3. **Recovery mechanism:** Downstream `/chat` and `/datasets` check `active_vector_version`: deterministic SQL/Pandas analytics proceed normally while RAG retrieval skips empty vector index without `404` or `409` errors.
4. **Remaining limitation:** No semantic citation chunks exist for `0`-chunk datasets (expected behavior; deterministic schema/summary answers still work).
5. **Required verification test (`PLANNED`):** Integration test uploading header-only / single-oversized-row CSV -> verify `ProcessingJob == 'completed'`, `Dataset.indexing_status == 'READY'`, `active_vector_version IS NULL`, and `/chat` succeeds without Chroma query errors.

### Scenario 14: A Legacy Route Triggers Ingestion Outside the New Job Ownership Mechanism
1. **Expected behavior:** Any production caller attempting to invoke legacy `api/upload.py`, `api/chat.py`, `api/filter.py`, or `api/index.py` when `APP_ENV == "production"` or `DATABASE_URL` is configured.
2. **Data consistency guarantees:** Fail-closed guard blocks execution immediately with HTTP **`410 Gone` / `503 Service Unavailable`** before `api/upload.py` can hardcode `user_id="11111111-1111-1111-1111-111111111111"`, bypass PG, or spawn untracked `BackgroundTasks`. Non-production offline unit harnesses (`test_deployment_architecture.py`, `test_serverless_lifecycle.py`) continue passing untouched when `DATABASE_URL` is absent.
3. **Recovery mechanism:** Zero bypass state created; legitimate `/api/*` production traffic routes solely through `frontend/vercel.json` -> `backend/app.py` (`JobQueueService`).
4. **Remaining limitation:** None once fail-closed env/DB check is enforced and tested.
5. **Required verification test (`PLANNED`):** Test setting `APP_ENV=production` / `DATABASE_URL` against `api/index.py` asserting HTTP `410/503` and zero background task enqueues, alongside running existing `test_deployment_architecture.py` & `test_serverless_lifecycle.py` unchanged.

---

## 12. Security and Tenant Isolation

| Security Boundary | Baseline Risk (`[VERIFIED SOURCE FACT]`) | Locked Mitigation in Step 1 |
|---|---|---|
| **Multi-Tenant Chroma Isolation** | `ChromaVectorStore.add_chunks()` calls `delete_collection()` on dimension mismatch (`vector_store.py:140`), potentially wiping all tenants; `search()` omits `vector_version` and runs unlocked (`174`). | Remove `delete_collection()` reset hazard; acquire `self._lock` on all reads/writes; filter queries strictly via `{"$and": [{"dataset_id": ds}, {"user_id": str(user_id)}, {"vector_version": active_ver}]}` + verify 100% owner match in Verification Contract. |
| **PostgreSQL Ownership, `/jobs/{job_id}` & Deletion Race** | `delete_dataset()` (`app.py:1085-1125`) deletes disk/vectors before PG TX without fencing active ingestion; `ProcessingJob.user_id` is `nullable=True` (`core.py:237`) and `GET /jobs/{job_id}` (`app.py:1148-1155`) does not join `Dataset.user_id`; hardcoded UUID in `api/*.py`. | Lock `LockNamespace.DATASET (2001)` -> verify owner `user_id` -> commit PG delete (`CASCADE` + tombstone, immediate logical invisibility & cache eviction) -> enforce all 5 worker fencing gates (`G1–G5`, zero resurrection) -> best-effort disk/vector purge + eventual bounded orphan scrubber with retry on failure. Keep `user_id` `nullable=True` in `0005` schema DDL for legacy expand-safety while failing closed on `user_id=None` in `JobQueueService.enqueue_job()` (`Step 2`), `vector_rebuild` (`Step 6`), and `/upload` (`Step 7`), join `Dataset.user_id` in `GET /jobs/{job_id}`, preserve `404` non-disclosure for non-owners (restrict `410` `EPHEMERAL_EXPIRED` strictly to verified owners). Fail-close legacy `api/` in prod (`410/503`). |
| **Prompt Context Cache Isolation** | `_context_cache` (`api_helpers.py:510-565`) uses `{user_id}:{dataset_id}` without version. | Upgrade key to `f"{user_id}:{dataset_id}:{active_vector_version or 'none'}"`, preserving tenant scoping while preventing cross-version prompt leakage. |
| **Immutable Parquet Path Safety** | Repeated rewrites of Parquet in `DatasetManager` during status transitions (`1107-1122`). | Restrict Parquet write to single validated atomic registration (`temp -> os.replace`) with existing UUID path canonicalization; never rewrite `.parquet` during worker status transitions. |

---

## 13. Operational Limitations & Residual Risks (Explicit Disclosure)

Under Architecture Selection **Rule E**, Step 1 closes honestly by disclosing every constraint that **cannot** be eliminated without out-of-scope upgrades:

1. **No Pure-Python Hard Process Exit Guarantee Under Stuck Native/AnyIO Threads (`SD-17` Limitation):** `get_dataset_profile()` (`app.py:1039`, `run_in_threadpool`) and `ModelReconcilerWorker` `asyncio.to_thread` calls use non-daemon threads (`[VERIFIED RUNTIME FACT]`). `asyncio.wait_for()` and task cancellation do not stop underlying thread operations, Uvicorn's `--timeout-graceful-shutdown 8` does not prove OS process exit within `8s`, and `E7` (`close_db()`) + `E8` (OS exit) must be measured independently. Under blocked native/AnyIO threads, real-process Uvicorn verification is required and Render's `~30s` `SIGKILL` enforces the outer bound.
2. **ChromaDB 1.5.9 Binary HNSW Crash Consistency (`[UNVERIFIED RISK]`):** SQLite WAL and HNSW binary files (`index_metadata.pickle`, `.bin`) lack cross-store atomic commit. Process-isolated startup probing prevents API crash-loops, and the planned `50`-run (`10 × 5` points; `25` deterministic + `25` seeded-jitter) `SIGKILL` experiment (`PLANNED, NOT EXECUTED`) is a bounded empirical check (not exhaustive proof against every possible ChromaDB corruption mode); residual durability risk outside tested patterns remains even after Step 9.
3. **At-Least-Once Gemini Execution Overlap:** Lease loss + retry guarantees DB/vector state consistency (`claim_epoch` + `staged_vector_version`), **not** zero duplicate Gemini API token billing during rare mid-batch lease splits.
4. **Render Free Tier Volatility (`plan: free`, `$0/mo` — Approved `D1`):** Under Render Free, container restarts, redeployments, crashes, and 15-minute idle spin-downs wipe `./dataset_storage` and `./chroma_db` completely. Missing files **cannot** be reconstructed automatically without external object/volume storage; affected datasets transition deterministically to `EPHEMERAL_EXPIRED` (owner HTTP `410` + UI re-upload guidance, never fake `"READY"`).
5. **Strict `512MB` Container Memory Ceiling (`Render Free`):** Render Free enforces a single `512MB` cgroup limit across API + cooperative worker + embedded Chroma; very large concurrent uploads (`>> 50MB`) or heavier Step 2 ML workloads may later require upgrading beyond Free RAM.
6. **Target Python `3.13.5` Native Wheel Parity (`[UNVERIFIED RISK]`):** Local workspace runs Python `3.12`, whereas `render.yaml:15` pins `"3.13.5"`; wheel compatibility & signal shutdown telemetry must pass verification on `3.13.5`.

---

## 14. Deliverable E: Authoritative Acceptance Criteria (`SD-01`–`SD-18` & `ARC-01`–`ARC-14`)

> **Governance Compliance Notice:**
> - **ZERO tests were executed in this read-only session.**
> - Allowed `Current Status` values are strictly: **`PASS`**, **`FAIL`**, **`PASS WITH LIMITATIONS`**, or **`UNVERIFIED`**. *(Historical `OPEN` criteria from prior audits map accurately to `UNVERIFIED` because target runtime/fault-injection verification has not been executed.)*
> - All 18 canonical **`SD-01..SD-18`** definitions are preserved **verbatim** from canonical closure history; **`ARC-01..ARC-14`** cover the newly introduced Step 1 remediation requirements.

### 14.1 Canonical `SD-01` Through `SD-18` Matrix

| ID | Canonical Requirement *(Preserved Verbatim)* | Verification Method *(Planned Post-Approval)* | Expected Evidence | Current Status | Execution State |
|---|---|---|---|---|---|
| **`SD-01`** | ML training compute thread lifecycle (`PredictiveEngine` pure compute thread behavior) | Inspect pure-compute boundary; future Step 2 thread-isolation test | Confirms ML compute holds no DB/disk locks; native cancellation remains C-bounded | **`PASS WITH LIMITATIONS`** | Code Audited *(Step 2 unimplemented)* |
| **`SD-02`** | Worker shutdown timeout and job release | Integration/system `SIGTERM` test under `IngestionWorkerService` load | Worker exits cooperative loop `<= 8s`; job returned to `pending` with refunded `attempt_count` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`SD-03`** | Complete process shutdown time bound | Real Uvicorn subprocess system test (`TestClient` alone insufficient) sending `SIGTERM` across idle-HTTP, slow-HTTP, and active-worker load, measuring independent timestamps for all 8 shutdown events (`E1..E8`) | Signal (`E1`, `T+0`) schedules `E2` (`T+ε`) drain callback; Track B (`E2->E3->E4` worker yield) and Track A (`E5` HTTP `8s` drain) overlap without fixed `1..8` linear order (`E5` may precede or follow `E4`); strictly post-`E5` lifespan cleanup (`E6`, `8.0s` `wait_for`) + independent DB disposal (`E7`) + independent PID exit (`E8`); AnyIO/native threads remain platform `SIGKILL`-bounded (`asyncio.wait_for` & Uvicorn timeout do not prove thread/OS exit) | **`FAIL`** | Audited *(No `--timeout-graceful-shutdown`, signal hook, or lifespan timeout today)* |
| **`SD-04`** | Compute permit release safety | Excluded from Step 1; verified in **Mission 03 Step 2** (`ComputePermitPool`) | Deferred explicitly out of Step 1 scope | **`UNVERIFIED`** | `DEFERRED TO STEP 2` |
| **`SD-05`** | Cleanup idempotency & reconciler background task cancellation | Inspect + fault-inject `reconciler.py` retry across partial tombstones + `SIGTERM` | All tombstone flags remain idempotent; `stop_event` blocks new `to_thread` dispatch; short PG TXs only | **`PASS WITH LIMITATIONS`** | Audited *(Short-TX refactor planned)* |
| **`SD-06`** | Database engine disposal & connection lifecycle | Shutdown pool inspection + `datalens_test` connection count check | `close_db()` calls `engine.dispose()` closing idle sockets cleanly; checked-out active connections drain briefly | **`PASS WITH LIMITATIONS`** | Audited *(Pool caps planned in Step 7)* |
| **`SD-07`** | Watchdog and stale job recovery | Multi-worker `datalens_test` expired-lease test (`120s` TTL, boot & `30s` sweeper) | `SKIP LOCKED` sweeper reclaims `lease_timeout_at < NOW()` once without double-incrementing `attempt_count` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`SD-08`** | Ingestion BackgroundTasks draining | Code diff + `/upload` integration test checking PG queue claim & removal of `background_tasks.add_task` | Zero `ingestion_pipeline` calls in Starlette `BackgroundTasks`; durable PG queue claims & drains cleanly | **`FAIL`** | Audited *(`app.py:384-391` still uses `BackgroundTasks`)* |
| **`SD-09`** | Persistent storage crash recovery (PG WAL, Parquet atomic swap, Chroma HNSW) | Parquet temp->replace inspection + isolated probe + bounded 50-run (`10 × 5`, `25` deterministic + `25` seeded-jitter) `SIGKILL` HNSW harness (`test_chroma_crash.py`) | PG & Parquet atomic replace verified by inspection; Chroma HNSW `SIGKILL` recovery (`50/50` targeted hits, 6 invariants, artifact preservation on fail) empirically tested (`PLANNED — NOT EXECUTED`) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`SD-10`** | Multi-process / single-worker safety (`--workers 1` & advisory locks) | Inspect `render.yaml`, `LockHelper`, `ChromaVectorStore._lock` + concurrent API test | `--workers 1` preserved; advisory `LockNS 2001` & Chroma `_lock` prevent concurrent writer corruption | **`PASS WITH LIMITATIONS`** | Audited *(Chroma read lock gap fixed in Step 4)* |
| **`SD-11`** | Shutdown behavior & exit blocker termination | Audit + real Uvicorn subprocess test capturing concurrent `E1..E8` timestamps (`E1` signal -> `E2` callback / best-effort `/health 503`, `E3/E4` worker yield concurrent with `E5` `8s` HTTP drain, post-`E5` `E6` `8.0s` `wait_for`, independent `E7` `close_db` & `E8` PID exit / AnyIO thread behavior) | Concurrent Track A/B + post-drain lifespan + sequential ASGI fallback verified; confirms `asyncio.wait_for` does not kill native threads and OS `SIGKILL` bounds blocked threads | **`FAIL`** | Audited *(Zero shutdown coordination today)* |
| **`SD-12`** | No coroutine timeout misrepresented as thread termination | Architecture & doc audit across baseline & code comments | Zero false claims that `asyncio.wait_for` kills running Python/native threads | **`PASS`** | Verified in Architecture |
| **`SD-13`** | Dedicated `ThreadPoolExecutor` not treated as exit join solution | Architecture & runtime audit (`anyio`, CPython `_python_exit()`) | Explicitly recognizes all non-daemon pools join at interpreter exit unless run in killed child OS process | **`PASS`** | Verified in Runtime & Baseline |
| **`SD-14`** | Reconciler operations have justified cancellation / recovery strategy | Code review + crash-retry test on `ModelReconcilerWorker` short TXs | Idempotent step flags survive mid-cleanup kill; long disk/Chroma `to_thread` calls hold zero open PG transactions | **`PASS WITH LIMITATIONS`** | Audited *(Short-TX fix in Step 5)* |
| **`SD-15`** | Uvicorn drain, lifespan, and interpreter evaluated independently | Runtime inspection of `uvicorn/server.py`, `uvicorn/lifespan/on.py`, `anyio/_asyncio.py` | Independent timing/behavior verified across all 7 shutdown layers | **`PASS`** | Verified in `.venv` Source |
| **`SD-16`** | Proposed worker and watchdog behaviors classified | Architecture table distinguishing verified baseline vs proposed target vs unverified runtime behavior | Epistemic classification applied across every worker & sweeper guarantee | **`PASS`** | Verified in Baseline |
| **`SD-17`** | Process exit guarantee fully supported or explicitly marked `UNVERIFIED` | Baseline & test audit confirming no false `<= 20s` app-layer exit claim | Native/AnyIO thread tail explicitly labeled `UNVERIFIED` at app layer / `30s` Render `SIGKILL`-bounded | **`PASS WITH LIMITATIONS`** | Verified in Baseline |
| **`SD-18`** | Forced termination does not create unrecoverable persistent state | `SIGKILL` fault-injection test during vector staging, verification, activation & deletion | Live `'v1'` never deleted pre-activation; crashed `'v2'` scrubbed; stuck `'PROCESSING'` reclaimed via lease | **`FAIL`** | Audited *(`ingestion_pipeline.py:102` still deletes `'v1'` pre-insert today)* |

### 14.2 Architecture Remediation Criteria (`ARC-01` Through `ARC-14`)

*(All `ARC-*` criteria are **`UNVERIFIED`** / `PLANNED (NOT EXECUTED)` until implemented per Roadmap Steps 1–9.)*

| ID | Requirement | Verification Method *(Planned)* | Expected Evidence | Current Status | Execution State |
|---|---|---|---|---|---|
| **`ARC-01`** | Monotonic Fencing Tokens (`claim_epoch`) | PG barrier race test (`Worker A e=1` vs `Worker B e=2`) | Stale commit returns `rowcount == 0`, rolls back cleanly, never mutates `datasets` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-02`** | Authoritative PG Queue, Strict FIFO Claim Ordering (`Option 2`), `0005` Pre-Migration Audit, Retry Backoff (`max_attempts = 4`), `/upload` `job_id` & Hardened `GET /jobs/{job_id}` | Integration test on `0005` duplicate active-job audit (`no duplicates`, `pending`-supersede vs `processing` fail-closed, `completed`/`failed` preservation, mixed active/historical, atomic rollback), `SKIP LOCKED` deterministic `ORDER BY created_at ASC, id ASC` tie-breaking, `30s/60s/120s` backoff across 4 total attempts, `JobQueueService.enqueue_job()` `user_id=None` rejection, `POST /upload`, `GET /jobs/{job_id}` (owner vs cross-tenant `404` & legacy `NULL` owner rejection) | `0005` runs grouped `(dataset_id, job_type)` pre-migration audit atomically inside `env.py`'s single TX, keeps legacy `user_id` nullable in DDL, preserves historical rows, and rejects unresolvable `'processing'` duplicates; `claim_next_job()` enforces strict FIFO (`created_at ASC, id ASC`) with no priority column; `JobQueueService.enqueue_job`, `vector_rebuild`, and `/upload` fail closed on `user_id=None`; `POST /upload` adds `job_id`; `GET /jobs/{id}` joins `Dataset`, enforces non-null owner (`404` on foreign/`NULL`), serializes `dataset_id` as `str`, exposes `completed_at` & attempt/storage fields; retries wait `30s/60s/120s` and fail after Attempt 4 | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-03`** | Zero Parquet Rewrites on Status Updates & Unified PG Reads | Filesystem mtime/inode check + API test (`GET /datasets`, `/chat`) | `.parquet` untouched during status transitions; missing `.meta.json` never fakes `"READY"` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-04`** | Version-Salted Chroma Physical IDs | Unit & integration test chunking/staging `'v2'` over live `'v1'` | Physical IDs formatted `{version}:{logical_id}`; `CitationBuilder` preserves logical `chunk_id`; `'v1'` chunk count 100% preserved | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-05`** | Strict Staging Verification Contract & `0`-Chunk Handling | Unit + integration tests (partial upsert, bad dim, wrong owner, empty CSV) | Partial/corrupt staging blocked from PG commit; `0`-chunk completes cleanly as `READY` + `active_vector_version=NULL` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-06`** | Fenced PG Pointer Activation, Version-Filtered Locked Search & Versioned Cache | Integration test querying before/after activation & checking `_context_cache` | Search locks `_lock`, filters `(dataset_id, user_id, active_vector_version)`, cache keys include `active_vector_version` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-07`** | Deletion-vs-Ingestion 5-Gate Fencing, Immediate Logical Invisibility & Eventual Orphan Scrubber | Deterministic barrier test (`test_delete_during_active_ingestion_never_resurrects`) pausing worker at G1 (pre-batch), G2 (pre-upsert + post-G2 race), mid-in-flight Gemini/Chroma call, and pre-G3 activation + `EPHEMERAL_EXPIRED` delete + Reconciler failure/retry test | PG-first ownership check under `LockNS 2001` serializes deletion & cascade commit (`EPHEMERAL_EXPIRED` deletes cleanly); PG commit + versioned cache eviction make deleted versions immediately `404`/search-invisible; all 5 gates (`G1–G5`) guard pre-write/batch entry and prevent stale activation/job completion/dataset resurrection (explicitly noting G2 PG check is non-atomic with external `collection.upsert()`); Reconciler performs eventual idempotent cleanup across post-delete stragglers, purge failures, retries, deleted PG datasets, and unlinked staged versions past `>= 5m` grace (`staged_at` / `first_seen_unlinked_at`) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-08`** | Non-Blocking Event-Loop RAG Retrieval | Concurrent load test running `generate_chat_response_async` + `/health` latency SLA | `/health` stays `< 200ms` during slow mocked `GeminiEmbeddingService` (`httpx.AsyncClient`) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-09`** | Process-Isolated Chroma Preflight Probe | Boot test feeding corrupt `index_metadata.pickle` / `SIGSEGV` simulator to subprocess probe | Child exits non-zero; parent API still boots HTTP `200`, quarantines safely, marks `EPHEMERAL_EXPIRED` (Parquet missing) or `REBUILD_REQUIRED` (live Parquet intact) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-10`** | Render Free Storage Reconciliation, `410` Contract & Expired UI UX | Wipe disk vs wipe Chroma-only boot integration tests + API/UI verification | Missing Parquet sets `EPHEMERAL_EXPIRED` (`0` retries), owner queries return `410` (non-owner `404`), UI shows re-upload banner; live Parquet + corrupt Chroma triggers `vector_rebuild` (requiring valid `dataset.user_id`) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-11`** | Shared PG Pool (`DB_POOL_SIZE=6`, `DB_MAX_OVERFLOW=6`, `DB_POOL_TIMEOUT=5`) + Chained Signal Shutdown (`E1..E8` Concurrent Tracks) | Gate 0 `max_connections` budget check + `25`-req saturation test + real Uvicorn subprocess `SIGTERM` test (`TestClient` insufficient) capturing monotonic `T+ms` timestamps for all 8 independent events (`E1..E8`) | Zero pool starvation / `LockOrderViolationError`; signal (`E1`) triggers concurrent `Track B` (`E2` callback/`/health 503` -> `E3` stop claim -> `E4` worker yield) and `Track A` (`E5` `8s` HTTP drain, allowing `E5 < E4` or `E4 < E5`), followed strictly by `E6` lifespan + independent `E7` (`close_db`) + independent `E8` (PID exit) | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-12`** | Legacy `api/` Fail-Closed Production Guard & Test Compatibility | Execute existing `test_deployment_architecture.py` & `test_serverless_lifecycle.py` + `APP_ENV=production` probe | Existing regression tests stay green; production env / `DATABASE_URL` rejects `api/*` with `410/503` | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-13`** | Python `3.13.5` Runtime & Native Wheel Parity (`render.yaml`) | Docker/CI smoke build & test run on `python:3.13.5-slim` | `pyarrow`, `chromadb 1.5.9`, `hnswlib`, `tiktoken`, `uvicorn` import & pass preflight/signal-shutdown checks | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |
| **`ARC-14`** | Bounded `50`-Run `SIGKILL` Chroma `RustBindingsAPI` Experiment | Planned `50`-run subprocess `SIGKILL` experiment (`test_chroma_crash.py`: `10` runs × `5` points; `5` deterministic + `5` seeded-jitter per point) with immutable seed manifest & failure artifact quarantine | Empirical observation log recorded (`50/50` targeted runs passing all 6 invariants, `0` `FAIL`, `0` unresolved `INCONCLUSIVE`, corrupt-state artifacts preserved on fail); bounded evidence only — not proof against all possible corruption modes | **`UNVERIFIED`** | `PLANNED (NOT EXECUTED)` |

---

## 15. SDLC & STLC Compliance Plan & Final Closure Verdict

### 15.1 Seven-Phase SDLC Completion Plan

1. **Requirements Analysis:** Completed & locked — remediates shutdown hangs, stuck `PROCESSING` jobs, vector wipe-before-upsert, sync event-loop blocking, Parquet status rewrites, `/jobs/{job_id}` gaps, and Render Free `EPHEMERAL_EXPIRED` UX.
2. **Architecture & System Design:** Completed & locked across **all `D1–D6`** (**D1 user-approved as Render Free, `$0/month`**).
3. **Detailed Component Design:** Locked SQL schemas (`0005`), `max_attempts = 4` (`30s/60s/120s`), main-thread chained signal shutdown hook + `lifespan` wait bound, `GET /jobs/{job_id}` hardening/extension, Verification Contract, `_context_cache` key format, Reconciler orphan scrubber, preflight subprocess contract, owner `410` / UI re-upload contract, and fail-closed `api/` guard.
4. **Implementation Planning:** Completed in companion deliverable [`mission03_step1_implementation_roadmap.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_implementation_roadmap.md) (`Gate 0 + Steps 1–9`).
5. **Verification Planning:** Mapped 1:1 per Roadmap step (`unit -> datalens_test integration -> SIGTERM/SIGKILL/512MB system -> SD/ARC acceptance`), strictly non-executed in this session.
6. **Deployment Planning:** Bounded pool config, `--timeout-graceful-shutdown 8`, retained `plan: free` (`./dataset_storage`, `./chroma_db`) in `render.yaml`, Python `3.13.5` Docker check, and `DEPLOYMENT_ARCHITECTURE.md` alignment.
7. **Maintenance & Recovery Planning:** Boot reconciliation telemetry, Reconciler periodic (`30s` sweeper + orphan vector scrubber), and operational guidance for `EPHEMERAL_EXPIRED` user re-upload.

### 15.2 Seven-Phase STLC Plan *(Planning Only — NOT EXECUTED)*

1. **Requirement Analysis:** Every testable invariant mapped explicitly to `SD-01..SD-18` and `ARC-01..ARC-14` (`Section 14`) and Adversarial Scenarios `1–14` (`Section 11`).
2. **Test Planning:** Test pyramid defined without modifying production `datalens_dev`: SQLite/mocked fast unit layer, dedicated `datalens_test` PostgreSQL integration layer, Docker `512MB` + `SIGKILL` chaos system layer, and full regression gate.
3. **Test Case Development:** Planned per Roadmap Steps 1–9 (chunker physical ID tests, `claim_epoch` barrier races, `SKIP LOCKED` sweeper concurrency, async Gemini mock timeout tests, preflight subprocess `SIGSEGV` mock, 50-run `test_chroma_crash.py`, `api/` `410/503` guard tests).
4. **Test Environment Setup:** Verify isolated `datalens_test` PostgreSQL schema cleanly before running any integration test (never touching `datalens_dev` or `mohamedalaa.eng@gmail.com`); stage disposable temp directories for Parquet & Chroma crash runs and a `python:3.13.5` `--memory=512m` Docker harness.
5. **Test Execution:** **NOT EXECUTED** in this read-only session. Executed incrementally step-by-step post-approval (`Steps 1 -> 9`) with strict zero-skip policy.
6. **Defect Reporting & Retesting:** Any failure in Steps 1–9 or Step 9 `50`-run (`10 × 5`) `SIGKILL` chaos testing halts progression to Mission 03 Step 2 (`ComputePermitPool`), logs root cause, preserves `FAIL` artifacts under `test_artifacts/chroma_crash_failures/<run_id>/`, fixes locally, and re-runs full affected regression slice.
7. **Test Cycle Closure:** Requires verified test pass logs across `ARC-01..ARC-14`, zero unresolved blockers on `SD-01..SD-18` (with honest `PASS WITH LIMITATIONS` documented for native C-thread tail `SD-17`), clean `git diff --check`, and explicit user acceptance.

---

### 15.3 Closure Status Distinction & Documentation Review Checklist

> **Two Distinct Closure Gates:**
> - **Architecture Documentation Closure — COMPLETE (Ready for Review):** Decisions `D1–D6`, state machines, failure handling, connection-budget parameters, acceptance criteria (`SD-01..SD-18`, `ARC-01..ARC-14`), and implementation order are documented and internally consistent.
> - **Implementation and Verification Closure — INCOMPLETE:** Application code, migrations, and verification remain unimplemented/unverified (`SD-03`, `SD-08`, `SD-11`, `SD-18` remain **`FAIL`**; `SD-02`, `SD-04`, `SD-07`, `SD-09` and `ARC-01..ARC-14` remain **`UNVERIFIED`** / `PLANNED`). Implementation closure requires executing Roadmap Steps 1–9 and independently verifying all acceptance criteria.

| # | Documentation Review Requirement | Documentation Status | Reference |
|---|---|---|---|
| 1 | `D1–D6` each have one decisive recommended architecture | **DOCUMENTED** | Section 3 (`D1–D6`) |
| 2 | Component responsibilities are unambiguous | **DOCUMENTED** | Section 4.1 |
| 3 | Job ownership & `claim_epoch` fencing defined | **DOCUMENTED** | Section 6 (`D3`) |
| 4 | Shutdown (`E1..E8` concurrent tracks, partial-order bounds) & thread limits defined honestly | **DOCUMENTED** | Section 5 (`5.1–5.4`) |
| 5 | Ingestion state machines, `max_attempts=4` retry cadence & `/jobs/{job_id}` contract defined | **DOCUMENTED** | Sections 6.3, 7 (`D3`, `D4`) |
| 6 | Versioned vector staging, Verification Contract, 5-gate deletion semantics & eventual scrubber defined | **DOCUMENTED** | Section 8 (`D5`) |
| 7 | Persistence, Chroma HNSW residual risks, and Render Free `$0/mo` ephemeral limitations explicit | **DOCUMENTED** | Sections 8.5, 9, 13 |
| 8 | Legacy `api/` compatibility & fail-closed production guard addressed | **DOCUMENTED** | Section 10.3 (`D6`) |
| 9 | Implementation dependencies ordered without starting code | **DOCUMENTED** | Companion `mission03_step1_implementation_roadmap.md` |
| 10 | Canonical `SD-01..SD-18` + `ARC-01..ARC-14` preserved with honest `FAIL`/`UNVERIFIED` statuses | **DOCUMENTED** | Section 14 |
| 11 | Approved `D1` decision (`Render Free, $0/mo`) & `D2–D6` lock recorded cleanly | **DOCUMENTED** | Record below (`D1–D6` locked) |
| 12 | Cross-document architectural contradictions resolved; runtime defects (`SD-03/08/11/18`) remain open pending Steps 1–9 | **DOCUMENTED** | Sections 11, 14, 15.3 |

---

### Approved `D1` Confirmation Record (`D1–D6` Fully Locked)

- **User-Approved Infrastructure Choice (`D1`):** **Render Free (`plan: free`, `$0/month`, ephemeral `./dataset_storage` + `./chroma_db`)**.
  - **Rejected Paid Alternative:** Render Starter + 1GB Persistent Disk `/data` (`~$7.25/month`).
  - **Accepted Operational Consequences:** Zero recurring platform cost (`$0/mo`); `512MB` container ceiling; container restarts, redeployments, and 15-minute idle hibernation wipe local disk completely, causing affected datasets to transition deterministically to `EPHEMERAL_EXPIRED` (owner HTTP `410 Gone` + UI re-upload guidance, `0` failed retry loops, zero fake `"READY"` states, and zero cross-restart automatic reconstruction claims).

---

### Explicit Final Architecture Closure Verdict

> ## **VERDICT: `READY WITH EXPLICIT LIMITATIONS`**
>
> - **Architecture Documentation Closure (Complete):** **`D1` (`Render Free, $0/month`)** is approved by the user, and **`D2–D6`** are documented, internally consistent, and aligned across [`mission03_step1_implementation_roadmap.md`](file:///C:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/mission03_step1_implementation_roadmap.md).
> - **Implementation & Verification Closure (Incomplete):** **`SD-03`**, **`SD-08`**, **`SD-11`**, and **`SD-18`** remain **`FAIL`**, and **`ARC-01..ARC-14`** remain **`UNVERIFIED`** / `PLANNED` until Roadmap Steps 1–9 are implemented and independently verified.
> - **Explicit Limitations Disclosed:** Render Free ephemeral storage loss after restarts/deploys/15m hibernation (`EPHEMERAL_EXPIRED` + mandatory user re-upload), shared `512MB` container RAM ceiling, unverified deployed PG `max_connections` budget pending Gate 0, unpreemptible native/AnyIO thread termination bounded by Render `SIGKILL` (`30s`, `SD-17`), and pending Step 9 empirical validation (`ARC-13` Python `3.13.5` parity, `ARC-14` bounded `50`-run `10 × 5` `SIGKILL` Chroma experiment — which tests observed conditions without proving immunity against every possible corruption mode).
> - **Scope Enforcement:** Documentation correction only — zero application code or configuration edits performed; implementation remains stopped prior to **Gate 0 / Step 1** pending execution authorization. **Mission 03 Step 2 (`ComputePermitPool`)** remains out of scope until Step 1 passes Step 9 verification.

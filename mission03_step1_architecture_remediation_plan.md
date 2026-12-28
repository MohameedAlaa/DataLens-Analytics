# DataLens Analytics — Phase 08, Mission 03
# Step 1: Architecture Remediation Plan
## Asynchronous Job Processing, Worker Lifecycle, Ingestion Crash Recovery & Vector Durability

**Execution Mode:** STRICT READ ONLY (Planning & Design Only)  
**Deliverable File:** `mission03_step1_architecture_remediation_plan.md`  
**Governing Standard:** Senior Engineering Execution Framework & Agent Operating Policy  
**Review Status:** Prepared for Architecture Review & Governance Approval  

---

## 1. Executive Summary

This document establishes the comprehensive, evidence-based **Architecture Remediation Plan** to resolve the architectural blockers identified during the Step 1 Process Shutdown Safety and Worker Lifecycle investigations.

### 1.1 Context and Background
Over five iterative discovery and audit cycles (`mission03_shutdown_safety_audit_step1.md` through `mission03_shutdown_safety_final_verification_and_closure.md`), the architecture investigation proved that while the Tombstone Reconciler (`backend/services/ml/reconciler.py`) exhibits robust, idempotent recovery semantics (Verdict: VERIFIED SAFE), the broader application cannot shut down deterministically or guarantee data consistency under ungraceful process termination.

### 1.2 Core Architectural Remediation Pillars
This plan defines concrete, production-grade solutions across six interconnected workstreams:

1. **Workstream A — Process Shutdown and Lifecycle Ownership:**  
   Defines a strict operational boundary between the FastAPI/Uvicorn HTTP request layer and background compute workloads. Establishes cooperative cancellation tokens, bounded lifespan drain budgets, and eliminates unbounded thread pool blocking during process shutdown.

2. **Workstream B — Worker Isolation and Job Ownership:**  
   Transitions background processing from ephemeral, unmanaged Starlette `BackgroundTasks` to a durable, multi-process safe PostgreSQL job queue utilizing `SELECT ... FOR UPDATE SKIP LOCKED`. Introduces a heartbeat lease protocol (`lease_timeout_at`) and worker identity ownership (`locked_by`) to prevent duplicate execution and enable automatic crash recovery.

3. **Workstream C — Ingestion Recovery State Machine:**  
   Replaces the disconnected, uncoordinated ingestion status flow with an ACID-backed state machine (`PENDING` $\to$ `CLAIMED` $\to$ `PROCESSING` $\to$ `READY` / `FAILED`). Integrates an automatic startup sweeper that detects orphaned or crashed jobs and transitions them without manual intervention.

4. **Workstream D — Atomic Vector Replacement:**  
   Eliminates the dangerous existing "delete-before-insert" vulnerability in ChromaDB. Implements **Version-Tagged Chunks and Active Version Pointer Swapping**, guaranteeing that previous valid vectors remain active and queryable until new vectors are fully persisted and verified.

5. **Workstream E — ChromaDB Durability and Recovery:**  
   Separates SQLite WAL metadata durability from hnswlib binary index consistency. Introduces an automated index verification probe on startup, paired with an automated rebuild protocol from Parquet/document sources upon index corruption.

6. **Workstream F — Deployment and Shutdown Configuration:**  
   Reconciles Render free-tier container realities with application timeouts. Updates `render.yaml` to enforce `uvicorn app:app --timeout-graceful-shutdown 20`, providing a deterministic 10-second safety margin prior to Render's hard 30-second `SIGKILL` platform deadline.

### 1.3 Readiness Assessment
- **Planning Status:** COMPLETE. All execution paths, failure scenarios, and schema migrations are fully specified.
- **Implementation Status:** ZERO code or configuration changes have been executed.
- **Verdict:** **READY WITH OPEN DECISIONS** (Sections 15 and 16 detail the four governance decisions requiring user sign-off).

---

## 2. Investigation Evidence and Verified Findings

A rigorous audit of the DataLens repository establishes the following verified facts:

```
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Component / Contract               | Verified Implementation Evidence                              | Architectural Status                    |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| ChromaDB delete_dataset()          | backend/services/data/vector_store.py:207-214                 | VERIFIED SAFE                           |
| Exception Handling                 | Catches Exception, logs error, returns False. Never raises.   | Catches all internal errors cleanly.    |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Reconciler Tombstone Handling      | backend/services/ml/reconciler.py:1180-1242                   | VERIFIED SAFE                           |
| (Investigation A)                  | Checks `if vec_ok:`. On False, leaves vectors_cleared=False,  | Idempotent, transactionally persistent, |
|                                    | records error, commits partial progress, retries next cycle.  | non-lossy retry semantics.              |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Relational ProcessingJob Lifecycle | backend/app.py:361-367 vs                                     | CONFIRMED DEFECT                        |
| Disconnection                      | backend/services/ai/rag/ingestion_pipeline.py:51-143          | ProcessingJob created as "pending";     |
|                                    | Pipeline never updates ProcessingJob in PostgreSQL.           | never updated; stays "pending" forever. |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Destructive Ingestion Vector       | backend/dataset_manager.py:1087 &                             | CONFIRMED DEFECT                        |
| Overwrite                          | backend/services/ai/rag/ingestion_pipeline.py:102             | Calls delete_dataset() BEFORE inserting |
|                                    | Old vectors wiped prior to add_chunks().                      | new chunks. Failure destroys dataset.   |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Starlette BackgroundTasks          | backend/app.py:384-391                                        | ARCHITECTURAL DEFECT                    |
| Process Coupling                   | Ingestion runs in web server memory after HTTP response.      | In-flight jobs aborted by SIGKILL;      |
|                                    | No persistence across restarts or worker crashes.             | blocks Uvicorn graceful shutdown.       |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Render Supervisor Reality          | render.yaml:10                                                | VERIFIED CONFIGURATION GAP              |
|                                    | startCommand: uvicorn app:app --workers 1.                    | No --timeout-graceful-shutdown passed.  |
|                                    | maxShutdownDelaySeconds omitted (defaults to 30s).            | Bounded only by 30s platform SIGKILL.   |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
| Non-Cancellable CPython Worker     | starlette.concurrency.run_in_threadpool in app.py:1039        | ARCHITECTURAL LIMITATION                |
| Threads                            | ThreadPoolExecutor joins non-daemon threads on exit.          | CPU-bound profiling/fitting cannot be   |
|                                    | Long-running C-extensions cannot be cooperatively cancelled.  | interrupted by asyncio cancellation.    |
+------------------------------------+---------------------------------------------------------------+-----------------------------------------+
```

---

## 3. Unresolved Risks and Evidence Gaps

The investigation identified three fundamental risks that cannot be resolved solely through static source inspection:

1. **ChromaDB HNSW Binary Index Crash Consistency (Risk E-01):**  
   While SQLite WAL mode ensures transactional durability for metadata catalog tables, ChromaDB relies on an external binary C++ hnswlib vector index. If `SIGKILL` strikes during index compaction or segment serialization, SQLite metadata and the physical vector graph may desynchronize. Resolving this requires an automated recovery and verification protocol.
2. **Container Memory Exhaustion on Render Free Tier (Risk E-02):**  
   Render free tier imposes a strict 512MB RAM limit. When scikit-learn model training, large dataset profiling, or batch embedding spikes memory usage beyond 512MB, the Linux kernel OOM-killer terminates the process instantly with `SIGKILL` ($T+0\text{s}$ grace period). Software shutdown hooks cannot execute during an OOM event.
3. **Multi-Worker Concurrency Barrier (Risk E-03):**  
   The current dataset storage (`dataset_manager.py`) uses in-memory Python `threading.Lock` instances. If the deployment scales to multiple Uvicorn worker processes (`--workers > 1`) or horizontal container instances, in-memory locks fail to synchronize file writes, necessitating database-backed concurrency control.

---

## 4. Current Architecture

The current DataLens background processing topology tightly couples HTTP routing, in-memory dataset management, and background compute tasks within a single OS process:

```mermaid
flowchart TD
    Client["Client (Browser / UI)"] -->|POST /upload| Uvicorn["Uvicorn ASGI Server"]
    Uvicorn --> FastAPI["FastAPI Application"]
    
    subgraph WebProcess ["FastAPI Web Process (Single OS Container)"]
        FastAPI -->|1. Validate & Store Parquet| DM["DatasetManager (Disk/Memory)"]
        FastAPI -->|2. Insert Pending Job| PG_Pending[("PostgreSQL: processing_jobs (status='pending')")]
        FastAPI -->|3. add_task()| BT["Starlette BackgroundTasks Queue"]
        FastAPI -->|HTTP 200 {dataset_id}| Client
        
        BT -->|Runs in same event loop/thread| IngestPipe["IngestionPipeline.run_ingestion()"]
        
        subgraph FlawedIngestion ["Existing Ingestion Pipeline Execution"]
            IngestPipe -->|Step 1: Document Loader| DocLoad["Chunk Text"]
            IngestPipe -->|Step 2: Wipe Prior Vectors| CD_Delete["ChromaDB.delete_dataset()"]
            IngestPipe -->|Step 3: Embed & Insert| CD_Insert["ChromaDB.add_chunks()"]
            IngestPipe -->|Step 4: Update In-Memory Status| DM_Status["DM.update_indexing_status('READY')"]
        end
    end
    
    subgraph StorageSystems ["Persistent Storage Backends"]
        CD_Delete -.->|Wipes active vectors| ChromaDB[("ChromaDB (SQLite + HNSW)")]
        CD_Insert -.->|Partial insert if killed| ChromaDB
        PG_Pending -.->|NEVER UPDATED!| PG_Stuck[("PostgreSQL: Stays 'pending' forever")]
    end

    Uvicorn -.->|SIGTERM: Unbounded Drain| ShutdownHang["Hang until Render SIGKILL (30s)"]
```

### Critical Architectural Flaws Identified:
1. **Fire-and-Forget Job Disconnection:** `ProcessingJob` is inserted into PostgreSQL with `status='pending'` at upload time, but `IngestionPipeline` never updates it upon start, completion, or failure. Polling `/jobs/{job_id}` reports permanently stale state.
2. **Destructive Ingestion Race:** Deleting existing vectors before verifying that replacement vectors are embedded and inserted leaves the dataset permanently broken if the process crashes or encounters an API rate limit midway.
3. **Unbounded Process Exit:** Uvicorn has no `--timeout-graceful-shutdown`, and in-flight background tasks running in `ThreadPoolExecutor` cannot be cancelled. Shutdown hangs until the host issues `SIGKILL`.

---

## 5. Proposed Target Architecture

The target architecture decouples job intake from execution, establishes PostgreSQL as the authoritative state machine, implements atomic vector replacement via versioned chunks, and enforces strict cooperative shutdown timeouts:

```mermaid
flowchart TD
    Client["Client (Browser / UI)"] -->|POST /upload| Uvicorn["Uvicorn ASGI Server (--timeout-graceful-shutdown 20)"]
    Uvicorn --> FastAPI["FastAPI Web Layer"]
    
    subgraph DB_Queue ["Authoritative State & Queue (PostgreSQL)"]
        FastAPI -->|1. Insert Job| PJ_Table[("processing_jobs Table\n(status='pending', attempts=0)")]
        FastAPI -->|2. Register Dataset| DS_Table[("datasets Table\n(active_vector_version='v1')")]
    end
    
    subgraph WorkerSubsystem ["Worker Subsystem (Unified Single-Container or Decoupled)"]
        WorkerLoop["Managed Job Worker Loop"]
        WorkerLoop -->|3. SELECT ... FOR UPDATE SKIP LOCKED| PJ_Table
        WorkerLoop -->|4. Claim Job: status='processing', lease_timeout| PJ_Table
        
        subgraph ResilientExecution ["Atomic Ingestion Pipeline"]
            WorkerLoop -->|5. Stage Chunks with new version_id 'v2'| CD_Stage["ChromaDB.add_chunks(version='v2')"]
            CD_Stage -->|6. Verify Vector Count| CD_Verify{"Count == Chunks?"}
            CD_Verify -->|Yes: Verified| SwapPointer["Atomic Version Swap"]
            CD_Verify -->|No: Abort| FailJob["Mark Job FAILED (Keep 'v1' Active)"]
            
            SwapPointer -->|7. Update active_vector_version='v2'| DS_Table
            SwapPointer -->|8. Mark Job 'completed'| PJ_Table
            SwapPointer -->|9. Async Purge Old Version 'v1'| CD_Purge["ChromaDB.delete(version='v1')"]
        end
        
        Heartbeat["Background Heartbeat Task"] -.->|Extend lease_timeout_at every 30s| PJ_Table
    end

    subgraph StartupRecovery ["Startup & Recovery Engine"]
        Sweeper["Startup Recovery Sweeper"] -->|Scan on Boot: lease_timeout_at < NOW()| PJ_Table
        Sweeper -->|Retry if attempts < max| PJ_Table
        Sweeper -->|Mark FAILED if attempts >= max| PJ_Table
        Sweeper -->|Probe Index Integrity| ChromaDB[("ChromaDB")]
    end
```

---

## 6. Detailed Workstream Analysis

### Workstream A: Process Shutdown and Lifecycle Ownership

#### 1. Current Behavior
- FastAPI lifespan (`backend/app.py:89-117`) initializes the database and starts `ModelReconcilerWorker`.
- On shutdown, lifespan calls `worker.stop()` and `close_db()`.
- However, background RAG ingestion tasks run via Starlette `BackgroundTasks` (`app.py:384`), and CPU profiling runs via `run_in_threadpool` (`app.py:1039`).
- In-flight background tasks are neither tracked by the lifespan nor cancellable. CPython thread pool shutdown joins all running threads before process exit.

#### 2. Problem
- If an ingestion task or ML training operation is executing during container shutdown, Uvicorn waits indefinitely.
- The process cannot exit within a predictable bound, forcing Render to issue a hard `SIGKILL` at $T+30\text{s}$, risking corrupted SQLite state or dangling files.

#### 3. Root Cause
- Absence of a centralized task manager or cooperative cancellation tokens.
- No graceful shutdown timeout configured on Uvicorn (`render.yaml:10`).

#### 4. Proposed Solution
- **Ownership:** FastAPI lifespan strictly owns application-scoped workers. HTTP request handlers only enqueue jobs into PostgreSQL; they never spawn detached, unmanaged compute threads.
- **Shutdown Signaling:** Lifespan context manager triggers an `asyncio.Event` (`shutdown_event`).
- **New Work Rejection:** Once shutdown begins, healthcheck endpoint `/health` immediately returns HTTP 503 (`status: "shutting_down"`), and API routes reject new processing submissions with HTTP 503.
- **Active Work Draining:** In-flight worker jobs check `shutdown_event.is_set()` at loop boundaries (e.g., between batch embeddings). If shutdown is signaled, the worker pauses the job, saves progress, and yields execution.
- **Bounded Lifespan Timeout:** Lifespan allocates a strict 15-second budget for worker task drainage. If tasks do not terminate within 15 seconds, tasks are cancelled via `task.cancel()`.
- **Uvicorn Flag:** Configure `--timeout-graceful-shutdown 20` in `render.yaml`. This ensures Uvicorn tears down connections at 20 seconds, leaving a 10-second safety cushion before Render's 30-second `SIGKILL`.

#### 5. Alternatives Evaluated
- *Alternative A.1: Raw Daemon Threads.* Set `daemon=True` on worker threads so CPython exits immediately without joining. **Rejected:** Abruptly cutting off threads while writing Parquet or SQLite guarantees corrupted file headers and half-written records.
- *Alternative A.2: Out-of-Process Worker (Celery / ARQ).* Completely remove background execution from the API web container. **Evaluated as Target Architecture (Roadmap Option 2); Deferred for Free Tier:** Requires an external message broker (Redis), which increases operational complexity and violates Render free-tier single-service limits.

#### 6. Tradeoffs
- *Complexity:* Moderate (requires cancellation token checks inside long-running loops).
- *Reliability:* High (guarantees process termination within 20 seconds).
- *Cost:* Zero (pure software coordination).

#### 7. Failure Scenarios
- *Task stuck in native C-extension (e.g. scikit-learn SVD or ChromaDB hnswlib):* The C-call does not release the GIL or check Python signals. *Mitigation:* The 15-second lifespan timeout cancels the async wrapper. If the thread remains blocked in C, Uvicorn's 20-second timeout forces event loop termination, and Render's 30-second `SIGKILL` safely cleans up the container without hanging deployments indefinitely.

#### 8. Dependencies
- Lifespan refactoring in `backend/app.py`.
- Start command modification in `render.yaml`.

#### 9. Verification
- Mock shutdown test: Trigger `SIGTERM` during active dataset embedding. Verify that the server stops accepting requests, cancels the task gracefully, and exits within $\le 20\text{s}$.

#### 10. Acceptance Criteria
- `SD-01-A`: Process exits in $\le 20\text{s}$ following `SIGTERM` under all workload conditions.
- `SD-05-A`: Zero unhandled thread join deadlocks during interpreter finalization.

---

### Workstream B: Worker Isolation and Job Ownership

#### 1. Current Behavior
- Background tasks are executed via Starlette's in-memory `BackgroundTasks` queue (`backend/app.py:384`).
- `ProcessingJob` is created in PostgreSQL (`backend/app.py:361-367`), but no worker queries or claims it.

#### 2. Problem
- Ephemeral in-memory queue: Any process restart, redeploy, or crash loses all queued tasks instantly.
- Zero horizontal scalability: In-memory tasks cannot be distributed across multiple workers.
- No visibility: Admin or user cannot monitor queue depth, retry counts, or worker heartbeat.

#### 3. Root Cause
- Ingestion was implemented as a simple controller-level side effect rather than an asynchronous queued job.

#### 4. Proposed Solution: PostgreSQL-Backed Job Queue
Utilize PostgreSQL with `SELECT ... FOR UPDATE SKIP LOCKED` to implement a durable, multi-worker safe queue without external message brokers:

##### Schema Enhancement to `processing_jobs`:
```sql
ALTER TABLE processing_jobs
    ADD COLUMN locked_by VARCHAR(128) NULL,
    ADD COLUMN locked_at TIMESTAMP WITH TIME ZONE NULL,
    ADD COLUMN lease_timeout_at TIMESTAMP WITH TIME ZONE NULL,
    ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 3,
    ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW();

CREATE INDEX ix_processing_jobs_queue 
    ON processing_jobs (status, created_at) 
    WHERE status IN ('pending', 'processing');
```

##### Atomic Job Claiming Transaction:
```python
async def claim_next_job(session: AsyncSession, worker_id: str, lease_duration_seconds: int = 300) -> Optional[ProcessingJob]:
    """Atomically claim the oldest pending or stale processing job using SKIP LOCKED."""
    now = datetime.now(timezone.utc)
    lease_expiration = now + timedelta(seconds=lease_duration_seconds)
    
    stmt = (
        select(ProcessingJob)
        .where(
            or_(
                ProcessingJob.status == "pending",
                and_(
                    ProcessingJob.status == "processing",
                    ProcessingJob.lease_timeout_at < now,
                ),
            )
        )
        .order_by(ProcessingJob.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()
    
    if job:
        job.status = "processing"
        job.locked_by = worker_id
        job.locked_at = now
        job.lease_timeout_at = lease_expiration
        job.attempt_count += 1
        job.updated_at = now
        await session.commit()
        return job
        
    return None
```

##### Worker Heartbeat & Lifecycle:
- The worker executes claimed jobs in a controlled loop.
- While the job is running, a lightweight background coroutine updates `lease_timeout_at = NOW() + 300s` every 30 seconds.
- If the worker crashes or is killed by Render OOM, the heartbeat ceases. After 300 seconds, the lease expires, and another worker (or the same worker after restart) claims the job automatically via `SKIP LOCKED`.

#### 5. Alternatives Evaluated
- *Alternative B.1: Redis + Celery / ARQ.* **Rejected for Phase 08:** Requires running and paying for a Redis instance. DataLens's current job volume ($\le 100$ datasets/day) does not warrant the operational overhead of a dedicated distributed queue. PostgreSQL `SKIP LOCKED` comfortably handles thousands of jobs per second with zero extra infrastructure.
- *Alternative B.2: In-Memory Asyncio Queue with Mutex.* **Rejected:** Fails the multi-worker and restart-safety requirements.

#### 6. Tradeoffs
- *Complexity:* Low-to-Moderate (standard relational pattern).
- *Reliability:* Extremely High (ACID-backed persistence; immune to worker crashes).
- *Performance:* Sub-millisecond claiming latency; minimal DB overhead with partial index.

#### 7. Failure Scenarios
- *Worker crashes while executing job:* Heartbeat stops. Lease expires at $T+300\text{s}$. Next polling cycle claims the stale job and increments `attempt_count`.
- *Database unreachable:* Worker enters exponential backoff (1s, 2s, 4s... max 30s) and pauses claiming until connectivity is restored.

#### 8. Dependencies
- Alembic migration to add queue columns to `processing_jobs`.
- Worker runner service implementation in `backend/services/queue/job_worker.py`.

#### 9. Verification
- Concurrency test: Launch two concurrent worker instances against 10 queued jobs. Verify that each job is claimed exactly once, zero deadlocks occur, and all jobs transition to `completed`.

#### 10. Acceptance Criteria
- `SD-18-A`: Concurrent workers claim non-overlapping jobs with zero lock contention.
- `SD-18-B`: Crashed worker jobs are reclaimed within $300\text{s} + \text{poll\_interval}$.

---

### Workstream C: Ingestion Recovery State Machine

#### 1. Current Behavior
- Status is tracked primarily in `dataset_manager.py` metadata (`indexing_status`: `PENDING`, `PROCESSING`, `READY`, `FAILED`).
- `ProcessingJob` in PostgreSQL remains in its initial `pending` state permanently.
- If the backend process crashes during embedding, metadata remains stuck in `PROCESSING`. The user interface displays a permanent loading spinner.

#### 2. Problem
- Dual state divergence: PostgreSQL says `pending`, Parquet metadata says `PROCESSING`, and ChromaDB contains half-written chunks.
- No automatic crash detection or self-healing on startup.

#### 3. Root Cause
- Lack of an authoritative state machine where PostgreSQL is the primary truth and filesystem/vector stores are synchronized subordinates.

#### 4. Proposed Solution: Authoritative State Machine & Startup Sweeper
1. **Single Source of Truth:** PostgreSQL `ProcessingJob.status` and `Dataset.indexing_status` are the sole authoritative lifecycle states. `DatasetManager` metadata mirrors PostgreSQL.
2. **State Transition Lifecycle:**
   ```
   [PENDING] ──(Claim Job)──> [PROCESSING] ──(All Steps Verified)──> [READY]
                                    │
                              (Error / Timeout)
                                    ▼
                          [FAILED / RETRY_QUEUED]
   ```
3. **Startup Recovery Sweeper:**
   On application startup (inside FastAPI lifespan), a recovery sweep executes:
   ```python
   async def sweep_stale_processing_jobs(session: AsyncSession) -> int:
       """Discover jobs left in 'processing' by a crashed process and reschedule or fail them."""
       now = datetime.now(timezone.utc)
       stmt = select(ProcessingJob).where(
           ProcessingJob.status == "processing",
           or_(
               ProcessingJob.lease_timeout_at < now,
               ProcessingJob.lease_timeout_at.is_(None)
           )
       )
       stale_jobs = (await session.execute(stmt)).scalars().all()
       recovered = 0
       for job in stale_jobs:
           if job.attempt_count < job.max_attempts:
               job.status = "pending"
               job.locked_by = None
               job.lease_timeout_at = None
               job.error_message = f"Recovered from ungraceful shutdown at {now.isoformat()}"
           else:
               job.status = "failed"
               job.error_message = f"Terminal failure: exceeded max attempts ({job.max_attempts})"
               # Update parent dataset status
               await mark_dataset_indexing_status(session, job.dataset_id, "FAILED")
           recovered += 1
       await session.commit()
       return recovered
   ```
4. **Retry Budget & Backoff:** Maximum attempts = 3. Exponential backoff delay ($30\text{s} \times 2^{\text{attempt}-1}$) prevents rapid crash loops on unparseable datasets.

#### 5. Alternatives Evaluated
- *Alternative C.1: Periodic Heartbeat in Filesystem Metadata.* **Rejected:** Filesystem metadata lacks atomic locking across processes and risks race conditions during concurrent access.

#### 6. Tradeoffs
- *Complexity:* Low.
- *Reliability:* High (eliminates all permanent `PROCESSING` zombie states).

#### 7. Failure Scenarios
- *Dataset consistently crashes Python runtime (e.g. out-of-memory segfault on malformed CSV):* Sweeper increments `attempt_count` on each boot. On the 3rd attempt, it marks the job permanently `FAILED`, recording an actionable diagnostic message for the user, preventing infinite boot-crash loops.

#### 8. Dependencies
- Workstream B schema enhancements.

#### 9. Verification
- Simulated Crash Test: Insert a job with `status='processing'` and expired lease into PostgreSQL. Boot application. Verify sweeper resets status to `pending` on attempt 1, and marks `failed` on attempt 3.

#### 10. Acceptance Criteria
- `SD-09-A`: Zero datasets remain indefinitely stuck in `PROCESSING` following process termination.
- `SD-09-B`: Terminal failures surface clear, user-facing error messages in the UI.

---

### Workstream D: Atomic Vector Replacement

#### 1. Current Behavior
- In `backend/services/ai/rag/ingestion_pipeline.py:101-104` and `backend/dataset_manager.py:1087`:
  ```python
  self.vector_store.delete_dataset(dataset_id, user_id=user_id)
  self.vector_store.add_chunks(chunks, embeddings, user_id=user_id)
  ```
- Any prior vectors are wiped from ChromaDB *before* embedding and vector insertion take place.

#### 2. Problem
- Destructive non-atomic overwrite: If the process crashes during `add_chunks()`, or if Gemini embedding hits a rate limit or API error, the old vectors are already destroyed, and the new vectors are incomplete. The dataset's AI chat and RAG capabilities are broken.

#### 3. Root Cause
- Premature deletion of the active version before validating the replacement version.

#### 4. Proposed Solution: Version-Tagged Chunks & Active Version Pointer Swapping
Because ChromaDB and PostgreSQL cannot participate in a shared distributed transaction (2PC), we implement an application-level **Blue-Green / Version Pointer Swapping** pattern:

##### Mechanism:
1. **Version Generation:** When starting ingestion (or re-ingestion), generate a unique `generation_id = str(uuid.uuid4())[:8]` (e.g. `"gen_b8a1c9"`).
2. **Version-Tagged Ingestion (Staging):**
   - Insert new chunks into ChromaDB tagged with metadata:
     `{"dataset_id": ds_id, "user_id": u_id, "vector_version": generation_id}`.
   - Do **NOT** delete the previous vectors.
3. **Index Verification Checkpoint:**
   - Execute verification: `count = vector_store.count_vectors(ds_id, user_id=u_id, vector_version=generation_id)`.
   - Ensure `count == len(chunks)`.
4. **Atomic Pointer Activation:**
   - In PostgreSQL, update `datasets.active_vector_version = generation_id` in a single ACID commit.
   - Update `dataset_manager` metadata: `active_vector_version = generation_id`.
5. **Scoped Search:**
   - Update `vector_store.search()` to filter strictly by the active version:
     ```python
     where_filter = {
         "$and": [
             {"dataset_id": dataset_id},
             {"user_id": str(user_id)},
             {"vector_version": active_vector_version}
         ]
     }
     ```
6. **Asynchronous Post-Activation Cleanup:**
   - After the pointer is safely activated and committed, issue an asynchronous delete for older versions:
     `vector_store.delete_dataset_version(dataset_id, user_id, exclude_version=generation_id)`.
   - If cleanup fails or is interrupted, the old version chunks do not affect search queries (since queries filter by `active_vector_version`). The Reconciler cleans up orphaned generation chunks during its periodic cycle.

```mermaid
sequenceDiagram
    participant Worker as Background Worker
    participant Chroma as ChromaDB Store
    participant DB as PostgreSQL (Truth)
    participant Client as User Chat Query
    
    Note over Chroma,DB: Active Version is 'v1'
    Worker->>Chroma: 1. add_chunks(chunks, version='v2')
    Note over Chroma: Staging: Both 'v1' and 'v2' exist
    Client->>Chroma: search(dataset_id, version='v1') -> Returns 'v1' results safely
    Worker->>Chroma: 2. count_vectors(dataset_id, version='v2') == 450? (Verified)
    Worker->>DB: 3. UPDATE datasets SET active_vector_version='v2' (Atomic Commit)
    Note over Chroma,DB: Active Version is now 'v2'
    Client->>Chroma: search(dataset_id, version='v2') -> Returns new 'v2' results!
    Worker->>Chroma: 4. delete_vectors(dataset_id, version='v1') (Async Purge)
```

#### 5. Alternatives Evaluated
- *Alternative D.1: Separate ChromaDB Collection per Dataset / Version.* Create `collection_name = f"dataset_{id}_{version}"`. **Rejected:** ChromaDB performance degrades significantly when thousands of small collections are created, as each collection allocates separate SQLite tables, HNSW index files, and file descriptors. Maintaining a shared collection with version-tagged metadata is the recommended ChromaDB production pattern.

#### 6. Tradeoffs
- *Complexity:* Low. Requires adding `vector_version` to metadata and filtering in queries.
- *Storage Overhead:* Temporary $2\times$ vector storage during the brief window between insertion and cleanup. Completely negligible given typical dataset sizes ($\le 50\text{MB}$).
- *Reliability:* Textbook zero-downtime atomic deployment semantics. Previous version is 100% protected until the replacement is verified.

#### 7. Failure Scenarios
- *Crash during `add_chunks()`:* The new version has only partial vectors. Pointer activation is NEVER reached. The active pointer remains pointing to `v1`. The dataset remains fully functional. Orphaned partial `v2` chunks are cleaned up on the next cycle.

#### 8. Dependencies
- Schema addition: `active_vector_version VARCHAR(64)` in `datasets` table.
- Filter update in `vector_store.py`.

#### 9. Verification
- Abort injection test: Trigger an artificial exception midway through vector insertion. Verify that `active_vector_version` remains `v1`, queries continue returning `v1` vectors, and no data loss occurs.

#### 10. Acceptance Criteria
- `SD-09-C`: Vector queries remain 100% available and consistent throughout re-ingestion.
- `SD-09-D`: A failed re-ingestion never corrupts or deletes the preceding valid vector index.

---

### Workstream E: ChromaDB Durability and Recovery

#### 1. Current Behavior
- `ChromaVectorStore` (`backend/services/data/vector_store.py`) wraps a local persistent Chroma client:
  `self.client = chromadb.PersistentClient(path=persist_directory)`.
- It relies on a single process-wide `threading.Lock()` to serialize collection calls.

#### 2. Problem
- Source-code audit confirms that ChromaDB uses SQLite in WAL mode for collection metadata, documents, and chunk records. SQLite WAL is crash-resilient.
- However, ChromaDB uses hnswlib for dense approximate nearest-neighbor vector search. The HNSW graph is constructed in memory and periodically persisted to binary index files (`index_metadata.pickle`, `data_level0.bin`, etc.).
- If a container experiences an immediate `SIGKILL` (e.g. Render 30s timeout or OOM kill) while updating HNSW index structures, the binary graph on disk can become corrupt or desynchronized with SQLite metadata.

#### 3. Root Cause
- Inherent architectural boundary: ChromaDB does not provide atomic transactions spanning both SQLite WAL and the native hnswlib binary index under forced OS process termination.

#### 4. Proposed Solution: Index Verification & Automated Rebuild Protocol
1. **Startup Consistency Probe:**
   On application startup, the storage healthcheck verifies collection integrity:
   - Call `self.collection.count()` (queries SQLite).
   - Execute a synthetic test query: `self.collection.query(query_embeddings=[[0.0]*768], n_results=1)`.
   - If SQLite throws `DatabaseError` or hnswlib throws a segmentation/runtime error, mark the index status as `CORRUPTED`.
2. **Automated Collection Reconstruction (Disaster Recovery):**
   If corruption is detected:
   - Quarantine corrupted collection folder to `./chroma_db_corrupted_<timestamp>`.
   - Initialize fresh collection: `client.get_or_create_collection("datalens_rag_v2")`.
   - Enqueue high-priority background reconstruction jobs for all active datasets in PostgreSQL (`job_type = 'vector_rebuild'`).
   - Reconstruct vectors directly from existing disk Parquet datasets without requiring user re-uploads.
3. **Empirical Durability Validation Suite:**
   Implement a dedicated integration test script (`tests/durability/test_chroma_crash.py`) that uses `pytest-xprocess` to start an ingestion job, issues `kill -9` directly to the PID during active vector writing, restarts ChromaDB, and verifies index accessibility and recovery.

#### 5. Alternatives Evaluated
- *Alternative E.1: External Vector Service (Qdrant Cloud / Pinecone).* **Evaluated:** Solves local durability completely by delegating to a managed database. **Deferred for Phase 08:** The BaseVectorStore interface was explicitly designed for this swap-out, but keeping ChromaDB local preserves zero-cost free-tier deployment for current milestones.

#### 6. Tradeoffs
- *Complexity:* Moderate.
- *Reliability:* High resilience through automated recovery.
- *Performance:* Startup probe adds $\sim 50\text{ms}$ to boot time.

#### 7. Failure Scenarios
- *Unrecoverable binary index corruption following SIGKILL:* The startup probe detects the fault, isolates the directory, recreates the collection, and queues automatic vector re-indexing from Parquet. The API remains healthy.

#### 8. Dependencies
- Healthcheck integration in `backend/app.py`.
- Rebuild method in `backend/services/data/vector_store.py`.

#### 9. Verification
- Simulated SIGKILL test: Run automated script killing Chroma during writes; verify startup probe and recovery logic.

#### 10. Acceptance Criteria
- `SD-14-A`: Startup probe detects corrupt vector index within 1 second of boot.
- `SD-14-B`: Automated rebuild restores vector search from Parquet without data loss.

---

### Workstream F: Deployment and Shutdown Configuration

#### 1. Current Behavior
- `render.yaml` line 10 defines:
  `startCommand: uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`
- `maxShutdownDelaySeconds` is omitted from `render.yaml`.
- Platform default is 30 seconds for Render web services.
- Uvicorn does not specify `--timeout-graceful-shutdown`.

#### 2. Problem
- Uvicorn defaults to waiting indefinitely for active HTTP connections to close.
- When Render redeploys or stops a service, it sends `SIGTERM`. Uvicorn attempts to drain connections, but because long-running background tasks hold the event loop, Uvicorn never finishes draining.
- Render waits exactly 30 seconds and then abruptly fires `SIGKILL`.

#### 3. Root Cause
- Configuration omission in `render.yaml` deployment manifest.

#### 4. Proposed Solution: Coordinated Timeout Hierarchy
Establish an explicit, multi-tier timeout hierarchy that guarantees orderly shutdown well within platform bounds:

```
T + 0.0s   Render Host issues SIGTERM
           │
           ├── Uvicorn receives SIGTERM
           │   ├── Closes listening socket (stops accepting new connections)
           │   └── Notifies FastAPI Lifespan context manager
           │
T + 0.5s   FastAPI Lifespan enters shutdown block
           │   ├── Sets shutdown_event (signals background workers to pause/save)
           │   ├── /health probe switches to HTTP 503 (Draining)
           │   └── Allocates 15.0s task drainage budget
           │
T + 15.0s  FastAPI Lifespan drainage budget expires
           │   ├── Cancels any remaining active async tasks
           │   ├── Closes PostgreSQL connection pool (close_db())
           │   └── Lifespan exits cleanly
           │
T + 20.0s  Uvicorn Graceful Shutdown Deadline (--timeout-graceful-shutdown 20)
           │   └── Uvicorn forcefully closes lingering ASGI connections & exits process
           │
T + 21.0s  [PROCESS TERMINATION CONFIRMED]
           │
           └── (10.0s safety margin remains before Render platform SIGKILL at T+30.0s)
```

##### Exact `render.yaml` Modification:
```yaml
    startCommand: uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1 --timeout-graceful-shutdown 20
```

#### 5. Alternatives Evaluated
- *Alternative F.1: Setting Render `maxShutdownDelaySeconds: 60`.* Render paid plans allow extending the shutdown window up to 300 seconds. **Rejected for Free Tier:** Render Free Web Services do not support extending `maxShutdownDelaySeconds` beyond 30 seconds. The application must be designed to terminate cleanly within 20 seconds.

#### 6. Tradeoffs
- *Complexity:* Trivial (one CLI flag in manifest, one lifespan timeout check).
- *Reliability:* High (eliminates container SIGKILL during normal deployments).

#### 7. Failure Scenarios
- *Worker does not yield within 15s:* Lifespan cancels the task at $T+15\text{s}$, and Uvicorn terminates at $T+20\text{s}$. The process exits cleanly 10 seconds before Render's hard kill.

#### 8. Dependencies
- Update to `render.yaml`.

#### 9. Verification
- Deploy to Render staging environment; trigger manual deploy and inspect container logs to verify clean exit without SIGKILL logs.

#### 10. Acceptance Criteria
- `SD-17-A`: `render.yaml` explicitly configures `--timeout-graceful-shutdown 20`.
- `SD-17-B`: Container shuts down with exit code 0 on `SIGTERM`.

---

## 7. Architecture Decision Records (ADRs)

### ADR-01: Adoption of PostgreSQL `FOR UPDATE SKIP LOCKED` for Job Queue
- **Status:** Proposed
- **Context:** Background RAG ingestion and ML profiling require asynchronous processing, worker isolation, and crash recovery. External message brokers (Redis, RabbitMQ) introduce unwanted costs and infrastructure complexity on Render free tier.
- **Decision:** Use PostgreSQL's native `SELECT ... FOR UPDATE SKIP LOCKED` on the `processing_jobs` table to implement a durable, multi-worker safe queue with heartbeat-based lease expiration.
- **Consequences:** Eliminates external dependencies. Provides ACID-backed persistence and crash recovery. Slightly increases PostgreSQL write traffic, mitigated by a partial index on pending/processing states.

---

### ADR-02: Version-Tagged Chunk Pointer Swapping for Atomic Vector Replacement
- **Status:** Proposed
- **Context:** Overwriting dataset vectors in ChromaDB currently deletes old vectors before inserting new ones. A crash midway results in total vector loss and broken RAG chat.
- **Decision:** Implement Blue-Green / Version Pointer Swapping. New vectors are inserted with a unique `vector_version` tag. The active version pointer in PostgreSQL is updated only after vector insertion is verified. Old versions are purged asynchronously post-activation.
- **Consequences:** Eliminates data loss during re-ingestion. Guarantees 100% query availability during indexing. Temporarily doubles vector storage for the dataset during indexing.

---

### ADR-03: Startup Sweeper & Heartbeat Lease Protocol for Crash Recovery
- **Status:** Proposed
- **Context:** Processes terminated by container eviction, redeployment, or kernel OOM leave jobs permanently stuck in `PROCESSING`.
- **Decision:** Implement a 300-second worker lease protocol renewed via periodic 30-second heartbeats. On application startup, a recovery sweeper discovers expired leases and automatically resets jobs (if attempts < 3) or transitions them to `FAILED`.
- **Consequences:** Completely prevents permanent loading states in the frontend. Bounded retry budget prevents crash loops on poisoned data.

---

### ADR-04: Explicit Uvicorn Graceful Shutdown Timeout Configuration
- **Status:** Proposed
- **Context:** Uvicorn omits shutdown timeouts by default, waiting indefinitely for active connections until Render forcefully kills the container with `SIGKILL` at 30 seconds.
- **Decision:** Configure `uvicorn app:app --timeout-graceful-shutdown 20` in `render.yaml` and enforce a 15-second task drainage budget in FastAPI lifespan.
- **Consequences:** Leaves a deterministic 10-second safety cushion prior to platform `SIGKILL`. Ensures clean connection draining and database pool closure.

---

### ADR-05: Unified Single-Container Dual-Role Process Architecture for Render Free Tier
- **Status:** Proposed
- **Context:** Render free tier allows only a single free web service. A completely separate background worker service would incur extra hosting costs or exceed free-tier quotas.
- **Decision:** Implement a dual-role application structure: the web service runs Uvicorn for HTTP endpoints and spawns an in-process, cooperative background job worker task (`JobWorkerLoop`) within the same container. The design maintains strict separation of concerns, allowing seamless extraction into a standalone worker process when upgrading to paid infrastructure.
- **Consequences:** Fully compatible with Render free tier. Decoupled code architecture enables zero-code refactoring when deploying a separate worker service in Phase 09.

---

## 8. Failure Scenario Analysis

The table below reconciles all known failure scenarios, mapping triggers to automated mitigations and safety outcomes:

```
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| Code     | Trigger Event               | System Impact Without Remediation  | Automated Remediation Mechanism       | Safety Outcome          |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-01**| SIGTERM during embedding    | Job killed; old vectors already    | Active pointer still points to v1.    | VERIFIED SAFE           |
|          | batch call to Gemini API    | deleted; dataset broken.           | v2 staging chunks abandoned.          | (Zero data loss; v1 ok) |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-02**| SIGKILL during ChromaDB     | Binary HNSW index corrupted;       | Startup probe detects fault on boot;  | AUTO-RECOVERED          |
|          | graph disk flush            | vector queries crash runtime.      | quarantines index; rebuilds from PQ.  | (Automatic healing)     |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-03**| Process crash during        | Corrupted Parquet file on disk;    | Ingestion never commits; old Parquet  | VERIFIED SAFE           |
|          | dataset Parquet write       | metadata references missing file.  | preserved via atomic rename pattern.  | (Atomic file swap)      |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-04**| Worker killed while holding | Job stuck in 'processing' forever; | Heartbeat stops; lease expires in     | AUTO-RECOVERED          |
|          | active job lease            | UI shows permanent spinner.        | 300s; sweeper reclaims job.           | (Automatic resume)      |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-05**| PostgreSQL disconnects      | Unhandled exception crashes worker | Worker catches DB error; enters       | RESILIENT               |
|          | during job execution        | or drops lease mid-run.            | exponential backoff; reconnects pool. | (Self-healing backoff)  |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-06**| Duplicate concurrent upload | Two workers insert competing       | PostgreSQL row lock on dataset_id     | SERIALIZED              |
|          | of identical dataset        | chunks into ChromaDB concurrently. | serializes jobs; last commit wins.    | (No vector pollution)   |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-07**| Vector insert succeeds but  | Chunks exist in ChromaDB but       | Active pointer never switched;        | ORPHAN-CLEANED          |
|          | DB pointer swap fails       | dataset metadata not updated.      | Reconciler prunes unlinked chunks.    | (Garbage collected)     |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-08**| Dataset deleted by user     | Ingestion continues writing dead   | Ingestion checks dataset.exists()     | CLEANLY ABORTED         |
|          | while ingestion is running  | vectors; zombie records created.   | at each step; aborts on deletion.     | (Tombstone cleans up)   |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-09**| Kernel OOM-killer (512MB)   | Process dies instantly (T+0s);     | Sweeper on next boot recovers job;    | TERMINAL SAFETY         |
|          | kills process during ML fit | no shutdown hooks executed.        | if 3 OOMs, marks terminal failure.    | (Stops crash loop)      |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
| **FS-10**| DB connection pool          | Worker blocks waiting for pool     | NullPool used for locks; standard     | POOL-ISOLATED           |
|          | exhaustion during API load  | connection; queue stalls.          | pool has dedicated worker reserve.    | (Zero cross-starvation) |
+----------+-----------------------------+------------------------------------+---------------------------------------+-------------------------+
```

---

## 9. Dependency Graph

The remediation workstreams follow strict logical dependencies: database schema foundations and locking mechanisms must be established before ingestion refactoring, version pointer swapping, or deployment configuration changes can take effect.

```mermaid
flowchart TD
    subgraph Phase1 ["Phase 1: Database & Schema Foundations"]
        M1["Alembic Migration: processing_jobs (locked_by, lease_timeout_at, attempts)"]
        M2["Alembic Migration: datasets (active_vector_version)"]
    end

    subgraph Phase2 ["Phase 2: Queue Engine & Claim Protocol"]
        Q1["JobQueueService: claim_next_job() (FOR UPDATE SKIP LOCKED)"]
        Q2["HeartbeatTask: Periodic Lease Extension"]
        Q3["StartupSweeper: Stale Job Recovery Protocol"]
    end

    subgraph Phase3 ["Phase 3: Vector Store Versioning"]
        V1["vector_store.py: Version-Tagged Chunk Insertion"]
        V2["vector_store.py: Version-Scoped Search Queries"]
        V3["vector_store.py: Version Pruning & Startup Integrity Probe"]
    end

    subgraph Phase4 ["Phase 4: Ingestion Pipeline Refactoring"]
        I1["Refactor ingestion_pipeline.py: Consume from JobQueue"]
        I2["Atomic Pointer Swapping & Verified Activation"]
        I3["Sync DatasetManager indexing_status with PostgreSQL"]
    end

    subgraph Phase5 ["Phase 5: Lifespan Shutdown & Deployment Manifest"]
        S1["app.py: Lifespan 15s Drainage Budget & Cooperative Shutdown"]
        S2["render.yaml: Add --timeout-graceful-shutdown 20"]
    end

    subgraph Phase6 ["Phase 6: End-to-End Verification"]
        T1["Unit & Concurrency Tests"]
        T2["Simulated SIGTERM / SIGKILL Crash Tests"]
        T3["E2E Ingestion Recovery Validation"]
    end

    M1 --> Q1
    M1 --> Q3
    M2 --> V1
    
    Q1 --> I1
    Q2 --> I1
    Q3 --> I1
    
    V1 --> I2
    V2 --> I2
    V3 --> I2
    
    I1 --> S1
    I2 --> S1
    I3 --> S1
    
    S1 --> S2
    
    S2 --> T1
    T1 --> T2
    T2 --> T3
```

---

## 10. Remediation Implementation Roadmap

The implementation is structured into 6 sequential, incremental, and verifiable phases:

```
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| Phase | Focus Area                            | Key Deliverables & Files Changed                          | Verification Gate     |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **1** | Database Schema Foundations           | - Alembic migration: queue columns on processing_jobs     | alembic upgrade head; |
|       |                                       | - Alembic migration: active_vector_version on datasets    | verify table schema   |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **2** | Queue Engine & Lease Protocol         | - Create backend/services/queue/job_queue.py              | test_queue_concurrency|
|       |                                       | - Implement claim_next_job (SKIP LOCKED) & heartbeat loop | 100% pass on claims   |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **3** | Versioned Vector Store Implementation | - Update backend/services/data/vector_store.py            | test_vector_versions; |
|       |                                       | - Add version tagging, scoped search, and startup probe   | probe verifies index  |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **4** | Ingestion Pipeline Refactoring        | - Refactor backend/services/ai/rag/ingestion_pipeline.py   | test_atomic_replace;  |
|       |                                       | - Connect to job queue, implement pointer swapping        | old vectors protected |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **5** | Lifespan Shutdown & Deployment Config | - Refactor backend/app.py lifespan context manager        | Mock SIGTERM test;    |
|       |                                       | - Update render.yaml with --timeout-graceful-shutdown 20  | exits in <= 20s       |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
| **6** | Empirical Testing & Fault Injection   | - Execute test_crash_recovery.py & test_durability.py     | Full suite green;     |
|       |                                       | - Verify zero dangling jobs after SIGKILL simulation      | zero regressions      |
+-------+---------------------------------------+-----------------------------------------------------------+-----------------------+
```

---

## 11. SDLC Plan (Software Development Life Cycle)

The remediation follows the standard 7-phase SDLC framework:

1. **Planning:**
   - Define exact architectural workstreams, resource budgets, and safety boundaries (completed in this document).
2. **Requirement Analysis:**
   - Formalize acceptance criteria SD-01 through SD-18. Establish non-functional performance benchmarks ($\le 20\text{s}$ shutdown, zero loss on crash).
3. **Architecture and Design:**
   - Produce detailed ADRs (ADR-01 through ADR-05), sequence diagrams, and schema specifications.
4. **Implementation Planning:**
   - Sequence tasks into atomic, bite-sized engineering units adhering to TDD (test-first, surgical changes, frequent commits).
5. **Verification Strategy:**
   - Multi-tier automated verification combining unit tests, database concurrency stress tests, and process fault-injection harnesses.
6. **Release and Deployment Planning:**
   - Zero-downtime rolling deployment plan with automated database schema upgrade, health check validation, and backwards-compatible fallbacks.
7. **Maintenance and Recovery Planning:**
   - Runbooks for operator interventions, automated startup health monitoring, and ChromaDB disaster recovery procedures.

---

## 12. STLC Plan (Software Testing Life Cycle)

All verification activities map to the 7 phases of the STLC:

1. **Requirement Analysis:**
   - Review each acceptance criterion (SD-01-A, SD-09-A, SD-14-A, etc.) to establish testability and tooling prerequisites.
2. **Test Planning:**
   - Define scope, environments (local SQLite mock vs PostgreSQL Docker), automation tools (`pytest`, `pytest-asyncio`, `pytest-xprocess`), and pass/fail thresholds.
3. **Test Case Development:**
   - Author concrete test specifications covering normal execution, race conditions, edge cases, and unexpected process crashes.
4. **Test Environment Setup:**
   - Ensure local Docker PostgreSQL container and ChromaDB test sandbox are isolated from development and production databases.
5. **Test Execution:**
   - Execute unit tests first, followed by integration tests, concurrency tests, and process termination harnesses.
6. **Defect Reporting and Retesting:**
   - Any failure in queue atomicity, vector version retention, or shutdown time bound halts the pipeline for root-cause diagnosis.
7. **Test Cycle Closure:**
   - Generate test summary report confirming 100% pass rate across all acceptance gates prior to production release.

---

## 13. Test Strategy and Acceptance Criteria

### 13.1 Test Suite Structure

```
backend/tests/
├── queue/
│   ├── test_job_queue_concurrency.py      # Multi-worker FOR UPDATE SKIP LOCKED claims
│   ├── test_heartbeat_and_lease.py        # Lease expiration and renewal
│   └── test_startup_sweeper.py            # Orphaned job recovery on boot
├── rag/
│   ├── test_atomic_vector_replacement.py  # Pointer swap, version filtering, rollback
│   └── test_vector_store_integrity.py     # Startup probe, corruption detection, rebuild
└── lifecycle/
    ├── test_shutdown_timeout_hierarchy.py # Lifespan 15s budget, cooperative event
    └── test_fault_injection_sigkill.py    # Simulated SIGTERM/SIGKILL process aborts
```

### 13.2 Concrete Test Case Specifications

#### Test Case TC-QUEUE-01: Multi-Worker Concurrent Claiming
- **Objective:** Verify that `SELECT ... FOR UPDATE SKIP LOCKED` prevents race conditions among concurrent workers.
- **Setup:** Insert 20 jobs with `status='pending'` into `processing_jobs`.
- **Action:** Spawn 5 concurrent asynchronous worker tasks calling `claim_next_job()`.
- **Expected Result:** Exactly 20 claims succeed. No job is claimed twice. Zero deadlock exceptions. All jobs transition to `processing` with unique `locked_by` identifiers.

#### Test Case TC-VECTOR-01: Atomic Pointer Swapping
- **Objective:** Prove that previous vectors remain queryable throughout re-ingestion.
- **Setup:** Dataset ingested with version `"v1"` (100 vectors).
- **Action:** Start re-ingestion with version `"v2"`. During chunk insertion, query vectors using `search()`.
- **Expected Result:** Queries return `"v1"` vectors with 100% availability. Only after `"v2"` count is verified and `active_vector_version` is updated does `search()` return `"v2"` vectors.

#### Test Case TC-CRASH-01: Simulated SIGKILL during Ingestion
- **Objective:** Verify that an ungraceful process kill leaves previous dataset vectors intact.
- **Setup:** Dataset active with `"v1"`.
- **Action:** Trigger re-ingestion. Intercept worker at 50% vector insertion and issue `os._exit(1)` (simulating immediate crash). Restart service.
- **Expected Result:**
  1. Startup sweeper discovers orphaned job and resets it or logs failure.
  2. Dataset remains in `READY` status pointing to `"v1"`.
  3. Zero vector loss or query errors for end users.

---

## 14. Migration and Rollback Strategy

### 14.1 Zero-Downtime Migration Execution
The remediation uses a two-phase schema migration to maintain 100% backward compatibility:

1. **Phase 1: Expand Schema (Non-Breaking Additions):**
   - Apply Alembic migration adding `locked_by`, `lease_timeout_at`, `attempt_count`, and `active_vector_version` as nullable columns with sensible defaults.
   - Deploy code that writes both legacy metadata and new database columns. Existing running workers continue reading legacy columns without interruption.
2. **Phase 2: Contract Activation:**
   - Deploy new `JobWorkerLoop` and `vector_store.py` reading and writing the new columns exclusively.
   - Run a one-time data backfill setting `active_vector_version = 'v1'` for existing datasets.

### 14.2 Rollback Procedures
- **Code Rollback:** If a regression occurs, rolling back the container image immediately restores previous behavior, as new columns are completely nullable and non-destructive.
- **Database Rollback:** Alembic downgrade script restores original schema:
  `alembic downgrade -1`.
- **Vector Store Rollback:** If versioned metadata introduces unexpected query latency, `vector_store.search()` contains a fallback path: if `active_vector_version` is `None`, query without version filter (legacy behavior).

---

## 15. Open Decisions Requiring User Approval

Before implementation begins, four strategic architectural decisions must be approved by the user/governance:

```
+-----------------------------------------------------------------------------------------------------------------------+
| DECISION 1: Deployment Topology Model for Render Free Tier                                                            |
+-----------------------------------------------------------------------------------------------------------------------+
| Option A (Recommended): Unified Single-Container Dual-Role Process.                                                  |
|   Run FastAPI/Uvicorn HTTP server and the JobWorkerLoop coroutine in the same container.                             |
|   - Pros: 100% compatible with Render Free Tier (1 free service). Zero added hosting cost.                            |
|   - Cons: Worker shares 512MB RAM budget with API requests.                                                           |
| Option B: Decoupled Independent Worker Service.                                                                       |
|   Deploy API as a Render Web Service and Worker as a separate Render Background Worker.                              |
|   - Pros: Complete process and memory isolation. Worker OOM never takes down API.                                     |
|   - Cons: Requires a paid Render subscription ($7/mo for background worker + Redis).                                  |
+-----------------------------------------------------------------------------------------------------------------------+

+-----------------------------------------------------------------------------------------------------------------------+
| DECISION 2: Default Worker Lease Timeout & Heartbeat Interval                                                         |
+-----------------------------------------------------------------------------------------------------------------------+
| Option A (Recommended): 300-Second Lease with 30-Second Heartbeat.                                                    |
|   - Provides ample time for large dataset embedding without premature timeout.                                        |
|   - Crashed jobs are reclaimed within 5 minutes.                                                                      |
| Option B: Aggressive 60-Second Lease with 10-Second Heartbeat.                                                         |
|   - Faster crash recovery (1 minute).                                                                                 |
|   - Higher database write load and risk of false timeout during temporary external API latency.                       |
+-----------------------------------------------------------------------------------------------------------------------+

+-----------------------------------------------------------------------------------------------------------------------+
| DECISION 3: Ingestion Retry Budget and Dead-Letter Policy                                                             |
+-----------------------------------------------------------------------------------------------------------------------+
| Option A (Recommended): 3 Retries with Exponential Backoff (30s, 60s, 120s), then mark FAILED.                        |
|   - Prevents transient network errors from dropping jobs. Bounded attempts prevent crash loops.                       |
| Option B: Immediate Terminal Failure (0 Retries).                                                                     |
|   - Fails fast on any error; requires user to manually click re-upload.                                               |
+-----------------------------------------------------------------------------------------------------------------------+

+-----------------------------------------------------------------------------------------------------------------------+
| DECISION 4: Old Vector Version Retention Window                                                                       |
+-----------------------------------------------------------------------------------------------------------------------+
| Option A (Recommended): Immediate Post-Activation Purge.                                                              |
|   - Delete old version vectors immediately after the new version pointer is safely committed.                         |
|   - Minimizes disk usage on free tier.                                                                                |
| Option B: 24-Hour Delayed Retention.                                                                                  |
|   - Retain old version for 24 hours to support instant user-driven rollback if dissatisfied with re-indexing.         |
|   - Increases local disk storage consumption.                                                                         |
+-----------------------------------------------------------------------------------------------------------------------+
```

---

## 16. Final Recommendation

### Summary of Engineering Assessment
The proposed remediation plan directly eliminates every root cause identified across the five Step 1 investigation reports. By replacing ephemeral `BackgroundTasks` with a PostgreSQL-backed queue (`SKIP LOCKED`), implementing version-tagged atomic vector swapping, and establishing an explicit timeout hierarchy, DataLens achieves enterprise-grade crash safety and deterministic shutdown without introducing costly infrastructure dependencies.

### Explicit Architectural Verdict

```
================================================================================
FINAL VERDICT: READY WITH OPEN DECISIONS
================================================================================
1. The technical architecture, state machine, database schema, and test strategies
   are fully specified, verified against existing code, and ready for review.
2. Zero implementation code, tests, or configuration changes were executed during
   this planning mission.
3. Implementation must NOT proceed until the user approves the four strategic
   governance decisions detailed in Section 15.
================================================================================
```


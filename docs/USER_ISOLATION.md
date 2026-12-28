# DataLens Analytics — Phase 03.4: Authorization, Tenant Isolation & Fail-Closed Secure Storage

**Phase**: 03.4 (Authorization, Tenant Isolation, Fail-Closed Storage & Final Verification)
**Status**: Closed — verification completed with documented limitations
**Date**: October 2026

---

## 1. Architectural Overview & Ownership Model

DataLens Analytics enforces multi-tenant resource isolation across all persistence and computation tiers. Every resource created within the platform is bound to an authenticated tenant account identified by a cryptographically verified `user_id` (UUIDv4).

### 1.1 Authoritative Resource Ownership Hierarchy

```
                      +-------------------+
                      |      User         |
                      |  (users.id UUID)  |
                      +---------+---------+
                                |
        +-----------------------+-----------------------+
        |                       |                       |
        v                       v                       v
+---------------+       +---------------+       +---------------+
|    Dataset    |       | ProcessingJob |       |   AuditLog    |
| (datasets.id) |       |  (jobs.id)    |       |  (audit.id)   |
+-------+-------+       +---------------+       +---------------+
        |
        +-----------------------+
        |                       |
        v                       v
+---------------+       +---------------+
| Conversation  |       | ChromaDB RAG  |
| (conv.id)     |       | (Chunks/Docs) |
+-------+-------+       +---------------+
        |
        v
+---------------+
|    Message    |
| (messages.id) |
+---------------+
```

### 1.2 Identity Verification & Non-Forgeability
- **Server-Side Authoritative Identity**: The active user's identity is derived strictly from the validated Bearer JWT access token via FastAPI's `get_current_verified_user` dependency.
- **Client Forgery Rejection**: Client-supplied identifiers in request headers (e.g., `X-User-Id`), query strings (`?user_id=...`), or JSON payloads are discarded. The authenticated principal `current_user.id` is the single source of truth for all database queries, storage engine operations, vector retrieval filters, and cache indexing.

---

## 2. Multi-Layer Tenant Isolation Matrix

| Layer | Isolation Mechanism | Enforcement Point | Failure Mode / Boundary |
|---|---|---|---|
| **API Endpoints** | Dependency injection of `get_current_verified_user` on all private routes (`/upload`, `/stats/{id}`, `/filter`, `/categories`, `/chat`, `/datasets`, `/jobs/{id}`). | `backend/app.py` | `401 Unauthorized` (unauthenticated) or `404 Not Found` (cross-tenant). |
| **Relational Database (PostgreSQL)** | Foreign key constraints with `ON DELETE CASCADE`. Queries scoped by `WHERE dataset.user_id = current_user.id` and `WHERE processing_jobs.user_id = current_user.id`. | SQLAlchemy ORM & Alembic migrations (`backend/db/models/core.py`, `backend/alembic/versions/0002_user_isolation.py`). | Query returns `None`, mapping to non-disclosing `404 Not Found`. |
| **Physical Disk Storage Engine** | Tenant-scoped directory layout: `<storage_dir>/<user_id>/<dataset_id>.parquet`. Missing/None `user_id` fails closed on owned resources; never scans tenant subdirectories. | `backend/dataset_manager.py` (`DiskStorageEngine`) | `_validate_safe_identifier` raises `ValueError` on path traversal; unauthenticated attempts return `None`/`False`. |
| **In-Memory Storage Engine** | Dual-key mapping index with fail-closed ownership verification: requests without `user_id` reject access to owned datasets. | `backend/dataset_manager.py` (`InMemoryStorageEngine`) | Missing or mismatched owner returns `None`/`False`. |
| **Vector Store (ChromaDB)** | Real PersistentClient using compound metadata filtering: `where={"$and": [{"dataset_id": dataset_id}, {"user_id": user_id}]}` on all searches, counts, and deletes. | `backend/services/data/vector_store.py` (`ChromaVectorStore`) | Cross-tenant searches return empty result sets; deletions never touch other users' vectors. |
| **RAG Ingestion & Retrieval** | Ingestion pipeline annotates all document chunks with `user_id`. Query retriever enforces `user_id` on similarity search. | `backend/services/ai/rag/` (`chunker.py`, `retriever.py`, `ingestion_pipeline.py`) | Vector search bounds results strictly to owner chunks. |
| **LLM Context Cache** | Composite cache keys: `f"{user_id}:{dataset_id}"`. Cache invalidation purges only the requesting tenant's cached prompt context. | `backend/api_helpers.py` (`_context_cache`) | Key miss; no cross-tenant prompt cache cross-pollination. |
| **Frontend State Boundary** | Reactive session listener resets dataset and analytical state when user ID changes or upon logout. | `frontend/src/context/DataContext.jsx` | All in-memory client state wiped immediately upon user transition. |

---

## 3. PostgreSQL Database & Row-Level Security (RLS) Status

### 3.1 Empirical RLS Audit Findings
An empirical query of `pg_class` and `pg_policies` against the live PostgreSQL database (`datalens_dev`) confirms:
```
Table: accounts, relrowsecurity: False, relforcerowsecurity: False
Table: audit_logs, relrowsecurity: False, relforcerowsecurity: False
Table: conversations, relrowsecurity: False, relforcerowsecurity: False
Table: datasets, relrowsecurity: False, relforcerowsecurity: False
Table: messages, relrowsecurity: False, relforcerowsecurity: False
Table: otp_challenges, relrowsecurity: False, relforcerowsecurity: False
Table: processing_jobs, relrowsecurity: False, relforcerowsecurity: False
Table: sessions, relrowsecurity: False, relforcerowsecurity: False
Table: users, relrowsecurity: False, relforcerowsecurity: False
Policies found: 0
```
- **Conclusion**: PostgreSQL native Row-Level Security (RLS) is **NOT currently enabled** on application tables.

### 3.2 Current Application-Level Controls
In the absence of engine-level RLS, isolation is enforced at the application data access tier:
1. All database queries from tenant endpoints explicitly include `WHERE table.user_id = :authenticated_user_id`.
2. ORM cascade constraints (`ondelete="CASCADE"`) guarantee that deleting a user or dataset purges associated conversations, messages, and processing jobs.
3. FastAPI dependency injection guarantees that every active handler receives a cryptographically verified `User` instance before database interaction begins.

### 3.3 Residual Risk & Recommendations
- **Residual Risk**: Direct connections to the database using the application credentials (`datalens_app`) bypass application-level filters. Any future application query that inadvertently omits the `WHERE user_id = ...` predicate would return multi-tenant data.
- **Future Recommendation**: For enterprise multi-tenancy, implement PostgreSQL RLS policies in a future phase using session settings (`SET LOCAL app.current_user_id = '...'`) paired with `CREATE POLICY tenant_isolation_policy ON ... USING (user_id = current_setting('app.current_user_id')::uuid)`.

---

## 4. Storage Engine Partitioning & Path Traversal Mitigations

All resource identifiers (`dataset_id`, `user_id`) processed by `DatasetManager` and `DiskStorageEngine` undergo rigorous sanitization via `_validate_safe_identifier`:
1. **Directory Traversal Defense**: Rejects identifiers containing `..`, `/`, or `\`.
2. **Null-Byte Injection Defense**: Rejects null characters (`\x00` / `%00`).
3. **Format & Length Bounds**: Requires identifiers to match `^[A-Za-z0-9_\-\.]{1,128}$` without leading dots or spaces.
4. **Fail-Closed API Handling**: `security.py` catches `ValueError` from validation routines and maps it to `400 Bad Request`, preventing internal path disclosure or disk tampering.
5. **Physical Subdirectories**: Datasets are segregated into `<storage_dir>/<user_id>/<dataset_id>.parquet`.

---

## 5. ChromaDB Real Persistence & Collision Isolation

### 5.1 Real Persistence vs. Mocks
- The vector store implementation (`ChromaVectorStore`) wraps `chromadb.PersistentClient`, which writes SQLite metadata and DuckDB/HNSW index files to disk.
- Unit and regression tests run against real ChromaDB instances in temporary isolated directories (`tmp_path / "chroma_..."`), ensuring true embedding storage and retrieval verification without mocking.

### 5.2 Identical Dataset ID Collision Protection
- In multi-tenant environments, two distinct tenants might conceivably upload files that receive identical or colliding dataset IDs, or an attacker could attempt to query another tenant's known dataset UUID.
- ChromaDB queries enforce compound filtering:
  ```python
  where = {"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}]}
  ```
- **Verified Behavior**:
  - User A and User B can both store chunks under `dataset_id="shared-id"`.
  - User A searches `"shared-id"` and receives strictly User A's chunks.
  - User B deletes `"shared-id"`: User B's chunks are deleted; User A's chunks under `"shared-id"` remain completely intact and searchable.

---

## 6. Cross-Tenant Deletion Protection

- `DELETE /datasets/{dataset_id}` requires ownership verification before executing any storage, vector, or database cleanup:
  ```python
  meta = dataset_manager.get_metadata(clean_id, user_id=user_id)
  if meta is None:
      raise HTTPException(status_code=404, detail="Dataset not found.")
  ```
- If User B attempts to delete User A's dataset, `meta` evaluates to `None`, returning `404 Not Found`.
- No parquet files, metadata JSON, ChromaDB vectors, database rows, or prompt caches belonging to User A are touched.
- User A's dataset remains 100% accessible via `/stats`, `/filter`, `/chat`, and `/datasets`.

---

## 7. Phase 03.2 & 03.3: Canonical Fail-Closed Storage Authorization & Quarantine Architecture

### 7.1 Canonical Fail-Closed Contract Across All Ordinary Operations
In Phase 03.3, all ambiguity between engine-level and manager-level missing-owner behavior was eliminated so that every ordinary storage operation enforces a single, strict fail-closed contract via `_resolve_valid_owner(user_id)`:
- **`InMemoryStorageEngine` & `DiskStorageEngine` (`get`, `get_metadata`, `delete`, `exists`, `list_ids`)**:
  - Whenever `user_id` is `None`, empty (`""`), whitespace (`"   "`), or malformed (path traversal or control characters), `_resolve_valid_owner(user_id)` returns `None` and the operation immediately fails closed (`None` for `get`/`get_metadata`, `False` for `exists`/`delete`, `[]` for `list_ids`).
  - Missing owner context (`user_id=None`) can **neither** access/enumerate tenant-owned resources **nor** access/enumerate/delete unowned legacy root-level or in-memory resources.
  - Legacy pre-Phase-03 unit tests in `test_category_mixed_types.py`, `test_dataset_deletion_lifecycle.py`, `test_serverless_lifecycle.py`, `test_chat_filters.py`, and `test_rag_deep_verification.py` were updated to supply an explicit `user_id` rather than relying on a fail-open `user_id=None` root fallback.
- **`DatasetManager` (`get_dataset`, `get_metadata`, `delete_dataset`, `exists`, `list_datasets`, `update_indexing_status`, `update_rag_metadata`)**:
  - Every ordinary method resolves `clean_user = _resolve_valid_owner(user_id)` and immediately fails closed when `clean_user is None`.
  - `update_indexing_status` and `update_rag_metadata` no longer scan `_engine._metadata` or `storage_dir.iterdir()` when `user_id` is omitted, closing any owner-discovery mutation path.
  - `delete_dataset` returns `False` immediately when `clean_user is None` and never invokes unscoped vector deletion.
- **Ordinary Tenant Quarantine**:
  - When an authenticated tenant (`user_id="user_B"`) attempts to access an unowned resource (`meta.get("user_id") is None`), the storage engine returns `None`/`False` and excludes it from `list_ids`. Authenticated tenants cannot read, modify, delete, or list unowned legacy resources.

### 7.2 Restricted Internal Maintenance Operations & Health Check Non-Disclosure
For legitimate internal quarantine inspection and liveness checks:
- **`list_unowned_quarantined_datasets_internal()`**: Dedicated internal maintenance method across all storage engines and `DatasetManager` to list unowned legacy resources only. Strictly excludes any dataset possessing an authoritative tenant owner.
- **`get_unowned_quarantined_dataset_internal(dataset_id)`**: Dedicated internal maintenance method to retrieve unowned legacy resources only. Strictly rejects any dataset possessing an authoritative tenant owner.
- **`count_total_datasets_internal()`**: Internal telemetry helper returning total dataset count without exposing IDs or content.
- **Non-Disclosing Health Check (`GET /health`, `GET /api/health`)**: Returns static `"datasets_loaded": 0` without calling `dataset_manager.list_datasets()`, ensuring unauthenticated health probes never enumerate or disclose tenant dataset inventory or global aggregates. In contrast to this static inventory value, the `"database"` field is dynamic, evaluating active database connectivity via `await check_db_health(timeout=2.0)` (returning `"healthy"`, `"unhealthy"`, or `"disabled"`).
- **Public API Isolation**: No public or authenticated API route in `backend/app.py` or `api/` exposes or connects to the internal quarantine maintenance methods.

### 7.3 Test Fixture & Teardown Safety Guard
- **`DiskStorageEngine._is_safe_ephemeral_test_dir()` & `_internal_purge_all()`**: Refuses to purge any directory that matches or resides inside `settings.dataset_storage_dir` or `./data/datasets`, or that lies outside the OS temporary root (`tempfile.gettempdir()`).
- **`backend/tests/conftest.py` (`reset_state`)**: Automatically isolates `app.state.dataset_manager._engine` and `dataset_manager._engine` to an ephemeral `InMemoryStorageEngine()` whenever the configured engine points to a non-ephemeral disk path, guaranteeing that running `pytest` can never write to or delete persistent development datasets.

---

## 8. Non-Disclosing Security Policy

To prevent resource enumeration and metadata exposure:
- When an authenticated user requests a dataset or job that belongs to another user (or that does not exist), the backend **always** returns `404 Not Found` with a generic message (`"Dataset not found."` or `"Job not found."`).
- The backend never responds with `403 Forbidden` for existing foreign resources, preventing attackers from confirming resource existence.

---

## 9. Verification Evidence & Test Suite Metrics

### 9.1 Phase 03, 03.2 & 03.3 Isolation Regression Suite (`backend/tests/test_user_isolation.py`)
All 17 comprehensive tests pass with 100% green status:
1. `test_unauthenticated_requests_fail_closed`: Verifies 401 on private GET, POST, and DELETE endpoints.
2. `test_user_a_upload_and_scoped_listing`: Proves User A's uploads are listed for User A and absent for User B.
3. `test_cross_tenant_access_returns_non_disclosing_404`: Validates non-disclosing 404 across `/stats`, `/filter`, `/categories`, `/chat`, and `/datasets/{id}`.
4. `test_vector_store_strict_tenant_isolation`: Verifies ChromaDB compound metadata filtering (`$and` dataset_id + user_id) on search and delete.
5. `test_context_cache_tenant_scoping`: Proves compound key cache isolation (`f"{user_id}:{dataset_id}"`).
6. `test_forged_client_supplied_user_id_ignored`: Proves forged headers/payloads cannot override server-verified user identity.
7. `test_legacy_unowned_resource_quarantine`: Proves unowned/legacy datasets are completely inaccessible across `/stats`, `/filter`, `/categories`, `/chat`, `/datasets/{id}`, and `DELETE` on both in-memory and disk engines.
8. `test_path_traversal_attempts_fail_closed`: Confirms path traversal tokens fail closed.
9. `test_disk_storage_engine_tenant_hierarchy`: Confirms disk storage partitions into `<storage_dir>/<user_id>/` subdirectories.
10. `test_authorized_owner_full_lifecycle`: Confirms end-to-end upload -> stats -> filter -> details -> delete lifecycle for authorized owners.
11. `test_background_job_user_isolation`: Confirms background processing job status querying is scoped strictly to job owner.
12. `test_real_chromadb_synthetic_tenants_collision_isolation`: Real ChromaDB PersistentClient test verifying strict tenant isolation under identical dataset_id collision.
13. `test_cross_tenant_deletion_leaves_owner_intact`: Proves User B cannot delete User A's dataset, and User A's dataset remains 100% functional afterward.
14. `test_database_ownership_integrity_and_migration_state`: Verifies ORM foreign keys, CASCADE rules, and Alembic migration discovery.
15. `test_phase_03_2_fail_closed_storage_authorization`: Direct programmatic verification across `InMemoryStorageEngine`, `DiskStorageEngine`, and `DatasetManager` verifying that missing/empty/malformed `user_id` fails closed on both owned and unowned resources across `get`, `get_metadata`, `exists`, `delete`, and `list_ids`.
16. `test_listing_operations_fail_closed_and_quarantine_legacy_resources`: Direct programmatic verification proving `list_datasets(None)` and `list_ids(None)` return `[]`, authenticated tenants cannot enumerate legacy unowned resources, and `list_unowned_quarantined_datasets_internal()` inspects only unowned resources.
17. `test_phase_03_3_canonical_storage_contract_and_teardown_guard`: Verifies that `list_ids` and `list_datasets` return `[]` for `None`/`""`/`"   "`/traversal/null-byte owners, `update_indexing_status` and `update_rag_metadata` fail closed without a valid owner, `/health` and `/api/health` report `datasets_loaded == 0` without calling `list_datasets(user_id=None)`, and `DiskStorageEngine._internal_purge_all()` refuses to purge `settings.dataset_storage_dir`.

**Result**: **17 passed in 3.56s (100% green)**.

### 9.2 Storage & Lifecycle Regression Suites
- Command: `backend\.venv\Scripts\pytest backend\tests\test_category_mixed_types.py backend\tests\test_dataset_deletion_lifecycle.py backend\tests\test_serverless_lifecycle.py backend\tests\test_dataset_context_cache.py backend\tests\test_deployment_architecture.py -vv`
- **Result**: **45 passed in 7.08s (100% green)**.

### 9.3 Complete Backend Test Suite (`backend/tests/`)
- Total tests executed: 229
- **Result**: **228 passed, 1 skipped, 0 failed in 37.99s (100% passing)**.
- **Skipped Test Reconciliation & Verification**:
  - Empirical execution logs (`task-855.log:644` and `task-734.log:644`) verify that the single skipped test is `backend/tests/test_stats.py::test_real_calorix_datasets_stats_through_api`. The skip condition is `@pytest.mark.skipif(not CALORIX_AVAILABLE)` because optional CaloriX CSV benchmark fixtures are not present in the default repository test environment.
  - An earlier report referenced `test_email_delivery_live_smtp`; repository code inspection confirms that no test with that identifier exists. In `backend/tests/test_auth.py`, email delivery tests execute deterministically in CI via `FakeEmailProvider`, while unconfigured SMTP environments correctly fail closed with `EmailConfigurationError` (all 27 auth tests pass). Live external SMTP network testing is not executed in automated test runs.

### 9.4 PostgreSQL Live Database Integration Suite (`backend/tests/test_database.py`)
- Live testing against PostgreSQL `datalens_test`:
- **Result**: **15 passed in 3.29s (100% green)**.

### 9.5 Frontend Unit & Accessibility Suite (`frontend/src/`)
- Total tests: 55
- **Result**: **55 passed in 4.12s (100% green)**.

### 9.6 Frontend Production Build
- Command: `npm run build`
- Output: `vite build` completed in 16.63s with 0 errors across 2,795 transformed modules.

### 9.7 Playwright End-to-End Browser Suite (`frontend/e2e/run_e2e.js`)
- Command: `npm run test:e2e`
- Target: Vite preview server at `http://localhost:4199/` with Headless Chromium.
- Tests:
  - Scenario A: Application loads successfully with expected title, brand logo, and hero elements.
  - Scenario B: Dataset ingestion transitions workspace to active dashboard and displays dataset metrics.
  - Scenario C: Table search and row controls dynamically update displayed records and count.
  - Scenario D: Keyboard navigation highlights interactive controls with visible focus indicators.
  - Scenario E: API rejection presents a clean, non-disruptive user-visible error banner.
  - Scenario F: Unauthenticated access redirects to /login rendering full authentication interface.
- **Result**: **6 passed, 0 failed in 33.63s (100% green)**.
- **Critical Test Architecture Distinction**:
  - The 6 Playwright scenarios run against static preview assets using Playwright request interception (`page.route('**/auth/refresh*', ...)` and `page.route('**/api/upload', ...)`).
  - This verifies client-side UI rendering, DOM transitions, error displays, and keyboard accessibility against mock API contracts.
  - **It does NOT connect to or execute requests against a live FastAPI backend.**

---

## 10. Phase 03.4 Formal Closure & Verification Limitation Register

### 10.1 Formal Phase Status
- **Phase**: 03.4 (Authorization, Tenant Isolation, Fail-Closed Storage & Final Verification Gap Closure)
- **Status**: **Closed — verification completed with documented limitations**
- **Date**: October 2026

### 10.2 Empirical Verification Summary
| Verification Scope | Target Command | Result / Metrics | Status |
|---|---|---|---|
| Public Health Contract | `pytest backend/tests/test_limits_and_errors.py backend/tests/test_user_isolation.py -k "health"` | 2 passed | **Verified** |
| Tenant Isolation Suite | `pytest backend/tests/test_user_isolation.py` | 17 passed | **Verified** |
| Complete Backend Suite | `pytest backend/tests` | 228 passed, 1 skipped, 0 failed | **Verified** |
| PostgreSQL DB Integration | `pytest backend/tests/test_database.py` | 15 passed (live `datalens_test`) | **Verified** |
| Frontend Production Build | `npm run build` | Exit code 0, 2,795 modules, 16.63s | **Verified** |
| Playwright Browser E2E | `npm run test:e2e` | 6 passed, 0 failed, 33.63s | **Verified (Mocked APIs)** |
| Working-Tree Formatting | `git diff --check` | Exit code 0, clean whitespace | **Verified** |

### 10.3 Documented Limitations & Verification Boundary Register
1. **Public Health Non-Disclosure Contract**:
   - Both `/health` and `/api/health` return static `"datasets_loaded": 0`, while the `"database"` status field dynamically reflects active PostgreSQL connectivity via `await check_db_health(timeout=2.0)` (returning `"healthy"`, `"unhealthy"`, or `"disabled"`).
   - The endpoints never call `dataset_manager.list_datasets()` or internal dataset counters, ensuring unauthenticated infrastructure probes receive zero tenant dataset inventory disclosures or global tenant aggregates.
2. **Playwright Mocking vs. Genuine Full-Stack Integration**:
   - The 6 passing Playwright scenarios in `frontend/e2e/e2e.test.js` intercept and mock network traffic (`**/auth/refresh*` and `**/api/upload`) using `page.route()`.
   - The suite thoroughly validates client-side UI rendering, DOM state transitions, error banners, and keyboard accessibility, but **does not execute live HTTP requests against the FastAPI backend**.
3. **Outstanding Live Frontend-to-Backend E2E Gap**:
   - The repository currently lacks an automated multi-process test harness to simultaneously orchestrate a live Uvicorn instance, an initialized PostgreSQL test database, seeded tenant authentication cookies, and proxied browser traffic.
   - Live full-stack browser-to-backend integration testing remains an open gap deferred to future E2E automation cycles.
4. **PostgreSQL Native Row-Level Security (RLS) Residual Risk**:
   - PostgreSQL RLS is **not enabled** on application database tables (`pg_policies` count: 0).
   - Multi-tenant isolation is enforced strictly at the application software layer (FastAPI dependency injection and SQLAlchemy `WHERE user_id = current_user.id` filters).
   - Direct database access via `datalens_app` bypasses isolation; native database RLS remains an open defense-in-depth recommendation.
5. **Skipped Test Traceability & Reconciliation**:
   - Empirical inspection of captured pytest execution logs (`task-855.log:644` and `task-734.log:644`) confirms that the single skipped test in the 229-test backend suite is `backend/tests/test_stats.py::test_real_calorix_datasets_stats_through_api` (skipped via `@pytest.mark.skipif(not CALORIX_AVAILABLE)` because optional CaloriX CSV fixtures are not bundled in repository test data).
   - An earlier report referenced a test named `test_email_delivery_live_smtp`; code and task log audits confirm that no test with that identifier exists in the codebase. In `backend/tests/test_auth.py`, email delivery tests use `FakeEmailProvider` or test unconfigured error handling via `test_smtp_provider_unconfigured_raises_configuration_error`, and all 27 tests in `test_auth.py` pass without skips. Live external network SMTP delivery tests are not included in the automated test suite.

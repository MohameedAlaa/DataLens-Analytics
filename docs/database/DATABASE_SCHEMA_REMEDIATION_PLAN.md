# DataLens Analytics 2.0 — Database & Migration Remediation Plan
# Stage 1: Principal Database Architecture Planning

**Mission ID:** `DL-RUNTIME-STABILIZATION-01`  
**Stage:** Stage 1 — Database and Migration Remediation Planning (`STRICT READ-ONLY PLANNING`)  
**Date:** December 4, 2026  
**Target Database:** `datalens_dev` (`PostgreSQL 18.6`, schema `public`)  
**Revalidated Current Revision:** `0003_reports_and_items`  
**Revalidated Repository Head:** `0005_job_queue_schema`  
**Implementation Readiness:** **`READY FOR GATE 2 APPROVAL`**

---

## 1. Mission Control Header

| Field | Value |
| :--- | :--- |
| **Mission ID** | `DL-RUNTIME-STABILIZATION-01` |
| **Stage & Authorization** | **Stage 1 ONLY** — explicitly authorized for read-only repository inspection, read-only database revalidation, deep migration audit, backup/recovery design, and creation of `DATABASE_SCHEMA_REMEDIATION_PLAN.md`. **Zero** database mutations, **zero** backups created, **zero** source/config/migration edits, **zero** tests or services started/stopped. |
| **Repository Baseline (Freshly Captured)** | Root: `C:/Users/moham/OneDrive/Desktop/AI projects/DataLens-Analytics`<br>Branch: `fix/engineering-health-check`<br>HEAD: `27caa476ffa688fdcd7d996ae07d479132cced6a`<br>Staged files: `0`<br>Tracked working-tree changes: `52` (`49 M`, `3 D`; `+8079 / -1243` lines)<br>Untracked entries (before creating this plan): `120` (`119` pre-existing + `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md` from Stage 0) |
| **Skills Consulted** | 1. `postgresql` (`C:/Users/moham/.gemini/config/skills/postgresql/SKILL.md`) — guided PostgreSQL 18.6 type, constraint, partial/composite index, transactional DDL, default-value rewrite, and FK-indexing audit.<br>2. `database-migrations-sql-migrations` (`C:/Users/moham/.gemini/config/skills/database-migrations-sql-migrations/SKILL.md`) — guided pre/post-migration validation design, transactional safety, and rollback/disaster recovery planning.<br>3. `postgres-best-practices` (`C:/Users/moham/.gemini/config/skills/postgres-best-practices/SKILL.md`) — guided locking, concurrency, schema-design, and connection/quiescence risk evaluation. |
| **MCP / External Tools Used** | None required for Stage 1 read-only planning. |
| **Authorized New File** | `DATABASE_SCHEMA_REMEDIATION_PLAN.md` (repository root). All existing files and `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md` remain untouched. |
| **Database Mutations Performed** | **None.** Every PostgreSQL query ran inside `SET TRANSACTION READ ONLY` and ended with an explicit `ROLLBACK`. |
| **Next Approval Requirement** | Separate, explicit owner approval at **Gate 2** before creating backups, snapshots, or executing Alembic migrations against `datalens_dev`. |

---

## 2. Executive Summary

Fresh read-only revalidation confirms that DataLens Analytics 2.0's development PostgreSQL database (`datalens_dev`, PostgreSQL 18.6, owned by `datalens_app`) remains at Alembic revision **`0003_reports_and_items`**, two revisions behind the repository's single linear head **`0005_job_queue_schema`**.

- **Why both migrations are required (`CONFIRMED FACT`):**
  - `0004_ml_models` creates the missing `ml_models` and `dataset_storage_tombstones` tables, adds `datasets.uq_datasets_user_id_id`, and installs `fn_record_dataset_storage_tombstone()` + `trg_datasets_record_storage_tombstone`.
  - `0005_job_queue_schema` adds 3 activation columns + 3 CHECK constraints to `datasets`, adds 10 durable queue/lease columns to `processing_jobs`, enforces `processing_jobs.user_id NOT NULL`, swaps the single-column dataset FK for the composite tenant-matched FK `(user_id, dataset_id) -> datasets(user_id, id)`, and adds 5 CHECK constraints and 5 targeted indexes after running 9 fail-closed pre-flight data checks.
  - Because SQLAlchemy ORM models (`User`, `Dataset`, `ProcessingJob`, `MLModel`, `DatasetStorageTombstone`) require **all** objects from both `0004` and `0005`, upgrading only to `0004_ml_models` leaves `select(User)` broken on missing `0005` columns.
- **Data readiness (`CONFIRMED FACT`):** All 9 fail-closed pre-flight checks in `0005_job_queue_schema` freshly returned **`0` violations** across all 16 owned datasets and 14 pending `ingestion` processing jobs in `datalens_dev`.
- **Critical operational discoveries from Stage 1 audit (`CONFIRMED FACTS`):**
  1. **Honest correction of Stage 0 row-count summary:** Fresh live inspection (matching Stage 0's raw SQL output) confirms exact row counts in `datalens_dev`: `audit_logs=18`, `reports=4`, `report_items=4`, `otp_challenges=0`, `conversations=0`, `messages=0` (correcting transcription errors in Stage 0 Part D.6 prose, while confirming `users=4`, `accounts=1`, `sessions=35`, `datasets=16`, `processing_jobs=14`).
  2. **Hidden `alembic/env.py` `APP_ENV=production` trap:** Although `backend/alembic/env.py:13` captures `DATABASE_URL` before importing `db.config`, line `27` (`from db.config import normalize_database_url`) loads `<repo_root>/.env` into `os.environ`, injecting `APP_ENV=production` unless overridden in the invoking process environment! Because `alembic/env.py:111-115` unconditionally refuses protected targets when `APP_ENV == "production"`, the Gate 2 execution command **must** scope `APP_ENV=development` to the migration process without editing `.env`.
  3. **PostgreSQL client tools location:** `pg_dump.exe`, `pg_restore.exe`, and `psql.exe` (all exact version `18.6`) are installed at `C:\Program Files\PostgreSQL\18\bin\` but are **not** on system `PATH`; Gate 2 commands must invoke them via full path.
  4. **Recommended approach (`ENGINEERING DECISION`):** Quiesce all application/worker processes -> verify zero concurrent sessions -> capture and validate a coordinated pre-migration backup (`pg_dump -Fc` preserving `datalens_app` ownership/privileges + SHA-256 + `pg_restore --list` + coordinated snapshot of `dataset_storage`, `model_storage`, `chroma_db`) outside the Git repo -> run guarded Alembic upgrade (`0003` -> `0004` -> `0005`) with explicit `DATABASE_URL`, `APP_ENV=development`, and `-x allow_protected_db=1 -x confirm_db=datalens_dev` -> execute full post-migration verification before restarting services.

---

## 3. Evidence Inventory

### 3.1 Freshly Verified Stage 1 Facts (`CONFIRMED FACTS` — December 4, 2026)

| ID | Category | Freshly Verified Evidence | Source |
| :--- | :--- | :--- | :--- |
| `E-01` | Git Baseline | Branch `fix/engineering-health-check`, HEAD `27caa476ffa688fdcd7d996ae07d479132cced6a`, `STAGED=0`, `TRACKED_MOD=49`, `TRACKED_DEL=3` (`52` tracked changes, `+8079/-1243`), `UNTRACKED=120` (`119` pre-existing + `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md`). | `git status --short`, `git diff --shortstat`, `git rev-parse` |
| `E-02` | Live DB Identity | `current_database()='datalens_dev'`, `current_schema()='public'`, `current_schemas(true)=['pg_catalog', 'public']`, `current_user='datalens_app'`, `db_owner='datalens_app'`, PostgreSQL `18.6` (Windows x86_64), encoding `UTF8`, size `9,385,663` bytes (~8.95 MiB). | Read-only SQL (`SET TRANSACTION READ ONLY`) |
| `E-03` | Role & Catalog | `datalens_app`: `rolsuper=False`, `rolcreatedb=False`, `rolcreaterole=False`, `rolcanlogin=True`, `rolbypassrls=False`. Owns `datalens_dev`, schema `public`, and all 12 tables in `public`. Extensions: `plpgsql 1.0` only. Large objects: `0`. GUCs: `search_path='"$user", public'`, `lock_timeout='0'`, `statement_timeout='0'`, `idle_in_transaction_session_timeout='0'`. | Read-only SQL (`pg_roles`, `pg_tables`, `pg_extension`, `pg_largeobject_metadata`, `SHOW`) |
| `E-04` | Live Revision & Schema | `alembic_version=['0003_reports_and_items']`; single repository head `0005_job_queue_schema`; `ml_models` and `dataset_storage_tombstones` absent in all schemas; `public_functions=[]`, `public_triggers=[]`; `datasets` missing 3 `0005` cols; `processing_jobs` missing 10 `0005` cols. | Read-only SQL + `alembic heads` |
| `E-05` | Live Row Counts & Preflight | Exact row counts: `users=4`, `accounts=1`, `sessions=35`, `otp_challenges=0`, `datasets=16` (16 owned, 0 unowned), `conversations=0`, `messages=0`, `processing_jobs=14` (all 14 `ingestion`/`pending`), `audit_logs=18`, `reports=4`, `report_items=4`, `alembic_version=1`. All 9 `0005` pre-flight queries returned **`0` violations**. Active connections to `datalens_dev`: `1` (the read-only probe itself). | Read-only SQL (`SET TRANSACTION READ ONLY`) |
| `E-06` | `alembic/env.py` Audit | Line `13` captures `_INITIAL_ENV_DATABASE_URL` before `db.config`, preventing `.env` `DATABASE_URL` fallback; line `27` imports `db.config`, which loads `.env`'s `APP_ENV=production` into `os.environ` unless pre-set; line `112` blocks protected DBs under `APP_ENV=production`; lines `311-318` wrap `run_migrations()` in a single transaction (`transaction_per_migration` not enabled). | `backend/alembic/env.py:12-35, 101-133, 259-342` |
| `E-07` | PG Client Tools & Disk | `pg_dump`, `pg_restore`, `psql` are **NOT on `PATH`**, but exist at `C:\Program Files\PostgreSQL\18\bin\` — all version **`18.6`** (exact match with server `18.6`). Drive `C:` has **`29.44 GiB` free** (`923.09 GiB` used). | `Get-Command`, `& ...\bin\pg_*.exe --version`, `Get-PSDrive C` |
| `E-08` | Cross-Storage Footprint | `dataset_storage/`: `18` files (`17,952` bytes / ~17.5 KiB); `model_storage/`: `0` files (`0` bytes); `chroma_db/`: `11` files (`190,831,788` bytes / ~182.0 MiB); `data/`: `1` file (`279,992` bytes / ~273.4 KiB). | Read-only `Get-ChildItem` metadata aggregation |
| `E-09` | Reference DB Check | `datalens_test` is at `alembic_version=['0005_job_queue_schema']` with `14` public tables; exact constraint/index definitions verified (including `Base.metadata` `naming_convention` double-prefix behavior on `0004` CHECK constraints). | Read-only SQL against `datalens_test` |

### 3.2 Historical Stage 0 Findings & Reconciliation

| Item | Historical Stage 0 Claim | Stage 1 Revalidation Outcome |
| :--- | :--- | :--- |
| `datalens_dev` revision (`0003_reports_and_items`) & head (`0005_job_queue_schema`) | Reported in Stage 0 | **CONFIRMED** unchanged (`E-04`). |
| Missing `ml_models`, `dataset_storage_tombstones`, and `0005` columns | Reported in Stage 0 | **CONFIRMED** unchanged (`E-04`). |
| 9 pre-flight validation checks (`0` violations) | Reported in Stage 0 | **CONFIRMED** still `0` violations (`E-05`). |
| Stage 0 Part D.6 row-count prose (`otp_challenges=2`, `conversations=7`, `messages=29`, `audit_logs=7`, `reports=2`, `report_items=11`) | Misquoted in Stage 0 Part D.6 prose | **CORRECTED (`E-05`):** Actual live `datalens_dev` counts (consistent with Stage 0 Step 50 raw SQL output) are `otp_challenges=0`, `conversations=0`, `messages=0`, `audit_logs=18`, `reports=4`, `report_items=4`. All Gate 2 verification gates must use the freshly verified baseline in Section 8. |
| Stage 0 assumption that `alembic/env.py` does not import `db.config` | Inferred in Stage 0 | **REJECTED / CORRECTED (`E-06`):** `alembic/env.py:27` *does* import `db.config`, which loads `.env`'s `APP_ENV=production` into `os.environ`. Section 10 explicitly accounts for this. |

---

## 4. Current Database Identity

| Attribute | Verified Value (`datalens_dev`) | Reference Value (`datalens_test`) |
| :--- | :--- | :--- |
| **Sanitized URL** | `postgresql+asyncpg://***@localhost:5432/datalens_dev` | `postgresql+asyncpg://***@localhost:5432/datalens_test` |
| **PostgreSQL Server Version** | `PostgreSQL 18.6` (64-bit Windows MSVC 19.44) | `PostgreSQL 18.6` (64-bit Windows MSVC 19.44) |
| **`current_database()`** | `datalens_dev` | `datalens_test` |
| **`current_schema()`** | `public` | `public` |
| **`current_schemas(true)`** | `['pg_catalog', 'public']` | `['pg_catalog', 'public']` |
| **`SHOW search_path`** | `"$user", public` | `"$user", public` |
| **`current_user` / `session_user`** | `datalens_app` / `datalens_app` | `datalens_app` / `datalens_app` |
| **Database Owner (`datdba`)** | `datalens_app` | `datalens_app` |
| **Schema Owners** | `public` -> `datalens_app`; `pg_catalog` / `information_schema` -> `postgres` | Same |
| **Role Privileges (`datalens_app`)** | `LOGIN` only (`rolsuper=False`, `rolcreatedb=False`, `rolcreaterole=False`, `rolbypassrls=False`) | Same |
| **Installed Extensions** | `plpgsql` `1.0` (`pg_catalog`) | `plpgsql` `1.0` (`pg_catalog`) |
| **Large Objects** | `0` | N/A |
| **Database Size** | `9,385,663` bytes (~8.95 MiB) | Reference only |
| **Timeout GUCs** | `lock_timeout=0`, `statement_timeout=0`, `idle_in_transaction_session_timeout=0` | Default |
| **Current `alembic_version`** | **`0003_reports_and_items`** | `0005_job_queue_schema` |
| **Physical Tables in `public`** | `12` (`ml_models` and `dataset_storage_tombstones` absent) | `14` (all tables present) |
| **Functions / Triggers in `public`** | `0` / `0` | `fn_record_dataset_storage_tombstone` / `trg_datasets_record_storage_tombstone` |

---

## 5. Alembic Migration Graph

Inspected `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`, and all five files under `backend/alembic/versions/`.

- **Heads (`alembic heads`):** Exactly **1** head (`0005_job_queue_schema`). No branches (`branch_labels = None` on all revisions), no cross-branch `depends_on` (`None` on all revisions).

| Order | Revision ID | `down_revision` | File | Create Date | Status on `datalens_dev` |
| :---: | :--- | :--- | :--- | :---: | :---: |
| 1 | `0001_initial_schema` | `None` | `0001_initial_schema.py` | 2026-10-22 | Applied |
| 2 | `0002_user_isolation` | `0001_initial_schema` | `0002_user_isolation.py` | 2026-10-23 | Applied |
| 3 | `0003_reports_and_items` | `0002_user_isolation` | `0003_reports_and_items.py` | 2026-10-31 | **Applied (CURRENT)** |
| 4 | `0004_ml_models` | `0003_reports_and_items` | `0004_ml_models.py` | 2026-11-06 | **PENDING** |
| 5 | `0005_job_queue_schema` | `0004_ml_models` | `0005_job_queue_schema.py` | 2026-11-21 | **PENDING (HEAD)** |

**Transaction Semantics (`backend/alembic/env.py:309-319`):**
`context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)` does **not** set `transaction_per_migration=True`. On PostgreSQL, `alembic upgrade head` therefore executes `0004_ml_models`, `0005_job_queue_schema`, and the `alembic_version` update inside **one atomic database transaction** (an error in `0005` rolls back `0004` as well). Running `upgrade 0004_ml_models` followed by `upgrade 0005_job_queue_schema` commits each migration in its own transaction (evaluated in Section 10.3).

---

## 6. Migration 0004 Technical Analysis (`0004_ml_models.py`)

**File:** `backend/alembic/versions/0004_ml_models.py` (372 lines; `revision="0004_ml_models"`, `down_revision="0003_reports_and_items"`).

### 6.1 Upgrade Operations Inventory (PostgreSQL Execution Path)

| Step | Operation & Target Object | Detailed Specification (Types, Defaults, Nullability, Constraints, Indexes) | Dependencies & Locks | Potential Failure Conditions |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `CREATE TABLE public.dataset_storage_tombstones` (`lines 132-203`) | **12 columns:** `dataset_id UUID PK NOT NULL`; `user_id UUID NULL`; `dataset_storage_path VARCHAR(1024) NOT NULL`; `model_storage_path VARCHAR(1024) NULL`; `models_cleared BOOLEAN NOT NULL DEFAULT false`; `dataset_files_cleared BOOLEAN NOT NULL DEFAULT false`; `vectors_cleared BOOLEAN NOT NULL DEFAULT false`; `cache_cleared BOOLEAN NOT NULL DEFAULT false`; `retry_count INTEGER NOT NULL DEFAULT 0`; `last_error TEXT NULL`; `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`; `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`.<br>**No FKs** (intentional: survives dataset & user deletion).<br>**3 CHECKs:** `retry_count >= 0`; relative path guard (`NOT LIKE '/%'`, `NOT LIKE '\%'`, `NOT LIKE '%..%'`); legacy coherence (`(user_id IS NOT NULL AND model_storage_path IS NOT NULL) OR (user_id IS NULL AND model_storage_path IS NULL AND models_cleared = true)`).<br>**Naming note:** Because `Base.metadata` sets `"ck": "ck_%(table_name)s_%(constraint_name)s"` and `0004` omits `conv()`, PostgreSQL creates double-prefixed/truncated names matching `datalens_test` (`ck_dataset_storage_tombstones_ck_dataset_storage_tombst_41e9`, `_43c0`, `_b1f9`). | New table — zero lock contention on existing tables. | Table name collision (verified absent in `datalens_dev`). |
| **2** | `CREATE INDEX` on `dataset_storage_tombstones` (`lines 204-215`) | `ix_dataset_storage_tombstones_user_id (user_id)`, `ix_dataset_storage_tombstones_created_at (created_at)`. | New empty table (instant). | Index name collision (absent). |
| **3** | `ALTER TABLE public.datasets ADD CONSTRAINT uq_datasets_user_id_id UNIQUE (user_id, id)` (`line 222`) | Composite unique constraint on existing `datasets(user_id, id)` (distinct from existing non-unique index `ix_datasets_user_id_id`). Required target for composite FKs in `ml_models` (`0004`) and `processing_jobs` (`0005`). | Acquires **`ACCESS EXCLUSIVE`** lock on `datasets`; scans 16 rows and builds unique B-tree index `uq_datasets_user_id_id`. | Duplicate `(user_id, id)` pairs (impossible because `id` is already PK on `datasets`). Blocked if another session holds a lock on `datasets`. |
| **4** | `CREATE TABLE public.ml_models` (`lines 225-314`) | **24 columns:** `id UUID PK NOT NULL`, `user_id UUID NOT NULL`, `dataset_id UUID NOT NULL`, `name VARCHAR(255) NOT NULL DEFAULT 'Trained Model'`, `target_column VARCHAR(255) NOT NULL`, `problem_type VARCHAR(50) NOT NULL`, `algorithm_name VARCHAR(100) NOT NULL`, `status VARCHAR(50) NOT NULL DEFAULT 'active'`, `artifact_path VARCHAR(1024) NOT NULL`, `artifact_size_bytes BIGINT NOT NULL DEFAULT 1`, `artifact_checksum VARCHAR(64) NOT NULL`, `metrics JSONB NOT NULL`, `feature_schema JSONB NOT NULL`, `selected_features JSONB NOT NULL`, `feature_drivers JSONB NULL`, `baseline_scenario JSONB NULL`, `baseline_prediction DOUBLE PRECISION NULL`, `baseline_predicted_class VARCHAR(255) NULL`, `baseline_probabilities JSONB NULL`, `training_metadata JSONB NULL`, `idempotency_key VARCHAR(128) NULL`, `request_fingerprint VARCHAR(64) NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`.<br>**2 FKs:** `fk_ml_models_user_id_users (user_id -> users.id ON DELETE CASCADE)`; `fk_ml_models_user_dataset_datasets ((user_id, dataset_id) -> datasets(user_id, id) ON DELETE CASCADE)`.<br>**1 UQ:** `uq_ml_models_idempotency (user_id, dataset_id, idempotency_key)`.<br>**5 CHECKs:** `status IN (...)`, `problem_type IN (...)`, `length(artifact_checksum) = 64`, relative `artifact_path`, `artifact_size_bytes > 0` (named `ck_ml_models_ck_ml_models_*` via `Base.metadata` convention). | Depends on Step 3 (`uq_datasets_user_id_id`). FK creation acquires **`SHARE ROW EXCLUSIVE`** locks on `users` and `datasets` (already holding `ACCESS EXCLUSIVE` on `datasets` from Step 3). | Table collision (absent); missing `uq_datasets_user_id_id` (created in Step 3); lock conflict on `users`. |
| **5** | `CREATE INDEX` on `ml_models` (`lines 315-324`) | 5 B-tree indexes: `ix_ml_models_user_id`, `ix_ml_models_dataset_id`, `ix_ml_models_user_id_dataset_id`, `ix_ml_models_status`, `ix_ml_models_created_at`. | New empty table (instant). | Index collision (absent). |
| **6** | `CREATE OR REPLACE FUNCTION fn_record_dataset_storage_tombstone()` + `CREATE TRIGGER trg_datasets_record_storage_tombstone AFTER DELETE ON datasets FOR EACH ROW` (`lines 34-124, 327-330`) | PL/pgSQL trigger function executing after every `DELETE` row on `datasets`: computes expected relative storage paths (`<user_id>/<id>` for owned, `<id>` + `models_cleared=TRUE` for legacy unowned), locks existing tombstone (`SELECT ... FOR UPDATE`), fails closed (`ERRCODE = 'integrity_constraint_violation'`) on ownership/path conflicts, preserves completed flags on matching rows, or inserts a new tombstone row. | Requires `plpgsql` extension (verified installed) and **`SHARE ROW EXCLUSIVE`** (already holding `ACCESS EXCLUSIVE` on `datasets`). | Missing `plpgsql` (verified present); insufficient function-creation privilege in `public` (verified `datalens_app` owns `public`). |

### 6.2 ORM Parity Verification (`0004_ml_models.py` vs. `backend/db/models/ml_model.py` & `core.py`)

- Every column name, data type, nullability, default, PK, composite FK, unique constraint, CHECK predicate, index, and trigger behavior matches `MLModel` (`ml_model.py:151-391`), `DatasetStorageTombstone` (`ml_model.py:393-504`), and `Dataset.uq_datasets_user_id_id` (`core.py:44`). Verified 100% identical to `datalens_test` (`E-09`).

### 6.3 Migration 0004 Downgrade & Irreversibility Analysis (`lines 336-372`)

`downgrade()` executes in valid dependency order:
1. Drops `trg_datasets_record_storage_tombstone` on `datasets` and `fn_record_dataset_storage_tombstone()`.
2. Drops the 5 indexes and `DROP TABLE ml_models`.
3. Drops `uq_datasets_user_id_id` on `datasets` (requires `0005` to be downgraded first, since `0005`'s `fk_processing_jobs_user_dataset_datasets` depends on `uq_datasets_user_id_id`).
4. Drops the 2 indexes and `DROP TABLE dataset_storage_tombstones`.

**Irreversibility & Data-Loss Classification (`CONFIRMED FACT`):**
- **Immediately after migration (0 rows written to `ml_models` and `dataset_storage_tombstones`):** Schema-only reversal loses no pre-existing `0003` data, though point-in-time backup restoration remains cleaner and safer.
- **After ANY application use post-migration (`UNSAFE FOR DATA PRESERVATION`):**
  - `DROP TABLE ml_models` **permanently destroys all trained ML model metadata rows** while leaving orphaned `.joblib` artifacts on disk under `model_storage/`.
  - `DROP TABLE dataset_storage_tombstones` **permanently destroys pending deletion recovery tombstones**, leaving orphaned Parquet files in `dataset_storage/`, vectors in `chroma_db/`, and `.joblib` files in `model_storage/` with no reconciler recovery trail.
  - Dropping the `AFTER DELETE` trigger immediately breaks durable deletion tracking for any subsequent dataset deletes.

---

## 7. Migration 0005 Technical Analysis (`0005_job_queue_schema.py`)

**File:** `backend/alembic/versions/0005_job_queue_schema.py` (665 lines; `revision="0005_job_queue_schema"`, `down_revision="0004_ml_models"`).

### 7.1 Nine Fail-Closed Pre-Flight Validation Checks (`lines 96-172`)

Runs automatically as Step 1 of `upgrade()` on live connections before any DDL. Fails closed with aggregate counts only (zero row mutations, zero backfills, zero PII leaked).

| # | Check Name | What It Validates & Why It Exists | Rejection Condition | Stage 0 Result | Fresh Stage 1 Result | Required Action If Violated |
| :-: | :--- | :--- | :--- | :---: | :---: | :--- |
| 1 | `null_job_user_id` | Every `processing_jobs` row has `user_id IS NOT NULL` (prerequisite for `ALTER COLUMN user_id SET NOT NULL`, D-03). | `COUNT(*) > 0` | `0` | **`0`** | Stop; inspect offending rows and explicitly approve ownership remediation before retrying. |
| 2 | `orphaned_dataset_ref` | Every `processing_jobs.dataset_id` references an existing `datasets.id`. | `COUNT(*) > 0` | `0` | **`0`** | Stop; investigate FK integrity anomaly; never auto-delete without approval. |
| 3 | `unowned_parent_dataset` | Parent `datasets.user_id IS NOT NULL` for every job (required for composite FK `(user_id, dataset_id) -> datasets(user_id, id)`). | `COUNT(*) > 0` | `0` | **`0`** | Stop; remediate legacy unowned dataset jobs explicitly. |
| 4 | `cross_tenant_owner_mismatch` | `processing_jobs.user_id = datasets.user_id` (enforces multi-tenant isolation, D-03). | `COUNT(*) > 0` | `0` | **`0`** | Stop immediately; treat as cross-tenant integrity incident and audit before touching rows. |
| 5 | `invalid_status` | `status IN ('pending', 'processing', 'completed', 'failed')` (prerequisite for D-01 CHECK). | `COUNT(*) > 0` | `0` | **`0`** | Stop; inspect legacy status values and design an explicitly approved status transition. |
| 6 | `blank_job_type` | `job_type IS NOT NULL AND length(trim(job_type)) > 0`. | `COUNT(*) > 0` | `0` | **`0`** | Stop; classify blank/NULL job records before retrying. |
| 7 | `legacy_processing_without_lease_metadata` | No existing rows have `status = 'processing'` (because `ck_processing_jobs_lease_coherence` requires non-null `locked_by`/`locked_at`/`lease_expires_at` and `claim_epoch >= 1` for `processing` rows). | `COUNT(*) > 0` | `0` | **`0`** | Stop; ensure workers finished or explicitly transition stale `processing` rows to `failed`/`pending` under approval. |
| 8 | `duplicate_active_vector_datasets` | At most 1 active (`pending`/`processing`) vector job (`ingestion` or `vector_rebuild`) per `dataset_id` (prerequisite for `uq_processing_jobs_active_vector_per_dataset`). | `COUNT(*) > 0` | `0` | **`0`** | Stop; inspect duplicate active vector jobs and explicitly deduplicate under approval. |
| 9 | `duplicate_active_non_vector_pairs` | At most 1 active (`pending`/`processing`) non-vector job per `(dataset_id, job_type)` (prerequisite for `uq_processing_jobs_active_non_vector_per_dataset_type`). | `COUNT(*) > 0` | `0` | **`0`** | Stop; inspect duplicate active jobs and explicitly resolve under approval. |

### 7.2 Schema Alterations in `0005_job_queue_schema.py` (PostgreSQL Path)

| Step | Target Table | Operations (`lines 221-513`) | ORM Parity & Existing Row Impact |
| :---: | :--- | :--- | :--- |
| **2** | `datasets` | Adds 3 columns:<br>• `indexing_status VARCHAR(32) NOT NULL DEFAULT 'PENDING'`<br>• `active_vector_version VARCHAR(64) NULL`<br>• `storage_state VARCHAR(32) NOT NULL DEFAULT 'AVAILABLE'`<br>Adds 3 CHECK constraints (using `op.f()` / `conv()`):<br>• `ck_datasets_indexing_status_valid` (`IN ('PENDING','PROCESSING','READY','FAILED')`)<br>• `ck_datasets_storage_state_valid` (`IN ('AVAILABLE','EPHEMERAL_EXPIRED')`)<br>• `ck_datasets_active_vector_version_non_empty` (`IS NULL OR length(trim(...)) > 0`). | Exact match with `Dataset` (`core.py:45-56, 98-113`). Preserves nullable `datasets.user_id`. All 16 existing datasets receive non-volatile defaults (`'PENDING'`, `NULL`, `'AVAILABLE'`) with zero data loss. |
| **3** | `processing_jobs` | Adds 10 columns:<br>• `claim_epoch BIGINT NOT NULL DEFAULT 0`<br>• `attempt_count INTEGER NOT NULL DEFAULT 0`<br>• `max_attempts INTEGER NOT NULL DEFAULT 4`<br>• `shutdown_yield_count INTEGER NOT NULL DEFAULT 0`<br>• `available_at TIMESTAMPTZ NOT NULL DEFAULT now()`<br>• `locked_by VARCHAR(128) NULL`<br>• `locked_at TIMESTAMPTZ NULL`<br>• `lease_expires_at TIMESTAMPTZ NULL`<br>• `worker_heartbeat_at TIMESTAMPTZ NULL`<br>• `completed_at TIMESTAMPTZ NULL`<br>Alters `user_id` to **`NOT NULL`**.<br>Drops `fk_processing_jobs_dataset_id_datasets` and creates composite tenant-matched FK **`fk_processing_jobs_user_dataset_datasets`** (`(user_id, dataset_id) -> datasets(user_id, id) ON DELETE CASCADE`), preserving `fk_processing_jobs_user_id_users`.<br>Adds 5 CHECK constraints:<br>• `ck_processing_jobs_status_valid`<br>• `ck_processing_jobs_job_type_non_empty`<br>• `ck_processing_jobs_counters_valid`<br>• `ck_processing_jobs_lease_coherence`<br>• `ck_processing_jobs_pending_completed_at_null`. | Exact match with `ProcessingJob` (`core.py:257-418`). All 14 existing rows (`status='pending'`, `job_type='ingestion'`, owned `user_id`) satisfy every new NOT NULL, FK, and CHECK constraint cleanly (`locked_*` = `NULL`, `completed_at` = `NULL`, `claim_epoch=0`, `attempt_count=0`, `max_attempts=4`). |
| **4** | `processing_jobs` | Creates 5 indexes:<br>• `uq_processing_jobs_active_vector_per_dataset` (`UNIQUE` partial on `(dataset_id)` WHERE active vector)<br>• `uq_processing_jobs_active_non_vector_per_dataset_type` (`UNIQUE` partial on `(dataset_id, job_type)` WHERE active non-vector)<br>• `ix_processing_jobs_pending_claim` (partial on `(job_type, available_at, created_at, id)` WHERE `status='pending'`)<br>• `ix_processing_jobs_processing_lease` (partial on `(lease_expires_at, id)` WHERE `status='processing' AND lease_expires_at IS NOT NULL`)<br>• `ix_processing_jobs_user_id_dataset_id` (B-tree on `(user_id, dataset_id)` supporting composite FK lookups). | Exact match with `ProcessingJob.__table_args__` (`core.py:297-340`) and verified against `datalens_test` (`E-09`). |

### 7.3 Migration 0005 Downgrade & Irreversibility Analysis (`lines 516-665`)

`downgrade()` executes in valid dependency order:
1. Drops the 5 new `processing_jobs` indexes.
2. Drops the 5 CHECK constraints on `processing_jobs`, drops `fk_processing_jobs_user_dataset_datasets`, recreates `fk_processing_jobs_dataset_id_datasets`, relaxes `user_id` to `nullable=True`, and drops all 10 queue columns (`completed_at` .. `claim_epoch`).
3. Drops the 3 CHECK constraints on `datasets` and drops `storage_state`, `active_vector_version`, `indexing_status`.

**Irreversibility & Data-Loss Classification (`CONFIRMED FACT`):**
- **Before any new queue/indexing writes occur:** Reverses cleanly to `0004_ml_models` without deleting existing `datasets` or `processing_jobs` rows.
- **After ANY post-migration ingestion, vector activation, or job execution (`UNSAFE FOR DATA PRESERVATION`):**
  - Dropping `datasets.indexing_status`, `active_vector_version`, and `storage_state` **permanently destroys active vector-version pointers**, desynchronizing PostgreSQL from ChromaDB vector collections.
  - Dropping the 10 `processing_jobs` columns **permanently destroys lease fencing (`claim_epoch`), retry counts (`attempt_count`), yield counts, completion timestamps, and lease ownership metadata**, risking duplicate job execution or lost failure forensics.

---

## 8. Existing Data Preservation Assessment

All user data in `datalens_dev` must remain 100% intact across the future Stage 2 upgrade.

| Table (`public`) | Owner | Stage 0 Prose (Historical) | Fresh Stage 1 Verified Count (`E-05`) | Expected Count After `0005` | Preservation Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `users` | `datalens_app` | 4 | **4** | **4** | Untouched by DDL; referenced by new FKs. |
| `accounts` | `datalens_app` | 1 | **1** | **1** | Untouched. |
| `sessions` | `datalens_app` | 35 | **35** | **35** | Untouched. |
| `otp_challenges` | `datalens_app` | 2 *(transcription error)* | **0** | **0** | Untouched. |
| `datasets` | `datalens_app` | 16 | **16** | **16** | 16/16 owned (`0` unowned); gains `uq_datasets_user_id_id` + 3 defaulted columns (`PENDING`, `NULL`, `AVAILABLE`). |
| `conversations` | `datalens_app` | 7 *(transcription error)* | **0** | **0** | Untouched. |
| `messages` | `datalens_app` | 29 *(transcription error)* | **0** | **0** | Untouched. |
| `processing_jobs` | `datalens_app` | 14 | **14** | **14** | 14/14 are `job_type='ingestion'`, `status='pending'`, valid matching `user_id`; gains 10 defaulted/null columns + composite FK + constraints. |
| `audit_logs` | `datalens_app` | 7 *(transcription error)* | **18** | **18** | Untouched. |
| `reports` | `datalens_app` | 2 *(transcription error)* | **4** | **4** | Untouched. |
| `report_items` | `datalens_app` | 11 *(transcription error)* | **4** | **4** | Untouched. |
| `alembic_version` | `datalens_app` | 1 | **1** | **1** | Value transitions `0003_reports_and_items` -> `0005_job_queue_schema`. |
| `ml_models` *(new)* | `datalens_app` | — | *(absent)* | **0** | Created by `0004_ml_models`. |
| `dataset_storage_tombstones` *(new)* | `datalens_app` | — | *(absent)* | **0** | Created by `0004_ml_models`. |

- **Ownership & Tenant Integrity (`CONFIRMED FACT`):** `16/16` datasets have non-null `user_id`; `14/14` processing jobs match their parent dataset's `user_id` with `0` orphans, `0` cross-tenant mismatches, `0` duplicate active jobs, and `0` legacy `processing` rows.
- **No PII Exposed:** No emails, password hashes, tokens, or dataset contents were copied into this plan.

---

## 9. Backup and Recovery Architecture (PLANNING ONLY — NOT EXECUTED)

### 9.1 Tooling Verification (`CONFIRMED FACT`)

| Executable | On System `PATH`? | Verified Path | Client Version | Server Version | Compatibility |
| :--- | :---: | :--- | :---: | :---: | :--- |
| `pg_dump.exe` | **No** | `C:\Program Files\PostgreSQL\18\bin\pg_dump.exe` | `18.6` | `18.6` | **Exact match** |
| `pg_restore.exe` | **No** | `C:\Program Files\PostgreSQL\18\bin\pg_restore.exe` | `18.6` | `18.6` | **Exact match** |
| `psql.exe` | **No** | `C:\Program Files\PostgreSQL\18\bin\psql.exe` | `18.6` | `18.6` | **Exact match** |

### 9.2 PostgreSQL Backup Design (`ENGINEERING DECISION`)

- **Format:** PostgreSQL custom archive format (`--format=custom` / `-Fc`) with default compression (`-Z 6`). Custom format supports selective inspection (`pg_restore --list`), transactional single-transaction restore (`pg_restore --single-transaction`), and built-in stream integrity verification.
- **Coverage:** Full schema + data + triggers + constraints + indexes + sequences + `alembic_version` of `datalens_dev` (`--blobs` is included by default in `-Fc`, though `0` large objects currently exist).
- **Ownership & Privileges Decision (Evidence-Based — NOT blindly `--no-owner` / `--no-privileges`):**
  - Because `datalens_app` owns `datalens_dev`, schema `public`, and **all 12 tables**, the primary backup **must preserve ownership and privileges** (omit `--no-owner` and `--no-privileges` on `pg_dump`).
  - **Restore nuance (`rolsuper=False`, `rolcreatedb=False`):**
    - Restoring back into `datalens_dev` as `datalens_app` preserves exact `datalens_app` ownership and privileges. Note that `pg_restore` emits a non-fatal warning on `COMMENT ON EXTENSION plpgsql` (owned by `postgres`) unless `--no-comments` is passed or run as `postgres`; never use `--exit-on-error` blindly without accounting for `plpgsql` extension comments when restoring as non-superuser `datalens_app`.
    - Global cluster roles (`pg_dumpall --globals-only`) **cannot** be dumped by non-superuser `datalens_app` (requires `postgres` superuser). Since this migration does not alter PostgreSQL roles, a database-level custom dump of `datalens_dev` is sufficient for schema/data rollback; if full cluster-role preservation is desired, the owner may optionally run `pg_dumpall --globals-only` as `postgres` separately.
- **Proposed Future Gate 2 Backup Command (DO NOT RUN IN STAGE 1):**
  - Supply credentials via ephemeral process env (`$env:PGPASSWORD` read securely from `.env` or `Read-Host -AsSecureString`, never printed and cleared in `finally`), targeting explicit host/port/db/user:
  ```powershell
  # Conceptual Gate 2 command shape (requires Gate 2 approval; never embed password in command line):
  & "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" `
      --host=localhost `
      --port=5432 `
      --username=datalens_app `
      --dbname=datalens_dev `
      --format=custom `
      --verbose `
      --file="$BackupDir\datalens_dev_rev0003_pre_migration.dump"
  ```

### 9.3 Safe Backup Destination & Disk Headroom

- **Proposed Location (strictly outside Git repo, `frontend/`, and `backend/`):**
  `C:\Users\moham\Backups\datalens\DL-RUNTIME-STABILIZATION-01_<YYYYMMDD_HHMMSS>\`
  - Contains:
    - `datalens_dev_rev0003_pre_migration.dump` (estimated ~1–3 MiB compressed from 8.95 MiB database)
    - `datalens_dev_rev0003_pre_migration.dump.sha256`
    - `datalens_dev_rev0003_toc.txt` (`pg_restore --list` inventory)
    - `storage_snapshot\` (coordinated copy of `dataset_storage/`, `model_storage/`, `chroma_db/` — total ~182.0 MiB)
    - `BACKUP_MANIFEST.json` (timestamps, byte sizes, SHA-256 hashes, zero secrets)
- **Disk Space:** `C:` has **`29.44 GiB` free** (`E-07`) — >150x the ~185 MiB required for the full coordinated backup.
- **Permissions:** Restrict directory ACLs to the current Windows user (`icacls` inheritance removal + user-only full control if desired) because the dump contains user account records and session hashes. Never copy or commit backups into the workspace.

### 9.4 Seven-Step Backup Validation Sequence (For Gate 2)

1. **Existence & Non-Zero Check:** Confirm `datalens_dev_rev0003_pre_migration.dump` exists and exit code of `pg_dump.exe` was `0`.
2. **Size Sanity Check:** Confirm non-trivial archive size (consistent with ~8.95 MiB uncompressed DB; fail if `< 10 KiB`).
3. **Cryptographic Integrity:** Generate and record `SHA-256` via `Get-FileHash -Algorithm SHA256`.
4. **Archive Table-of-Contents Inspection:** Run `pg_restore.exe --list <dump>` and confirm exit code `0` and presence of all 12 `TABLE` + `TABLE DATA` entries (`accounts`, `alembic_version`, `audit_logs`, `conversations`, `datasets`, `messages`, `otp_challenges`, `processing_jobs`, `report_items`, `reports`, `sessions`, `users`) plus all PK/FK/index definitions.
5. **Unsupported/Missing Object Check:** Verify zero unexpected errors/warnings in `pg_dump` stderr and `pg_restore --list` output.
6. **Distinction Between Archive Validation and True Restore Verification:** `pg_restore --list` proves structural readability of the custom archive, **NOT** that a clean restore succeeds without privilege/order errors.
7. **Optional Isolated Restore Drill (Requires Separate Explicit Approval & `CREATEDB`/`postgres` Privilege):**
   - Because `datalens_app` has `rolcreatedb=False`, an isolated test restore into a scratch database (e.g., `datalens_restore_drill_<ts>`) requires owner approval and a `CREATEDB`/superuser role (`postgres`) to create the temporary database, restore the dump, verify all 12 table counts match Section 8, and drop the temporary database afterward. Never run a restore drill against `datalens_dev` or `datalens_test`!

### 9.5 Cross-Storage Backup Considerations

| Storage Layer | Configured Path (`.env` / `config.py`) | Current Footprint (`E-08`) | Consistency Risk |
| :--- | :--- | :--- | :--- |
| **PostgreSQL** | `datalens_dev` (`localhost:5432`) | ~8.95 MiB (12 tables) | Authoritative metadata for users, datasets, jobs, reports, models, tombstones. |
| **Dataset Files** | `./dataset_storage` | `18` files / `17,952` bytes (~17.5 KiB) | Parquet + metadata files keyed by `<user_id>/<dataset_id>`. |
| **ML Model Artifacts** | `./model_storage` | `0` files / `0` bytes | `.joblib` pipelines keyed by `<user_id>/<dataset_id>/<model_id>.joblib`. |
| **ChromaDB Vectors** | `./chroma_db` | `11` files / `190,831,788` bytes (~182.0 MiB) | SQLite + HNSW vector index storing dataset RAG embeddings. |
| **Auxiliary Data** | `./data` | `1` file / `279,992` bytes (~273.4 KiB) | Local data asset (preserved untouched). |

- **Is a PostgreSQL-only backup sufficient?**
  - For a **quiesced, zero-traffic schema-only upgrade** (`0003 -> 0005` while FastAPI, workers, and reconciler are stopped), neither `0004` nor `0005` touches `dataset_storage/`, `model_storage/`, or `chroma_db/`. Thus, if rollback occurs *immediately* before restarting the app, a PostgreSQL backup alone restores exact consistency.
  - **However**, once the application or `ModelReconcilerWorker` restarts and deletes/ingests any dataset or trains a model, PostgreSQL, `dataset_storage/`, `model_storage/`, and `chroma_db/` will diverge if only PostgreSQL is restored later!
- **Coordinated Backup Recommendation (`ENGINEERING DECISION`):** While the application and workers are **quiesced** (zero writes to PG, disk, or ChromaDB), capture a **coordinated point-in-time backup** consisting of (1) `pg_dump -Fc` of `datalens_dev` and (2) read-only copy/archive of `dataset_storage/`, `model_storage/`, and `chroma_db/` (~182 MiB total, fast on local SSD) into the same timestamped backup directory outside the repo, with SHA-256 manifests for all artifacts.

---

## 10. Protected Database Execution Procedure (FOR FUTURE GATE 2 APPROVAL)

### 10.1 Reconfirmed `backend/alembic/env.py` Safety Rules (`CONFIRMED FACT`)

1. **No `.env` fallback for `DATABASE_URL` (`env.py:13, 155-164`):** `_INITIAL_ENV_DATABASE_URL` is captured *before* importing `db.config`. Calling `alembic` without `DATABASE_URL` in the shell environment (or `-x db_url=` / `sqlalchemy.url`) fails closed.
2. **Protected DB list (`env.py:29-35`):** `datalens_dev`, `datalens`, `postgres`, `template0`, `template1` are protected by default.
3. **`APP_ENV=production` hard block (`env.py:27, 111-115`):** **Critical finding:** `env.py:27` imports `db.config`, which executes `_load_dotenv(<repo_root>/.env)` and sets `os.environ["APP_ENV"] = "production"` unless `APP_ENV` is already set in the invoking process environment. When `APP_ENV == "production"`, `_assert_protected_database_allowed()` **unconditionally rejects** `datalens_dev` even if `-x allow_protected_db=1 -x confirm_db=datalens_dev` are provided!
4. **Dual explicit opt-in (`env.py:117-132`):** Requires **both** `-x allow_protected_db=1` (or `ALEMBIC_ALLOW_PROTECTED_DB=true`) **and** exact target match `-x confirm_db=datalens_dev` (or `ALEMBIC_CONFIRM_TARGET_DB=datalens_dev`).
5. **Live identity gate before DDL (`env.py:259-292, 333-339`):** Executes `SELECT current_database()` on the live connection, rolls back the read-only probe, verifies `live_db == expected_db == 'datalens_dev'`, and re-checks protected-DB authorization before running any migration DDL.

**All five safeguards MUST remain completely intact and unmodified.**

### 10.2 Future Approved Gate 2 Execution Design (DO NOT RUN IN STAGE 1)

1. **Secure Credential Handling (Zero Secrets in History or Logs):**
   - In the dedicated Gate 2 PowerShell session, load `DATABASE_URL` directly from `<repo_root>/.env` into `$env:DATABASE_URL` in memory (using a silent parser that verifies the parsed DB path ends strictly with `/datalens_dev` and prints **only** `postgresql+asyncpg://***@localhost:5432/datalens_dev`, never printing the password or full string), OR prompt securely.
   - Set `$env:APP_ENV = "development"` **strictly for that subshell/process** (do NOT edit `.env` in Stage 2!).
   - Clear `$env:DATABASE_URL`, `$env:APP_ENV`, and `$env:PGPASSWORD` in a `finally` block immediately after the command completes.
2. **Pre-Execution Target Sanity Check (Read-Only):**
   - Run `.\.venv\Scripts\python.exe -m alembic -x allow_protected_db=1 -x confirm_db=datalens_dev current` from `backend/` and verify output shows `0003_reports_and_items` (confirming target resolution, protected-DB gate, and live `current_database() = 'datalens_dev'`).
   - Optionally inspect offline SQL preview (`upgrade 0003_reports_and_items:0005_job_queue_schema --sql`) to confirm exact DDL statements before applying.
3. **Migration Command (`backend/` working directory):**

   **Recommended Strategy — Stepped Two-Stage Execution (`ENGINEERING DECISION`):**
   - **Option 1 (Atomic single command):**
     ```powershell
     .\.venv\Scripts\python.exe -m alembic -x allow_protected_db=1 -x confirm_db=datalens_dev upgrade head
     ```
     *Trade-off:* Runs `0004` + `0005` in **one** PostgreSQL transaction (`env.py:317`). If `0005` fails (e.g., pre-flight violation), PostgreSQL automatically rolls back `0004` too, leaving `datalens_dev` untouched at `0003_reports_and_items`.
   - **Option 2 (Stepped incremental verification):**
     ```powershell
     # Step A: 0003_reports_and_items -> 0004_ml_models
     .\.venv\Scripts\python.exe -m alembic -x allow_protected_db=1 -x confirm_db=datalens_dev upgrade 0004_ml_models
     # Verify ml_models, dataset_storage_tombstones, trigger, uq_datasets_user_id_id
     # Step B: 0004_ml_models -> 0005_job_queue_schema
     .\.venv\Scripts\python.exe -m alembic -x allow_protected_db=1 -x confirm_db=datalens_dev upgrade 0005_job_queue_schema
     ```
     *Trade-off:* Produces explicit intermediate evidence at `0004_ml_models`, but if Step B fails, `0004` is already committed.
   - **Recommendation:** Prefer **Option 1 (`upgrade head`)** on `datalens_dev` specifically because `env.py:317` gives **all-or-nothing transactional atomicity** across `0004 + 0005` (zero chance of landing in an unusable intermediate `0004` state where ORM still crashes on missing `0005` columns!), paired with a pre-run `--sql` review and immediate post-run verification of all `0004` and `0005` objects. (Owner may choose Option 2 at Gate 2 if stepped commits are preferred.)

---

## 11. Maintenance and Quiescence Procedure (FOR FUTURE GATE 2)

Before taking the coordinated backup or running Alembic against `datalens_dev`, **all writers and readers targeting `datalens_dev` or local storage must be stopped**:

| Component | Must Stop? | Reason |
| :--- | :---: | :--- |
| **FastAPI / Uvicorn (`backend/app.py`)** | **Yes** | Holds pooled connections to `datalens_dev`; serves auth/upload/delete requests that read/write `users`, `datasets`, `processing_jobs`, `dataset_storage/`, and `chroma_db/`. |
| **`ModelReconcilerWorker` (inside FastAPI lifespan)** | **Yes** | Runs every 60s against `datalens_dev` + `dataset_storage/` + `model_storage/` + `chroma_db/` using advisory locks (`5001`, `2001`, `3002`); stopped automatically when Uvicorn stops cleanly. |
| **Background ingestion / RAG tasks** | **Yes** | Writes to `processing_jobs` and `chroma_db/`; active tasks during backup cause PG-vs-ChromaDB skew. |
| **Standalone CLI / ML training scripts** | **Yes** | Must not write to `datalens_dev` or `model_storage/` during backup/DDL. |
| **External DB clients (pgAdmin, DBeaver, `psql`)** | **Yes** | Even an idle-in-transaction `SELECT` holds `ACCESS SHARE` locks that block `ALTER TABLE ... ACCESS EXCLUSIVE` indefinitely when `lock_timeout = 0`. |
| **Vite Frontend Dev Server (`port 5173`)** | Recommended | Prevents spurious proxy traffic (`ECONNREFUSED`) during maintenance window. |

**Quiescence Verification Gate (before backup & before migration):**
Query `SELECT pid, usename, application_name, state, wait_event_type FROM pg_stat_activity WHERE datname = 'datalens_dev' AND pid <> pg_backend_pid();` — must return **`0` rows** (zero other sessions connected to `datalens_dev`).

---

## 12. Migration Lock and Failure Risk Analysis

Analysis based strictly on actual PostgreSQL 18.6 behavior and statements in `0004_ml_models.py` and `0005_job_queue_schema.py`:

| Statement / Phase | Target Table(s) | PostgreSQL Lock Level Acquired | Existing-Row Scan / Rewrite Impact | Primary Risk |
| :--- | :--- | :--- | :--- | :--- |
| `CREATE TABLE dataset_storage_tombstones`, `CREATE TABLE ml_models` (`0004`) | New tables (+ `users`, `datasets` for FKs) | `SHARE ROW EXCLUSIVE` on `users` and `datasets` (for FK triggers) | None on new tables | Blocked only if another session holds conflicting lock on `users` or `datasets`. |
| `ALTER TABLE datasets ADD CONSTRAINT uq_datasets_user_id_id UNIQUE (user_id, id)` (`0004`) | `datasets` | **`ACCESS EXCLUSIVE`** on `datasets` | Scans 16 rows; builds unique B-tree index | Blocks all queries on `datasets` while held; fast on 16 rows once lock acquired. |
| `CREATE TRIGGER trg_datasets_record_storage_tombstone` (`0004`) | `datasets` | `SHARE ROW EXCLUSIVE` (already holding `ACCESS EXCLUSIVE` in same tx) | None (metadata only) | None once `datasets` is locked. |
| 9 pre-flight `SELECT COUNT(*)` queries (`0005`) | `processing_jobs`, `datasets` | `ACCESS SHARE` | Sequential scan of 14 jobs + 16 datasets | Fails closed (`RuntimeError`) if any violation exists; zero DDL executed if rejected. |
| `ALTER TABLE datasets ADD COLUMN indexing_status / active_vector_version / storage_state` + 3 CHECKs (`0005`) | `datasets` | **`ACCESS EXCLUSIVE`** on `datasets` | Non-volatile defaults (`'PENDING'`, `NULL`, `'AVAILABLE'`) use PG 11+ fast-default metadata (no heap rewrite); CHECK validation scans 16 rows | Lock wait if unquiesced session exists. |
| `ALTER TABLE processing_jobs ADD COLUMN ...` (10 cols, including `available_at DEFAULT now()`) + `SET NOT NULL` + FK swap + 5 CHECKs (`0005`) | `processing_jobs` (+ `datasets` for composite FK) | **`ACCESS EXCLUSIVE`** on `processing_jobs`; `SHARE ROW EXCLUSIVE` on `datasets` (already holding `ACCESS EXCLUSIVE` if atomic) | `now()` is `STABLE` (evaluated once at `ALTER TABLE` time in PG 11+, stored in `attmissingval` without full rewrite); `SET NOT NULL` + 5 CHECKs + composite FK validate 14 existing rows | Lock wait if unquiesced; constraint failure if unquiesced writer inserts incompatible row between pre-flight and DDL. |
| 5 `CREATE INDEX` statements (non-concurrent) (`0005`) | `processing_jobs` | `SHARE` (escalated inside transaction already holding `ACCESS EXCLUSIVE`) | Builds 5 B-tree/partial indexes over 14 rows | No `CONCURRENTLY` used (required for transactional Alembic block); safe because maintenance window is quiesced and table has 14 rows. |

**Timeout GUC Risk (`CONFIRMED FACT`):**
`datalens_dev` currently has `lock_timeout = 0` and `statement_timeout = 0` (`E-03`). Without quiescence verification (`pg_stat_activity = 0` other sessions), a forgotten `psql`/pgAdmin transaction could cause `ALTER TABLE` to block indefinitely. Verification of `0` active peer sessions in Section 11 mitigates this cleanly without mutating server-wide PostgreSQL configuration.

---

## 13. Rollback and Disaster Recovery Matrix

### 13.1 Failure & Recovery Matrix

| Failure Scenario | Detection Evidence | Impact | Immediate Safe Action | Data-Preservation Requirement | Recovery Method | Verification Requirement | Owner Approval Needed? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **1. Backup fails** | `pg_dump` non-zero exit or missing file | Migration cannot proceed safely | **Do NOT start migration**; keep app stopped | Zero DB changes occurred | Diagnose `pg_dump` path/auth/disk error and re-run backup | Clean exit `0` + Section 9.4 checks | No (retry within Gate 2 scope) or report if blocked |
| **2. Backup validation fails** | `pg_restore --list` error, missing tables, or hash mismatch | Backup unusable for recovery | **Reject backup; do NOT start migration** | Preserve DB untouched at `0003` | Delete bad archive only after diagnosis; re-create verified dump | All 12 tables verified in `--list` + SHA-256 recorded | Yes if root cause unclear |
| **3. Database identity mismatch** | `current_database() != 'datalens_dev'` or `AlembicTargetSafetyError` | Risk of migrating wrong DB (`datalens_test`, etc.) | **Abort immediately before DDL** | Zero DDL executed (`env.py` rolls back) | Audit `$env:DATABASE_URL` and `.env` | Confirm redacted URL + live `current_database()='datalens_dev'` | Yes (if config discrepancy) |
| **4. Unexpected migration revision** | `alembic_version != '0003_reports_and_items'` or multiple heads | Schema state diverges from plan | **Stop immediately; do NOT run `upgrade` or `stamp`** | Preserve current DB state | Reconcile migration graph and catalog read-only | Updated plan matching live revision | **Yes** |
| **5. Preflight violation (`0005`)** | `RuntimeError: Migration 0005_job_queue_schema aborted ...` | Atomic rollback leaves DB at `0003` (or `0004` if stepped) | **Stop; do NOT invent ad-hoc SQL backfill** | Zero rows mutated by `0005` | Inspect aggregate violation counts read-only; design explicit approved data remediation | Re-run read-only preflight -> all 9 checks = `0` | **Yes** |
| **6. Migration `0004` fails** | PostgreSQL/Alembic exception during `0004` | PostgreSQL rolls back transaction cleanly | Keep app stopped; capture full error output | Zero partial DDL committed (PG transactional DDL) | Inspect `alembic_version` and `information_schema.tables`; confirm clean `0003` state; diagnose failure | `alembic_version='0003_reports_and_items'`, 12 tables, row counts unchanged | **Yes** |
| **7. Migration `0005` fails** | Exception during `0005` | Under atomic `upgrade head`: rolls back both `0005` and `0004` to `0003`. Under stepped run: `0004` remains committed | Keep app stopped; capture exact error & `alembic_version` | Preserve all existing rows; do NOT drop tables blindly | Verify actual committed state via read-only SQL; if stepped and rollback desired, restore pre-migration backup (Option B) rather than risky ad-hoc edits | Revision & table counts match expected baseline | **Yes** |
| **8. Connection drops mid-migration** | `ConnectionDoesNotExistError` / network reset | Unknown commit outcome (likely rolled back if drop occurred before `COMMIT`) | **Do NOT blindly retry**; keep app stopped | Preserve state while inspecting | Run read-only SQL to inspect `alembic_version`, tables, columns, and `pg_stat_activity` | Deterministic state confirmed (`0003` vs `0005`) before any next action | **Yes** |
| **9. Lock timeout / blocking session** | `LockNotAvailable` or hung DDL | Migration blocked; no partial commit on timeout | Abort/cancel migration transaction cleanly; keep app stopped | Zero data altered | Inspect `pg_stat_activity` & `pg_locks`; terminate/close idle blocking clients | `0` peer sessions on `datalens_dev`; retry cleanly | No (if stale local client); **Yes** if unknown process |
| **10. Post-upgrade ORM mismatch** | `Base.metadata` diff != empty after upgrade | App may fail at runtime | **Keep application stopped** | Preserve upgraded DB + pre-migration backup | Diagnose exact column/constraint diff; decide between surgical fix vs Option B restore | Zero diff against `Base.metadata` | **Yes** |
| **11. Reconciler errors after upgrade** | `ModelReconcilerWorker` logs errors or unexpected `failed_operations > 0` | Risk of unintended artifact cleanup or error loop | **Stop application/reconciler immediately**; preserve logs & storage | Preserve `dataset_storage/`, `model_storage/`, `chroma_db/`, and DB tombstones | Diagnose error root cause in Stage 4; do NOT delete tombstones or artifacts manually | Healthy reconciler dry/live cycle (`failed_operations=0`) | **Yes** |
| **12. Full restore required** | Unrecoverable post-migration defect | Requires return to pre-migration baseline | Stop all services & workers; confirm `0` connections | Preserve both failed-state evidence AND verified pre-migration backup | Restore via **Option B** (if zero app writes occurred) or **Option C** (if app/workers wrote to PG/disk/ChromaDB) | Re-verify `alembic_version='0003_reports_and_items'` and exact 12-table row counts | **Yes (Mandatory)** |

### 13.2 Rollback Decision Hierarchy

| Option | Strategy | When Safe | When UNSAFE / Prohibited |
| :---: | :--- | :--- | :--- |
| **Option D** | **Leave application stopped & diagnose** | **ALWAYS first action** on any anomaly — preserves forensic evidence and prevents cascading corruption. | Never unsafe. |
| **Option B** | **Restore pre-migration PostgreSQL backup (`pg_restore -Fc`)** | Preferred rollback when migration fails or post-upgrade verification fails **before** FastAPI/workers restart (zero filesystem/ChromaDB writes since backup). | Insufficient alone if application/workers already ran and mutated `dataset_storage/`, `model_storage/`, or `chroma_db/`. |
| **Option C** | **Coordinated restore of PostgreSQL + `dataset_storage/` + `model_storage/` + `chroma_db/`** | Required if application or `ModelReconcilerWorker` ran after upgrade and modified any files/vectors, and a full rollback to pre-migration state is approved. | Must confirm all services are stopped before restoring files and DB together. |
| **Option A** | **Alembic `downgrade` (`0005 -> 0004 -> 0003`)** | Only acceptable on a freshly upgraded, completely unused database (0 rows in `ml_models`, 0 rows in `dataset_storage_tombstones`, 0 queue/vector state changes) — still inferior to Option B. | **EXPLICITLY UNSAFE** once any ML models, tombstones, vector versions, or processing job leases exist: `0004.downgrade()` drops `ml_models` and `dataset_storage_tombstones`, and `0005.downgrade()` drops `active_vector_version` and 10 job-queue columns, permanently destroying user/operational data. |

---

## 14. Post-Migration Verification Checklist (FOR FUTURE GATE 2 / STAGE 2)

Do **not** run these in Stage 1. Execute sequentially inside Stage 2 (schema verification) and Stages 3–5 (runtime verification).

### 14.1 Migration State (Stage 2)
- [ ] `alembic -x allow_protected_db=1 -x confirm_db=datalens_dev current` outputs `0005_job_queue_schema (head)`.
- [ ] `SELECT version_num FROM public.alembic_version;` returns exactly `['0005_job_queue_schema']`.
- [ ] `alembic heads` confirms single head `0005_job_queue_schema`.

### 14.2 Schema Integrity (Stage 2 — Read-Only SQL Catalog Inspection)
- [ ] `public.ml_models` exists: `24` columns, `pk_ml_models`, `fk_ml_models_user_id_users`, `fk_ml_models_user_dataset_datasets`, `uq_ml_models_idempotency`, 5 CHECK constraints (`ck_ml_models_ck_ml_models_*`), 5 B-tree indexes (`ix_ml_models_*`).
- [ ] `public.dataset_storage_tombstones` exists: `12` columns, `pk_dataset_storage_tombstones`, 0 FKs, 3 CHECK constraints (`ck_dataset_storage_tombstones_*`), 2 B-tree indexes (`ix_dataset_storage_tombstones_*`).
- [ ] `public.datasets` has `uq_datasets_user_id_id` (`UNIQUE (user_id, id)`), `indexing_status` (`NOT NULL DEFAULT 'PENDING'`), `active_vector_version` (`NULL`), `storage_state` (`NOT NULL DEFAULT 'AVAILABLE'`), and 3 CHECKs (`ck_datasets_indexing_status_valid`, `ck_datasets_storage_state_valid`, `ck_datasets_active_vector_version_non_empty`).
- [ ] `public.processing_jobs` has all 10 new columns (`claim_epoch`, `attempt_count`, `max_attempts`, `shutdown_yield_count`, `available_at`, `locked_by`, `locked_at`, `lease_expires_at`, `worker_heartbeat_at`, `completed_at`), `user_id IS NOT NULL`, `fk_processing_jobs_user_dataset_datasets` (composite FK), `fk_processing_jobs_user_id_users` retained, old `fk_processing_jobs_dataset_id_datasets` removed, 5 CHECKs (`ck_processing_jobs_*`), and 5 new indexes (`uq_processing_jobs_active_vector_per_dataset`, `uq_processing_jobs_active_non_vector_per_dataset_type`, `ix_processing_jobs_pending_claim`, `ix_processing_jobs_processing_lease`, `ix_processing_jobs_user_id_dataset_id`).
- [ ] Function `public.fn_record_dataset_storage_tombstone` and trigger `trg_datasets_record_storage_tombstone` (`AFTER DELETE ON datasets`) exist.
- [ ] Owner of all 14 tables remains `datalens_app`.

### 14.3 Existing Data Preservation (Stage 2 — Exact Before/After Parity)
- [ ] Exact row-count match against verified Stage 1 baseline:
  `users=4`, `accounts=1`, `sessions=35`, `otp_challenges=0`, `datasets=16`, `conversations=0`, `messages=0`, `processing_jobs=14`, `audit_logs=18`, `reports=4`, `report_items=4`, `alembic_version=1`, `ml_models=0`, `dataset_storage_tombstones=0`.
- [ ] All 16 `datasets` retain `user_id IS NOT NULL`, `indexing_status = 'PENDING'`, `storage_state = 'AVAILABLE'`, `active_vector_version IS NULL`.
- [ ] All 14 `processing_jobs` retain `job_type = 'ingestion'`, `status = 'pending'`, `claim_epoch = 0`, `attempt_count = 0`, `max_attempts = 4`, and matching `user_id = datasets.user_id`.

### 14.4 ORM Parity (Stage 2)
- [ ] Automated read-only reflection diff comparing `Base.metadata` against upgraded `datalens_dev`: `missing_tables = []`, `extra_tables = ['alembic_version']`, `column_diffs = []`.
- [ ] Structural parity cross-check against `datalens_test` (as reference only, confirming matching tables, columns, constraints, indexes, trigger, and function).

### 14.5 Application & Runtime Compatibility (Separate From Schema Verification — Stages 2–5)
- [ ] **Stage 2 read-only ORM smoke check (inside `SET TRANSACTION READ ONLY` + `ROLLBACK`):**
  - `select(User)` against an existing user row succeeds with all `selectin` relationships populated cleanly (zero `UndefinedTableError` / `UndefinedColumnError`).
  - `select(MLModel)` returns `[]` cleanly.
  - `select(DatasetStorageTombstone)` returns `[]` cleanly.
  - `select(ProcessingJob)` returns 14 rows cleanly with all new queue attributes hydrated.
- [ ] **Stages 3–5 runtime & automated suite checks (after Stage 2 sign-off):**
  - `POST /auth/google` no longer fails with 500 at `auth.py:1073`.
  - `ModelReconcilerWorker.run_cycle()` completes cleanly with `failed_operations = 0`.
  - Dataset deletion trigger (`trg_datasets_record_storage_tombstone`) and composite ownership FK rejection verified in isolated tests on `datalens_test` (never deleting real `datalens_dev` user datasets!).

---

## 15. Implementation Readiness Assessment

**Assessment:** **`READY FOR GATE 2 APPROVAL`**

**Evidence-Backed Rationale:**
1. Target identity (`datalens_dev`), server version (`PostgreSQL 18.6`), ownership (`datalens_app`), and revision (`0003_reports_and_items`) are freshly verified.
2. Migration chain (`0003 -> 0004 -> 0005`) is linear, single-headed, and verified at 100% ORM parity on `datalens_test`.
3. All 9 fail-closed pre-flight validation checks in `0005_job_queue_schema` freshly returned `0` violations on `datalens_dev`.
4. Exact-match PostgreSQL `18.6` client tools (`pg_dump.exe`, `pg_restore.exe`, `psql.exe`) are available at `C:\Program Files\PostgreSQL\18\bin\` and `C:` has `29.44 GiB` free.
5. The `alembic/env.py:27 -> db.config -> APP_ENV=production` interaction is fully understood and handled safely without modifying `.env` or weakening any guard.
6. No blocking schema conflicts, missing dependencies, or data violations exist.

---

## 16. Approval Requirements

| Gate | Status | Exact Scope Covered |
| :--- | :---: | :--- |
| **Stage 1 Approval (Current)** | **COMPLETE** | Read-only planning and creation of `DATABASE_SCHEMA_REMEDIATION_PLAN.md` ONLY. Does **not** authorize backups, DDL, migrations, or service actions. |
| **Gate 2 Approval (Required Next)** | **PENDING OWNER APPROVAL** | Requires explicit owner authorization specifying:<br>1. Approval to verify quiescence (`0` peer connections on `datalens_dev`).<br>2. Approval to create the coordinated pre-migration backup (`pg_dump -Fc` + `dataset_storage`/`model_storage`/`chroma_db` snapshot) at `C:\Users\moham\Backups\datalens\DL-RUNTIME-STABILIZATION-01_<timestamp>\` and validate via SHA-256 + `pg_restore --list`.<br>3. Approval to run Alembic against protected database **`datalens_dev`** (`0003_reports_and_items -> 0005_job_queue_schema`) with process-scoped `APP_ENV=development` and `-x allow_protected_db=1 -x confirm_db=datalens_dev` (confirming preference for **atomic `upgrade head`** vs. stepped `0004` then `0005`).<br>4. Optional decision on whether to execute an isolated restore drill (requires `postgres`/superuser `CREATEDB` permission for a temporary database). |

---

## 17. Limitations

Under Stage 1 strict read-only planning constraints, the following were intentionally **not** executed and remain for future approved stages:
1. No `pg_dump` backup archive or cross-storage snapshot was created or test-restored.
2. No `alembic upgrade` (`--sql` or online) was executed against `datalens_dev`.
3. `datalens_app`'s ability to execute `pg_restore` cleanly against a fresh database without `postgres` superuser privileges (specifically regarding `COMMENT ON EXTENSION plpgsql`) is analyzed from PostgreSQL role privileges (`rolsuper=False, rolcreatedb=False`) rather than empirically tested via a live restore drill.
4. No application services, reconciler workers, or automated test suites were started or run.

---

## 18. Final Verdict

**VERDICT: STAGE 1 COMPLETE — `READY FOR GATE 2 APPROVAL` (STRICT READ-ONLY COMPLIANCE VERIFIED)**

`DATABASE_SCHEMA_REMEDIATION_PLAN.md` provides an evidence-verified, data-preserving migration, backup, verification, and disaster-recovery blueprint to upgrade `datalens_dev` from `0003_reports_and_items` to `0005_job_queue_schema`.

**Mandatory STOP executed.** No migrations were applied, no backups were created, no database rows or schemas were altered, no services or tests were run, and no existing files or Git state were modified. Awaiting separate, explicit owner approval at **Gate 2** before starting Stage 2.

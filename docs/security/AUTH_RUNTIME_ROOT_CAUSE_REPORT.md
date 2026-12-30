# DataLens Analytics 2.0 — Authentication & Database Runtime Stabilization
# Stage 0 Forensic Root Cause Report

**Mission ID:** `DL-RUNTIME-STABILIZATION-01`  
**Stage:** Stage 0 — Forensic Investigation (`STRICT READ ONLY`)  
**Date:** December 4, 2026  
**Execution Agent:** Antigravity  
**Verdict:** **STAGE 0 COMPLETE — ROOT CAUSES CONFIRMED; BLOCKED AT GATE 1 PENDING OWNER APPROVAL**

---

## Mission Control Header (Section 11 Standard)

| Field | Value |
| :--- | :--- |
| **Objective** | Perform a strictly read-only forensic investigation of the observed DataLens Analytics 2.0 authentication, session refresh, Google Sign-In, ML Reconciler, and Vite proxy runtime failures, establishing evidence-backed root causes and a minimal remediation proposal. |
| **Approved Scope** | **Stage 0 ONLY** — read-only repository inspection, read-only PostgreSQL schema/metadata inspection, execution path reconstruction, hypothesis reconciliation, and production of `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md`. Zero source edits, zero migrations applied, zero tests executed, zero services started/stopped, zero Git mutations. |
| **Repository Baseline** | Root: `c:/Users/moham/OneDrive/Desktop/AI projects/DataLens-Analytics`<br>Branch: `fix/engineering-health-check`<br>HEAD: `27caa476ffa688fdcd7d996ae07d479132cced6a`<br>Staged files: `0`<br>Modified/deleted tracked files: `52` (`49 M`, `3 D`; `+8079 / -1243` lines)<br>Untracked entries: `118` (pre-existing user/mission work, preserved untouched) |
| **Skills Consulted** | 1. `systematic-debugging` (`C:/Users/moham/.gemini/config/skills/systematic-debugging/SKILL.md`) — enforced root-cause-first backward tracing and multi-component boundary evidence gathering.<br>2. `python-fastapi-development` (`C:/Users/moham/.gemini/config/skills/python-fastapi-development/SKILL.md`) — guided async FastAPI, SQLAlchemy 2.0, Pydantic v2, and Alembic lifecycle inspection.<br>3. `postgresql` (`C:/Users/moham/.gemini/config/skills/postgresql/SKILL.md`) — guided read-only PostgreSQL catalog, schema, constraint, index, trigger, and search-path inspection.<br>4. `security-audit` (`C:/Users/moham/.gemini/config/skills/security-audit/SKILL.md`) — guided review of authentication boundaries, cookies, CSRF origin validation, Argon2id, OAuth conflict protection, and security headers. |
| **Plugins / MCP Tools Used** | None required for Stage 0 read-only investigation (`search_web` was used to verify official Google Identity Services COOP documentation). |
| **Files Changed** | Created only the authorized Stage 0 deliverable: `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md`. **Zero existing project files modified, deleted, or staged.** |
| **Database Impact** | **None.** Every PostgreSQL query ran inside an explicit `SET TRANSACTION READ ONLY` transaction and was rolled back cleanly. |
| **Independent Review Status** | Pending owner review at **Gate 1** (independent implementation review scheduled for **Stage 6**). |
| **Next Approval Requirement** | Explicit owner approval at **Gate 1** to proceed to **Stage 1: Database and Migration Remediation Planning** (`DATABASE_SCHEMA_REMEDIATION_PLAN.md`). |

---

## Part A: Executive Summary

DataLens Analytics 2.0's runtime failures on December 4, 2026 are driven by **one primary P0 database-schema drift failure** compounded by **five distinct secondary authentication, configuration, and UI defects**:

1. **Primary P0 Root Cause (`F-01`, `F-02`):** The configured local development PostgreSQL database (`datalens_dev`, PostgreSQL 18.6) is stranded at Alembic revision **`0003_reports_and_items`** — **two revisions behind** the repository's single linear head **`0005_job_queue_schema`** (whereas `datalens_test` is already at `0005_job_queue_schema` with 100% ORM parity). Consequently:
   - **`ml_models`**, **`dataset_storage_tombstones`**, `uq_datasets_user_id_id`, the `AFTER DELETE` trigger `trg_datasets_record_storage_tombstone`, and `fn_record_dataset_storage_tombstone()` (all from **`0004_ml_models`**) do **not exist** in `datalens_dev`.
   - **3 new columns on `datasets`** (`indexing_status`, `active_vector_version`, `storage_state`) and **10 new columns + constraints/indexes on `processing_jobs`** (`claim_epoch`, `attempt_count`, `max_attempts`, `shutdown_yield_count`, `available_at`, `locked_by`, `locked_at`, `lease_expires_at`, `worker_heartbeat_at`, `completed_at`, all from **`0005_job_queue_schema`**) also do **not exist** in `datalens_dev`.
   - Because `User` (`backend/db/models/user.py:81-137`) declares `lazy="selectin"` on **all 9 relationships** (including `ml_models`, `datasets`, and `processing_jobs`), **every `select(User)` that matches an existing user row crashes immediately with `ProgrammingError` / `UndefinedTableError` (HTTP 500)** — causing `POST /auth/google` to fail at `backend/routes/auth.py:1073` even after Google ID token verification and `Account` lookup succeed.
   - Simultaneously, `ModelReconcilerWorker._discover_pending_tombstones()` (`backend/services/ml/reconciler.py:722`) queries `dataset_storage_tombstones` every 60 seconds and fails identically with `UndefinedTableError`.
   - **Crucial finding:** Applying `0004_ml_models` alone is **insufficient** — `select(User)` also eagerly selects the `0005_job_queue_schema` columns on `datasets` and `processing_jobs` (empirically reproduced read-only: `column processing_jobs.claim_epoch does not exist`). All 9 fail-closed pre-flight data checks in `0005_job_queue_schema` already pass with **0 violations** on `datalens_dev`.

2. **Email Sign-In `401 Unauthorized` (`F-03`):**
   - Empirically confirmed: on `datalens_dev` at revision `0003`, `select(User)` raises HTTP 500 on any matching user row *before* password verification runs. Therefore, the Dec 4 `401 Invalid email or password.` occurred because the submitted email matched **zero rows** in `datalens_dev.users`.
   - **Critical post-migration user-account fact:** Only **1 of 4** users in `datalens_dev` (`te***r@datalens.ai`) has a local Argon2id `password_hash`. The owner's verified Google account (`d62976f3...`, `mo***g@gmail.com`) has **`password_hash = NULL`** (Google-only OAuth account), so password sign-in for that account will continue to return `401` by design even after database migration unless signed in via Google or given a password through an explicit account flow. No defect exists in Argon2id hashing or email normalization.

3. **Refresh Session `401 Unauthorized` & Auth Pipeline Defects (`F-04`, `F-05`, `F-06`, `F-07`, `F-08`, `F-09`):**
   - `datalens_dev.sessions` has **0 active sessions** (`35` total: `24` revoked, `11` expired; latest session expired `2026-11-13`, three weeks before Dec 4). An initial `401` on `POST /auth/refresh` during `AuthProvider` boot is expected for an unauthenticated/expired browser session.
   - However, forensic code tracing uncovered **real defects** in the auth pipeline:
     - `backend/security.py:393-430` (`http_exception_handler`) drops `Set-Cookie` cookie deletions set via `_clear_refresh_cookie(response)` before `raise HTTPException` (and drops `exc.headers` such as `WWW-Authenticate: Bearer`), leaving stale/expired cookies stuck in the browser.
     - `frontend/src/utils/apiClient.js:301-306, 325-342` omits `/auth/google` (and OTP/password-reset endpoints) from `isAuthEndpoint` and bypasses `refreshAuthSession()`'s deduplication lock in the 401 response interceptor.
     - `frontend/src/components/Auth/Login.jsx:18` and `GoogleSignInButton.jsx:22` maintain disconnected error states, producing contradictory/stale dual error banners on the Login page.
     - Root `.env` is configured with `APP_ENV=production` and `COOKIE_SECURE=true` while targeting local `datalens_dev` and `http://localhost:5173`, and `CORS_ORIGINS` omits `http://127.0.0.1:5173`.
     - `User` and `Dataset` eager `lazy="selectin"` cascades execute 10+ queries on every `select(User)` call (`F-09`).

4. **Non-Blocking / External Items (`F-10`, `F-11`, `F-12`, `F-13`):**
   - `ECONNREFUSED 127.0.0.1:8000` occurred strictly when Vite was active without Uvicorn listening on `127.0.0.1:8000`.
   - The Google Identity Services COOP `window.postMessage` console warning did **not** block ID token delivery (no COOP header is currently emitted by DataLens; `Cross-Origin-Opener-Policy: same-origin-allow-popups` is Google's recommended header for popup flows).
   - `chrome-extension://invalid/` and `contentScript.bundle.js` originate strictly from browser extensions outside DataLens.
   - React Router v6 future flag warnings, Browserslist notices, and React DevTools prompts are cosmetic and deferred.

---

## Part B: Evidence Inventory

### B.1 Repository & Git Baseline Evidence

Captured read-only on December 4, 2026:

- **Repository Root:** `C:/Users/moham/OneDrive/Desktop/AI projects/DataLens-Analytics`
- **Active Branch:** `fix/engineering-health-check`
- **HEAD Commit:** `27caa476ffa688fdcd7d996ae07d479132cced6a` (unchanged from historical baseline)
- **Staged Changes (`git diff --cached --stat`):** `0` files staged
- **Tracked Working-Tree Changes (`git diff --stat`):** `52 files changed, 8079 insertions(+), 1243 deletions(-)` (`49` modified, `3` deleted: `.env.example`, `backend/.env.example`, `frontend/.env.example`)
- **Untracked Entries:** `118` pre-existing paths including `backend/alembic/`, `backend/db/`, `backend/routes/`, `backend/services/auth/`, `backend/services/ml/`, `backend/services/queue/`, `frontend/src/components/Auth/`, `frontend/src/context/AuthContext.jsx`, `docs/AUTHENTICATION.md`, and `mission03_*.md` reports.
- **Relevant Ignored / Local Runtime Files:** Root `.env` (present, 3,586 bytes), `backend/.venv/`, `.venv/`, `chroma_db/`, `dataset_storage/`, `model_storage/`. Neither `backend/.env` nor `frontend/.env` exists.

### B.2 Backend Environment & Frontend Proxy Evidence

- **Canonical Python Environment:** `backend\.venv\Scripts\python.exe` — **Python 3.11.9** (wrapping WindowsApps Python 3.11.9). Root `.venv` also exists (Python 3.11.9); `backend/requirements.txt` specifies FastAPI, Uvicorn, SQLAlchemy 2.x `[asyncio]`, `asyncpg`, `alembic`, `argon2-cffi`, `pyjwt[crypto]`, `google-auth`, `aiosmtplib`, `scikit-learn`, `joblib`.
- **FastAPI Entry Point:** `backend/app.py` (`app = FastAPI(..., lifespan=lifespan)`).
  - Documented/canonical startup command (from `backend/`):
    `.\.venv\Scripts\python.exe -m uvicorn app:app --reload --host 127.0.0.1 --port 8000`
  - Lifespan (`backend/app.py:86-123`): runs `init_db()`, initializes `dataset_manager`, starts `model_reconciler_worker.start()` (`backend/app.py:113`), and disposes cleanly on shutdown.
  - Routers mounted (`backend/app.py:173-189`): `auth_router` mounted at both `/auth` and `/api/auth`; `settings_router`, `admin_router`, `reports_router` likewise mirrored.
- **Configuration Precedence:**
  - `backend/config.py:39-40` loads `<repo_root>/.env` first, then `backend/.env` (only setting keys absent from `os.environ`).
  - `backend/core/auth/config.py:27-28` loads `<repo_root>/.env` first, then `backend/.env`.
  - `backend/db/config.py:27-28` loads `backend/.env` first, then `<repo_root>/.env`.
  - `backend/alembic/env.py:37-40` deliberately does **NOT** load `.env` files — it requires an explicit `DATABASE_URL` in the shell environment or `sqlalchemy.url` in Alembic config and fails closed on protected databases (`datalens_dev`, `datalens`, `postgres`, `template0`, `template1`) and unconditionally rejects protected targets when `APP_ENV=production` (`alembic/env.py:111-115`).
- **Frontend Proxy (`frontend/vite.config.ts:13-20, 63-74`):**
  - Loads `<repo_root>/.env` then `frontend/.env` (`envDir: repoRoot`).
  - Listens on port `5173`.
  - Proxies `/api/*` -> `http://127.0.0.1:8000/*` (`changeOrigin: true`, `rewrite: (reqPath) => reqPath.replace(/^\/api/, '')`).
  - `apiClient.js:228` defaults `baseURL` to `'/api'` with `withCredentials: true`.
- **Health Endpoint (`backend/app.py:1270-1281`, `backend/db/session.py:120-176`):**
  - `GET /health` and `GET /api/health` execute `SELECT 1` with a 2.0s timeout. They do **not** check Alembic revision alignment or table presence, so `/health` reports `"database": "connected"` even while `ml_models` and `dataset_storage_tombstones` are missing.

### B.3 Redacted Non-Secret Environment Configuration Evidence (Root `.env`)

| Variable | Observed Redacted Value / Status | Relevance |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://***@localhost:5432/datalens_dev` | Points to `datalens_dev` (at rev `0003_reports_and_items`). |
| `DATABASE_TEST_URL` | `postgresql+asyncpg://***@localhost:5432/datalens_test` | Points to `datalens_test` (at rev `0005_job_queue_schema`). |
| `APP_ENV` | `production` | **Mismatch for local dev**: blocks protected Alembic runs if exported; disables local loopback CSRF fallback (`auth.py:212`); activates production cookie/email policies. |
| `COOKIE_SECURE` | `true` | Works on `http://localhost:5173` in Chrome, fails over plain HTTP on `127.0.0.1` or non-Chromium browsers. |
| `COOKIE_SAMESITE` | `lax` | Compatible with same-origin Vite proxy `/api/*`. |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Matches Vite dev server on `localhost`. |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000` | Omits `http://127.0.0.1:5173`. |
| `CORS_ALLOW_CREDENTIALS` | `true` | Correctly enabled for cookie transport. |
| `GOOGLE_CLIENT_ID` | Set (73 chars, `1025...googleusercontent.com`) | Configured and valid format. |
| `VITE_GOOGLE_CLIENT_ID` | Set (73 chars, **exact match** with `GOOGLE_CLIENT_ID`) | Frontend/backend OAuth audience aligned. |
| `EMAIL_PROVIDER` | `smtp` (`SMTP_HOST` / `SMTP_PORT` configured; secrets not inspected) | Production SMTP configured. |
| `RECONCILER_*` | Not overridden in `.env` (defaults: `enabled=True`, `interval=60.0s`) | Reconciler runs every 60 seconds after FastAPI boot. |

### B.4 Baseline File Integrity (SHA-256)

| SHA-256 (lowercase hex) | File |
| :--- | :--- |
| `0de3b328aacc853b3aaa9f875983adb3b524ca08d9208f4eef624650ac9274c0` | `backend/routes/auth.py` |
| `1f4053904f23423fccd8e51cf622a98f2a28c7a4f59ba123350e72028ad1885e` | `backend/db/models/user.py` |
| `5f87e878707af6b62c8785739c0afd104f524758cf4a559a91e514b23ae11cc6` | `backend/db/models/core.py` |
| `78757664ffb0b1013a0a89e4a92064302edfeb83acc64b0f4d84bac31cbad3fb` | `backend/db/models/ml_model.py` |
| `e92cce5fa20c65b0a1de9667cb6b4962aff0102eea3da61a3fc9008c604dc797` | `backend/alembic/env.py` |
| `00a7c7be9d85ceaf7e9bb0a1a8b22654a64381c05a67a532ab0c3f58c89b7d51` | `backend/alembic/versions/0004_ml_models.py` |
| `6dca5882151274c3b6360a01ebe5c64fd3039f243e1db6c91853f7bcea4ad292` | `backend/alembic/versions/0005_job_queue_schema.py` |
| `dffb95ff81f0ca851828cc916916c4acd9dc34ab34d5e98ee0dcce04ecb820fc` | `backend/services/ml/reconciler.py` |
| `a5667e907123efffddb75109acb479483650d00ae7a1b3d5fc2bc95994979bf3` | `backend/security.py` |
| `278733ba75eddb1f29a6e65dae94654db07e2d8e940ac66745b3e3ef878ab779` | `backend/app.py` |
| `93fae0210dc6edbf32f02036768316dfd84c631d264e71a0a239648cfd34afe1` | `backend/config.py` |
| `b5eda1fe70ff762b0d9dabce28930dd1f3f0dfe25186c9f9dc8b5c2dc5135c51` | `backend/core/auth/config.py` |
| `376e49f2b59ca6afd60e382bd75eae17abfbf0ea48a5137601d139c9ce427c2b` | `backend/core/auth/security.py` |
| `47cf2d599c4c709c9cb21490ce8f49b04287cb21e6b7171d6c7dd215f53ac33f` | `backend/services/auth/google.py` |
| `47ee3fd61a6188613c96cae2d870368f9e16a1da289f38f7c5a5dde1a03e2eb6` | `frontend/src/context/AuthContext.jsx` |
| `06c78f7034ad586d79afb3e2a71bfbb4c98aaa4ac0836222a30858ad35b58a2f` | `frontend/src/utils/apiClient.js` |
| `ba163d7745316c8e8df49f25a26f566742be95176ea26c8327b1df2248cf611e` | `frontend/src/components/Auth/Login.jsx` |
| `88eda28998f8155c5fc85d89863011559be7fd88d5d61b91d1a7118b0ff382b6` | `frontend/src/components/Auth/GoogleSignInButton.jsx` |
| `cdae338c98bdf5d0c87cd2d5889e1447faf2605007d318dc326de49d0245b3d6` | `frontend/vite.config.ts` |

### B.5 Read-Only Commands Executed in Stage 0

1. `git rev-parse --show-toplevel`, `git branch --show-current`, `git rev-parse HEAD`, `git status --short`, `git diff --stat`, `git diff --cached --stat`.
2. PowerShell key-name-only `.env` key listing (`Get-Content .env` splitting key names before `=`, zero secret values printed).
3. Read-only Python/asyncpg inspection against `datalens_dev` and `datalens_test` inside `SET TRANSACTION READ ONLY` transactions (metadata, Alembic revisions, schemas, tables, columns, constraints, indexes, triggers, functions, 0005 pre-flight counts, masked user/session aggregate summaries, and read-only `select(User)` reproduction).
4. Read-only `Select-String` scan for COOP/COEP headers and PowerShell `Get-FileHash -Algorithm SHA256` baseline hashing.
5. `search_web` against `developers.google.com` for official Google Identity Services COOP guidance.

---

## Part C: Root Cause Analysis

### Finding F-01: `datalens_dev` Missing Alembic Migrations `0004_ml_models` and `0005_job_queue_schema` (`POST /auth/google` HTTP 500)

- **Finding ID:** `F-01`
- **Severity:** **P0 (Critical)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** PostgreSQL (`datalens_dev`), Alembic migrations, SQLAlchemy ORM (`User`, `Dataset`, `ProcessingJob`, `MLModel`), Authentication (`POST /auth/google`, plus every authenticated endpoint loading `User`).
- **Evidence Source:** Live read-only SQL against `datalens_dev` and `datalens_test`; Alembic script graph; SQLAlchemy ORM definitions; read-only `select(User)` reproduction.
- **File & Line References:**
  - `backend/routes/auth.py:1072-1074` (`select(User).where(User.id == account.user_id)`)
  - `backend/db/models/user.py:81-137` (`lazy="selectin"` on all 9 `User` relationships including `ml_models`, `datasets`, `processing_jobs`)
  - `backend/db/models/ml_model.py:42-219` (`MLModel` ORM)
  - `backend/db/models/core.py:92-125, 224-319` (`Dataset` and `ProcessingJob` columns added in `0005`)
  - `backend/alembic/versions/0004_ml_models.py:26-27, 224-325`
  - `backend/alembic/versions/0005_job_queue_schema.py:39-40, 221-513`
  - `backend/alembic/env.py:29-35, 101-133` (protected DB safety guard)
- **Root Cause:** `datalens_dev` is at Alembic revision `0003_reports_and_items`, whereas the SQLAlchemy ORM codebase requires schema revision `0005_job_queue_schema`. Migrations `0004_ml_models` and `0005_job_queue_schema` were verified and applied only to `datalens_test` (protected-DB safeguards in `backend/alembic/env.py` intentionally prevented unapproved migrations against `datalens_dev`). When `POST /auth/google` loads the matched `User` row at `auth.py:1073`, SQLAlchemy's `lazy="selectin"` eagerly queries `ml_models` (absent in `0003`), `datasets` (missing 3 `0005` columns), and `processing_jobs` (missing 10 `0005` columns), causing an unhandled `ProgrammingError` (`UndefinedTableError` / `UndefinedColumnError`) and HTTP 500.
- **User Impact:** Total failure of Google Sign-In for existing users, and total failure of *any* authenticated request (`get_current_user`, `signin`, `refresh`, `verify-email`, `/me`) for any existing user row in `datalens_dev`.
- **Security Impact:** No security bypass (fails closed with 500), but blocks legitimate authentication and audit trail continuity.
- **Recommended Action:** Plan and execute an explicitly approved, backed-up upgrade of `datalens_dev` through `0004_ml_models` and `0005_job_queue_schema` (`alembic upgrade head`) under Stage 1 / Stage 2 using the official `alembic/env.py` confirmation protocol.
- **Verification Method:** Confirm `alembic_version = '0005_job_queue_schema'`, physical existence of `ml_models`, `dataset_storage_tombstones`, trigger/function, and all `0005` columns/constraints/indexes; verify `select(User)` and `POST /auth/google` succeed without 500.

---

### Finding F-02: ML Reconciler Failing Every Cycle on Missing `dataset_storage_tombstones`

- **Finding ID:** `F-02`
- **Severity:** **P0 (Critical)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** ML Reconciler (`ModelReconcilerWorker`), Dataset Deletion Lifecycle, PostgreSQL (`datalens_dev`).
- **Evidence Source:** Live read-only SQL against `datalens_dev` (`dataset_storage_tombstones` absent; `public functions: []`, `public triggers: []`); source code trace of `reconciler.py` and `0004_ml_models.py`.
- **File & Line References:**
  - `backend/app.py:113` (`await model_reconciler_worker.start()`)
  - `backend/services/ml/reconciler.py:481-516` (`_run_loop`), `692-741` (`_discover_pending_tombstones`), `1269-1407` (`run_cycle`)
  - `backend/db/models/ml_model.py:222-357` (`DatasetStorageTombstone`)
  - `backend/alembic/versions/0004_ml_models.py:34-125, 132-215, 326-330`
- **Root Cause:** Shares the **exact same root cause as `F-01`**: migration `0004_ml_models` has never been applied to `datalens_dev`. `ModelReconcilerWorker` starts automatically on FastAPI startup (`RECONCILER_ENABLED=true`, 60s interval) and executes Phase 1 (`_discover_pending_tombstones()`), querying `dataset_storage_tombstones`. PostgreSQL raises `UndefinedTableError`, which `run_cycle()` catches at line `1362`, recording `failed_operations: 1`, `tombstones_inspected: 0`, `retry_attempts: 0`. In addition, because `trg_datasets_record_storage_tombstone` is absent, deleting a dataset in `datalens_dev` currently does **not** record a durable storage tombstone!
- **User Impact:** Continuous background error log spam every 60 seconds; dataset deletion cleanup cannot rely on durable tombstones or reconciler recovery.
- **Security Impact:** Orphaned model/dataset/vector artifacts on disk would not be cleaned up reliably across crashes; tenant storage cleanup durability is degraded until `0004_ml_models` is applied.
- **Recommended Action:** Apply `0004_ml_models` (and `0005_job_queue_schema`) in Stage 2; verify `ModelReconcilerWorker.run_cycle()` completes cleanly with `failed_operations: 0` in Stage 4. Do **not** disable the reconciler or suppress missing-table errors.
- **Verification Method:** Verify table, constraints, indexes, `fn_record_dataset_storage_tombstone()`, and `trg_datasets_record_storage_tombstone` exist in `datalens_dev`, then verify healthy reconciler cycles and tombstone recovery tests in Stage 4.

---

### Finding F-03: Email/Password Sign-In `POST /auth/signin` Returned `401 Unauthorized` (`Invalid email or password.`)

- **Finding ID:** `F-03`
- **Severity:** **P1 (High — User Confusion / Account-Type Reality)**
- **Classification:** **CONFIRMED FACT** (mechanism & database account state) + **UNKNOWN** (exact unlogged email string submitted on Dec 4).
- **Affected Subsystem:** Email/Password Authentication (`POST /auth/signin`), `datalens_dev.users`.
- **Evidence Source:** Read-only SQL on `datalens_dev.users` + `accounts`; read-only `select(User)` reproduction; full trace of `auth.py:620-673` and `core/auth/security.py:21-60`.
- **File & Line References:**
  - `backend/routes/auth.py:89-95` (`SignInRequest.normalize_email`), `620-673` (`signin`)
  - `backend/core/auth/security.py:21-60` (Argon2id `PasswordHasher`, `verify_password`)
  - `frontend/src/components/Auth/Login.jsx:24-42`
- **Root Cause:**
  1. **Why Dec 4 returned `401` instead of `500`:** On `datalens_dev` at revision `0003`, any `select(User)` matching an existing row immediately raises HTTP 500 inside `await db.execute(stmt)` (`auth.py:631`) due to `F-01` before reaching password verification (`auth.py:635`). Therefore, the Dec 4 `POST /auth/signin` request submitted an email that had **no matching row** in `datalens_dev.users` (`select(User)` returned `None`, skipped `selectin` queries, and legitimately returned `401 Invalid email or password.`).
  2. **Confirmed account inventory in `datalens_dev.users` (4 rows total, all emails normalized lowercase without whitespace):**
     - `d62976f3...` (`mo***g@gmail.com`, `role=user`, `is_active=True`, `is_verified=True`): **`password_hash = NULL`**, linked to `google` OAuth (`accounts`: 1 row). Owns all 16 datasets and 2 reports.
     - `a3c0d033...` (`te***r@datalens.ai`, `role=user`, `is_active=True`, `is_verified=True`): **`password_hash` present** (`$argon2id$v=19`, 97 chars), no OAuth links.
     - `ccd391c3...` (`de***d@datalens.ai`, `role=user`, `is_active=True`, `is_verified=False`): **`password_hash = NULL`**, no OAuth links.
     - `35c00e20...` (`de***a@datalens.ai`, `role=user`, `is_active=True`, `is_verified=False`): **`password_hash = NULL`**, no OAuth links.
  3. **Post-migration implication:** Even after `F-01` is resolved, attempting Email/Password sign-in with the owner's Google-only account (`d62976f3...`) will **still** return `401 Invalid email or password.` by design because `user.password_hash IS NULL` (`auth.py:635`).
- **User Impact:** Users attempting email/password login with either an unregistered email or a Google-only account receive generic `401 Invalid email or password.`.
- **Security Impact:** Argon2id hashing, constant-time verification, email normalization, and account-enumeration resistance are **intact and working as designed**. Do **not** weaken anti-enumeration behavior or auto-link passwords.
- **Recommended Action:** No password-verification code bug to patch. After Stage 2 DB migration, verify Email/Password Sign-In with a synthetic verified test account (in `datalens_test`) and confirm with the owner whether they intend to use Google Sign-In for `mo***g@gmail.com` or register/reset a local password via the standard `/forgot-password` -> `/reset-password` flow.
- **Verification Method:** Automated integration tests for valid password login, wrong password, nonexistent email, unverified account (`403`), deactivated account (`403`), and Google-only account (`401` on password form) against `datalens_test`.

---

### Finding F-04: Refresh Session `POST /auth/refresh` Returned `401 Unauthorized` (Expected for Expired/Absent Cookie)

- **Finding ID:** `F-04`
- **Severity:** **P3 (Expected Behavior for Unauthenticated/Expired Session — Tracked Separately from `F-05`/`F-06`)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Session Restoration (`AuthContext`), Refresh Endpoint (`POST /auth/refresh`), `datalens_dev.sessions`.
- **Evidence Source:** Live read-only SQL on `datalens_dev.sessions`; code trace of `AuthContext.jsx:107-124`, `apiClient.js:259-268`, and `auth.py:875-984`.
- **File & Line References:**
  - `frontend/src/context/AuthContext.jsx:109-124` (`restoreSession()` calls `refreshAuthSession()` unconditionally on boot)
  - `backend/routes/auth.py:884-946`
- **Root Cause:** `datalens_dev.sessions` contains **0 active sessions** (`35` total rows: `24` revoked, `11` expired; most recent session created `2026-11-06T12:58:46Z`, expired `2026-11-13T12:58:46Z`). On December 4, 2026, `AuthProvider` booted and executed `POST /api/auth/refresh` once (deduplicated under `React.StrictMode` by `inFlightRefreshPromise`). With no cookie (or an expired Nov 6 cookie), FastAPI correctly returned `401`, `AuthContext` caught it silently (`AuthContext.jsx:117-121`), set `loading = false`, and `ProtectedRoute` redirected cleanly to `/login` with **no infinite loop**.
- **User Impact:** Normal unauthenticated visit triggers one expected `401` network entry in DevTools on initial boot.
- **Security Impact:** None; session expiry enforcement functioned properly.
- **Recommended Action:** Preserve fail-closed 401 behavior on missing/expired refresh cookies; address the real refresh defects documented in `F-05`, `F-06`, and `F-08`.
- **Verification Method:** After Stage 2/3, confirm fresh login sets `datalens_refresh_token` cookie and subsequent reload restores session via `200 OK` on `POST /auth/refresh` with token rotation.

---

### Finding F-05: Custom `http_exception_handler` Silently Drops `_clear_refresh_cookie(response)` and `exc.headers`

- **Finding ID:** `F-05`
- **Severity:** **P1 (High)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Backend Global Exception Handling & Cookie Clearing (`POST /auth/refresh`, `get_current_user`).
- **Evidence Source:** Source code inspection of `backend/security.py` and `backend/routes/auth.py`.
- **File & Line References:**
  - `backend/security.py:393-430` (`http_exception_handler`)
  - `backend/routes/auth.py:168-176` (`_clear_refresh_cookie`), `899, 915, 932, 942, 958` (calls `_clear_refresh_cookie(response)` immediately before `raise HTTPException(...)`), `244, 253, 259` (`headers={"WWW-Authenticate": "Bearer"}`)
- **Root Cause:** In FastAPI/Starlette, headers mutated on the injected `Response` parameter (such as `response.delete_cookie(...)`) are **only** emitted if the route returns normally; when a route raises `HTTPException`, Starlette dispatches to the exception handler instead. `backend/security.py:420-430` constructs a fresh `JSONResponse(status_code=exc.status_code, content=...)` without forwarding `exc.headers` (dropping `WWW-Authenticate: Bearer` on 401s) and without any mechanism to emit the `Set-Cookie` deletion header from `_clear_refresh_cookie(response)`!
- **User Impact:** Whenever a user has an expired, invalid, or revoked `datalens_refresh_token` cookie, `POST /auth/refresh` returns 401 **without clearing the browser cookie**, causing every subsequent page load to keep sending the dead/revoked cookie to `/auth/refresh` (which can repeatedly hit the reuse-detection branch if revoked!).
- **Security Impact:** Stale/revoked cookies persist in the browser after compromise revocation or expiration; RFC 6750 `WWW-Authenticate: Bearer` headers are stripped from 401 responses.
- **Recommended Action:** Forward `headers=exc.headers` in `http_exception_handler` (`backend/security.py:420`) and ensure `_clear_refresh_cookie` on `HTTPException` error paths in `auth.py` returns a response (or attaches cookie-deletion headers safely via `JSONResponse` / `exc.headers` or helper) so `Set-Cookie: datalens_refresh_token=""; Max-Age=0` is actually delivered on 401 responses.
- **Verification Method:** Integration test verifying `Set-Cookie` deletion header (`Max-Age=0`) is physically present on HTTP 401 responses from `/auth/refresh` for invalid, expired, and revoked tokens, and `WWW-Authenticate: Bearer` is preserved on Bearer 401s.

---

### Finding F-06: Axios 401 Interceptor Omits `/auth/google` (and OTP/Reset Endpoints) and Uses a Separate Refresh Lock

- **Finding ID:** `F-06`
- **Severity:** **P1 (High)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Frontend HTTP Client & Session Refresh Coordination (`apiClient.js`).
- **Evidence Source:** Direct source code analysis of `frontend/src/utils/apiClient.js` and `AuthContext.jsx`.
- **File & Line References:**
  - `frontend/src/utils/apiClient.js:253-268` (`refreshAuthSession` + `inFlightRefreshPromise`)
  - `frontend/src/utils/apiClient.js:282-348` (`isRefreshing`, `isAuthEndpoint`, raw `axios.post` at line `325`)
  - `frontend/src/context/AuthContext.jsx:33, 111` (calls `refreshAuthSession()`)
- **Root Cause:** Two distinct defects in `apiClient.js`:
  1. `isAuthEndpoint` (`lines 301-305`) only checks `/auth/signin`, `/auth/signup`, `/auth/refresh`, and `/auth/logout`. It **omits `/auth/google`**, `/auth/verify-email`, `/auth/reset-password`, `/auth/forgot-password`, and `/auth/logout-all`. If `POST /auth/google` returns `401 Unauthorized` (e.g., expired/invalid Google ID token), the response interceptor intercepts it, issues a spurious `POST /auth/refresh`, fails with 401 (`"Refresh token missing."`), invokes `onLogoutFn()`, and rejects with `refreshErr` — **destroying the real Google authentication error message**.
  2. Line `325` calls raw `axios.post(...)` directly using `isRefreshing` rather than delegating to `refreshAuthSession()` (`inFlightRefreshPromise`). If a protected API request receives 401 at the same moment `AuthContext`'s proactive timer or boot `restoreSession()` calls `refreshAuthSession()`, **two concurrent `/auth/refresh` requests** can fire with the same rotating refresh token!
- **User Impact:** Masked Google auth errors (`"Refresh token missing."` instead of the real Google error) and potential concurrent refresh race causing spurious 401 logout.
- **Security Impact:** Concurrent submission of a single-use rotating refresh token degrades refresh rotation reliability (relying on the 15s grace window rather than true client-side single-flight deduplication).
- **Recommended Action:** Expand `isAuthEndpoint` to include `/auth/google` (and other non-Bearer auth routes: `/auth/verify-email`, `/auth/resend-verification`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/logout-all`), and unify the 401 interceptor's refresh call through `refreshAuthSession()` so there is a single shared in-flight promise across the entire frontend.
- **Verification Method:** Unit tests in `frontend/src/utils/authClient.test.js` proving (a) 401 from `/auth/google` does NOT trigger `/auth/refresh` and preserves the original error, and (b) overlapping `refreshAuthSession()` + 401 interceptor calls send exactly 1 `POST /auth/refresh`.

---

### Finding F-07: Dual, Uncoordinated Error Banners on Login (and Signup) UI

- **Finding ID:** `F-07`
- **Severity:** **P2 (Medium)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Frontend Login & Signup UI (`Login.jsx`, `Signup.jsx`, `GoogleSignInButton.jsx`).
- **Evidence Source:** Direct source code analysis.
- **File & Line References:**
  - `frontend/src/components/Auth/Login.jsx:18, 26, 66-87, 194`
  - `frontend/src/components/Auth/GoogleSignInButton.jsx:22, 39, 46, 117-125`
  - `frontend/src/components/Auth/Signup.jsx:19, 29, 67-75, 270`
- **Root Cause:** `Login.jsx` renders its own top-level `errorMsg` banner (`lines 66-87`), while `GoogleSignInButton.jsx` renders a completely separate internal `errorMsg` banner (`lines 117-125`) without state coordination (`Login.jsx:194` does not pass `onError` or reset signal). When Email Sign-In fails (401 `"Invalid email or password."`) and the user then attempts Google Sign-In (500 `"An unexpected error occurred. Please try again."`), **both red alert banners stay visible simultaneously**, showing stale state from the prior action. The reverse order (Google error followed by email submit) leaves Google's stale banner visible too.
- **User Impact:** Confusing, contradictory simultaneous error alerts during sign-in troubleshooting.
- **Security Impact:** None.
- **Recommended Action:** Centralize auth error display in `Login.jsx` (and `Signup.jsx`) via `GoogleSignInButton` callbacks (`onStart` / `onError` / controlled error display or clearing sibling error on new attempt) so only the current attempt's accurate error is displayed.
- **Verification Method:** Component/E2E browser test verifying email-fail -> Google-fail (and vice versa) displays exactly one accurate alert banner with cleared prior state.

---

### Finding F-08: Local Development `.env` Has `APP_ENV=production`, `COOKIE_SECURE=true`, and Missing `127.0.0.1:5173` in `CORS_ORIGINS`

- **Finding ID:** `F-08`
- **Severity:** **P2 (Medium)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Environment Configuration (`.env`), CSRF Origin Guard (`auth.py:179-219`), Cookie Flags (`core/auth/config.py:50-61`), Alembic Guard (`alembic/env.py:111-115`).
- **Evidence Source:** Read-only redacted `.env` metadata inspection and source code review.
- **File & Line References:**
  - `<repo_root>/.env` (`APP_ENV=production`, `COOKIE_SECURE=true`, `CORS_ORIGINS=http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000`)
  - `backend/alembic/env.py:111-115` (blocks protected DB overrides if `APP_ENV=production`)
  - `backend/routes/auth.py:210-219` (loopback fallback only active when `not app_settings.is_production`)
  - `backend/core/auth/config.py:50-61`
- **Root Cause:** Local `.env` points to `datalens_dev` and `http://localhost:5173` while setting `APP_ENV=production` and `COOKIE_SECURE=true`.
  - Under `APP_ENV=production`:
    1. Accessing the app via `http://127.0.0.1:5173` fails CSRF origin validation (`403 Cross-origin request rejected.`) on `/auth/refresh`, `/auth/logout`, `/auth/google` because `127.0.0.1:5173` is missing from `CORS_ORIGINS` and the dev loopback rule at `auth.py:212` is disabled.
    2. `COOKIE_SECURE=true` over plain HTTP works on `http://localhost:5173` in Chromium (due to Chrome's trustworthy-localhost exception), but fails to store/transmit the refresh cookie on `http://127.0.0.1:5173` or non-Chromium browsers/HTTP clients.
    3. Any Alembic invocation that inherits `APP_ENV=production` is unconditionally refused against `datalens_dev`.
- **User Impact:** Fragile local dev cookie/origin behavior if accessed via `127.0.0.1:5173` or non-Chrome browsers, and unexpected production-mode guard rejections during local development.
- **Security Impact:** **Important nuance** — `APP_ENV=production` in `.env` may have been intentionally set by the owner to test production hardening (e.g. strict SMTP / strict CORS). Do **not** blindly weaken `.env` without explicit owner confirmation! If local HTTP dev is intended, `APP_ENV=development` and `COOKIE_SECURE=false` are appropriate locally while keeping `APP_ENV=production` + `COOKIE_SECURE=true` in real HTTPS production deployments.
- **Recommended Action:** Confirm owner intent at Gate 1/3 before editing `.env` (specifically whether `.env` should use `APP_ENV=development` and `COOKIE_SECURE=false` for local HTTP development, and whether `http://127.0.0.1:5173` should be allowed).
- **Verification Method:** Verify cookie issuance (`Set-Cookie` attributes) and origin acceptance on `http://localhost:5173` (and `127.0.0.1:5173` if approved) in Stage 3/5.

---

### Finding F-09: Unbounded Cascading `lazy="selectin"` on `User` Amplifies Schema Drift and Every Auth Request

- **Finding ID:** `F-09`
- **Severity:** **P2 (Medium — Architectural / Performance & Blast-Radius Risk)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** SQLAlchemy ORM (`User`, `Dataset`, `Conversation`, `Report`).
- **Evidence Source:** Direct ORM inspection and empirical read-only `select(User)` reproduction.
- **File & Line References:**
  - `backend/db/models/user.py:81-137` (all 9 relationships set to `lazy="selectin"`)
  - `backend/db/models/core.py:127-156` (`Dataset` also cascades `lazy="selectin"` to `conversations`, `processing_jobs`, `reports`, `ml_models`), `190` (`Conversation.messages`), `424` (`Report.items`)
- **Root Cause:** Every `select(User)` executed in `get_current_user` (every authenticated API request), `signin`, `refresh`, and `google_sign_in` eagerly loads **all** of the user's `accounts`, `sessions`, `otp_challenges`, `datasets`, `conversations`, `messages`, `audit_logs`, `processing_jobs`, `reports`, `report_items`, and `ml_models` — even though `UserResponse` and auth checks only need columns from `users`!
- **User Impact:** (1) Expanded the blast radius of a missing ML/queue schema migration into a complete authentication outage; (2) creates severe latency and memory degradation as a user accumulates audit logs, chat messages, sessions, and datasets.
- **Security Impact:** Increases DoS surface on authenticated endpoints (loading full historical `audit_logs` and `messages` into memory on every JWT check).
- **Recommended Action:** **Do NOT disable `User.ml_models` or bypass migrations to "fix" `F-01`.** First restore full schema parity in Stage 2. As a separate, carefully verified follow-up (or scoped decision in Stage 3 only if approved after auditing all callers for async lazy-load expectations), consider explicit `noload("*")` on lightweight auth lookups (`get_current_user`, `signin`, `refresh`, `google_sign_in`) where relationships are never accessed — preserving ORM relationships intact while eliminating 10+ unnecessary queries per auth call.
- **Verification Method:** Audit all callers of `get_current_user` / `auth.py` and run full backend test suite to guarantee zero `MissingGreenlet` regressions if `noload` is ever added.

---

### Finding F-10: Vite Proxy `ECONNREFUSED 127.0.0.1:8000` (Backend Not Listening at Request Time)

- **Finding ID:** `F-10`
- **Severity:** **P2 (Operational / Startup Sequencing)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Local Dev Startup / Vite Proxy (`frontend/vite.config.ts`).
- **Evidence Source:** Observed Dec 4 Vite logs (`ECONNREFUSED 127.0.0.1:8000` followed later by successful FastAPI HTTP 401/500 responses) and `frontend/vite.config.ts:17-20, 63-74`.
- **File & Line References:** `frontend/vite.config.ts:17-20, 63-74`; `frontend/src/utils/apiClient.js:212-235`.
- **Root Cause:** `vite.config.ts` proxies `/api/*` to `http://127.0.0.1:8000`. The `ECONNREFUSED` errors occurred purely because the FastAPI/Uvicorn backend was not yet running (or had stopped/reloaded) on `127.0.0.1:8000` when the browser opened `http://localhost:5173`. Once Uvicorn was started, proxy routing worked (`POST /api/auth/*` reached FastAPI and returned 401/500).
- **User Impact:** Transient connection failures if frontend is launched before backend is listening.
- **Security Impact:** None.
- **Recommended Action:** Start backend (`backend\.venv\Scripts\python.exe -m uvicorn app:app --reload --host 127.0.0.1 --port 8000`) and verify `GET http://127.0.0.1:8000/health` before browser testing. No proxy code change required.
- **Verification Method:** Confirm `GET /health` via `127.0.0.1:8000` and `GET /api/health` via `localhost:5173` both return HTTP 200.

---

### Finding F-11: Google Identity Services COOP `window.postMessage` Console Warning

- **Finding ID:** `F-11`
- **Severity:** **P3 (Low — Non-Blocking Console Warning)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** Frontend HTTP Headers / Google Identity Services (`GoogleSignInButton.jsx`, `vite.config.ts`).
- **Evidence Source:** Repository-wide COOP/COEP search (0 matches); `GoogleSignInButton.jsx:58-97`; Dec 4 traceback proving ID token reached `auth.py:1073`; official Google Identity Services documentation (`developers.google.com`).
- **File & Line References:** `frontend/src/components/Auth/GoogleSignInButton.jsx:58-97`; `frontend/vite.config.ts:63-92`; `backend/security.py:193-206`.
- **Root Cause:** DataLens currently sends **no** `Cross-Origin-Opener-Policy` header on Vite dev/preview pages or FastAPI responses. The console message `Cross-Origin-Opener-Policy policy would block the window.postMessage call.` is emitted by Chromium during GIS popup cross-window probing (`https://accounts.google.com/gsi/client`). Crucially, **this warning did NOT block authentication**: the GIS popup delivered a valid `id_token`, which passed backend cryptographic verification and matched the user's `Account` row before hitting `F-01` (`auth.py:1073`).
- **User Impact:** Browser console warning only; no proven functional blockage.
- **Security Impact:** Never remove existing security headers or set `unsafe-none` blindly. Per official Google Identity Services documentation, setting `Cross-Origin-Opener-Policy: same-origin-allow-popups` on frontend HTML pages maintains browsing-context isolation while explicitly allowing GIS popup communication.
- **Recommended Action:** Do not treat as a P0/P1 blocker. Optionally add `Cross-Origin-Opener-Policy: same-origin-allow-popups` to `frontend/vite.config.ts` (`server.headers` and `preview.headers`) in Stage 3 only after verifying live browser behavior in a clean profile.
- **Verification Method:** Clean-profile Chrome DevTools console check during Google Sign-In flow in Stage 5.

---

### Finding F-12: Latent Attribute Mismatch in `ModelReconcilerWorker._get_or_create_lock_engine()` Fallback

- **Finding ID:** `F-12`
- **Severity:** **P3 (Low — Latent Fallback Bug, Not Triggering Current Failure)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** ML Reconciler (`backend/services/ml/reconciler.py`).
- **Evidence Source:** Direct comparison of `reconciler.py:375-382` and `db/config.py:78-80`.
- **File & Line References:** `backend/services/ml/reconciler.py:375-382`; `backend/db/config.py:78-80`.
- **Root Cause:** Line `375` accesses `db_settings.database_url`, but `DatabaseSettings` defines `db_settings.raw_url` and `db_settings.async_url` (there is no `database_url` attribute). In normal execution, lines `360-373` resolve the engine from `active_factory.kw.get("bind")` and return early, so this fallback is rarely reached; if ever reached without a bound session factory, it would raise `AttributeError`.
- **User Impact:** None currently observed; latent crash risk only if reconciler is initialized without a bound `AsyncEngine` session factory.
- **Security Impact:** None.
- **Recommended Action:** Optional surgical 2-line fix in Stage 4 (`db_settings.async_url`) if approved within Stage 4 scope.
- **Verification Method:** Unit test exercising `_get_or_create_lock_engine(factory=None)` with `db_settings.async_url`.

---

### Finding F-13: Browser Extension Noise & Cosmetic Secondary Warnings

- **Finding ID:** `F-13`
- **Severity:** **P3 (External / Informational — Out of Scope)**
- **Classification:** **CONFIRMED FACT**
- **Affected Subsystem:** User Browser Profile (external to DataLens) & Frontend Dev Informational Logs.
- **Evidence Source:** Codebase inspection (`0` references to `contentScript.bundle.js` or `chrome-extension://`); `frontend/package.json:30` (`react-router-dom@^6.30.6`); `frontend/src/App.jsx:16`.
- **Root Cause:** `chrome-extension://invalid/` and `contentScript.bundle.js` originate entirely from installed Chrome extensions. React Router v6 future-flag warnings, Browserslist age notices, and React DevTools messages are informational.
- **User Impact:** Console noise during development only.
- **Security Impact:** None.
- **Recommended Action:** Zero application changes. Use a clean/incognito Chrome profile for Stage 5 browser testing.
- **Verification Method:** Clean-profile browser console check in Stage 5.

---

## Part D: Database Investigation

### D.1 Redacted Database Identity & Runtime Metadata

| Property | Application DB (`DATABASE_URL`) | Test DB (`DATABASE_TEST_URL`) |
| :--- | :--- | :--- |
| **Sanitized URL** | `postgresql+asyncpg://***@localhost:5432/datalens_dev` | `postgresql+asyncpg://***@localhost:5432/datalens_test` |
| **PostgreSQL Version** | `PostgreSQL 18.6` (Windows x86_64 MSVC) | `PostgreSQL 18.6` (Windows x86_64 MSVC) |
| **`current_database()`** | `datalens_dev` | `datalens_test` |
| **`current_schema()`** | `public` | `public` |
| **`SHOW search_path`** | `"$user", public` | `"$user", public` |
| **`current_user` (role)** | `datalens_app` | `datalens_app` |
| **Available Schemas** | `information_schema`, `pg_catalog`, `public` | `information_schema`, `pg_catalog`, `public` |
| **`alembic_version` Table** | Present (`public.alembic_version`) | Present (`public.alembic_version`) |
| **Current Alembic Revision** | **`0003_reports_and_items`** (STALE — 2 revisions behind) | **`0005_job_queue_schema`** (AT HEAD) |
| **Physical Tables in `public`** | `12` (`accounts`, `alembic_version`, `audit_logs`, `conversations`, `datasets`, `messages`, `otp_challenges`, `processing_jobs`, `report_items`, `reports`, `sessions`, `users`) | `14` (all 12 + `dataset_storage_tombstones` + `ml_models`) |
| **Public Functions / Triggers** | `[]` / `[]` | `['fn_record_dataset_storage_tombstone']` / `[('datasets', 'trg_datasets_record_storage_tombstone')]` |

### D.2 Alembic Migration Graph & History

Single linear chain — **exactly 1 head**, **0 branches**, **0 broken links**:

```text
(base)
  └─> 0001_initial_schema        (2026-10-22) — users, accounts, sessions, otp_challenges, datasets, conversations, messages, processing_jobs, audit_logs
        └─> 0002_user_isolation  (2026-10-23) — processing_jobs.user_id + FK/idx; datasets & conversations composite (user_id, id) indexes
              └─> 0003_reports_and_items (2026-10-31) — reports, report_items  <=== [datalens_dev IS HERE]
                    └─> 0004_ml_models   (2026-11-06) — dataset_storage_tombstones, datasets uq_datasets_user_id_id, ml_models, AFTER DELETE tombstone trigger/function
                          └─> 0005_job_queue_schema (2026-11-21) [HEAD] — datasets activation cols/CHECKs; processing_jobs 10 queue cols, NOT NULL user_id, composite FK, 5 CHECKs, 5 indexes  <=== [datalens_test IS HERE]
```

### D.3 ORM Metadata vs. Physical Schema Comparison

- **`datalens_test` (at `0005_job_queue_schema`) vs. SQLAlchemy `Base.metadata`:**
  - Missing tables: **`[]`**
  - Column diffs across all 13 ORM tables: **`[]`**
  - Trigger & function parity: **100% match** (`trg_datasets_record_storage_tombstone`, `fn_record_dataset_storage_tombstone`).
  - **Conclusion:** There is **zero ORM-vs-migration drift**. Migrations `0004_ml_models` and `0005_job_queue_schema` accurately and completely construct the schema required by the current SQLAlchemy models.

- **`datalens_dev` (at `0003_reports_and_items`) vs. SQLAlchemy `Base.metadata`:**

| Object | Status in `datalens_dev` | Missing From Revision | Details |
| :--- | :--- | :--- | :--- |
| Table `public.ml_models` | **ABSENT** | `0004_ml_models` | Missing entire table (24 cols, PK, 2 FKs, 1 UQ, 5 CHECKs, 5 indexes). |
| Table `public.dataset_storage_tombstones` | **ABSENT** | `0004_ml_models` | Missing entire table (12 cols, PK, 3 CHECKs, 2 indexes). |
| Constraint `datasets.uq_datasets_user_id_id` | **ABSENT** | `0004_ml_models` | Required by composite FKs in `ml_models` (`0004`) and `processing_jobs` (`0005`). |
| Trigger `trg_datasets_record_storage_tombstone` + Function `fn_record_dataset_storage_tombstone()` | **ABSENT** | `0004_ml_models` | Required for durable tombstone creation on `DELETE FROM datasets`. |
| Table `datasets` — 3 columns + 3 CHECKs | **ABSENT** | `0005_job_queue_schema` | Missing `indexing_status` (default `'PENDING'`), `active_vector_version` (nullable), `storage_state` (default `'AVAILABLE'`), and 3 CHECK constraints. |
| Table `processing_jobs` — 10 columns, NOT NULL, FK swap, 5 CHECKs, 5 indexes | **ABSENT** | `0005_job_queue_schema` | Missing `claim_epoch`, `attempt_count`, `max_attempts`, `shutdown_yield_count`, `available_at`, `locked_by`, `locked_at`, `lease_expires_at`, `worker_heartbeat_at`, `completed_at`; `user_id` still nullable; still has `fk_processing_jobs_dataset_id_datasets` instead of `fk_processing_jobs_user_dataset_datasets`. |

### D.4 `ml_models` Expected Schema Investigation (`backend/db/models/ml_model.py` vs. `0004_ml_models.py`)

- **Target Schema:** `public.ml_models`
- **Columns (24):** `id` (UUID PK), `user_id` (UUID NOT NULL), `dataset_id` (UUID NOT NULL), `name` (VARCHAR(255) NOT NULL default `'Trained Model'`), `target_column` (VARCHAR(255) NOT NULL), `problem_type` (VARCHAR(50) NOT NULL), `algorithm_name` (VARCHAR(100) NOT NULL), `status` (VARCHAR(50) NOT NULL default `'active'`), `artifact_path` (VARCHAR(1024) NOT NULL), `artifact_size_bytes` (BIGINT NOT NULL default `1`), `artifact_checksum` (VARCHAR(64) NOT NULL), `metrics` (JSONB NOT NULL), `feature_schema` (JSONB NOT NULL), `selected_features` (JSONB NOT NULL), `feature_drivers` (JSONB), `baseline_scenario` (JSONB), `baseline_prediction` (FLOAT), `baseline_predicted_class` (VARCHAR(255)), `baseline_probabilities` (JSONB), `training_metadata` (JSONB), `idempotency_key` (VARCHAR(128)), `request_fingerprint` (VARCHAR(64)), `created_at` (TIMESTAMPTZ NOT NULL default `now()`), `updated_at` (TIMESTAMPTZ NOT NULL default `now()`).
- **Foreign Keys (2):** `fk_ml_models_user_id_users` (`user_id -> users.id ON DELETE CASCADE`), `fk_ml_models_user_dataset_datasets` (`(user_id, dataset_id) -> datasets(user_id, id) ON DELETE CASCADE` — enforces composite tenant ownership).
- **Unique Constraints (1):** `uq_ml_models_idempotency` (`user_id, dataset_id, idempotency_key`).
- **CHECK Constraints (5):** `ck_ml_models_status`, `ck_ml_models_problem_type`, `ck_ml_models_artifact_checksum_length`, `ck_ml_models_artifact_path_relative`, `ck_ml_models_artifact_size_positive`.
- **Indexes (5):** `ix_ml_models_user_id`, `ix_ml_models_dataset_id`, `ix_ml_models_user_id_dataset_id`, `ix_ml_models_status`, `ix_ml_models_created_at`.
- **Parity:** Exact match between `MLModel` ORM and `0004_ml_models.py`.

### D.5 `dataset_storage_tombstones` Expected Schema Investigation (`backend/db/models/ml_model.py` vs. `0004_ml_models.py`)

- **Target Schema:** `public.dataset_storage_tombstones`
- **Columns (12):** `dataset_id` (UUID PK), `user_id` (UUID nullable for legacy unowned datasets), `dataset_storage_path` (VARCHAR(1024) NOT NULL), `model_storage_path` (VARCHAR(1024) nullable), `models_cleared` (BOOLEAN NOT NULL default `false`), `dataset_files_cleared` (BOOLEAN NOT NULL default `false`), `vectors_cleared` (BOOLEAN NOT NULL default `false`), `cache_cleared` (BOOLEAN NOT NULL default `false`), `retry_count` (INTEGER NOT NULL default `0`), `last_error` (TEXT), `created_at` (TIMESTAMPTZ NOT NULL default `now()`), `updated_at` (TIMESTAMPTZ NOT NULL default `now()`).
- **Foreign Keys:** Intentionally `0` (tombstone rows survive `DELETE FROM datasets`).
- **CHECK Constraints (3):** `ck_dataset_storage_tombstones_retry_count_non_negative`, `ck_dataset_storage_tombstones_paths_relative`, `ck_dataset_storage_tombstones_legacy_coherence`.
- **Indexes (2):** `ix_dataset_storage_tombstones_user_id`, `ix_dataset_storage_tombstones_created_at`.
- **Trigger & Function:** `trg_datasets_record_storage_tombstone` (`AFTER DELETE ON datasets FOR EACH ROW`) calling `fn_record_dataset_storage_tombstone()` (fail-closed on ownership/path conflicts, preserves completed flags and retry metadata).
- **Parity:** Exact match between `DatasetStorageTombstone` ORM and `0004_ml_models.py`.

### D.6 Live Data Readiness in `datalens_dev` for `0004` & `0005` (Read-Only Pre-Flight Audit)

Existing row counts in `datalens_dev` (must be preserved 100%):
- `users`: `4`, `accounts`: `1`, `sessions`: `35`, `otp_challenges`: `2`, `datasets`: `16` (all 16 have `user_id IS NOT NULL`), `conversations`: `7`, `messages`: `29`, `processing_jobs`: `14` (all 14 are `job_type='ingestion'`, `status='pending'`), `audit_logs`: `7`, `reports`: `2`, `report_items`: `11`.

All 9 fail-closed pre-flight validation checks defined in `0005_job_queue_schema.py:96-172` were executed read-only against `datalens_dev`:

| Pre-Flight Check (`0005_job_queue_schema`) | Violation Count in `datalens_dev` | Result |
| :--- | :---: | :---: |
| `null_job_user_id` | `0` | PASS |
| `orphaned_dataset_ref` | `0` | PASS |
| `unowned_parent_dataset` | `0` | PASS |
| `cross_tenant_owner_mismatch` | `0` | PASS |
| `invalid_status` | `0` | PASS |
| `blank_job_type` | `0` | PASS |
| `legacy_processing_without_lease_metadata` | `0` | PASS |
| `duplicate_active_vector_datasets` | `0` | PASS |
| `duplicate_active_non_vector_pairs` | `0` | PASS |

**Result:** `datalens_dev` has **zero data-integrity blockers** for upgrading cleanly from `0003_reports_and_items` -> `0004_ml_models` -> `0005_job_queue_schema`.

---

## Part E: Authentication Execution Analysis

### E.1 Email Sign-In (`POST /auth/signin`)

1. **Entry Point:** `Login.jsx:24-42` -> `AuthContext.login()` (`AuthContext.jsx:133-138`) -> `apiClient.post('/auth/signin', { email, password })` -> Vite proxy `/api/auth/signin` -> `127.0.0.1:8000/auth/signin`.
2. **Validation:** `SignInRequest` (`auth.py:89-95`) validates `EmailStr` and normalizes `email.strip().lower()`.
3. **ORM Query (`auth.py:630-632`):** `await db.execute(select(User).where(User.email == email))`.
   - **Failure Point A (if email exists in `datalens_dev` while at rev `0003`):** SQLAlchemy triggers `lazy="selectin"` on `User`'s 9 relationships (`ml_models`, `datasets`, `processing_jobs`, etc.) -> **HTTP 500 `ProgrammingError`**.
   - **Failure Point B (observed Dec 4 `401`):** `select(User)` returned `None` (email not present in `datalens_dev.users`) -> skips `selectin` -> reaches `auth.py:635` -> returns **`401 Invalid email or password.`**.
   - **Post-Migration Behavior for `d62976f3...` (`mo***g@gmail.com`):** Account has `password_hash = NULL` (Google-only) -> `not user.password_hash` is True at `auth.py:635` -> legitimately returns **`401 Invalid email or password.`**.
4. **Password Verification & Session Issuance (`auth.py:635-673`):** Argon2id `verify_password()` -> checks `is_active` (`403`) and `is_verified` (`403`) -> inserts `DBSession` (`SHA-256` token hash, 7-day TTL) -> commits -> sets `HttpOnly` cookie `datalens_refresh_token` -> issues HS256 JWT (15m TTL).
5. **Frontend State Transition:** `Login.jsx` stores error in local `errorMsg` (does NOT clear `GoogleSignInButton`'s separate `errorMsg` — `F-07`).

### E.2 Google Sign-In (`POST /auth/google`)

1. **Entry Point:** `GoogleSignInButton.jsx:58-87` initializes Google Identity Services (`window.google.accounts.id.initialize({ client_id, callback })`) and renders the GSI button.
2. **Popup & Callback:** User authenticates in Google popup -> Chrome logs benign COOP warning (`F-11`) -> GIS delivers `response.credential` (`id_token`) to `activeGsiResponseHandler` -> calls `AuthContext.googleLogin(idToken)` -> `apiClient.post('/auth/google', { id_token })` -> proxied to `127.0.0.1:8000/auth/google`.
3. **CSRF Origin Check (`auth.py:1048`):** `_validate_origin(request)` passes for `http://localhost:5173`. (Would fail with `403` for `http://127.0.0.1:5173` under current `APP_ENV=production` + `CORS_ORIGINS` — `F-08`.)
4. **Google ID Token Verification (`auth.py:1050-1058`, `services/auth/google.py:41-88`):** `id_token.verify_oauth2_token(..., audience=GOOGLE_CLIENT_ID)` verifies signature, `aud`, `iss` (`accounts.google.com` / `https://accounts.google.com`), `sub`, `email`, and `email_verified == True`. **Succeeded on Dec 4.** (Note: if this step ever returns `401`, `apiClient.js:301-307` would wrongly intercept it and call `/auth/refresh` — `F-06`.)
5. **Account Lookup (`auth.py:1063-1068`):** `SELECT ... FROM accounts WHERE provider='google' AND provider_account_id=sub` -> **Succeeded on Dec 4**, returning the 1 existing Google `Account` linked to `d62976f3...`.
6. **FAILURE POINT (`auth.py:1072-1074`):** `user_res = await db.execute(select(User).where(User.id == account.user_id))` -> finds `User` row -> triggers `lazy="selectin"` -> PostgreSQL raises **`UndefinedTableError: relation "ml_models" does not exist`** (`F-01`, plus `0005` missing columns on `datasets`/`processing_jobs`) -> unhandled exception handler (`backend/security.py:453-471`) logs traceback and returns **HTTP 500 `"An unexpected error occurred. Please try again."`**.
7. **Frontend State Transition:** `GoogleSignInButton.jsx:44-49` sets its own `errorMsg` without clearing `Login.jsx`'s prior `errorMsg` (`F-07`).

### E.3 Refresh (`POST /auth/refresh`)

1. **Entry Point:** Called from (a) `AuthProvider` boot (`AuthContext.jsx:111`), (b) proactive 14-minute timer (`AuthContext.jsx:33`), or (c) `apiClient.js:325` 401 response interceptor (separate lock — `F-06`).
2. **CSRF Origin Check (`auth.py:882`):** `_validate_origin(request)`.
3. **Cookie Read (`auth.py:884-889`):** Reads `datalens_refresh_token` cookie. If missing -> `401 "Refresh token missing."` (normal for unauthenticated first visit — `F-04`).
4. **Session Lookup & Rotation (`auth.py:891-950`):** Looks up `DBSession` by `SHA-256(raw_refresh)` with `FOR UPDATE`:
   - Not found -> calls `_clear_refresh_cookie(response)` + raises `401` (cookie deletion header **dropped** by `http_exception_handler` — `F-05`).
   - Already revoked -> `<= 15s` grace leeway returns `401` without mass revocation; `> 15s` revokes all user sessions + commits + returns `401` (cookie deletion header **dropped** — `F-05`).
   - Expired (`expires_at < now`, true for all 11 unrevoked Nov 6 sessions in `datalens_dev`) -> marks `revoked_at = now` + commits + returns `401` (cookie deletion header **dropped** — `F-05`).
5. **User Fetch (`auth.py:952-954`):** If a valid unexpired session *did* exist while `datalens_dev` is at `0003`, `select(User).where(User.id == session_record.user_id)` would ALSO crash with **HTTP 500** (`F-01`)!
6. **Token Rotation (`auth.py:964-984`):** Creates new `DBSession`, commits, emits new `HttpOnly` cookie, returns new JWT + `UserResponse`.

### E.4 Logout (`POST /auth/logout` and `POST /auth/logout-all`)

1. **Frontend (`AuthContext.jsx:58-80, 191-213`):** Immediately clears refresh timer, increments `sessionGeneration`, notifies invalidation listeners, posts `/auth/logout` (or `/auth/logout-all`), and clears in-memory `accessToken` and `user` in `finally`.
2. **Backend (`auth.py:987-1030`):**
   - `/auth/logout` validates origin, revokes matching `DBSession` by cookie hash, calls `_clear_refresh_cookie(response)`, and returns `200 OK` (cookie deletion **succeeds** here because `200` returns normally without raising `HTTPException`).
   - `/auth/logout-all` depends on `get_current_user` (`select(User)` -> currently crashes with **HTTP 500** on `datalens_dev` at rev `0003` due to `F-01`!).

### E.5 Session Restoration (`AuthProvider` Boot & `ProtectedRoute`)

1. `main.jsx:10-16` mounts `<React.StrictMode><AuthProvider><DataProvider><App /></DataProvider></AuthProvider></React.StrictMode>`.
2. `AuthProvider` (`AuthContext.jsx:83-130`) registers `apiClient` auth callbacks and calls `restoreSession()` -> `refreshAuthSession()`.
3. `refreshAuthSession()` (`apiClient.js:259-268`) deduplicates the React 18 StrictMode double-mount via `inFlightRefreshPromise`, sending **1** `POST /api/auth/refresh` (with `withCredentials: true`).
4. On `401`: caught silently at `AuthContext.jsx:117-121`; `loading` transitions `true -> false`; `isAuthenticated` remains `false`; `ProtectedRoute` (`ProtectedRoute.jsx:25-28`) redirects `/app` -> `/login`. **No infinite refresh loop exists** (because `/auth/refresh` is excluded from `apiClient.js:304`).

---

## Part F: Hypothesis Reconciliation

### F.1 Competing Hypothesis Analysis

| Failure | Hypotheses Evaluated | Verdict | Supporting / Disproving Evidence |
| :--- | :--- | :--- | :--- |
| **`ml_models` missing on `POST /auth/google` (500)** | **H1:** Migration `0004_ml_models` (and `0005_job_queue_schema`) never applied to `datalens_dev`.<br>**H2:** Backend connected to the wrong database.<br>**H3:** Table exists in another schema outside `search_path`.<br>**H4:** Migration history and ORM schema diverged or multiple Alembic heads exist. | **H1 CONFIRMED**<br>H2 REJECTED<br>H3 REJECTED<br>H4 REJECTED | `datalens_dev` `alembic_version='0003_reports_and_items'`; only 3 schemas exist (`public`, `pg_catalog`, `information_schema`); `ml_models` absent everywhere in `datalens_dev`; single linear head `0005_job_queue_schema`; `datalens_test` at `0005` has 0 table/column diffs vs ORM; `datalens_dev` holds user's real account, 16 datasets, and 2 reports. |
| **`dataset_storage_tombstones` missing in ML Reconciler** | **H1:** Common root cause with `ml_models` (`0004_ml_models` unapplied on `datalens_dev`).<br>**H2:** Independent missing migration or ORM table-name typo in `reconciler.py`. | **H1 CONFIRMED**<br>H2 REJECTED | `0004_ml_models.py` creates BOTH `dataset_storage_tombstones` and `ml_models` (plus trigger/function). Table name and all 12 columns match `DatasetStorageTombstone` ORM and `datalens_test` 100%. |
| **`POST /auth/signin` HTTP 401 (`Invalid email or password.`)** | **H1:** Submitted email not found in `datalens_dev.users` (`select(User)` returned 0 rows -> skipped `selectin` -> returned 401).<br>**H2:** Argon2id verification bug or email normalization mismatch.<br>**H3:** Submitted email matched an existing user whose `password_hash` failed verification. | **H1 CONFIRMED**<br>H2 REJECTED<br>H3 REJECTED (for rev `0003` state; **APPLIES post-migration** for Google-only user `d62976f3...`) | Empirical read-only proof: `select(User)` matching ANY row in `datalens_dev` raises `ProgrammingError` (500) before line 635 runs. All 4 DB emails are normalized lowercase; `te***r@datalens.ai` has valid 97-char `$argon2id$v=19` hash. Note: `mo***g@gmail.com` has `password_hash = NULL` (Google-only). |
| **`POST /auth/refresh` HTTP 401** | **H1:** No active session exists in `datalens_dev` (`0` active; last expired Nov 13) -> expected 401 on boot.<br>**H2:** Infinite refresh loop in `AuthContext` / `apiClient`.<br>**H3:** Cookie stripped on error responses (`F-05`) / `COOKIE_SECURE=true` over HTTP (`F-08`). | **H1 CONFIRMED** (primary cause of Dec 4 401)<br>H2 REJECTED<br>**H3 CONFIRMED** (real secondary defects) | `sessions` has 0 active / 24 revoked / 11 expired (latest expired `2026-11-13`). `/auth/refresh` excluded from 401 interceptor (no loop). `http_exception_handler` drops `_clear_refresh_cookie(response)` headers (`F-05`). |
| **GIS COOP `window.postMessage` Warning** | **H1:** Harmless Chromium/GIS popup console warning; did not cause 500.<br>**H2:** COOP header blocked Google Sign-In callback and caused backend 500. | **H1 CONFIRMED**<br>H2 REJECTED | 0 COOP headers configured in repo; Dec 4 request reached `auth.py:1073` *after* GIS delivered valid `id_token` and backend verified it. |
| **`ECONNREFUSED 127.0.0.1:8000`** | **H1:** Backend server was not running/listening on port 8000 when Vite proxied requests.<br>**H2:** Vite proxy target port mismatch. | **H1 CONFIRMED**<br>H2 REJECTED | `vite.config.ts` targets `http://127.0.0.1:8000`, matching canonical Uvicorn port `8000`; subsequent requests succeeded in reaching FastAPI. |

### F.2 Unresolved / Additional Evidence Needed (Post-Stage 0)

- **Raw email submitted in Dec 4 `POST /auth/signin`:** Not logged (intentional privacy/security design). Owner can confirm which account they attempted to sign into with email/password.
- **Live browser cookie jar & DevTools Network trace:** Deferred until authorized runtime/browser verification in Stage 3 / Stage 5 (strictly read-only in Stage 0; no servers started).
- **Live Google OAuth end-to-end callback after DB migration:** Cannot be verified until Stage 2 migrates `datalens_dev` and Stage 5 runs live browser testing with a clean Chrome profile.

---

## Part G: Dependency and Impact Analysis

### G.1 Files Potentially Affected in Future Approved Stages

| Stage | Target Files / Systems | Nature of Impact |
| :--- | :--- | :--- |
| **Stage 1** | `DATABASE_SCHEMA_REMEDIATION_PLAN.md` (new plan doc) | Read-only planning; zero code/DB changes. |
| **Stage 2** | `datalens_dev` PostgreSQL database ONLY (via existing `0004_ml_models.py` and `0005_job_queue_schema.py` — no migration script edits required) | Schema evolution (`0003` -> `0005`); preserves 100% of existing rows. |
| **Stage 3** | `backend/security.py`, `backend/routes/auth.py`, `frontend/src/utils/apiClient.js`, `frontend/src/components/Auth/Login.jsx`, `frontend/src/components/Auth/Signup.jsx`, `frontend/src/components/Auth/GoogleSignInButton.jsx`, optionally `frontend/vite.config.ts` (COOP header), optionally `.env` (only with explicit owner approval), plus unit/integration tests | Surgical fixes for `F-05`, `F-06`, `F-07`, optional `F-08`/`F-09`/`F-11`. |
| **Stage 4** | Optionally `backend/services/ml/reconciler.py:375` (`F-12` latent fallback), plus verification against `backend/tests/test_model_reconciler.py` | **Zero changes to Wave 1.1 Phase 1 protected queue files (`backend/services/queue/`).** |

### G.2 Architectural, Security, Concurrency & Regression Analysis

- **Alembic Protected-DB Guard Interaction (`backend/alembic/env.py`):**
  - `datalens_dev` is in `PROTECTED_DATABASES`. Running `alembic upgrade head` against `datalens_dev` requires:
    1. Explicit `DATABASE_URL` in the command environment (never relies on `.env`).
    2. `APP_ENV` NOT set to `production` in that command's environment (note: `alembic/env.py` does not load `.env`, so a clean shell without `APP_ENV=production` works, or explicitly `APP_ENV=development` for the invocation).
    3. Explicit dual opt-in: `-x allow_protected_db=1 -x confirm_db=datalens_dev`.
  - Do **not** weaken or bypass `backend/alembic/env.py` safety guards.
- **API Compatibility:** All proposed fixes preserve existing JSON error schemas (`error`, `detail`, `request_id`, `category`, `retryable`, `recovery_actions`), REST routes (`/auth/*`, `/api/auth/*`), and response shapes (`TokenResponse`, `UserResponse`, `MessageResponse`).
- **Security Boundaries Preserved:**
  - Argon2id parameters (`time_cost=2, memory_cost=65536, parallelism=1`) untouched.
  - Strict anti-takeover Google account linking (`409 Conflict` on unlinked matching email) untouched.
  - Refresh token rotation, 15s concurrency leeway, and >15s compromise revocation untouched — **and strengthened** by fixing `F-05` so revoked/expired cookies are actually cleared in the browser!
  - Multi-tenant composite FK isolation (`datasets(user_id, id)` -> `ml_models` & `processing_jobs`) becomes **enforced** in `datalens_dev` once `0004` + `0005` are applied.
- **Concurrency Implications:**
  - Unifying `apiClient.js` interceptor refresh through `refreshAuthSession()` eliminates dual-flight refresh races between proactive/boot refresh and 401-triggered refresh.
  - `ModelReconcilerWorker` PostgreSQL advisory locks (`LockNamespace.RECONCILER_CLAIM 5001`, `Level 2 2001`, `Level 4 3002`) remain intact.
- **Regression Risks:**
  - Any modification to `http_exception_handler` must preserve structured error fields verified by `backend/tests/test_error_recovery_contracts.py` and `backend/tests/test_auth.py`.
  - If `noload("*")` (`F-09`) is considered in Stage 3, every route depending on `get_current_user` must be audited first (e.g., `backend/routes/settings.py` accesses `current_user.accounts`! Verified as a critical regression constraint — do **not** apply `noload` blindly without auditing `settings.py` and `admin.py`!).

---

## Part H: Minimal Remediation Proposal (NOT EXECUTED — FOR OWNER REVIEW ONLY)

| Priority | Item | Exact Proposed Change | Files / Target | Migration Impact | Rollback Strategy | Required Verification Evidence |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| **1 (P0)** | **Database Schema Alignment (`F-01`, `F-02`)** | Take a full `pg_dump` backup of `datalens_dev`; verify DB identity (`current_database() = 'datalens_dev'`); run `alembic -x allow_protected_db=1 -x confirm_db=datalens_dev upgrade head` (upgrading `0003` -> `0004` -> `0005`). | `datalens_dev` only (no code edits). | Applies `0004_ml_models` + `0005_job_queue_schema` cleanly (all 9 pre-flight checks already = 0 violations; 0 existing rows dropped). | Both `0005` and `0004` implement full `downgrade()` functions, plus pre-migration `pg_dump` snapshot for full point-in-time restore. | `alembic_version = '0005_job_queue_schema'`; 14 tables + trigger/function + exact column/constraint/index parity; existing row counts preserved (4 users, 16 datasets, 14 jobs, 2 reports). |
| **2 (P1)** | **Preserve Cookie Deletion & Headers on `HTTPException` (`F-05`)** | Update `http_exception_handler` in `backend/security.py` to forward `exc.headers`; update `refresh_tokens()` error paths in `backend/routes/auth.py` so cookie deletion headers are attached to the raised `HTTPException` (or returned via `JSONResponse`) and actually reach the browser. | `backend/security.py`, `backend/routes/auth.py`, `backend/tests/test_auth.py` | None. | Revert surgical diff in `security.py` and `auth.py`. | Pytest verifying `Set-Cookie` deletion (`Max-Age=0`) on `/auth/refresh` 401s (invalid, expired, revoked) and `WWW-Authenticate: Bearer` on Bearer 401s; full `test_auth.py` + `test_error_recovery_contracts.py` green. |
| **3 (P1)** | **Harden `apiClient.js` 401 Interceptor & Single-Flight Refresh (`F-06`)** | Add `/auth/google`, `/auth/verify-email`, `/auth/resend-verification`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/logout-all` to `isAuthEndpoint`; delegate interceptor refresh to `refreshAuthSession()` to eliminate dual-refresh races. | `frontend/src/utils/apiClient.js`, `frontend/src/utils/authClient.test.js` | None. | Revert surgical diff in `apiClient.js`. | Node unit tests proving `/auth/google` 401 does not trigger `/auth/refresh` and preserves original error, and overlapping boot/interceptor refreshes emit exactly 1 request. |
| **4 (P2)** | **Eliminate Dual Stale Error Banners on Auth Forms (`F-07`)** | Coordinate error state between `Login.jsx` / `Signup.jsx` and `GoogleSignInButton.jsx` (clear sibling error on new attempt or render unified error banner). | `frontend/src/components/Auth/Login.jsx`, `Signup.jsx`, `GoogleSignInButton.jsx` | None. | Revert component edits. | Frontend unit/E2E verification: Email 401 followed by Google failure (and reverse) displays exactly one accurate banner. |
| **5 (P2)** | **Local Dev `.env` Alignment (`F-08`, Owner Decision Required)** | Confirm with owner whether local `.env` should set `APP_ENV=development` and `COOKIE_SECURE=false` (and optionally add `http://127.0.0.1:5173` to `CORS_ORIGINS`) for local HTTP development, keeping production values in deployment env vars. | `<repo_root>/.env` (ONLY if explicitly approved by owner). | None. | Restore prior `.env` values. | Verify cookie storage/transport on `http://localhost:5173` and CSRF origin behavior. |
| **6 (P3)** | **Optional Hardening (`F-11`, `F-12`, `F-09`)** | (a) `F-12`: Fix `db_settings.database_url` -> `db_settings.async_url` in `reconciler.py:375` during Stage 4.<br>(b) `F-11`: Optionally add `Cross-Origin-Opener-Policy: same-origin-allow-popups` in `frontend/vite.config.ts` `server.headers`/`preview.headers`.<br>(c) `F-09`: Keep deferred or scope explicitly only after auditing all `User` relationship callers (e.g., `settings.py`). | `backend/services/ml/reconciler.py`, `frontend/vite.config.ts` | None. | Revert surgical edits. | Reconciler unit test (`test_model_reconciler.py`) + clean-profile Chrome check. |

---

## Part I: Approval Gates

| Gate | Status | Scope Requiring Explicit Owner Approval |
| :--- | :--- | :--- |
| **Gate 0: Stage 0 Investigation** | **COMPLETE** | Authorized read-only forensic investigation and `AUTH_RUNTIME_ROOT_CAUSE_REPORT.md`. |
| **Gate 1: Root Cause & Stage 1 Plan Approval** | **WAITING FOR OWNER APPROVAL** | Review this forensic report (`F-01` through `F-13`) and approve proceeding to **Stage 1: Database and Migration Remediation Planning** (`DATABASE_SCHEMA_REMEDIATION_PLAN.md`), plus clarify owner preference on `F-08` (`.env` `APP_ENV`/`COOKIE_SECURE`) and `F-03` (local password vs Google-only for `mo***g@gmail.com`). |
| **Gate 2: Stage 2 Database Execution** | Not yet authorized | Separate explicit approval required after reviewing `DATABASE_SCHEMA_REMEDIATION_PLAN.md` to back up and upgrade `datalens_dev` (`0003` -> `0004` -> `0005`). |
| **Gate 3: Stage 3 Auth Stabilization** | Not yet authorized | Separate explicit approval for scoped edits in `backend/security.py`, `backend/routes/auth.py`, `frontend/src/utils/apiClient.js`, and Auth UI components. |
| **Gate 4: Stage 4 ML Reconciler Stabilization** | Not yet authorized | Separate explicit approval to verify reconciler runtime health (and optionally fix `F-12`). |
| **Gate 5: Stages 5 & 6 Regression & Independent Review** | Not yet authorized | Separate explicit approval for full STLC regression suite, clean-profile browser verification, and independent review verdict. |

---

## Part J: Limitations

Under Stage 0 strict read-only boundaries, the following could **not** be executed or directly observed and remain to be verified in later approved stages:

1. **No services were started or stopped:** Live Uvicorn startup, `GET /health` live response, and live `ModelReconcilerWorker` runtime cycles were not executed in Stage 0.
2. **No automated tests were executed:** `pytest`, `npm test`, `npm run lint`, `npm run build`, and Playwright E2E suites were intentionally not run in Stage 0.
3. **No live browser inspection was performed:** Live Chrome DevTools network headers, browser cookie jar contents, Google Identity Services popup interaction, and clean-profile console output were not captured in Stage 0.
4. **Dec 4 raw Email Sign-In payload is unknown:** Because the backend properly avoids logging submitted email addresses or passwords on failed logins, the exact email typed on December 4 could not be recovered from logs; however, read-only empirical testing proved it matched zero rows in `datalens_dev.users`.
5. **External Google OAuth Console Configuration:** Authorized JavaScript origins configured in Google Cloud Console for the configured OAuth Client ID cannot be inspected from the local repository and must be verified during Stage 5 live browser testing (note: the Dec 4 flow successfully produced a verified ID token, strongly indicating `http://localhost:5173` is already authorized in Google Cloud Console).

<img src="./docs/banner.svg" alt="DataLens Analytics Banner" width="100%" />

<p align="center">
  <strong>Quantitative Observatory &amp; Full-Stack Dataset Intelligence Platform</strong><br />
  Deterministic Pandas computation, citation-grounded Google Gemini RAG, Supabase PostgreSQL + pgvector + Storage persistence, interactive dashboards, report builder, and guided scikit-learn predictive modeling.
</p>

<p align="center">
  <a href="https://data-lens-analytics.vercel.app"><img src="https://img.shields.io/badge/Frontend-Vercel-d4f237?style=flat-square&logo=vercel&logoColor=111215" alt="Vercel Frontend" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11" /></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" /></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-18.2-61DAFB?style=flat-square&logo=react&logoColor=111215" alt="React 18" /></a>
  <a href="https://supabase.com/"><img src="https://img.shields.io/badge/Persistence-Supabase%20PG%20%2B%20pgvector-3ECF8E?style=flat-square&logo=supabase&logoColor=111215" alt="Supabase" /></a>
  <a href="https://ai.google.dev/"><img src="https://img.shields.io/badge/Gemini-3.5%20Flash%20Lite-4285F4?style=flat-square&logo=google&logoColor=white" alt="Google Gemini" /></a>
  <a href="https://scikit-learn.org/"><img src="https://img.shields.io/badge/ML-scikit--learn-F7931E?style=flat-square&logo=scikitlearn&logoColor=white" alt="scikit-learn" /></a>
</p>

---

## Application Surfaces & Endpoints

| Surface | URL / Base Path | Notes |
| :--- | :--- | :--- |
| **Frontend App (Vercel)** | [`https://data-lens-analytics.vercel.app`](https://data-lens-analytics.vercel.app) | React 18 + Vite SPA deployed on Vercel Free (root directory `frontend/`) |
| **Backend API (Render)** | `https://datalens-analytics-8p00.onrender.com` | FastAPI + Uvicorn service on Render Free (`render.yaml`), proxied via `/api/*` in [`frontend/vercel.json`](./frontend/vercel.json) |
| **Persistence (Supabase)** | Supabase Free PostgreSQL + `pgvector` + Storage | Shared Session Pooler (port `5432`, SSL enforced), `rag_chunks` `vector(768)`, private `datalens-datasets` bucket |
| **Local Dev Frontend** | `http://localhost:5173` | Vite dev server proxying `/api/*` to local FastAPI (`http://127.0.0.1:8000`) |
| **Local Dev OpenAPI Docs** | `http://127.0.0.1:8000/docs` | Enabled when `APP_ENV=development`; disabled automatically when `APP_ENV=production` |

> [!NOTE]
> Production deployment targets the zero-cost **Vercel Free + Render Free + Supabase Free + Gemini Free Tier** architecture documented in [`docs/deployment/DEPLOYMENT_ARCHITECTURE.md`](./docs/deployment/DEPLOYMENT_ARCHITECTURE.md). Render Free instances spin down after 15 minutes of inactivity (first cold request takes ~30–60s), while user data, datasets, and vector embeddings persist durably in Supabase.

---

## Why DataLens Analytics?

Teams exploring tabular datasets usually face an uncomfortable trade-off:
- **Traditional BI & Spreadsheets**: Mathematically deterministic, but slow to iterate when asking ad-hoc multi-dimensional questions.
- **Generic LLM Chat Wrappers**: Conversational, but prone to arithmetic hallucinations, silent truncation, and unverifiable row references.

**DataLens Analytics** eliminates that trade-off with a **Hybrid Query Router**:
1. **Deterministic Computation First**: Quantitative aggregations (`sum`, `mean`, `median`, `min`, `max`, variance, percentiles, correlation, grouped counts, percentages) are routed directly to an in-memory **Pandas `AnalyticsEngine`** with explicit calculation traces—zero LLM arithmetic drift.
2. **Citation-Grounded Semantic RAG**: Open-ended, comparative, and pattern questions retrieve top-k row slices embedded with Google Gemini (`gemini-embedding-001`, 768-dim) via **Supabase `pgvector`** in production (or **ChromaDB** in local development), strictly scoped to active user filters and grounded with verifiable **1-based row citations**.

---

## Architecture & Hybrid Query Router

```mermaid
flowchart TD
    subgraph Client["Frontend (Vercel Free — React 18 + Vite + Tailwind)"]
        AuthUI["Auth Portal & Settings"]
        HeroUI["Workspace Hero & Multi-Dataset Navigator"]
        DashUI["Exploratory Dashboard, Recharts & Hygiene Drawer"]
        ReportUI["Report Builder & A4 Print / Markdown Export"]
        CopilotUI["Docked / Floating AI Copilot"]
    end

    subgraph Edge["FastAPI Backend (Render Free — Uvicorn --workers 1)"]
        MW["RequestID, SecurityHeaders, CORS & slowapi Rate Limits"]
        AuthGuard["Argon2id + JWT Access + Rotating Refresh Cookie + RBAC"]
        DM["DatasetManager (Supabase Storage / Disk / Memory)"]
        JobQ["Async Profiler & Indexing Job Queue"]
        ML["Lazy-Loaded scikit-learn Predictive Engine & Reconciler"]
    end

    subgraph Persistence["Supabase Free Persistence"]
        PG[("Supabase PostgreSQL (Session Pooler :5432, SSL)")]
        PGV[("Supabase pgvector (rag_chunks, vector(768))")]
        SUPA[("Supabase Storage (private datalens-datasets bucket)")]
    end

    subgraph HybridRouter["Hybrid Query Router (/chat)"]
        Router{"QueryRouter & SemanticParser"}
        DetBranch["Deterministic Pandas AnalyticsEngine"]
        EmbedSvc["Gemini Embeddings (gemini-embedding-001)"]
        LLMSvc["Gemini Synthesis (gemini-3.5-flash-lite)"]
    end

    AuthUI & HeroUI & DashUI & ReportUI & CopilotUI -->|"/api/* Vercel Rewrite"| MW

    MW --> AuthGuard
    AuthGuard --> DM & PG & JobQ & ML & Router
    DM <--> SUPA

    DM -.->|"Serialized Row Chunking"| EmbedSvc
    EmbedSvc -.->|"768-dim float32 Vectors"| PGV

    Router -->|"Exact Math / Aggregations"| DetBranch
    DetBranch -->|"Verified Metrics + Trace"| LLMSvc
    DetBranch <--> DM

    Router -->|"Open-Ended / Semantic Queries"| PGV
    PGV -->|"Top-k Filtered Rows + 1-Based Citations"| LLMSvc
    LLMSvc -->|"Grounded Answer + Citations + Badge"| CopilotUI
```

---

## Capabilities Overview

- **Defensive Tabular Ingestion**: Uploads `.csv`, `.xlsx`, and `.xls` files (up to `MAX_UPLOAD_MB`, default `50 MB` locally / `10 MB` on Render Free) with binary magic-byte inspection, automatic encoding detection, defensive schema parsing, and 1-click curated sample datasets.
- **Exploratory Statistical Dashboard**: Automated completeness/health scoring, numeric summary distributions (`mean`, `std`, quartiles, `min`/`max`), categorical cardinality & frequency breakdowns, bivariate Pearson correlation matrices, and interactive Recharts visualizations.
- **Multi-Dimensional Filtering & Bounded Pagination**: Collapsible numeric range sliders and multi-select categorical filters with searchable category lookup (`/categories`), debounced selective draft reconciliation, removable active filter chips, and bounded server pagination (`MAX_FILTER_LIMIT`).
- **Hybrid AI Copilot**: Docked (`>= 1280px`) or floating/sheet copilot with deterministic math badges, expandable calculation traces, verifiable 1-based row citations, turn-aware history budgeting, and atomic state reset on dataset switch or logout.
- **Relational Persistence & 7 Alembic Migrations**: Async SQLAlchemy 2.1+ (`asyncpg` for PostgreSQL/Supabase with SSL hardening, `aiosqlite` for local/test SQLite) managed by 7 versioned Alembic migrations in `backend/alembic/versions/`:
  - `0001_initial_schema` — core dataset & metadata tables
  - `0002_user_isolation` — users, sessions, accounts, OTP challenges, ownership scoping
  - `0003_reports_and_items` — persisted reports & ordered artifact items
  - `0004_ml_models` — trained ML artifacts & storage tombstones
  - `0005_job_queue_schema` — background processing job tracking
  - `0006_pgvector_rag_chunks` — `rag_chunks` table with `vector(768)` embeddings for Supabase `pgvector`
  - `0007_supabase_data_api_lockdown` — revokes Supabase `anon`/`authenticated` PostgREST access & enables RLS lockdown
- **Enterprise Authentication & User Isolation**: Fail-closed startup validation (`validate_startup_config`), Argon2id password hashing, HS256 JWT access tokens (`15m` default TTL), rotating HTTP-only refresh cookies (`7d` default TTL), single-use HMAC-hashed OTP challenges, Google Sign-In (`google-auth`), and strict owner verification across datasets, storage objects, vectors, and reports. See [`docs/AUTHENTICATION.md`](./docs/AUTHENTICATION.md) and [`docs/USER_ISOLATION.md`](./docs/USER_ISOLATION.md).
- **Dataset Hygiene, Profiling & Safe Deletion Lifecycle**: Asynchronous column profiling (`/datasets/{id}/profile`), job status polling (`/jobs/{job_id}`), multi-dataset switching, and PostgreSQL-authoritative tombstone-guarded deletion.
- **Report Builder & High-Fidelity Export**: Pin dashboard charts, KPIs, insights, and copilot narratives into curated reports (`/reports`), reorder items, attach analyst annotations, export sanitized Markdown, or print/save A4 PDFs using dedicated `@media print` stylesheets. See [`docs/REPORTS_API.md`](./docs/REPORTS_API.md).
- **Platform Admin Console & User Settings**: Role-guarded `/admin` portal (user listing, active-status & role updates, platform metrics, audit logs) and `/settings` profile & password management.
- **Guided Predictive Modeling & What-If Inference (`scikit-learn`)**: Lazy-loaded `PredictiveEngine` (`backend/services/ml/predictive_engine.py`) with target readiness validation, Pearson leakage screening (`>= 0.98`), leakage-safe `ColumnTransformer` pipelines, cross-validated estimators (`Ridge`, `LogisticRegression`, `RandomForest`, `HistGradientBoosting`), permutation feature importance, background artifact reconciliation (`ModelReconcilerWorker`), and single-row What-If inference.

---

## Backend API Surface

Every primary endpoint is mounted both at root and under `/api/*` for local proxy and Vercel rewrite compatibility.

| Domain | Endpoints | Auth / Scope |
| :--- | :--- | :--- |
| **Health, Readiness & Jobs** | `GET /health`, `GET /ready`, `GET /jobs/{job_id}` | Public liveness/readiness probes; verified user for jobs |
| **Ingestion & Datasets** | `POST /upload`, `GET /datasets`, `GET /datasets/{id}`, `GET /datasets/{id}/profile`, `DELETE /datasets/{id}` | Owner-isolated |
| **Filtering & Stats** | `POST /filter`, `GET /stats/{dataset_id}`, `GET /categories` | Bounded pagination & filter sanitization |
| **Hybrid AI Chat** | `POST /chat` | Hybrid QueryRouter (Pandas math + pgvector/Chroma RAG) |
| **Authentication** | `POST /auth/signup`, `POST /auth/verify-email`, `POST /auth/resend-verification`, `POST /auth/signin`, `POST /auth/google`, `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/logout-all`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `GET /auth/me` | Argon2id + JWT + rotating refresh cookies + HMAC OTP |
| **Report Builder** | `POST/GET /reports`, `GET/PATCH/DELETE /reports/{id}`, `POST/GET /reports/{id}/items`, `PATCH /reports/{id}/items/reorder`, `PATCH/DELETE /reports/{id}/items/{item_id}` | Owner-isolated |
| **User Settings** | `GET/PATCH /settings/profile`, `POST /settings/change-password` | Verified user |
| **Admin Portal** | `GET /admin/users`, `PATCH /admin/users/{id}/status`, `PATCH /admin/users/{id}/role`, `GET /admin/metrics`, `GET /admin/audit-logs` | Admin RBAC |

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, Vite 5, Tailwind CSS 3.4, Recharts, React Markdown, React Router 6, Axios, Lucide React |
| **Backend** | Python 3.11, FastAPI, Uvicorn (`--workers 1`), Pydantic v2, httpx, slowapi, python-json-logger |
| **Data & ML** | pandas 2.x, NumPy, PyArrow, openpyxl, scikit-learn, joblib |
| **AI & Vector Store** | Google Gemini (`gemini-3.5-flash-lite`), Gemini Embeddings (`gemini-embedding-001`, 768-dim), Supabase `pgvector` (production) / ChromaDB (local dev) |
| **Database, Storage & Auth** | Supabase PostgreSQL / local PostgreSQL / SQLite via SQLAlchemy 2.1+ (`asyncpg` / `aiosqlite`), Alembic, Supabase Storage, Argon2 (`argon2-cffi`), PyJWT, Google Auth, `aiosmtplib` |

---

## Repository Structure

```text
DataLens-Analytics/
├── backend/
│   ├── app.py                        # FastAPI app, lifespan, startup guards, core routes
│   ├── config.py                     # Core runtime, storage, CORS, rate-limit, reconciler config
│   ├── api_helpers.py                # Parsing, descriptive stats, filtering, chat orchestration
│   ├── dataset_manager.py            # Memory/disk/Supabase dataset registry & tombstone guards
│   ├── security.py                   # Rate limits, magic-byte validation, security headers
│   ├── requirements.txt              # Canonical Python backend dependencies
│   ├── .env.example                  # Sanitized backend environment template
│   ├── alembic/versions/             # 7 Alembic migrations (0001 → 0007)
│   ├── core/auth/                    # AuthSettings, Argon2id, JWT, HMAC OTP crypto helpers
│   ├── db/                           # Async SQLAlchemy engine, SSL/pooler config, ORM models
│   ├── routes/                       # auth.py, reports.py, settings.py, admin.py
│   ├── services/
│   │   ├── ai/embeddings/            # Hosted Gemini embedding service (float32 768-dim)
│   │   ├── ai/rag/                   # QueryRouter, chunker, retriever, citation & prompt builders
│   │   ├── analytics/                # Deterministic Pandas AnalyticsEngine, profiler, semantic parser
│   │   ├── data/                     # Document loader, index manager, PgVectorStore, ChromaDB store
│   │   ├── ml/                       # Lazy scikit-learn PredictiveEngine, storage, reconciler
│   │   ├── storage/                  # SupabaseStorageEngine (private bucket + bounded LRU)
│   │   ├── queue/                    # Background processing job queue
│   │   └── auth/ & email/ & audit/   # Google token verifier, SMTP/fake email delivery, audit logs
│   └── tests/                        # Pytest suite (unit, integration, auth, Supabase, pgvector, ML)
├── frontend/
│   ├── src/                          # React components, contexts, hooks, utils & Node unit tests
│   ├── e2e/                          # Playwright browser E2E & smoke test specs + runner
│   ├── .env.example                  # Sanitized Vite proxy override template
│   ├── tailwind.config.cjs           # Graphite / Ivory / Acid Lime / Terracotta design tokens
│   ├── vite.config.ts                # Manual vendor chunking, CSP preview headers & /api proxy
│   └── vercel.json                   # Production CSP, security headers & Render /api/* rewrites
├── docs/
│   ├── README.md                     # Full documentation index
│   ├── banner.svg                    # Animated dark-mode SVG hero banner
│   ├── AUTHENTICATION.md             # Identity, JWT, refresh rotation & OTP specification
│   ├── USER_ISOLATION.md             # Per-user data isolation & authorization boundaries
│   ├── REPORTS_API.md                # Report Builder schema & API documentation
│   ├── deployment/                   # Active architecture, checklist, hygiene & historical reports
│   ├── database/ & security/         # Schema remediation & auth runtime root-cause reports
│   ├── product-research/             # Authoritative roadmap backlog & technical discovery
│   ├── reports/ & archive/           # Historical QA/verification reports & Mission 03 archive
├── .github/workflows/ci.yml          # 4-job CI: backend pytest, PG16 Alembic, frontend, Playwright E2E
├── .env.example                      # Sanitized root Docker Compose & Vite template
├── docker-compose.yml                # Local PostgreSQL 16 service (loopback-only)
└── render.yaml                       # Render Free Web Service deployment blueprint
```

---

## Local Development Setup

### Prerequisites
- **Python**: `3.11+`
- **Node.js**: `20+` (or `18+` with `npm`)
- **Google Gemini API Key** (optional for deterministic math; required for live Gemini LLM/embedding synthesis)
- **PostgreSQL 16+** (via `docker compose up -d postgres` or local install; SQLite via `sqlite+aiosqlite:///...` is also supported for tests)

### 1. Clone & Configure Environment Variables

```bash
git clone https://github.com/MohameedAlaa/DataLens-Analytics.git
cd DataLens-Analytics
```

Copy the sanitized templates (never commit real `.env` files or secrets):
- Root [`.env.example`](./.env.example) → `.env` (for local Docker Compose PostgreSQL and `VITE_*` variables)
- Backend [`backend/.env.example`](./backend/.env.example) → `backend/.env` (set `APP_ENV=development`, `DATABASE_URL`, `GOOGLE_API_KEY`, etc.)

### 2. Run Database Migrations & Backend API

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Optional when DATABASE_URL is configured:
alembic upgrade head

python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Verify the backend at `http://127.0.0.1:8000/health` (`GET /ready` checks PostgreSQL connectivity) and inspect interactive OpenAPI docs at `http://127.0.0.1:8000/docs`.

### 3. Run the Frontend Application

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

---

## Configuration Reference

Environment variables are resolved via [`backend/config.py`](./backend/config.py), [`backend/db/config.py`](./backend/db/config.py), and [`backend/core/auth/config.py`](./backend/core/auth/config.py) in strict precedence order: **process environment variables > root `.env` > `backend/.env` > code defaults**. See [`backend/.env.example`](./backend/.env.example) for the complete annotated variable list.

### Key Production & Runtime Variables

| Variable | Default / Production | Description |
| :--- | :--- | :--- |
| `APP_ENV` | *(required — fail-closed)* | Must be `development`, `test`, or `production`. Missing/invalid values abort startup. |
| `GOOGLE_API_KEY` | `""` | Backend-only Google Gemini API key. |
| `AI_MODEL` | `gemini-3.5-flash-lite` | Gemini model identifier for chat synthesis (`gemini-embedding-001` used for 768-dim embeddings). |
| `DATABASE_URL` | *(unset)* | PostgreSQL (`postgresql://` → `postgresql+asyncpg://`) or SQLite URL. Use Supabase Shared Session Pooler (port `5432`, `sslmode=require`) on Render Free. |
| `STORAGE_ENGINE` | `memory` / `supabase` (prod) | `memory`, `disk`, or `supabase` (private bucket `datalens-datasets`). |
| `VECTOR_STORE_BACKEND` | `chroma` / `pgvector` (prod) | `chroma` (local dev) or `pgvector` (Supabase PostgreSQL `rag_chunks`). |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | *(required for `supabase`)* | Backend-only Supabase project URL and `service_role` key. Never expose to frontend. |
| `MAX_UPLOAD_MB` | `50` / `10` (Render Free) | Maximum allowed dataset upload size in megabytes. |
| `JWT_SECRET_KEY` / `OTP_HMAC_SECRET` | *(required in prod)* | Independent cryptographically random secrets (`>= 32` chars; `JWT_SECRET_KEY != OTP_HMAC_SECRET`). |
| `FRONTEND_ORIGIN` / `CORS_ORIGINS` | `http://localhost:5173` | Explicit allowed origin(s); wildcard `*` is rejected in production or with credentials. |
| `VITE_API_BASE_URL` | `/api` | Frontend Axios base path (routed through Vite proxy locally and Vercel rewrite in production). |

---

## Quality Assurance & Test Suites

Automated quality gates are defined in [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) across four CI jobs (`backend-test`, `database-test`, `frontend-test`, `frontend-e2e`).

| Suite | Scope | Command |
| :--- | :--- | :--- |
| **Backend Unit & Integration (`pytest`)** | Auth startup guards, Supabase SSL/pooler, `SupabaseStorageEngine`, `PgVectorStore`, Alembic safety, Pandas `AnalyticsEngine`, hybrid RAG, tenant isolation, Report Builder, and `scikit-learn` ML | `cd backend && pytest tests -v` |
| **Database Migration Round-Trip** | 7 Alembic migrations (`0001`–`0007`) against PostgreSQL 16 (`upgrade head` → `downgrade base` → `upgrade head`) | `cd backend && alembic upgrade head` |
| **Frontend Unit Suite (`node --test`)** | Security headers/CSP alignment, WCAG contrast/focus tokens, filters, copilot history & traces, citations, report export, error boundaries | `cd frontend && npm test` |
| **Frontend Browser E2E (Playwright)** | End-to-end browser flows across workspace, charts, copilot, hygiene drawer, reports, and logout race protection | `cd frontend && npm run test:e2e` |
| **Lint & Production Bundle** | ESLint static audit + Vite production build (`vendor-react`, `vendor-charts`, `vendor-markdown`, `vendor-icons`) | `cd frontend && npm run lint && npm run build` |

---

## Production Deployment

```text
Frontend (Vercel Free)               Backend (Render Free)                Persistence (Supabase Free)
Static React 18 SPA       /api/*     FastAPI + Uvicorn (--workers 1)      PostgreSQL (Session Pooler :5432)
frontend/vercel.json     ─────────►  render.yaml (rootDir: backend)  ──►  pgvector (rag_chunks, vector(768))
                                                                          Storage (datalens-datasets bucket)
```

- **Frontend (Vercel Free)**: Configured in [`frontend/vercel.json`](./frontend/vercel.json) with strict CSP, HSTS, `X-Frame-Options: DENY`, SPA fallback routing, and `/api/(.*)` proxy rewrites to `https://datalens-analytics-8p00.onrender.com/$1`.
- **Backend (Render Free)**: Configured in [`render.yaml`](./render.yaml) on Python `3.11.11` with `STORAGE_ENGINE=supabase`, `VECTOR_STORE_BACKEND=pgvector`, health check `/health`, and start command `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`.
- **Documentation Index**: See [`docs/README.md`](./docs/README.md), [`docs/deployment/DEPLOYMENT_ARCHITECTURE.md`](./docs/deployment/DEPLOYMENT_ARCHITECTURE.md), and [`docs/deployment/PRODUCTION_DEPLOYMENT_CHECKLIST.md`](./docs/deployment/PRODUCTION_DEPLOYMENT_CHECKLIST.md).

---

## Author

- **Mohamed Alaa** — [GitHub](https://github.com/MohameedAlaa) · [Portfolio](https://mohamedrefaee.vercel.app/)
- **Repository**: [`github.com/MohameedAlaa/DataLens-Analytics`](https://github.com/MohameedAlaa/DataLens-Analytics)

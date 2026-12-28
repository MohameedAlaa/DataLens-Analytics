<img src="./docs/banner.svg" alt="DataLens Analytics Banner" width="100%" />

<p align="center">
  <strong>Quantitative Observatory &amp; Full-Stack Dataset Intelligence Platform</strong><br />
  Deterministic Pandas computation, citation-grounded Google Gemini 2.5 RAG, interactive dashboards, report builder, and guided scikit-learn predictive modeling.
</p>

<p align="center">
  <a href="https://data-lens-analytics.vercel.app"><img src="https://img.shields.io/badge/Live%20Demo-data--lens--analytics.vercel.app-d4f237?style=flat-square&logo=vercel&logoColor=111215" alt="Live Demo" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%20%7C%203.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" /></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" /></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-18.2-61DAFB?style=flat-square&logo=react&logoColor=111215" alt="React 18" /></a>
  <a href="https://threejs.org/"><img src="https://img.shields.io/badge/Three.js%20%2B%20GSAP-WebGL%20%26%20Motion-111215?style=flat-square&logo=threedotjs&logoColor=d4f237" alt="Three.js and GSAP" /></a>
  <a href="https://ai.google.dev/"><img src="https://img.shields.io/badge/Gemini-2.5%20Flash-4285F4?style=flat-square&logo=google&logoColor=white" alt="Google Gemini 2.5 Flash" /></a>
  <a href="https://www.trychroma.com/"><img src="https://img.shields.io/badge/Vector%20Store-ChromaDB-e06d53?style=flat-square" alt="ChromaDB" /></a>
  <a href="https://scikit-learn.org/"><img src="https://img.shields.io/badge/ML-scikit--learn-F7931E?style=flat-square&logo=scikitlearn&logoColor=white" alt="scikit-learn" /></a>
</p>

---

## Live Application & API Endpoints

| Surface | URL / Base Path | Notes |
| :--- | :--- | :--- |
| **Live Deployed App** | [`https://data-lens-analytics.vercel.app`](https://data-lens-analytics.vercel.app) | React 18 + Vite SPA deployed on Vercel Edge CDN |
| **Production Backend API** | `https://datalens-backend-jt3p.onrender.com` | FastAPI + Uvicorn service on Render; proxied via `/api/*` in [`frontend/vercel.json`](./frontend/vercel.json) |
| **Local Dev Frontend** | `http://localhost:5173` | Vite dev server proxying `/api/*` to local FastAPI (`http://127.0.0.1:8000`) |
| **Local Dev OpenAPI Docs** | `http://127.0.0.1:8000/docs` | Enabled when `APP_ENV=development`; disabled automatically when `APP_ENV=production` |

> [!NOTE]
> **Deployed Showcase vs. Engineering Branch (`fix/engineering-health-check`)**: The live Vercel + Render showcase runs the deployed core analytics & hybrid RAG experience (subject to Render Free-tier cold starts after 15 minutes of inactivity). The engineering branch extends the platform end-to-end with PostgreSQL/Alembic persistence, Argon2id + rotating JWT authentication, strict per-user dataset isolation, dataset profiling/hygiene jobs, a multi-item Report Builder with A4 print/Markdown export, a role-guarded Admin Console, and a `scikit-learn` predictive modeling & What-If inference engine.

---

## Why DataLens Analytics?

Teams exploring tabular datasets usually face an uncomfortable trade-off:
- **Traditional BI & Spreadsheets**: Mathematically deterministic, but slow to iterate when asking ad-hoc multi-dimensional questions.
- **Generic LLM Chat Wrappers**: Conversational, but prone to arithmetic hallucinations, silent truncation, and unverifiable row references.

**DataLens Analytics** eliminates that trade-off with a **Hybrid Query Router**:
1. **Deterministic Computation First**: Quantitative aggregations (`sum`, `mean`, `median`, `min`, `max`, variance, percentiles, correlation, grouped counts, percentages) are routed directly to an in-memory **Pandas `AnalyticsEngine`** with explicit calculation traces—zero LLM arithmetic drift.
2. **Citation-Grounded Semantic RAG**: Open-ended, comparative, and pattern questions retrieve top-k row slices embedded with Google Gemini (`gemini-embedding-001`) inside **ChromaDB**, strictly scoped to active user filters and grounded with verifiable **1-based row citations**.

---

## Architecture & Hybrid Query Router

```mermaid
flowchart TD
    subgraph Client["Frontend (React 18 + Vite + Tailwind + Three.js / GSAP)"]
        AuthUI["Auth Portal & Settings"]
        HeroUI["Workspace Hero & Multi-Dataset Navigator"]
        DashUI["Exploratory Dashboard, Recharts & Hygiene Drawer"]
        ReportUI["Report Builder & A4 Print / Markdown Export"]
        CopilotUI["Docked / Floating AI Copilot"]
    end

    subgraph Edge["FastAPI Edge & Security Layer"]
        MW["RequestID, SecurityHeaders, CORS & slowapi Rate Limits"]
        AuthGuard["JWT Access + Rotating Refresh Cookie + RBAC Guard"]
    end

    subgraph Core["Data, Persistence & Async Jobs"]
        DM["DatasetManager (Memory / Disk + Tombstone Guards)"]
        PG[("PostgreSQL / SQLite via SQLAlchemy + Alembic")]
        JobQ["Async Profiler & Indexing Job Queue"]
        ML["scikit-learn Predictive Engine & Model Reconciler"]
    end

    subgraph HybridRouter["Hybrid Query Router (/chat)"]
        Router{"QueryRouter & SemanticParser"}
        DetBranch["Deterministic Pandas AnalyticsEngine"]
        VecStore[("ChromaDB Vector Store")]
        EmbedSvc["Gemini Embeddings (gemini-embedding-001)"]
        LLMSvc["Gemini 2.5 Flash Synthesis"]
    end

    AuthUI --> MW
    HeroUI --> MW
    DashUI --> MW
    ReportUI --> MW
    CopilotUI --> MW

    MW --> AuthGuard
    AuthGuard --> DM
    AuthGuard --> PG
    AuthGuard --> JobQ
    AuthGuard --> ML
    AuthGuard --> Router

    DM -.->|"Background Row Chunking"| EmbedSvc
    EmbedSvc -.->|"768-dim Vectors"| VecStore

    Router -->|"Exact Math / Aggregations"| DetBranch
    DetBranch -->|"Verified Metrics + Trace"| LLMSvc
    DetBranch <--> DM

    Router -->|"Open-Ended / Semantic Queries"| VecStore
    VecStore -->|"Top-k Filtered Rows + 1-Based Citations"| LLMSvc
    LLMSvc -->|"Grounded Answer + Citations + Badge"| CopilotUI
```

---

## Capabilities Overview

### Deployed Core Analytics & Hybrid AI
- **Defensive Tabular Ingestion**: Uploads `.csv`, `.xlsx`, and `.xls` files (up to `MAX_UPLOAD_MB`, default `50 MB`) with binary magic-byte inspection, automatic encoding detection, defensive schema parsing, and 1-click curated sample datasets.
- **Exploratory Statistical Dashboard**: Automated completeness/health scoring, numeric summary distributions (`mean`, `std`, quartiles, `min`/`max`), categorical cardinality & frequency breakdowns, bivariate Pearson correlation matrices, and interactive Recharts visualizations.
- **Multi-Dimensional Filtering & Bounded Pagination**: Collapsible numeric range sliders and multi-select categorical filters with searchable category lookup (`/categories`), debounced selective draft reconciliation, removable active filter chips, and bounded server pagination (`MAX_FILTER_LIMIT`).
- **Hybrid AI Copilot**: Docked (`>= 1280px`) or floating/sheet copilot with deterministic math badges, expandable calculation traces, verifiable 1-based row citations, turn-aware history budgeting, and atomic state reset on dataset switch or logout.
- **Quantitative Observatory UI**: High-contrast Graphite (`#111215`), Warm Ivory (`#F5F4EF`), Acid Lime (`#D4F237`), and Muted Terracotta (`#E06D53`) design system with a GPU-friendly Three.js 3D vector-space prism lattice (`DataConstellationCanvas`) and GSAP entrance choreography on `AuthLayout` and `WorkspaceHero` (fully `prefers-reduced-motion` compliant with graceful non-WebGL fallbacks).

### Engineering-Branch Platform Capabilities
- **Relational Persistence & Alembic Migrations**: Async SQLAlchemy 2.0 (`asyncpg` for PostgreSQL, `aiosqlite` for local/test SQLite) managed by 5 versioned Alembic migrations in `backend/alembic/versions/`:
  - `0001_initial_schema` — core dataset & metadata tables
  - `0002_user_isolation` — users, sessions, accounts, OTP challenges, ownership scoping
  - `0003_reports_and_items` — persisted reports & ordered artifact items
  - `0004_ml_models` — trained ML artifacts & storage tombstones
  - `0005_job_queue_schema` — background processing job tracking
- **Enterprise Authentication & User Isolation**: Argon2id password hashing, HS256 JWT access tokens (`15m` default TTL), rotating HTTP-only refresh cookies (`7d` default TTL), single-use HMAC-hashed OTP challenges for email verification & password resets, optional Google Sign-In (`google-auth`), and strict owner verification across datasets and reports. See [`docs/AUTHENTICATION.md`](./docs/AUTHENTICATION.md) and [`docs/USER_ISOLATION.md`](./docs/USER_ISOLATION.md).
- **Dataset Hygiene, Profiling & Safe Deletion Lifecycle**: Asynchronous column profiling (`/datasets/{id}/profile`), job status polling (`/jobs/{job_id}`), multi-dataset switching, and PostgreSQL-authoritative tombstone-guarded deletion to eliminate orphaned disk/vector artifacts.
- **Report Builder & High-Fidelity Export**: Pin dashboard charts, KPIs, insights, and copilot narratives into curated reports (`/reports`), reorder items, attach analyst annotations, export sanitized Markdown, or print/save A4 PDFs using dedicated `@media print` stylesheets. See [`docs/REPORTS_API.md`](./docs/REPORTS_API.md).
- **Platform Admin Console & User Settings**: Role-guarded `/admin` portal (user listing, active-status & role updates, platform metrics, audit logs) and `/settings` profile & password management.
- **Guided Predictive Modeling & What-If Inference (`scikit-learn`)**: Built-in `PredictiveEngine` (`backend/services/ml/predictive_engine.py`) providing target readiness validation, Pearson leakage screening (`>= 0.98`), leakage-safe `ColumnTransformer` pipelines, cross-validated baseline estimators (`Ridge`, `LogisticRegression`, `RandomForest`, `HistGradientBoosting`), permutation feature importance, background artifact reconciliation (`ModelReconcilerWorker`), and sub-50ms single-row What-If inference.

---

## Backend API Surface

Every primary endpoint is mounted both at root and under `/api/*` for seamless local proxy and Vercel rewrite compatibility.

| Domain | Endpoints | Auth / Scope |
| :--- | :--- | :--- |
| **Health & Jobs** | `GET /health`, `GET /jobs/{job_id}` | Public health probe; verified user for jobs |
| **Ingestion & Datasets** | `POST /upload`, `GET /datasets`, `GET /datasets/{id}`, `GET /datasets/{id}/profile`, `DELETE /datasets/{id}` | Owner-isolated |
| **Filtering & Stats** | `POST /filter`, `GET /stats/{dataset_id}`, `GET /categories` | Bounded pagination & filter sanitization |
| **Hybrid AI Chat** | `POST /chat` | Hybrid QueryRouter (Pandas math + ChromaDB RAG) |
| **Authentication** | `POST /auth/signup`, `POST /auth/verify-email`, `POST /auth/resend-verification`, `POST /auth/signin`, `POST /auth/google`, `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/logout-all`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `GET /auth/me` | Argon2id + JWT + rotating refresh cookies + HMAC OTP |
| **Report Builder** | `POST/GET /reports`, `GET/PATCH/DELETE /reports/{id}`, `POST/GET /reports/{id}/items`, `PATCH /reports/{id}/items/reorder`, `PATCH/DELETE /reports/{id}/items/{item_id}` | Owner-isolated |
| **User Settings** | `GET/PATCH /settings/profile`, `POST /settings/change-password` | Verified user |
| **Admin Portal** | `GET /admin/users`, `PATCH /admin/users/{id}/status`, `PATCH /admin/users/{id}/role`, `GET /admin/metrics`, `GET /admin/audit-logs` | Admin RBAC |

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, Vite 5, Tailwind CSS 3.4, Three.js, GSAP, Framer Motion, Recharts, Radix UI, Zustand, React Router 6, Axios, Lucide React |
| **Backend** | Python 3.11 / 3.13, FastAPI, Uvicorn (`--workers 1`), Pydantic v2, httpx, slowapi, python-json-logger |
| **Data & ML** | pandas 2.x, NumPy, PyArrow, openpyxl, scikit-learn, joblib |
| **AI & Vector Store** | Google Gemini 2.5 Flash (`gemini-2.5-flash`), Gemini Embeddings (`gemini-embedding-001`), ChromaDB |
| **Database & Auth** | PostgreSQL / SQLite via SQLAlchemy 2.0 (`asyncpg` / `aiosqlite`), Alembic, Argon2 (`argon2-cffi`), PyJWT, Google Auth, `aiosmtplib` |

---

## Repository Structure

```text
DataLens-Analytics/
├── backend/
│   ├── app.py                        # FastAPI app, lifespan, core dataset/filter/chat routes
│   ├── config.py                     # Core runtime, storage, CORS, rate-limit, reconciler config
│   ├── api_helpers.py                # Parsing, descriptive stats, filtering, chat orchestration
│   ├── dataset_manager.py            # Memory/disk dataset registry & tombstone-safe updates
│   ├── security.py                   # Rate limits, magic-byte validation, security headers
│   ├── alembic/versions/             # 5 Alembic migrations (0001 → 0005)
│   ├── core/auth/                    # AuthSettings, Argon2id, JWT, HMAC OTP crypto helpers
│   ├── db/                           # Async SQLAlchemy engine, sessions, ORM models
│   ├── routes/                       # auth.py, reports.py, settings.py, admin.py
│   ├── services/
│   │   ├── ai/embeddings/            # Hosted Gemini embedding service
│   │   ├── ai/rag/                   # QueryRouter, chunker, retriever, citation & prompt builders
│   │   ├── analytics/                # Deterministic Pandas AnalyticsEngine, profiler, semantic parser
│   │   ├── ml/                       # scikit-learn PredictiveEngine, model registry/storage, reconciler
│   │   ├── data/                     # Document loader, index manager, ChromaDB vector store
│   │   ├── queue/                    # Background processing job queue
│   │   ├── auth/ & email/ & audit/   # Google token verifier, SMTP/fake email delivery, audit logs
│   └── tests/                        # 54 pytest modules (812 test functions)
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── Admin/                # Role-guarded Platform Admin Dashboard
│   │   │   ├── Auth/                 # AuthLayout (Three.js + GSAP), Login, Signup, OTP, Google Sign-In
│   │   │   ├── Brand/                # DataLensLogo & DataConstellationCanvas (Three.js lattice)
│   │   │   ├── Chatbot/              # Docked/Floating AI Copilot, citations, calculation trace drawer
│   │   │   ├── Dashboard/            # Metrics, Recharts visualizations, paginated data table
│   │   │   ├── Filters/              # Multi-field accordions, range sliders, active filter chips
│   │   │   ├── Insights/             # Automated statistical cards & health scores
│   │   │   ├── Navigation/           # Top Navbar, Sidebar, Multi-Dataset Navigator, Hygiene Drawer
│   │   │   ├── Reports/              # Report Builder, Pin-to-Report modal, A4 print & Markdown export
│   │   │   ├── Settings/             # Account profile & password management
│   │   │   ├── Upload/               # WorkspaceHero (Three.js + GSAP) & 1-click sample loader
│   │   │   └── Workspace/            # DataLensWorkspace root orchestrator
│   │   ├── context/                  # AuthContext, DataContext, ReportContext, WorkspaceViewContext
│   │   ├── hooks/ & utils/           # useDataset, useChat, useFilters, apiClient, token/export utils
│   │   └── **/*.test.js              # 41 Node unit-test modules
│   ├── e2e/                          # 15 Playwright browser E2E & smoke test specs + runner
│   ├── tailwind.config.cjs           # Graphite / Ivory / Acid Lime / Terracotta design tokens
│   ├── vite.config.ts                # Manual vendor chunking (incl. vendor-three, vendor-gsap) & proxy
│   └── vercel.json                   # Production CSP, security headers, and /api rewrites
├── docs/
│   ├── banner.svg                    # Bespoke animated dark-mode SVG hero banner
│   ├── AUTHENTICATION.md             # Identity, JWT, refresh rotation & OTP specification
│   ├── USER_ISOLATION.md             # Per-user data isolation & authorization boundaries
│   └── REPORTS_API.md                # Report Builder schema & API documentation
├── .github/workflows/ci.yml          # 4-job CI: backend pytest, PG16 Alembic, frontend, Playwright E2E
└── render.yaml                       # Render Web Service deployment blueprint
```

---

## Local Development Setup

### Prerequisites
- **Python**: `3.11+` (tested through `3.13.5`)
- **Node.js**: `20+` (or `18+` with `npm`)
- **Google Gemini API Key** (optional for deterministic math; required for live Gemini LLM/embedding synthesis)
- **PostgreSQL 16+** (optional for local dev; SQLite via `sqlite+aiosqlite:///...` is supported for local testing)

### 1. Clone the Repository

```bash
git clone https://github.com/MohameedAlaa/DataLens-Analytics.git
cd DataLens-Analytics
```

### 2. Configure Environment Variables

Create a local `backend/.env` file (never commit `.env` files or secrets to version control) with the variables you need from the [Configuration Reference](#configuration-reference) below—at minimum `GOOGLE_API_KEY`, `APP_ENV=development`, and (for full auth/persistence workflows) `DATABASE_URL`, `JWT_SECRET_KEY`, and `OTP_HMAC_SECRET`.

### 3. Run Database Migrations & Backend API

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Optional when DATABASE_URL is configured:
alembic upgrade head

python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Verify the backend at `http://127.0.0.1:8000/health` and inspect interactive OpenAPI docs at `http://127.0.0.1:8000/docs`.

### 4. Run the Frontend Application

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite automatically proxies `/api/*` requests to `http://127.0.0.1:8000`.

---

## Configuration Reference

Environment variables are resolved via [`backend/config.py`](./backend/config.py), [`backend/db/config.py`](./backend/db/config.py), and [`backend/core/auth/config.py`](./backend/core/auth/config.py) in precedence order: system environment variables → local `.env` → safe non-secret defaults. **Never place secret keys in frontend bundles or commit `.env` files.**

### Core Backend & AI Settings

| Variable | Default | Description |
| :--- | :--- | :--- |
| `GOOGLE_API_KEY` | `""` | Server-side Google Gemini API key. If unset, deterministic analytics work while LLM queries return graceful fallbacks. |
| `AI_MODEL` | `gemini-2.5-flash` | Gemini model identifier for chat synthesis. |
| `APP_ENV` | `development` | `development`, `test`, or `production` (disables `/docs` and rejects wildcard `*` CORS in production). |
| `STORAGE_ENGINE` | `memory` | `memory` (volatile) or `disk` (persisted to `DATASET_STORAGE_DIR`). |
| `DATASET_STORAGE_DIR` | `./dataset_storage` | Disk persistence directory for uploaded datasets. |
| `CHROMA_PERSIST_DIR` | `./chroma_db` | Persistence directory for embedded ChromaDB vector indices. |
| `MODEL_STORAGE_DIR` | `./model_storage` | Persistence directory for trained `scikit-learn` artifacts. |
| `MAX_UPLOAD_MB` | `50` | Maximum allowed dataset upload size in megabytes. |
| `UPLOAD_PREVIEW_LIMIT` | `100` | Number of preview rows returned immediately upon upload. |
| `MAX_FILTER_LIMIT` | `50000` | Upper bound on paginated filter response size. |
| `CORS_ORIGINS` | `http://localhost:3000,...` | Comma-separated list of allowed frontend origins. |
| `CORS_ALLOW_CREDENTIALS` | `true` (unless `*`) | Enables credentialed cross-origin refresh cookie delivery. |
| `RATE_LIMIT_UPLOAD` / `CHAT` / `FILTER` / `DEFAULT` | `10/m`, `30/m`, `120/m`, `60/m` | `slowapi` token-bucket rate limits per client IP. |
| `TRUSTED_PROXIES` | `""` | Comma-separated reverse proxy IPs trusted for `X-Forwarded-For`. |
| `LOG_FORMAT` / `LOG_LEVEL` | `json` / `INFO` | Structured JSON or plain-text logging verbosity. |

### Database, Authentication & Frontend Settings

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | *(unset)* | PostgreSQL (`postgresql://` → `postgresql+asyncpg://`) or SQLite (`sqlite:///`) URL. |
| `JWT_SECRET_KEY` | *(dev-only fallback)* | Secret signing key for HS256 access tokens (**must be overridden in production**). |
| `OTP_HMAC_SECRET` | *(dev-only fallback)* | HMAC key for single-use verification/reset OTP hashes (**must be overridden in production**). |
| `ACCESS_TOKEN_TTL_SECONDS` / `REFRESH_TOKEN_TTL_SECONDS` | `900` / `604800` | Access token (15m) and rotating refresh cookie (7d) lifetimes. |
| `GOOGLE_CLIENT_ID` | `""` | Enables Google OAuth Sign-In verification when configured. |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Frontend origin used in auth links & cookie alignment. |
| `VITE_API_BASE_URL` | `/api` | Frontend Axios base path (leave default for Vite proxy / Vercel rewrites). |
| `VITE_BACKEND_TARGET` | `http://127.0.0.1:8000` | Upstream FastAPI URL used by Vite dev & preview proxies. |

---

## Quality Assurance & Test Suites

Automated quality gates are defined in [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) across four CI jobs (`backend-test`, `database-test`, `frontend-test`, `frontend-e2e`).

| Suite | Scope & Verified Structure | Command |
| :--- | :--- | :--- |
| **Backend Unit & Integration (`pytest`)** | **54 test modules (812 test functions)** covering upload/magic-byte security, Pandas `AnalyticsEngine`, hybrid RAG & citation isolation, auth/RBAC/OTP, Alembic schema safety, tombstone deletion recovery, Report Builder, and `scikit-learn` predictive modeling | `cd backend && pytest tests -v` |
| **Database Migration Round-Trip** | **5 Alembic migrations** verified against PostgreSQL 16 (`upgrade head` → `downgrade base` → `upgrade head`) + `tests/test_database.py` | `cd backend && alembic upgrade head` |
| **Frontend Unit Suite (`node --test`)** | **41 test modules — 441 / 441 tests passing across 112 suites** (verified live) covering WCAG AAA/AA contrast & focus tokens, CSP security headers, filter draft reconciliation, copilot history/token budgeting, citations, report export sanitization, and error boundaries | `cd frontend && npm test` |
| **Frontend Browser E2E (Playwright)** | **15 Playwright test/smoke specs** (`frontend/e2e/*.test.js`) verifying workspace flows, chart drilldowns, docked/floating copilot, calculation traces, dataset hygiene, report builder/export, and logout race protection | `cd frontend && npm run test:e2e` |
| **Lint & Production Bundle** | ESLint static audit + Vite code-split production build (`vendor-react`, `vendor-charts`, `vendor-three`, `vendor-gsap`, `vendor-markdown`, `vendor-icons`, `vendor-animation`) | `cd frontend && npm run lint && npm run build` |

---

## Production Deployment

```text
Frontend (Vercel Edge CDN)          Backend (Render Web Service)
Static React 18 SPA         HTTPS   FastAPI + Uvicorn (--workers 1)
/api/* rewrite rules       ──────►  Pandas Engine + ChromaDB + SQLAlchemy
```

- **Frontend (Vercel)**: Configured in [`frontend/vercel.json`](./frontend/vercel.json) with strict Content Security Policy, HSTS, `X-Frame-Options: DENY`, SPA fallback routing, and `/api/(.*)` proxy rewrites to the Render backend.
- **Backend (Render)**: Configured in [`render.yaml`](./render.yaml) on Python `3.13.5` with health check `/health` and start command `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`.

> [!IMPORTANT]
> **Single-Worker Requirement (`--workers 1`)**: Embedded ChromaDB and in-process dataset registries require a single Uvicorn worker unless backed by external shared vector storage and Redis coordination.

> [!WARNING]
> **Render Free-Tier Caveats**: Instances sleep after 15 minutes of inactivity (causing ~30–50s cold starts on the first request) and use ephemeral local disk storage that resets on redeploy/restart. Attach managed PostgreSQL and persistent disk storage for durable production deployments.

---

## Author

- **Mohamed Alaa** — [GitHub](https://github.com/MohameedAlaa) · [Portfolio](https://mohamedrefaee.vercel.app/)
- **Repository**: [`github.com/MohameedAlaa/DataLens-Analytics`](https://github.com/MohameedAlaa/DataLens-Analytics)

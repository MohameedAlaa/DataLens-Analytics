# DATALENS 2.0: DEEP AUDIT, ARCHITECTURE ASSESSMENT, AND PRODUCT READINESS REPORT

**Document ID:** AUDIT-DATALENS-2.0-2026-10-22  
**Target Repository:** `DataLens-Analytics`  
**Git Branch Baseline:** `fix/engineering-health-check` (Commit: `27caa476`)  
**Assessment Date:** October 22, 2026  
**Auditor Roles:** Senior Software Architect, Lead Security Auditor, AI/RAG Engineer, Backend Architect, QA Lead  
**Status:** COMPLETE — AUDIT AND PLANNING BASELINE ONLY (NO PRODUCTION CODE MUTATED)

---

## 1. Executive Summary

DataLens Analytics is an AI-powered tabular data intelligence platform designed to parse uploaded datasets (CSV, Excel), calculate statistical metrics and correlation matrices, provide interactive visualizations, and execute natural-language queries against dataset contents using Google Gemini and a hybrid RAG (Retrieval-Augmented Generation) pipeline.

This deep audit evaluated the entire codebase to assess its readiness for evolution into **DataLens 2.0**—a multi-user, production-ready enterprise intelligence platform.

### Key Audit Findings:
1. **Strong Analytical & RAG Foundation:**
   - The deterministic analytics engine ([`backend/services/analytics/analytics_engine.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/analytics/analytics_engine.py)) accurately intercepts common aggregate and distribution queries (mean, median, sum, min, max, count, standard deviation, variance, percentages, correlation, grouped extremes) and executes them directly in pandas rather than relying on LLM arithmetic hallucinations.
   - The tabular token-aware chunker ([`backend/services/ai/rag/chunker.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/chunker.py)) strictly enforces row boundary integrity and token limits (300–600 tokens).
   - Ingestion and vector storage in ChromaDB ([`backend/services/data/vector_store.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/data/vector_store.py)) operate with dimension validation and fail-closed protections.
   - Comprehensive test suites are present: **169 backend pytest tests pass** (1 optional test skipped due to absent external files), and **40 frontend tests pass** with zero failures.

2. **Critical Architectural & Security Blockers for DataLens 2.0:**
   - **Zero Authentication or Identity Management:** The application has **no user accounts, no login/signup endpoints, no password hashing, no session management, no OAuth/OIDC integration, and no protected routes**. All API endpoints are publicly accessible without authentication.
   - **Zero User or Tenant Data Isolation:** All datasets are stored anonymously in process-level memory or disk files keyed only by a generated UUID. If an actor possesses or guesses another user's `dataset_id`, they can view, filter, calculate stats, and execute AI queries against that dataset. ChromaDB shares a single global collection (`datalens_rag_v2`) with no `user_id` scoping.
   - **Absence of a Persistent Relational Database:** PostgreSQL is currently **completely unintegrated**. There is no relational database, no ORM (no SQLAlchemy), and no database migration tool (no Alembic). Storage is divided between ephemeral in-memory dicts, local Parquet files, and embedded SQLite ChromaDB files.
   - **Ephemeral Deployment Vulnerability:** The active production deployment target is Render Free Tier (`plan: free` in [`render.yaml`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/render.yaml)) with `--workers 1`. On Render's free tier, the local filesystem is ephemeral and spins down upon inactivity, discarding stored Parquet files and ChromaDB indices across cold starts.
   - **Frontend Routing Void:** The React frontend lacks a client-side router (`react-router-dom` is not installed). The application is structured as a single-page scroll-spy interface. Introducing multi-page authentication, email verification, password reset, and an admin dashboard requires integrating client-side routing.
   - **Confirmed Schema Mismatch Bug (Citation Rendering):** The frontend copilot component ([`frontend/src/components/Chatbot/Chatbot.jsx#L397-L399`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/components/Chatbot/Chatbot.jsx#L397-L399)) expects citation objects with fields `row_index` and `snippet`, whereas the backend citation builder ([`backend/services/ai/rag/citation_builder.py#L24-L32`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/citation_builder.py#L24-L32)) emits `row_start`, `row_end`, and `text`. As a consequence, citations render `cIdx + 1` and raw stringified JSON in the user interface.

3. **Core Evolution Strategy:**
   Evolution into DataLens 2.0 must proceed through an **incremental, dependency-aware roadmap**:
   - Establish PostgreSQL, SQLAlchemy, and Alembic as the persistent application data store.
   - Introduce client-side routing and implement robust authentication (Email/Password + OTP verification + Password Reset + Google OAuth).
   - Enforce dataset and conversation ownership at the database and vector query levels.
   - Build role-based access control and an administrative dashboard before expanding into autonomous profiling, data intelligence, and safe machine learning.

---

## 2. Verified Technology Stack

All technologies and versions listed below were inspected and verified directly from repository manifests and runtime environments.

| Tier / Subsystem | Technology | Verified Version / Constraint | Source File | Status / Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Backend Framework** | FastAPI | `>=0.100.0, <1.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Verified active runtime |
| **ASGI Server** | Uvicorn (standard) | `>=0.20.0, <1.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Executed with `--workers 1` |
| **Python Runtime** | CPython | `3.11.9` (System) / `3.13.5` (Render) | Environment & [`render.yaml`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/render.yaml) | Fully operational |
| **Data Processing** | Pandas | `>=2.0.0, <3.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | In-memory DataFrames |
| **Array Computing** | NumPy | `>=1.24.0, <3.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Vector & matrix operations |
| **Columnar Storage** | PyArrow | `>=14.0.0, <20.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Parquet serialization |
| **Spreadsheet Parser** | OpenPyXL | `>=3.1.0, <4.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Excel `.xlsx` reading |
| **HTTP Client** | HTTPX | `>=0.24.0, <1.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Async Gemini REST calls |
| **Rate Limiter** | SlowAPI | `>=0.1.9, <1.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Token-bucket IP limiting |
| **Structured Logging** | python-json-logger | `>=2.0.0, <4.0.0` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | JSON log formatter |
| **Vector Database** | ChromaDB | `>=0.4.22` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | Embedded SQLite + HNSW |
| **Tokenizer** | TikToken | `>=0.5.2` | [`backend/requirements.txt`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/requirements.txt) | `cl100k_base` encoding |
| **Relational ORM** | SQLAlchemy | **Missing** | N/A | **0 instances in repo** |
| **DB Migrations** | Alembic | **Missing** | N/A | **0 instances in repo** |
| **PostgreSQL Driver** | asyncpg / psycopg2 | **Missing** | N/A | **0 instances in repo** |
| **Auth / Cryptography** | passlib / bcrypt / PyJWT | **Missing** | N/A | **0 instances in repo** |
| **Frontend Framework** | React | `18.2.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Functional components + Hooks |
| **Build Tool** | Vite | `5.3.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | ESM build tool |
| **CSS System** | Tailwind CSS | `3.4.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Tailwind + Custom Tokens |
| **Chart Visualization**| Recharts | `2.12.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | SVG charts & heatmaps |
| **UI Primitives** | Radix UI | `@radix-ui/react-* ^1.0.x`| [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Dialog, Tabs, ScrollArea |
| **Animation** | Framer Motion | `11.0.8` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Micro-interactions |
| **Icons** | Lucide React | `1.16.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | System icons |
| **Client HTTP** | Axios | `1.7.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | API communication |
| **Client Routing** | react-router-dom | **Missing** | N/A | **0 instances in repo** |
| **Frontend Test** | Node Test Runner | Node 20+ (`node --test`)| [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Native test runner |
| **E2E Browser Test** | Playwright | `^1.64.0` | [`frontend/package.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json) | Headless browser testing |
| **Hosting (Backend)** | Render Web Service | Python 3.13.5 (Free) | [`render.yaml`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/render.yaml) | Single instance |
| **Hosting (Frontend)**| Vercel SPA | Edge Rewrites to Render | [`frontend/vercel.json`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/vercel.json)| Edge-proxied SPA |

---

## 3. Current Architecture

```mermaid
flowchart TD
    subgraph Client ["Client Layer (Browser)"]
        SPA["Vite / React 18 SPA (Vercel)"]
        Context["DataContext (In-Memory React State)"]
        UI_Dash["Dashboard (Recharts Visualizations)"]
        UI_Insights["AIInsightsSection (Client-Side Profiling)"]
        UI_Chat["Chatbot (Floating Copilot)"]
        UI_Hero["WorkspaceHero (Upload Drag-and-Drop)"]
    end

    subgraph Edge ["Edge Proxy & Routing"]
        VercelEdge["Vercel Edge Rewrites (/api/* -> Render)"]
    end

    subgraph Backend ["FastAPI Backend (Render Web Service)"]
        App["app.py (FastAPI Application)"]
        SecHeaders["SecurityHeadersMiddleware"]
        ReqID["RequestIDMiddleware"]
        Limiter["SlowAPI Rate Limiter"]
        
        subgraph Endpoints ["API Router"]
            EP_Upload["POST /upload"]
            EP_Filter["POST /filter"]
            EP_Stats["GET /stats/{id}"]
            EP_Cats["GET /categories"]
            EP_Chat["POST /chat"]
            EP_Health["GET /health"]
        end

        subgraph CoreServices ["Core Services"]
            DM["DatasetManager (Singleton)"]
            Engine_Mem["InMemoryStorageEngine"]
            Engine_Disk["DiskStorageEngine (Parquet + Meta)"]
            Analytics["AnalyticsEngine (Deterministic Math)"]
            Router["QueryRouter (Regex Rule-Based)"]
            Ingest["IngestionPipeline (BackgroundTasks)"]
            Chunker["TokenRowChunker (Tiktoken cl100k)"]
            Retriever["Retriever (Top-K Scoped)"]
            CitBuilder["CitationBuilder"]
        end
    end

    subgraph External ["External & Storage Services"]
        GeminiLLM["Google Gemini API (gemini-2.5-flash)"]
        GeminiEmbed["Google Gemini Embedding API (gemini-embedding-001)"]
        ChromaLocal["ChromaDB Local SQLite (./chroma_db)"]
        DiskStorage["Local Parquet Files (./dataset_storage)"]
    end

    SPA --> VercelEdge
    VercelEdge --> App
    App --> SecHeaders --> ReqID --> Limiter --> Endpoints

    EP_Upload --> DM
    EP_Upload -.->|Background Task| Ingest
    Ingest --> Chunker
    Ingest --> GeminiEmbed
    Ingest --> ChromaLocal
    DM --> Engine_Disk
    DM --> Engine_Mem
    Engine_Disk --> DiskStorage

    EP_Filter --> DM
    EP_Stats --> DM
    EP_Cats --> DM
    
    EP_Chat --> Router
    Router -->|Analytics query| Analytics
    Router -->|Semantic query| Retriever
    Retriever --> ChromaLocal
    Retriever --> CitBuilder
    EP_Chat --> GeminiLLM
```

### Architectural Realities & Service Boundaries:
1. **Single-Process Constraint:** ChromaDB uses embedded SQLite. To prevent concurrent write lock corruption (`sqlite3.OperationalError: database is locked`), the backend must execute as a single Uvicorn worker (`--workers 1`). Multi-worker deployments or horizontal autoscaling will cause ChromaDB and in-memory cache race conditions.
2. **Synchronous File Loading vs Async Background Ingestion:** When a file is uploaded, parsing preview rows and generating initial metadata occurs synchronously in the request lifecycle. Heavy chunking, Gemini embedding API calls, and ChromaDB indexing are dispatched via FastAPI's `BackgroundTasks.add_task`.
3. **Decoupled Analytics Engine:** The `AnalyticsEngine` uses regex pattern matching against column names and mathematical keywords. When a query matches an analytical pattern (e.g., "what is the average sales in USA?"), it executes deterministic pandas aggregation and passes the exact numerical result to Gemini, preventing arithmetic hallucinations.
4. **Edge Proxying:** Frontend requests in production navigate to `/api/*` on Vercel, which proxies them via HTTP rewrites to `https://datalens-backend-jt3p.onrender.com/*`.

---

## 4. Existing Feature Inventory

| Capability / Feature | Implementation State | Verification Method | Evidence / File Path | Observations / Gaps |
| :--- | :--- | :--- | :--- | :--- |
| **CSV Upload & Parsing** | Implemented & Verified | Pytest + E2E Browser | [`backend/api_helpers.py#L352-L460`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/api_helpers.py#L352-L460) | Magic-byte checks, encoding detection (UTF-8, Latin-1, CP1252), duplicate column detection. |
| **Excel (`.xlsx`/`.xls`) Parsing** | Implemented & Verified | Pytest + E2E Browser | [`backend/api_helpers.py#L461-L490`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/api_helpers.py#L461-L490) | Validated with OpenPyXL; handles mixed data types and NaT/NaN dates. |
| **Magic-Byte MIME Validation** | Implemented & Verified | Pytest Security Suite | [`backend/security.py#L55-L105`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/security.py#L55-L105) | Blocks PE executables, ELF binaries, PDFs, images masquerading as CSV/Excel. |
| **Dataset Statistics & Correlation**| Implemented & Verified | Pytest Suite | [`backend/api_helpers.py#L174-L220`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/api_helpers.py#L174-L220) | Calculates mean, std, min, quartiles, max, and correlation matrix. Handles boolean columns cleanly. |
| **Distinct Category Search** | Implemented & Verified | Pytest + Node Tests | [`backend/app.py#L375-L418`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/app.py#L375-L418) | On-demand substring query for categorical column values. |
| **Bounded Filter Pagination** | Implemented & Verified | Pytest Pagination Suite| [`backend/app.py#L273-L327`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/app.py#L273-L327) | Supports `limit` (max 50,000) and `offset` in query or body. |
| **Deterministic Analytics Engine** | Implemented & Verified | Pytest Analytics Suite | [`backend/services/analytics/analytics_engine.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/analytics/analytics_engine.py) | Calculates mean, median, sum, min, max, count, std, var, percentage, correlation, grouped extremes. |
| **Tabular Token-Aware Chunker** | Implemented & Verified | Pytest RAG Suite | [`backend/services/ai/rag/chunker.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/chunker.py) | Preserves CSV headers and row boundaries; bounds chunk size to 300–600 tokens. |
| **Gemini Hosted Embeddings** | Implemented & Verified | Pytest Transport Suite | [`backend/services/ai/embeddings/embedding_service.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/embeddings/embedding_service.py) | Uses `gemini-embedding-001` (768-dim); deterministic fallback for offline test mode. |
| **ChromaDB Vector Store** | Implemented & Verified | Pytest Vector Suite | [`backend/services/data/vector_store.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/data/vector_store.py) | Fail-closed dimension protection, dataset deletion cleanup, SQLite persistence. |
| **RAG Retrieval & Query Routing** | Implemented & Verified | Pytest Suite | [`backend/services/ai/rag/retriever.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/retriever.py) | Routes to semantic retrieval or analytics engine based on query intent. |
| **Citations Extraction** | Implemented & Verified | Pytest Suite | [`backend/services/ai/rag/citation_builder.py`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/citation_builder.py) | Extracts `row_start`, `row_end`, and document text for retrieved chunks. |
| **Frontend Visual Dashboard** | Implemented & Verified | Node Test + Browser E2E | [`frontend/src/components/Dashboard/Dashboard.jsx`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/components/Dashboard/Dashboard.jsx) | Bar, pie, scatter, boxplot, radar, and correlation heatmap charts via Recharts. |
| **Frontend Citation Display** | **Partially Implemented (Bug)**| Code Inspection | [`frontend/src/components/Chatbot/Chatbot.jsx#L397`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/components/Chatbot/Chatbot.jsx#L397) | UI expects `c.row_index` and `c.snippet`; backend returns `row_start`, `row_end`, `text`. Renders fallback raw JSON. |
| **Rate Limiting & Proxy Defense** | Implemented & Verified | Pytest Security Suite | [`backend/security.py#L213-L267`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/security.py#L213-L267) | SlowAPI integration; rejects spoofed `X-Forwarded-For` unless from `trusted_proxies`. |
| **Security Headers & CSP** | Implemented & Verified | Node Tests + Pytest | [`backend/security.py#L193-L208`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/security.py#L193-L208) & `vercel.json` | HSTS, X-Content-Type-Options, frame-ancestors 'none', restrictive CSP. |
| **User Sign-Up / Sign-In** | **Missing** | Code Inspection | Entire Repository | No authentication endpoints or UI pages exist. |
| **Email Verification OTP** | **Missing** | Code Inspection | Entire Repository | No OTP generation, hashing, or email dispatch mechanism exists. |
| **Password Reset Flow** | **Missing** | Code Inspection | Entire Repository | No password reset routes or verification endpoints exist. |
| **Google Sign-In (OAuth/OIDC)** | **Missing** | Code Inspection | Entire Repository | No Google token validation or identity mapping exists. |
| **PostgreSQL Persistence** | **Missing** | Code Inspection | Entire Repository | No PostgreSQL connection, models, or migrations exist. |
| **Multi-Tenant User Isolation** | **Missing** | Code Inspection | Entire Repository | Datasets and vectors are shared globally; zero user-level authorization. |
| **Role-Based Access Control** | **Missing** | Code Inspection | Entire Repository | No roles (`admin`, `user`) or permission gates exist. |
| **Administrative Dashboard** | **Missing** | Code Inspection | Entire Repository | No admin routes, user management views, or audit logging exist. |
| **Conversation Memory Persistence**| **Missing** | Code Inspection | Entire Repository | Chat history is stored only in React component state; lost on refresh. |
| **Automated Machine Learning** | **Missing** | Code Inspection | Entire Repository | No model training, cross-validation, or evaluation pipelines exist. |
| **Exportable Analysis Reports** | **Missing** | Code Inspection | Entire Repository | No PDF, HTML, or CSV export capabilities exist. |

---

## 5. Findings and Evidence

### [FIND-01] Critical: Complete Absence of Authentication & Access Control
- **Severity:** Critical
- **Evidence:**
  - [`backend/app.py#L141-L567`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/app.py#L141-L567): All endpoints (`/upload`, `/filter`, `/stats/{dataset_id}`, `/categories`, `/chat`) are declared without any authentication dependencies or security schemes.
  - [`frontend/src/App.jsx#L105-L164`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/App.jsx#L105-L164): Application renders directly into the workspace canvas without checking user authentication state.
- **Actual Impact:** Any anonymous internet user can upload arbitrary datasets, query stored data, and consume Gemini AI API credits without identification or rate-limit tracking per account.
- **Recommended Action:** Implement JWT-based access tokens with secure HTTP-only refresh cookies, protected FastAPI dependencies (`get_current_user`), and frontend protected route wrappers.
- **Dependencies:** Relational database foundation (PostgreSQL) and password hashing library.

---

### [FIND-02] Critical: Zero Data Isolation Across Datasets & Vector Stores
- **Severity:** Critical
- **Evidence:**
  - [`backend/dataset_manager.py#L394-L400`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/dataset_manager.py#L394-L400): `get_dataset(dataset_id)` retrieves DataFrames solely by UUID without verifying requester identity.
  - [`backend/services/data/vector_store.py#L162-L166`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/data/vector_store.py#L162-L166): Vector queries in ChromaDB filter strictly on `where={"dataset_id": dataset_id}`.
  - [`backend/dataset_manager.py#L434-L436`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/dataset_manager.py#L434-L436): `list_datasets()` returns all dataset IDs stored in the instance without tenant partitioning.
- **Actual Impact:** If User A obtains the UUID of User B's dataset (via brute-force, access logs, or leaked URLs), User A can read, filter, calculate statistics, and retrieve vector embeddings and raw document text from User B's proprietary data.
- **Recommended Action:** Associate every dataset with an authenticated `user_id` in PostgreSQL. Enforce `WHERE dataset_id = :id AND user_id = :user_id` on all backend queries. Inject `user_id` into ChromaDB chunk metadata and filter by both `dataset_id` and `user_id`.
- **Dependencies:** User model in PostgreSQL and authenticated session context.

---

### [FIND-03] High: Ephemeral Storage Model on Render Free Tier
- **Severity:** High
- **Evidence:**
  - [`render.yaml#L11-L23`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/render.yaml#L11-L23): Specifies `plan: free` with `STORAGE_ENGINE: disk`, writing to `./dataset_storage` and `./chroma_db`.
  - Render documentation confirms that free-tier instances have ephemeral local disks and spin down after 15 minutes of inactivity.
- **Actual Impact:** Whenever Render restarts the container or wakes from sleep, all uploaded datasets in `./dataset_storage` and all ChromaDB vector indices in `./chroma_db` are erased.
- **Recommended Action:**
  - Transition metadata, user state, and dataset catalogs to managed PostgreSQL (e.g., Render Managed Postgres, Supabase, Neon, or AWS RDS).
  - Transition raw dataset file storage to cloud object storage (AWS S3, Cloudflare R2, or Google Cloud Storage) with signed URLs.
  - For vector storage, mount a persistent disk or evaluate pgvector within PostgreSQL to consolidate operational storage.
- **Dependencies:** Cloud storage configuration and PostgreSQL provisioning.

---

### [FIND-04] High: Single-Worker Uvicorn Bottleneck (Embedded SQLite Concurrency)
- **Severity:** High
- **Evidence:**
  - [`render.yaml#L10`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/render.yaml#L10): Command runs `uvicorn app:app --workers 1`.
  - [`backend/services/data/vector_store.py#L77`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/data/vector_store.py#L77): Initialized as `chromadb.PersistentClient(path=persist_directory)`, which uses a local `chroma.sqlite3` file.
  - [`backend/tests/test_serverless_lifecycle.py#L65-L85`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/tests/test_serverless_lifecycle.py#L65-L85): Tests demonstrate that independent workers do not share in-memory state and lock SQLite databases concurrently.
- **Actual Impact:** The platform cannot scale horizontally across multiple Uvicorn workers or container instances. CPU-heavy operations (e.g., parsing large Excel spreadsheets or computing correlation matrices) block the single event loop, increasing request latency for all concurrent users.
- **Recommended Action:** Decouple stateful components: use Redis/PostgreSQL for shared metadata and background job queueing (Celery or ARQ), and migrate vector storage to a client/server vector store (ChromaDB in client-server mode, Qdrant, or PostgreSQL `pgvector`).
- **Dependencies:** PostgreSQL infrastructure and asynchronous worker setup.

---

### [FIND-05] Medium: Citation UI-Backend Contract Schema Mismatch
- **Severity:** Medium
- **Evidence:**
  - Backend CitationBuilder output ([`backend/services/ai/rag/citation_builder.py#L24-L32`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/backend/services/ai/rag/citation_builder.py#L24-L32)):
    ```python
    citation = {
        "chunk_id": metadata.get("chunk_id") or chunk.get("id"),
        "dataset_id": metadata.get("dataset_id"),
        "text": chunk.get("document", ""),
        "row_start": metadata.get("row_start"),
        "row_end": metadata.get("row_end"),
        "filename": metadata.get("filename"),
        "source": metadata.get("sheet_name") or metadata.get("source") or "dataset",
    }
    ```
  - Frontend Chatbot consumption ([`frontend/src/components/Chatbot/Chatbot.jsx#L397-L399`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/components/Chatbot/Chatbot.jsx#L397-L399)):
    ```jsx
    <span className="font-semibold text-brand-300">
      Row {c.row_index ?? cIdx + 1}:
    </span>{' '}
    <span className="text-content-secondary">{c.snippet || JSON.stringify(c)}</span>
    ```
- **Actual Impact:** In the Copilot drawer, citations display sequential index numbers (`Row 1:`, `Row 2:`) rather than actual dataset row boundaries, and render raw unformatted JSON strings (`{"chunk_id": "...", "text": "..."}`) because `snippet` does not exist on the citation object.
- **Recommended Action:** Harmonize the schema. Update `Chatbot.jsx` to render `Rows ${c.row_start + 1}–${c.row_end + 1}` and `c.text`, while updating `CitationBuilder` to provide a concise `snippet` field.
- **Dependencies:** None. This is a direct fix in Phase 0.

---

### [FIND-06] Medium: Frontend Architecture Lacks Client-Side Routing
- **Severity:** Medium
- **Evidence:**
  - [`frontend/package.json#L14-L35`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/package.json#L14-L35): Dependencies do not include `react-router-dom` or any alternative routing library.
  - [`frontend/src/App.jsx#L47-L83`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/App.jsx#L47-L83): Page switching relies entirely on a custom scroll-spy mechanism tracking DOM element IDs (`overview`, `ai-insights`, `analytics`, `visualizations`, `dataset`).
- **Actual Impact:** The application cannot support dedicated URLs for `/login`, `/signup`, `/verify-email`, `/reset-password`, `/admin`, or `/datasets/:id`. Browser back/forward navigation and deep-linking do not function.
- **Recommended Action:** Install `react-router-dom` (v6.x) and implement a declarative routing structure with protected route guards (`<ProtectedRoute>`, `<AdminRoute>`), while retaining the workspace layout for authenticated users.
- **Dependencies:** None.

---

### [FIND-07] Medium: Client-Side Data Health Profiling Approximation
- **Severity:** Medium
- **Evidence:**
  - [`frontend/src/components/Insights/AIInsightsSection.jsx#L15-L105`](file:///c:/Users/moham/OneDrive/Desktop/AI%20projects/DataLens-Analytics/frontend/src/components/Insights/AIInsightsSection.jsx#L15-L105): Data health score, skewness approximations, IQR fences, and outlier counts are computed inside the React component using summarized describe metrics from `/stats`.
  - The backend provides no data quality score, validation rules, or formal profiling report endpoint.
- **Actual Impact:** Complex datasets with non-normal distributions or multi-modal clusters receive skewed health scores. Because profiling logic resides in React, it cannot be reused for automated exports, background reports, or API integrations.
- **Recommended Action:** Create a dedicated backend profiling service in FastAPI (`services/analytics/profiler.py`) that deterministically computes missingness, uniqueness, skewness, kurtosis, and outlier counts, and serves a structured profile payload via `GET /datasets/{id}/profile`.
- **Dependencies:** Backend service scaffolding.

---

## 6. Authentication and Authorization Gap Analysis

| Capability / Requirement | Current Codebase Status | Target DataLens 2.0 Specification | Recommended Technical Implementation |
| :--- | :--- | :--- | :--- |
| **Sign-Up Flow** | Completely Missing | User registration via email, password, and full name. | `POST /auth/signup`. Passwords hashed using `argon2id` (or `bcrypt`). Emits verification challenge. Account created with status `UNVERIFIED`. |
| **Sign-In Flow** | Completely Missing | Email and password authentication with credential validation. | `POST /auth/signin`. Validates credentials, checks account status (`ACTIVE`), verifies lockout state. Issues short-lived JWT access token (15m) + secure HTTP-only refresh token (7d). |
| **Email Verification OTP** | Completely Missing | Cryptographically secure 6-digit numeric code sent via email. | `POST /auth/verify-otp`. OTP generated via `secrets.randbelow(900000) + 100000`. Stored as SHA-256 hash in DB with 10-minute expiry, max 3 attempts, 60s resend cooldown. |
| **Forgot Password Flow** | Completely Missing | Request password reset challenge via email. | `POST /auth/forgot-password`. Emits uniform message ("If an account exists, a reset code was sent") to eliminate account enumeration. Rate limited to 3 requests/hour per IP/email. |
| **Password Reset OTP** | Completely Missing | Validate reset OTP and set new password. | `POST /auth/reset-password`. Validates hashed OTP; ensures minimum password complexity (Zxcvbn / 10+ chars); updates password hash; revokes all existing refresh tokens. |
| **Google Sign-In** | Completely Missing | Backend-verified Google Identity OAuth 2.0 / OpenID Connect. | `POST /auth/google`. Frontend passes Google credential token. Backend verifies token using Google API client (`id_token.verify_oauth2_token`). Links by verified `sub` ID. Safe conflict handling. |
| **Session Management** | Completely Missing | Refresh token rotation and explicit session revocation. | Refresh tokens stored as hashed records in `user_sessions` table with family tracking. Upon logout (`POST /auth/logout`), token is invalidated. Reuse detection revokes token family. |
| **Account Statuses** | Completely Missing | Lifecycle states: `UNVERIFIED`, `ACTIVE`, `SUSPENDED`, `DELETED`. | Stored in PostgreSQL `users.status`. Checked by `get_current_active_user` dependency. Suspended accounts are immediately rejected with HTTP 403 Forbidden. |
| **Protected Routes (Frontend)**| Completely Missing | Route-level guards redirecting unauthenticated users to `/login`. | React Router layout routes with `<AuthGuard>` inspecting `useAuth()` state. Preserves return redirect URL. |
| **Protected Endpoints (API)** | Completely Missing | FastAPI dependency injection enforcing valid JWTs. | `Depends(get_current_user)` applied to all data, analytics, chat, and admin endpoints. Validates signature, expiry, and issuer. |
| **Role-Based Access Control** | Completely Missing | Roles: `admin`, `user`, `analyst`, `viewer`. | Stored in `users.role` enum. Enforced via `Depends(require_role(["admin"]))` on administrative endpoints. |
| **Admin Dashboard** | Completely Missing | System overview, user management, audit logs, health metrics. | Protected admin routes `/admin` and endpoints `/admin/users`, `/admin/stats`, `/admin/audit-logs`. Accessible only to `admin` role. |

---

## 7. PostgreSQL and Persistence Gap Analysis

The existing application relies on three disparate, non-durable storage solutions:
1. **`InMemoryStorageEngine`**: Python dictionaries in memory; wiped whenever the process exits.
2. **`DiskStorageEngine`**: Local Parquet and JSON files in `./dataset_storage`; wiped on Render free-tier container restarts.
3. **`ChromaVectorStore`**: Local SQLite and HNSW files in `./chroma_db`; subject to single-worker SQLite locking and container rebuild erasure.

### Required PostgreSQL Data Architecture

To support DataLens 2.0, PostgreSQL must serve as the authoritative system of record for all structured metadata, user identities, authentication challenges, and access controls.

```mermaid
erDiagram
    USERS ||--o{ ACCOUNTS : has
    USERS ||--o{ SESSIONS : maintains
    USERS ||--o{ OTP_CHALLENGES : requests
    USERS ||--o{ DATASETS : owns
    USERS ||--o{ AUDIT_LOGS : triggers
    DATASETS ||--o{ CONVERSATIONS : contextualizes
    DATASETS ||--o{ PROCESSING_JOBS : undergoes
    CONVERSATIONS ||--o{ MESSAGES : contains

    USERS {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        string role
        string status
        boolean email_verified
        timestamp created_at
        timestamp updated_at
    }

    ACCOUNTS {
        uuid id PK
        uuid user_id FK
        string provider
        string provider_account_id
        timestamp created_at
    }

    SESSIONS {
        uuid id PK
        uuid user_id FK
        string refresh_token_hash UK
        string user_agent
        string ip_address
        boolean is_revoked
        timestamp expires_at
        timestamp created_at
    }

    OTP_CHALLENGES {
        uuid id PK
        uuid user_id FK
        string purpose
        string code_hash
        integer attempts_remaining
        timestamp expires_at
        timestamp created_at
    }

    DATASETS {
        uuid id PK
        uuid user_id FK
        string filename
        string storage_uri
        integer row_count
        integer column_count
        jsonb schema_metadata
        string indexing_status
        timestamp created_at
        timestamp updated_at
    }

    CONVERSATIONS {
        uuid id PK
        uuid user_id FK
        uuid dataset_id FK
        string title
        timestamp created_at
        timestamp updated_at
    }

    MESSAGES {
        uuid id PK
        uuid conversation_id FK
        string role
        text content
        jsonb citations
        jsonb analytics
        timestamp created_at
    }

    PROCESSING_JOBS {
        uuid id PK
        uuid dataset_id FK
        string job_type
        string status
        text error_message
        timestamp started_at
        timestamp completed_at
    }

    AUDIT_LOGS {
        uuid id PK
        uuid actor_id FK
        string action
        string target_type
        uuid target_id
        jsonb payload_diff
        string ip_address
        timestamp created_at
    }
```

### Migration & Persistence Strategy:
1. **ORM & Migrations Selection:** Adopt **SQLAlchemy 2.0 (AsyncIO)** and **Alembic**. This provides clean type-safe models, connection pooling (`AsyncEngine` with `pool_size=10, max_overflow=20`), transaction management, and declarative schema migrations.
2. **PostgreSQL Driver:** Use **`asyncpg`** for asynchronous, non-blocking database queries compatible with FastAPI's event loop.
3. **Partitioning & Isolation:** Every query targeting `datasets`, `conversations`, or `messages` must explicitly filter on `user_id = current_user.id`.
4. **Vector Storage Strategy:** In Phase 1–3, maintain ChromaDB for vector retrieval but inject `user_id` into vector metadata. In Phase 8, evaluate migrating vector storage directly into PostgreSQL using the **`pgvector`** extension to achieve atomic ACID transactions and unified backups across structured and vector data.

---

## 8. User Isolation and RAG Security Assessment

Tenant and user isolation is a critical security vulnerability in the current architecture.

### Current Vulnerability Trace:
```mermaid
sequenceDiagram
    participant Attacker as Unauthenticated Attacker
    participant API as FastAPI /app.py
    participant DM as DatasetManager
    participant Chroma as ChromaVectorStore

    Note over Attacker,API: Attacker discovers UUID: 4abe5071-9873-4cfb-8e2e-cb9081747e18
    Attacker->>API: POST /filter { dataset_id: "4abe5071-...", filters: {} }
    API->>DM: get_dataset("4abe5071-...")
    DM-->>API: Returns Victim's DataFrame
    API-->>Attacker: 200 OK (Victim's Full Data Exposed)

    Attacker->>API: POST /chat { dataset_id: "4abe5071-...", question: "What are employee salaries?" }
    API->>Chroma: search(query, dataset_id="4abe5071-...")
    Chroma-->>API: Returns Victim's Text Chunks
    API-->>Attacker: 200 OK (Victim's Proprietary Answers & Citations)
```

### Target Isolation Architecture:
1. **Database-Level Ownership Enforcement:**
   - Every dataset row has `user_id UUID REFERENCES users(id) ON DELETE CASCADE`.
   - Access verification dependency:
     ```python
     async def get_user_dataset(
         dataset_id: UUID,
         current_user: User = Depends(get_current_active_user),
         db: AsyncSession = Depends(get_db_session)
     ) -> Dataset:
         dataset = await db.scalar(
             select(Dataset).where(Dataset.id == dataset_id, Dataset.user_id == current_user.id)
         )
         if not dataset:
             raise HTTPException(status_code=404, detail="Dataset not found.")
         return dataset
     ```
2. **Vector Database Multi-Tenant Scoping:**
   - Vector chunk metadata must always include both `user_id` and `dataset_id`.
   - ChromaDB search query must mandate:
     ```python
     where={"$and": [{"dataset_id": str(dataset_id)}, {"user_id": str(current_user.id)}]}
     ```
   - When a dataset is deleted by a user, the deletion query must purge vectors matching both identifiers to prevent accidental deletion of another tenant's records.
3. **Background Job Scoping:**
   - Background ingestion tasks must pass the authenticated `user_id` down to the pipeline coordinator. If the dataset's ownership changes or is revoked before completion, the background job must abort immediately.
4. **Conversation & Chat Isolation:**
   - Chat history must be stored in PostgreSQL linked to `conversation_id`, which in turn links to `user_id`. One user can never query or view another user's conversation threads.

---

## 9. DataLens 2.0 Target Architecture

The target architecture transitions DataLens into a secure, scalable, multi-tenant intelligence platform while preserving its high-performance deterministic analytics core.

```mermaid
flowchart TD
    subgraph Client ["Frontend: React 18 SPA + React Router (Vercel)"]
        Router["React Router v6"]
        AuthViews["Auth Pages (Login, Signup, OTP Verify, Reset)"]
        WorkspaceView["Workspace Canvas (Upload, Dashboard, Copilot)"]
        AdminView["Admin Dashboard (User Management, Audit Logs)"]
        AuthCtx["AuthContext (JWT State & Refresh Interceptors)"]
        DataCtx["DataContext (User Scoped Dataset State)"]
    end

    subgraph API_Gateway ["API Layer: FastAPI (Render / Containerized Web Service)"]
        AppFastAPI["FastAPI Application"]
        MW_Sec["SecurityHeadersMiddleware"]
        MW_Trace["RequestIDMiddleware"]
        MW_Rate["SlowAPI Rate Limiter (IP + User ID)"]
        
        subgraph Auth_Module ["Authentication & Authorization"]
            Dep_Auth["Depends(get_current_user)"]
            Dep_Admin["Depends(require_role('admin'))"]
            Auth_Router["/auth (signup, signin, verify-otp, reset-password, google)"]
            Admin_Router["/admin (users, metrics, audit-logs)"]
        end

        subgraph Data_Module ["Analytics & Intelligence Routers"]
            Dataset_Router["/datasets (upload, list, get, delete)"]
            Analytics_Router["/analytics (stats, categories, profile)"]
            Chat_Router["/chat (conversations, messages, streaming)"]
        end
    end

    subgraph Service_Layer ["Application & Domain Services"]
        AuthService["AuthService (Argon2id, JWT, OTP Generator)"]
        GoogleAuth["GoogleOAuthService (OIDC Token Verification)"]
        DatasetService["DatasetService (Validation, Parquet I/O)"]
        AnalyticsEngine["AnalyticsEngine (Deterministic Pandas Math)"]
        ProfilerService["ProfilerService (Data Quality, Outliers, Skew)"]
        RAGService["RAGService (TokenRowChunker, Retriever)"]
        EmailService["EmailService (Transactional SMTP / Resend)"]
    end

    subgraph Persistence ["Persistence & External Services"]
        PG[(Managed PostgreSQL 16)]
        Alembic["Alembic Migrations"]
        S3Bucket[("Object Storage: S3 / R2 (Parquet Datasets)")]
        ChromaStore[("Vector Store: ChromaDB / PGVector")]
        GeminiLLM["Google Gemini 2.5 Flash API"]
        GeminiEmbed["Google Gemini Embedding API"]
    end

    Router --> AuthViews
    Router --> WorkspaceView
    Router --> AdminView
    WorkspaceView --> AuthCtx --> API_Gateway
    WorkspaceView --> DataCtx --> API_Gateway

    API_Gateway --> MW_Sec --> MW_Trace --> MW_Rate
    MW_Rate --> Auth_Router --> AuthService --> PG
    Auth_Router --> GoogleAuth
    Auth_Router --> EmailService
    
    MW_Rate --> Dataset_Router --> Dep_Auth --> DatasetService
    DatasetService --> PG
    DatasetService --> S3Bucket
    DatasetService -.->|Ingestion Task| RAGService
    
    MW_Rate --> Analytics_Router --> Dep_Auth --> AnalyticsEngine
    Analytics_Router --> ProfilerService
    
    MW_Rate --> Chat_Router --> Dep_Auth --> RAGService
    RAGService --> ChromaStore
    RAGService --> GeminiEmbed
    RAGService --> GeminiLLM
    Chat_Router --> PG
    
    Admin_Router --> Dep_Admin --> PG
```

---

## 10. Prioritized Product Roadmap

To guarantee stability and avoid breaking working features, the roadmap is organized into dependency-ordered phases.

```
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 0: Baseline Fixes & Contract Alignment                           │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 1: Database Foundation & Persistence (PostgreSQL + Alembic)      │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 2: Client Routing & Authentication (Email/Pass + OTP + Google)   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 3: Tenant Isolation & Ownership (Datasets + Chats + Vectors)     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 4: Role-Based Access Control & Administrative Dashboard          │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 5: Autonomous Data Profiling & Quality Intelligence Engine       │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 6: Evidence-Backed Insights & Conversation History               │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 7: Scoped AutoML Baseline & Explainability                       │
└───────────────────────────────────┬────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 8: Exportable Reporting, Hardening, and Production Release       │
└────────────────────────────────────────────────────────────────────────┘
```

### Phase 0: Baseline Fixes & Contract Alignment
- **Objective:** Fix verified UI/backend bugs and establish audit baseline without modifying data layers.
- **Features in Scope:**
  - Fix citation schema mismatch in `Chatbot.jsx` (support `row_start`, `row_end`, and `text`).
  - Standardize error responses to match structured JSON schema.
- **Prerequisites:** None.
- **Affected Subsystems:** `frontend/src/components/Chatbot/Chatbot.jsx`, `backend/services/ai/rag/citation_builder.py`.
- **Security Considerations:** Ensure no unvalidated HTML rendering in chat markdown.
- **Acceptance Criteria:** Citations render exact row boundaries and text snippets without fallback to raw JSON. Existing 169 backend and 40 frontend tests remain passing.

### Phase 1: Architecture Foundation & Persistent Application Data
- **Objective:** Provision managed PostgreSQL, configure SQLAlchemy 2.0 Async, and establish Alembic migrations.
- **Features in Scope:**
  - Integrate `sqlalchemy[asyncio]`, `asyncpg`, and `alembic` into backend requirements.
  - Define declarative models: `User`, `Account`, `Session`, `OTPChallenge`, `Dataset`, `Conversation`, `Message`, `ProcessingJob`, `AuditLog`.
  - Establish initial migration baseline (`0001_initial_schema.py`).
  - Implement async database session dependency (`get_db_session`).
- **Prerequisites:** PostgreSQL instance (local Docker + managed cloud instance).
- **Affected Subsystems:** `backend/config.py`, `backend/requirements.txt`, new `backend/database/`.
- **Security Considerations:** Secure database credentials in environment variables; enable SSL mode (`require`); configure connection pool limits.
- **Acceptance Criteria:** Alembic runs migrations forward and backward cleanly; automated test verifies DB connectivity and transaction rollback.

### Phase 2: Authentication, Email Verification, Password Reset & Google Sign-In
- **Objective:** Complete multi-method authentication system with rate-limited OTP and secure sessions.
- **Features in Scope:**
  - Install `react-router-dom` in frontend; create `/login`, `/signup`, `/verify-email`, `/forgot-password`, `/reset-password`.
  - Backend endpoints: `POST /auth/signup`, `POST /auth/signin`, `POST /auth/verify-otp`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `POST /auth/google`, `POST /auth/logout`.
  - Password hashing via `argon2id`.
  - OTP generation with SHA-256 hashing in DB, 10-minute expiry, max 3 attempts.
  - Transactional email service integration (SMTP / provider adapter).
  - Google OAuth ID token verification via backend API client.
- **Prerequisites:** Phase 1 (PostgreSQL schema).
- **Affected Subsystems:** `backend/services/auth/`, `frontend/src/context/AuthContext.jsx`, `frontend/src/pages/auth/`.
- **Security Considerations:** Protection against account enumeration; rate limiting on OTP attempts; secure HTTP-only cookies; token family revocation.
- **Acceptance Criteria:** Full registration, email verification, password reset, and Google sign-in journeys execute cleanly with automated integration tests.

### Phase 3: Tenant Isolation & Ownership Enforcement
- **Objective:** Bind datasets, vector embeddings, and conversations to authenticated user IDs.
- **Features in Scope:**
  - Require authentication on `/upload`, `/filter`, `/stats`, `/categories`, `/chat`.
  - Persist dataset metadata to PostgreSQL `datasets` table with `user_id`.
  - Include `user_id` in ChromaDB chunk metadata and enforce compound filter `where={"$and": [{"dataset_id": ...}, {"user_id": ...}]}`.
  - Provide `GET /datasets` endpoint allowing users to view and select from their own previously uploaded datasets.
  - Provide `DELETE /datasets/{id}` endpoint with cascading deletion of database records, Parquet files, and ChromaDB vectors.
- **Prerequisites:** Phase 2 (Authenticated user context).
- **Affected Subsystems:** `backend/app.py`, `backend/dataset_manager.py`, `backend/services/data/vector_store.py`, `frontend/src/context/DataContext.jsx`.
- **Security Considerations:** Prove that User A cannot read or query User B's dataset via automated adversarial tests.
- **Acceptance Criteria:** 100% of data endpoints reject unauthenticated access with 401; cross-tenant access returns 404; dataset deletion purges all vectors and storage.

### Phase 4: Role-Based Access Control & Administrative Dashboard
- **Objective:** Implement role management and a dedicated administrative interface.
- **Features in Scope:**
  - Roles: `admin`, `user`.
  - Admin management endpoints: `GET /admin/users`, `PATCH /admin/users/{id}/status`, `PATCH /admin/users/{id}/role`, `GET /admin/metrics`, `GET /admin/audit-logs`.
  - CLI management command to bootstrap the first administrator (`python -m cli.create_admin`).
  - Frontend `/admin` portal with user search, status toggles, job monitoring, and audit log viewer.
  - Administrative audit logging for role changes, user suspension, and system configuration updates.
- **Prerequisites:** Phase 3.
- **Affected Subsystems:** `backend/routers/admin.py`, `frontend/src/pages/admin/`, `backend/models/audit_log.py`.
- **Security Considerations:** Public registration must never grant admin rights; admin endpoints enforced by backend dependency `require_admin`; admins cannot inspect private dataset contents without explicit logging.
- **Acceptance Criteria:** Non-admin users are rejected with 403 Forbidden; admin user management actions create immutable audit log entries.

### Phase 5: Autonomous Data Profiling & Quality Intelligence Engine
- **Objective:** Move data quality and health calculations from frontend heuristics into a high-performance backend profiling service.
- **Features in Scope:**
  - Automated profiling pipeline: Completeness score, uniqueness score, consistency score, and overall data quality grade (A–F).
  - Outlier detection via IQR fences and Z-score methods.
  - Distribution metrics: Mean, median, standard deviation, skewness (Pearson's coefficient), and kurtosis computed in Python.
  - Endpoint: `GET /datasets/{id}/profile`.
  - Interactive data quality cards in frontend with recommended remediation actions (e.g., impute missing, drop outliers).
- **Prerequisites:** Phase 3.
- **Affected Subsystems:** new `backend/services/analytics/profiler.py`, `frontend/src/components/Insights/`.
- **Security Considerations:** Bounds memory consumption when profiling high-dimensional datasets.
- **Acceptance Criteria:** Profiling pipeline executes in <2.0s for 100,000-row datasets; verified by unit tests comparing output against standard statistical benchmarks.

### Phase 6: Evidence-Backed Insights & Conversation History
- **Objective:** Persist multi-turn conversation threads in PostgreSQL and enhance RAG citations.
- **Features in Scope:**
  - Persist conversation threads and messages in PostgreSQL (`conversations`, `messages`).
  - Endpoint: `GET /conversations`, `POST /conversations`, `GET /conversations/{id}/messages`.
  - Frontend conversation sidebar allowing users to switch between past chat sessions.
  - Enhanced citation builder linking answers to specific row ranges and column names.
- **Prerequisites:** Phase 3.
- **Affected Subsystems:** `backend/routers/chat.py`, `frontend/src/components/Chatbot/`.
- **Security Considerations:** Bounded conversation retrieval; prompt injection sanitization.
- **Acceptance Criteria:** User can reload the browser, re-select an existing dataset, and resume past conversation threads with intact citations.

### Phase 7: Scoped Automated Machine Learning (AutoML) Baseline
- **Objective:** Deliver safe, transparent automated machine learning without arbitrary code execution.
- **Features in Scope:**
  - Automated task-type detection: Binary classification, multi-class classification, or regression based on target column characteristics.
  - Automated feature preprocessing: Imputation, one-hot encoding for low-cardinality categories, standard scaling for numeric features.
  - Baseline model comparison using Scikit-Learn: Logistic Regression, Random Forest, Ridge Regression, Gradient Boosting.
  - Cross-validation (5-fold) with strict data leakage prevention.
  - Model explainability: Permutation feature importance and SHAP summary values.
  - Endpoints: `POST /datasets/{id}/automl/train`, `GET /datasets/{id}/automl/models`, `POST /datasets/{id}/automl/predict`.
- **Prerequisites:** Phase 5 (Data profiling).
- **Affected Subsystems:** new `backend/services/ml/`, `frontend/src/components/AutoML/`.
- **Security Considerations:** **Strictly reject arbitrary user-submitted Python code or dynamic `eval()` execution**. Restrict training time to bounded timeouts (max 60s) in background worker threads.
- **Acceptance Criteria:** Automated baseline model trained on standard dataset yields valid cross-validated metrics (AUC, F1, RMSE) and feature importance rankings.

### Phase 8: Exportable Reporting, Hardening, and Production Release
- **Objective:** Finalize enterprise reporting, complete security hardening, and achieve production release readiness.
- **Features in Scope:**
  - PDF and HTML executive summary report generation (weasyprint or headless rendering) incorporating charts, health score, and key insights.
  - Database indexing optimization and slow query logging.
  - Distributed tracing and OpenTelemetry instrumentation.
  - Automated backup verification and disaster recovery procedures.
- **Prerequisites:** Phases 1–7.
- **Affected Subsystems:** `backend/services/reporting/`, deployment manifests.
- **Security Considerations:** Full OWASP ASVS verification; vulnerability dependency scan; penetration testing validation.
- **Acceptance Criteria:** Comprehensive end-to-end user journeys pass under load; executive reports download cleanly; security scan reports zero high/critical vulnerabilities.

---

## 11. Database and API Design Proposal

### Proposed API Endpoint Grouping

```
/api/v2
├── /auth
│   ├── POST   /signup                  # Register new account
│   ├── POST   /signin                  # Authenticate and obtain tokens
│   ├── POST   /verify-otp              # Verify email OTP code
│   ├── POST   /resend-otp              # Resend verification OTP (rate limited)
│   ├── POST   /forgot-password         # Initiate password reset
│   ├── POST   /reset-password          # Complete password reset with OTP
│   ├── POST   /google                  # Google OAuth ID token exchange
│   ├── POST   /refresh                 # Refresh expired access token
│   ├── POST   /logout                  # Invalidate current session
│   └── GET    /me                      # Get authenticated user profile
│
├── /datasets
│   ├── GET    /                        # List current user's datasets
│   ├── POST   /upload                  # Upload and parse new dataset file
│   ├── GET    /{id}                    # Retrieve dataset metadata and preview
│   ├── DELETE /{id}                    # Delete dataset, vectors, and storage
│   ├── POST   /{id}/filter             # Bounded filter query
│   ├── GET    /{id}/stats              # Statistical summaries & correlation
│   ├── GET    /{id}/categories         # Categorical value search
│   └── GET    /{id}/profile            # Automated data quality & health profile
│
├── /chat
│   ├── GET    /conversations           # List conversations for dataset
│   ├── POST   /conversations           # Create new conversation thread
│   ├── GET    /conversations/{cid}     # Get conversation message history
│   └── POST   /conversations/{cid}/msg # Send query, trigger RAG, stream response
│
├── /automl
│   ├── POST   /datasets/{id}/train     # Launch baseline model training job
│   ├── GET    /jobs/{job_id}           # Check training job status
│   ├── GET    /datasets/{id}/models    # List trained models & metrics
│   └── POST   /models/{mid}/predict    # Run interactive scenario prediction
│
├── /reports
│   ├── POST   /datasets/{id}/export    # Generate PDF / HTML executive report
│   └── GET    /exports/{export_id}     # Download compiled report artifact
│
└── /admin
    ├── GET    /users                   # Search and list all user accounts
    ├── PATCH  /users/{uid}/status      # Activate, suspend, or delete user
    ├── PATCH  /users/{uid}/role        # Promote or demote user role
    ├── GET    /metrics                 # System health, memory, and usage stats
    └── GET    /audit-logs              # Review administrative action history
```

---

## 12. Verification Plan

Every phase of DataLens 2.0 must adhere to a strict verification matrix before merging into the main line:

| Layer | Test Type | Tooling | Scope & Coverage Targets |
| :--- | :--- | :--- | :--- |
| **Backend Unit** | Unit Tests | Pytest (`pytest-asyncio`) | `AnalyticsEngine`, `TokenRowChunker`, `SecurityHelpers`, `PasswordHasher`, `OTPGenerator`. Target: >90% branch coverage. |
| **Backend API** | Integration Tests | FastAPI `TestClient` / HTTPX | `/auth/*`, `/datasets/*`, `/chat/*`, `/admin/*`. Contract validation, Pydantic schemas, HTTP status codes. |
| **Database** | Migration & Persistence | Pytest + TestContainers / Postgres | Alembic upgrade/downgrade cycles; foreign key cascade deletion; unique constraint enforcement. |
| **Security** | Isolation & Auth Tests | Pytest Security Suite | Cross-tenant access rejection (404/403); brute-force rate limit lockout; spoofed IP header rejection; expired token handling. |
| **Frontend Unit** | Unit / Component | Node Test Runner (`node --test`)| Design token contrast (WCAG AAA); `apiClient` error extraction; filter sequence guards; chat message normalization. |
| **Frontend E2E** | Browser Journey | Playwright (Headless Chromium) | Full user journeys: Sign-up → OTP email input → Login → Upload CSV → View Charts → Ask Copilot → Logout. |

---

## 13. Unresolved Decisions

The following architectural decisions materially impact implementation and require stakeholder alignment. Recommended defaults are provided based on best engineering practices.

| Decision Item | Options | Recommended Default | Architectural Rationale |
| :--- | :--- | :--- | :--- |
| **1. Session Token Storage** | A) Pure HTTP-Only Cookie<br>B) In-Memory JWT + HTTP-Only Refresh Cookie<br>C) LocalStorage JWT | **Option B: In-Memory JWT + HTTP-Only Refresh Cookie** | Mitigates XSS token theft (access token cannot be read from LocalStorage) while avoiding CSRF vulnerabilities on standard API calls. Refresh token in secure cookie handles seamless background renewal. |
| **2. Vector Storage Evolution** | A) Retain ChromaDB with user metadata filtering<br>B) Migrate to PostgreSQL `pgvector`<br>C) External Vector SaaS (Pinecone/Qdrant) | **Option A for Phase 1–4; Option B for Phase 8** | Retaining ChromaDB preserves existing working chunking and indexing logic during auth rollout. Migrating to `pgvector` in Phase 8 consolidates backups and ACID transactions into a single PostgreSQL engine. |
| **3. Dataset File Storage** | A) Persistent Mounted Disk Volume<br>B) Cloud Object Storage (S3 / R2) | **Option B: Cloud Object Storage (Cloudflare R2 / AWS S3)** | Decouples storage from container instances, enabling multi-worker horizontal scaling and eliminating disk-size constraints at lower cost. |
| **4. Email Provider Integration**| A) Direct SMTP (Gmail/SES)<br>B) Transactional API (Resend / SendGrid / Postmark) | **Option B: Resend (or SendGrid) with local mock fallback** | Transactional HTTP APIs offer higher delivery reliability, built-in bounce tracking, and avoid SMTP timeout blocking in async event loops. |
| **5. AutoML Execution Scope** | A) Restricted Scikit-Learn baseline comparison<br>B) Arbitrary Python Code Execution in sandbox<br>C) AutoGluon / LightGBM heavy pipeline | **Option A: Restricted Scikit-Learn baseline comparison** | Safe, predictable memory footprint; zero remote code execution risk; produces transparent, explainable feature importances in seconds. |

---

## 14. Release Criteria for DataLens 2.0 (MVP)

The initial production release of DataLens 2.0 will be approved only when all of the following measurable criteria are met:

1. **Security & Authentication:**
   - [ ] 100% of non-public endpoints require valid JWT authentication.
   - [ ] Passwords stored using Argon2id or Bcrypt with work factor >= 12.
   - [ ] OTP codes stored only as SHA-256 hashes with 10-minute expiry and 3-attempt lockouts.
   - [ ] Google Sign-In validates cryptographic signatures against Google certs on the backend.
   - [ ] Automated adversarial tests prove User A cannot access User B's dataset or chat history under any condition.
2. **Data & Persistence:**
   - [ ] All user accounts, metadata, and conversation histories persist across server restarts in managed PostgreSQL.
   - [ ] Zero database migrations fail on fresh schema deployment or rollback.
   - [ ] Dataset deletion cascades cleanly, removing Parquet files and ChromaDB vectors.
3. **Core Features:**
   - [ ] Existing CSV and Excel uploads, filtering, and statistical summaries continue to function without regression.
   - [ ] Citation UI bug resolved: Copilot drawer displays accurate dataset row ranges and textual excerpts.
   - [ ] Deterministic calculations continue to bypass LLM arithmetic hallucinations.
   - [ ] Admin portal enables viewing users, toggling account statuses, and reviewing audit logs.
4. **Performance & Reliability:**
   - [ ] End-to-end Playwright browser test suite passes with 0 failures on production build.
   - [ ] Pytest test suite maintains >= 90% code coverage on all authentication and isolation modules.
   - [ ] Application health check (`GET /health`) verifies database and vector store connectivity.

---

## 15. Final Recommendation

### Immediate Next Step: **Execute Phase 0 & Phase 1**

1. **Phase 0 (Contract Alignment - Immediate Quick Win):**
   - Correct the citation rendering defect in `frontend/src/components/Chatbot/Chatbot.jsx` to match `CitationBuilder`'s output (`row_start`, `row_end`, `text`).
   - Run the complete Playwright E2E and backend test suites to confirm clean regression-free baseline.

2. **Phase 1 (PostgreSQL & Persistence Foundation - First Major Milestone):**
   - Phase 1 must precede Phase 2 (Authentication). Attempting to implement users, sessions, or OTPs before provisioning PostgreSQL, SQLAlchemy Async, and Alembic would result in throwaway code or unstable in-memory mocks.
   - Provision local and staging PostgreSQL databases, configure `asyncpg` and SQLAlchemy 2.0, establish declarative models, and verify automated migration workflows.

This phased, evidence-based roadmap protects existing working functionality while systematically transforming DataLens into a secure, production-grade intelligence platform.

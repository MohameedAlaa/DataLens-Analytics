# DataLens Analytics — Production Deployment Architecture

**Status:** Active Production Architecture (Zero-Cost `$0/month` Stack)
**Frontend:** Vercel Free (`frontend/`)
**Backend:** Render Free (`backend/`, `render.yaml`)
**Persistence:** Supabase Free (PostgreSQL + `pgvector` + Supabase Storage)
**AI:** Google Gemini Free Tier (`gemini-3.5-flash-lite` + `gemini-embedding-001`)

---

## 1. System Architecture Overview

DataLens Analytics runs on a zero-cost, three-service production architecture that keeps all durable state outside the ephemeral Render container:

```text
┌─────────────────────────────────────────────────────────────┐
│                   Client Browser (User)                     │
└──────────────────────────────┬──────────────────────────────┘
                               │ HTTPS (Same-origin /api/*)
                               ▼
┌─────────────────────────────────────────────────────────────┐
│              Frontend — Vercel Free (Hobby)                 │
│  - Root Directory: frontend/ (React 18 + Vite static SPA)   │
│  - Security headers & strict CSP in frontend/vercel.json    │
│  - Edge rewrite: /api/(.*) -> Render backend HTTPS URL      │
│  - ZERO backend secrets in client bundle                    │
└──────────────────────────────┬──────────────────────────────┘
                               │ HTTPS Proxy Rewrite
                               ▼
┌─────────────────────────────────────────────────────────────┐
│            Backend — Render Free Web Service                │
│  - Service: DataLens-Analytics (render.yaml, rootDir: backend)
│  - Runtime: Python 3.11.11, 512 MB RAM, 0.1 CPU             │
│  - Command: uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1
│  - Auth: Argon2id, HS256 JWT, rotating refresh cookies      │
│  - Hybrid Router: Deterministic Pandas + RAG + ML Engine    │
└──────────┬───────────────────┬───────────────────┬──────────┘
           │ asyncpg (SSL)     │ HTTPS (service_role) │ HTTPS
           ▼                   ▼                   ▼
┌─────────────────────┐ ┌─────────────────────┐ ┌──────────────────────┐
│ Supabase PostgreSQL │ │  Supabase Storage   │ │  Google Gemini API   │
│ + pgvector (Free)   │ │  (Private Bucket)   │ │  (Free Tier)         │
│ - Shared Session    │ │  - datalens-datasets│ │  - Chat:             │
│   Pooler (port 5432)│ │  - Per-user scoped  │ │    gemini-3.5-flash- │
│ - 7 Alembic migs    │ │    Parquet + meta   │ │    lite              │
│   (0001..0007)      │ │  - Bounded LRU      │ │  - Embeddings:       │
│ - rag_chunks vec768 │ │    cache (4 items)  │ │    gemini-embedding- │
│ - Data API locked   │ │                     │ │    001 (768-dim)     │
└─────────────────────┘ └─────────────────────┘ └──────────────────────┘
```

---

## 2. Hosting Decisions & Platform Constraints

1. **Frontend on Vercel Free**: Deployed from `frontend/` using [`frontend/vercel.json`](../../frontend/vercel.json). The `/api/(.*)` rewrite proxies browser API calls to `https://datalens-analytics-8p00.onrender.com/$1`, keeping authentication refresh cookies first-party (`COOKIE_SAMESITE=lax`, `COOKIE_SECURE=true`) and keeping CSP `connect-src` restricted to `'self'` and `https://accounts.google.com/gsi/`.
2. **Backend on Render Free (`512 MB` RAM / `0.1` CPU)**:
   - Configured declaratively in [`render.yaml`](../../render.yaml) with `rootDir: backend`, `plan: free`, `PYTHON_VERSION=3.11.11`, and `--workers 1`.
   - Memory optimizations for the 512 MB ceiling include lazy ML and ChromaDB imports, `float32` embeddings, serialized RAG indexing, explicit DB session release during long I/O, bounded LRU dataset caching (`SUPABASE_STORAGE_CACHE_ITEMS=4`), and `MAX_UPLOAD_MB=10` on Render Free.
   - Render Free instances spin down after 15 minutes of inactivity (first cold request takes ~30–60s). Because datasets, vectors, users, and reports live in Supabase, no user data is lost on spin-down or redeploy.
3. **Database & Vector Store on Supabase Free**:
   - **Connection**: Render Free uses IPv4 networking; connect via Supabase's **Shared Session Pooler** (`aws-0-<region>.pooler.supabase.com:5432`, `sslmode=require`). Do **not** use the Transaction Pooler (port `6543`) because session-scoped PostgreSQL advisory locks and prepared statements require session mode.
   - **Schema Migrations**: Managed by Alembic (`0001` through `0007`), including `0006_pgvector_rag_chunks` (`vector(768)` column + index) and `0007_supabase_data_api_lockdown` (revoking `anon`/`authenticated` Data API privileges and enabling RLS lockdown so only the backend database role accesses tables).
   - **Vector Storage**: `VECTOR_STORE_BACKEND=pgvector` uses `PgVectorStore` (`backend/services/data/pgvector_store.py`) instead of local ChromaDB SQLite files. Local development continues to support `VECTOR_STORE_BACKEND=chroma` (default) or `pgvector`.
4. **Dataset Storage on Supabase Storage**:
   - `STORAGE_ENGINE=supabase` uses `SupabaseStorageEngine` (`backend/services/storage/supabase_storage.py`) against private bucket `datalens-datasets` with backend-only `SUPABASE_SERVICE_ROLE_KEY`.
   - Objects are partitioned by `user_id/dataset_id`, preserving strict tenant isolation across restarts and redeploys.
5. **Email / SMTP on Render Free**:
   - Render Free blocks outbound SMTP ports `25`, `465`, and `587`. Google Sign-In (`GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID`) needs no email. One-time codes use `EMAIL_PROVIDER=apps_script`, an HTTPS call to the [Google Apps Script mailer](apps-script-otp-mailer/README.md) (at most 90 emails per 24 h, $0).

---

## 3. Environment Configuration

Sanitized templates live in:
- [`.env.example`](../../.env.example) (root Docker Compose + Vite `VITE_*` variables)
- [`backend/.env.example`](../../backend/.env.example) (all backend runtime, Supabase, auth, SMTP, and reconciler settings)
- [`frontend/.env.example`](../../frontend/.env.example) (local Vite dev/preview proxy override)

### Production Backend Environment (Render — [`render.yaml`](../../render.yaml))

| Variable | Production Value / Source | Purpose |
| :--- | :--- | :--- |
| `APP_ENV` | `production` | Fail-closed startup validation, disables `/docs` & `/redoc`, blocks wildcard CORS. |
| `STORAGE_ENGINE` | `supabase` | Persists uploaded datasets in private Supabase Storage bucket. |
| `VECTOR_STORE_BACKEND` | `pgvector` | Persists 768-dim RAG embeddings in Supabase PostgreSQL `rag_chunks`. |
| `SUPABASE_STORAGE_BUCKET` | `datalens-datasets` | Private Supabase Storage bucket name. |
| `SUPABASE_STORAGE_CACHE_ITEMS` | `4` | Bounded in-process LRU cache size for Render 512 MB RAM budget. |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `3` / `2` | Bounded asyncpg pool sized for Supabase Session Pooler limits. |
| `AI_MODEL` | `gemini-3.5-flash-lite` | Default Gemini synthesis model (`gemini-embedding-001` used for 768-dim embeddings). |
| `MAX_UPLOAD_MB` | `10` | Memory-safe upload cap for Render Free 512 MB instances. |
| `FRONTEND_ORIGIN` / `CORS_ORIGINS` | `https://dataalens-analytics.vercel.app` | Strict allowed frontend origin (wildcards rejected in production). |
| `CORS_ALLOW_CREDENTIALS` | `true` | Allows credentialed auth requests. |
| `COOKIE_SECURE` / `COOKIE_SAMESITE` | `true` / `lax` | First-party secure refresh cookie over Vercel `/api/*` rewrite. |
| `DATABASE_URL` | Render Secret (`sync: false`) | Supabase Shared Session Pooler URI (port `5432`, SSL enforced). |
| `SUPABASE_URL` | Render Secret (`sync: false`) | `https://<project-ref>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Render Secret (`sync: false`) | Backend-only Supabase Storage credential. Never expose to frontend. |
| `JWT_SECRET_KEY` | Render Secret (`sync: false`) | Independent random secret (`>= 32` chars; `>= 64` if hex). |
| `OTP_HMAC_SECRET` | Render Secret (`sync: false`) | Separate independent random secret (`!= JWT_SECRET_KEY`). |
| `GOOGLE_API_KEY` | Render Secret (`sync: false`) | Backend-only Gemini API key. |
| `GOOGLE_CLIENT_ID` | Render Secret (`sync: false`) | Matches frontend `VITE_GOOGLE_CLIENT_ID` for Google Sign-In. |

### Production Frontend Environment (Vercel)

| Variable | Value | Purpose |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | `/api` (default) | Routes browser requests through Vercel's same-origin `/api/*` rewrite to Render. |
| `VITE_GOOGLE_CLIENT_ID` | Public OAuth client ID | Enables Google Sign-In button (public identifier, not a secret). |

---

## 4. Startup Command & Health Probes

- **Start command**: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`
- **Liveness probe (`GET /health` & `GET /api/health`)**: Rate-limit exempt; returns HTTP `200` with `{"status": "ok", "env": "production", "datasets_loaded": ..., "database": "..."}` so transient DB blips do not trigger restart loops.
- **Readiness probe (`GET /ready` & `GET /api/ready`)**: Rate-limit exempt; returns HTTP `200` when PostgreSQL responds and HTTP `503` otherwise.

---

## 5. Security & Isolation Guarantees

1. **Fail-Closed Startup Validation**: `validate_startup_config()` aborts startup if `APP_ENV` is missing/invalid, or if `APP_ENV=production` lacks strong, independent `JWT_SECRET_KEY` and `OTP_HMAC_SECRET`.
2. **Alembic Protected-Database Guard**: `backend/alembic/env.py` blocks accidental migrations against protected databases unless explicitly confirmed in `development`/`test` environments.
3. **Supabase Data API Lockdown**: Migration `0007_supabase_data_api_lockdown` revokes `anon`/`authenticated` PostgREST access and enables RLS lockdown across application tables.
4. **Tenant Isolation**: Datasets, Supabase Storage keys, `pgvector` RAG chunks, trained ML artifacts, and reports are strictly scoped by `user_id`.
5. **Security Headers & CSP**: Enforced identically across [`frontend/vercel.json`](../../frontend/vercel.json) and Vite preview ([`frontend/vite.config.ts`](../../frontend/vite.config.ts)), verified by `frontend/src/utils/securityHeaders.test.js`.

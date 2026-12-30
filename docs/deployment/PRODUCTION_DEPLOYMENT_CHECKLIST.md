# DataLens Analytics — Production Deployment Checklist

**Target Architecture (Zero-Cost `$0/month`):**
- **Frontend:** Vercel Free (`frontend/`)
- **Backend:** Render Free (`backend/`, [`render.yaml`](../../render.yaml))
- **Database & Vectors:** Supabase Free PostgreSQL + `pgvector`
- **Dataset Storage:** Supabase Storage (`datalens-datasets` private bucket)
- **AI:** Google Gemini Free Tier (`gemini-3.5-flash-lite` + `gemini-embedding-001`)

---

## 1. Pre-Deployment Verification Gates

Run locally or in CI ([`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)) before releasing:

### Automated Quality & Security Gates
- [ ] **Backend Test Suite**: `cd backend && pytest tests -v` passes with 0 failures (includes auth startup guards, Supabase SSL/pooler, `SupabaseStorageEngine`, `PgVectorStore`, Alembic target safety, dataset isolation, and ML tests).
- [ ] **Alembic Migrations**: Migrations `0001` through `0007` apply cleanly against PostgreSQL (`alembic upgrade head`).
- [ ] **Frontend Lint**: `cd frontend && npm run lint` passes with 0 errors.
- [ ] **Frontend Unit Suite**: `cd frontend && npm test` passes with 0 failures (including `securityHeaders.test.js`).
- [ ] **Frontend Production Build**: `cd frontend && npm run build` completes cleanly with exit code 0.
- [ ] **Frontend Browser E2E**: `cd frontend && npm run test:e2e` passes all Playwright specs.

### Secret & Configuration Hygiene
- [ ] No `.env`, `.env.local`, `backend/.env`, real API keys, service-role keys, DB credentials, or dumps are staged or tracked in Git.
- [ ] [`render.yaml`](../../render.yaml) sets `APP_ENV=production`, `STORAGE_ENGINE=supabase`, `VECTOR_STORE_BACKEND=pgvector`, `MAX_UPLOAD_MB=10`, and keeps all secrets `sync: false`.
- [ ] [`frontend/vercel.json`](../../frontend/vercel.json) rewrites `/api/(.*)` to `https://datalens-analytics-8p00.onrender.com/$1` and matches the CSP in [`frontend/vite.config.ts`](../../frontend/vite.config.ts).

---

## 2. Cloud Provisioning & Configuration Steps

### Step A: Supabase Free (PostgreSQL + `pgvector` + Storage)
1. Provision a Supabase Free project in a region close to Render (`frankfurt` / EU Central).
2. Obtain the **Shared Session Pooler** connection string (port `5432`, IPv4-compatible, `sslmode=require`). Do **not** use the Transaction Pooler (port `6543`).
3. Create private Storage bucket `datalens-datasets`.
4. Run Alembic migrations (`0001`–`0007`) against Supabase PostgreSQL, ensuring `0006_pgvector_rag_chunks` and `0007_supabase_data_api_lockdown` succeed.

### Step B: Render Free Web Service (`DataLens-Analytics`)
1. Deploy from [`render.yaml`](../../render.yaml) (`rootDir: backend`, `plan: free`, `PYTHON_VERSION=3.11.11`).
2. Configure secrets in Render Dashboard (`sync: false` keys in `render.yaml`):
   - `DATABASE_URL` (Supabase Shared Session Pooler, port `5432`, SSL enforced)
   - `SUPABASE_URL` (`https://<project-ref>.supabase.co`)
   - `SUPABASE_SERVICE_ROLE_KEY` (backend-only private bucket credential)
   - `JWT_SECRET_KEY` (cryptographically random `>= 32` chars)
   - `OTP_HMAC_SECRET` (separate cryptographically random `>= 32` chars, `!= JWT_SECRET_KEY`)
   - `GOOGLE_API_KEY` (Google Gemini API key)
   - `GOOGLE_CLIENT_ID` (Google OAuth Web Client ID, matching Vercel `VITE_GOOGLE_CLIENT_ID`)
3. Confirm start command is `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1` and health check path is `/health`.

### Step C: Vercel Free Frontend (`frontend/`)
1. Connect repository with **Root Directory** set to `frontend`.
2. Configure build environment variables:
   - `VITE_API_BASE_URL=/api` (default — routes through same-origin `/api/*` rewrite in [`frontend/vercel.json`](../../frontend/vercel.json))
   - `VITE_GOOGLE_CLIENT_ID=<public-google-oauth-client-id>` (optional; enables Google Sign-In)
3. Deploy and confirm HTTPS + security headers (`CSP`, `HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`).

---

## 3. Post-Deployment Live Verification Protocol

Execute against live production URLs before declaring deployment live:

- [ ] **Backend Liveness & Readiness**: `GET /health` returns HTTP `200`; `GET /ready` returns HTTP `200` with `"database": "connected"`.
- [ ] **Production Docs Disabled**: `GET /docs` and `GET /redoc` return HTTP `404` (`APP_ENV=production`).
- [ ] **Frontend Load & Proxy**: `https://dataalens-analytics.vercel.app` loads cleanly with 0 console errors; `/api/health` proxies to Render with HTTP `200`.
- [ ] **Authentication Flow**: Sign-in / Google Sign-In issues access token + `HttpOnly; Secure; SameSite=Lax` refresh cookie; `/api/auth/refresh` rotates cleanly.
- [ ] **Dataset Upload & Supabase Persistence**: Upload a sample dataset (e.g., `test_fixtures/alex_sales_primary.csv`), verify HTTP `200`, confirm object stored in private `datalens-datasets` bucket and survives backend restart.
- [ ] **Dashboard, Filtering & Profiling**: Verify summary KPIs, charts, paginated filters, and background hygiene profile job completion.
- [ ] **Hybrid AI Copilot**: Verify deterministic math query (exact Pandas calculation trace) and semantic RAG query (Supabase `pgvector` retrieval + verified 1-based row citations).
- [ ] **Tenant & Dataset Isolation**: Verify cross-dataset switching produces zero citation leakage and cross-user access is denied.
- [ ] **Negative Input Resilience**: Verify invalid/empty file upload (e.g., `test_fixtures/uat_unsupported.txt`, `test_fixtures/empty_rows.csv`) returns clean user-facing error without crash.

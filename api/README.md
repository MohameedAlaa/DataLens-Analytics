# DataLens Analytics — Serverless Adapters (`api/`)

## Architectural Notice & Status

> [!IMPORTANT]
> **Status: Legacy Test Fixtures / Process Isolation Harnesses**
> The Python modules in this directory (`api/index.py`, `api/upload.py`, `api/chat.py`, `api/filter.py`) are **NOT** the active production backend.

### 1. Canonical Production Architecture

The authoritative production backend is [`backend/app.py`](../backend/app.py), deployed as a single-worker FastAPI Web Service on **Render Free** via [`render.yaml`](../render.yaml) (`uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`), backed by **Supabase Free** (PostgreSQL + `pgvector` + private Supabase Storage bucket).

The frontend is deployed to **Vercel** as a static SPA with root directory `frontend/`. As configured in [`frontend/vercel.json`](../frontend/vercel.json), all `/api/(.*)` requests are proxied via same-origin edge rewrites directly to the active Render FastAPI backend:

```json
"rewrites": [
  {
    "source": "/api/(.*)",
    "destination": "https://datalens-analytics-8p00.onrender.com/$1"
  },
  {
    "source": "/(.*)",
    "destination": "/index.html"
  }
]
```

### 2. Purpose of this Directory

The modules in `api/` are preserved for automated architectural regression testing:
- [`backend/tests/test_serverless_lifecycle.py`](../backend/tests/test_serverless_lifecycle.py)
- [`backend/tests/test_deployment_architecture.py`](../backend/tests/test_deployment_architecture.py)

These tests execute against `api/` to prove that stateless serverless functions do not share in-memory dataset state across isolated worker boundaries, validating why the persistent single-worker FastAPI backend (`backend/app.py`) with externalized Supabase persistence is used in production.

### 3. Route & Capability Comparison

| Feature / Route | Canonical Backend (`backend/app.py`) | Serverless Wrappers (`api/`) |
| :--- | :--- | :--- |
| **`POST /upload`** | Yes (auth, magic-byte validation, size cap & rate limits) | Yes (basic parsing only) |
| **`POST /filter`** | Yes (auth, pagination, bounding & rate limits) | Yes (basic filtering only) |
| **`POST /chat`** | Yes (auth, deterministic Pandas math & pgvector/Chroma RAG) | Yes (basic chat) |
| **`GET /stats/{id}`** | **Yes** | **None** |
| **`GET /categories`** | **Yes** | **None** |
| **`GET /health` & `GET /ready`** | **Yes** | Root `/` only |
| **Auth / RBAC / Reports / ML** | **Yes** | **None** |
| **Rate Limiting & Security Headers** | **Yes** (`slowapi` + `SecurityHeadersMiddleware`) | **None** |
| **Deployment Target** | Render Free Web Service (`render.yaml`) | None (Decommissioned) |

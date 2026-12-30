# DataLens Analytics — Documentation Index

This index organizes active engineering specifications, deployment documentation, operational checklists, and historical archives for **DataLens Analytics**.

## Active Architecture & Deployment

Production stack (strict `$0/month` architecture):

- **Frontend:** Vercel Free (`frontend/`, React 18 + Vite SPA, `/api/*` rewrite to Render)
- **Backend:** Render Free (`backend/`, FastAPI + Uvicorn `--workers 1`)
- **Database:** Supabase Free PostgreSQL (via Shared Session Pooler, port `5432`, SSL enforced)
- **Vector Storage:** Supabase `pgvector` (`rag_chunks`, `vector(768)`)
- **Dataset File Storage:** Supabase Storage (private bucket `datalens-datasets`, backend `service_role` only)
- **AI:** Google Gemini Free Tier (`gemini-3.5-flash-lite` + `gemini-embedding-001`)

| Document | Scope |
| :--- | :--- |
| [`../README.md`](../README.md) | Project overview, local setup, API surface, configuration reference, and test commands. |
| [`deployment/DEPLOYMENT_ARCHITECTURE.md`](./deployment/DEPLOYMENT_ARCHITECTURE.md) | Active production architecture for Vercel + Render Free + Supabase Free. |
| [`deployment/PRODUCTION_DEPLOYMENT_CHECKLIST.md`](./deployment/PRODUCTION_DEPLOYMENT_CHECKLIST.md) | Pre-deployment gates, cloud provisioning steps, and post-deploy verification checklist. |
| [`deployment/FINAL_REPOSITORY_HYGIENE_REPORT.md`](./deployment/FINAL_REPOSITORY_HYGIENE_REPORT.md) | Phase 2 repository hygiene, Cloudflare artifact removal, worktree reconciliation, and release audit report. |
| [`deployment/PRODUCTION_RELEASE_REPORT.md`](./deployment/PRODUCTION_RELEASE_REPORT.md) | Historical Phase 12 release report (2026-10-12). |
| [`../api/README.md`](../api/README.md) | Notice explaining legacy `api/` test harnesses vs. canonical `backend/app.py`. |

## Core Platform Specifications

| Document | Scope |
| :--- | :--- |
| [`AUTHENTICATION.md`](./AUTHENTICATION.md) | Argon2id password hashing, HS256 JWT access tokens, rotating refresh cookies, HMAC OTP, Google Sign-In, and RBAC. |
| [`USER_ISOLATION.md`](./USER_ISOLATION.md) | Per-user dataset, vector, model, and report ownership isolation boundaries. |
| [`REPORTS_API.md`](./REPORTS_API.md) | Report Builder REST endpoints, ordering, annotations, and export specifications. |

## Security & Database Engineering Reports

| Document | Scope |
| :--- | :--- |
| [`security/AUTH_RUNTIME_ROOT_CAUSE_REPORT.md`](./security/AUTH_RUNTIME_ROOT_CAUSE_REPORT.md) | Authentication and database runtime stabilization root-cause report (`DL-RUNTIME-STABILIZATION-01`). |
| [`database/DATABASE_SCHEMA_REMEDIATION_PLAN.md`](./database/DATABASE_SCHEMA_REMEDIATION_PLAN.md) | Database and Alembic migration remediation plan (`DL-RUNTIME-STABILIZATION-01`). |

## Product Research, Audits & Historical Archives

- **Authoritative Implementation Backlog:** [`product-research/reverse-engineering-2026-10-23/04-prioritized-implementation-backlog.md`](./product-research/reverse-engineering-2026-10-23/04-prioritized-implementation-backlog.md)
- **Baseline & Gap Analysis:** [`product-research/reverse-engineering-2026-10-23/03-datalens-baseline-and-gap-analysis.md`](./product-research/reverse-engineering-2026-10-23/03-datalens-baseline-and-gap-analysis.md)
- **Research QA & Reconciliation:** [`product-research/reverse-engineering-2026-10-23/06-research-qa-and-reconciliation-report.md`](./product-research/reverse-engineering-2026-10-23/06-research-qa-and-reconciliation-report.md)
- **Predictive Modeling Technical Discovery:** [`product-research/DL_GAP_07_TECHNICAL_DISCOVERY_REPORT.md`](./product-research/DL_GAP_07_TECHNICAL_DISCOVERY_REPORT.md)
- **Historical Deep Audit (non-authoritative):** [`audit/DATALENS_DEEP_AUDIT.md`](./audit/DATALENS_DEEP_AUDIT.md)
- **Phase 5.5–10.1 QA & Verification Reports:** [`reports/`](./reports/)
- **Mission 03 Historical Archive (Phase 08 — Step 1):** [`archive/mission03/README.md`](./archive/mission03/README.md)
- **Brand Asset:** [`banner.svg`](./banner.svg)

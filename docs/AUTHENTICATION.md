# DataLens 2.0: Authentication, Session Management, and Routing Architecture

**Phase**: 02 (Authentication and Routing)  
**Status**: Verified & Implemented  
**Date**: October 2026  

---

## 1. Executive Summary

Phase 02 establishes a secure, enterprise-grade authentication and session management layer for DataLens 2.0. It bridges the foundational PostgreSQL architecture delivered in Phase 01 to the user-facing interface, introducing an account lifecycle, single-use HMAC-bound OTP email verification, rotating refresh tokens, Google Sign-In with strict anti-takeover conflict resolution, and SPA routing via `react-router-dom`.

> [!IMPORTANT]
> **Explicit Phase Boundary**:
> Phase 02 governs identity authentication, credential security, session rotation, and frontend route protection. It **does not** enforce dataset, file, conversation, or RAG vector multi-user tenant isolation. Tenant ownership enforcement on domain assets remains the mandatory objective of **Phase 03**.

---

## 2. Core Architecture & Design Principles

```
  +---------------------------------------------------------------------------------+
  |                             Frontend (React 18 SPA)                             |
  |  +----------------+  +-------------------+  +--------------------------------+  |
  |  | Public Routes  |  |  ProtectedRoute   |  |   AuthContext (In-Memory)      |  |
  |  | /login         |  |  Guards /app      |  |   - user state                 |  |
  |  | /signup        |  |  Restores session |  |   - accessToken (RAM only)     |  |
  |  | /verify-email  |  |  Redirects /login |  |   - proactive refresh timer    |  |
  |  | /reset-password|  +---------+---------+  +---------------+----------------+  |
  |  +-------+--------+            |                            |                   |
  |          |                     v                            v                   |
  |          |           +-------------------+       +-----------------------+      |
  |          +---------->| Axios Interceptor |<----->| Refresh Queue Manager |      |
  |                      +---------+---------+       +-----------------------+      |
  +--------------------------------|------------------------------------------------+
                                   | HTTP Requests
                                   | (Authorization: Bearer <JWT>)
                                   | (Cookie: datalens_refresh_token=...)
                                   v
  +---------------------------------------------------------------------------------+
  |                             Backend (FastAPI)                                   |
  |  +--------------------+   +---------------------+   +------------------------+  |
  |  |  /auth/signup      |   |  /auth/signin       |   |  /auth/refresh         |  |
  |  |  /auth/verify-email|   |  /auth/me           |   |  /auth/logout          |  |
  |  |  /auth/resend      |   |  /auth/google       |   |  /auth/logout-all      |  |
  |  +---------+----------+   +----------+----------+   +-----------+------------+  |
  |            |                         |                          |               |
  |            v                         v                          v               |
  |  +--------------------+   +---------------------+   +------------------------+  |
  |  |    EmailService    |   |  GoogleAuthVerifier |   |  AuthSecurityService   |  |
  |  |  - SMTPEmailProvider|  |  - ID token verify  |   |  - Argon2id Hasher     |  |
  |  |  - FakeEmailProvider|  |  - Strict Conflict  |   |  - HMAC-SHA-256 OTP    |  |
  |  +--------------------+   +---------------------+   |  - Rotating Tokens     |  |
  |                                                     +-----------+------------+  |
  +-----------------------------------------------------------------|---------------+
                                                                    v
  +---------------------------------------------------------------------------------+
  |                       PostgreSQL 18.6 Database Layer                            |
  |    Tables: `users`, `accounts`, `sessions`, `otp_challenges`, `audit_logs`      |
  +---------------------------------------------------------------------------------+
```

---

## 3. Cryptography & Security Specifications

### 3.1. Password Hashing (Argon2id)
- **Algorithm**: Argon2id (`Type.ID`) conforming to OWASP Password Storage Cheat Sheet recommendations.
- **Parameters**:
  - Memory cost: $65,536\text{ KiB}$ ($64\text{ MB}$)
  - Time cost: $2\text{ iterations}$
  - Parallelism: $1\text{ lane}$
  - Salt length: $16\text{ bytes}$
  - Hash length: $32\text{ bytes}$
- **Library**: `argon2-cffi`

### 3.2. Single-Use Numeric OTP (HMAC-SHA-256)
- **Format**: Cryptographically random 6-digit numeric string (`000000`–`999999`) generated via `secrets.randbelow(1000000)`.
- **Storage**: Raw OTPs are **never stored** in the database. Instead, an HMAC-SHA-256 digest is persisted in `otp_challenges.otp_hash`:
  $$\text{Digest} = \text{HMAC-SHA-256}(K_{\text{otp\_secret}}, \text{challenge\_id} \parallel ":" \parallel \text{purpose} \parallel ":" \parallel \text{normalized\_email} \parallel ":" \parallel \text{code})$$
- **Purpose Binding**: Digests strictly bind to their intended purpose (`email_verification` vs `password_reset`). An OTP issued for email verification cannot be submitted to reset a password.
- **Brute-Force & Replay Defenses**:
  - `expires_at`: 10 minutes from generation.
  - `max_attempts`: 3 attempts. Upon reaching 3 invalid attempts, the challenge is consumed/invalidated.
  - `resend_cooldown`: 60 seconds rate limit between OTP requests.
  - Atomic single-use consumption: `consumed_at` timestamp set atomically with row locking (`SELECT ... FOR UPDATE` and conditional `UPDATE ... WHERE consumed_at IS NULL`); racing concurrent requests fail closed.
  - Constant-time verification via `hmac.compare_digest`.
  - Production logging and API responses never disclose raw OTPs or digests.

### 3.3. Dual-Token Architecture
| Token | Type | Lifetime | Storage Location | Transmission |
| :--- | :--- | :--- | :--- | :--- |
| **Access Token** | Signed JWT (HS256) | 15 minutes | In-memory JavaScript RAM (`AuthContext`) | `Authorization: Bearer <token>` header |
| **Refresh Token** | Opaque 256-bit entropy | 7 days (sliding) | Hashed SHA-256 in PostgreSQL `sessions` table | `HttpOnly`, `SameSite=None` (production) / `Lax` (dev), `Secure` Cookie |

- **Refresh Token Rotation & Concurrency Leeway**:
  - Each call to `/auth/refresh` revokes the incoming session and generates a new cryptographically random token.
  - To prevent legitimate multi-tab races from triggering false-alarm compromise revocations, a 15-second rotation leeway window is enforced (`elapsed <= 15s`). Rapid concurrent refresh requests within this window return HTTP 401 without revoking the newly minted active session.
  - Replay attempts outside the 15-second grace window trigger immediate compromise revocation across all active user sessions.
- **CSRF Defense**:
  - Cookie-bearing endpoints (`/auth/refresh`, `/auth/logout`, `/auth/logout-all`, `/auth/google`) validate the HTTP `Origin` or `Referer` headers against configured `CORS_ORIGINS` and `FRONTEND_ORIGIN`.
  - Enforces strict exact-origin matching (preventing prefix bypasses like `http://localhost:5173.attacker.com`) and validates URL port structures to resist parser differential smuggling.

---

## 4. Google Sign-In & Strict Account Linking Policy

DataLens 2.0 supports Google Sign-In using Google Identity Services (GSI) with backend token verification via `google-auth`.

### 4.1. Verification Guarantees
- The backend verifies Google ID token signatures using Google public keys (`certs.get_federated_sign_in_certs`).
- Validates the token issuer (`accounts.google.com` or `https://accounts.google.com`), token audience (`GOOGLE_CLIENT_ID`), expiration, and `email_verified == true`.
- Subject (`sub`) extracted as unique Google identity anchor.

### 4.2. Strict Anti-Takeover Account-Linking Rule
> [!CAUTION]
> **Zero Automatic Linking on Matching Email**:
> DataLens strictly prohibits automatically linking a Google identity to an existing local account solely because the email addresses match.

1. **Existing Google Identity**: Queries the relational `accounts` table (`accounts.provider == "google"` and `accounts.provider_account_id == sub`). If linked, the associated user is authenticated directly.
2. **New Google Identity (Unused Email)**: If `sub` is not found and no user exists with `email`, a new `User` record is created, and an `Account` record is linked with `provider="google"` and `provider_account_id=sub`.
3. **Identity Conflict Resolution**: If a local user exists with matching email but has no linked Google account:
   - The backend **aborts authentication** and returns **HTTP 409 Conflict**.
   - Message: *"An account with this email already exists. Please sign in with your email and password."*
   - **Rationale**: Prevents account pre-hijacking and identity provider takeover attacks where an external identity provider might verify an email without primary user consent.

---

## 5. Transactional Email Subsystem

The email subsystem is isolated under `backend/services/email/` and adheres to the Dependency Inversion Principle:

- **`BaseEmailProvider`**: Abstract interface defining `send_email(to, subject, html_content, text_content)`.
- **`SMTPEmailProvider`**: Asynchronous production delivery using `aiosmtplib`.
  - Mutually exclusive TLS (`SMTP_USE_TLS=True`) vs STARTTLS (`SMTP_USE_STARTTLS=True`).
  - Configurable timeouts (`SMTP_TIMEOUT_SECONDS`, default 15s).
  - Robust exception classification (`EmailDeliveryError`, `EmailConfigurationError`).
  - Delivery failures fail closed: undelivered challenges are invalidated to prevent orphaned cooldown states, and HTTP 503 is returned without leaking credentials.
- **`AppsScriptEmailProvider`** (`EMAIL_PROVIDER=apps_script`): signed HTTPS delivery for hosts that block SMTP. See [the mailer](deployment/apps-script-otp-mailer/README.md).

- **`FakeEmailProvider`**: In-memory test provider.
  - Stores all outbox messages with timestamps for deterministic test verification.
  - Strictly prohibited in production environments (`APP_ENV=production`), raising `EmailConfigurationError` if initialized.
- **Templates**: Semantic HTML and plain-text templates with strict character escaping (`html.escape`) to prevent template injection.

### 5.1. Operational Configuration Status
- **Development/Test**: When `SMTP_HOST` is unset and `APP_ENV != production`, the application uses `FakeEmailProvider` for automated testing.
- **Production**: Requires explicit SMTP configuration. Production environments fail closed if SMTP settings are missing:
  ```env
  SMTP_HOST=smtp.sendgrid.net # or smtp.mailgun.org, etc.
  SMTP_PORT=587
  SMTP_USERNAME=apikey
  SMTP_PASSWORD=your-secret-smtp-password
  SMTP_USE_STARTTLS=true
  SMTP_USE_TLS=false
  SMTP_FROM_EMAIL=noreply@yourdomain.com
  SMTP_FROM_NAME="DataLens Analytics"
  ```

---

## 6. REST API Specification

All authentication routes are mounted at `/auth` (and mirrored at `/api/auth` for compatibility):

| Endpoint | Method | Body / Params | Success | Description |
| :--- | :--- | :--- | :--- | :--- |
| `/auth/signup` | `POST` | `{ email, password, full_name? }` | `201 Created` | Registers account, hashes password via Argon2id, generates OTP, sends verification email. |
| `/auth/verify-email` | `POST` | `{ email, code }` | `200 OK` | Verifies 6-digit OTP digest, marks `is_verified=True`, issues access token + session cookie. |
| `/auth/resend-verification`| `POST` | `{ email }` | `200 OK` | Re-generates OTP subject to 60s cooldown. Returns 200 regardless of account existence. |
| `/auth/signin` | `POST` | `{ email, password }` | `200 OK` | Validates credentials, issues JWT access token + refresh token cookie. |
| `/auth/refresh` | `POST` | Cookie: `datalens_refresh_token` | `200 OK` | Rotates refresh token session, issues new JWT access token + updated cookie. |
| `/auth/me` | `GET` | Header: `Authorization: Bearer <JWT>` | `200 OK` | Returns authenticated user profile (`id`, `email`, `role`, `is_verified`, etc.). |
| `/auth/forgot-password` | `POST` | `{ email }` | `200 OK` | Sends password reset OTP if user exists. Always returns 200 to prevent user enumeration. |
| `/auth/reset-password` | `POST` | `{ email, code, new_password }` | `200 OK` | Verifies reset OTP, updates Argon2id password hash, revokes all existing sessions. |
| `/auth/logout` | `POST` | Cookie: `datalens_refresh_token` | `200 OK` | Revokes current session from database, clears cookie. |
| `/auth/logout-all` | `POST` | Header: `Authorization: Bearer <JWT>` | `200 OK` | Revokes all active database sessions for the authenticated user, clears cookie. |
| `/auth/google` | `POST` | `{ id_token }` | `200 OK` | Authenticates via Google ID token following strict account linking rules. |

### 6.1. User Settings API (WP 4.3)

Mounted at `/settings` (mirrored at `/api/settings`). All endpoints require a Bearer JWT for an **active, verified** user (`get_current_verified_user`): missing/invalid token → `401`; deactivated or unverified → `403`. The target account is always the authenticated principal; no user-id parameter exists, and unknown query parameters are ignored.

| Endpoint | Method | Body | Success | Description |
| :--- | :--- | :--- | :--- | :--- |
| `/settings/profile` | `GET` | – | `200` | Allowlisted profile: `id, email, full_name, role, is_active, is_verified, created_at, has_local_password, linked_accounts[{provider, linked_at}]`. Never returns password hashes, provider account IDs, tokens, or session data. |
| `/settings/profile` | `PATCH` | `{ full_name }` | `200` | Updates display name only. Trimmed, internal whitespace collapsed, 1–100 chars, control characters rejected. Any other field (`email`, `role`, `is_active`, `is_verified`, `password_hash`, …) → `422` (`extra="forbid"`). |
| `/settings/change-password` | `POST` | `{ current_password, new_password }` | `200` | Verifies current password (Argon2id), rejects reuse, stores a new Argon2id hash, revokes all refresh sessions, records `user.password_change` audit event, clears refresh cookie. |

`change-password` responses: `400` incorrect current password or new password equal to current; `409` Google-only account with no local password (no verification is attempted; no password or provider change is made); `422` new password outside 8–128 characters (same policy as signup/reset), extra fields, or oversized input; `500` if the transaction (including the audit record) fails, in which case the password change and session revocation are rolled back.

**Session policy**: follows the `/auth/reset-password` policy — a password change revokes **all** active refresh sessions of that user. Already-issued JWT access tokens remain valid until their short TTL expires (stateless JWTs; unchanged behaviour). **Audit metadata** contains only `method` and the count of revoked sessions — never password material.

---

### 6.2. Administrative RBAC & Operations API (WP 4.2)

Mounted at `/admin` (mirrored at `/api/admin`). All endpoints require an **active, verified** user with `role="admin"` (`require_admin` dependency): unauthenticated → `401`; non-admin user → `403 Forbidden` (`Administrative privileges required.`); deactivated or unverified admin → `403`. Client-supplied JWT claims cannot override the live database persisted role (`execution_options(populate_existing=True)`).

| Endpoint | Method | Query / Body | Success | Description |
| :--- | :--- | :--- | :--- | :--- |
| `/admin/users` | `GET` | `page, page_size, search, role, is_active` | `200` | Paginated user directory with allowlisted metadata (`total, page, page_size, total_pages, items`). Never leaks password hashes or provider credentials. |
| `/admin/users/{user_id}/status` | `PATCH` | `{ "is_active": bool }` | `200` | Activates or deactivates user accounts. Guarded against self-deactivation (`400`) and deactivation of the last active administrator (`400` with `SELECT ... FOR UPDATE`). Logs `admin.user_status_change`. |
| `/admin/users/{user_id}/role` | `PATCH` | `{ "role": "user" \| "admin" }` | `200` | Promotes or demotes user roles. Guarded against self-demotion (`400`) and demotion of the last active administrator (`400` with `SELECT ... FOR UPDATE`). Logs `admin.user_role_change`. |
| `/admin/metrics` | `GET` | – | `200` | Aggregated platform telemetry (`total_users, active_users, verified_users, total_datasets, total_storage_bytes, database_health`). Preserves tenant privacy: zero tenant dataset names or contents exposed. |
| `/admin/audit-logs` | `GET` | `page, page_size, action, entity_type, user_id` | `200` | Paginated immutable security audit trail with auto-redacted details. Strictly read-only (`POST/PUT/PATCH/DELETE` return `405 Method Not Allowed`). |

---

### 6.3. CLI First-Admin Bootstrapper (WP 4.4)

Command: `python -m cli.create_admin [OPTIONS]` (executed from `backend/`).

Provides secure, audited initialization of the first system administrator without manual raw SQL execution or direct database mutations:
- **Promotion Mode**: `python -m cli.create_admin --email user@example.com` promotes an existing user to `role="admin"`, sets `is_active=True` and `is_verified=True`, preserves existing Argon2id password hash, and records an `admin.cli_bootstrap` audit log.
- **Creation Mode**: `python -m cli.create_admin --email admin@example.com --password "SecurePass123!" --full-name "Platform Admin"` creates a new verified administrator with an Argon2id hash.
- **Simulation**: `--dry-run` flag performs full syntax validation and database execution within a transaction, then safely rolls back without persisting changes.
- **Atomic Integrity**: If `audit_service.log_event` fails, the transaction is rolled back completely.

---

## 7. Frontend Integration Architecture

### 7.1. Routing Hierarchy (`react-router-dom` v6)
- `/login` - Sign-in page with email/password and Google Sign-In button.
- `/signup` - Registration with live password requirements and validation.
- `/verify-email` - 6-digit auto-advancing OTP input with paste support and cooldown timer.
- `/forgot-password` - Clean, non-enumerating email submission.
- `/reset-password` - Password reset form accepting OTP and new password.
- `/app` - **Protected workspace** housing DataLens file upload, data analytics, visualization, and chatbot.
- `/settings` - **Protected user settings** (`SettingsPage`) for display name updates, provider linking visibility, Argon2id password rotation, and global session revocation.
- `/admin` - **Role-guarded administration portal** (`AdminRoute` + `AdminDashboard`) for user directory management, RBAC promotion/demotion, platform telemetry KPIs, and immutable security audit log inspection.
- `/` - Root route redirecting authenticated users to `/app` and unauthenticated users to `/login`.

### 7.2. State & Token Management (`AuthContext` & `apiClient`)
- **In-Memory Storage**: JWT access token is stored exclusively in React memory (`AuthContext`), preventing XSS exfiltration from `localStorage` or `sessionStorage`.
- **Silent Refresh on Boot**: On initial page load, `AuthContext` calls `/auth/refresh` once. If a valid `datalens_refresh_token` cookie is present, the user session is seamlessly restored without prompting for re-login.
- **Proactive Token Refresh**: A client timer triggers a silent refresh 30 seconds before access token expiry.
- **Concurrency & Loop Prevention**: Axios response interceptor intercepts HTTP 401s. It buffers concurrent outgoing requests into a queue, triggers a single `/auth/refresh` request, replays all queued requests with the new token on success, or redirects to `/login` if the refresh token is expired or invalid.
- **Profile Synchronization**: `updateUser` updates the in-memory React user state after `PATCH /settings/profile`.
- **Global Session Revocation**: `logoutAll` calls `POST /auth/logout-all`, clears local session state, and redirects to `/login`.

---

## 8. Remaining Limitations & Phase 05 Boundary

Phase 04 (Role-Based Access Control, User Settings & Administrative Dashboard) is **fully completed and verified**:
- WP 4.1 (`AuditService`): Complete.
- WP 4.2 (`Admin RBAC & Administrative API`): Complete.
- WP 4.3 (`User Settings API`): Complete.
- WP 4.4 (`CLI First-Admin Bootstrapper`): Complete.
- WP 4.5 (`Frontend User Settings Page`): Complete.
- WP 4.6 (`Frontend Admin Portal & Route Guard`): Complete.

### Phase 05 Next Steps (Out of Scope for Phase 04):
1. **Interactive Report Generation & Pinning**: Exporting analytical dashboards and pinned AI insight summaries.
2. **Multi-Dataset Navigator**: Switching between multiple uploaded datasets within a tenant workspace.
3. **Advanced Dataset Profiler Service**: Automated anomaly detection, statistical distribution profiling, and data quality scoring.

"""Central application configuration loaded from environment variables.

All tuneable values live here.  Import ``settings`` from this module
everywhere instead of calling ``os.getenv`` directly throughout the codebase.

Environment variables are read in this precedence order:
  1. Real environment (set by Docker / Vercel / system)
  2. Repository root ``.env`` file (local development)
  3. ``backend/.env`` file (local development)
  4. Hard-coded defaults below

A variable that is present but empty counts as set, so lower levels do not fill it.
Every backend ``_load_dotenv`` caller must keep this order: the first file loaded wins.

Security-sensitive variables (API keys) are *never* given defaults.
"""

import os
from pathlib import Path
from typing import List, Optional

VALID_APP_ENVS = frozenset({"development", "test", "production"})
NON_PRODUCTION_APP_ENVS = frozenset({"development", "test"})


# ---------------------------------------------------------------------------
# .env loader (lightweight — avoids a hard python-dotenv dependency)
# ---------------------------------------------------------------------------

def _load_dotenv(env_path: Path) -> None:
    """Load variables from a .env file into os.environ if not already set."""
    if not env_path.is_file():
        return
    with env_path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv(Path(__file__).resolve().parent.parent / ".env")
_load_dotenv(Path(__file__).resolve().parent / ".env")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _env_list(key: str, default: str) -> List[str]:
    """Read a comma-separated environment variable into a list of strings, stripping quotes and trailing slashes."""
    raw = os.getenv(key, default)
    origins: List[str] = []
    for item in raw.split(","):
        cleaned = item.strip().strip('"').strip("'")
        if not cleaned:
            continue
        no_slash = cleaned.rstrip("/")
        if no_slash and no_slash not in origins:
            origins.append(no_slash)
        if cleaned != no_slash and cleaned not in origins:
            origins.append(cleaned)
    return origins


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class _Settings:
    """Immutable settings bag. All values are resolved at import time."""

    # --- AI / Google ---
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    ai_model: str = os.getenv("AI_MODEL", "gemini-3.5-flash-lite")

    @property
    def ai_api_url(self) -> str:
        override = os.getenv("AI_API_URL")
        if override:
            return override
        return f"https://generativelanguage.googleapis.com/v1beta/models/{self.ai_model}:generateContent"

    # --- Vector database ---
    vector_store_backend: str = os.getenv("VECTOR_STORE_BACKEND", "chroma").strip().lower()
    chroma_persist_dir: str = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

    # --- Dataset storage engine ---
    storage_engine: str = os.getenv("STORAGE_ENGINE", "memory").lower()
    dataset_storage_dir: str = os.getenv("DATASET_STORAGE_DIR", "./dataset_storage")

    # --- Supabase Storage (zero-cost persistent dataset storage on Render Free) ---
    supabase_url: str = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_service_role_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    supabase_storage_bucket: str = os.getenv("SUPABASE_STORAGE_BUCKET", "datalens-datasets").strip()
    supabase_storage_timeout_seconds: float = float(os.getenv("SUPABASE_STORAGE_TIMEOUT_SECONDS", "30.0"))
    supabase_storage_cache_items: int = int(os.getenv("SUPABASE_STORAGE_CACHE_ITEMS", "4"))

    # --- ML Model artifact storage engine ---
    model_storage_dir: str = os.getenv("MODEL_STORAGE_DIR", "./model_storage")

    # --- ML Reconciler Worker ---
    reconciler_enabled: bool = os.getenv("RECONCILER_ENABLED", "true").lower() in ("true", "1", "yes")
    reconciler_interval_seconds: float = float(os.getenv("RECONCILER_INTERVAL_SECONDS", "60.0"))
    reconciler_max_datasets_per_cycle: int = int(os.getenv("RECONCILER_MAX_DATASETS_PER_CYCLE", "50"))
    reconciler_max_artifacts_per_cycle: int = int(os.getenv("RECONCILER_MAX_ARTIFACTS_PER_CYCLE", "200"))
    reconciler_max_retries: int = int(os.getenv("RECONCILER_MAX_RETRIES", "5"))
    reconciler_retry_base_backoff_seconds: float = float(
        os.getenv("RECONCILER_RETRY_BASE_BACKOFF_SECONDS", "1.0")
    )
    reconciler_retry_max_backoff_seconds: float = float(
        os.getenv("RECONCILER_RETRY_MAX_BACKOFF_SECONDS", "60.0")
    )
    reconciler_min_artifact_age_seconds: float = float(
        os.getenv("RECONCILER_MIN_ARTIFACT_AGE_SECONDS", "0.0")
    )
    reconciler_shutdown_timeout_seconds: float = float(
        os.getenv("RECONCILER_SHUTDOWN_TIMEOUT_SECONDS", "10.0")
    )

    # --- Upload limits ---
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_MB", "50")) * 1024 * 1024
    upload_preview_limit: int = int(os.getenv("UPLOAD_PREVIEW_LIMIT", "100"))

    # --- Filter response limits ---
    max_filter_limit: int = int(os.getenv("MAX_FILTER_LIMIT", "50000"))

    # --- Dataset context cache ---
    dataset_context_cache_size: int = int(os.getenv("DATASET_CONTEXT_CACHE_SIZE", "100"))

    # --- CORS ---
    # Comma-separated list.  Use "*" only during local dev; set explicit
    # origins in production via CORS_ORIGINS or CORS_ALLOWED_ORIGINS env var.
    cors_origins: List[str] = _env_list("CORS_ORIGINS", os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173"))
    cors_allow_credentials: bool = os.getenv("CORS_ALLOW_CREDENTIALS", "false" if "*" in _env_list("CORS_ORIGINS", "") else "true").lower() == "true"

    def __init__(self):
        # Validate explicitly configured APP_ENV immediately so invalid or empty
        # values never silently fall back to development behavior.
        if self._raw_app_env is not None:
            if not self.app_env or self.app_env not in VALID_APP_ENVS:
                raise ValueError(
                    "Invalid APP_ENV configuration. Allowed values are: development, test, production."
                )

        # Validate CORS in production
        if self.is_production and "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origins (*) are not permitted in production.")
        if self.cors_allow_credentials and "*" in self.cors_origins:
            raise ValueError("CORS credentials are not permitted with wildcard origins.")

    # --- Rate limiting ---
    # Uses slowapi token-bucket semantics: N requests per window per IP.
    rate_limit_upload: str = os.getenv("RATE_LIMIT_UPLOAD", "10/minute")
    rate_limit_chat: str = os.getenv("RATE_LIMIT_CHAT", "30/minute")
    rate_limit_filter: str = os.getenv("RATE_LIMIT_FILTER", "120/minute")
    rate_limit_default: str = os.getenv("RATE_LIMIT_DEFAULT", "60/minute")

    # --- Proxy / Trusted IPs ---
    # Comma-separated list of trusted reverse proxy IP addresses.
    # When empty (default), forwarding headers (X-Forwarded-For, X-Real-IP) are untrusted
    # to prevent IP spoofing attacks and rate limit bypasses.
    trusted_proxies: List[str] = _env_list("TRUSTED_PROXIES", "")

    # --- Logging ---
    log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()
    log_format: str = os.getenv("LOG_FORMAT", "json")   # "json" | "text"

    # --- App metadata ---
    _raw_app_env: Optional[str] = os.getenv("APP_ENV")
    app_env: str = _raw_app_env.strip().lower() if _raw_app_env is not None else ""

    @property
    def is_production(self) -> bool:
        """Fail-closed production check.

        Only explicit 'development' or 'test' disables production protections;
        missing, empty, or invalid APP_ENV values never silently select development.
        """
        return self.app_env.strip().lower() not in NON_PRODUCTION_APP_ENVS


settings = _Settings()

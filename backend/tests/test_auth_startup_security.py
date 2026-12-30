"""Security regression tests for fail-closed production startup validation.

Verifies:
- Production startup fails closed when JWT_SECRET_KEY or OTP_HMAC_SECRET is missing,
  empty, whitespace-padded, a known insecure default, a template placeholder,
  insufficiently strong, or duplicated across both settings.
- Error messages identify offending variable names and never leak secret values.
- Missing, empty, or invalid APP_ENV never silently selects development behavior.
- Explicit APP_ENV=development and APP_ENV=test preserve safe local/test startup.
- FastAPI lifespan validates configuration before accepting requests.
- Secret rotation lifecycle isolation between JWT access tokens, refresh tokens, and OTPs.
"""

from __future__ import annotations

import base64
import importlib.util
import os
import secrets
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from unittest import mock

import pytest

from core.auth.config import (
    AuthConfigurationError,
    AuthSettings,
    _DEV_FALLBACK_JWT_SECRET,
    _DEV_FALLBACK_OTP_HMAC_SECRET,
    validate_app_env,
    validate_auth_configuration,
    validate_production_secret,
)
from core.auth.security import (
    InvalidTokenError,
    compute_otp_hash,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_otp_code,
)
from services.email.config import EmailSettings

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _strong_jwt_secret() -> str:
    return secrets.token_urlsafe(32)


def _strong_otp_secret() -> str:
    return secrets.token_hex(32)


def _run_startup_probe(env_overrides: dict[str, str | None], *, hit_health: bool = False) -> subprocess.CompletedProcess[str]:
    """Run FastAPI startup (import + TestClient lifespan) in a clean subprocess with controlled env."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "SYSTEMDRIVE": os.environ.get("SYSTEMDRIVE", "C:"),
        "PROGRAMDATA": os.environ.get("PROGRAMDATA", ""),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
        "HOMEDRIVE": os.environ.get("HOMEDRIVE", ""),
        "HOMEPATH": os.environ.get("HOMEPATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "TEMP": os.environ.get("TEMP", ""),
        "TMP": os.environ.get("TMP", ""),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(BACKEND_DIR),
        # Hermetic DB isolation: empty string counts as set in _load_dotenv so no
        # real repo .env DATABASE_URL can ever be loaded or connected during probes.
        "DATABASE_URL": "",
    }
    for key, val in env_overrides.items():
        if val is not None:
            env[key] = val

    script = """
import json
from pathlib import Path
import sys

# Ensure startup probes remain 100% hermetic even when a developer's real root
# .env or backend/.env file exists in the repository checkout.
_orig_is_file = Path.is_file
def _hermetic_is_file(self):
    if self.name == ".env":
        return False
    return _orig_is_file(self)
Path.is_file = _hermetic_is_file

from fastapi.testclient import TestClient

try:
    import app as app_mod
    with TestClient(app_mod.app) as client:
        if __HIT_HEALTH__:
            health = client.get("/health")
            docs = client.get("/docs")
            print("PROBE_RESULT:" + json.dumps({
                "started": True,
                "health_status": health.status_code,
                "docs_status": docs.status_code,
                "app_env": app_mod.settings.app_env,
                "is_production": app_mod.settings.is_production,
                "cookie_secure": app_mod.auth_settings.cookie_secure,
                "cookie_samesite": app_mod.auth_settings.cookie_samesite,
            }))
        else:
            print("PROBE_RESULT:" + json.dumps({"started": True}))
except BaseException as exc:
    print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
    sys.exit(1)
""".replace("__HIT_HEALTH__", "True" if hit_health else "False")

    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


# ---------------------------------------------------------------------------
# 1. Missing, Empty, and Whitespace-Padded Secrets
# ---------------------------------------------------------------------------

def test_production_rejects_missing_jwt_secret():
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=None,
            otp_hmac_secret=_strong_otp_secret(),
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "missing" in msg.lower()
    assert "OTP_HMAC_SECRET" not in msg


def test_production_rejects_missing_otp_secret():
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=_strong_jwt_secret(),
            otp_hmac_secret=None,
        )
    msg = str(exc_info.value)
    assert "OTP_HMAC_SECRET" in msg
    assert "missing" in msg.lower()
    assert "JWT_SECRET_KEY" not in msg


def test_production_reports_both_missing_secrets_together():
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=None,
            otp_hmac_secret=None,
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "OTP_HMAC_SECRET" in msg


@pytest.mark.parametrize("bad_value", ["", "   ", "\t\n"])
def test_production_rejects_empty_or_whitespace_secrets(bad_value: str):
    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        validate_production_secret("JWT_SECRET_KEY", bad_value)
    with pytest.raises(AuthConfigurationError, match="OTP_HMAC_SECRET"):
        validate_production_secret("OTP_HMAC_SECRET", bad_value)


def test_production_rejects_leading_or_trailing_whitespace_without_leaking_value():
    sentinel = f" {secrets.token_urlsafe(32)} "
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_production_secret("JWT_SECRET_KEY", sentinel)
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "whitespace" in msg.lower()
    assert sentinel.strip() not in msg


# ---------------------------------------------------------------------------
# 2. Hardcoded Defaults & Template Placeholders
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "placeholder",
    [
        _DEV_FALLBACK_JWT_SECRET,
        _DEV_FALLBACK_OTP_HMAC_SECRET,
        _DEV_FALLBACK_JWT_SECRET.upper(),
        "replace-with-cryptographically-random-secret",
        "replace-with-separate-cryptographically-random-secret",
        "changeme-please-change-me-in-production-987654",
        "your-secret-key-for-datalens-production-deploy-01",
        "example-secret-value-for-production-deployment-99",
        "default-secret-should-never-be-accepted-in-prod-1",
        "my-super-secret-password-that-looks-long-enough-1",
        "dummy-secret-token-for-local-testing-only-123456",
        "<replace-with-real-jwt-signing-secret-256-bits!>",
        "replace with cryptographically random secret",
        "your.secret.key.for.production.deployment.now",
        "change/me/before/production/deployment/123456",
    ],
)
def test_production_rejects_known_defaults_and_placeholders_without_leaking(placeholder: str):
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_production_secret("JWT_SECRET_KEY", placeholder)
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert placeholder not in msg
    assert placeholder.lower() not in msg.lower() or len(placeholder) < 12


def test_env_example_placeholder_secrets_are_rejected_in_production():
    """Copying backend/.env.example verbatim into production must fail closed."""
    env_example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for raw in env_example.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() in {"JWT_SECRET_KEY", "OTP_HMAC_SECRET"}:
            values[k.strip()] = v.strip()

    assert set(values) == {"JWT_SECRET_KEY", "OTP_HMAC_SECRET"}
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=values["JWT_SECRET_KEY"],
            otp_hmac_secret=values["OTP_HMAC_SECRET"],
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "OTP_HMAC_SECRET" in msg
    assert values["JWT_SECRET_KEY"] not in msg
    assert values["OTP_HMAC_SECRET"] not in msg


# ---------------------------------------------------------------------------
# 3. Weak / Low-Entropy / Short Secrets
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "weak_secret",
    [
        "short-key-123",
        "Ab1!Cd2@Ef3#Gh4$Ij5%Kl6^Mn7&Op8",  # 31 chars (just below 32)
        secrets.token_hex(16),  # 32-char hex = only 128 bits (< 64 hex chars)
        str(uuid.uuid4()),  # 122-bit UUIDv4 with hyphens (< 64 hex chars)
        "a" * 64,  # 1 unique char
        "ab" * 32,  # periodic, 2 unique chars
        "0123456789abcdef" * 4,  # periodic repeated 16-char pattern
        "Q9wE8rT7" * 5,  # periodic repeated 8-char pattern
        "1234567890" * 4 + "X",  # low unique diversity + sequential run
        "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",  # sequential ASCII
        "zyxwvutsrqponmlkjihgfedcba9876543210",  # descending sequential ASCII
        "aaaaaaaaaaaaaaaaaaaaaaaaaaBcDeFgHi",  # low Shannon entropy despite >=10 unique chars
    ],
)
def test_production_rejects_weak_secrets_without_leaking(weak_secret: str):
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_production_secret("OTP_HMAC_SECRET", weak_secret)
    msg = str(exc_info.value)
    assert "OTP_HMAC_SECRET" in msg
    assert weak_secret not in msg


# ---------------------------------------------------------------------------
# 4. Duplicate / Shared Secret Rejection
# ---------------------------------------------------------------------------

def test_production_rejects_identical_jwt_and_otp_secrets_without_leaking():
    shared = secrets.token_urlsafe(32)
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=shared,
            otp_hmac_secret=shared,
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "OTP_HMAC_SECRET" in msg
    assert "distinct" in msg.lower()
    assert shared not in msg


# ---------------------------------------------------------------------------
# 5. Valid Independent Strong Secrets & Repr Redaction
# ---------------------------------------------------------------------------

def test_production_accepts_independent_cryptographically_strong_secrets():
    candidates = [
        (secrets.token_urlsafe(32), secrets.token_urlsafe(32)),
        (secrets.token_hex(32), secrets.token_hex(32)),
        (
            base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
            secrets.token_urlsafe(48),
        ),
    ]
    for jwt_secret, otp_secret in candidates:
        assert (
            validate_auth_configuration(
                app_env="production",
                jwt_secret_key=jwt_secret,
                otp_hmac_secret=otp_secret,
            )
            == "production"
        )


def test_production_rejects_case_only_duplicate_hex_secrets_without_leaking():
    shared_lower = secrets.token_hex(32)
    shared_upper = shared_lower.upper()
    with pytest.raises(AuthConfigurationError) as exc_info:
        validate_auth_configuration(
            app_env="production",
            jwt_secret_key=shared_lower,
            otp_hmac_secret=shared_upper,
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "OTP_HMAC_SECRET" in msg
    assert shared_lower not in msg
    assert shared_upper not in msg


def test_auth_settings_repr_and_serialization_never_expose_secrets(monkeypatch):
    jwt_secret = _strong_jwt_secret()
    otp_secret = _strong_otp_secret()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", jwt_secret)
    monkeypatch.setenv("OTP_HMAC_SECRET", otp_secret)

    cfg = AuthSettings()
    rendered = repr(cfg)
    dumped = cfg.model_dump()
    dumped_json = cfg.model_dump_json()
    assert jwt_secret not in rendered
    assert otp_secret not in rendered
    assert "jwt_secret_key" not in dumped
    assert "otp_hmac_secret" not in dumped
    assert jwt_secret not in dumped_json
    assert otp_secret not in dumped_json
    assert cfg.cookie_secure is True
    assert cfg.cookie_samesite == "none"


def test_empty_cookie_env_vars_do_not_downgrade_production_defaults(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", _strong_jwt_secret())
    monkeypatch.setenv("OTP_HMAC_SECRET", _strong_otp_secret())
    monkeypatch.setenv("COOKIE_SECURE", "")
    monkeypatch.setenv("COOKIE_SAMESITE", "")

    cfg = AuthSettings()
    assert cfg.cookie_secure is True
    assert cfg.cookie_samesite == "none"


def test_auth_settings_explicit_weak_args_fail_closed_when_app_env_unset(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("OTP_HMAC_SECRET", raising=False)

    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        AuthSettings(jwt_secret_key="weak", otp_hmac_secret="weak")


def test_auth_settings_in_production_never_falls_back_to_hardcoded_defaults(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("OTP_HMAC_SECRET", raising=False)

    with pytest.raises(AuthConfigurationError) as exc_info:
        AuthSettings()
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "OTP_HMAC_SECRET" in msg
    assert _DEV_FALLBACK_JWT_SECRET not in msg
    assert _DEV_FALLBACK_OTP_HMAC_SECRET not in msg


# ---------------------------------------------------------------------------
# 6. APP_ENV Fail-Closed Enforcement (Missing, Empty, Invalid)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_env",
    [None, "", "   ", "prod", "prd", "staging", "dev", "local", "production # comment"],
)
def test_validate_app_env_fails_closed_on_missing_or_invalid(bad_env):
    with pytest.raises(AuthConfigurationError, match="APP_ENV"):
        validate_app_env(bad_env)


@pytest.mark.parametrize("good_env,expected", [
    ("development", "development"),
    ("DEVELOPMENT", "development"),
    (" test ", "test"),
    ("production", "production"),
    ("PRODUCTION", "production"),
])
def test_validate_app_env_accepts_explicit_supported_values(good_env: str, expected: str):
    assert validate_app_env(good_env) == expected


def test_unset_app_env_is_fail_closed_across_config_auth_and_email(tmp_path):
    """When APP_ENV is unset, modules never fall back to development defaults or hardcoded secrets."""
    # Isolated config.py with empty env
    cfg_copy = tmp_path / "backend" / "config.py"
    cfg_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BACKEND_DIR / "config.py", cfg_copy)

    auth_copy = tmp_path / "backend" / "core" / "auth" / "config.py"
    auth_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BACKEND_DIR / "core" / "auth" / "config.py", auth_copy)

    with mock.patch.dict(os.environ, {}, clear=True):
        cfg_spec = importlib.util.spec_from_file_location("isolated_cfg_unset", cfg_copy)
        cfg_mod = importlib.util.module_from_spec(cfg_spec)
        cfg_spec.loader.exec_module(cfg_mod)
        assert cfg_mod.settings.app_env == ""
        assert cfg_mod.settings.is_production is True

        auth_spec = importlib.util.spec_from_file_location("isolated_auth_unset", auth_copy)
        auth_mod = importlib.util.module_from_spec(auth_spec)
        auth_spec.loader.exec_module(auth_mod)
        assert auth_mod.auth_settings.jwt_secret_key == ""
        assert auth_mod.auth_settings.otp_hmac_secret == ""
        assert auth_mod.auth_settings.cookie_secure is True
        assert auth_mod.auth_settings.cookie_samesite == "none"

        assert EmailSettings(email_provider="fake").is_configured is False


@pytest.mark.parametrize("invalid_env", ["", "   ", "prod", "staging", "production # comment"])
def test_invalid_app_env_rejected_at_config_and_auth_import(tmp_path, invalid_env: str):
    cfg_copy = tmp_path / "backend" / "config.py"
    cfg_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BACKEND_DIR / "config.py", cfg_copy)

    auth_copy = tmp_path / "backend" / "core" / "auth" / "config.py"
    auth_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BACKEND_DIR / "core" / "auth" / "config.py", auth_copy)

    with mock.patch.dict(os.environ, {"APP_ENV": invalid_env}, clear=True):
        cfg_spec = importlib.util.spec_from_file_location("isolated_cfg_invalid", cfg_copy)
        cfg_mod = importlib.util.module_from_spec(cfg_spec)
        with pytest.raises(ValueError, match="APP_ENV"):
            cfg_spec.loader.exec_module(cfg_mod)

        auth_spec = importlib.util.spec_from_file_location("isolated_auth_invalid", auth_copy)
        auth_mod = importlib.util.module_from_spec(auth_spec)
        with pytest.raises(RuntimeError, match="APP_ENV") as exc_info:
            auth_spec.loader.exec_module(auth_mod)
        assert type(exc_info.value).__name__ == "AuthConfigurationError"


def test_security_primitives_fail_closed_when_app_env_unset_or_secrets_weak(monkeypatch):
    from core.auth import config as auth_cfg_mod

    # Unset APP_ENV with weak secret cannot bypass validation on direct calls
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "jwt_secret_key", "changeme")
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "otp_hmac_secret", "changeme")

    with pytest.raises(AuthConfigurationError, match="APP_ENV"):
        create_access_token(uuid.uuid4(), "user@example.com")
    with pytest.raises(AuthConfigurationError, match="APP_ENV"):
        decode_access_token("not.a.real.jwt")
    with pytest.raises(AuthConfigurationError, match="APP_ENV"):
        compute_otp_hash(uuid.uuid4(), "email_verification", "user@example.com", "123456")

    # AuthSettings() with unset APP_ENV but explicitly supplied weak secret also fails closed
    monkeypatch.setenv("JWT_SECRET_KEY", "replace-with-cryptographically-random-secret")
    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        AuthSettings()
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    # APP_ENV=production with weak secret injected onto auth_settings also fails closed
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        create_access_token(uuid.uuid4(), "user@example.com")
    with pytest.raises(AuthConfigurationError, match="OTP_HMAC_SECRET"):
        compute_otp_hash(uuid.uuid4(), "email_verification", "user@example.com", "123456")


def test_validate_startup_config_rejects_import_time_to_startup_app_env_drift(monkeypatch):
    import app as app_mod

    monkeypatch.setattr(app_mod.settings, "app_env", "development")
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(AuthConfigurationError, match="APP_ENV"):
        app_mod.validate_startup_config()


def test_alembic_protected_db_override_fails_closed_when_app_env_missing_or_invalid():
    from tests.test_alembic_target_safety import _load_env_module

    env_mod = _load_env_module()
    url = "postgresql+asyncpg://u:SuperSecret99@localhost:5432/datalens_dev"

    for env_vars in (
        {"ALEMBIC_ALLOW_PROTECTED_DB": "true", "ALEMBIC_CONFIRM_TARGET_DB": "datalens_dev"},
        {"APP_ENV": "prod", "ALEMBIC_ALLOW_PROTECTED_DB": "true", "ALEMBIC_CONFIRM_TARGET_DB": "datalens_dev"},
        {"APP_ENV": "", "ALEMBIC_ALLOW_PROTECTED_DB": "true", "ALEMBIC_CONFIRM_TARGET_DB": "datalens_dev"},
    ):
        with pytest.raises(env_mod.AlembicTargetSafetyError, match="APP_ENV"):
            env_mod.resolve_and_validate_target(
                cfg_url=None,
                explicit_env_url=url,
                env_vars=env_vars,
            )


def test_security_primitives_refuse_empty_secrets(monkeypatch):
    from core.auth import config as auth_cfg_mod

    monkeypatch.setattr(auth_cfg_mod.auth_settings, "jwt_secret_key", "")
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "otp_hmac_secret", "")

    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        create_access_token(uuid.uuid4(), "user@example.com")

    with pytest.raises(AuthConfigurationError, match="JWT_SECRET_KEY"):
        decode_access_token("not.a.real.jwt")

    with pytest.raises(AuthConfigurationError, match="OTP_HMAC_SECRET"):
        compute_otp_hash(uuid.uuid4(), "email_verification", "user@example.com", "123456")


# ---------------------------------------------------------------------------
# 7. Real Subprocess FastAPI Startup Gate (Before Accepting Requests)
# ---------------------------------------------------------------------------

def test_fastapi_startup_fails_in_production_with_missing_secrets():
    proc = _run_startup_probe({"APP_ENV": "production"})
    assert proc.returncode != 0
    assert "JWT_SECRET_KEY" in proc.stderr
    assert "OTP_HMAC_SECRET" in proc.stderr


def test_fastapi_startup_fails_in_production_with_duplicate_secrets_without_leaking():
    shared = _strong_jwt_secret()
    proc = _run_startup_probe({
        "APP_ENV": "production",
        "JWT_SECRET_KEY": shared,
        "OTP_HMAC_SECRET": shared,
    })
    assert proc.returncode != 0
    assert "JWT_SECRET_KEY" in proc.stderr
    assert "OTP_HMAC_SECRET" in proc.stderr
    assert shared not in proc.stderr
    assert shared not in proc.stdout


def test_fastapi_startup_fails_in_production_with_weak_secret_without_leaking():
    weak = "weak-secret-12345"
    proc = _run_startup_probe({
        "APP_ENV": "production",
        "JWT_SECRET_KEY": weak,
        "OTP_HMAC_SECRET": _strong_otp_secret(),
    })
    assert proc.returncode != 0
    assert "JWT_SECRET_KEY" in proc.stderr
    assert weak not in proc.stderr


@pytest.mark.parametrize("bad_env", [None, "", "prod", "staging"])
def test_fastapi_startup_fails_when_app_env_missing_or_invalid(bad_env):
    proc = _run_startup_probe({
        "APP_ENV": bad_env,
        "JWT_SECRET_KEY": _strong_jwt_secret(),
        "OTP_HMAC_SECRET": _strong_otp_secret(),
    })
    assert proc.returncode != 0
    assert "APP_ENV" in proc.stderr


def test_fastapi_startup_succeeds_in_production_with_strong_independent_secrets():
    import json

    proc = _run_startup_probe(
        {
            "APP_ENV": "production",
            "JWT_SECRET_KEY": _strong_jwt_secret(),
            "OTP_HMAC_SECRET": _strong_otp_secret(),
        },
        hit_health=True,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    probe_lines = [line for line in proc.stdout.splitlines() if line.startswith("PROBE_RESULT:")]
    assert probe_lines, f"Missing PROBE_RESULT in stdout={proc.stdout}\nstderr={proc.stderr}"
    data = json.loads(probe_lines[-1].removeprefix("PROBE_RESULT:"))
    assert data["started"] is True
    assert data["health_status"] == 200
    assert data["docs_status"] == 404
    assert data["app_env"] == "production"
    assert data["is_production"] is True
    assert data["cookie_secure"] is True
    assert data["cookie_samesite"] == "none"


@pytest.mark.parametrize("non_prod_env", ["development", "test"])
def test_fastapi_startup_succeeds_in_explicit_development_and_test_without_prod_secrets(non_prod_env: str):
    import json

    proc = _run_startup_probe({"APP_ENV": non_prod_env}, hit_health=True)
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    probe_lines = [line for line in proc.stdout.splitlines() if line.startswith("PROBE_RESULT:")]
    assert probe_lines, f"Missing PROBE_RESULT in stdout={proc.stdout}\nstderr={proc.stderr}"
    data = json.loads(probe_lines[-1].removeprefix("PROBE_RESULT:"))
    assert data["started"] is True
    assert data["health_status"] == 200
    assert data["docs_status"] == 200
    assert data["app_env"] == non_prod_env
    assert data["is_production"] is False
    assert data["cookie_secure"] is False
    assert data["cookie_samesite"] == "lax"


# ---------------------------------------------------------------------------
# 8. Secret Rotation Lifecycle Isolation
# ---------------------------------------------------------------------------

def test_secret_rotation_lifecycle_isolation(monkeypatch):
    """Verify exact blast radius of rotating JWT_SECRET_KEY vs OTP_HMAC_SECRET."""
    from core.auth import config as auth_cfg_mod

    jwt_v1 = _strong_jwt_secret()
    jwt_v2 = _strong_jwt_secret()
    otp_v1 = _strong_otp_secret()
    otp_v2 = _strong_otp_secret()

    user_id = uuid.uuid4()
    challenge_id = uuid.uuid4()
    email = "rotation@example.com"
    otp_code = "482910"

    monkeypatch.setattr(auth_cfg_mod.auth_settings, "jwt_secret_key", jwt_v1)
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "otp_hmac_secret", otp_v1)

    token_v1 = create_access_token(user_id, email)
    otp_hash_v1 = compute_otp_hash(challenge_id, "email_verification", email, otp_code)
    raw_refresh = generate_refresh_token()
    refresh_hash = hash_refresh_token(raw_refresh)

    # Before rotation: all artifacts verify
    assert decode_access_token(token_v1)["sub"] == str(user_id)
    assert verify_otp_code(challenge_id, "email_verification", email, otp_code, otp_hash_v1) is True
    assert hash_refresh_token(raw_refresh) == refresh_hash

    # Rotate JWT_SECRET_KEY only: prior access tokens fail; OTPs and refresh token hashes stay valid
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "jwt_secret_key", jwt_v2)
    with pytest.raises(InvalidTokenError):
        decode_access_token(token_v1)
    assert verify_otp_code(challenge_id, "email_verification", email, otp_code, otp_hash_v1) is True
    assert hash_refresh_token(raw_refresh) == refresh_hash

    # Newly issued access token under jwt_v2 works
    token_v2 = create_access_token(user_id, email)
    assert decode_access_token(token_v2)["sub"] == str(user_id)

    # Rotate OTP_HMAC_SECRET only: prior OTP hashes fail; JWT access tokens and refresh hashes stay valid
    monkeypatch.setattr(auth_cfg_mod.auth_settings, "otp_hmac_secret", otp_v2)
    assert verify_otp_code(challenge_id, "email_verification", email, otp_code, otp_hash_v1) is False
    assert decode_access_token(token_v2)["sub"] == str(user_id)
    assert hash_refresh_token(raw_refresh) == refresh_hash

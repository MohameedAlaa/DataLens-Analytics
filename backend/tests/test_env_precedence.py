"""Environment precedence: process env > root `.env` > `backend/.env` > code defaults.

Every loader module is executed from a copy inside a temporary tree, so no real `.env` is read.
"""

import importlib.util
import os
import shutil
from pathlib import Path
from unittest import mock

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent

# loader module, variable, how to read the resolved value, code default
LOADERS = [
    ("config.py", "AI_MODEL", lambda m: m.settings.ai_model, "gemini-3.5-flash-lite"),
    ("db/config.py", "DATABASE_URL", lambda m: m.db_settings.raw_url, None),
    ("core/auth/config.py", "JWT_ISSUER", lambda m: m.auth_settings.jwt_issuer, "datalens-api"),
    ("services/email/config.py", "SMTP_FROM_NAME", lambda m: m.get_email_settings().smtp_from_name, "DataLens Analytics"),
]


@pytest.fixture(params=LOADERS, ids=[loader[0] for loader in LOADERS])
def resolve(request, tmp_path):
    """Return resolve(process=, root=, backend=) -> value; None leaves that source out."""
    rel, var, read, default = request.param

    def _resolve(process=None, root=None, backend=None):
        module_path = tmp_path / "backend" / rel
        module_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BACKEND_DIR / rel, module_path)
        for path, value in ((tmp_path / ".env", root), (tmp_path / "backend" / ".env", backend)):
            if value is not None:
                path.write_text(f"{var}={value}\n", encoding="utf-8")
        env = {} if process is None else {var: process}
        with mock.patch.dict(os.environ, env, clear=True):
            spec = importlib.util.spec_from_file_location("isolated_env_loader", module_path)
            module = importlib.util.module_from_spec(spec)
            with mock.patch.dict("sys.modules", {spec.name: module}):
                spec.loader.exec_module(module)
                return read(module)

    _resolve.default = default
    _resolve.empty = None if var == "DATABASE_URL" else ""
    return _resolve


def test_process_env_overrides_both_files(resolve):
    assert resolve(process="from-process", root="from-root", backend="from-backend") == "from-process"


def test_root_env_wins_over_backend_env(resolve):
    assert resolve(root="from-root", backend="from-backend") == "from-root"


def test_backend_env_fills_variable_missing_from_root(resolve):
    assert resolve(backend="from-backend") == "from-backend"


def test_code_default_when_no_source_defines_variable(resolve):
    assert resolve() == resolve.default


def test_empty_process_value_counts_as_set(resolve):
    assert resolve(process="", root="from-root", backend="from-backend") == resolve.empty


def test_empty_root_value_counts_as_set(resolve):
    assert resolve(root="", backend="from-backend") == resolve.empty


def test_loaders_covers_every_dotenv_caller():
    callers = {
        path.relative_to(BACKEND_DIR).as_posix()
        for path in BACKEND_DIR.rglob("*.py")
        if not {".venv", "venv", "tests"} & set(path.relative_to(BACKEND_DIR).parts)
        and "def _load_dotenv(" in path.read_text(encoding="utf-8")
    }
    assert callers == {loader[0] for loader in LOADERS}


@pytest.mark.parametrize("template", [".env.example", "backend/.env.example"])
def test_env_templates_have_no_inline_comments(template):
    """`_load_dotenv` keeps inline comments as part of the value (e.g. APP_ENV)."""
    lines = (BACKEND_DIR.parent / template).read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if not line.startswith("#") and " #" in line] == []

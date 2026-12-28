"""Unit and contract tests for DL-GAP-08 Actionable Error Recovery Contracts."""

import pytest
from fastapi.testclient import TestClient


def test_upload_invalid_csv_structure_returns_actionable_contract(client):
    """Uploading a corrupt/unsupported file returns category='upload' with sample dataset & guidance actions."""
    # Empty file triggers ValueError in parse_dataset_bytes
    resp = client.post(
        "/api/upload",
        files={"file": ("corrupt.csv", b"", "text/csv")},
    )
    assert resp.status_code == 400
    data = resp.json()
    assert "empty" in data["detail"].lower()
    assert data["category"] == "upload"
    assert data["retryable"] is False
    assert "recovery_actions" in data
    actions = [a["action"] for a in data["recovery_actions"]]
    assert "select_file" in actions
    assert "switch_sample" in actions
    assert "format_guidance" in actions
    assert data.get("request_id") is not None


def test_upload_unsupported_extension_returns_actionable_contract(client):
    """Uploading an unsupported file format returns structured upload guidance."""
    resp = client.post(
        "/api/upload",
        files={"file": ("malicious.exe", b"MZ\x90\x00\x03\x00\x00\x00", "application/octet-stream")},
    )
    assert resp.status_code == 400
    data = resp.json()
    assert data["category"] == "upload"
    assert data["retryable"] is False
    assert any(a["action"] == "format_guidance" for a in data["recovery_actions"])


def test_validation_error_422_returns_actionable_contract(client):
    """RequestValidationError (422) returns category='validation' and action to review fields."""
    # Sending invalid body to /api/filter
    resp = client.post(
        "/api/filter",
        json={"limit": -5},  # limit ge=1
    )
    assert resp.status_code == 422
    data = resp.json()
    assert data["error"] == "validation_error"
    assert data["category"] == "validation"
    assert data["retryable"] is False
    assert any(a["action"] == "correct_input" for a in data["recovery_actions"])
    assert data.get("request_id") is not None


def test_ai_rate_limit_429_returns_retry_prompt_action(client, monkeypatch):
    """HTTP 429 returns category='ai_rate_limit', retryable=True, and retry_prompt action."""
    import app as app_module
    from api_helpers import AIRateLimitError

    # First upload a valid dataset to obtain a valid dataset_id
    up_resp = client.post(
        "/api/upload",
        files={"file": ("chat_test.csv", b"val,category\n1,A\n2,B", "text/csv")},
    )
    assert up_resp.status_code == 200
    dataset_id = up_resp.json()["dataset_id"]

    async def mock_generate_chat(*args, **kwargs):
        raise AIRateLimitError("Resource has been exhausted (e.g. check quota).")

    monkeypatch.setattr(app_module, "generate_chat_response_async", mock_generate_chat)

    resp = client.post(
        "/api/chat",
        json={
            "question": "What is the total revenue?",
            "dataset_id": dataset_id,
        },
    )
    assert resp.status_code == 429
    data = resp.json()
    assert data["category"] == "ai_rate_limit"
    assert data["retryable"] is True
    assert any(a["action"] == "retry_prompt" for a in data["recovery_actions"])
    assert "rate limit" in data["detail"].lower()


def test_ai_unavailable_503_returns_retryable_contract(client, monkeypatch):
    """HTTP 503 returns category='service_unavailable', retryable=True, and retry action."""
    import app as app_module
    from api_helpers import AIUnavailableError

    # Upload valid dataset
    up_resp = client.post(
        "/api/upload",
        files={"file": ("chat_503.csv", b"val,category\n1,A\n2,B", "text/csv")},
    )
    assert up_resp.status_code == 200
    dataset_id = up_resp.json()["dataset_id"]

    async def mock_generate_chat(*args, **kwargs):
        raise AIUnavailableError("503 Service Unavailable: Gemini overloaded.")

    monkeypatch.setattr(app_module, "generate_chat_response_async", mock_generate_chat)

    resp = client.post(
        "/api/chat",
        json={
            "question": "Tell me about this data",
            "dataset_id": dataset_id,
        },
    )
    assert resp.status_code == 503
    data = resp.json()
    assert data["category"] == "service_unavailable"
    assert data["retryable"] is True
    assert any(a["action"] == "retry_operation" for a in data["recovery_actions"])


def test_calculation_error_500_sanitizes_tracebacks_and_provides_recovery(client, monkeypatch):
    """HTTP 500 calculation error sanitizes tracebacks, never leaks internal code, and provides recovery."""
    import app as app_module

    # First upload a valid small dataset
    csv_bytes = b"col1,col2\n10,20\n30,40\n"
    up_resp = client.post("/api/upload", files={"file": ("calc_test.csv", csv_bytes, "text/csv")})
    assert up_resp.status_code == 200
    dataset_id = up_resp.json()["dataset_id"]

    def mock_calc_stats(*args, **kwargs):
        raise ZeroDivisionError("division by zero inside proprietary math engine at /var/app/secret.py:42")

    monkeypatch.setattr(app_module, "calculate_dataset_stats", mock_calc_stats)

    # Trigger stats computation which fails with ZeroDivisionError
    resp = client.get(f"/api/stats/{dataset_id}")
    assert resp.status_code == 500
    data = resp.json()
    assert data["error"] == "http_error"
    assert data["category"] == "calculation"
    assert data["retryable"] is True
    assert any(a["action"] == "retry_operation" for a in data["recovery_actions"])
    # Crucial security guarantee: NO internal traceback or file paths leaked to client
    assert "secret.py" not in str(data)
    assert "ZeroDivisionError" not in str(data)
    assert "proprietary" not in str(data)


def test_gateway_timeout_504_contract():
    """Custom HTTPException with 504 returns category='timeout' and retryable=True."""
    from fastapi import HTTPException, FastAPI
    from security import register_exception_handlers

    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/test-timeout")
    def timeout_route():
        raise HTTPException(status_code=504, detail="Gateway timeout waiting for upstream analytics engine.")

    test_client = TestClient(test_app)
    resp = test_client.get("/test-timeout")
    assert resp.status_code == 504
    data = resp.json()
    assert data["category"] == "timeout"
    assert data["retryable"] is True
    assert any(a["action"] == "retry_operation" for a in data["recovery_actions"])

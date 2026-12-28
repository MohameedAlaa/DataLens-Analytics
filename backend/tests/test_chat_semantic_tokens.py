"""
API integration tests for DL-GAP-09: Semantic Tokens in Chat Response.
Verifies POST /api/chat contract extension, backward compatibility,
tenant isolation, and resilient graceful degradation.
"""

import uuid
import pytest
import pandas as pd
from app import app
from conftest import DEFAULT_TEST_USER_ID
from tests.fixtures import create_synthetic_sales_df


@pytest.fixture
def sales_dataset(client):
    manager = app.state.dataset_manager
    df = create_synthetic_sales_df()
    ds_id = "test-sales-semantic-tokens"
    manager.register_dataset(
        df=df,
        filename="synthetic_sales.csv",
        dataset_id=ds_id,
        user_id=str(DEFAULT_TEST_USER_ID),
    )
    manager.update_indexing_status(ds_id, "READY", user_id=str(DEFAULT_TEST_USER_ID))
    return ds_id


def test_chat_endpoint_returns_semantic_tokens(client, mock_ai_response, sales_dataset):
    payload = {
        "dataset_id": sales_dataset,
        "question": "What is our total revenue for EMEA in 2024?",
        "history": []
    }
    headers = {"X-Client-Timezone": "America/New_York"}
    response = client.post("/api/chat", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()

    # Verify backward compatibility
    assert "response" in data or "answer" in data

    # Verify DL-GAP-09 contract extension
    assert "semantic_tokens" in data
    tokens = data["semantic_tokens"]
    assert "measures" in tokens
    assert "filters" in tokens
    assert "temporal_windows" in tokens
    assert "unresolved" in tokens

    # Measure verified
    assert len(tokens["measures"]) >= 1
    assert tokens["measures"][0]["column"] == "Total_Revenue"

    # Filter verified
    assert len(tokens["filters"]) >= 1
    assert tokens["filters"][0]["column"] == "Region"
    assert tokens["filters"][0]["value"] == "EMEA"

    # Temporal window verified
    assert len(tokens["temporal_windows"]) >= 1
    assert tokens["temporal_windows"][0]["grain_status"] == "complete"


def test_chat_endpoint_tenant_isolation(client, mock_ai_response):
    manager = app.state.dataset_manager
    other_user_id = str(uuid.uuid4())
    manager.register_dataset(
        df=create_synthetic_sales_df(),
        filename="other_sales.csv",
        dataset_id="other-user-dataset",
        user_id=other_user_id,
    )
    manager.update_indexing_status("other-user-dataset", "READY", user_id=other_user_id)

    payload = {
        "dataset_id": "other-user-dataset",
        "question": "What is our total revenue?",
        "history": []
    }
    # Current authenticated user (DEFAULT_TEST_USER_ID) attempts access
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 404
    data = response.json()
    assert "semantic_tokens" not in data


def test_chat_endpoint_history_not_polluted(client, mock_ai_response, sales_dataset):
    initial_history = [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there!"}
    ]
    payload = {
        "dataset_id": sales_dataset,
        "question": "Show total profit",
        "history": initial_history
    }
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 200
    # Payload history passed in was not mutated
    assert len(payload["history"]) == 2
    assert "tokens" not in payload["history"][0]


def test_chat_endpoint_parser_failure_graceful_degradation(client, mock_ai_response, sales_dataset, monkeypatch):
    from app import semantic_parser
    def _exploding_parse(*args, **kwargs):
        raise RuntimeError("Simulated parser explosion")

    monkeypatch.setattr(semantic_parser, "parse", _exploding_parse)

    payload = {
        "dataset_id": sales_dataset,
        "question": "What is total revenue?",
        "history": []
    }
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 200
    data = response.json()
    # Still returns 200 with empty token structures, never crashing Gemini response
    assert "semantic_tokens" in data
    assert data["semantic_tokens"]["measures"] == []
    assert data["semantic_tokens"]["filters"] == []
    assert data["semantic_tokens"]["temporal_windows"] == []
    assert data["semantic_tokens"]["unresolved"] == []


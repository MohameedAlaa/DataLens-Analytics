"""Deterministic unit and integration regression tests for EXP-11: Grouped Analytics.

Verifies that grouped breakdown queries (e.g. 'What is the total revenue for each region')
extract the grouping dimension, measure, and aggregation deterministically without hardcoding,
preserve CalculationTrace provenance, handle edge cases explicitly, and keep existing global
and superlative aggregations intact.
"""

from __future__ import annotations

import json
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import app
from schemas.analytics import CalculationTrace
from services.analytics.analytics_engine import AnalyticsEngine
from services.ai.rag.llm_service import RagLLMService

client = TestClient(app)


def _make_sales_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "region": ["North", "North", "South", "South", "East", "East", "West", "West"],
            "product": ["Laptop", "Phone", "Laptop", "Tablet", "Laptop", "Phone", "Laptop", "Tablet"],
            "revenue": [2500, 800, 2250, 750, 3000, 750, 2850, 1500],
            "units": [10, 8, 15, 10, 20, 10, 19, 15],
        }
    )


class _EchoLLMService(RagLLMService):
    async def generate(self, prompt: str, **kwargs) -> str:
        return prompt

    async def generate_json(self, prompt: str, schema: dict, **kwargs) -> dict:
        return {"mocked": True}


class _FailingLLMService(RagLLMService):
    async def generate(self, prompt: str, **kwargs) -> str:
        raise RuntimeError("Simulated LLM outage")

    async def generate_json(self, prompt: str, schema: dict, **kwargs) -> dict:
        raise RuntimeError("Simulated LLM outage")


@pytest.fixture
def isolated_chat_client(monkeypatch):
    monkeypatch.setattr("api_helpers.build_llm_service", lambda: _EchoLLMService())
    from routes.auth import get_current_verified_user, get_current_user
    from conftest import default_test_user, _MockTestDBSession
    from app import get_optional_db_session

    mock_db = _MockTestDBSession(user_id=default_test_user.id)
    app.dependency_overrides[get_current_verified_user] = lambda: default_test_user
    app.dependency_overrides[get_current_user] = lambda: default_test_user
    app.dependency_overrides[get_optional_db_session] = lambda: mock_db
    yield client
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_optional_db_session, None)


# ===========================================================================
# 1. Core Grouped Aggregations (Calculated Dynamically from Synthetic Rows)
# ===========================================================================

def test_grouped_sum_for_each_region_matches_dataframe_computation():
    df = _make_sales_df()
    expected = {k: int(v) for k, v in df.groupby("region")["revenue"].sum().items()}
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total revenue for each region", df, dataset_id="ds-exp11")
    assert "error" not in res
    assert res["operation"] == "grouped_sum"
    assert res["column"] == "revenue"
    assert res["group_by"] == "region"
    assert res["grouped_values"] == expected
    assert res["value"] == expected
    assert res["group_count"] == len(expected)
    assert res["truncated"] is False

    # Verify strict CalculationTrace contract & JSON serializability
    trace = CalculationTrace(**res["calculation_trace"])
    assert trace.operation == "grouped_sum"
    assert trace.group_by_column == "region"
    assert trace.target_column == "revenue"
    assert trace.value == expected
    assert "GROUP BY region" in trace.formula
    assert "groupby('region'" in trace.equivalent_pandas_expression
    json.dumps(res, allow_nan=False)


def test_grouped_mean_median_min_max_across_different_dimensions():
    df = pd.DataFrame(
        {
            "department": ["Eng", "Eng", "Ops", "Ops", "Sales"],
            "spend": [100.0, 200.0, 50.0, 150.0, 300.0],
        }
    )
    eng = AnalyticsEngine()

    mean_res = eng.analyze("What is the average spend by department?", df, dataset_id="ds-dept")
    assert mean_res["operation"] == "grouped_mean"
    assert mean_res["group_by"] == "department"
    assert mean_res["column"] == "spend"
    assert mean_res["grouped_values"] == {
        k: float(v) for k, v in df.groupby("department")["spend"].mean().items()
    }

    med_res = eng.analyze("Median spend grouped by department", df, dataset_id="ds-dept")
    assert med_res["operation"] == "grouped_median"
    assert med_res["grouped_values"] == {
        k: float(v) for k, v in df.groupby("department")["spend"].median().items()
    }

    max_res = eng.analyze("What is the maximum spend per department?", df, dataset_id="ds-dept")
    assert max_res["operation"] == "grouped_max"
    assert max_res["grouped_values"] == {
        k: float(v) for k, v in df.groupby("department")["spend"].max().items()
    }

    min_res = eng.analyze("Minimum spend for each department", df, dataset_id="ds-dept")
    assert min_res["operation"] == "grouped_min"
    assert min_res["grouped_values"] == {
        k: float(v) for k, v in df.groupby("department")["spend"].min().items()
    }


def test_grouped_count_row_level_and_column_level():
    df = _make_sales_df()
    eng = AnalyticsEngine()

    row_count_res = eng.analyze("How many rows for each product?", df, dataset_id="ds-cnt")
    expected_counts = {k: int(v) for k, v in df.groupby("product").size().items()}
    assert row_count_res["operation"] == "grouped_count"
    assert row_count_res["group_by"] == "product"
    assert row_count_res["grouped_values"] == expected_counts
    assert row_count_res["calculation_trace"]["operation"] == "grouped_count"

    col_count_res = eng.analyze("Count of units per region", df, dataset_id="ds-cnt")
    expected_col_counts = {k: int(v) for k, v in df.groupby("region")["units"].count().items()}
    assert col_count_res["operation"] == "grouped_count"
    assert col_count_res["column"] == "units"
    assert col_count_res["group_by"] == "region"
    assert col_count_res["grouped_values"] == expected_col_counts


# ===========================================================================
# 2. Failure & Edge Cases (Zero Silent Fallback to Global Total)
# ===========================================================================

def test_unknown_grouping_column_returns_explicit_error_not_global_total():
    df = _make_sales_df()
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total revenue for each continent?", df, dataset_id="ds-err")
    assert "error" in res
    assert "continent" in res["error"].lower()
    assert "value" not in res


def test_unknown_measure_column_returns_explicit_error():
    df = _make_sales_df()
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total profit for each region?", df, dataset_id="ds-err")
    assert "error" in res
    assert "value" not in res


def test_non_numeric_measure_in_grouped_sum_returns_explicit_error():
    df = _make_sales_df()
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total product for each region?", df, dataset_id="ds-err")
    assert "error" in res
    assert "not numeric" in res["error"].lower()


def test_empty_dataframe_returns_explicit_error():
    df = pd.DataFrame(columns=["region", "revenue"])
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total revenue for each region", df, dataset_id="ds-empty")
    assert "error" in res


def test_null_grouping_values_are_explicitly_labeled():
    df = pd.DataFrame(
        {
            "region": ["North", None, "South", np.nan],
            "revenue": [100, 250, 300, 50],
        }
    )
    eng = AnalyticsEngine()

    res = eng.analyze("What is the total revenue for each region?", df, dataset_id="ds-nullgrp")
    assert "error" not in res
    assert res["grouped_values"]["North"] == 100
    assert res["grouped_values"]["South"] == 300
    assert res["grouped_values"]["(Missing)"] == 300
    assert res["missing_group_rows"] == 2


def test_high_cardinality_dimension_is_safely_capped():
    n_groups = 75
    df = pd.DataFrame(
        {
            "store_id": [f"S-{i:03d}" for i in range(n_groups)],
            "revenue": [i * 10 for i in range(n_groups)],
        }
    )
    eng = AnalyticsEngine()

    res = eng.analyze("Total revenue per store_id", df, dataset_id="ds-highcard")
    assert "error" not in res
    assert res["group_count"] == n_groups
    assert res["returned_groups"] == AnalyticsEngine.MAX_GROUPED_BUCKETS
    assert res["truncated"] is True
    assert len(res["grouped_values"]) == AnalyticsEngine.MAX_GROUPED_BUCKETS
    # Highest value group should appear first
    first_key = next(iter(res["grouped_values"].keys()))
    assert first_key == f"S-{n_groups - 1:03d}"


# ===========================================================================
# 3. Regression Preservation: Existing Global & Superlative Queries
# ===========================================================================

def test_existing_global_sum_and_superlative_grouped_max_unchanged():
    df = _make_sales_df()
    eng = AnalyticsEngine()

    global_res = eng.analyze("What is the total revenue?", df, dataset_id="ds-global")
    assert global_res["operation"] == "sum"
    assert global_res["value"] == int(df["revenue"].sum())
    assert global_res["calculation_trace"]["group_by_column"] is None

    top_res = eng.analyze("Which region has the highest revenue?", df, dataset_id="ds-top")
    assert top_res["operation"] == "grouped_max"
    assert top_res["group_by"] == "region"
    assert top_res["group_value"] == "West"
    assert top_res["value"] == int(df.groupby("region")["revenue"].sum().max())


# ===========================================================================
# 4. API /chat Integration & Deterministic LLM-Fallback Formatting
# ===========================================================================

def test_chat_endpoint_returns_grouped_analytics_and_trace(isolated_chat_client):
    df = _make_sales_df()
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    up = isolated_chat_client.post("/upload", files={"file": ("exp11_sales.csv", csv_bytes, "text/csv")})
    assert up.status_code == 200
    dataset_id = up.json()["dataset_id"]

    res = isolated_chat_client.post(
        "/chat",
        json={"dataset_id": dataset_id, "question": "What is the total revenue for each region", "history": []},
    )
    assert res.status_code == 200
    body = res.json()
    expected = {k: int(v) for k, v in df.groupby("region")["revenue"].sum().items()}

    assert body["analytics"]["operation"] == "grouped_sum"
    assert body["analytics"]["group_by"] == "region"
    assert body["analytics"]["grouped_values"] == expected
    assert body["calculation_trace"]["operation"] == "grouped_sum"
    assert body["calculation_trace"]["value"] == expected
    for region_name, region_total in expected.items():
        assert region_name in body["answer"]
        assert str(region_total) in body["answer"]


def test_chat_endpoint_llm_fallback_formats_all_groups(isolated_chat_client, monkeypatch):
    monkeypatch.setattr("api_helpers.build_llm_service", lambda: _FailingLLMService())
    df = _make_sales_df()
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    up = isolated_chat_client.post("/upload", files={"file": ("exp11_fb.csv", csv_bytes, "text/csv")})
    assert up.status_code == 200
    dataset_id = up.json()["dataset_id"]

    res = isolated_chat_client.post(
        "/chat",
        json={"dataset_id": dataset_id, "question": "What is the total revenue for each region", "history": []},
    )
    assert res.status_code == 200
    body = res.json()
    assert "North" in body["answer"] and "3,300" in body["answer"]
    assert "South" in body["answer"] and "3,000" in body["answer"]
    assert "East" in body["answer"] and "3,750" in body["answer"]
    assert "West" in body["answer"] and "4,350" in body["answer"]

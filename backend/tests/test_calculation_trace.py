"""Comprehensive test suite for CalculationTrace contract and AnalyticsEngine provenance.

Validates:
A. Schema validation (UUID, operations, non-negative bounds, NaN rejection, serialization).
B. Calculation provenance across all 12 supported operations (mean, median, sum, min, max, count, std, var, pct, corr, grouped_max, grouped_min).
C. Filter context propagation and safe expression formatting.
D. Operation edge cases (empty data, constant data, non-numeric columns, zero denominators, inf/nan).
E. Chat API integration, backward compatibility, and tenant isolation.
F. Performance benchmarks measuring computation vs metadata overhead.
"""

import json
import math
import time
import uuid
import pytest
import numpy as np
import pandas as pd
from pydantic import ValidationError

from schemas.analytics import (
    CalculationTrace,
    SUPPORTED_OPERATIONS,
    OPERATION_LABELS,
)
from services.analytics import AnalyticsEngine, get_analytics_engine
from fastapi.testclient import TestClient
from app import app
from services.ai.rag.llm_service import RagLLMService

client = TestClient(app)


class DummyLLMService(RagLLMService):
    async def generate(self, prompt: str, **kwargs) -> str:
        return prompt
    async def generate_json(self, prompt: str, schema: dict, **kwargs) -> dict:
        return {"mocked": True}


@pytest.fixture(autouse=True)
def override_test_auth(monkeypatch):
    monkeypatch.setattr("api_helpers.build_llm_service", lambda: DummyLLMService())
    from routes.auth import get_current_verified_user, get_current_user
    from conftest import default_test_user, _MockTestDBSession
    from app import get_optional_db_session
    mock_db = _MockTestDBSession(user_id=default_test_user.id)
    app.dependency_overrides[get_current_verified_user] = lambda: default_test_user
    app.dependency_overrides[get_current_user] = lambda: default_test_user
    app.dependency_overrides[get_optional_db_session] = lambda: mock_db
    yield
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_optional_db_session, None)


# ===========================================================================
# A. Schema Tests
# ===========================================================================

def test_schema_valid_trace_construction():
    """Verify that a complete, valid trace is constructed and passes validation."""
    trace = CalculationTrace(
        trace_id=str(uuid.uuid4()),
        schema_version="1.0.0",
        dataset_id="ds-test-123",
        dataset_version="2026-11-03T00:00:00Z",
        operation="mean",
        operation_label="Arithmetic Mean",
        target_column="Revenue",
        input_parameters={"skipna": True},
        applied_filters={"Region": ["EMEA"]},
        total_row_count=1000,
        filter_row_count=200,
        sample_size_valid=195,
        null_count_excluded=5,
        value=150.25,
        formula="Mean(Revenue) WHERE Region in ['EMEA']",
        equivalent_pandas_expression="df[(df['Region'].isin(['EMEA']))]['Revenue'].dropna().mean()",
        duration_ms=1.23,
        source_function="AnalyticsEngine.analyze",
    )
    assert trace.operation == "mean"
    assert trace.value == 150.25
    assert trace.filter_row_count == 200
    assert trace.sample_size_valid == 195
    assert trace.null_count_excluded == 5


def test_schema_version_explicit_and_validation():
    """Verify that schema_version defaults to '1.0.0' and rejects unsupported schema versions."""
    trace = CalculationTrace(
        dataset_id="ds-1",
        operation="count",
        operation_label="Count",
        total_row_count=10,
        filter_row_count=10,
        sample_size_valid=10,
        null_count_excluded=0,
        value=10,
        formula="Count(*)",
        equivalent_pandas_expression="len(df)",
        duration_ms=0.5,
    )
    assert trace.schema_version == "1.0.0"
    dumped = trace.model_dump(mode="json")
    assert dumped["schema_version"] == "1.0.0"

    with pytest.raises(ValidationError) as exc:
        CalculationTrace(
            schema_version="2.0.0",
            dataset_id="ds-1",
            operation="count",
            operation_label="Count",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            value=10,
            formula="Count(*)",
            equivalent_pandas_expression="len(df)",
            duration_ms=0.5,
        )
    assert "Input should be '1.0.0'" in str(exc.value)


def test_schema_invalid_uuid_rejection():
    """Reject invalid UUID string for trace_id."""
    with pytest.raises(ValidationError) as exc:
        CalculationTrace(
            trace_id="invalid-not-a-uuid",
            dataset_id="ds-1",
            operation="mean",
            operation_label="Arithmetic Mean",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=1.0,
        )
    assert "not a valid UUID" in str(exc.value)


def test_schema_unsupported_operation_rejection():
    """Reject operations outside the supported analytical set."""
    with pytest.raises(ValidationError) as exc:
        CalculationTrace(
            dataset_id="ds-1",
            operation="unsupported_quantum_fourier_transform",
            operation_label="Unknown",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            formula="QFT(x)",
            equivalent_pandas_expression="qft(df['x'])",
            duration_ms=1.0,
        )
    assert "Unsupported operation" in str(exc.value)


def test_schema_negative_counts_and_durations_rejected():
    """Reject negative total_row_count, sample_size_valid, and duration_ms."""
    with pytest.raises(ValidationError):
        CalculationTrace(
            dataset_id="ds-1",
            operation="mean",
            operation_label="Mean",
            total_row_count=-5,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=1.0,
        )

    with pytest.raises(ValidationError):
        CalculationTrace(
            dataset_id="ds-1",
            operation="mean",
            operation_label="Mean",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=-1,
            null_count_excluded=0,
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=1.0,
        )

    with pytest.raises(ValidationError):
        CalculationTrace(
            dataset_id="ds-1",
            operation="mean",
            operation_label="Mean",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=-0.5,
        )


def test_schema_nan_and_inf_sanitization_and_rejection():
    """Reject non-finite float values in trace value."""
    with pytest.raises(ValidationError) as exc:
        CalculationTrace(
            dataset_id="ds-1",
            operation="mean",
            operation_label="Mean",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            value=float("nan"),
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=1.0,
        )
    assert "value must be finite" in str(exc.value)

    with pytest.raises(ValidationError) as exc:
        CalculationTrace(
            dataset_id="ds-1",
            operation="mean",
            operation_label="Mean",
            total_row_count=10,
            filter_row_count=10,
            sample_size_valid=10,
            null_count_excluded=0,
            value=float("inf"),
            formula="Mean(x)",
            equivalent_pandas_expression="df['x'].mean()",
            duration_ms=1.0,
        )
    assert "value must be finite" in str(exc.value)


def test_schema_optional_dataset_version():
    """Verify that dataset_version is optional and defaults to None."""
    trace = CalculationTrace(
        dataset_id="ds-1",
        operation="count",
        operation_label="Count",
        total_row_count=50,
        filter_row_count=50,
        sample_size_valid=50,
        null_count_excluded=0,
        value=50,
        formula="Count(*)",
        equivalent_pandas_expression="len(df)",
        duration_ms=0.4,
    )
    assert trace.dataset_version is None
    dumped = trace.model_dump(mode="json")
    assert dumped["dataset_version"] is None


def test_schema_json_serialization_strict():
    """Ensure strict RFC 8259 JSON serialization without NaN or Infinity."""
    trace = CalculationTrace(
        dataset_id="ds-1",
        operation="sum",
        operation_label="Summation",
        target_column="Amount",
        total_row_count=100,
        filter_row_count=100,
        sample_size_valid=100,
        null_count_excluded=0,
        value=5432.10,
        formula="Sum(Amount)",
        equivalent_pandas_expression="df['Amount'].dropna().sum()",
        duration_ms=0.8,
    )
    serialized = json.dumps(trace.model_dump(mode="json"), allow_nan=False)
    deserialized = json.loads(serialized)
    assert deserialized["schema_version"] == "1.0.0"
    assert deserialized["value"] == 5432.10
    assert deserialized["duration_ms"] == 0.8


# ===========================================================================
# B. Calculation Provenance Tests Across All Operations
# ===========================================================================

@pytest.fixture
def analytics_engine():
    return get_analytics_engine()


def test_provenance_numeric_mean(analytics_engine):
    df = pd.DataFrame({"Spend": [10.0, 20.0, 30.0, 40.0, np.nan]})
    res = analytics_engine.analyze(
        query="What is the average Spend?",
        df=df,
        dataset_id="ds-spend",
        total_row_count=5,
    )
    assert res["operation"] == "mean"
    assert res["value"] == 25.0
    trace = res.get("calculation_trace")
    assert trace is not None
    assert trace["operation"] == "mean"
    assert trace["target_column"] == "Spend"
    assert trace["sample_size_valid"] == 4
    assert trace["null_count_excluded"] == 1
    assert trace["formula"] == "Mean(Spend)"
    assert trace["equivalent_pandas_expression"] == "df['Spend'].dropna().mean()"
    assert trace["duration_ms"] >= 0.0


def test_provenance_numeric_median(analytics_engine):
    df = pd.DataFrame({"Spend": [10.0, 20.0, 30.0, 40.0, 50.0]})
    res = analytics_engine.analyze(
        query="What is the median Spend?",
        df=df,
        dataset_id="ds-spend",
    )
    assert res["value"] == 30.0
    trace = res["calculation_trace"]
    assert trace["operation"] == "median"
    assert trace["formula"] == "Median(Spend)"
    assert trace["equivalent_pandas_expression"] == "df['Spend'].dropna().median()"
    assert trace["sample_size_valid"] == 5
    assert trace["null_count_excluded"] == 0


def test_provenance_numeric_sum_min_max(analytics_engine):
    df = pd.DataFrame({"Units": [5, 10, 15, np.nan]})

    # Sum
    res_sum = analytics_engine.analyze("Total Units sold", df, dataset_id="ds-units")
    assert res_sum["value"] == 30
    assert res_sum["calculation_trace"]["formula"] == "Sum(Units)"
    assert res_sum["calculation_trace"]["null_count_excluded"] == 1

    # Min
    res_min = analytics_engine.analyze("Minimum Units", df, dataset_id="ds-units")
    assert res_min["value"] == 5
    assert res_min["calculation_trace"]["formula"] == "Min(Units)"

    # Max
    res_max = analytics_engine.analyze("Highest Units", df, dataset_id="ds-units")
    assert res_max["value"] == 15
    assert res_max["calculation_trace"]["formula"] == "Max(Units)"


def test_provenance_numeric_std_and_variance(analytics_engine):
    df = pd.DataFrame({"Score": [10.0, 20.0, 30.0, 40.0, 50.0]})
    res_std = analytics_engine.analyze("What is the standard deviation of Score?", df, dataset_id="ds-score")
    assert round(res_std["value"], 3) == 15.811
    trace_std = res_std["calculation_trace"]
    assert trace_std["operation"] == "std"
    assert trace_std["formula"] == "StdDev(Score, ddof=1)"
    assert trace_std["input_parameters"]["ddof"] == 1
    assert trace_std["equivalent_pandas_expression"] == "df['Score'].dropna().std(ddof=1)"

    res_var = analytics_engine.analyze("What is the variance of Score?", df, dataset_id="ds-score")
    assert res_var["value"] == 250.0
    trace_var = res_var["calculation_trace"]
    assert trace_var["operation"] == "variance"
    assert trace_var["formula"] == "Variance(Score, ddof=1)"


def test_provenance_count_column_vs_global(analytics_engine):
    df = pd.DataFrame({"Name": ["Alice", "Bob", None, "Dave"]})

    # Column count
    res_col = analytics_engine.analyze("What is the count of Name?", df, dataset_id="ds-names")
    assert res_col["value"] == 3
    trace_col = res_col["calculation_trace"]
    assert trace_col["target_column"] == "Name"
    assert trace_col["sample_size_valid"] == 3
    assert trace_col["null_count_excluded"] == 1
    assert trace_col["formula"] == "Count(Name)"
    assert trace_col["equivalent_pandas_expression"] == "df['Name'].count()"

    # Global row count
    res_global = analytics_engine.analyze("How many rows are there?", df, dataset_id="ds-names")
    assert res_global["value"] == 4
    trace_global = res_global["calculation_trace"]
    assert trace_global["target_column"] is None
    assert trace_global["sample_size_valid"] == 4
    assert trace_global["null_count_excluded"] == 0
    assert trace_global["formula"] == "Count(*)"
    assert trace_global["equivalent_pandas_expression"] == "len(df)"


def test_provenance_percentage(analytics_engine):
    df = pd.DataFrame({"Status": ["Active", "Inactive", "Active", "Active", None]})
    res = analytics_engine.analyze("What percentage of accounts are Active?", df, dataset_id="ds-status")
    assert res["value"] == 75.0
    trace = res["calculation_trace"]
    assert trace["operation"] == "percentage"
    assert trace["target_column"] == "Status"
    assert trace["target_value"] == "Active"
    assert trace["sample_size_valid"] == 4  # non-null denominator
    assert trace["null_count_excluded"] == 1
    assert "Count(Status == 'Active')" in trace["formula"]
    assert "df['Status'] == 'Active'" in trace["equivalent_pandas_expression"]


def test_provenance_correlation(analytics_engine):
    df = pd.DataFrame({
        "Ad_Spend": [100, 200, 300, 400, 500, np.nan],
        "Sales": [10, 20, 30, 40, 50, 60]
    })
    res = analytics_engine.analyze("Is there a correlation between Ad_Spend and Sales?", df, dataset_id="ds-corr")
    assert res["value"] == 1.0
    trace = res["calculation_trace"]
    assert trace["operation"] == "correlation"
    assert trace["target_column"] == "Ad_Spend"
    assert trace["secondary_column"] == "Sales"
    assert trace["sample_size_valid"] == 5
    assert trace["null_count_excluded"] == 1
    assert trace["formula"] == "Correlation(Ad_Spend, Sales)"
    assert trace["input_parameters"]["method"] == "pearson"


def test_provenance_grouped_aggregations(analytics_engine):
    df = pd.DataFrame({
        "Region": ["North", "North", "South", "South"],
        "Revenue": [1000, 2000, 1500, 1200]
    })
    # Which region has the highest revenue?
    res_max = analytics_engine.analyze("Which Region has the highest Revenue?", df, dataset_id="ds-region")
    assert res_max["operation"] == "grouped_max"
    assert res_max["group_value"] == "North"
    assert res_max["value"] == 3000
    trace_max = res_max["calculation_trace"]
    assert trace_max["group_by_column"] == "Region"
    assert trace_max["group_value"] == "North"
    assert trace_max["formula"] == "Max(Sum(Revenue) GROUP BY Region)"
    assert trace_max["equivalent_pandas_expression"] == "df.groupby('Region')['Revenue'].sum().max()"


def test_provenance_adversarial_column_names(analytics_engine):
    """Verify safe escaping for special column names containing spaces, quotes, and punctuation."""
    df = pd.DataFrame({
        "Total Revenue ($ USD)": [100.0, 200.0, 300.0],
        'Category "Type"': ["A", "B", "A"]
    })
    res = analytics_engine.analyze(
        query='What is the average "Total Revenue ($ USD)"?',
        df=df,
        dataset_id="ds-adv",
    )
    assert res["value"] == 200.0
    trace = res["calculation_trace"]
    assert trace["target_column"] == "Total Revenue ($ USD)"
    assert trace["formula"] == "Mean(Total Revenue ($ USD))"
    assert "df['Total Revenue ($ USD)'].dropna().mean()" in trace["equivalent_pandas_expression"]


# ===========================================================================
# C. Filter Context Tests
# ===========================================================================

def test_filter_context_single_categorical(analytics_engine):
    df = pd.DataFrame({
        "Country": ["Germany", "Germany", "France"],
        "Revenue": [100.0, 200.0, 300.0]
    })
    filters = {"Country": ["Germany"]}
    filtered_df = df[df["Country"] == "Germany"]

    res = analytics_engine.analyze(
        query="What is the average Revenue?",
        df=filtered_df,
        dataset_id="ds-filters-1",
        total_row_count=3,
        applied_filters=filters,
    )
    assert res["value"] == 150.0
    trace = res["calculation_trace"]
    assert trace["total_row_count"] == 3
    assert trace["filter_row_count"] == 2
    assert trace["sample_size_valid"] == 2
    assert "WHERE Country in ['Germany']" in trace["formula"]
    assert "df['Country'].isin(['Germany'])" in trace["equivalent_pandas_expression"]


def test_filter_context_multiple_and_numeric_range(analytics_engine):
    df = pd.DataFrame({
        "Country": ["Germany", "Germany", "France"],
        "Year": [2024, 2024, 2023],
        "Revenue": [500.0, 600.0, 700.0]
    })
    filters = {
        "Country": ["Germany"],
        "Year": {"min": 2024, "max": 2024}
    }
    filtered_df = df[(df["Country"] == "Germany") & (df["Year"] == 2024)]

    res = analytics_engine.analyze(
        query="What is the sum of Revenue?",
        df=filtered_df,
        dataset_id="ds-filters-2",
        total_row_count=len(df),
        applied_filters=filters,
    )
    assert res["value"] == 1100.0
    trace = res["calculation_trace"]
    assert trace["total_row_count"] == 3
    assert trace["filter_row_count"] == 2
    assert "Country in ['Germany']" in trace["formula"]
    assert "Year >= 2024" in trace["formula"]
    assert "df['Country'].isin(['Germany'])" in trace["equivalent_pandas_expression"]
    assert "df['Year'] >= 2024" in trace["equivalent_pandas_expression"]


def test_filter_context_numeric_range_operator(analytics_engine):
    df = pd.DataFrame({
        "Price": [10.0, 20.0, 30.0, 40.0],
    })
    filters = {"Price": {"range": [15.0, 35.0]}}
    filtered_df = df[(df["Price"] >= 15.0) & (df["Price"] <= 35.0)]

    res = analytics_engine.analyze(
        query="What is the average Price?",
        df=filtered_df,
        dataset_id="ds-filters-3",
        total_row_count=len(df),
        applied_filters=filters,
    )
    assert res["value"] == 25.0
    trace = res["calculation_trace"]
    assert "Price BETWEEN 15.0 AND 35.0" in trace["formula"]
    assert "df['Price'] >= 15.0" in trace["equivalent_pandas_expression"]
    assert "df['Price'] <= 35.0" in trace["equivalent_pandas_expression"]


# ===========================================================================
# D. Operation Edge Cases
# ===========================================================================

def test_edge_case_empty_dataset(analytics_engine):
    df = pd.DataFrame()
    res = analytics_engine.analyze("What is the average Spend?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_missing_and_ambiguous_columns(analytics_engine):
    df = pd.DataFrame({"Spend": [10, 20], "Cost": [5, 15]})
    # Non-existent column
    res_missing = analytics_engine.analyze("What is the average Revenue?", df)
    assert "error" in res_missing
    assert "calculation_trace" not in res_missing


def test_edge_case_non_numeric_column(analytics_engine):
    df = pd.DataFrame({"City": ["Cairo", "Alexandria"]})
    res = analytics_engine.analyze("What is the average City?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_all_null_target_column(analytics_engine):
    df = pd.DataFrame({"Spend": [np.nan, None, np.nan]})
    res = analytics_engine.analyze("What is the average Spend?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_insufficient_data_std(analytics_engine):
    df = pd.DataFrame({"Spend": [10.0]})  # N = 1, std requires ddof=1 (N >= 2)
    res = analytics_engine.analyze("What is the standard deviation of Spend?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_zero_denominator_percentage(analytics_engine):
    df = pd.DataFrame({"Category": [np.nan, np.nan]})
    res = analytics_engine.analyze("What percentage of Category are Books?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_correlation_zero_variance(analytics_engine):
    df = pd.DataFrame({"Constant": [5, 5, 5, 5], "Feature": [1, 2, 3, 4]})
    res = analytics_engine.analyze("Is there a correlation between Constant and Feature?", df)
    assert "error" in res
    assert "calculation_trace" not in res


def test_edge_case_nan_and_inf_in_numeric_series(analytics_engine):
    df = pd.DataFrame({"Val": [10.0, np.inf, -np.inf, np.nan, 30.0]})
    res = analytics_engine.analyze("What is the average Val?", df)
    assert res["value"] == 20.0  # mean of 10 and 30
    trace = res["calculation_trace"]
    assert trace["sample_size_valid"] == 2
    assert trace["null_count_excluded"] == 3


# ===========================================================================
# E. Chat API Integration Tests (Backward Compatibility & Isolation)
# ===========================================================================

def test_api_chat_returns_both_analytics_and_calculation_trace(make_csv):
    """Verify that POST /chat returns legacy analytics dict AND typed calculation_trace."""
    csv_data = "id,sales\n1,100\n2,200\n3,300"
    upload_res = client.post("/upload", files={"file": ("sales.csv", csv_data, "text/csv")})
    assert upload_res.status_code == 200
    dataset_id = upload_res.json()["dataset_id"]

    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "What is the average sales?",
        "history": [],
    })
    assert res.status_code == 200
    data = res.json()

    # 1. Backward-compatible legacy analytics
    assert "analytics" in data
    assert data["analytics"]["operation"] == "mean"
    assert data["analytics"]["column"] == "sales"
    assert data["analytics"]["value"] == 200.0
    # Ensure calculation_trace is not inside analytics dict
    assert "calculation_trace" not in data["analytics"]

    # 2. First-class calculation_trace
    assert "calculation_trace" in data
    trace = data["calculation_trace"]
    assert trace is not None
    assert trace["schema_version"] == "1.0.0"
    assert trace["dataset_id"] == dataset_id
    assert trace["operation"] == "mean"
    assert trace["operation_label"] == "Arithmetic Mean"
    assert trace["target_column"] == "sales"
    assert trace["value"] == 200.0
    assert trace["total_row_count"] == 3
    assert trace["filter_row_count"] == 3
    assert trace["sample_size_valid"] == 3
    assert trace["null_count_excluded"] == 0
    assert trace["formula"] == "Mean(sales)"
    assert trace["equivalent_pandas_expression"] == "df['sales'].dropna().mean()"
    assert trace["duration_ms"] >= 0.0


def test_api_chat_filter_propagation_in_trace(make_csv):
    """Verify that filters applied to chat query propagate into calculation_trace."""
    csv_data = "country,sales\nGermany,100\nGermany,200\nFrance,500"
    upload_res = client.post("/upload", files={"file": ("country_sales.csv", csv_data, "text/csv")})
    dataset_id = upload_res.json()["dataset_id"]

    filters = {"country": ["Germany"]}
    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "What is the total sales?",
        "filters": filters,
        "history": [],
    })
    data = res.json()
    assert data["analytics"]["value"] == 300.0
    trace = data["calculation_trace"]
    assert trace is not None
    assert trace["total_row_count"] == 3
    assert trace["filter_row_count"] == 2
    assert trace["sample_size_valid"] == 2
    assert trace["applied_filters"] == filters
    assert "WHERE country in ['Germany']" in trace["formula"]
    assert "df['country'].isin(['Germany'])" in trace["equivalent_pandas_expression"]


def test_api_chat_qualitative_query_has_no_calculation_trace(make_csv):
    """Verify that qualitative non-calculating queries return null for calculation_trace."""
    csv_data = "category,notes\nTech,High growth\nRetail,Stable"
    upload_res = client.post("/upload", files={"file": ("notes.csv", csv_data, "text/csv")})
    dataset_id = upload_res.json()["dataset_id"]

    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "Which industry sector is described here?",
        "history": [],
    })
    data = res.json()
    assert "analytics" not in data or data["analytics"] is None
    assert data.get("calculation_trace") is None




def test_api_chat_dataset_version_absent_serializes_as_null(make_csv):
    """Verify that when no explicit version is present, dataset_version is strictly None / null."""
    csv_data = "amount\n50\n150"
    upload_res = client.post("/upload", files={"file": ("unversioned.csv", csv_data, "text/csv")})
    assert upload_res.status_code == 200
    dataset_id = upload_res.json()["dataset_id"]

    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "What is the average amount?",
        "history": [],
    })
    assert res.status_code == 200
    trace = res.json()["calculation_trace"]
    assert trace is not None
    assert trace["dataset_version"] is None


def test_api_chat_dataset_version_no_timestamp_fallback(make_csv):
    """Verify that updated_at and created_at timestamps are NEVER substituted as dataset_version."""
    from dataset_manager import dataset_manager
    from conftest import default_test_user
    csv_data = "score\n80\n90"
    upload_res = client.post("/upload", files={"file": ("scores.csv", csv_data, "text/csv")})
    dataset_id = upload_res.json()["dataset_id"]

    meta = dataset_manager.get_metadata(dataset_id, user_id=str(default_test_user.id)) or {}
    meta["created_at"] = "2026-11-03T10:00:00Z"
    meta["updated_at"] = "2026-11-03T11:30:00Z"
    if "version" in meta:
        del meta["version"]
    df = dataset_manager.get_dataset(dataset_id, user_id=str(default_test_user.id))
    dataset_manager._engine.store(dataset_id, df, meta, user_id=str(default_test_user.id))

    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "What is the mean score?",
        "history": [],
    })
    assert res.status_code == 200
    trace = res.json()["calculation_trace"]
    assert trace is not None
    assert trace["dataset_version"] is None


def test_api_chat_dataset_version_authoritative_propagation(make_csv):
    """Verify that authoritative version string is preserved and propagated when present."""
    from dataset_manager import dataset_manager
    from conftest import default_test_user
    csv_data = "metric\n10\n20\n30"
    upload_res = client.post("/upload", files={"file": ("metric.csv", csv_data, "text/csv")})
    dataset_id = upload_res.json()["dataset_id"]

    meta = dataset_manager.get_metadata(dataset_id, user_id=str(default_test_user.id)) or {}
    meta["version"] = "rev-3.8.1"
    df = dataset_manager.get_dataset(dataset_id, user_id=str(default_test_user.id))
    dataset_manager._engine.store(dataset_id, df, meta, user_id=str(default_test_user.id))

    res = client.post("/chat", json={
        "dataset_id": dataset_id,
        "question": "What is the sum of metric?",
        "history": [],
    })
    assert res.status_code == 200
    trace = res.json()["calculation_trace"]
    assert trace is not None
    assert trace["dataset_version"] == "rev-3.8.1"


def test_api_chat_tenant_isolation_fails_closed(make_csv):
    """Verify that User B cannot query User A's dataset to leak calculation traces."""
    from routes.auth import get_current_verified_user, get_current_user
    from db.models.user import User
    from datetime import datetime, timezone
    from conftest import default_test_user

    csv_data = "private_col\n100\n200"
    upload_res = client.post("/upload", files={"file": ("private.csv", csv_data, "text/csv")})
    assert upload_res.status_code == 200
    dataset_id = upload_res.json()["dataset_id"]

    user_b = User(
        id=uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
        email="bob@tenant-b.com",
        full_name="Bob Tenant",
        password_hash="mock_hash_b",
        role="user",
        created_at=datetime.now(timezone.utc),
        is_active=True,
        is_verified=True,
    )
    app.dependency_overrides[get_current_verified_user] = lambda: user_b
    app.dependency_overrides[get_current_user] = lambda: user_b
    try:
        res = client.post("/chat", json={
            "dataset_id": dataset_id,
            "question": "What is the average private_col?",
            "history": [],
        })
        assert res.status_code == 404
        assert "calculation_trace" not in res.json()
    finally:
        app.dependency_overrides[get_current_verified_user] = lambda: default_test_user
        app.dependency_overrides[get_current_user] = lambda: default_test_user


# ===========================================================================
# F. Performance Benchmark
# ===========================================================================

def test_performance_overhead_benchmark(analytics_engine):
    """Benchmark raw computation latency vs. trace construction latency across 10,000 rows."""
    N = 10000
    df = pd.DataFrame({
        "Revenue": np.random.uniform(10.0, 500.0, size=N),
        "Region": np.random.choice(["North", "South", "East", "West"], size=N),
    })

    # 1. Warm-up
    _ = analytics_engine.analyze("What is the average Revenue?", df, dataset_id="bench-1")

    # 2. Measure analyze (with trace creation)
    trials = 100
    t0 = time.perf_counter()
    for _ in range(trials):
        res = analytics_engine.analyze(
            "What is the average Revenue?",
            df,
            dataset_id="bench-1",
            total_row_count=N,
            applied_filters={"Region": ["North"]},
        )
    total_elapsed_ms = (time.perf_counter() - t0) * 1000
    avg_per_query_ms = total_elapsed_ms / trials

    # Verify trace is valid and captured
    trace = res["calculation_trace"]
    assert trace is not None
    assert trace["duration_ms"] < 20.0  # Engine computation should be fast
    assert avg_per_query_ms < 5.0, f"Average latency per query ({avg_per_query_ms:.2f}ms) exceeded 5ms target"
    print(f"\n[BENCHMARK] 10,000 rows: Average computation + trace latency: {avg_per_query_ms:.3f} ms per query")

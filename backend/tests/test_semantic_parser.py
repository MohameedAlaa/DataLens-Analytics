"""
Unit and benchmark tests for DL-GAP-09: Semantic Query Parser.
Verifies all 50 specification queries from Technical Discovery Report v5,
Pydantic v2 validation invariants, and empirical parsing latency.
"""

from datetime import datetime, timezone
import time
import pandas as pd
import pytest
from pydantic import ValidationError

from services.analytics.semantic_parser import (
    SemanticParser,
    SemanticTokensResponse,
    MeasureToken,
    FilterToken,
    TemporalToken,
    UnresolvedEntity,
)
from tests.fixtures import (
    create_synthetic_sales_df,
    create_synthetic_churn_df,
    create_synthetic_single_col_df,
    create_empty_df,
)


@pytest.fixture(scope="module")
def sales_df():
    return create_synthetic_sales_df()


@pytest.fixture(scope="module")
def churn_df():
    return create_synthetic_churn_df()


@pytest.fixture(scope="module")
def single_col_df():
    return create_synthetic_single_col_df()


@pytest.fixture(scope="module")
def empty_df():
    return create_empty_df()


@pytest.fixture(scope="module")
def parser():
    return SemanticParser()


# Fixed reference timestamp for test reproducibility (2026-11-02 UTC)
MOCK_REQUEST_TIMESTAMP = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)


# =====================================================================
# 1. Pydantic v2 Invariant & Strict Schema Tests
# =====================================================================

def test_filter_token_validation_rejects_bool_as_numeric():
    with pytest.raises(ValidationError):
        FilterToken(column="Monthly_Charges", value=True, value_type="numeric")


def test_filter_token_validation_rejects_inequality_on_string():
    with pytest.raises(ValidationError):
        FilterToken(column="Region", value="EMEA", operator=">", value_type="string")


def test_filter_token_validation_rejects_inequality_on_boolean():
    with pytest.raises(ValidationError):
        FilterToken(column="Is_Active", value=True, operator="<=", value_type="boolean")


def test_temporal_token_validation_rejects_partial_with_calendar_absolute():
    with pytest.raises(ValidationError):
        TemporalToken(
            expression="January",
            grain_status="partial",
            column_status="bound",
            anchor_status="calendar_absolute",
            coverage_status="unknown",
            resolution_status="resolved",
            column="Order_Date",
        )


def test_temporal_token_validation_rejects_ambiguous_col_without_ambiguous_res():
    with pytest.raises(ValidationError):
        TemporalToken(
            expression="2024",
            grain_status="complete",
            column_status="ambiguous",
            anchor_status="calendar_absolute",
            coverage_status="in_coverage",
            resolution_status="resolved",  # Must be 'ambiguous'
            candidate_columns=["Order_Date", "Ship_Date"],
        )


# =====================================================================
# 2. Comprehensive 50-Query Benchmark Suite (Table 14.2)
# =====================================================================

# --- Measures (Q01 - Q08) ---

def test_q01_total_revenue(parser, sales_df):
    res = parser.parse("What is our total revenue?", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Revenue"
    assert res.measures[0].explicit_aggregation is None
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_q02_average_profit(parser, sales_df):
    res = parser.parse("Calculate average profit", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Profit"
    assert res.measures[0].explicit_aggregation == "avg"
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_q03_maximum_units_sold(parser, sales_df):
    res = parser.parse("Find maximum units sold", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Units_Sold"
    assert res.measures[0].explicit_aggregation == "max"
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0


def test_q04_unit_price_distribution(parser, sales_df):
    res = parser.parse("Show unit price distribution", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Unit_Price"
    assert len(res.filters) == 0


def test_q05_sum_of_monthly_charges(parser, churn_df):
    res = parser.parse("Sum of monthly charges", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Monthly_Charges"
    assert res.measures[0].explicit_aggregation == "sum"
    assert len(res.filters) == 0


def test_q06_average_account_age_in_months(parser, churn_df):
    res = parser.parse("Average account age in months", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Account_Age_Months"
    assert res.measures[0].explicit_aggregation == "avg"


def test_q07_total_charges_overall(parser, churn_df):
    res = parser.parse("Total charges overall", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Charges"
    assert res.measures[0].explicit_aggregation is None


def test_q08_count_support_tickets(parser, churn_df):
    res = parser.parse("Count support tickets", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Support_Tickets"
    assert res.measures[0].explicit_aggregation == "count"


# --- Filters (Q09 - Q16) ---

def test_q09_show_data_for_emea(parser, sales_df):
    res = parser.parse("Show data for EMEA", sales_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Region"
    assert res.filters[0].value == "EMEA"
    assert res.filters[0].operator == "="
    assert len(res.measures) == 0


def test_q10_filter_by_online_sales_channel(parser, sales_df):
    res = parser.parse("Filter by Online sales channel", sales_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Sales_Channel"
    assert res.filters[0].value == "Online"


def test_q11_where_country_is_germany(parser, sales_df):
    res = parser.parse("Where country is Germany", sales_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Country"
    assert res.filters[0].value == "Germany"


def test_q12_order_priority_high(parser, sales_df):
    res = parser.parse("Order priority High", sales_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Order_Priority"
    assert res.filters[0].value == "High"


def test_q13_contract_is_month_to_month(parser, churn_df):
    res = parser.parse("Contract is Month-to-Month", churn_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Contract_Type"
    assert res.filters[0].value == "Month-to-Month"


def test_q14_payment_method_electronic_check(parser, churn_df):
    res = parser.parse("Payment method Electronic Check", churn_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Payment_Method"
    assert res.filters[0].value == "Electronic Check"


def test_q15_show_churned_customers(parser, churn_df):
    res = parser.parse("Show churned customers", churn_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Churn_Status"
    assert res.filters[0].value == "Yes"


def test_q16_item_type_office_supplies(parser, sales_df):
    res = parser.parse("Item type Office Supplies", sales_df)
    assert len(res.filters) == 1
    assert res.filters[0].column == "Item_Type"
    assert res.filters[0].value == "Office Supplies"


# --- Temporal (Q17 - Q24) ---

def test_q17_sales_in_2025_q1(parser, sales_df):
    res = parser.parse("What were sales in 2025-Q1?", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "2025-Q1"
    assert t.grain_status == "complete"
    assert t.column_status == "ambiguous"
    assert t.anchor_status == "calendar_absolute"
    assert t.resolution_status == "ambiguous"
    assert "Order_Date" in t.candidate_columns and "Ship_Date" in t.candidate_columns
    assert any(u.reason == "ambiguous_column_match" for u in res.unresolved)


def test_q18_show_records_for_2024(parser, sales_df):
    res = parser.parse("Show records for 2024", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "2024"
    assert t.grain_status == "complete"
    assert t.column_status == "ambiguous"
    assert t.anchor_status == "calendar_absolute"
    assert t.resolution_status == "ambiguous"


def test_q19_orders_placed_in_january(parser, sales_df):
    res = parser.parse("Orders placed in January", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "January"
    assert t.grain_status == "partial"
    assert t.column_status == "bound"
    assert t.column == "Order_Date"
    assert t.anchor_status == "unanchored"
    assert t.resolution_status == "unanchored"
    assert any(u.reason == "unanchored_temporal" for u in res.unresolved)


def test_q20_transactions_in_q3(parser, sales_df):
    res = parser.parse("Transactions in Q3", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "Q3"
    assert t.grain_status == "partial"
    assert t.column_status == "ambiguous"
    assert t.anchor_status == "unanchored"
    assert t.resolution_status == "ambiguous"


def test_q21_signups_in_2023(parser, churn_df):
    res = parser.parse("Signups in 2023", churn_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "2023"
    assert t.grain_status == "complete"
    assert t.column_status == "bound"
    assert t.column == "Signup_Date"
    assert t.anchor_status == "calendar_absolute"
    assert t.resolution_status == "resolved"


def test_q22_sales_between_range(parser, sales_df):
    res = parser.parse("Sales between 2024-01-01 and 2024-06-30", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.grain_status == "complete"
    assert t.column_status == "ambiguous"
    assert t.anchor_status == "calendar_absolute"
    assert t.resolution_status == "ambiguous"


def test_q23_activity_in_past_30_days(parser, sales_df):
    res = parser.parse("Activity in past 30 days", sales_df, request_timestamp=MOCK_REQUEST_TIMESTAMP)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "past 30 days"
    assert t.grain_status == "complete"
    assert t.column_status == "ambiguous"
    assert t.anchor_status == "relative_anchored"
    assert t.coverage_status == "out_of_coverage"
    assert t.resolution_status == "ambiguous"


def test_q24_shipments_during_2022_q4(parser, sales_df):
    res = parser.parse("Shipments during 2022-Q4", sales_df)
    assert len(res.temporal_windows) == 1
    t = res.temporal_windows[0]
    assert t.expression == "2022-Q4"
    assert t.grain_status == "complete"
    assert t.column_status == "bound"
    assert t.column == "Ship_Date"
    assert t.anchor_status == "calendar_absolute"
    assert t.resolution_status == "resolved"


# --- Multi-Entity Combinations (Q25 - Q32) ---

def test_q25_revenue_emea_2025_q1(parser, sales_df):
    res = parser.parse("Total revenue for EMEA in 2025-Q1", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Revenue"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Region"
    assert res.filters[0].value == "EMEA"
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].column_status == "ambiguous"


def test_q26_avg_profit_germany_2024(parser, sales_df):
    res = parser.parse("Average profit in Germany for 2024", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Profit"
    assert res.measures[0].explicit_aggregation == "avg"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Country"
    assert res.filters[0].value == "Germany"
    assert len(res.temporal_windows) == 1


def test_q27_monthly_charges_churned(parser, churn_df):
    res = parser.parse("Monthly charges for churned customers", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Monthly_Charges"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Churn_Status"
    assert res.filters[0].value == "Yes"


def test_q28_total_charges_contract_month_to_month_2023(parser, churn_df):
    res = parser.parse("Total charges by contract Month-to-Month in 2023", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Charges"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Contract_Type"
    assert res.filters[0].value == "Month-to-Month"
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].resolution_status == "resolved"
    assert res.temporal_windows[0].column == "Signup_Date"


def test_q29_units_sold_online_q2(parser, sales_df):
    res = parser.parse("Units sold online during Q2", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Units_Sold"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Sales_Channel"
    assert res.filters[0].value == "Online"
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].grain_status == "partial"
    assert res.temporal_windows[0].column_status == "ambiguous"


def test_q30_support_tickets_electronic_check(parser, churn_df):
    res = parser.parse("Support tickets for electronic check payers", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Support_Tickets"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Payment_Method"
    assert res.filters[0].value == "Electronic Check"


def test_q31_total_cost_office_supplies_2024(parser, sales_df):
    res = parser.parse("Total cost for Office Supplies in 2024", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Cost"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Item_Type"
    assert res.filters[0].value == "Office Supplies"
    assert len(res.temporal_windows) == 1


def test_q32_unit_price_high_priority(parser, sales_df):
    res = parser.parse("Unit price of high priority orders", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Unit_Price"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Order_Priority"
    assert res.filters[0].value == "High"


# --- Syntax Variants (Q33 - Q36) ---

def test_q33_total_revenue_underscore(parser, sales_df):
    res = parser.parse("What is total_revenue?", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Revenue"


def test_q34_total_revenue_uppercase(parser, sales_df):
    res = parser.parse("TOTAL REVENUE", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Revenue"


def test_q35_monthly_charges_lowercase(parser, churn_df):
    res = parser.parse("monthly charges", churn_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Monthly_Charges"


def test_q36_unit_price_lowercase_space(parser, sales_df):
    res = parser.parse("unit price", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Unit_Price"


# --- Ambiguity & Non-Schema Resolution (Q37 - Q44) ---

def test_q37_cost_ambiguity(parser, sales_df):
    res = parser.parse("What was the cost?", sales_df)
    assert len(res.measures) == 0
    assert any(u.reason == "ambiguous_column_match" and "Cost" in u.term for u in res.unresolved)


def test_q38_charge_ambiguity(parser, churn_df):
    res = parser.parse("Show charge", churn_df)
    assert len(res.measures) == 0
    assert any(u.reason == "ambiguous_column_match" and "charge" in u.term for u in res.unresolved)


def test_q39_date_ambiguity(parser, sales_df):
    res = parser.parse("Date summary", sales_df)
    assert any(u.reason == "ambiguous_column_match" and "Date" in u.term for u in res.unresolved)


def test_q40_price_curated_alias(parser, sales_df):
    res = parser.parse("Price comparison", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Unit_Price"


def test_q41_ebitda_out_of_schema(parser, sales_df):
    res = parser.parse("What is our EBITDA?", sales_df)
    assert len(res.measures) == 0
    assert any(u.reason == "column_not_in_schema" and u.term == "EBITDA" for u in res.unresolved)


def test_q42_satisfaction_out_of_schema(parser, churn_df):
    res = parser.parse("Show customer satisfaction score", churn_df)
    assert any(u.reason == "column_not_in_schema" for u in res.unresolved)


def test_q43_arr_out_of_schema(parser, sales_df):
    res = parser.parse("Calculate ARR", sales_df)
    assert any(u.reason == "column_not_in_schema" and u.term == "ARR" for u in res.unresolved)


def test_q44_nps_out_of_schema(parser, churn_df):
    res = parser.parse("Show net promoter score", churn_df)
    assert any(u.reason == "column_not_in_schema" for u in res.unresolved)


# --- Conversational & Noise Queries (Q45 - Q47, Q50) ---

def test_q45_hello_copilot(parser, sales_df):
    res = parser.parse("Hello Copilot", sales_df)
    assert len(res.measures) == 0
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_q46_explain_dataset(parser, churn_df):
    res = parser.parse("Can you explain this dataset?", churn_df)
    assert len(res.measures) == 0
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_q47_single_column_notes_overview(parser, single_col_df):
    res = parser.parse("Give me an overview of the table", single_col_df)
    assert len(res.measures) == 0
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_q48_punctuation_handling(parser, sales_df):
    res = parser.parse("What's the sum(Total_Revenue) for Region: 'EMEA'???", sales_df)
    assert len(res.measures) == 1
    assert res.measures[0].column == "Total_Revenue"
    assert res.measures[0].explicit_aggregation == "sum"
    assert len(res.filters) == 1
    assert res.filters[0].column == "Region"
    assert res.filters[0].value == "EMEA"


def test_q49_typed_numeric_and_categorical_predicates(parser, churn_df):
    res = parser.parse("Monthly_Charges > 100 for Churn_Status = 'Yes'", churn_df)
    assert len(res.filters) == 2
    f_num = next(f for f in res.filters if f.column == "Monthly_Charges")
    assert f_num.operator == ">"
    assert f_num.value == 100.0
    assert f_num.value_type == "numeric"

    f_cat = next(f for f in res.filters if f.column == "Churn_Status")
    assert f_cat.operator == "="
    assert f_cat.value == "Yes"
    assert f_cat.value_type == "string"


def test_q50_whitespace_query(parser, sales_df):
    res = parser.parse("   ", sales_df)
    assert len(res.measures) == 0
    assert len(res.filters) == 0
    assert len(res.temporal_windows) == 0
    assert len(res.unresolved) == 0


def test_empty_dataframe_schema_edge_case(parser, empty_df):
    res = parser.parse("Show total revenue", empty_df)
    assert len(res.measures) == 0
    assert len(res.filters) == 0


def test_fail_closed_error_boundary(parser):
    # Pass an invalid object to test error boundary
    res = parser.parse("query", df=object())
    assert isinstance(res, SemanticTokensResponse)
    assert len(res.measures) == 0


def test_temporal_token_validation_rejects_unbound_mismatch():
    with pytest.raises(ValueError, match="Unbound date column binding"):
        TemporalToken(
            expression="2025",
            grain_status="complete",
            column_status="unbound",
            anchor_status="calendar_absolute",
            coverage_status="unknown",
            resolution_status="resolved",  # Invalid: unbound must result in unbound
            column=None,
            start_date="2025-01-01",
            end_date="2025-12-31",
            parsed_grain="year"
        )


def test_adversarial_fingerprint_blind_spots(parser):
    """
    Demonstrates mathematically why heuristic sampling cannot guarantee detection
    of arbitrary in-place mutations, validating the preferred unversioned architecture.
    """
    df = create_synthetic_sales_df()
    fp_baseline = parser._compute_df_fingerprint(df)

    # Adversarial test 1: Numeric value swap preserving column sum
    df_swap = df.copy()
    diff = 10.0
    df_swap.loc[0, "Units_Sold"] += diff
    df_swap.loc[1, "Units_Sold"] -= diff
    fp_swap = parser._compute_df_fingerprint(df_swap)
    assert fp_baseline == fp_swap, "Heuristic sum fingerprint failed to detect numeric value swap (blind spot proved)"

    # Adversarial test 2: Interior date modification preserving min/max boundaries
    df_date = df.copy()
    # Change an interior date (index 5)
    df_date.loc[5, "Order_Date"] = pd.Timestamp("2024-06-15")
    fp_date = parser._compute_df_fingerprint(df_date)
    assert fp_baseline == fp_date, "Heuristic date boundary fingerprint failed to detect interior date modification"

    # Adversarial test 3: Categorical modification outside sampled head/mid/tail indices
    df_cat = df.copy()
    # Sampled indices for 100 rows are 0, 50, 99. Modifying index 3:
    df_cat.loc[3, "Country"] = "Atlantis"
    fp_cat = parser._compute_df_fingerprint(df_cat)
    assert fp_baseline == fp_cat, "Heuristic categorical sample failed to detect off-sample modification"

    # Now verify preferred architecture: unversioned parsing avoids persistent cache reuse
    # so every adversarial mutation is guaranteed to be detected:
    res_cat = parser.parse("sales in Atlantis", df_cat)
    assert any(f.column == "Country" and f.value == "Atlantis" for f in res_cat.filters)


def test_schema_cache_invalidation_on_inplace_value_modification(parser):
    df = create_synthetic_sales_df()
    # 1. Parse initial state
    res1 = parser.parse("sales for EMEA", df)
    assert any(f.column == "Region" and f.value == "EMEA" for f in res1.filters)
    assert not any(f.value == "Antarctica" for f in res1.filters)

    # 2. Modify values in place without changing row count or column count
    original_rows, original_cols = len(df), len(df.columns)
    df.loc[df["Region"] == "EMEA", "Region"] = "Antarctica"
    df.loc[0, "Order_Date"] = pd.Timestamp("2018-05-15")
    assert len(df) == original_rows
    assert len(df.columns) == original_cols

    # 3. Parse again - must reflect updated categorical & temporal values
    res2 = parser.parse("sales for Antarctica in 2018", df)
    assert any(f.column == "Region" and f.value == "Antarctica" for f in res2.filters)
    assert not any(f.value == "EMEA" for f in res2.filters)
    assert len(res2.temporal_windows) == 1
    assert res2.temporal_windows[0].coverage_status == "in_coverage"


def test_schema_cache_lifecycle_version_and_explicit_invalidation(parser):
    df = create_synthetic_sales_df()
    # Parse with dataset_id and version
    res1 = parser.parse("sales for EMEA", df, dataset_id="ds-100", dataset_version="v1")
    assert any(f.column == "Region" and f.value == "EMEA" for f in res1.filters)
    assert ("versioned", "ds-100", "v1") in parser._schema_cache

    # Invalidate specific dataset
    parser.invalidate_cache(dataset_id="ds-100")
    assert ("versioned", "ds-100", "v1") not in parser._schema_cache

    # Invalidate all
    parser.parse("sales for EMEA", df, dataset_id="ds-200", dataset_version="v1")
    assert len(parser._schema_cache) > 0
    parser.invalidate_cache()
    assert len(parser._schema_cache) == 0


def test_schema_cache_lru_memory_management(parser):
    # Ensure obsolete entries do not accumulate indefinitely past MAX_CACHE_ENTRIES (128)
    for i in range(140):
        dummy_df = pd.DataFrame({"col_a": [i], "col_b": [f"val_{i}"]})
        parser.parse(f"show col a val_{i}", dummy_df, dataset_id=f"ds_{i}", dataset_version="1")

    assert len(parser._schema_cache) <= parser.MAX_CACHE_ENTRIES
    assert len(parser._schema_cache) == 128


# =====================================================================
# 3. Temporal Resolution Matrix Tests (9 Explicit Combinations)
# =====================================================================

def test_temporal_matrix_01_complete_calendar_absolute(parser, sales_df):
    # 1. Complete and anchored calendar range
    res = parser.parse("sales in 2025-Q1", sales_df)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.grain_status == "complete"
    assert tw.anchor_status == "calendar_absolute"
    assert tw.start_date == "2025-01-01"
    assert tw.end_date == "2025-03-31"


def test_temporal_matrix_02_partial_calendar_range(parser, sales_df):
    # 2. Partial calendar range (unanchored month with bound Order_Date)
    res = parser.parse("Orders placed in January", sales_df)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.grain_status == "partial"
    assert tw.anchor_status == "unanchored"
    assert tw.start_date is None
    assert tw.end_date is None
    assert tw.column == "Order_Date"
    assert tw.resolution_status == "unanchored"


def test_temporal_matrix_03_relative_anchored_range(parser, sales_df):
    # 3. Relative anchored range
    fixed_now = datetime(2025, 4, 1, 12, 0, 0, tzinfo=timezone.utc)
    res = parser.parse("activity in past 30 days", sales_df, request_timestamp=fixed_now)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.grain_status == "complete"
    assert tw.anchor_status == "relative_anchored"
    assert tw.start_date == "2025-03-02"
    assert tw.end_date == "2025-04-01"


def test_temporal_matrix_04_unanchored_relative_range(parser, sales_df):
    # 4. Unanchored relative/partial range
    # When date column is qualified by 'orders', it binds to Order_Date
    res = parser.parse("orders in Q2", sales_df)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.grain_status == "partial"
    assert tw.anchor_status == "unanchored"
    assert tw.column == "Order_Date"
    assert tw.resolution_status == "unanchored"

    # Direct Pydantic validation of partial resolution status when anchor is relative_anchored
    partial_token = TemporalToken(
        expression="current half",
        grain_status="partial",
        column_status="bound",
        anchor_status="relative_anchored",
        coverage_status="unknown",
        resolution_status="partial",
        column="Order_Date"
    )
    assert partial_token.resolution_status == "partial"


def test_temporal_matrix_05_ambiguous_date_column(parser, sales_df):
    # 5. Ambiguous date column
    res = parser.parse("transactions in 2024", sales_df)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.column_status == "ambiguous"
    assert tw.resolution_status == "ambiguous"
    assert "Order_Date" in tw.candidate_columns
    assert "Ship_Date" in tw.candidate_columns


def test_temporal_matrix_06_unbound_date_column(parser, single_col_df):
    # 6. Unbound date column
    res = parser.parse("revenue in 2024", single_col_df)
    assert len(res.temporal_windows) == 1
    tw = res.temporal_windows[0]
    assert tw.column_status == "unbound"
    assert tw.resolution_status == "unbound"
    assert tw.column is None


def test_temporal_matrix_07_in_coverage_range(parser, sales_df):
    # 7. In-coverage range
    res = parser.parse("shipments during 2022-Q4", sales_df)
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].coverage_status == "in_coverage"


def test_temporal_matrix_08_out_of_coverage_range(parser, sales_df):
    # 8. Out-of-coverage range
    res = parser.parse("shipments during 2010-Q1", sales_df)
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].coverage_status == "out_of_coverage"


def test_temporal_matrix_09_unknown_coverage(parser, sales_df):
    # 9. Unknown coverage (partial grain without bounds)
    res = parser.parse("orders in Q3", sales_df)
    assert len(res.temporal_windows) == 1
    assert res.temporal_windows[0].coverage_status == "unknown"


# =====================================================================
# 4. Latency & Performance Benchmark (Multi-size: 100, 10k, 100k rows)
# =====================================================================

def test_multi_size_performance_benchmark(parser):
    """
    Benchmarks cold-cache, warm-cache (p50, p95, p99), and fingerprint calculation
    across 100 rows, 10,000 rows, and 100,000 rows datasets.
    """
    import numpy as np

    def create_benchmark_df(n_rows: int) -> pd.DataFrame:
        np.random.seed(42)
        return pd.DataFrame({
            "Order_ID": np.arange(n_rows),
            "Region": np.random.choice(["EMEA", "APAC", "Americas"], n_rows),
            "Country": np.random.choice(["Germany", "France", "UK", "Japan"], n_rows),
            "Item_Type": np.random.choice(["Office Supplies", "Electronics"], n_rows),
            "Sales_Channel": np.random.choice(["Online", "Offline"], n_rows),
            "Order_Priority": np.random.choice(["High", "Medium", "Low"], n_rows),
            "Order_Date": pd.date_range("2024-01-01", periods=n_rows, freq="min"),
            "Ship_Date": pd.date_range("2024-01-02", periods=n_rows, freq="min"),
            "Units_Sold": np.random.randint(1, 1000, n_rows),
            "Unit_Price": np.random.uniform(10.0, 500.0, n_rows),
            "Unit_Cost": np.random.uniform(5.0, 300.0, n_rows),
            "Total_Revenue": np.random.uniform(100.0, 50000.0, n_rows),
            "Total_Cost": np.random.uniform(50.0, 30000.0, n_rows),
            "Total_Profit": np.random.uniform(10.0, 20000.0, n_rows),
        })

    sizes = [100, 10000, 100000]
    sample_queries = [
        "What is our total revenue?",
        "Calculate average profit in Germany for 2024",
        "Total revenue for EMEA in 2025-Q1",
        "Find maximum units sold",
        "Orders placed in January",
    ]

    print("\n" + "="*75)
    print("MULTI-SIZE EMPIRICAL PERFORMANCE BENCHMARK (100 vs 10,000 vs 100,000 rows)")
    print("="*75)

    for n in sizes:
        df_bench = create_benchmark_df(n)
        ds_id = f"ds-bench-{n}"
        ds_version = "v1"

        # 1. Measure Fingerprint Time
        t_fp0 = time.perf_counter()
        parser._compute_df_fingerprint(df_bench)
        fp_time_ms = (time.perf_counter() - t_fp0) * 1000

        # 2. Cold-Cache Latency (fresh parser, includes schema metadata extraction)
        p_cold = SemanticParser()
        t_cold0 = time.perf_counter()
        p_cold.parse(sample_queries[0], df_bench, dataset_id=ds_id, dataset_version=ds_version)
        cold_latency_ms = (time.perf_counter() - t_cold0) * 1000

        # 3. Warm-Cache Latency Distribution (production versioned path)
        iters = 1000 if n <= 10000 else 200
        latencies = []
        for i in range(iters):
            q = sample_queries[i % len(sample_queries)]
            t0 = time.perf_counter()
            p_cold.parse(q, df_bench, dataset_id=ds_id, dataset_version=ds_version)
            latencies.append((time.perf_counter() - t0) * 1000)

        avg_ms = float(np.mean(latencies))
        p50_ms = float(np.percentile(latencies, 50))
        p95_ms = float(np.percentile(latencies, 95))
        p99_ms = float(np.percentile(latencies, 99))

        print(
            f"Dataset: {n:,} rows x {len(df_bench.columns)} cols | Warm iterations: {iters}\n"
            f"  Fingerprint calculation: {fp_time_ms:.3f} ms\n"
            f"  Cold-cache latency:      {cold_latency_ms:.3f} ms\n"
            f"  Warm-cache avg:          {avg_ms:.3f} ms\n"
            f"  Warm-cache p50:          {p50_ms:.3f} ms\n"
            f"  Warm-cache p95:          {p95_ms:.3f} ms\n"
            f"  Warm-cache p99:          {p99_ms:.3f} ms\n"
            f"  Production cache mode:   versioned key lookup (dataset_id + version)\n"
        )

        # Invariant gates for warm cache
        assert avg_ms < 10.0, f"Average warm latency for {n} rows exceeded 10ms threshold"
        assert p95_ms < 20.0, f"p95 warm latency for {n} rows exceeded 20ms threshold"


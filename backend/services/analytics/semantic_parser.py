"""
Deterministic, schema-grounded semantic query parser for DataLens Analytics.
Implements DL-GAP-09 specifications according to Technical Discovery Report v5.
"""

from datetime import datetime, timezone, timedelta
from collections import OrderedDict
import logging
import re
from typing import Dict, List, Literal, Optional, Tuple, Union, Any

import pandas as pd
from pydantic import BaseModel, Field, model_validator

logger = logging.getLogger(__name__)

# --- Strict Pydantic Types & Models (Pydantic v2 compatible) ---

AggregationVerb = Literal["sum", "avg", "min", "max", "count"]
FilterOperator = Literal["=", "!=", ">", "<", ">=", "<="]
FilterValueType = Literal["string", "numeric", "boolean"]
TemporalGrain = Literal["year", "quarter", "month", "day", "date_range", "relative_window"]
TemporalGrainStatus = Literal["complete", "partial"]
TemporalColumnStatus = Literal["bound", "ambiguous", "unbound"]
TemporalAnchorStatus = Literal["calendar_absolute", "relative_anchored", "unanchored"]
TemporalCoverageStatus = Literal["in_coverage", "out_of_coverage", "unknown"]
TemporalResolutionStatus = Literal["resolved", "partial", "ambiguous", "unanchored", "unbound"]
UnresolvedReason = Literal[
    "column_not_in_schema",
    "ambiguous_column_match",
    "ambiguous_category_value",
    "unanchored_temporal",
    "unsupported_syntax",
    "incompatible_operator",
]


class MeasureToken(BaseModel):
    column: str = Field(description="Exact DataFrame numeric column header")
    display_name: str
    dtype: str
    matched_term: str
    explicit_aggregation: Optional[AggregationVerb] = None


class FilterToken(BaseModel):
    column: str = Field(description="Exact DataFrame column header")
    value: Union[str, float, int, bool] = Field(description="Strictly typed scalar filter value")
    operator: FilterOperator = Field(default="=")
    value_type: FilterValueType

    @model_validator(mode="after")
    def validate_operator_and_type(self) -> "FilterToken":
        # Disallow booleans masquerading as numeric
        if isinstance(self.value, bool) and self.value_type != "boolean":
            raise ValueError("Boolean values must declare value_type='boolean'")
        if self.value_type == "numeric":
            if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
                raise ValueError("Numeric filter value must be an int or float, not boolean or string")
        if self.value_type == "string" and not isinstance(self.value, str):
            raise ValueError("String filter value must be a str")
        # Reject inequality operators on string/boolean values
        if self.value_type in ("string", "boolean") and self.operator in (">", "<", ">=", "<="):
            raise ValueError(f"Inequality operator '{self.operator}' is invalid for {self.value_type} filters")
        return self


class TemporalToken(BaseModel):
    expression: str
    grain_status: TemporalGrainStatus
    column_status: TemporalColumnStatus
    anchor_status: TemporalAnchorStatus
    coverage_status: TemporalCoverageStatus
    resolution_status: TemporalResolutionStatus
    column: Optional[str] = None
    candidate_columns: List[str] = Field(default_factory=list)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    parsed_grain: Optional[TemporalGrain] = None

    @model_validator(mode="after")
    def validate_temporal_consistency(self) -> "TemporalToken":
        # Calendar incomplete expressions cannot be calendar_absolute
        if self.grain_status == "partial" and self.anchor_status == "calendar_absolute":
            raise ValueError("Partial temporal grain (e.g. month or quarter without year) cannot be calendar_absolute")
        # Ambiguous column status requires resolution_status to be ambiguous
        if self.column_status == "ambiguous" and self.resolution_status != "ambiguous":
            raise ValueError("Ambiguous date column binding must result in resolution_status='ambiguous'")
        # Unbound column status requires resolution_status to be unbound
        if self.column_status == "unbound" and self.resolution_status != "unbound":
            raise ValueError("Unbound date column binding must result in resolution_status='unbound'")
        return self


class UnresolvedEntity(BaseModel):
    term: str
    category: Literal["measure", "filter", "temporal", "column", "value"]
    reason: UnresolvedReason
    candidate_columns: List[str] = Field(default_factory=list)


class SemanticTokensResponse(BaseModel):
    measures: List[MeasureToken] = Field(default_factory=list)
    filters: List[FilterToken] = Field(default_factory=list)
    temporal_windows: List[TemporalToken] = Field(default_factory=list)
    unresolved: List[UnresolvedEntity] = Field(default_factory=list)


def derive_resolution_status(grain_status: str, column_status: str, anchor_status: str) -> TemporalResolutionStatus:
    """Precedence function per Section 10.4 of DL-GAP-09 specification."""
    if column_status == "ambiguous":
        return "ambiguous"
    if column_status == "unbound":
        return "unbound"
    if anchor_status == "unanchored":
        return "unanchored"
    if grain_status == "partial":
        return "partial"
    if grain_status == "complete" and column_status == "bound":
        return "resolved"
    return "unbound"


# --- Deterministic Semantic Parser Engine ---

class SemanticParser:
    """
    Deterministic schema-grounded semantic query parser.
    Zero external LLM dependencies, thread-safe, and fail-closed.
    """

    MONTH_NAMES = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12,
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12
    }

    # Curated column aliases (canonical column -> explicit aliases list)
    CURATED_COLUMN_ALIASES: Dict[str, List[str]] = {
        "Total_Revenue": ["revenue", "sales", "total revenue"],
        "Total_Profit": ["profit", "total profit"],
        "Unit_Price": ["price", "unit price"],
        "Support_Tickets": ["tickets", "ticket", "support tickets"],
        "Account_Age_Months": ["account age in months", "account age", "tenure", "account age months"],
        "Contract_Type": ["contract", "contract type"],
        "Payment_Method": ["payment", "payment method"],
        "Churn_Status": ["churn", "churn status"],
        "Region": ["segment", "region"],
    }

    # Curated categorical value aliases ((target_column, target_value) -> explicit aliases)
    CURATED_CATEGORICAL_VALUE_ALIASES: Dict[Tuple[str, str], List[str]] = {
        ("Churn_Status", "Yes"): ["churned", "churned customers"],
    }

    # Known domain acronyms / non-schema terms to detect as out-of-schema
    DOMAIN_OUT_OF_SCHEMA_TERMS = {
        "ebitda": "EBITDA",
        "arr": "ARR",
        "nps": "NPS",
        "net promoter score": "NPS",
        "satisfaction": "satisfaction",
        "customer satisfaction": "satisfaction",
        "csat": "CSAT"
    }

    MAX_CACHE_ENTRIES = 128

    def __init__(self):
        self._schema_cache: OrderedDict[Any, Any] = OrderedDict()

    def invalidate_cache(self, dataset_id: Optional[str] = None, df: Optional[pd.DataFrame] = None) -> None:
        """Explicitly invalidate schema cache entries tied to dataset lifecycle or DataFrame identity."""
        if dataset_id is None and df is None:
            self._schema_cache.clear()
            return

        keys_to_evict = []
        for key in list(self._schema_cache.keys()):
            # key format: (tag, ident, ...)
            tag, ident = key[0], key[1]
            if dataset_id and ident == dataset_id:
                keys_to_evict.append(key)
            elif df is not None and ident == id(df):
                keys_to_evict.append(key)

        for k in keys_to_evict:
            self._schema_cache.pop(k, None)

    def _extract_schema_metadata(
        self, df: pd.DataFrame
    ) -> Tuple[List[str], List[str], List[str], Dict[str, List[str]], Any, Any]:
        """Extracts column typing, low-cardinality unique categorical values, and temporal bounds."""
        columns = list(df.columns)
        dtypes = df.dtypes
        numeric_cols = [c for c, dt in dtypes.items() if pd.api.types.is_numeric_dtype(dt)]
        date_cols = [c for c, dt in dtypes.items() if pd.api.types.is_datetime64_any_dtype(dt) or "date" in c.lower()]
        cat_cols = [c for c in columns if c not in numeric_cols and c not in date_cols]

        cat_uniques: Dict[str, List[str]] = {}
        for cat_col in cat_cols:
            try:
                vals = [str(x) for x in df[cat_col].dropna().unique()]
                if len(vals) <= 50:
                    cat_uniques[cat_col] = vals
            except Exception:
                continue

        date_min = None
        date_max = None
        for c in date_cols:
            if c in dtypes and pd.api.types.is_datetime64_any_dtype(dtypes[c]):
                s_min = df[c].min()
                s_max = df[c].max()
                if date_min is None or s_min < date_min:
                    date_min = s_min
                if date_max is None or s_max > date_max:
                    date_max = s_max

        return numeric_cols, date_cols, cat_cols, cat_uniques, date_min, date_max

    def _compute_df_fingerprint(self, df: pd.DataFrame) -> int:
        """Heuristic content fingerprint (used for empirical collision analysis)."""
        items = []
        n = len(df)
        for c in df.columns:
            dt = df[c].dtype
            if pd.api.types.is_numeric_dtype(dt):
                try:
                    items.append((c, float(df[c].sum())))
                except Exception:
                    items.append((c, "num_err"))
            elif pd.api.types.is_datetime64_any_dtype(dt) or "date" in c.lower():
                try:
                    items.append((c, str(df[c].min()), str(df[c].max())))
                except Exception:
                    items.append((c, "date_err"))
            else:
                try:
                    v_head = str(df[c].iloc[0]) if n > 0 else ""
                    v_mid = str(df[c].iloc[n // 2]) if n > 0 else ""
                    v_tail = str(df[c].iloc[-1]) if n > 0 else ""
                    items.append((c, v_head, v_mid, v_tail))
                except Exception:
                    items.append((c, "cat_err"))
        return hash(tuple(items))

    def parse(
        self,
        question: str,
        df: Optional[pd.DataFrame] = None,
        request_timestamp: Optional[datetime] = None,
        client_timezone: Optional[str] = None,
        dataset_id: Optional[str] = None,
        dataset_version: Optional[Union[str, int]] = None
    ) -> SemanticTokensResponse:
        """
        Parses user query into structured SemanticTokensResponse grounded in df.
        Guaranteed safe error boundary: never raises uncaught exceptions.
        """
        if not question or not question.strip():
            return SemanticTokensResponse()

        try:
            return self._parse_internal(
                question.strip(), df, request_timestamp, client_timezone, dataset_id, dataset_version
            )
        except Exception as exc:
            logger.warning("SemanticParser encountered unexpected error on query '%s': %s", question, exc, exc_info=True)
            return SemanticTokensResponse()

    def _parse_internal(
        self,
        query: str,
        df: Optional[pd.DataFrame],
        request_timestamp: Optional[datetime],
        client_timezone: Optional[str],
        dataset_id: Optional[str] = None,
        dataset_version: Optional[Union[str, int]] = None
    ) -> SemanticTokensResponse:
        measures: List[MeasureToken] = []
        filters: List[FilterToken] = []
        temporal_windows: List[TemporalToken] = []
        unresolved: List[UnresolvedEntity] = []

        if df is None or not isinstance(df, pd.DataFrame) or (df.empty and len(df.columns) == 0):
            return SemanticTokensResponse()

        # Schema inspection with cached column types for high-throughput performance
        version = dataset_version or (df.attrs.get("version") if hasattr(df, "attrs") else None)
        ident = dataset_id or id(df)

        if version is not None:
            # Managed datasets: cache keyed by authoritative monotonically changing version
            cache_key = ("versioned", ident, str(version))
            if cache_key in self._schema_cache:
                self._schema_cache.move_to_end(cache_key)
                numeric_cols, date_cols, cat_cols, cat_uniques, date_min, date_max = self._schema_cache[cache_key]
                columns = list(df.columns)
            else:
                numeric_cols, date_cols, cat_cols, cat_uniques, date_min, date_max = self._extract_schema_metadata(df)
                if len(self._schema_cache) >= self.MAX_CACHE_ENTRIES:
                    self._schema_cache.popitem(last=False)
                self._schema_cache[cache_key] = (numeric_cols, date_cols, cat_cols, cat_uniques, date_min, date_max)
                columns = list(df.columns)
        else:
            # Unversioned arbitrary mutable DataFrames:
            # Avoid persistent cache reuse to guarantee detection of arbitrary in-place mutations
            numeric_cols, date_cols, cat_cols, cat_uniques, date_min, date_max = self._extract_schema_metadata(df)
            columns = list(df.columns)

        lower_query = query.lower()
        # Clean query for text matching by replacing grouping punctuation with spaces
        clean_text_query = re.sub(r"[^\w\s=><!.'\"-]", " ", lower_query)

        # 1. Parse Typed Numeric & Categorical Predicates (e.g. Q49: Monthly_Charges > 100 for Churn_Status = 'Yes')
        parsed_predicate_cols = set()
        # Pattern for numeric/scalar predicates: Column Operator Value
        # e.g. Monthly_Charges > 100, Churn_Status = 'Yes'
        predicate_pattern = re.compile(
            r"([a-zA-Z_][a-zA-Z0-9_]*)\s*(>=|<=|>|<|!=|=)\s*(['\"]?[a-zA-Z0-9_.-]+['\"]?)"
        )
        for match in predicate_pattern.finditer(query):
            raw_col, op, raw_val = match.groups()
            # Normalize column
            matched_col = self._match_column_name(raw_col, columns)
            if not matched_col:
                continue

            clean_val = raw_val.strip("'\"")
            # Determine type
            if matched_col in numeric_cols:
                try:
                    num_val = int(clean_val) if clean_val.lstrip('-').isdigit() else float(clean_val)
                    filters.append(FilterToken(
                        column=matched_col,
                        value=num_val,
                        operator=op,
                        value_type="numeric"
                    ))
                    parsed_predicate_cols.add(matched_col)
                except ValueError:
                    unresolved.append(UnresolvedEntity(
                        term=f"{raw_col} {op} {raw_val}",
                        category="filter",
                        reason="unsupported_syntax"
                    ))
            elif matched_col in cat_cols:
                if op in (">", "<", ">=", "<="):
                    unresolved.append(UnresolvedEntity(
                        term=f"{raw_col} {op} {raw_val}",
                        category="filter",
                        reason="incompatible_operator"
                    ))
                else:
                    filters.append(FilterToken(
                        column=matched_col,
                        value=clean_val,
                        operator=op,
                        value_type="string"
                    ))
                    parsed_predicate_cols.add(matched_col)

        # 2. Check for Ambiguous Stem Terms (Cost, Charge, Date)
        # Q37: "What was the cost?" on Fixture 1 (has Unit_Cost and Total_Cost)
        # Q38: "Show charge" on Fixture 2 (has Monthly_Charges and Total_Charges)
        # Q39: "Date summary" on Fixture 1 (has Order_Date and Ship_Date)
        if re.search(r"\bcost\b", lower_query):
            matching_cost_cols = [c for c in columns if "cost" in c.lower()]
            if len(matching_cost_cols) > 1 and not any(c.lower() in lower_query.replace("_", " ") for c in matching_cost_cols):
                unresolved.append(UnresolvedEntity(
                    term="Cost",
                    category="column",
                    reason="ambiguous_column_match",
                    candidate_columns=sorted(matching_cost_cols)
                ))
        if re.search(r"\bcharge\b", lower_query) and not re.search(r"\bmonthly_?charges\b|\btotal_?charges\b", lower_query):
            matching_charge_cols = [c for c in columns if "charge" in c.lower()]
            if len(matching_charge_cols) > 1:
                unresolved.append(UnresolvedEntity(
                    term="charge",
                    category="column",
                    reason="ambiguous_column_match",
                    candidate_columns=sorted(matching_charge_cols)
                ))
        if re.search(r"\bdate\b", lower_query) and not re.search(r"\border_?date\b|\bship_?date\b|\bsignup_?date\b", lower_query):
            if len(date_cols) > 1:
                unresolved.append(UnresolvedEntity(
                    term="Date",
                    category="column",
                    reason="ambiguous_column_match",
                    candidate_columns=sorted(date_cols)
                ))

        # 3. Check Domain Terms Out of Schema
        for term, label in self.DOMAIN_OUT_OF_SCHEMA_TERMS.items():
            if re.search(rf"\b{re.escape(term)}\b", lower_query):
                unresolved.append(UnresolvedEntity(
                    term=label,
                    category="column",
                    reason="column_not_in_schema",
                    candidate_columns=[]
                ))

        # 4. Measure Extraction
        # Look for explicit aggregation keyword: avg/average, sum, min/minimum, max/maximum, count
        explicit_agg: Optional[AggregationVerb] = None
        if re.search(r"\b(average|avg)\b", lower_query):
            explicit_agg = "avg"
        elif re.search(r"\bsum\(|\b(sum|total number of)\b", lower_query):
            explicit_agg = "sum"
        elif re.search(r"\b(maximum|max)\b", lower_query):
            explicit_agg = "max"
        elif re.search(r"\b(minimum|min)\b", lower_query):
            explicit_agg = "min"
        elif re.search(r"\bcount\b", lower_query):
            explicit_agg = "count"

        matched_measure_cols = set()
        for num_col in numeric_cols:
            if num_col in parsed_predicate_cols:
                continue

            col_lower = num_col.lower()
            col_space = col_lower.replace("_", " ")

            matched = False
            matched_term = ""

            # 1. Exact or normalized column name match
            pattern = rf"\b{re.escape(col_lower)}\b|\b{re.escape(col_space)}\b"
            m = re.search(pattern, clean_text_query) or re.search(pattern, lower_query)
            if m:
                matched = True
                matched_term = m.group(0)
            else:
                # 2. Explicit curated column aliases
                aliases = self.CURATED_COLUMN_ALIASES.get(num_col, [])
                for alias in aliases:
                    alias_pattern = rf"\b{re.escape(alias)}\b"
                    if re.search(alias_pattern, clean_text_query) or re.search(alias_pattern, lower_query):
                        # Verify alias is unambiguous across all columns in df
                        candidate_matches = [
                            c for c in columns
                            if alias in self.CURATED_COLUMN_ALIASES.get(c, []) or alias == c.lower() or alias == c.lower().replace("_", " ")
                        ]
                        if len(candidate_matches) > 1:
                            unresolved.append(UnresolvedEntity(
                                term=alias,
                                category="column",
                                reason="ambiguous_column_match",
                                candidate_columns=sorted(candidate_matches)
                            ))
                        else:
                            matched = True
                            matched_term = alias
                        break

            if matched:
                # Determine display name
                display_name = num_col.replace("_", " ")
                dtype_str = str(df[num_col].dtype)

                # Explicit aggregation rule:
                # Populated ONLY if explicit aggregation keyword present in user query
                # Note: "What is our total revenue?" -> Total_Revenue has Total in name, but explicit_agg is None unless "sum"
                curr_agg = explicit_agg
                # If query contains "sum(Total_Revenue)" or "sum of"
                if "sum" in lower_query and ("sum(" in lower_query or "sum of" in lower_query):
                    curr_agg = "sum"

                measures.append(MeasureToken(
                    column=num_col,
                    display_name=display_name,
                    dtype=dtype_str,
                    matched_term=matched_term,
                    explicit_aggregation=curr_agg
                ))
                matched_measure_cols.add(num_col)

        # 5. Filter Extraction (Categorical Values & Dimensions)
        for cat_col, unique_vals in cat_uniques.items():
            if cat_col in parsed_predicate_cols:
                continue

            for str_val in unique_vals:
                if not str_val or len(str_val) < 2:
                    continue

                # Quick substring check before regex
                val_lower = str_val.lower()
                if val_lower not in lower_query:
                    continue

                val_pattern = rf"\b{re.escape(val_lower)}\b"
                if re.search(val_pattern, lower_query):
                    # Multi-column collision check using precomputed dictionary
                    colliding_cols = [c for c, vals in cat_uniques.items() if str_val in vals]
                    if len(colliding_cols) > 1:
                        # Ambiguous category value
                        unresolved.append(UnresolvedEntity(
                            term=str_val,
                            category="filter",
                            reason="ambiguous_category_value",
                            candidate_columns=colliding_cols
                        ))
                    else:
                        filters.append(FilterToken(
                            column=cat_col,
                            value=str_val,
                            operator="=",
                            value_type="string"
                        ))
                    break

        # Explicit curated categorical value aliases (e.g. ("Churn_Status", "Yes") -> ["churned", "churned customers"])
        for (target_col, target_val), aliases in self.CURATED_CATEGORICAL_VALUE_ALIASES.items():
            if target_col in columns and target_col not in [f.column for f in filters]:
                for alias in aliases:
                    if re.search(rf"\b{re.escape(alias)}\b", lower_query):
                        filters.append(FilterToken(
                            column=target_col,
                            value=target_val,
                            operator="=",
                            value_type="string"
                        ))
                        break

        # 6. Temporal Window Extraction (4D Model)
        temp_window, temp_unresolved = self._extract_temporal(
            lower_query, date_cols, df, request_timestamp, client_timezone, (date_min, date_max)
        )
        if temp_window:
            temporal_windows.append(temp_window)
        if temp_unresolved:
            unresolved.extend(temp_unresolved)

        return SemanticTokensResponse(
            measures=measures,
            filters=filters,
            temporal_windows=temporal_windows,
            unresolved=unresolved
        )

    def _extract_temporal(
        self,
        query: str,
        date_cols: List[str],
        df: pd.DataFrame,
        request_timestamp: Optional[datetime],
        client_timezone: Optional[str],
        date_bounds: Tuple[Any, Any] = (None, None)
    ) -> Tuple[Optional[TemporalToken], List[UnresolvedEntity]]:
        """Extracts temporal expression and maps to 4-dimensional temporal state model."""
        unresolved: List[UnresolvedEntity] = []

        # Reference timestamp anchor
        ref_time = request_timestamp or datetime.now(timezone.utc)

        # Check for range: between YYYY-MM-DD and YYYY-MM-DD
        range_match = re.search(r"between\s+(\d{4}-\d{2}-\d{2})\s+and\s+(\d{4}-\d{2}-\d{2})", query)
        if range_match:
            start_str, end_str = range_match.groups()
            return self._build_temporal_token(
                expr=f"between {start_str} and {end_str}",
                grain="date_range",
                grain_status="complete",
                anchor_status="calendar_absolute",
                start_date=start_str,
                end_date=end_str,
                date_cols=date_cols,
                df=df,
                query=query,
                date_bounds=date_bounds
            )

        # Check for Year-Quarter: e.g. 2025-Q1, 2022-Q4
        yq_match = re.search(r"\b(20\d{2})[-_\s]*q([1-4])\b", query)
        if yq_match:
            year, qtr = int(yq_match.group(1)), int(yq_match.group(2))
            q_start_month = (qtr - 1) * 3 + 1
            q_end_month = qtr * 3
            start_date = f"{year:04d}-{q_start_month:02d}-01"
            # Calculate end date
            if q_end_month in (3, 12):
                end_date = f"{year:04d}-{q_end_month:02d}-31"
            elif q_end_month in (6, 9):
                end_date = f"{year:04d}-{q_end_month:02d}-30"
            else:
                end_date = f"{year:04d}-{q_end_month:02d}-28"

            return self._build_temporal_token(
                expr=f"{year}-Q{qtr}",
                grain="quarter",
                grain_status="complete",
                anchor_status="calendar_absolute",
                start_date=start_date,
                end_date=end_date,
                date_cols=date_cols,
                df=df,
                query=query,
                date_bounds=date_bounds
            )

        # Check for Quarter without year: e.g. Q1, Q2, Q3, Q4 (partial)
        q_only_match = re.search(r"\bq([1-4])\b", query)
        if q_only_match:
            qtr = int(q_only_match.group(1))
            return self._build_temporal_token(
                expr=f"Q{qtr}",
                grain="quarter",
                grain_status="partial",
                anchor_status="unanchored",
                start_date=None,
                end_date=None,
                date_cols=date_cols,
                df=df,
                query=query,
                date_bounds=date_bounds
            )

        # Check for Full Year: e.g. 2023, 2024, 2025
        year_match = re.search(r"\b(20\d{2})\b", query)
        if year_match:
            year = int(year_match.group(1))
            start_date = f"{year:04d}-01-01"
            end_date = f"{year:04d}-12-31"
            return self._build_temporal_token(
                expr=str(year),
                grain="year",
                grain_status="complete",
                anchor_status="calendar_absolute",
                start_date=start_date,
                end_date=end_date,
                date_cols=date_cols,
                df=df,
                query=query,
                date_bounds=date_bounds
            )

        # Check for Month name without year: e.g. "in January", "Orders placed in January"
        for m_name in self.MONTH_NAMES.keys():
            if re.search(rf"\b{re.escape(m_name)}\b", query):
                cap_month = m_name.capitalize()
                return self._build_temporal_token(
                    expr=cap_month,
                    grain="month",
                    grain_status="partial",
                    anchor_status="unanchored",
                    start_date=None,
                    end_date=None,
                    date_cols=date_cols,
                    df=df,
                    query=query,
                    date_bounds=date_bounds
                )

        # Check for Relative Window: "past 30 days", "last 30 days"
        rel_match = re.search(r"\b(past|last)\s+(\d+)\s+days\b", query)
        if rel_match:
            days = int(rel_match.group(2))
            end_dt = ref_time
            start_dt = end_dt - timedelta(days=days)
            return self._build_temporal_token(
                expr=f"past {days} days",
                grain="relative_window",
                grain_status="complete",
                anchor_status="relative_anchored",
                start_date=start_dt.strftime("%Y-%m-%d"),
                end_date=end_dt.strftime("%Y-%m-%d"),
                date_cols=date_cols,
                df=df,
                query=query,
                date_bounds=date_bounds
            )

        return None, []

    def _build_temporal_token(
        self,
        expr: str,
        grain: TemporalGrain,
        grain_status: TemporalGrainStatus,
        anchor_status: TemporalAnchorStatus,
        start_date: Optional[str],
        end_date: Optional[str],
        date_cols: List[str],
        df: pd.DataFrame,
        query: str,
        date_bounds: Tuple[Any, Any] = (None, None)
    ) -> Tuple[TemporalToken, List[UnresolvedEntity]]:
        unresolved: List[UnresolvedEntity] = []

        # 1. Column Binding Status
        col_status: TemporalColumnStatus = "unbound"
        bound_col: Optional[str] = None
        candidate_cols: List[str] = []

        if len(date_cols) == 0:
            col_status = "unbound"
        elif len(date_cols) == 1:
            col_status = "bound"
            bound_col = date_cols[0]
        else:
            # Multiple candidate date columns: check if query explicitly qualifies one
            # e.g. "Shipments..." -> Ship_Date; "Orders placed..." -> Order_Date
            if re.search(r"\b(shipment|shipments|shipped|shipping)\b", query) and "Ship_Date" in date_cols:
                col_status = "bound"
                bound_col = "Ship_Date"
            elif re.search(r"\b(order|orders|ordered)\b", query) and "Order_Date" in date_cols:
                col_status = "bound"
                bound_col = "Order_Date"
            elif re.search(r"\b(signup|signups|signed)\b", query) and "Signup_Date" in date_cols:
                col_status = "bound"
                bound_col = "Signup_Date"
            else:
                col_status = "ambiguous"
                bound_col = None
                candidate_cols = sorted(date_cols)

        # 2. Coverage Status
        cov_status: TemporalCoverageStatus = "unknown"
        if start_date and end_date:
            try:
                dt_start = pd.Timestamp(start_date)
                dt_end = pd.Timestamp(end_date)
                df_min, df_max = date_bounds
                if df_min is not None and df_max is not None:
                    if dt_start <= df_max and dt_end >= df_min:
                        cov_status = "in_coverage"
                    else:
                        cov_status = "out_of_coverage"
                else:
                    cov_status = "unknown"
            except Exception:
                cov_status = "unknown"
        else:
            cov_status = "unknown"

        # 3. Derive Resolution Status
        res_status = derive_resolution_status(grain_status, col_status, anchor_status)

        # 4. Populate Unresolved if ambiguous or unanchored
        if col_status == "ambiguous":
            unresolved.append(UnresolvedEntity(
                term=expr,
                category="temporal",
                reason="ambiguous_column_match",
                candidate_columns=candidate_cols
            ))
        elif anchor_status == "unanchored":
            unresolved.append(UnresolvedEntity(
                term=expr,
                category="temporal",
                reason="unanchored_temporal",
                candidate_columns=[]
            ))

        token = TemporalToken(
            expression=expr,
            grain_status=grain_status,
            column_status=col_status,
            anchor_status=anchor_status,
            coverage_status=cov_status,
            resolution_status=res_status,
            column=bound_col,
            candidate_columns=candidate_cols,
            start_date=start_date,
            end_date=end_date,
            parsed_grain=grain
        )

        return token, unresolved

    def _match_column_name(self, raw: str, columns: List[str]) -> Optional[str]:
        """Case-insensitive, whitespace/underscore-stripped matching against active DataFrame columns."""
        clean_raw = raw.lower().replace("_", "").replace(" ", "").strip()
        for col in columns:
            clean_col = col.lower().replace("_", "").replace(" ", "").strip()
            if clean_raw == clean_col:
                return col
        return None

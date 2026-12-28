import re
import math
import time
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union
import pandas as pd
import numpy as np

try:
    from backend.schemas.analytics import CalculationTrace, OPERATION_LABELS
except ImportError:
    from schemas.analytics import CalculationTrace, OPERATION_LABELS

logger = logging.getLogger(__name__)


def _format_filter_clauses(applied_filters: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """Deterministically convert applied_filters into formula WHERE text and safe Pandas boolean mask string.

    Returns:
        (where_clause, pandas_filter_expr)
        - where_clause: e.g. " WHERE Country in ['Germany'] AND Total Revenue >= 100" (or "" if empty)
        - pandas_filter_expr: e.g. "(df['Country'].isin(['Germany'])) & (df['Total Revenue'] >= 100)" (or "" if empty)
    """
    if not applied_filters or not isinstance(applied_filters, dict):
        return "", ""

    where_parts: List[str] = []
    pandas_parts: List[str] = []

    for col, cond in applied_filters.items():
        col_str = str(col)
        col_repr = repr(col_str)
        if isinstance(cond, dict):
            if "outside" in cond or "outliers" in cond:
                bounds = cond.get("outside") or cond.get("outliers")
                if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
                    lo, hi = bounds
                    where_parts.append(f"({col_str} < {lo} OR {col_str} > {hi})")
                    pandas_parts.append(f"((df[{col_repr}] < {lo}) | (df[{col_repr}] > {hi}))")
            elif "range" in cond and isinstance(cond["range"], (list, tuple)) and len(cond["range"]) == 2:
                lo, hi = cond["range"]
                where_parts.append(f"{col_str} BETWEEN {lo} AND {hi}")
                pandas_parts.append(f"((df[{col_repr}] >= {lo}) & (df[{col_repr}] <= {hi}))")
            else:
                for op, val in cond.items():
                    if op in ("min", ">="):
                        where_parts.append(f"{col_str} >= {val}")
                        pandas_parts.append(f"(df[{col_repr}] >= {val})")
                    elif op in (">",):
                        where_parts.append(f"{col_str} > {val}")
                        pandas_parts.append(f"(df[{col_repr}] > {val})")
                    elif op in ("max", "<="):
                        where_parts.append(f"{col_str} <= {val}")
                        pandas_parts.append(f"(df[{col_repr}] <= {val})")
                    elif op in ("<",):
                        where_parts.append(f"{col_str} < {val}")
                        pandas_parts.append(f"(df[{col_repr}] < {val})")
                    elif op in ("==", "eq"):
                        where_parts.append(f"{col_str} == {repr(val)}")
                        pandas_parts.append(f"(df[{col_repr}] == {repr(val)})")
                    elif op in ("!=", "ne"):
                        where_parts.append(f"{col_str} != {repr(val)}")
                        pandas_parts.append(f"(df[{col_repr}] != {repr(val)})")
        elif isinstance(cond, list):
            where_parts.append(f"{col_str} in {repr(cond)}")
            pandas_parts.append(f"(df[{col_repr}].isin({repr(cond)}))")
        else:
            where_parts.append(f"{col_str} == {repr(cond)}")
            pandas_parts.append(f"(df[{col_repr}] == {repr(cond)})")

    if not where_parts:
        return "", ""

    where_clause = " WHERE " + " AND ".join(where_parts)
    pandas_filter_expr = " & ".join(pandas_parts)
    return where_clause, pandas_filter_expr


class AnalyticsEngine:
    """Performs deterministic statistical operations on pandas DataFrames based on user queries."""

    def __init__(self):
        # Operations mapped to keywords (regex word boundaries will be used)
        self.op_keywords = {
            "mean": ["average", "mean", "avg"],
            "median": ["median"],
            "sum": ["sum", "total", "summation"],
            "min": ["minimum", "min", "lowest", "smallest"],
            "max": ["maximum", "max", "highest", "largest"],
            "count": ["count", "how many", "number of"],
            "std": ["standard deviation", "std", "stdev"],
            "variance": ["variance", "var"],
            "percentage": ["percentage", "percent", "%"],
            "correlation": ["correlation", "correlate", "corr"],
        }

    def _detect_operation(self, query: str) -> Optional[str]:
        query_lower = query.lower()

        for op, keywords in self.op_keywords.items():
            for kw in keywords:
                if kw == "%":
                    if "%" in query_lower:
                        return op
                elif re.search(r'\b' + re.escape(kw) + r'\b', query_lower):
                    return op
        return None

    def _is_numeric(self, series: pd.Series) -> bool:
        return pd.api.types.is_numeric_dtype(series)

    def _resolve_column(self, query: str, df: pd.DataFrame, numeric_only: bool = False, exclude: list = None) -> Optional[str]:
        query_lower = query.lower()
        cols = list(df.columns)
        if exclude:
            cols = [c for c in cols if c not in exclude]

        matched_cols = []
        for col in cols:
            col_lower = str(col).lower()
            if numeric_only and not self._is_numeric(df[col]):
                continue
            pattern = r'(?:^|\W)' + re.escape(col_lower) + r'(?:$|\W)'
            if re.search(pattern, query_lower):
                matched_cols.append(col)

        if not matched_cols:
            return None

        if len(matched_cols) > 1:
            for col in matched_cols:
                if str(col).lower() == query_lower.strip():
                    return col
            matched_cols.sort(key=len, reverse=True)
            return matched_cols[0]

        return matched_cols[0]

    def _resolve_two_columns(self, query: str, df: pd.DataFrame) -> Tuple[Optional[str], Optional[str]]:
        query_lower = query.lower()
        cols = list(df.columns)
        matched_cols = []
        for col in cols:
            col_lower = str(col).lower()
            pattern = r'(?:^|\W)' + re.escape(col_lower) + r'(?:$|\W)'
            if re.search(pattern, query_lower):
                matched_cols.append(col)
                if len(matched_cols) == 2:
                    break
        if len(matched_cols) == 2:
            return matched_cols[0], matched_cols[1]
        elif len(matched_cols) == 1:
            return matched_cols[0], None
        return None, None

    MAX_GROUPED_BUCKETS = 50
    _STRICT_GROUP_PHRASE_RE = re.compile(
        r"\b(?:for\s+each|grouped\s+by|group\s+by|broken\s+down\s+by|breakdown\s+by|across\s+each|per)\s+(?:the\s+)?([a-z0-9_][a-z0-9_\s-]{0,48})",
        re.IGNORECASE,
    )
    _BY_GROUP_PHRASE_RE = re.compile(
        r"\bby\s+(?:the\s+)?([a-z0-9_][a-z0-9_\s-]{0,48})",
        re.IGNORECASE,
    )

    def _match_column_in_fragment(
        self,
        fragment: str,
        df: pd.DataFrame,
        exclude: Optional[List[str]] = None,
    ) -> Optional[str]:
        """Match the longest DataFrame column appearing at the start of a grouping phrase fragment."""
        frag_clean = re.sub(r"[?.!,;:]+$", "", (fragment or "").strip()).lower()
        if not frag_clean:
            return None

        excluded = set(exclude or [])
        candidates = [c for c in df.columns if c not in excluded]
        # Prefer longest column names first to avoid prefix collisions
        candidates.sort(key=lambda c: len(str(c)), reverse=True)

        for col in candidates:
            col_lower = str(col).lower()
            col_spaced = col_lower.replace("_", " ")
            for variant in (col_lower, col_spaced):
                if re.match(r"^" + re.escape(variant) + r"(?:$|[\W])", frag_clean):
                    return col
                # Simple plural match (e.g. "for each regions" -> "region")
                if not variant.endswith("s") and re.match(
                    r"^" + re.escape(variant + "s") + r"(?:$|[\W])", frag_clean
                ):
                    return col
        return None

    def _detect_explicit_group_by(
        self,
        query: str,
        df: pd.DataFrame,
        exclude: Optional[List[str]] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Detect explicit grouped-breakdown phrasing in a natural-language query.

        Returns:
            (matched_column, unresolved_candidate)
            - If a real DataFrame column is matched: (col, None)
            - If a strict grouping phrase ('for each', 'per', 'grouped by', ...) names a column
              not in df.columns: (None, candidate_token) so callers fail explicitly instead of
              silently falling back to a global total.
            - Otherwise: (None, None)
        """
        if not query or df.empty:
            return None, None

        # 1. Strict grouping phrases first (highest confidence)
        for match in self._STRICT_GROUP_PHRASE_RE.finditer(query):
            fragment = match.group(1)
            matched = self._match_column_in_fragment(fragment, df, exclude=exclude)
            if matched is not None:
                return matched, None
            # Extract leading candidate term for clear error reporting
            raw_token = re.split(r"\s+(?:in|on|from|where|with|for|of|and|or|to|over|during|between)\b|[?.!,;:]", fragment.strip(), maxsplit=1)[0].strip()
            if raw_token:
                # Ignore generic row-count nouns like "row" / "record" when unmatched? No, "for each unknown" should report unresolved.
                return None, raw_token

        # 2. General "by <column>" phrasing (only when matching an actual column in df)
        for match in self._BY_GROUP_PHRASE_RE.finditer(query):
            fragment = match.group(1)
            matched = self._match_column_in_fragment(fragment, df, exclude=exclude)
            if matched is not None:
                return matched, None

        return None, None

    def _resolve_group_value(self, query: str, df: pd.DataFrame, col: str) -> Optional[Any]:
        if col not in df.columns:
            return None
        query_lower = query.lower()
        unique_vals = df[col].dropna().unique()
        for val in unique_vals:
            if isinstance(val, str) and val.lower() in query_lower:
                return val
        return None

    def _safe_float(self, value: Any) -> Any:
        if pd.isna(value) or math.isinf(value) or math.isnan(value):
            return None
        if isinstance(value, (np.floating, float)):
            return float(round(value, 4))
        if isinstance(value, (np.integer, int)):
            return int(value)
        return value

    def analyze(
        self,
        query: str,
        df: pd.DataFrame,
        dataset_id: Optional[str] = None,
        dataset_version: Optional[str] = None,
        total_row_count: Optional[int] = None,
        applied_filters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute deterministic analytics query and capture verifiable CalculationTrace.

        Args:
            query: Natural language user question.
            df: Filtered or full Pandas DataFrame.
            dataset_id: Exact dataset ID.
            dataset_version: Authoritative dataset version or timestamp.
            total_row_count: Pre-filter total dataset row count.
            applied_filters: Normalized snapshot of active filters.

        Returns:
            Dictionary containing legacy analytics keys and typed 'calculation_trace'.
        """
        t0 = time.perf_counter()

        if df.empty:
            return {"error": "Dataset is empty."}

        operation = self._detect_operation(query)
        if not operation:
            return {"error": "No supported analytical operation detected."}

        clean_dataset_id = str(dataset_id).strip() if dataset_id else "unknown"
        clean_dataset_version = str(dataset_version).strip() if dataset_version else None
        filter_rows = len(df)
        eff_total_rows = int(total_row_count) if total_row_count is not None and total_row_count >= 0 else filter_rows
        if eff_total_rows < filter_rows:
            eff_total_rows = filter_rows
        clean_filters = applied_filters if isinstance(applied_filters, dict) else {}
        where_clause, pandas_filter_expr = _format_filter_clauses(clean_filters)

        def _build_trace(
            canonical_op: str,
            sanitized_val: Any,
            formula_str: str,
            pandas_expr_str: str,
            sample_size_valid: int,
            null_count_excluded: int,
            target_col: Optional[str] = None,
            sec_col: Optional[str] = None,
            grp_col: Optional[str] = None,
            grp_val: Optional[str] = None,
            tgt_val: Optional[Any] = None,
            input_params: Optional[Dict[str, Any]] = None,
            target_column: Optional[str] = None,
        ) -> Optional[Dict[str, Any]]:
            duration_ms = max(0.0, round((time.perf_counter() - t0) * 1000, 3))
            op_label = OPERATION_LABELS.get(canonical_op, canonical_op.replace("_", " ").title())
            resolved_target_col = target_column if target_column is not None else target_col
            try:
                trace = CalculationTrace(
                    dataset_id=clean_dataset_id,
                    dataset_version=clean_dataset_version,
                    operation=canonical_op,
                    operation_label=op_label,
                    target_column=resolved_target_col,
                    secondary_column=sec_col,
                    group_by_column=grp_col,
                    group_value=grp_val,
                    target_value=tgt_val,
                    input_parameters=input_params or {},
                    applied_filters=clean_filters,
                    total_row_count=eff_total_rows,
                    filter_row_count=filter_rows,
                    sample_size_valid=sample_size_valid,
                    null_count_excluded=null_count_excluded,
                    value=sanitized_val,
                    formula=formula_str,
                    equivalent_pandas_expression=pandas_expr_str,
                    duration_ms=duration_ms,
                    source_function="AnalyticsEngine.analyze",
                )
                return trace.model_dump(mode="json")
            except Exception as trace_err:
                logger.warning("Failed to construct CalculationTrace: %s", trace_err)
                return None

        if operation == "correlation":
            col1, col2 = self._resolve_two_columns(query, df)
            if not col1 or not col2:
                return {"error": "Correlation requires two columns to be identified in the query.", "operation": operation}
            if not self._is_numeric(df[col1]) or not self._is_numeric(df[col2]):
                return {"error": f"Both columns must be numeric.", "operation": operation}
            valid_df = df[[col1, col2]].dropna()
            if len(valid_df) < 2 or valid_df[col1].std() == 0 or valid_df[col2].std() == 0:
                return {"error": "Insufficient valid data for correlation.", "operation": operation}

            corr_val = self._safe_float(valid_df[col1].corr(valid_df[col2]))
            sample_size_valid = len(valid_df)
            null_count_excluded = filter_rows - sample_size_valid
            formula_str = f"Correlation({col1}, {col2}){where_clause}"
            if pandas_filter_expr:
                pandas_expr_str = f"df[{pandas_filter_expr}][[{repr(col1)}, {repr(col2)}]].dropna().corr().iloc[0, 1]"
            else:
                pandas_expr_str = f"df[[{repr(col1)}, {repr(col2)}]].dropna().corr().iloc[0, 1]"

            res = {
                "operation": operation,
                "column1": col1,
                "column2": col2,
                "value": corr_val,
            }
            trace_dict = _build_trace(
                canonical_op="correlation",
                sanitized_val=corr_val,
                formula_str=formula_str,
                pandas_expr_str=pandas_expr_str,
                sample_size_valid=sample_size_valid,
                null_count_excluded=null_count_excluded,
                target_column=col1,
                sec_col=col2,
                input_params={"method": "pearson"},
            )
            if trace_dict:
                res["calculation_trace"] = trace_dict
            return res

        num_required = operation in ["mean", "median", "sum", "min", "max", "std", "variance"]

        # Detect explicit grouped-breakdown intent BEFORE resolving single target column
        # so queries like "total revenue for each region" or "count per region" route properly
        # and never silently return a global total when grouping is requested.
        explicit_group_col, unresolved_group_term = self._detect_explicit_group_by(query, df)
        if unresolved_group_term is not None and operation in ["sum", "mean", "median", "min", "max", "count"]:
            return {
                "error": f"Grouping column '{unresolved_group_term}' was not found in the dataset.",
                "operation": f"grouped_{operation}",
            }

        col = self._resolve_column(
            query,
            df,
            numeric_only=num_required,
            exclude=[explicit_group_col] if explicit_group_col else None,
        )

        # Explicit grouped breakdown execution (e.g. "total revenue for each region",
        # "average price by product", "count per region")
        if explicit_group_col is not None and operation in ["sum", "mean", "median", "min", "max", "count"]:
            if num_required and not col:
                # Check if user asked for a non-numeric column as the measure
                non_num_col = self._resolve_column(query, df, numeric_only=False, exclude=[explicit_group_col])
                if non_num_col and not self._is_numeric(df[non_num_col]):
                    return {
                        "error": f"Column '{non_num_col}' is not numeric and cannot be aggregated with '{operation}'.",
                        "operation": f"grouped_{operation}",
                        "column": non_num_col,
                        "group_by": explicit_group_col,
                    }
                return {
                    "error": "Target numeric column could not be identified for grouped aggregation.",
                    "operation": f"grouped_{operation}",
                    "group_by": explicit_group_col,
                }

            group_series = df[explicit_group_col]
            missing_group_rows = int(group_series.isna().sum())
            normalized_group = group_series.where(group_series.notna(), "(Missing)").astype(str)

            if operation == "count":
                if col:
                    val_series = df[col]
                    sample_size_valid = int(val_series.notna().sum())
                    null_count_excluded = filter_rows - sample_size_valid
                    grouped_raw = val_series.groupby(normalized_group, sort=False).count()
                    formula_str = f"Count({col}) GROUP BY {explicit_group_col}{where_clause}"
                    pandas_base = f"df[{pandas_filter_expr}]" if pandas_filter_expr else "df"
                    pandas_expr_str = f"{pandas_base}.groupby({repr(explicit_group_col)}, dropna=False)[{repr(col)}].count()"
                else:
                    sample_size_valid = filter_rows
                    null_count_excluded = 0
                    grouped_raw = normalized_group.groupby(normalized_group, sort=False).size()
                    formula_str = f"Count(*) GROUP BY {explicit_group_col}{where_clause}"
                    pandas_base = f"df[{pandas_filter_expr}]" if pandas_filter_expr else "df"
                    pandas_expr_str = f"{pandas_base}.groupby({repr(explicit_group_col)}, dropna=False).size()"
            else:
                if not self._is_numeric(df[col]):
                    return {
                        "error": f"Column '{col}' is not numeric.",
                        "operation": f"grouped_{operation}",
                        "column": col,
                        "group_by": explicit_group_col,
                    }
                measure_series = df[col].replace([np.inf, -np.inf], np.nan)
                valid_mask = measure_series.notna()
                sample_size_valid = int(valid_mask.sum())
                null_count_excluded = filter_rows - sample_size_valid
                if sample_size_valid == 0:
                    return {
                        "error": f"Column '{col}' has no valid numeric data for grouped aggregation.",
                        "operation": f"grouped_{operation}",
                        "column": col,
                        "group_by": explicit_group_col,
                    }

                work_measure = measure_series[valid_mask]
                work_group = normalized_group[valid_mask]
                agg_map = {
                    "sum": ("Sum", "sum"),
                    "mean": ("Mean", "mean"),
                    "median": ("Median", "median"),
                    "min": ("Min", "min"),
                    "max": ("Max", "max"),
                }
                op_title, pandas_fn = agg_map[operation]
                grouped_raw = getattr(work_measure.groupby(work_group, sort=False), pandas_fn)()
                formula_str = f"{op_title}({col}) GROUP BY {explicit_group_col}{where_clause}"
                pandas_base = f"df[{pandas_filter_expr}]" if pandas_filter_expr else "df"
                pandas_expr_str = f"{pandas_base}.groupby({repr(explicit_group_col)}, dropna=False)[{repr(col)}].{pandas_fn}()"

            # Build deterministic sorted group entries (descending by value, tie-break by group name)
            entries: List[Tuple[str, Any]] = []
            for grp_key, raw_val in grouped_raw.items():
                sanitized = self._safe_float(raw_val)
                if sanitized is not None:
                    entries.append((str(grp_key), sanitized))

            if not entries:
                return {
                    "error": "No valid grouped values could be computed.",
                    "operation": f"grouped_{operation}",
                    "column": col,
                    "group_by": explicit_group_col,
                }

            entries.sort(key=lambda item: (-float(item[1]), item[0]))
            total_groups = len(entries)
            truncated = total_groups > self.MAX_GROUPED_BUCKETS
            if truncated:
                entries = entries[: self.MAX_GROUPED_BUCKETS]

            grouped_values = {k: v for k, v in entries}
            groups_list = [{"group": k, "value": v} for k, v in entries]
            canonical_grouped_op = f"grouped_{operation}"

            res: Dict[str, Any] = {
                "operation": canonical_grouped_op,
                "column": col,
                "group_by": explicit_group_col,
                "grouped_values": grouped_values,
                "groups": groups_list,
                "group_count": total_groups,
                "returned_groups": len(entries),
                "truncated": truncated,
                "missing_group_rows": missing_group_rows,
                "value": grouped_values,
            }
            trace_dict = _build_trace(
                canonical_op=canonical_grouped_op,
                sanitized_val=grouped_values,
                formula_str=formula_str,
                pandas_expr_str=pandas_expr_str,
                sample_size_valid=sample_size_valid,
                null_count_excluded=null_count_excluded,
                target_col=col,
                grp_col=explicit_group_col,
                input_params={
                    "group_by": explicit_group_col,
                    "agg": operation,
                    "total_groups": total_groups,
                    "returned_groups": len(entries),
                    "truncated": truncated,
                    "missing_group_rows": missing_group_rows,
                },
            )
            if trace_dict:
                res["calculation_trace"] = trace_dict
            return res

        if operation == "count" and not col:
            count_val = len(df)
            formula_str = f"Count(*){where_clause}"
            if pandas_filter_expr:
                pandas_expr_str = f"len(df[{pandas_filter_expr}])"
            else:
                pandas_expr_str = "len(df)"

            res = {"operation": "count", "value": count_val}
            trace_dict = _build_trace(
                canonical_op="count",
                sanitized_val=count_val,
                formula_str=formula_str,
                pandas_expr_str=pandas_expr_str,
                sample_size_valid=count_val,
                null_count_excluded=0,
                input_params={"dataset_level": True},
            )
            if trace_dict:
                res["calculation_trace"] = trace_dict
            return res

        if operation == "percentage":
            if not col:
                query_lower = query.lower()
                for c in df.columns:
                    unique_vals = df[c].dropna().unique()
                    for val in unique_vals:
                        if isinstance(val, str) and val.lower() in query_lower:
                            col = c
                            break
                    if col: break
            if not col: return {"error": "Target column could not be identified for percentage.", "operation": operation}
            val = self._resolve_group_value(query, df, col)
            if val is not None:
                total_valid = len(df[col].dropna())
                if total_valid == 0: return {"error": "No valid data.", "operation": operation}
                matching_count = len(df[df[col] == val])
                pct_val = self._safe_float((matching_count / total_valid) * 100)
                sample_size_valid = total_valid
                null_count_excluded = filter_rows - total_valid

                formula_str = f"(Count({col} == {repr(val)}) / Count({col})) * 100{where_clause}"
                if pandas_filter_expr:
                    pandas_expr_str = (
                        f"(len(df[({pandas_filter_expr}) & (df[{repr(col)}] == {repr(val)})]) / "
                        f"len(df[{pandas_filter_expr}][{repr(col)}].dropna())) * 100"
                    )
                else:
                    pandas_expr_str = f"(len(df[df[{repr(col)}] == {repr(val)}]) / len(df[{repr(col)}].dropna())) * 100"

                res = {
                    "operation": "percentage",
                    "column": col,
                    "target_value": val,
                    "value": pct_val,
                }
                trace_dict = _build_trace(
                    canonical_op="percentage",
                    sanitized_val=pct_val,
                    formula_str=formula_str,
                    pandas_expr_str=pandas_expr_str,
                    sample_size_valid=sample_size_valid,
                    null_count_excluded=null_count_excluded,
                    target_col=col,
                    tgt_val=val,
                    input_params={"target_value": val, "multiplier": 100},
                )
                if trace_dict:
                    res["calculation_trace"] = trace_dict
                return res
            return {"error": f"Could not determine target value.", "operation": operation}

        if not col:
            return {"error": "Target column could not be identified.", "operation": operation}

        # Grouped analytics (e.g. Which country has the highest sales?)
        group_col = self._resolve_column(query, df, exclude=[col])
        if group_col and not self._is_numeric(df[group_col]) and operation in ["max", "min"]:
            valid_grouped = df[[group_col, col]].dropna()
            if valid_grouped.empty:
                return {"error": "No valid data for grouped aggregation.", "operation": operation}
            agg_df = df.groupby(group_col)[col].sum()
            best_group = agg_df.idxmax() if operation == "max" else agg_df.idxmin()
            best_val = agg_df.max() if operation == "max" else agg_df.min()
            sanitized_best_val = self._safe_float(best_val)
            sample_size_valid = len(valid_grouped)
            null_count_excluded = filter_rows - sample_size_valid

            canonical_grouped_op = f"grouped_{operation}"
            op_title = "Max" if operation == "max" else "Min"
            formula_str = f"{op_title}(Sum({col}) GROUP BY {group_col}){where_clause}"
            if pandas_filter_expr:
                pandas_expr_str = f"df[{pandas_filter_expr}].groupby({repr(group_col)})[{repr(col)}].sum().max()"
            else:
                pandas_expr_str = f"df.groupby({repr(group_col)})[{repr(col)}].sum().max()"

            res = {
                "operation": canonical_grouped_op,
                "column": col,
                "group_by": group_col,
                "group_value": str(best_group),
                "value": sanitized_best_val,
            }
            trace_dict = _build_trace(
                canonical_op=canonical_grouped_op,
                sanitized_val=sanitized_best_val,
                formula_str=formula_str,
                pandas_expr_str=pandas_expr_str,
                sample_size_valid=sample_size_valid,
                null_count_excluded=null_count_excluded,
                target_col=col,
                grp_col=group_col,
                grp_val=str(best_group),
                input_params={"group_by": group_col, "agg": "sum", "direction": operation},
            )
            if trace_dict:
                res["calculation_trace"] = trace_dict
            return res

        series = df[col]
        if num_required:
            if not self._is_numeric(series):
                return {"error": f"Column '{col}' is not numeric.", "operation": operation, "column": col}
            series = series.replace([np.inf, -np.inf], np.nan)
            valid_series = series.dropna()
            if len(valid_series) == 0:
                return {"error": f"Column '{col}' has no valid numeric data.", "operation": operation, "column": col}

            try:
                sample_size_valid = int(valid_series.count())
                null_count_excluded = filter_rows - sample_size_valid

                if operation == "mean":
                    val = valid_series.mean()
                    formula_str = f"Mean({col}){where_clause}"
                    pandas_suffix = ".dropna().mean()"
                    input_params = {"skipna": True}
                elif operation == "median":
                    val = valid_series.median()
                    formula_str = f"Median({col}){where_clause}"
                    pandas_suffix = ".dropna().median()"
                    input_params = {"skipna": True}
                elif operation == "sum":
                    val = valid_series.sum()
                    formula_str = f"Sum({col}){where_clause}"
                    pandas_suffix = ".dropna().sum()"
                    input_params = {"skipna": True}
                elif operation == "min":
                    val = valid_series.min()
                    formula_str = f"Min({col}){where_clause}"
                    pandas_suffix = ".dropna().min()"
                    input_params = {"skipna": True}
                elif operation == "max":
                    val = valid_series.max()
                    formula_str = f"Max({col}){where_clause}"
                    pandas_suffix = ".dropna().max()"
                    input_params = {"skipna": True}
                elif operation == "std":
                    if len(valid_series) < 2: return {"error": "Insufficient data", "operation": operation}
                    val = valid_series.std(ddof=1)
                    formula_str = f"StdDev({col}, ddof=1){where_clause}"
                    pandas_suffix = ".dropna().std(ddof=1)"
                    input_params = {"ddof": 1}
                elif operation == "variance":
                    if len(valid_series) < 2: return {"error": "Insufficient data", "operation": operation}
                    val = valid_series.var(ddof=1)
                    formula_str = f"Variance({col}, ddof=1){where_clause}"
                    pandas_suffix = ".dropna().var(ddof=1)"
                    input_params = {"ddof": 1}
                else:
                    return {"error": "Unknown operation.", "operation": operation}

                sanitized_val = self._safe_float(val)
                if pandas_filter_expr:
                    pandas_expr_str = f"df[{pandas_filter_expr}][{repr(col)}]{pandas_suffix}"
                else:
                    pandas_expr_str = f"df[{repr(col)}]{pandas_suffix}"

                res = {"operation": operation, "column": col, "value": sanitized_val}
                trace_dict = _build_trace(
                    canonical_op=operation,
                    sanitized_val=sanitized_val,
                    formula_str=formula_str,
                    pandas_expr_str=pandas_expr_str,
                    sample_size_valid=sample_size_valid,
                    null_count_excluded=null_count_excluded,
                    target_col=col,
                    input_params=input_params,
                )
                if trace_dict:
                    res["calculation_trace"] = trace_dict
                return res
            except Exception as e:
                logger.error("Analytics computation error: %s", e)
                return {"error": "Calculation error.", "operation": operation, "column": col}

        if operation == "count":
            count_val = int(series.count())
            sample_size_valid = count_val
            null_count_excluded = int(series.isna().sum())
            formula_str = f"Count({col}){where_clause}"
            if pandas_filter_expr:
                pandas_expr_str = f"df[{pandas_filter_expr}][{repr(col)}].count()"
            else:
                pandas_expr_str = f"df[{repr(col)}].count()"

            res = {"operation": "count", "column": col, "value": count_val}
            trace_dict = _build_trace(
                canonical_op="count",
                sanitized_val=count_val,
                formula_str=formula_str,
                pandas_expr_str=pandas_expr_str,
                sample_size_valid=sample_size_valid,
                null_count_excluded=null_count_excluded,
                target_col=col,
                input_params={"column_level": True},
            )
            if trace_dict:
                res["calculation_trace"] = trace_dict
            return res

        return {"error": f"Operation '{operation}' not fully implemented.", "operation": operation}

_global_analytics_engine = None

def get_analytics_engine() -> AnalyticsEngine:
    global _global_analytics_engine
    if _global_analytics_engine is None:
        _global_analytics_engine = AnalyticsEngine()
    return _global_analytics_engine

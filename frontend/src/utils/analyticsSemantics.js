/**
 * Authoritative Data Health, Missing Value Denominator, and Correlation State helpers.
 * Never fabricates fallback percentages when backend hygieneProfile is unavailable.
 */

export function deriveAuthoritativeHygiene({ hygieneProfile, datasetInfo, hygieneLoading, hygieneError }) {
  const scores = hygieneProfile?.quality_scores;
  const totalRows = hygieneProfile?.total_rows ?? datasetInfo?.shape?.[0] ?? 0;
  const totalCols = hygieneProfile?.total_columns ?? datasetInfo?.shape?.[1] ?? 0;
  const totalCells =
    typeof hygieneProfile?.total_cells === 'number'
      ? hygieneProfile.total_cells
      : totalRows * totalCols;

  const isInsufficient =
    scores?.status === 'insufficient_data' ||
    scores?.grade === 'N/A' ||
    datasetInfo?.hygiene_status === 'insufficient_data' ||
    Boolean(hygieneProfile && (totalRows === 0 || totalCols === 0));

  const rawOverall = scores?.overall ?? datasetInfo?.hygiene_score ?? null;
  const hasNumericScore = typeof rawOverall === 'number' && Number.isFinite(rawOverall) && !isInsufficient;
  const displayScore = hasNumericScore ? Math.round(rawOverall) : null;
  const grade = scores?.grade ?? datasetInfo?.hygiene_grade ?? (isInsufficient ? 'N/A' : null);

  let status = 'pending';
  if (hygieneLoading && !hasNumericScore) status = 'loading';
  else if (isInsufficient) status = 'insufficient_data';
  else if (hasNumericScore) status = 'ready';
  else if (hygieneError) status = 'error';

  let tone = 'neutral';
  if (status === 'ready') {
    if (displayScore >= 90 && grade === 'A') tone = 'success';
    else if (displayScore >= 80) tone = 'teal';
    else if (displayScore >= 60) tone = 'warning';
    else tone = 'danger';
  } else if (status === 'error') {
    tone = 'danger';
  }

  const columns = Array.isArray(hygieneProfile?.columns) ? hygieneProfile.columns : [];
  const totalNullCells =
    typeof hygieneProfile?.total_null_cells === 'number'
      ? hygieneProfile.total_null_cells
      : null;

  const missingCellPct =
    totalNullCells !== null && totalCells > 0
      ? Number(((totalNullCells / totalCells) * 100).toFixed(1))
      : null;

  let worstMissingColumn = null;
  for (const col of columns) {
    if (typeof col?.null_count === 'number' && col.null_count > 0) {
      if (!worstMissingColumn || col.null_count > worstMissingColumn.nullCount) {
        const colTotal = typeof col.total_count === 'number' && col.total_count > 0 ? col.total_count : totalRows;
        const pct =
          typeof col.missing_percentage === 'number'
            ? Number(col.missing_percentage.toFixed(1))
            : colTotal > 0
              ? Number(((col.null_count / colTotal) * 100).toFixed(1))
              : 0;
        worstMissingColumn = {
          name: col.name,
          nullCount: col.null_count,
          totalCount: colTotal,
          missingPct: pct,
        };
      }
    }
  }

  return {
    status,
    tone,
    displayScore,
    exactOverall: hasNumericScore ? Number(rawOverall.toFixed(1)) : null,
    grade,
    completeness: typeof scores?.completeness === 'number' ? scores.completeness : null,
    consistency: typeof scores?.consistency === 'number' ? scores.consistency : null,
    uniqueness: typeof scores?.uniqueness === 'number' ? scores.uniqueness : null,
    totalRows,
    totalCols,
    totalCells,
    totalNullCells,
    missingCellPct,
    worstMissingColumn,
    hasFullProfile: Boolean(hygieneProfile),
    scopeLabel: hygieneProfile ? 'Full dataset profile' : 'Dataset summary pending',
  };
}

export function classifyCorrelationState({
  loading = false,
  error = null,
  numericCols = [],
  correlations = null,
  hygieneProfile = null,
}) {
  if (loading) {
    return {
      status: 'loading',
      title: 'Computing Correlations',
      message: 'Calculating pairwise Pearson coefficients across numeric columns.',
      actionHint: null,
    };
  }

  if (error) {
    return {
      status: 'error',
      title: 'Correlation Analysis Failed',
      message: typeof error === 'string' ? error : 'Unable to retrieve correlation statistics.',
      actionHint: 'Retry loading dataset statistics.',
    };
  }

  const allPairs = correlations?.all || [];
  if (allPairs.length > 0) {
    return {
      status: 'ready',
      title: 'Correlation Insights',
      message: null,
      actionHint: null,
    };
  }

  if (numericCols.length < 2) {
    return {
      status: 'insufficient_numeric',
      title: 'Insufficient Numeric Columns',
      message: `Correlation analysis requires at least 2 numeric columns. This dataset has ${numericCols.length} numeric column${numericCols.length === 1 ? '' : 's'}.`,
      actionHint: 'Inspect categorical distributions in Visualizations or upload a dataset with 2+ numeric fields.',
    };
  }

  const profiledCols = Array.isArray(hygieneProfile?.columns) ? hygieneProfile.columns : [];
  if (profiledCols.length > 0) {
    const nonConstantNumeric = numericCols.filter((name) => {
      const match = profiledCols.find((c) => c.name === name);
      return match ? !match.is_constant : true;
    });
    if (nonConstantNumeric.length < 2) {
      return {
        status: 'insufficient_non_constant',
        title: 'Insufficient Non-Constant Numeric Columns',
        message: `This dataset has ${numericCols.length} numeric columns, but fewer than 2 contain varying values (constant zero-variance columns cannot correlate).`,
        actionHint: 'Review Zero-Variance Columns inside the Hygiene Scorecard.',
      };
    }
  }

  return {
    status: 'unavailable',
    title: 'Correlation Statistics Unavailable',
    message: `${numericCols.length} numeric columns detected, but no pairwise correlation coefficients were returned for this dataset.`,
    actionHint: 'View Data Table or refresh dataset statistics to re-evaluate pairs.',
  };
}

/**
 * Derive unified, non-contradictory Section 2 (Data Quality Analysis) display metrics,
 * severities, pinned payload, and top missing columns from authoritative backend hygiene.
 * Never fabricates 100% full-dataset completeness or invalid numeric denominators when full audit is unavailable.
 */
export function deriveDataQualityMetrics({
  authHygiene,
  hygieneProfile,
  missingPct = null,
  totalNull = null,
  numericTotalCells = null,
  duplicateCount = 0,
  duplicatePct = 0,
  hasRawSample = true,
  topMissingCols = [],
}) {
  const hasValidNumericScope =
    typeof numericTotalCells === 'number' &&
    Number.isFinite(numericTotalCells) &&
    numericTotalCells > 0 &&
    typeof totalNull === 'number' &&
    Number.isFinite(totalNull) &&
    totalNull >= 0;

  const computedNumericMissingPct = hasValidNumericScope
    ? Number(((totalNull / numericTotalCells) * 100).toFixed(1))
    : null;

  const hasFull = Boolean(
    authHygiene?.hasFullProfile &&
      authHygiene?.status !== 'insufficient_data' &&
      typeof authHygiene?.completeness === 'number' &&
      Number.isFinite(authHygiene.completeness) &&
      authHygiene?.totalNullCells !== null &&
      typeof authHygiene?.totalCells === 'number' &&
      authHygiene.totalCells > 0
  );

  if (hasFull) {
    const completenessPct = Math.round(authHygiene.completeness * 10) / 10;
    const datasetMissingPct = authHygiene.missingCellPct ?? 0;
    const dupPct =
      typeof hygieneProfile?.duplicate_rows_percentage === 'number'
        ? hygieneProfile.duplicate_rows_percentage
        : Number(duplicatePct) || 0;
    const dupCount =
      typeof hygieneProfile?.duplicate_rows_count === 'number'
        ? hygieneProfile.duplicate_rows_count
        : duplicateCount;

    const fallbackNumericPct =
      computedNumericMissingPct !== null
        ? computedNumericMissingPct
        : missingPct !== null && missingPct !== '' && Number.isFinite(Number(missingPct))
          ? Number(Number(missingPct).toFixed(1))
          : null;

    const profiledCols = Array.isArray(hygieneProfile?.columns) ? hygieneProfile.columns : [];
    const fullTopMissing = profiledCols
      .filter((col) => typeof col?.null_count === 'number' && col.null_count > 0)
      .sort((a, b) => b.null_count - a.null_count)
      .slice(0, 5)
      .map((col) => {
        const colTotal = typeof col.total_count === 'number' && col.total_count > 0 ? col.total_count : authHygiene.totalRows;
        const pctVal =
          typeof col.missing_percentage === 'number'
            ? col.missing_percentage
            : colTotal > 0
              ? (col.null_count / colTotal) * 100
              : 0;
        return {
          col: col.name,
          count: col.null_count,
          pct: Number(pctVal).toFixed(1),
        };
      });

    const missingSeverity = datasetMissingPct > 5 ? 'danger' : datasetMissingPct > 0 ? 'warning' : 'success';
    const completenessSeverity = completenessPct < 80 ? 'danger' : completenessPct < 95 ? 'warning' : 'success';
    const duplicateSeverity = dupPct > 2 ? 'warning' : 'success';
    const hasUnattributedNulls = fullTopMissing.length === 0 && authHygiene.totalNullCells > 0;
    const numericFootnote = fallbackNumericPct !== null ? ` (numeric: ${fallbackNumericPct}%)` : '';

    return {
      scope: 'full_dataset',
      headerBadge: `${completenessPct}% Complete`,
      completenessTitle: 'Completeness %',
      completenessPct,
      completenessDisplay: `${completenessPct}%`,
      completenessDesc: `${(authHygiene.totalCells - authHygiene.totalNullCells).toLocaleString()} of ${authHygiene.totalCells.toLocaleString()} full cells`,
      completenessSeverity,
      missingLabel: 'Dataset Missing %',
      missingValuePct: datasetMissingPct,
      missingDisplay: `${datasetMissingPct}%`,
      missingDesc: `${authHygiene.totalNullCells.toLocaleString()} of ${authHygiene.totalCells.toLocaleString()} full-dataset cells${numericFootnote}`,
      missingSeverity,
      numericMissingPct: fallbackNumericPct,
      duplicatePct: dupPct,
      duplicateCount: dupCount,
      duplicateDisplay: `${dupPct}%`,
      duplicateDesc: `${dupCount.toLocaleString()} duplicate rows (full dataset)`,
      duplicateSeverity,
      topMissingColumns: fullTopMissing,
      emptyMissingTone: hasUnattributedNulls ? 'warning' : 'success',
      emptyMissingMessage: hasUnattributedNulls
        ? `${authHygiene.totalNullCells.toLocaleString()} missing cells detected across the dataset; per-column breakdown unavailable.`
        : 'No missing values detected across any dataset columns — 100% full-dataset completeness.',
      pinnedPayload: {
        insight_type: 'overview',
        summary: `Full-dataset completeness is ${completenessPct}%. Missing cells: ${authHygiene.totalNullCells} of ${authHygiene.totalCells} (${datasetMissingPct}%). Duplicate rows: ${dupCount}.`,
        score: completenessPct,
        details: {
          missing_pct: datasetMissingPct,
          completeness_pct: completenessPct,
          ...(fallbackNumericPct !== null ? { numeric_missing_pct: fallbackNumericPct } : {}),
          duplicate_pct: dupPct,
          scope: 'full_dataset',
        },
      },
    };
  }

  const isInsufficient = authHygiene?.status === 'insufficient_data';
  const isError = authHygiene?.status === 'error';
  const dupPct = hasRawSample && Number.isFinite(Number(duplicatePct)) ? Number(duplicatePct) : null;
  const headerBadge = isInsufficient
    ? 'Not Available'
    : isError
      ? 'Full Audit Unavailable'
      : 'Full Audit Pending';
  const completenessDisplay = isInsufficient || isError ? 'Not Available' : 'Pending';
  const scope = hasValidNumericScope ? 'numeric_summary' : 'unavailable';

  return {
    scope,
    headerBadge,
    completenessTitle: 'Full Completeness',
    completenessPct: null,
    completenessDisplay,
    completenessDesc: isInsufficient
      ? 'Empty dataset — full-dataset completeness unavailable'
      : 'Full-dataset completeness pending categorical + numeric audit',
    completenessSeverity: 'neutral',
    missingLabel: 'Numeric Missing %',
    missingValuePct: computedNumericMissingPct,
    missingDisplay: hasValidNumericScope ? `${computedNumericMissingPct}%` : 'Not Available',
    missingDesc: hasValidNumericScope
      ? `${totalNull.toLocaleString()} of ${numericTotalCells.toLocaleString()} numeric cells (numeric-only; full audit pending)`
      : 'Numeric cell denominator unavailable — full-dataset audit required',
    missingSeverity:
      !hasValidNumericScope
        ? 'neutral'
        : computedNumericMissingPct > 5
          ? 'danger'
          : computedNumericMissingPct > 0
            ? 'warning'
            : 'neutral',
    numericMissingPct: computedNumericMissingPct,
    duplicatePct: dupPct,
    duplicateCount: hasRawSample ? duplicateCount : null,
    duplicateDisplay: dupPct !== null ? `${dupPct}%` : 'Not Available',
    duplicateDesc: hasRawSample
      ? `${duplicateCount} duplicate rows (preview sample)`
      : 'Preview sample unavailable — full audit pending',
    duplicateSeverity: dupPct !== null && dupPct > 2 ? 'warning' : 'neutral',
    topMissingColumns: hasValidNumericScope ? topMissingCols : [],
    emptyMissingTone: hasValidNumericScope && totalNull > 0 ? 'warning' : 'neutral',
    emptyMissingMessage: isInsufficient
      ? 'Dataset has zero populated cells; column missingness unavailable.'
      : 'Awaiting full-dataset audit across categorical and date columns.',
    pinnedPayload: {
      insight_type: 'overview',
      summary: hasValidNumericScope
        ? `Full-dataset audit ${isError ? 'unavailable' : 'pending'}. Numeric-only missingness is ${computedNumericMissingPct}% (${totalNull} of ${numericTotalCells} numeric cells). Categorical completeness is not yet measured.`
        : `Full-dataset audit ${isError ? 'unavailable' : 'pending'}. Completeness and missingness metrics are not yet available.`,
      score: null,
      details: {
        completeness_status: completenessDisplay,
        ...(hasValidNumericScope
          ? { numeric_missing_pct: computedNumericMissingPct }
          : { numeric_missing: 'Not Available' }),
        ...(dupPct !== null ? { duplicate_pct: dupPct } : {}),
        scope,
      },
    },
  };
}

import React, { createContext, useContext, useState, useEffect, useRef, useCallback, useMemo } from 'react';
import axios from 'axios';
import { apiClient, extractErrorMessage, parseApiError } from '../utils/apiClient';
import { useAuth } from './AuthContext';

// Create Context
const DataContext = createContext(null);

export const useData = () => useContext(DataContext);

/**
 * Stateful async coordinator for dataset hygiene profile hydration (DEF-C21-03).
 * Ensures upload/switch auto-hydration, in-flight deduplication, AbortController cancellation,
 * stale-response sequence protection, and failure isolation.
 */
export function createHygieneProfileCoordinator({
  apiGet,
  extractError,
  isCancel,
  setHygieneProfile,
  setHygieneLoading,
  setHygieneError,
  setDatasetInfo,
  setUserDatasets,
}) {
  const state = {
    activeDatasetId: null,
    hygieneProfile: null,
    inFlightId: null,
    abortController: null,
    requestSeq: 0,
    disposed: false,
  };

  function syncQualityMetadata(targetId, profile) {
    if (state.disposed || !profile?.quality_scores) {
      return;
    }
    const isInsufficient =
      profile.quality_scores.status === 'insufficient_data' ||
      profile.quality_scores.grade === 'N/A';
    const hygieneScore = profile.quality_scores.overall ?? null;
    const hygieneGrade = profile.quality_scores.grade || (isInsufficient ? 'N/A' : null);
    const hygieneStatus = isInsufficient ? 'insufficient_data' : (hygieneScore !== null ? 'ready' : 'pending');

    setDatasetInfo((prev) => {
      if (!prev || prev.dataset_id !== targetId) return prev;
      return {
        ...prev,
        hygiene_score: hygieneScore,
        hygiene_grade: hygieneGrade,
        hygiene_status: hygieneStatus,
      };
    });
    setUserDatasets((prev) =>
      prev.map((ds) => {
        if (ds.dataset_id !== targetId) return ds;
        return {
          ...ds,
          hygiene_score: hygieneScore,
          hygiene_grade: hygieneGrade,
          hygiene_status: hygieneStatus,
        };
      })
    );
  }

  function revive() {
    state.disposed = false;
  }

  function dispose() {
    state.disposed = true;
    state.requestSeq += 1;
    state.inFlightId = null;
    state.activeDatasetId = null;
    state.hygieneProfile = null;
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
  }

  function invalidate(nextActiveDatasetId = null) {
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    state.requestSeq += 1;
    state.inFlightId = null;
    state.activeDatasetId = nextActiveDatasetId || null;
    state.hygieneProfile = null;
    if (state.disposed) return;
    setHygieneProfile(null);
    setHygieneLoading(false);
    setHygieneError(null);
  }

  function setActiveDatasetId(datasetId) {
    state.activeDatasetId = datasetId || null;
  }

  function setPreloadedProfile(datasetId, profile) {
    state.requestSeq += 1;
    state.inFlightId = null;
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    state.activeDatasetId = datasetId || null;
    state.hygieneProfile = profile || null;
    if (state.disposed) return;
    setHygieneProfile(state.hygieneProfile);
    setHygieneLoading(false);
    setHygieneError(null);
    if (datasetId && profile) {
      syncQualityMetadata(datasetId, profile);
    }
  }

  async function fetchProfile(targetDatasetId, forceRefresh = false) {
    if (state.disposed) {
      return null;
    }
    const cleanTarget = typeof targetDatasetId === 'string' ? targetDatasetId.trim() : '';
    const targetId = cleanTarget || state.activeDatasetId;
    if (!targetId || typeof targetId !== 'string') {
      return null;
    }

    if (state.activeDatasetId && state.activeDatasetId !== targetId) {
      return null;
    }

    if (!forceRefresh && state.hygieneProfile && state.hygieneProfile.dataset_id === targetId) {
      return state.hygieneProfile;
    }

    if (!forceRefresh && state.inFlightId === targetId) {
      return null;
    }

    if (state.abortController) {
      state.abortController.abort();
    }
    const abortController = typeof AbortController !== 'undefined' ? new AbortController() : null;
    state.abortController = abortController;
    state.inFlightId = targetId;
    const requestSeq = ++state.requestSeq;

    setHygieneLoading(true);
    setHygieneError(null);
    try {
      const resp = await apiGet(
        `/datasets/${targetId}/profile${forceRefresh ? '?force_refresh=true' : ''}`,
        abortController ? { signal: abortController.signal } : undefined
      );
      if (
        state.disposed ||
        requestSeq !== state.requestSeq ||
        (state.activeDatasetId && state.activeDatasetId !== targetId)
      ) {
        return null;
      }

      const profile = resp?.data || null;
      state.hygieneProfile = profile;
      setHygieneProfile(profile);
      syncQualityMetadata(targetId, profile);
      return profile;
    } catch (err) {
      if (isCancel(err)) {
        return null;
      }
      if (
        !state.disposed &&
        requestSeq === state.requestSeq &&
        (!state.activeDatasetId || state.activeDatasetId === targetId)
      ) {
        const msg = extractError(err, 'Failed to evaluate dataset hygiene');
        setHygieneError(msg);
      }
      return null;
    } finally {
      if (requestSeq === state.requestSeq) {
        state.inFlightId = null;
        if (state.abortController === abortController) {
          state.abortController = null;
        }
        if (!state.disposed) {
          setHygieneLoading(false);
        }
      }
    }
  }

  return {
    state,
    revive,
    dispose,
    invalidate,
    setActiveDatasetId,
    setPreloadedProfile,
    fetchProfile,
  };
}

export const DataProvider = ({ children }) => {
  const [datasetInfo, setDatasetInfo] = useState(null); // includes columns, dtypes, preview, etc.
  const [rawData, setRawData] = useState([]); // full rows (limited to 20000 for UI)
  const [filteredData, setFilteredData] = useState([]);
  const [filteredTotal, setFilteredTotal] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [filters, setFilters] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  // Multi-Dataset Workspace Navigator State (WP 5.1 / DL-GAP-12)
  const [userDatasets, setUserDatasets] = useState([]);
  const [datasetsLoading, setDatasetsLoading] = useState(false);
  const [isSwitchingDataset, setIsSwitchingDataset] = useState(false);
  const [switchingId, setSwitchingId] = useState(null);
  const [deletingDatasetIds, setDeletingDatasetIds] = useState([]);

  // Autonomous Data Intelligence & Hygiene Scorecard (Phase 06, WP 6.1 / DL-GAP-06)
  const [hygieneProfile, setHygieneProfile] = useState(null);
  const [hygieneLoading, setHygieneLoading] = useState(false);
  const [hygieneError, setHygieneError] = useState(null);
  const hygieneCoordinatorRef = useRef(null);
  if (!hygieneCoordinatorRef.current) {
    hygieneCoordinatorRef.current = createHygieneProfileCoordinator({
      apiGet: (url, config) => apiClient.get(url, config),
      extractError: extractErrorMessage,
      isCancel: (err) => axios.isCancel(err) || err?.name === 'CanceledError' || err?.name === 'AbortError',
      setHygieneProfile,
      setHygieneLoading,
      setHygieneError,
      setDatasetInfo,
      setUserDatasets,
    });
  }

  const filterAbortControllerRef = useRef(null);
  const filterRequestSeqRef = useRef(0);
  const datasetOpSeqRef = useRef(0);
  const inFlightUploadOpSeqRef = useRef(null);
  const committedDatasetIdRef = useRef(null);
  const switchingIdRef = useRef(null);
  const datasetsListSeqRef = useRef(0);
  const deletingDatasetIdsRef = useRef(new Set());
  const deletedDatasetIdsRef = useRef(new Set());
  const isMountedRef = useRef(true);

  // Safe user context inspection to clear dataset on user change or logout
  let auth = null;
  try {
    auth = useAuth();
  } catch {
    // Rendered outside AuthProvider in test environments
  }
  const currentUserId = auth?.user?.id || null;
  const prevUserIdRef = useRef(currentUserId);

  const clearActiveDatasetView = useCallback(({ preserveInFlightOp = false } = {}) => {
    if (filterAbortControllerRef.current) {
      filterAbortControllerRef.current.abort();
    }
    filterRequestSeqRef.current += 1;
    if (!preserveInFlightOp) {
      datasetOpSeqRef.current += 1;
      inFlightUploadOpSeqRef.current = null;
      switchingIdRef.current = null;
    }
    committedDatasetIdRef.current = null;
    hygieneCoordinatorRef.current.invalidate(null);
    if (!isMountedRef.current) return;
    setDatasetInfo(null);
    setRawData([]);
    setFilteredData([]);
    setFilteredTotal(null);
    setHasMore(false);
    setFilters({});
    setError(null);
    if (!preserveInFlightOp) {
      setLoading(false);
      setIsSwitchingDataset(false);
      setSwitchingId(null);
    }
  }, []);

  // Clear dataset and reset all dependent states
  const clearDataset = useCallback(() => {
    clearActiveDatasetView({ preserveInFlightOp: false });
  }, [clearActiveDatasetView]);

  // Fetch list of datasets owned by authenticated user
  const fetchUserDatasets = useCallback(async () => {
    const listSeq = ++datasetsListSeqRef.current;
    if (!currentUserId) {
      if (isMountedRef.current) {
        setUserDatasets([]);
      }
      return;
    }
    if (isMountedRef.current) {
      setDatasetsLoading(true);
    }
    try {
      const resp = await apiClient.get('/datasets');
      if (!isMountedRef.current || listSeq !== datasetsListSeqRef.current) return;
      const list = (Array.isArray(resp.data?.datasets) ? resp.data.datasets : []).filter(
        (d) => !deletedDatasetIdsRef.current.has(d?.dataset_id)
      );
      setUserDatasets(list);
    } catch (e) {
      console.warn('Failed to fetch user datasets:', e);
    } finally {
      if (isMountedRef.current && listSeq === datasetsListSeqRef.current) {
        setDatasetsLoading(false);
      }
    }
  }, [currentUserId]);

  useEffect(() => {
    if (prevUserIdRef.current !== currentUserId) {
      prevUserIdRef.current = currentUserId;
      deletedDatasetIdsRef.current.clear();
      deletingDatasetIdsRef.current.clear();
      datasetsListSeqRef.current += 1;
      setDeletingDatasetIds([]);
      clearDataset();
      if (currentUserId) {
        fetchUserDatasets();
      } else {
        setUserDatasets([]);
      }
    }
  }, [currentUserId, clearDataset, fetchUserDatasets]);

  const commitActivatedDataset = useCallback((info, resolvedDatasetId, fallbackName) => {
    const normalizedId = resolvedDatasetId || info?.dataset_id || null;
    if (normalizedId && deletedDatasetIdsRef.current.has(normalizedId)) {
      return null;
    }
    const normalizedInfo = {
      ...info,
      ...(normalizedId ? { dataset_id: normalizedId } : {}),
      filename: info.filename || fallbackName,
      shape: Array.isArray(info.shape) ? info.shape : [info.row_count ?? 0, info.column_count ?? 0],
      columns: Array.isArray(info.columns) ? info.columns : [],
      dtypes: info.dtypes || {},
      numeric_columns: Array.isArray(info.numeric_columns) ? info.numeric_columns : [],
      categorical_columns: Array.isArray(info.categorical_columns) ? info.categorical_columns : [],
      date_columns: Array.isArray(info.date_columns) ? info.date_columns : [],
      preview: Array.isArray(info.preview) ? info.preview : [],
      filter_options: (info.filter_options && typeof info.filter_options === 'object') ? info.filter_options : {},
      hygiene_score: info.hygiene_score ?? null,
      hygiene_grade: info.hygiene_grade ?? null,
      hygiene_status: info.hygiene_status ?? (info.hygiene_score !== null ? 'ready' : 'pending'),
    };

    if (filterAbortControllerRef.current) {
      filterAbortControllerRef.current.abort();
    }
    filterRequestSeqRef.current += 1;

    committedDatasetIdRef.current = normalizedInfo.dataset_id || null;
    setFilters({});
    setDatasetInfo(normalizedInfo);
    const previewRows = normalizedInfo.preview;
    setRawData(previewRows);
    setFilteredData(previewRows);
    setFilteredTotal(normalizedInfo.shape[0] ?? previewRows.length);
    setHasMore((normalizedInfo.shape[0] ?? 0) > previewRows.length);

    if (info.profile && normalizedInfo.dataset_id) {
      hygieneCoordinatorRef.current.setPreloadedProfile(normalizedInfo.dataset_id, info.profile);
    } else if (normalizedInfo.dataset_id) {
      hygieneCoordinatorRef.current.invalidate(normalizedInfo.dataset_id);
      void hygieneCoordinatorRef.current.fetchProfile(normalizedInfo.dataset_id);
    } else {
      hygieneCoordinatorRef.current.invalidate(null);
    }
    return normalizedInfo;
  }, []);

  // Upload handler – called from useDataset hook; shares unified operation ownership with switchDataset
  const uploadFile = useCallback(async (file) => {
    const opSeq = ++datasetOpSeqRef.current;
    inFlightUploadOpSeqRef.current = opSeq;
    setLoading(true);
    setError(null);
    setIsSwitchingDataset(false);
    switchingIdRef.current = null;
    setSwitchingId(null);
    try {
      const form = new FormData();
      form.append('file', file);
      // Let the browser set the Content-Type (and boundary) automatically.
      const resp = await apiClient.post('/upload', form);
      if (!isMountedRef.current || opSeq !== datasetOpSeqRef.current) {
        return;
      }
      const info = resp.data || {};
      commitActivatedDataset(info, info.dataset_id, 'uploaded_dataset');

      // Refresh user datasets list
      fetchUserDatasets();
    } catch (e) {
      if (isMountedRef.current && opSeq === datasetOpSeqRef.current) {
        setError(parseApiError(e, 'Failed to upload dataset'));
      }
    } finally {
      if (inFlightUploadOpSeqRef.current === opSeq) {
        inFlightUploadOpSeqRef.current = null;
      }
      if (isMountedRef.current && opSeq === datasetOpSeqRef.current) {
        setLoading(false);
      }
    }
  }, [commitActivatedDataset, fetchUserDatasets]);

  // Apply filters – called from useFilters hook with out-of-order protection
  const applyFilters = useCallback(async (newFilters) => {
    if (!datasetInfo?.dataset_id) return false;

    // Abort previous filter request if still in flight
    if (filterAbortControllerRef.current) {
      filterAbortControllerRef.current.abort();
    }
    const abortController = new AbortController();
    filterAbortControllerRef.current = abortController;
    const requestSeq = ++filterRequestSeqRef.current;

    setLoading(true);
    setError(null);
    try {
      const resp = await apiClient.post(
        '/filter',
        {
          dataset_id: datasetInfo.dataset_id,
          filters: newFilters,
          limit: 20000,
          offset: 0,
        },
        { signal: abortController.signal }
      );

      // Only update state if still mounted and latest filter request
      if (isMountedRef.current && requestSeq === filterRequestSeqRef.current) {
        const rows = resp.data.filtered_data || [];
        const total = resp.data.total ?? resp.data.row_count ?? rows.length;
        const more = Boolean(resp.data.has_more);
        setFilters(newFilters);
        setFilteredData(rows.slice(0, 20000)); // cap for UI
        setFilteredTotal(total);
        setHasMore(more);
        return true;
      }
      return false;
    } catch (e) {
      if (axios.isCancel(e) || e.name === 'CanceledError' || e.name === 'AbortError') {
        // Request was cancelled intentionally, do not set error
        return false;
      }
      if (isMountedRef.current && requestSeq === filterRequestSeqRef.current) {
        setError(parseApiError(e, 'Failed to apply filters'));
      }
      return false;
    } finally {
      if (isMountedRef.current && requestSeq === filterRequestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [datasetInfo?.dataset_id]);

  // Reset all filters
  const resetFilters = useCallback(async () => {
    if (!datasetInfo?.dataset_id) return;
    setFilters({});
    if (rawData.length) {
      setFilteredData(rawData);
    }
    setFilteredTotal(datasetInfo?.shape?.[0] ?? rawData.length);
    setHasMore(false);
    await applyFilters({});
  }, [datasetInfo?.dataset_id, datasetInfo?.shape, rawData, applyFilters]);

  // Switch active dataset seamlessly (WP 5.1 / DL-GAP-12); preserves committed dataset on failure
  const switchDataset = useCallback(async (targetDatasetId) => {
    if (
      !targetDatasetId ||
      targetDatasetId === committedDatasetIdRef.current ||
      deletedDatasetIdsRef.current.has(targetDatasetId) ||
      deletingDatasetIdsRef.current.has(targetDatasetId)
    ) {
      return;
    }
    const opSeq = ++datasetOpSeqRef.current;
    inFlightUploadOpSeqRef.current = null;

    setIsSwitchingDataset(true);
    switchingIdRef.current = targetDatasetId;
    setSwitchingId(targetDatasetId);
    setError(null);
    setLoading(false);
    try {
      const resp = await apiClient.get(`/datasets/${targetDatasetId}`);
      if (
        !isMountedRef.current ||
        opSeq !== datasetOpSeqRef.current ||
        deletedDatasetIdsRef.current.has(targetDatasetId)
      ) {
        return;
      }
      const info = resp.data || {};
      commitActivatedDataset(info, targetDatasetId, 'dataset');
    } catch (e) {
      if (isMountedRef.current && opSeq === datasetOpSeqRef.current) {
        setError(extractErrorMessage(e, 'Failed to switch dataset'));
      }
    } finally {
      if (isMountedRef.current && opSeq === datasetOpSeqRef.current) {
        setIsSwitchingDataset(false);
        switchingIdRef.current = null;
        setSwitchingId(null);
      }
    }
  }, [commitActivatedDataset]);

  // Delete dataset owned by user (Phase B — Permanent Deletion & Lifecycle Integrity)
  const deleteUserDataset = useCallback(async (targetDatasetId) => {
    if (!targetDatasetId || deletingDatasetIdsRef.current.has(targetDatasetId)) {
      return { skipped: true, dataset_id: targetDatasetId };
    }

    deletingDatasetIdsRef.current.add(targetDatasetId);
    if (isMountedRef.current) {
      setDeletingDatasetIds(Array.from(deletingDatasetIdsRef.current));
    }

    try {
      const resp = await apiClient.delete(`/datasets/${encodeURIComponent(targetDatasetId)}`);
      if (!isMountedRef.current) return null;

      deletedDatasetIdsRef.current.add(targetDatasetId);
      datasetsListSeqRef.current += 1;

      setUserDatasets((prev) => prev.filter((d) => d.dataset_id !== targetDatasetId));

      if (committedDatasetIdRef.current === targetDatasetId) {
        const hasUnrelatedUpload =
          inFlightUploadOpSeqRef.current !== null &&
          inFlightUploadOpSeqRef.current === datasetOpSeqRef.current;
        const hasUnrelatedSwitch =
          switchingIdRef.current !== null && switchingIdRef.current !== targetDatasetId;
        clearActiveDatasetView({
          preserveInFlightOp: hasUnrelatedUpload || hasUnrelatedSwitch,
        });
      } else if (switchingIdRef.current === targetDatasetId) {
        datasetOpSeqRef.current += 1;
        switchingIdRef.current = null;
        setIsSwitchingDataset(false);
        setSwitchingId(null);
      }

      if (
        typeof window !== 'undefined' &&
        typeof window.dispatchEvent === 'function' &&
        typeof CustomEvent !== 'undefined'
      ) {
        window.dispatchEvent(
          new CustomEvent('datalens:dataset-deleted', { detail: { datasetId: targetDatasetId } })
        );
      }

      await fetchUserDatasets();

      return {
        deleted: true,
        dataset_id: targetDatasetId,
        cleanup_status: resp.data?.cleanup_status || 'completed',
        message: resp.data?.message || 'Dataset deleted successfully.',
      };
    } catch (e) {
      const friendlyMessage = extractErrorMessage(e, 'Failed to delete dataset');
      if (e && typeof e === 'object') {
        try {
          e.userMessage = friendlyMessage;
        } catch {
          // Ignore non-extensible error object
        }
        throw e;
      }
      const err = new Error(friendlyMessage);
      err.userMessage = friendlyMessage;
      throw err;
    } finally {
      deletingDatasetIdsRef.current.delete(targetDatasetId);
      if (isMountedRef.current) {
        setDeletingDatasetIds(Array.from(deletingDatasetIdsRef.current));
      }
    }
  }, [clearActiveDatasetView, fetchUserDatasets]);

  // Fetch Autonomous Hygiene Profile (DL-GAP-06 / Phase 06 WP 6.1)
  const fetchHygieneProfile = useCallback(
    (targetDatasetId, forceRefresh = false) =>
      hygieneCoordinatorRef.current.fetchProfile(targetDatasetId, forceRefresh),
    []
  );

  // Effect to keep filteredData in sync when raw data changes and no filters
  useEffect(() => {
    if (Object.keys(filters).length === 0 && rawData.length) {
      setFilteredData(rawData);
      setFilteredTotal(datasetInfo?.shape?.[0] ?? rawData.length);
      setHasMore(false);
    }
  }, [rawData, filters, datasetInfo?.shape]);

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    const coord = hygieneCoordinatorRef.current;
    coord?.revive();
    return () => {
      isMountedRef.current = false;
      datasetOpSeqRef.current += 1;
      filterRequestSeqRef.current += 1;
      if (filterAbortControllerRef.current) {
        filterAbortControllerRef.current.abort();
      }
      coord?.dispose();
    };
  }, []);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const contextValue = useMemo(() => ({
    datasetInfo,
    rawData,
    filteredData,
    filteredTotal,
    hasMore,
    filters,
    loading,
    error,
    clearError,
    uploadFile,
    applyFilters,
    resetFilters,
    setDatasetInfo,
    clearDataset,
    // WP 5.1 Multi-Dataset Navigator
    userDatasets,
    datasetsLoading,
    isSwitchingDataset,
    switchingId,
    deletingDatasetIds,
    fetchUserDatasets,
    switchDataset,
    deleteUserDataset,
    // WP 6.1 Dataset Hygiene Scorecard & Quality Badge
    hygieneProfile,
    hygieneLoading,
    hygieneError,
    fetchHygieneProfile,
  }), [
    datasetInfo,
    rawData,
    filteredData,
    filteredTotal,
    hasMore,
    filters,
    loading,
    error,
    clearError,
    uploadFile,
    applyFilters,
    resetFilters,
    clearDataset,
    userDatasets,
    datasetsLoading,
    isSwitchingDataset,
    switchingId,
    deletingDatasetIds,
    fetchUserDatasets,
    switchDataset,
    deleteUserDataset,
    hygieneProfile,
    hygieneLoading,
    hygieneError,
    fetchHygieneProfile,
  ]);

  return (
    <DataContext.Provider value={contextValue}>
      {children}
    </DataContext.Provider>
  );
};

import React, { createContext, useContext, useState, useCallback, useRef } from 'react';
import { apiClient, extractErrorMessage } from '../utils/apiClient';
import { useData } from './DataContext';

const ReportContext = createContext(null);

export const useReports = () => {
  const ctx = useContext(ReportContext);
  if (!ctx) {
    throw new Error('useReports must be used within a ReportProvider');
  }
  return ctx;
};

export function ReportProvider({ children }) {
  const { datasetInfo } = useData() || {};
  const [reports, setReports] = useState([]);
  const [reportsLoading, setReportsLoading] = useState(false);
  const [reportsError, setReportsError] = useState(null);

  const [activeReport, setActiveReport] = useState(null);
  const [activeReportLoading, setActiveReportLoading] = useState(false);
  const [activeReportError, setActiveReportError] = useState(null);

  const [isSubmitting, setIsSubmitting] = useState(false);

  // Pin modal global state
  const [isPinModalOpen, setIsPinModalOpen] = useState(false);
  const [pinTarget, setPinTarget] = useState(null);

  // Open modal with artifact snapshot
  const openPinModal = useCallback((artifact) => {
    setPinTarget(artifact);
    setIsPinModalOpen(true);
  }, []);

  const closePinModal = useCallback(() => {
    setIsPinModalOpen(false);
    setPinTarget(null);
  }, []);

  // Fetch reports list (optionally filtered by dataset_id)
  const fetchReports = useCallback(async (filterDatasetId = null) => {
    setReportsLoading(true);
    setReportsError(null);
    try {
      const params = {};
      if (filterDatasetId) {
        params.dataset_id = filterDatasetId;
      }
      const resp = await apiClient.get('/reports', { params });
      const list = resp.data?.reports || [];
      setReports(list);
      return list;
    } catch (err) {
      const msg = extractErrorMessage(err, 'Failed to load reports.');
      setReportsError(msg);
      return [];
    } finally {
      setReportsLoading(false);
    }
  }, []);

  // Fetch single report with all items
  const fetchReport = useCallback(async (reportId) => {
    setActiveReportLoading(true);
    setActiveReportError(null);
    try {
      const resp = await apiClient.get(`/reports/${reportId}`);
      const rep = resp.data;
      setActiveReport(rep);
      return rep;
    } catch (err) {
      const msg = extractErrorMessage(err, 'Failed to load report details.');
      setActiveReportError(msg);
      return null;
    } finally {
      setActiveReportLoading(false);
    }
  }, []);

  // Create a new report associated with dataset_id
  const createReport = useCallback(async ({ title, description, dataset_id }) => {
    setIsSubmitting(true);
    try {
      const payload = {
        title: title.trim(),
        description: description?.trim() || null,
        dataset_id,
      };
      const resp = await apiClient.post('/reports', payload);
      const newReport = resp.data;
      setReports((prev) => [newReport, ...prev]);
      return newReport;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to create report.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  // Update report metadata (title/description)
  const updateReport = useCallback(async (reportId, { title, description }) => {
    setIsSubmitting(true);
    try {
      const payload = {};
      if (title !== undefined) payload.title = title.trim();
      if (description !== undefined) payload.description = description ? description.trim() : null;

      const resp = await apiClient.patch(`/reports/${reportId}`, payload);
      const updated = resp.data;

      // Update in reports list
      setReports((prev) => prev.map((r) => (r.id === reportId ? { ...r, ...updated } : r)));
      // Update active report if currently open
      setActiveReport((prev) => (prev && prev.id === reportId ? { ...prev, ...updated } : prev));
      return updated;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to update report.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  // Delete a report
  const deleteReport = useCallback(async (reportId) => {
    setIsSubmitting(true);
    try {
      await apiClient.delete(`/reports/${reportId}`);
      setReports((prev) => prev.filter((r) => r.id !== reportId));
      setActiveReport((prev) => (prev && prev.id === reportId ? null : prev));
      return true;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to delete report.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  // Pin an artifact snapshot to a report
  const pinArtifact = useCallback(async ({ reportId, itemType, title, caption, artifactPayload }) => {
    setIsSubmitting(true);
    try {
      const payload = {
        item_type: itemType,
        title: title?.trim() || null,
        caption: caption?.trim() || null,
        artifact_payload: artifactPayload,
      };
      const resp = await apiClient.post(`/reports/${reportId}/items`, payload);
      const newItem = resp.data;

      // Update active report if matches
      setActiveReport((prev) => {
        if (!prev || prev.id !== reportId) return prev;
        const currentItems = prev.items || [];
        return {
          ...prev,
          item_count: currentItems.length + 1,
          items: [...currentItems, newItem],
        };
      });

      // Update report item count in list
      setReports((prev) =>
        prev.map((r) => (r.id === reportId ? { ...r, item_count: (r.item_count || 0) + 1 } : r))
      );

      return newItem;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to pin artifact to report.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  // Update item title, caption, or position
  const updateReportItem = useCallback(async (reportId, itemId, updates) => {
    setIsSubmitting(true);
    try {
      const resp = await apiClient.patch(`/reports/${reportId}/items/${itemId}`, updates);
      const updatedItem = resp.data;

      setActiveReport((prev) => {
        if (!prev || prev.id !== reportId) return prev;
        const nextItems = (prev.items || []).map((it) => (it.id === itemId ? updatedItem : it));
        return { ...prev, items: nextItems };
      });
      return updatedItem;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to update report item.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  // Atomically reorder report items
  const reorderReportItems = useCallback(async (reportId, itemIds) => {
    // Optimistically update local activeReport
    let rollbackItems = null;
    setActiveReport((prev) => {
      if (!prev || prev.id !== reportId) return prev;
      rollbackItems = prev.items;
      const itemMap = new Map((prev.items || []).map((it) => [it.id, it]));
      const newItems = itemIds
        .map((id, idx) => {
          const item = itemMap.get(id);
          return item ? { ...item, position: idx } : null;
        })
        .filter(Boolean);
      return { ...prev, items: newItems };
    });

    try {
      const resp = await apiClient.patch(`/reports/${reportId}/items/reorder`, {
        item_ids: itemIds,
      });
      const persistedItems = resp.data;
      setActiveReport((prev) => (prev && prev.id === reportId ? { ...prev, items: persistedItems } : prev));
      return persistedItems;
    } catch (err) {
      // Revert optimistic update
      if (rollbackItems) {
        setActiveReport((prev) => (prev && prev.id === reportId ? { ...prev, items: rollbackItems } : prev));
      }
      throw new Error(extractErrorMessage(err, 'Failed to save new item ordering.'));
    }
  }, []);

  // Delete a report item
  const deleteReportItem = useCallback(async (reportId, itemId) => {
    setIsSubmitting(true);
    try {
      await apiClient.delete(`/reports/${reportId}/items/${itemId}`);
      setActiveReport((prev) => {
        if (!prev || prev.id !== reportId) return prev;
        const remaining = (prev.items || []).filter((it) => it.id !== itemId);
        return {
          ...prev,
          item_count: remaining.length,
          items: remaining,
        };
      });
      setReports((prev) =>
        prev.map((r) =>
          r.id === reportId ? { ...r, item_count: Math.max(0, (r.item_count || 1) - 1) } : r
        )
      );
      return true;
    } catch (err) {
      throw new Error(extractErrorMessage(err, 'Failed to delete report item.'));
    } finally {
      setIsSubmitting(false);
    }
  }, []);

  const value = {
    reports,
    reportsLoading,
    reportsError,
    activeReport,
    activeReportLoading,
    activeReportError,
    isSubmitting,
    isPinModalOpen,
    pinTarget,
    openPinModal,
    closePinModal,
    fetchReports,
    fetchReport,
    createReport,
    updateReport,
    deleteReport,
    pinArtifact,
    updateReportItem,
    reorderReportItems,
    deleteReportItem,
    setActiveReport,
  };

  return <ReportContext.Provider value={value}>{children}</ReportContext.Provider>;
}


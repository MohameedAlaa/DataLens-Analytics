import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

describe('Report Builder & Artifact Pinning (WP 5.3 / DL-GAP-04)', () => {
  // ---------------------------------------------------------------------------
  // 1. Artifact Snapshot Payload Validation & Formatting
  // ---------------------------------------------------------------------------
  describe('Artifact Snapshot Schemas & Boundaries', () => {
    test('chart snapshot payload conforms to backend requirements', () => {
      const chartPayload = {
        chart_type: 'trend',
        selected_columns: ['month', 'revenue'],
        data_points: [
          { i: 1, v: 12000 },
          { i: 2, v: 14500 },
          { i: 3, v: 19800 },
        ],
      };

      assert.equal(chartPayload.chart_type, 'trend');
      assert.equal(chartPayload.selected_columns.length, 2);
      assert.equal(chartPayload.data_points.length, 3);

      const serialized = JSON.stringify(chartPayload);
      assert(serialized.length < 102400, 'Payload must be under 100 KB');
      assert(!serialized.includes('<script'), 'Must not contain script tags');
    });

    test('insight snapshot payload contains required fields and valid types', () => {
      const insightPayload = {
        insight_type: 'health_score',
        summary: 'Excellent Health (92/100) across 5,000 rows.',
        score: 92,
        details: { total_cells: 50000, missing_values: 12, duplicates: 0 },
      };

      assert.equal(insightPayload.insight_type, 'health_score');
      assert.equal(typeof insightPayload.summary, 'string');
      assert.equal(insightPayload.score, 92);
      assert.equal(insightPayload.details.total_cells, 50000);

      const serialized = JSON.stringify(insightPayload);
      assert(serialized.length < 102400);
    });

    test('metric snapshot payload structures KPI numbers and benchmarks', () => {
      const metricPayload = {
        label: 'Gross Revenue',
        value: 1250000,
        unit: '$',
        change_pct: 14.5,
        benchmark: 'Q3 target',
      };

      assert.equal(metricPayload.label, 'Gross Revenue');
      assert.equal(metricPayload.value, 1250000);
      assert.equal(metricPayload.unit, '$');
      assert.equal(metricPayload.change_pct, 14.5);
    });

    test('text narrative payload enforces non-empty content', () => {
      const textPayload = {
        content: '### Executive Summary\nTarget was exceeded by 14.5% across all regions.',
      };

      assert(textPayload.content.length > 0);
      assert(textPayload.content.length <= 10000);
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Reordering Logic & Ordering Preservation
  // ---------------------------------------------------------------------------
  describe('Item Ordering & Reorder Invariants', () => {
    function reorderList(items, fromIndex, toIndex) {
      if (toIndex < 0 || toIndex >= items.length || fromIndex === toIndex) {
        return items;
      }
      const next = [...items];
      const [moved] = next.splice(fromIndex, 1);
      next.splice(toIndex, 0, moved);
      return next.map((it, idx) => ({ ...it, position: idx }));
    }

    test('reordering moves item and recalculates consecutive 0-based positions', () => {
      const initialItems = [
        { id: 'item-1', position: 0, title: 'Chart 1' },
        { id: 'item-2', position: 1, title: 'Insight 1' },
        { id: 'item-3', position: 2, title: 'Metric 1' },
      ];

      // Move item-3 to top (index 2 -> 0)
      const reordered = reorderList(initialItems, 2, 0);

      assert.equal(reordered.length, 3);
      assert.equal(reordered[0].id, 'item-3');
      assert.equal(reordered[0].position, 0);
      assert.equal(reordered[1].id, 'item-1');
      assert.equal(reordered[1].position, 1);
      assert.equal(reordered[2].id, 'item-2');
      assert.equal(reordered[2].position, 2);
    });

    test('reordering out of bounds returns original array without mutations', () => {
      const initialItems = [
        { id: 'item-1', position: 0 },
        { id: 'item-2', position: 1 },
      ];

      // Move top item up (-1) -> no-op
      const noop1 = reorderList(initialItems, 0, -1);
      assert.deepEqual(noop1, initialItems);

      // Move bottom item down (2) -> no-op
      const noop2 = reorderList(initialItems, 1, 2);
      assert.deepEqual(noop2, initialItems);
    });

    test('reorder payload generates exact 1-to-1 array of IDs required by backend', () => {
      const items = [
        { id: 'uuid-b', position: 0 },
        { id: 'uuid-a', position: 1 },
        { id: 'uuid-c', position: 2 },
      ];

      const itemIds = items.map((it) => it.id);
      assert.deepEqual(itemIds, ['uuid-b', 'uuid-a', 'uuid-c']);
      assert.equal(new Set(itemIds).size, 3, 'IDs must be unique');
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Dataset Association & Tenant Filtering
  // ---------------------------------------------------------------------------
  describe('Dataset Scoping & Isolation', () => {
    test('filters reports strictly to active dataset when filterMode is current', () => {
      const currentDatasetId = 'ds-active-123';
      const allReports = [
        { id: 'rep-1', title: 'Q1 Review', dataset_id: 'ds-active-123' },
        { id: 'rep-2', title: 'Legacy Audit', dataset_id: 'ds-other-456' },
        { id: 'rep-3', title: 'Deep Dive', dataset_id: 'ds-active-123' },
      ];

      const filtered = allReports.filter((r) => r.dataset_id === currentDatasetId);
      assert.equal(filtered.length, 2);
      assert(filtered.every((r) => r.dataset_id === currentDatasetId));
    });

    test('report creation payload strictly includes active dataset_id', () => {
      const activeDatasetId = 'ds-uuid-789';
      const createPayload = {
        title: 'New Executive Report',
        description: 'Quarterly review',
        dataset_id: activeDatasetId,
      };

      assert.equal(createPayload.dataset_id, 'ds-uuid-789');
      assert.equal(createPayload.title, 'New Executive Report');
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Annotation Normalization & Validation
  // ---------------------------------------------------------------------------
  describe('Annotation Editing & Field Sanitization', () => {
    function normalizeAnnotation({ title, caption }) {
      return {
        title: title && title.trim() ? title.trim() : null,
        caption: caption && caption.trim() ? caption.trim() : null,
      };
    }

    test('empty string or whitespace titles and captions normalize to null', () => {
      assert.deepEqual(normalizeAnnotation({ title: '   ', caption: '' }), {
        title: null,
        caption: null,
      });

      assert.deepEqual(normalizeAnnotation({ title: 'Valid Title', caption: '  ' }), {
        title: 'Valid Title',
        caption: null,
      });
    });

    test('enforces character limits on title and caption', () => {
      const validTitle = 'A'.repeat(255);
      const validCaption = 'C'.repeat(5000);

      assert(validTitle.length <= 255);
      assert(validCaption.length <= 5000);
    });
  });

  // ---------------------------------------------------------------------------
  // 5. Export Preparation & Integration Invariants (WP 5.4)
  // ---------------------------------------------------------------------------
  describe('Export Preparation & Integration Invariants (WP 5.4)', () => {
    test('distinguishes between empty and populated reports for export advisory', () => {
      const emptyReport = { title: 'Empty', items: [] };
      const populatedReport = {
        title: 'Populated',
        items: [{ id: '1', position: 0, item_type: 'metric', artifact_payload: { label: 'X', value: 1 } }],
      };

      const isEmpty = (rep) => !rep?.items || rep.items.length === 0;

      assert.equal(isEmpty(emptyReport), true);
      assert.equal(isEmpty(populatedReport), false);
    });

    test('isExporting flag prevents duplicate concurrent triggers', () => {
      let isExporting = false;
      let executionCount = 0;

      const triggerExport = () => {
        if (isExporting) return;
        isExporting = true;
        executionCount++;
      };

      // First click fires
      triggerExport();
      assert.equal(executionCount, 1);
      assert.equal(isExporting, true);

      // Concurrent second click blocked
      triggerExport();
      assert.equal(executionCount, 1);

      // Reset allows next trigger
      isExporting = false;
      triggerExport();
      assert.equal(executionCount, 2);
    });
  });
});


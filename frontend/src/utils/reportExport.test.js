import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  sanitizeMarkdownText,
  escapeTableCell,
  generateReportFilename,
  formatChartDataPointsMarkdown,
  generateMarkdownReport,
} from './reportExport.js';

describe('High Fidelity Report Export (WP 5.4 / DL-GAP-04)', () => {
  describe('Sanitization & Safe Serialization', () => {
    it('strips malicious script tags from text inputs', () => {
      const malicious = 'Quarterly Summary <script>alert("XSS")</script> and insights';
      const clean = sanitizeMarkdownText(malicious);
      assert.strictEqual(clean.includes('<script>'), false);
      assert.strictEqual(clean.includes('alert("XSS")'), false);
      assert.strictEqual(clean, 'Quarterly Summary  and insights');
    });

    it('strips iframe and javascript: URIs', () => {
      const input = 'Check this: <iframe src="evil.com"></iframe> and javascript:steal()';
      const clean = sanitizeMarkdownText(input);
      assert.strictEqual(clean.includes('iframe'), false);
      assert.strictEqual(clean.includes('javascript:'), false);
    });

    it('escapes pipe characters and newlines for Markdown table cells', () => {
      const raw = 'Column | Value\nSecond Line';
      const escaped = escapeTableCell(raw);
      assert.strictEqual(escaped, 'Column \\| Value Second Line');
    });

    it('handles null and undefined safely', () => {
      assert.strictEqual(sanitizeMarkdownText(null), '');
      assert.strictEqual(sanitizeMarkdownText(undefined), '');
      assert.strictEqual(escapeTableCell(null), '');
      assert.strictEqual(escapeTableCell(undefined), '');
    });
  });

  describe('Filename Slug Generation', () => {
    it('generates a clean slug with date extension', () => {
      const filename = generateReportFilename('Q4 Sales & Financial Report!', 'md');
      assert.match(filename, /^q4-sales-financial-report-\d{4}-\d{2}-\d{2}\.md$/);
    });

    it('falls back to default slug when title is empty or special characters only', () => {
      const filename = generateReportFilename('!!!$$$###', 'md');
      assert.match(filename, /^datalens-report-\d{4}-\d{2}-\d{2}\.md$/);
    });
  });

  describe('Chart Data Points Formatting', () => {
    it('renders clean Markdown table for tabular data points', () => {
      const dataPoints = [
        { month: 'Jan', revenue: 10000 },
        { month: 'Feb', revenue: 12500 },
      ];
      const table = formatChartDataPointsMarkdown(dataPoints);
      assert.ok(table.includes('| month | revenue |'));
      assert.ok(table.includes('| --- | --- |'));
      assert.ok(table.includes('| Jan | 10000 |'));
      assert.ok(table.includes('| Feb | 12500 |'));
    });

    it('truncates large data point arrays past maxRows with an informative footer', () => {
      const largePoints = Array.from({ length: 30 }, (_, i) => ({
        index: i,
        val: i * 10,
      }));
      const table = formatChartDataPointsMarkdown(largePoints, 25);
      assert.ok(table.includes('| 24 | 240 |'));
      assert.strictEqual(table.includes('| 25 | 250 |'), false);
      assert.ok(table.includes('... and 5 additional recorded data points.'));
    });

    it('handles empty or non-array data points gracefully', () => {
      assert.strictEqual(
        formatChartDataPointsMarkdown([]),
        '> *No tabular data points recorded in snapshot.*'
      );
      assert.strictEqual(
        formatChartDataPointsMarkdown(null),
        '> *No tabular data points recorded in snapshot.*'
      );
    });
  });

  describe('Full Markdown Report Generation', () => {
    it('generates an informative notice for an empty report without crashing', () => {
      const emptyReport = {
        title: 'Empty Marketing Review',
        description: 'No pinned items yet.',
        dataset_name: 'marketing_leads.csv',
        created_at: '2026-10-31T12:00:00Z',
        items: [],
      };
      const md = generateMarkdownReport(emptyReport);
      assert.ok(md.includes('# Empty Marketing Review'));
      assert.ok(md.includes('marketing_leads.csv'));
      assert.ok(md.includes('Notice: This report currently contains no pinned analytical artifacts'));
    });

    it('preserves item ordering by sorting by position', () => {
      const unorderedReport = {
        title: 'Unordered Items Report',
        items: [
          {
            id: 'item-2',
            position: 2,
            item_type: 'text',
            title: 'Third Item',
            artifact_payload: { content: 'This should appear third.' },
          },
          {
            id: 'item-0',
            position: 0,
            item_type: 'metric',
            title: 'First Item',
            artifact_payload: { label: 'Active Users', value: 4500 },
          },
          {
            id: 'item-1',
            position: 1,
            item_type: 'insight',
            title: 'Second Item',
            artifact_payload: { insight_type: 'overview', summary: 'This should appear second.' },
          },
        ],
      };

      const md = generateMarkdownReport(unorderedReport);
      const pos0 = md.indexOf('1. First Item');
      const pos1 = md.indexOf('2. Second Item');
      const pos2 = md.indexOf('3. Third Item');

      assert.ok(pos0 !== -1, 'First item must exist');
      assert.ok(pos1 !== -1, 'Second item must exist');
      assert.ok(pos2 !== -1, 'Third item must exist');
      assert.ok(pos0 < pos1, 'Item 0 must precede Item 1');
      assert.ok(pos1 < pos2, 'Item 1 must precede Item 2');
    });

    it('formats all 4 supported artifact types with annotations correctly', () => {
      const comprehensiveReport = {
        title: 'Quarterly Executive Review',
        description: 'Comprehensive business health and performance metrics.',
        dataset_name: 'q4_enterprise_sales.csv',
        created_at: '2026-10-31T15:30:00Z',
        updated_at: '2026-10-31T16:00:00Z',
        items: [
          {
            position: 0,
            item_type: 'metric',
            title: 'ARR Revenue',
            caption: 'Surpassed annual target by 14%.',
            artifact_payload: {
              label: 'ARR',
              value: 12500000,
              unit: 'USD',
              change_pct: 18.5,
              benchmark: 'Q3 target',
            },
          },
          {
            position: 1,
            item_type: 'chart',
            title: 'Monthly Run Rate',
            caption: 'Consistent upward trajectory across all quarters.',
            artifact_payload: {
              chart_type: 'trend',
              selected_columns: ['month', 'run_rate'],
              data_points: [
                { month: 'Oct', run_rate: 980000 },
                { month: 'Nov', run_rate: 1040000 },
                { month: 'Dec', run_rate: 1120000 },
              ],
            },
          },
          {
            position: 2,
            item_type: 'insight',
            title: 'Customer Retention Anomaly',
            caption: 'Investigate enterprise churn in EMEA.',
            artifact_payload: {
              insight_type: 'outlier',
              summary: 'Customer churn in EMEA spiked by 3.2x relative to historical median.',
              score: 92,
              details: { region: 'EMEA', segment: 'Enterprise', factor: 3.2 },
            },
          },
          {
            position: 3,
            item_type: 'text',
            title: 'Executive Recommendations',
            caption: 'Reviewed by leadership committee.',
            artifact_payload: {
              content: '### Action Items\n\n1. Increase EMEA customer success headcount.\n2. Reallocate Q1 marketing budget.',
            },
          },
        ],
      };

      const md = generateMarkdownReport(comprehensiveReport);

      // Verify metadata
      assert.ok(md.includes('# Quarterly Executive Review'));
      assert.ok(md.includes('q4_enterprise_sales.csv'));
      assert.ok(md.includes('Comprehensive business health and performance metrics.'));

      // Verify Metric
      assert.ok(md.includes('1. ARR Revenue'));
      assert.ok(md.includes('> **Annotation:** Surpassed annual target by 14%.'));
      assert.ok(md.includes('**Metric:** `ARR`'));
      assert.ok(md.includes('**Value:** **12,500,000 USD**'));
      assert.ok(md.includes('**Period Change:** `+18.5%`'));
      assert.ok(md.includes('**Benchmark:** vs *Q3 target*'));

      // Verify Chart
      assert.ok(md.includes('2. Monthly Run Rate'));
      assert.ok(md.includes('> **Annotation:** Consistent upward trajectory across all quarters.'));
      assert.ok(md.includes('**Visualization Type:** `TREND`'));
      assert.ok(md.includes('| month | run_rate |'));
      assert.ok(md.includes('| Oct | 980000 |'));

      // Verify Insight
      assert.ok(md.includes('3. Customer Retention Anomaly'));
      assert.ok(md.includes('- **Classification:** `OUTLIER`'));
      assert.ok(md.includes('- **Confidence Score:** `92/100`'));
      assert.ok(md.includes('Customer churn in EMEA spiked by 3.2x'));
      assert.ok(md.includes('| region | EMEA |'));

      // Verify Text
      assert.ok(md.includes('4. Executive Recommendations'));
      assert.ok(md.includes('### Action Items'));
      assert.ok(md.includes('1. Increase EMEA customer success headcount.'));
    });

    it('handles unexpected or unknown artifact types gracefully without omitting them', () => {
      const oddReport = {
        title: 'Custom Artifacts',
        items: [
          {
            position: 0,
            item_type: 'custom_graph',
            title: 'Experimental Graph',
            artifact_payload: { foo: 'bar' },
          },
        ],
      };
      const md = generateMarkdownReport(oddReport);
      assert.ok(md.includes('1. Experimental Graph'));
      assert.ok(md.includes('Unsupported artifact type: `custom_graph`'));
    });
  });
});


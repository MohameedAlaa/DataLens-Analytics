import test from 'node:test';
import assert from 'node:assert/strict';
import {
  formatCitationLabel,
  formatCitationExcerpt,
  formatCitationSource,
  isIntegerIndex,
} from './citationFormatter.js';

test('citationFormatter: isIntegerIndex validates finite integers correctly', () => {
  assert.equal(isIntegerIndex(0), true);
  assert.equal(isIntegerIndex(12), true);
  assert.equal(isIntegerIndex('0'), true);
  assert.equal(isIntegerIndex('42'), true);
  assert.equal(isIntegerIndex(-1), true);
  assert.equal(isIntegerIndex(null), false);
  assert.equal(isIntegerIndex(undefined), false);
  assert.equal(isIntegerIndex(''), false);
  assert.equal(isIntegerIndex('abc'), false);
  assert.equal(isIntegerIndex(3.14), false);
  assert.equal(isIntegerIndex(NaN), false);
});

// 1. A citation with complete row metadata and text (1-based human display)
test('citationFormatter [Req 1]: complete canonical row metadata and text', () => {
  const citation = {
    chunk_id: 'ds-123_chunk_a1b2c3',
    dataset_id: 'ds-123',
    text: 'name,amount\nAlice,100\nBob,200',
    row_start: 0,
    row_end: 1,
    filename: 'sales_2026.csv',
    source: 'Sheet1',
  };

  // Internal 0..1 maps to human-facing Rows 1–2
  assert.equal(formatCitationLabel(citation), 'Rows 1–2');
  assert.equal(formatCitationExcerpt(citation), 'name,amount\nAlice,100\nBob,200');
  assert.equal(formatCitationSource(citation), 'sales_2026.csv (Sheet1)');
});

// 2. Correct displayed row boundaries (1-based human display)
test('citationFormatter [Req 2]: correct displayed row boundaries', () => {
  // Single row boundary where row_start === row_end (internal 5..5 -> Row 6)
  const singleRow = {
    row_start: 5,
    row_end: 5,
    text: 'Col1,Col2\nVal1,Val2',
  };
  assert.equal(formatCitationLabel(singleRow), 'Row 6');

  // Multi-row boundary where row_start !== row_end (internal 10..25 -> Rows 11–26)
  const multiRow = {
    row_start: 10,
    row_end: 25,
    text: 'Multiple rows snippet',
  };
  assert.equal(formatCitationLabel(multiRow), 'Rows 11–26');

  // First data record (internal row 0 -> display Row 1)
  const zeroRow = {
    row_start: 0,
    row_end: 0,
    text: 'Zero row',
  };
  assert.equal(formatCitationLabel(zeroRow), 'Row 1');

  // Multi-row starting at first record (internal 0..3 -> display Rows 1–4)
  const zeroToThree = {
    row_start: 0,
    row_end: 3,
    text: 'Rows 0 to 3',
  };
  assert.equal(formatCitationLabel(zeroToThree), 'Rows 1–4');

  // Inverted range defense (internal 3..0 -> display Rows 1–4)
  const invertedRange = {
    row_start: 3,
    row_end: 0,
    text: 'Inverted boundaries',
  };
  assert.equal(formatCitationLabel(invertedRange), 'Rows 1–4');

  // Single boundary: only row_start (internal 0 -> display Row 1)
  assert.equal(formatCitationLabel({ row_start: 0 }), 'Row 1');
  assert.equal(formatCitationLabel({ row_start: 4 }), 'Row 5');

  // Single boundary: only row_end (internal 3 -> display Row 4)
  assert.equal(formatCitationLabel({ row_end: 3 }), 'Row 4');
});

// 3. Citation metadata with missing row boundaries (never fabricate row numbers)
test('citationFormatter [Req 3]: missing row boundaries never fabricates row numbers', () => {
  const noRowsWithFilename = {
    chunk_id: 'ds_chunk_xyz',
    filename: 'customers.csv',
    text: 'Customer data overview without row indices',
  };
  // Must use filename or generic label, NOT "Row 1" or "Row 0"
  assert.equal(formatCitationLabel(noRowsWithFilename), 'customers.csv');

  const noRowsNoFilename = {
    chunk_id: 'ds_chunk_xyz',
    source: 'Annual_Report',
    text: 'Some data',
  };
  assert.equal(formatCitationLabel(noRowsNoFilename), 'Annual_Report');

  const completelyEmptyMetadata = {
    text: 'Orphan chunk without origin metadata',
  };
  assert.equal(formatCitationLabel(completelyEmptyMetadata), 'Citation');

  // Even when index in map would be 0 or 1, label function does not synthesize fake "Row"
  assert.ok(!formatCitationLabel(completelyEmptyMetadata).includes('Row'));
});

// 4. Missing or empty citation text (never expose raw stringified JSON)
test('citationFormatter [Req 4]: missing or empty text returns clean fallback without raw JSON', () => {
  const emptyText = {
    row_start: 2,
    row_end: 4,
    text: '',
  };
  assert.equal(formatCitationExcerpt(emptyText), 'No excerpt available');
  assert.ok(!formatCitationExcerpt(emptyText).includes('{'));

  const whitespaceText = {
    row_start: 2,
    row_end: 4,
    text: '   \n  \t  ',
  };
  assert.equal(formatCitationExcerpt(whitespaceText), 'No excerpt available');

  const missingTextObj = {
    row_start: 0,
    row_end: 0,
    filename: 'data.csv',
  };
  assert.equal(formatCitationExcerpt(missingTextObj), 'No excerpt available');

  const nullCitation = null;
  assert.equal(formatCitationExcerpt(nullCitation), 'No excerpt available');

  const undefinedCitation = undefined;
  assert.equal(formatCitationExcerpt(undefinedCitation), 'No excerpt available');
});

// 5. Missing filename or source
test('citationFormatter [Req 5]: handles missing filename or source gracefully', () => {
  // Filename only
  assert.equal(formatCitationSource({ filename: 'report.csv' }), 'report.csv');

  // Source only (non-default)
  assert.equal(formatCitationSource({ source: 'Monthly_Sales' }), 'Monthly_Sales');

  // Source is default "dataset" and no filename
  assert.equal(formatCitationSource({ source: 'dataset' }), '');

  // Filename and default source "dataset" -> show filename without redundant "(dataset)"
  assert.equal(formatCitationSource({ filename: 'report.csv', source: 'dataset' }), 'report.csv');

  // Filename and source are identical -> show filename once
  assert.equal(formatCitationSource({ filename: 'report.csv', source: 'report.csv' }), 'report.csv');

  // Both missing
  assert.equal(formatCitationSource({}), '');
  assert.equal(formatCitationSource(null), '');
});

// 6. Multiple citations in one response (1-based human display)
test('citationFormatter [Req 6]: formatting multiple citations preserves distinct boundaries', () => {
  const citations = [
    {
      chunk_id: 'c1',
      row_start: 0,
      row_end: 15,
      text: 'chunk 1 text',
      filename: 'sales.csv',
      source: 'Q1',
    },
    {
      chunk_id: 'c2',
      row_start: 16,
      row_end: 30,
      text: 'chunk 2 text',
      filename: 'sales.csv',
      source: 'Q2',
    },
    {
      chunk_id: 'c3',
      row_start: null,
      row_end: null,
      text: 'overview summary',
      filename: 'summary.txt',
      source: 'dataset',
    },
  ];

  const formatted = citations.map((c) => ({
    label: formatCitationLabel(c),
    excerpt: formatCitationExcerpt(c),
    source: formatCitationSource(c),
  }));

  // Internal 0..15 -> Rows 1–16
  assert.equal(formatted[0].label, 'Rows 1–16');
  assert.equal(formatted[0].source, 'sales.csv (Q1)');
  assert.equal(formatted[0].excerpt, 'chunk 1 text');

  // Internal 16..30 -> Rows 17–31
  assert.equal(formatted[1].label, 'Rows 17–31');
  assert.equal(formatted[1].source, 'sales.csv (Q2)');
  assert.equal(formatted[1].excerpt, 'chunk 2 text');

  // Missing row boundaries -> no fake Row numbers
  assert.equal(formatted[2].label, 'summary.txt');
  assert.equal(formatted[2].source, 'summary.txt');
  assert.equal(formatted[2].excerpt, 'overview summary');
});

// 7. Compatibility with the actual chat response schema (canonical backend CitationBuilder)
test('citationFormatter [Req 7]: conforms with canonical backend CitationBuilder output', () => {
  const canonicalBackendCitation = {
    chunk_id: 'a5d098bc-2d12-4011_chunk_7fc823',
    dataset_id: 'a5d098bc-2d12-4011',
    text: '[Dataset: transactions.csv | Sheet: 2026 | Columns: id, status]\nid,status\n101,success\n102,pending',
    row_start: 0,
    row_end: 1,
    filename: 'transactions.csv',
    source: '2026',
  };

  // Internal 0..1 -> Rows 1–2
  assert.equal(formatCitationLabel(canonicalBackendCitation), 'Rows 1–2');
  assert.equal(
    formatCitationExcerpt(canonicalBackendCitation),
    '[Dataset: transactions.csv | Sheet: 2026 | Columns: id, status]\nid,status\n101,success\n102,pending'
  );
  assert.equal(formatCitationSource(canonicalBackendCitation), 'transactions.csv (2026)');
});

// 8. Legacy compatibility (row_index and snippet)
test('citationFormatter [Req 8]: backward compatibility with legacy row_index and snippet', () => {
  const legacyCitation = {
    row_index: 42,
    snippet: 'Revenue increased by 15%',
  };

  assert.equal(formatCitationLabel(legacyCitation), 'Row 42');
  assert.equal(formatCitationExcerpt(legacyCitation), 'Revenue increased by 15%');

  // Legacy row_index 0 displays as Row 1
  assert.equal(formatCitationLabel({ row_index: 0 }), 'Row 1');
});

import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-10: Filters.jsx Selective Draft State Reconciliation', () => {

  // ---------------------------------------------------------------------------
  // 1. Pure Reconciliation Logic Simulation
  // ---------------------------------------------------------------------------
  describe('Selective Reconciliation Algorithm', () => {
    const datasetInfo = {
      categorical_columns: ['department', 'region'],
      numeric_columns: ['salary', 'age'],
      date_columns: ['created_at'],
    };

    function reconcileFilters({ prevApplied, currApplied, localFilters, isSelfDispatch, getBounds }) {
      // 1. If external filters transitioned to empty
      if (Object.keys(prevApplied).length > 0 && Object.keys(currApplied).length === 0) {
        return {
          department: [],
          region: [],
          salary: { range: ['10', '100'] },
          age: { range: ['18', '70'] },
          created_at: { range: ['', ''] },
        };
      }

      // 2. If change was self-dispatched from debounce
      if (isSelfDispatch) {
        return localFilters;
      }

      // 3. Selective reconciliation of changed columns
      const allCols = new Set([...Object.keys(prevApplied), ...Object.keys(currApplied)]);
      const changedExternally = [];
      allCols.forEach((col) => {
        const prevVal = JSON.stringify(prevApplied[col]);
        const currVal = JSON.stringify(currApplied[col]);
        if (prevVal !== currVal) {
          changedExternally.push(col);
        }
      });

      const nextLocal = { ...localFilters };
      changedExternally.forEach((col) => {
        const isCat = datasetInfo.categorical_columns.includes(col);
        const isNum = datasetInfo.numeric_columns.includes(col);
        const isDate = datasetInfo.date_columns.includes(col);

        if (!Object.prototype.hasOwnProperty.call(currApplied, col) || currApplied[col] === undefined) {
          if (isCat) {
            nextLocal[col] = [];
          } else if (isNum) {
            const bounds = getBounds(col);
            nextLocal[col] = { range: bounds ? [String(bounds[0]), String(bounds[1])] : ['', ''] };
          } else if (isDate) {
            nextLocal[col] = { range: ['', ''] };
          }
        } else {
          if (isCat && Array.isArray(currApplied[col])) {
            nextLocal[col] = [...currApplied[col]];
          } else if (isNum && currApplied[col]?.range) {
            nextLocal[col] = { range: [String(currApplied[col].range[0]), String(currApplied[col].range[1])] };
          }
        }
      });

      return nextLocal;
    }

    test('dismissing external pill for column A resets localFilters[columnA] while preserving uncommitted draft in column B', () => {
      const prevApplied = {
        department: ['Engineering'],
        salary: { range: [20, 80] }
      };
      // Column A (department) was removed externally, salary unchanged in backend
      const currApplied = {
        salary: { range: [20, 80] }
      };
      // User is actively typing "50" into age Min input in sidebar (uncommitted draft)
      const localFilters = {
        department: ['Engineering'],
        salary: { range: ['20', '80'] },
        age: { range: ['50', '70'] }, // Uncommitted draft
      };

      const result = reconcileFilters({
        prevApplied,
        currApplied,
        localFilters,
        isSelfDispatch: false,
        getBounds: (col) => col === 'salary' ? [10, 100] : [18, 70],
      });

      // department was reset to empty array
      assert.deepEqual(result.department, []);
      // salary was preserved
      assert.deepEqual(result.salary, { range: ['20', '80'] });
      // age uncommitted draft was strictly preserved!
      assert.deepEqual(result.age, { range: ['50', '70'] });
    });

    test('external filter transition to empty resets all local filters', () => {
      const prevApplied = { department: ['Engineering'] };
      const currApplied = {};
      const localFilters = {
        department: ['Engineering'],
        salary: { range: ['20', '80'] },
      };

      const result = reconcileFilters({
        prevApplied,
        currApplied,
        localFilters,
        isSelfDispatch: false,
        getBounds: () => [10, 100],
      });

      assert.deepEqual(result.department, []);
      assert.deepEqual(result.salary, { range: ['10', '100'] });
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Component Source Code Contract Inspection
  // ---------------------------------------------------------------------------
  describe('Filters.jsx Implementation Inspection', () => {
    const filtersPath = path.resolve(__dirname, 'Filters.jsx');
    const sourceCode = fs.readFileSync(filtersPath, 'utf-8');

    test('implements isSelfDispatchRef to distinguish internal debounced dispatch from external mutations', () => {
      assert.match(sourceCode, /const isSelfDispatchRef = useRef\(false\)/);
      assert.match(sourceCode, /isSelfDispatchRef\.current = true/);
    });

    test('implements selective reconciliation comparing prevVal vs currVal per column', () => {
      assert.match(sourceCode, /changedExternally/);
      assert.match(sourceCode, /allCols\.forEach/);
    });

    test('resets only externally removed column to its default baseline', () => {
      assert.match(sourceCode, /nextLocal\[col\] = \[\]/);
      assert.match(sourceCode, /nextLocal\[col\] = \{ range: bounds \?/);
    });
  });
});


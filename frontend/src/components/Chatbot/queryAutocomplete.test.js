import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-09: Schema-Grounded Query Autocomplete (Component & Accessibility Contract)', () => {
  const autocompletePath = path.resolve(__dirname, 'QueryAutocomplete.jsx');
  const autocompleteSource = fs.readFileSync(autocompletePath, 'utf-8');

  const chatbotPath = path.resolve(__dirname, 'Chatbot.jsx');
  const chatbotSource = fs.readFileSync(chatbotPath, 'utf-8');

  // ---------------------------------------------------------------------------
  // 1. WAI-ARIA Combobox 1.2 Specification Contract
  // ---------------------------------------------------------------------------
  describe('WAI-ARIA Combobox 1.2 Semantics', () => {
    test('configures input with role="combobox" and aria-autocomplete="list"', () => {
      assert.match(autocompleteSource, /input\.setAttribute\('role',\s*'combobox'\)/);
      assert.match(autocompleteSource, /input\.setAttribute\('aria-autocomplete',\s*'list'\)/);
    });

    test('binds input aria-expanded state dynamically', () => {
      assert.match(autocompleteSource, /input\.setAttribute\('aria-expanded',\s*isOpen \? 'true' : 'false'\)/);
    });

    test('binds input aria-controls to listbox id and manages aria-activedescendant', () => {
      assert.match(autocompleteSource, /input\.setAttribute\('aria-controls',\s*'copilot-autocomplete-listbox'\)/);
      assert.match(autocompleteSource, /input\.setAttribute\('aria-activedescendant',/);
      assert.match(autocompleteSource, /input\.removeAttribute\('aria-activedescendant'\)/);
    });

    test('renders popup container with role="listbox", id, and accessible label', () => {
      assert.match(autocompleteSource, /id="copilot-autocomplete-listbox"/);
      assert.match(autocompleteSource, /role="listbox"/);
      assert.match(autocompleteSource, /data-testid="copilot-autocomplete-listbox"/);
      assert.match(autocompleteSource, /aria-label="Query suggestions"/);
    });

    test('renders suggestion items with role="option" and aria-selected', () => {
      assert.match(autocompleteSource, /role="option"/);
      assert.match(autocompleteSource, /aria-selected=\{isSelected\}/);
      assert.match(autocompleteSource, /id=\{`copilot-autocomplete-opt-\$\{idx\}`\}/);
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Keyboard Interaction & Protocol Gates
  // ---------------------------------------------------------------------------
  describe('Keyboard Protocol & Threshold Enforcement', () => {
    test('enforces minimum trigger threshold of 2 characters', () => {
      assert.match(autocompleteSource, /currentWord\.length\s*<\s*2/);
    });

    test('caps suggestion list to maximum 6 items', () => {
      assert.match(autocompleteSource, /\.slice\(0,\s*6\)/);
    });

    test('supports ArrowDown and ArrowUp selection navigation', () => {
      assert.match(autocompleteSource, /e\.key === 'ArrowDown'/);
      assert.match(autocompleteSource, /e\.key === 'ArrowUp'/);
    });

    test('Enter selects the active suggestion', () => {
      assert.match(autocompleteSource, /e\.key === 'Enter'/);
      assert.match(autocompleteSource, /applySuggestion/);
    });

    test('skips exact no-op matches so completed column names do not hijack Enter submit', () => {
      assert.match(autocompleteSource, /item\.value\.toLowerCase\(\)\s*===\s*currentWord/);
    });

    test('Escape dismisses the dropdown without altering query', () => {
      assert.match(autocompleteSource, /e\.key === 'Escape'/);
      assert.match(autocompleteSource, /setIsOpen\(false\)/);
    });

    test('Tab closes dropdown without selecting (defends natural tab navigation)', () => {
      assert.match(autocompleteSource, /e\.key === 'Tab'/);
      // Ensure Tab does not invoke applySuggestion
      const tabBlock = autocompleteSource.split("e.key === 'Tab'")[1]?.slice(0, 150) || '';
      assert.ok(!tabBlock.includes('applySuggestion('), 'Tab key must not select suggestion');
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Chatbot Form Integration
  // ---------------------------------------------------------------------------
  describe('Chatbot Form Integration', () => {
    test('Chatbot imports QueryAutocomplete', () => {
      assert.match(chatbotSource, /import QueryAutocomplete from '\.\/QueryAutocomplete';/);
    });

    test('Chatbot mounts QueryAutocomplete connected to inputRef and datasetInfo', () => {
      assert.match(chatbotSource, /<QueryAutocomplete/);
      assert.match(chatbotSource, /inputRef=\{inputRef\}/);
      assert.match(chatbotSource, /datasetInfo=\{datasetInfo\}/);
      assert.match(chatbotSource, /hygieneProfile=\{hygieneProfile\}/);
    });
  });
});


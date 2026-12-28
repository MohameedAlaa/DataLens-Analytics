const fs = require('fs');

const nb = JSON.parse(fs.readFileSync('notebooks/ml/DL-GAP-07/02_Feature_Selection_and_Leakage_Prevention.ipynb', 'utf8'));
console.log('Total cells:', nb.cells.length);

let codeCellCount = 0;
let errorsFound = 0;

nb.cells.forEach((cell, i) => {
  if (cell.cell_type === 'code') {
    codeCellCount++;
    console.log(`\n--- Code Cell ${codeCellCount} (cell idx ${i}, exec_count: ${cell.execution_count}) ---`);
    const preview = (Array.isArray(cell.source) ? cell.source.join('') : cell.source).split('\n')[0];
    console.log(`Source preview: ${preview}`);
    
    if (!cell.outputs || cell.outputs.length === 0) {
      console.log('Outputs: [NONE]');
    } else {
      cell.outputs.forEach((out, outIdx) => {
        if (out.output_type === 'error') {
          errorsFound++;
          console.log(`  ERROR in output ${outIdx}: ${out.ename} - ${out.evalue}`);
          if (out.traceback) console.log(out.traceback.slice(0, 3).join('\n'));
        } else if (out.output_type === 'stream') {
          const txt = Array.isArray(out.text) ? out.text.join('') : out.text;
          console.log(`  [stream ${out.name}]: ${txt.trim().split('\n')[0]}`);
          if (txt.includes('FAIL') || txt.includes('Error') || txt.includes('Traceback')) {
            console.log(`    FULL STREAM: ${txt.trim()}`);
          }
        } else if (out.output_type === 'display_data' || out.output_type === 'execute_result') {
          console.log(`  [${out.output_type}]: mimes: ${Object.keys(out.data || {}).join(', ')}`);
        }
      });
    }
  }
});

console.log(`\n========================================`);
console.log(`Total code cells: ${codeCellCount}`);
console.log(`Errors found: ${errorsFound}`);


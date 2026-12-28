const fs = require('fs');

const nb = JSON.parse(fs.readFileSync('notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb', 'utf8'));
console.log('Total cells:', nb.cells.length);
nb.cells.forEach((cell, i) => {
  console.log('==================== CELL ' + i + ' (' + cell.cell_type + ', exec: ' + cell.execution_count + ') ====================');
  console.log(Array.isArray(cell.source) ? cell.source.join('') : cell.source);
  if (cell.outputs && cell.outputs.length > 0) {
    console.log('--- OUTPUTS (' + cell.outputs.length + ') ---');
    cell.outputs.forEach(out => {
      if (out.output_type === 'stream') {
        console.log('[stream ' + out.name + ']: ' + (Array.isArray(out.text) ? out.text.join('') : out.text).substring(0, 200));
      } else if (out.output_type === 'execute_result' || out.output_type === 'display_data') {
        console.log('[' + out.output_type + ']: ' + Object.keys(out.data || {}).join(', '));
      } else if (out.output_type === 'error') {
        console.log('[error]: ' + out.ename + ': ' + out.evalue);
      }
    });
  }
});


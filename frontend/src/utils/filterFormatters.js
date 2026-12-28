/**
 * Format human-readable string for numeric/operator predicates
 */
export function formatFilterValue(val) {
  if (Array.isArray(val)) return val.join(', ');
  if (val && typeof val === 'object') {
    if (Array.isArray(val.range)) {
      const lo = val.range[0];
      const hi = val.range[1];
      if (lo !== '' && hi !== '' && lo !== undefined && hi !== undefined) {
        return `${lo} – ${hi}`;
      }
      if (lo !== '' && lo !== undefined) return `>= ${lo}`;
      if (hi !== '' && hi !== undefined) return `<= ${hi}`;
      return 'All';
    }
    if (val['>='] !== undefined && val['<='] !== undefined) {
      if (val['>='] === val['<=']) return `= ${val['>=']}`;
      return `${val['>=']} – ${val['<=']}`;
    }
    if (val['>='] !== undefined && val['<'] !== undefined) return `[${val['>=']}, ${val['<']})`;
    if (val['<'] !== undefined && val['>'] !== undefined) return `< ${val['<']} or > ${val['>']}`;
    if (val['!='] !== undefined) return val['!='] === null ? 'Non-null' : `!= ${val['!=']}`;
    if (val['=='] !== undefined) return `= ${val['==']}`;
    if (val['>='] !== undefined) return `>= ${val['>=']}`;
    if (val['<='] !== undefined) return `<= ${val['<=']}`;
    if (val['>'] !== undefined) return `> ${val['>']}`;
    if (val['<'] !== undefined) return `< ${val['<']}`;
  }
  return String(val ?? '');
}


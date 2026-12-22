// Pure helpers: decoding, CSV parsing, header layout, sorting.

// Official files are Big5; accept UTF-8 too in case a file was re-saved.
export function decode(buffer) {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(buffer);
  } catch {
    return new TextDecoder('big5').decode(buffer);
  }
}

export function parseCsv(text) {
  const rows = [];
  let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') { cell += '"'; i++; }
      else quoted = false;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(cell); cell = ''; }
    else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else if (c !== '\r') cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter(r => r.some(v => v.trim()));
}

export function toNumber(value) {
  const s = value.replace(/[,%\s]/g, '');
  return /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : null;
}

const isBlank = v => ['', '-', '不適用'].includes(v.trim());

export function columnKind(values) {
  const filled = values.filter(v => !isBlank(v));
  if (filled.length && filled.every(v => toNumber(v) !== null)) return 'number';
  return filled.some(v => v.length > 30) ? 'long' : 'text';
}

// Rebuild the official multi-level header from the flattened CSV names:
// group / metric (unit) / year or change. Wording is never altered, only split.
export function layoutHeaders(names) {
  let previous = null;
  return names.map(name => {
    let rest = name, group = '', sub = '';
    const g = rest.match(/^([^-]*(?:資訊|公司|情形))-(.+)$/);
    if (g) [, group, rest] = g;

    const y = rest.match(/-(\d+年度?)(?=\(|$)/);
    if (y) { sub = y[1]; rest = rest.replace(y[0], ''); }

    const u = rest.match(/\(([^()]*)\)$/);
    let unit = u ? u[1] : '';
    let metric = u ? rest.slice(0, u.index) : rest;

    // A change column belongs under the metric whose years precede it.
    const change = metric.match(/^(.*?)-?調整變動情形$/);
    if (change && previous?.sub && previous.metric === change[1]) {
      ({ group, metric, unit } = previous);
      sub = '調整變動情形(%)';
    }
    previous = { name, group, metric, unit, sub };
    return previous;
  });
}

export function compareCells(a, b, kind, direction) {
  if (isBlank(a) || isBlank(b)) return isBlank(a) - isBlank(b); // blanks always last
  const order = kind === 'number'
    ? toNumber(a) - toNumber(b)
    : a.localeCompare(b, 'zh-Hant', { numeric: true });
  return order * direction;
}

// Newest median salary, else newest average salary, else -1. On equal years the
// first column wins: overall salary comes before the split by gender.
export function defaultSortColumn(names) {
  const newest = re => {
    let best = -1, bestYear = -1;
    names.forEach((name, i) => {
      const year = Number(name.match(re)?.[1] ?? -1);
      if (year > bestYear) { best = i; bestYear = year; }
    });
    return best;
  };
  const median = newest(/員工薪資-中位數.*-(\d+)年/);
  return median >= 0 ? median : newest(/平均員工薪資費用-(\d+)年/);
}

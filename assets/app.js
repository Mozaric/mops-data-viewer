import { decode, parseCsv, toNumber, columnKind, layoutHeaders, compareCells, defaultSortColumn } from './lib.js';

const $ = id => document.getElementById(id);
const LEAD = ['市場別', '產業類別', '公司代號', '公司名稱']; // frozen columns, in display order
const HIDDEN_KEY = 'mops-data-viewer.hiddenGroups'; // localStorage: { document name: [hidden groups] }
// Employees needed for the faint and the strong highlight
const MEDIUM_HEADCOUNT = 500;
const LARGE_HEADCOUNT = 1000;
const CHUNK = 150; // rows added per scroll step

let manifest;
let table = { columns: [], rows: [], notes: [] };
let sort = { index: -1, direction: -1 };
let hiddenGroups = new Set();
let visibleRows = [], rendered = 0, loadId = 0;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function fillSelect(select, values, allLabel) {
  const current = select.value;
  select.replaceChildren(...values.map(v => el('option', { value: v, textContent: v })));
  if (allLabel) select.prepend(el('option', { value: '', textContent: allLabel }));
  select.value = values.includes(current) ? current : (allLabel ? '' : values[0]);
}

function setStatus(...parts) {
  const skipped = (manifest?.skipped ?? []).map(name => `檔名不符規則，未讀取：${name}`);
  $('status').textContent = [...parts, ...skipped].join('　·　');
}

// ---------- Loading ----------

async function fetchRows(file) {
  const res = await fetch('data/' + encodeURIComponent(file));
  if (!res.ok) throw new Error(`${file}（HTTP ${res.status}）`);
  return parseCsv(decode(await res.arrayBuffer()));
}

// Merge every file of one document and year, matching columns by name.
function mergeFiles(files, parsed) {
  const names = [...LEAD];
  parsed.forEach(([header]) => header.forEach(h => {
    if (h.trim() && !names.includes(h)) names.push(h);
  }));
  const rows = [], seen = new Set();
  let duplicates = 0;
  parsed.forEach(([header, ...body], i) => {
    const source = names.map(n => header.indexOf(n));
    for (const raw of body) {
      const row = source.map(s => (raw[s] ?? '').trim());
      row[0] = files[i].market;
      const key = `${row[0]}|${row[2]}`;
      if (seen.has(key)) { duplicates++; continue; }
      seen.add(key);
      rows.push(row);
    }
  });
  const columns = layoutHeaders(names).map((column, i) => ({
    ...column, index: i, kind: i < LEAD.length ? 'text' : columnKind(rows.map(r => r[i])),
  }));
  return { columns, rows, notes: duplicates ? [`已略過 ${duplicates} 筆重複公司`] : [] };
}

async function loadTable() {
  const id = ++loadId;
  const files = manifest.files.filter(f => f.doc === $('doc').value && f.year === $('year').value);
  $('status').textContent = '讀取中…';
  try {
    const parsed = await Promise.all(files.map(f => fetchRows(f.file)));
    if (id !== loadId) return; // a newer selection is already loading
    table = mergeFiles(files, parsed);
  } catch (error) {
    if (id !== loadId) return;
    table = { columns: [], rows: [], notes: [] };
    render();
    setStatus(`讀取失敗：${error.message}`);
    return;
  }
  sort = { index: defaultSortColumn(table.columns.map(c => c.name)), direction: -1 };
  if (sort.index < 0) sort = { index: 2, direction: 1 };
  hiddenGroups = new Set(readHidden()[$('doc').value]);
  const unique = i => [...new Set(table.rows.map(r => r[i]))].sort((a, b) => a.localeCompare(b, 'zh-Hant'));
  fillSelect($('market'), unique(0), '全部');
  fillSelect($('industry'), unique(1), '全部');
  renderGroupMenu();
  render();
  $('scroller').scrollTo(0, 0);
}

function updateYears() {
  const years = manifest.files.filter(f => f.doc === $('doc').value).map(f => f.year);
  fillSelect($('year'), [...new Set(years)].sort((a, b) => b - a));
}

// ---------- Rendering ----------

const shownColumns = () => table.columns.filter(c => !hiddenGroups.has(c.group));

function readHidden() {
  try {
    return JSON.parse(localStorage.getItem(HIDDEN_KEY)) ?? {};
  } catch {
    return {}; // storage blocked or corrupted: fall back to showing everything
  }
}

function saveHidden() {
  try {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify({ ...readHidden(), [$('doc').value]: [...hiddenGroups] }));
  } catch { /* storage blocked: the choice still applies until reload */ }
}

function renderGroupMenu() {
  const groups = [...new Set(table.columns.map(c => c.group).filter(Boolean))];
  $('groups').replaceChildren(...groups.map(group => {
    const box = el('input', { type: 'checkbox', checked: !hiddenGroups.has(group) });
    box.onchange = () => {
      box.checked ? hiddenGroups.delete(group) : hiddenGroups.add(group);
      saveHidden();
      render();
    };
    return el('label', {}, box, group);
  }));
}

function headerCell(label, unit, { colSpan = 1, rowSpan = 1, column, className = '' }) {
  const content = [el('span', { textContent: label })];
  if (unit) content.push(el('small', { textContent: `(${unit})` }));
  const th = el('th', { colSpan, rowSpan, className });
  if (!column) { th.append(...content); return th; }

  th.title = column.name;
  th.classList.add(column.kind);
  if (label.length > 16) th.classList.add('wordy');
  if (column.index < LEAD.length) th.classList.add('lead', `lead${column.index}`);
  const button = el('button', { type: 'button' }, ...content);
  button.onclick = () => sortBy(column);
  if (sort.index === column.index) {
    th.classList.add('sorted');
    th.ariaSort = sort.direction > 0 ? 'ascending' : 'descending';
  }
  th.append(button);
  return th;
}

function renderHead(columns) {
  const rows = [el('tr'), el('tr'), el('tr')];
  rows[0].append(el('th', { rowSpan: 3, className: 'lead rank', textContent: '#' }));
  const run = (start, same) => {
    let end = start + 1;
    while (end < columns.length && same(columns[start], columns[end])) end++;
    return end - start;
  };
  for (let i = 0; i < columns.length;) {
    const c = columns[i];
    if (!c.group) {
      rows[0].append(headerCell(c.name, '', { rowSpan: 3, column: c }));
      i++;
      continue;
    }
    const groupSpan = run(i, (a, b) => a.group === b.group);
    rows[0].append(headerCell(c.group, '', { colSpan: groupSpan, className: 'group' }));
    for (let j = i; j < i + groupSpan;) {
      const m = columns[j];
      if (!m.sub) {
        rows[1].append(headerCell(m.metric, m.unit, { rowSpan: 2, column: m }));
        j++;
        continue;
      }
      const span = run(j, (a, b) => b.sub && a.group === b.group && a.metric === b.metric);
      rows[1].append(headerCell(m.metric, m.unit, { colSpan: span, className: 'metric' }));
      for (const leaf of columns.slice(j, j + span)) rows[2].append(headerCell(leaf.sub, '', { column: leaf }));
      j += span;
    }
    i += groupSpan;
  }
  $('grid').tHead.replaceChildren(...rows);
}

function bodyCell(value, column) {
  const td = el('td', { className: column.kind });
  if (column.index < LEAD.length) td.classList.add('lead', `lead${column.index}`);
  if (sort.index === column.index) td.classList.add('sorted');
  if (column.kind === 'long') {
    if (value) {
      const button = el('button', { type: 'button', textContent: value, ariaExpanded: 'false' });
      td.append(button);
      // Long texts of one company are read together, so they open and close as one.
      // The handler is on the cell: clicks on the button (or its keyboard use) bubble up.
      td.onclick = () => {
        const expanded = String(button.ariaExpanded !== 'true');
        td.parentElement.querySelectorAll('td.long button').forEach(b => { b.ariaExpanded = expanded; });
      };
    }
    return td;
  }
  const number = column.kind === 'number' ? toNumber(value) : null;
  if (number === null) {
    td.textContent = value;
    if (value === '不適用' || value === '-' || value === 'N') td.classList.add('muted');
    if (value === 'Y') td.classList.add('flag');
    return td;
  }
  // Display only: thousands separators and no stray spaces, digits untouched.
  td.textContent = value.replace(/[,\s]/g, '').replace(/\B(?<!\.\d*)(?=(\d{3})+(?!\d))/g, ',');
  if (number >= MEDIUM_HEADCOUNT && /員工人數/.test(column.name)) {
    td.classList.add(number >= LARGE_HEADCOUNT ? 'high' : 'medium');
  }
  if (/調整變動情形/.test(column.name) && number) td.classList.add(number > 0 ? 'up' : 'down');
  return td;
}

function appendRows() {
  const columns = shownColumns();
  const next = visibleRows.slice(rendered, rendered + CHUNK);
  $('grid').tBodies[0].append(...next.map((row, i) => el('tr', {},
    el('td', { className: 'lead rank', textContent: rendered + i + 1 }),
    ...columns.map(c => bodyCell(row[c.index], c)))));
  rendered += next.length;
}

function render() {
  const query = $('search').value.trim().toLowerCase();
  const market = $('market').value, industry = $('industry').value;
  const minimum = Number($('headcount').value) || 0;
  const people = table.columns.findIndex(c => /員工人數/.test(c.name));

  visibleRows = table.rows.filter(r =>
    (!market || r[0] === market) &&
    (!industry || r[1] === industry) &&
    (!query || r[2].toLowerCase().includes(query) || r[3].toLowerCase().includes(query)) &&
    (!minimum || people < 0 || (toNumber(r[people]) ?? 0) >= minimum));
  const kind = table.columns[sort.index]?.kind;
  // Without a sort column, rows keep the order of the official files.
  if (kind) visibleRows.sort((a, b) => compareCells(a[sort.index], b[sort.index], kind, sort.direction));

  renderHead(shownColumns());
  $('grid').tBodies[0].replaceChildren();
  rendered = 0;
  appendRows();

  const total = table.rows.length.toLocaleString(), shown = visibleRows.length.toLocaleString();
  setStatus(
    visibleRows.length ? `顯示 ${shown} / ${total} 家公司` : `沒有符合條件的公司（共 ${total} 家）`,
    ...table.notes);
}

// Each click on a header: descending, ascending, then unsorted.
function sortBy(column) {
  if (sort.index !== column.index) sort = { index: column.index, direction: -1 };
  else if (sort.direction < 0) sort = { index: column.index, direction: 1 };
  else sort = { index: -1, direction: -1 };
  render();
  $('scroller').scrollTop = 0;
}

// ---------- Startup ----------

function showPage() {
  const page = location.hash === '#notes' ? 'notes' : 'data';
  for (const id of ['notes', 'data']) $(id).hidden = id !== page;
  document.querySelectorAll('nav a').forEach(a => {
    a.ariaCurrent = a.hash === `#${page}` ? 'page' : null;
  });
  scrollTo(0, 0);
}

window.addEventListener('hashchange', showPage);
showPage();

$('doc').onchange = () => { updateYears(); loadTable(); };
$('year').onchange = loadTable;
for (const id of ['search', 'market', 'industry', 'headcount']) {
  $(id).oninput = () => { render(); $('scroller').scrollTop = 0; };
}
$('scroller').onscroll = ({ target: t }) => {
  if (rendered < visibleRows.length && t.scrollTop + t.clientHeight > t.scrollHeight - 1200) appendRows();
};

try {
  const res = await fetch('data/manifest.json', { cache: 'no-cache' });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  manifest = await res.json();
  if (manifest.files.length) {
    const docs = [...new Set(manifest.files.map(f => f.doc))];
    fillSelect($('doc'), docs);
    $('doc').value = docs.find(d => d.includes('非擔任主管')) ?? docs[0];
    updateYears();
    await loadTable();
  } else {
    setStatus('data 資料夾裡沒有可讀取的 CSV 檔案。');
  }
} catch (error) {
  $('status').textContent = `無法讀取檔案清單 data/manifest.json：${error.message}`;
}

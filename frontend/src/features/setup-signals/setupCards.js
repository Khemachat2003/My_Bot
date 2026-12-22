// Setup compact cards — 11-Checklist แบบ summary-first + กางรายละเอียด
// ใช้กับ mini-panel หน้า overview และ all-panels ใน Signals (render เดิม)

const TIER_ACTION = {
  FIRE: 'พร้อมเข้า',
  WATCH: 'รอจังหวะ',
  NONE: 'รอ Setup',
};

const SETUP_STEPS = [
  ['c1_fractal_sr', '1. Fractal S/R'],
  ['c2_bb_break', '2. BB Break'],
  ['c3_rsi_ob_os', '3. RSI OVB/OVS'],
  ['c4_rsi_div', '4. RSI Divergence'],
  ['c5_adx', '5. ADX > 20'],
  ['c6_pa', '6. PA Confirmation'],
  ['c7_fractal_trend', '7. Fractal Trend'],
  ['c8_grip', '8. Grip'],
  ['c9_bb_width', '9. BB Width'],
  ['c10_mtf', '10. MTF Trend'],
  ['c11_ema_slope', '11. EMA Slope'],
];

const _esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function _getExpandedSetup() {
  const keys = new Set();
  document.querySelectorAll('.setup-row.expanded').forEach((row) => { if (row.dataset.sym) keys.add(row.dataset.sym); });
  return keys;
}

function _restoreExpandedSetup(root, keys) {
  root.querySelectorAll('.setup-row').forEach((row) => { row.classList.toggle('expanded', keys.has(row.dataset.sym)); });
}

function _log(s) {
  const raw = s.conditions_log || s.details || {};
  return typeof raw === 'string' ? (JSON.parse(raw || '{}')) : raw;
}

function _v2Chip(log) {
  const v2g = log._v2_gate;
  if (!v2g || v2g.pass == null) return '';
  const v2pass = !!v2g.pass;
  const trend = String(log._h1_trend || '').toUpperCase();
  const trendIco = trend === 'UP' ? ' ▲' : trend === 'DOWN' ? ' ▼' : '';
  return `<span class="v2-chip ${v2pass ? 'pass' : 'fail'}" title="Shadow V2: ${v2pass ? 'PASS' : 'FAIL'} · H1 trend ${trend || '–'}${v2g.shadow ? ' — shadow (ยังไม่บล็อกสัญญาณ)' : ''}">V2 ${v2pass ? '✓' : '✕'}${trendIco}</span>`;
}

function _conditionRows(log) {
  const base = SETUP_STEPS.map(([key, label]) => {
    const detail = log[key] || {};
    const frac = Number(detail.frac ?? detail.pass ?? 0);
    const state = frac >= 0.999 ? 'pass' : frac > 0 ? 'part' : 'fail';
    const mark = state === 'pass' ? '✓' : state === 'part' ? '◐' : '✕';
    const note = detail.note ? `<span class="note">${_esc(detail.note)}</span>` : '';
    return `<div class="check-row">
      <span class="check-ico ${state}">${mark}</span>
      <span class="name">${label}</span>
      <span class="fp-num fp-muted">${frac ? `${Math.round(frac * 100)}%` : '0%'}</span>
      ${note}
    </div>`;
  }).join('');
  const z = log.c12_sr_zone;
  if (!z) return base;
  const ok = !!z.pass;
  const zNote = z.note ? `<span class="note">${_esc(z.note)}</span>` : '';
  return base + `<div class="check-row">
      <span class="check-ico ${ok ? 'pass' : 'fail'}">${ok ? '✓' : '✕'}</span>
      <span class="name">12. S/R Zone (PA log)</span>
      <span class="fp-num fp-muted">${ok ? '100%' : '0%'}</span>
      ${zNote}
    </div>`;
}

function renderSetupCompact(s) {
  const log = _log(s);
  const dir = s.direction || 'WAIT';
  const dirCls = dir === 'CALL' || dir === 'BUY' ? 'bull' : dir === 'PUT' || dir === 'SELL' ? 'bear' : 'warn';
  const arrow = dirCls === 'bull' ? '▲' : dirCls === 'bear' ? '▼' : '○';
  const passed = Number(s.conditions_passed ?? s.score ?? 0);
  const total = Number(s.conditions_total ?? s.total ?? SETUP_STEPS.length);
  const scorePct = total > 0 ? Math.max(0, Math.min(100, (passed / total) * 100)) : 0;
  const tier = s.tier || 'NONE';
  const symbol = String(s.symbol || '').replace(/^frx/, '');
  const bias = s.bias ? String(s.bias).replace(/_/g, ' ') : '';
  const entryPattern = s.entry_pattern || log._entry_pattern || '';
  const tf = s.timeframe || 'M5';
  const v2 = _v2Chip(log);
  return `<div class="setup-row checklist" data-sym="${_esc(symbol)}|${_esc(tf)}" data-toggle-self="expanded">
    <button class="checklist-head" type="button" aria-label="ดู checklist ${symbol} ${tf}">
      <span class="sym">${_esc(symbol)}</span>
      <span class="fp-badge ${dirCls}">${arrow} ${_esc(dir)}</span>
      <span class="progress" aria-hidden="true"><i style="width:${scorePct}%"></i></span>
      <span class="count">${passed}/${total}</span>
      <i class="ti ti-chevron-down" aria-hidden="true"></i>
    </button>
    <div class="checklist-body">
      <div class="setup-pro-meta">
        <span class="fp-badge ${tier === 'FIRE' ? 'bull' : tier === 'WATCH' ? 'warn' : 'muted'}">${TIER_ACTION[tier] || TIER_ACTION.NONE}</span>
        <span>${_esc(tf)}</span>
        ${bias ? `<span>${_esc(bias)}</span>` : ''}
        ${entryPattern ? `<span class="fp-muted" title="Entry pattern">${_esc(String(entryPattern).replace(/_/g, ' '))}</span>` : ''}
        ${v2}
      </div>
      ${_conditionRows(log)}
    </div>
  </div>`;
}

export { TIER_ACTION, _getExpandedSetup, _restoreExpandedSetup, renderSetupCompact };

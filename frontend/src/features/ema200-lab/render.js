// render.js — pure helpers for EMA200 Lab UI (testable in node/vitest)
const EVENT_TH = {
  retest_hold_long: 'Retest Hold Long',
  retest_hold_short: 'Retest Hold Short',
  break_down: 'Break Down',
  break_up: 'Break Up',
};

const EVENT_DESC = {
  retest_hold_long: 'แตะ EMA200 แล้วปิดเหนือ (CALL)',
  retest_hold_short: 'แตะ EMA200 แล้วปิดใต้ (PUT)',
  break_down: 'ปิดทะลุลงหลังเทรนขึ้น (PUT)',
  break_up: 'ปิดทะลุขึ้นหลังเทรนลง (CALL)',
};

const LABEL_TH = {
  success: 'สำเร็จ',
  fail: 'ไม่สำเร็จ',
  timeout: 'หมดเวลา',
  true_break: 'ทะลุจริง',
  false_break: 'ทะลุหลอก',
  inconclusive: 'ไม่ชัดเจน',
  pending: 'รอผล',
};

const FEATURE_TH = {
  adx: 'ADX (14)',
  rsi: 'RSI (14)',
  atr: 'ATR (14)',
  pdi: '+DI',
  mdi: '-DI',
  bb_width: 'BB Width',
  dist_close_ema200_atr: 'ระยะ close–EMA200 (ATR)',
  ema200_slope_20_atr: 'EMA200 slope 20 แท่ง (ATR)',
  touch_depth_atr: 'ความลึกที่แตะ EMA200 (ATR)',
  body_ratio: 'Body ratio',
  upper_wick_ratio: 'Upper wick ratio',
  lower_wick_ratio: 'Lower wick ratio',
  range_atr: 'Range / ATR',
  bars_in_state_before: 'Bars in state ก่อนเหตุการณ์',
  checklist_passed: 'ผ่านเช็กลิสต์',
  c1_fractal_sr: '1. Fractal S/R',
  c2_bb_break: '2. BB Break',
  c3_rsi_ob_os: '3. RSI OVB/OVS',
  c4_rsi_div: '4. RSI Divergence',
  c5_adx: '5. ADX ≥ 20',
  c6_pa: '6. PA Confirmation',
  c7_fractal_trend: '7. Fractal Trend',
  c8_grip: '8. Grip',
  c9_bb_width: '9. BB Width',
  c10_mtf: '10. MTF Trend',
  c11_ema_slope: '11. EMA Slope',
};

const _esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const _fmt = (v, d = 2) => (v == null || !Number.isFinite(Number(v)) ? '–' : Number(v).toFixed(d));

function eventLabel(type) {
  return EVENT_TH[type] || type || '–';
}

function labelThai(label) {
  return LABEL_TH[label] || label || 'รอผล';
}

function wilsonPct(wins, n, z = 1.96) {
  if (!n) return [0, 0];
  const p = wins / n;
  const denom = 1 + (z * z) / n;
  const center = p + (z * z) / (2 * n);
  const margin = z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n));
  return [((center - margin) / denom) * 100, ((center + margin) / denom) * 100];
}

// aggregate summary rows (per type/tf/session) into cards per event_type for selected period,
// while keeping train/test sub-lines (no look-ahead; still reports both periods separately).
function summarizeCards(rows, period = 'all') {
  const byType = {};
  for (const r of rows || []) {
    if (!byType[r.event_type]) byType[r.event_type] = { event_type: r.event_type, periods: {} };
    const key = r.period || 'all';
    if (!byType[r.event_type].periods[key]) {
      byType[r.event_type].periods[key] = {
        n: 0,
        n_success: 0,
        baseWins: 0,
        baseN: 0,
        labels: {},
        mfeSum: 0,
        mfeN: 0,
        sessions: new Set(),
        horizonMin: null,
      };
    }
    const acc = byType[r.event_type].periods[key];
    acc.n += Number(r.n) || 0;
    if (r.horizon_min != null) acc.horizonMin = Number(r.horizon_min);
    acc.n_success += Number(r.n_success) || 0;
    if (r.baseline_rate != null && r.baseline_n) {
      acc.baseWins += (Number(r.baseline_rate) / 100) * Number(r.baseline_n);
      acc.baseN += Number(r.baseline_n);
    }
    for (const [lab, cnt] of Object.entries(r.labels || {})) {
      acc.labels[lab] = (acc.labels[lab] || 0) + Number(cnt);
    }
    if (r.mean_mfe_atr != null && r.n) {
      acc.mfeSum += Number(r.mean_mfe_atr) * Number(r.n);
      acc.mfeN += Number(r.n);
    }
    if (r.session) acc.sessions.add(r.session);
  }
  const out = [];
  for (const type of Object.keys(byType)) {
    const p = byType[type].periods;
    const cur = p[period] || p.all;
    if (!cur || !cur.n) continue;
    const rate = (cur.n_success / cur.n) * 100;
    const [ciLow, ciHigh] = wilsonPct(cur.n_success, cur.n);
    const tr = p.train;
    const te = p.test;
    out.push({
      event_type: type,
      n: cur.n,
      n_success: cur.n_success,
      success_rate: Math.round(rate * 100) / 100,
      ci_low: Math.round(ciLow * 100) / 100,
      ci_high: Math.round(ciHigh * 100) / 100,
      little_data: cur.n < 30,
      labels: cur.labels,
      mean_mfe_atr: cur.mfeN ? cur.mfeSum / cur.mfeN : null,
      baseline_rate: cur.baseN ? Math.round((cur.baseWins / cur.baseN) * 10000) / 100 : null,
      baseline_n: cur.baseN,
      edge_vs_baseline: cur.baseN ? Math.round((rate - (cur.baseWins / cur.baseN) * 100) * 100) / 100 : null,
      horizon_min: cur.horizonMin,
      train: tr ? { n: tr.n, success_rate: Math.round((tr.n_success / tr.n) * 10000) / 100 } : null,
      test: te ? { n: te.n, success_rate: Math.round((te.n_success / te.n) * 10000) / 100 } : null,
    });
  }
  const order = ['retest_hold_long', 'retest_hold_short', 'break_down', 'break_up'];
  out.sort((a, b) => order.indexOf(a.event_type) - order.indexOf(b.event_type));
  return out;
}

function renderSummaryCards(rows, period = 'all') {
  const cards = summarizeCards(rows, period);
  if (!cards.length) {
    return '<div class="fp-state"><i class="ti ti-chart-bar"></i><strong>ยังไม่มีข้อมูลที่ resolve</strong><p>รอ tracker เก็บผลลัพธ์ครบกรอบเวลา หรือเปลี่ยนตัวกรอง</p></div>';
  }
  return cards
    .map((c) => {
      const rateLabel = c.event_type.startsWith('break') ? 'True Break' : 'Success';
      const tr = c.train ? `Train n=${c.train.n} · ${c.train.success_rate}%` : 'Train –';
      const te = c.test ? `Test n=${c.test.n} · ${c.test.success_rate}%` : 'Test –';
      const base =
        c.baseline_rate != null
          ? `Base ${c.baseline_rate}% (n=${c.baseline_n}) · Δ ${c.edge_vs_baseline > 0 ? '+' : ''}${c.edge_vs_baseline}`
          : 'Base –';
      const ciWidth = Math.max(0, Math.min(100, c.ci_high - c.ci_low));
      const left = Math.max(0, Math.min(100, c.ci_low));
      return `<div class="lab-sum-card" data-type="${_esc(c.event_type)}">
        <div class="lab-sum-top">
          <div>
            <b class="lab-sum-name">${_esc(eventLabel(c.event_type))}</b>
            <small>${_esc(EVENT_DESC[c.event_type] || '')}</small>
          </div>
          ${c.little_data ? '<span class="fp-badge warn">ข้อมูลน้อย</span>' : ''}
        </div>
        <div class="lab-sum-main">
          <div class="lab-sum-rate fp-num">${c.success_rate.toFixed(2)}<small>%</small></div>
          <div class="lab-sum-n"><span>${rateLabel}</span><b>n=${c.n}</b></div>
        </div>
        <div class="lab-ci-track" title="95% Wilson CI ${c.ci_low}–${c.ci_high}%">
          <i class="lab-ci-pt" style="left:${c.success_rate}%"></i>
          <i class="lab-ci-span" style="left:${left}%;width:${ciWidth}%"></i>
        </div>
        <div class="lab-sum-ci fp-num">CI ${c.ci_low}–${c.ci_high}% · MFE เฉลี่ย ${_fmt(c.mean_mfe_atr)} ATR${c.horizon_min != null ? ` · หลัก ${c.horizon_min} นาที` : ''}</div>
        <div class="lab-sum-foot fp-num"><span>${tr}</span><span>${te}</span></div>
        <div class="lab-sum-foot fp-num"><span>${base}</span></div>
      </div>`;
    })
    .join('');
}

function _rangePct(lo, hi, min, max) {
  const span = max - min || 1;
  const l = Math.max(0, Math.min(100, ((lo - min) / span) * 100));
  const r = Math.max(0, Math.min(100, ((hi - min) / span) * 100));
  return { left: l, width: Math.max(1.5, r - l) };
}

function renderProfiles(prof) {
  if (!prof || !prof.rows || !prof.rows.length) {
    return '<div class="fp-state"><i class="ti ti-adjustments-horizontal"></i><strong>ยังไม่มีโปรไฟล์</strong><p>ต้องมีทั้งกลุ่มสำเร็จและไม่สำเร็จที่ resolve แล้ว</p></div>';
  }
  const list = prof.rows.slice().sort((a, b) => {
    const ac = a.kind === 'checklist' ? 1 : 0;
    const bc = b.kind === 'checklist' ? 1 : 0;
    if (ac !== bc) return ac - bc;
    return a.key.localeCompare(b.key);
  });
  return list
    .map((r) => {
      const sv = r.success || {};
      const nv = r.non_success || {};
      const mins = [sv.p10, nv.p10].filter((v) => v != null).map(Number);
      const maxs = [sv.p90, nv.p90].filter((v) => v != null).map(Number);
      const min = mins.length ? Math.min(...mins) : 0;
      const max = maxs.length ? Math.max(...maxs) : 1;
      const sBar = _rangePct(sv.p10 ?? min, sv.p90 ?? max, min, max);
      const nBar = _rangePct(nv.p10 ?? min, nv.p90 ?? max, min, max);
      const isChecklist = r.kind === 'checklist';
      const delta = r.deltas || {};
      const deltaVal = isChecklist && delta.pass_rate != null ? delta.pass_rate : delta.median;
      const deltaTxt = deltaVal == null ? '–' : `${deltaVal > 0 ? '+' : ''}${Number(deltaVal).toFixed(2)}`;
      const sTxt = isChecklist
        ? `ผ่าน ${_fmt(sv.pass_rate, 0)}%`
        : `${_fmt(sv.p10)} – ${_fmt(sv.p90)} (med ${_fmt(sv.median)})`;
      const nTxt = isChecklist
        ? `ผ่าน ${_fmt(nv.pass_rate, 0)}%`
        : `${_fmt(nv.p10)} – ${_fmt(nv.p90)} (med ${_fmt(nv.median)})`;
      return `<div class="lab-prof-row">
        <div class="lab-prof-head">
          <b>${_esc(FEATURE_TH[r.key] || r.key)}</b>
          <span class="lab-prof-delta fp-num">Δ ${deltaTxt}</span>
        </div>
        <div class="lab-range-pair">
          <div class="lab-range-line" title="สำเร็จ p10–p90"><i class="bull" style="left:${sBar.left}%;width:${sBar.width}%"></i></div>
          <div class="lab-range-line" title="ไม่สำเร็จ p10–p90"><i class="bear" style="left:${nBar.left}%;width:${nBar.width}%"></i></div>
        </div>
        <div class="lab-prof-vals fp-num">
          <span><em class="lab-dot bull"></em>สำเร็จ ${_esc(sTxt)}</span>
          <span><em class="lab-dot bear"></em>ไม่สำเร็จ ${_esc(nTxt)}</span>
        </div>
      </div>`;
    })
    .join('');
}

function renderEventRow(ev) {
  const fit = ev.profile_fit || {};
  const fitTxt = fit.sufficient ? fit.label : 'ข้อมูลน้อย';
  const type = eventLabel(ev.event_type);
  const sym = String(ev.symbol || '').replace(/^frx/, '');
  return `<button type="button" class="lab-ev-row" data-id="${ev.id}">
    <span class="lab-ev-time fp-num">${_esc(String(ev.bar_time_utc || '').replace('T', ' ').slice(0, 16))} <small>${_esc(sym)}</small></span>
    <span class="lab-ev-tf"><b class="mdl-key">${_esc(ev.tf)}</b></span>
    <span class="lab-ev-type"><b>${_esc(type)}</b><small>${_esc(ev.direction || '')} · ${_esc(ev.session || '')}</small></span>
    <span class="lab-ev-price fp-num">${_fmt(ev.reference_price, 5)}</span>
    <span class="lab-ev-result"><span class="fp-badge ${ev.label === 'success' || ev.label === 'true_break' ? 'bull' : ev.label === 'fail' || ev.label === 'false_break' ? 'bear' : 'muted'}">${_esc(labelThai(ev.label || ev.status))}</span></span>
    <span class="lab-ev-fit">${_esc(fitTxt)}</span>
  </button>`;
}

function renderEventDetail(detail) {
  if (!detail || !detail.event) return '';
  const ev = detail.event;
  const fit = detail.profile_fit || {};
  const feat = detail.features || [];
  const conds = feat.filter((f) => f.kind === 'checklist');
  const inds = feat.filter((f) => f.kind === 'indicator');
  const outcomes = detail.outcomes || [];
  const condHtml = conds.length
    ? conds
        .map(
          (f) =>
            `<div class="lab-det-cond"><span class="check-ico ${f.passed ? 'pass' : 'fail'}">${f.passed ? '✓' : '✕'}</span><b>${_esc(FEATURE_TH[f.key] || f.key)}</b><span class="note">${_esc(f.note || '')}</span></div>`,
        )
        .join('')
    : '<div class="lab-note">ไม่มีข้อมูลเช็กลิสต์</div>';
  const indHtml = inds.length
    ? inds
        .map(
          (f) =>
            `<span class="lab-ind-chip"><em>${_esc(FEATURE_TH[f.key] || f.key)}</em><b class="fp-num">${_fmt(f.value, 4)}</b></span>`,
        )
        .join('')
    : '<span class="lab-note">ไม่มีข้อมูลตัวชี้วัด</span>';
  const outHtml = outcomes.length
    ? outcomes
        .map(
          (o) => `<div class="lab-out-cell">
            <b>H${o.horizon}${o.horizon_min != null ? ` · ${o.horizon_min} นาที` : ''}</b>
            <span>MFE <em class="fp-num">${_fmt(o.mfe_atr)}</em> ATR</span>
            <span>MAE <em class="fp-num">${_fmt(o.mae_atr)}</em> ATR</span>
            <span>CloseRet <em class="fp-num">${_fmt(o.close_ret_atr)}</em></span>
            ${o.direction_win != null ? `<span>Option <em>${Number(o.direction_win) === 1 ? 'ถูกทาง' : 'ผิดทาง'}</em></span>` : ''}
            ${o.close_price != null ? `<span>Close <em class="fp-num">${_fmt(o.close_price, 5)}</em></span>` : ''}
            <span>Reclaimed <em class="fp-num">${o.reclaimed ? 'ใช่' : 'ไม่'}</em></span>
            <span>First touch <em>${_esc(o.first_touch || '–')}</em></span>
          </div>`,
        )
        .join('')
    : '<div class="lab-note">ยังไม่มีผลลัพธ์ (pending)</div>';
  return `<div class="lab-det-head">
      <div><b>#${ev.id} · ${_esc(eventLabel(ev.event_type))} · ${_esc(String(ev.symbol || '').replace(/^frx/, ''))} ${_esc(ev.tf)}</b>
      <small>${_esc(String(ev.bar_time_utc || '').replace('T', ' ').slice(0, 19))} UTC · Entry ${_fmt(ev.reference_price, 5)} · EMA200 ${_fmt(ev.ema200, 5)} · ATR ${_fmt(ev.atr, 5)}</small></div>
      <button type="button" class="fp-btn ghost lab-det-close" id="labDetailClose"><i class="ti ti-x"></i></button>
    </div>
    <div class="lab-det-meta"><span class="fp-badge ${ev.label === 'success' || ev.label === 'true_break' ? 'bull' : ev.label === 'fail' || ev.label === 'false_break' ? 'bear' : 'muted'}">${_esc(labelThai(ev.label || ev.status))}</span>
      <span class="lab-note">${_esc(fit.label || '')}</span>
      <span class="lab-note">params ${_esc(ev.params_version || '–')}</span></div>
    <div class="lab-det-block"><h4>ผลลัพธ์ตามกรอบเวลา</h4><div class="lab-out-grid">${outHtml}</div></div>
    <div class="lab-det-block"><h4>เช็กลิสต์ 11 ข้อ ณ แท่งเหตุการณ์</h4><div class="lab-det-conds">${condHtml}</div></div>
    <div class="lab-det-block"><h4>ตัวชี้วัดอื่น ๆ</h4><div class="lab-det-inds">${indHtml}</div></div>`;
}

// เวลาถือ: ต่อ event type × TF × horizon — Option (ปิดถูกทิศ) + Forex (+1R ก่อน -1R)
function renderHorizons(data, period = 'all') {
  const rows = (data && data.rows) || [];
  const sel = period === 'train' || period === 'test' ? period : 'all';
  const list = rows.filter((r) => (r.period || 'all') === sel);
  if (!list.length) {
    return '<div class="fp-state"><i class="ti ti-clock"></i><strong>ยังไม่มีผลตามเวลาถือ</strong><p>รอ tracker ประเมินผลครบ horizon</p></div>';
  }
  const order = { retest_hold_long: 0, retest_hold_short: 1, break_down: 2, break_up: 3 };
  const sorted = list.slice().sort((a, b) => {
    if (a.tf !== b.tf) return String(a.tf).localeCompare(String(b.tf));
    const d = (order[a.event_type] ?? 9) - (order[b.event_type] ?? 9);
    if (d !== 0) return d;
    return Number(a.horizon) - Number(b.horizon);
  });
  const pct = (v) => (v == null ? '–' : `${Number(v).toFixed(2)}%`);
  const edge = (v) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}`);
  const body = sorted
    .map((r) => {
      const pr = r.is_primary
        ? ' <span class="fp-badge">หลัก</span>'
        : '';
      const little = r.little_data ? ' <span class="fp-badge warn">ข้อมูลน้อย</span>' : '';
      return `<tr data-hz="${_esc(r.tf)}-${_esc(r.event_type)}-${_esc(r.horizon)}"${r.is_primary ? ' class="lab-hz-primary"' : ''}>
        <td><b class="mdl-key">${_esc(r.tf)}</b></td>
        <td>${_esc(eventLabel(r.event_type))}</td>
        <td class="fp-num">${_esc(r.horizon_min)} นาที <small>(H${_esc(r.horizon)})</small>${pr}</td>
        <td class="fp-num"><b>${pct(r.option_rate)}</b> <small>${_esc(r.option_wins ?? 0)}/${_esc(r.option_n ?? 0)}</small><br><small class="mdl-dim">Base ${pct(r.option_baseline_rate)} · Δ ${edge(r.option_edge_vs_baseline)}</small></td>
        <td class="fp-num"><b>${pct(r.forex_rate)}</b> <small>${_esc(r.forex_wins ?? 0)}/${_esc(r.n ?? 0)}</small><br><small class="mdl-dim">Base ${pct(r.forex_baseline_rate)} · Δ ${edge(r.forex_edge_vs_baseline)}</small></td>
        <td class="fp-num">${_fmt(r.mean_mfe_atr)} / ${_fmt(r.mean_mae_atr)}</td>
        <td>${little || '–'}</td>
      </tr>`;
    })
    .join('');
  return `<div class="tbl-wrap" style="overflow-x:auto;">
    <table class="tbl-cards lab-hz-table" style="font-size:11px;">
      <thead><tr><th>TF</th><th>ชนิด</th><th>เวลาถือ</th><th>Option (ปิดถูกทิศ)</th><th>Forex (+1R ก่อน -1R)</th><th>MFE / MAE (ATR)</th><th>หมายเหตุ</th></tr></thead>
      <tbody>${body}</tbody>
    </table>
  </div>`;
}

function renderRescue(data, period = 'all') {
  const rows = (data && data.rescue) || [];
  const sel = period === 'train' || period === 'test' ? period : 'all';
  const list = rows.filter((r) => (r.period || 'all') === sel);
  if (!list.length) return '';
  const lines = list
    .map((r) => {
      const short = r.shorter || [];
      const forexTxt = short.length
        ? short
            .map(
              (s) =>
                `ถือ ${s.horizon_min} น. ชนะ ${s.forex_rescued}/${s.forex_n}${s.forex_rescue_pct != null ? ` (${s.forex_rescue_pct}%)` : ''}`,
            )
            .join(' · ')
        : 'ไม่มี horizon สั้นกว่า';
      const optTxt = short.length
        ? short
            .map(
              (s) =>
                `ถือ ${s.horizon_min} น. ถูกทิศ ${s.option_rescued}/${s.option_n}${s.option_rescue_pct != null ? ` (${s.option_rescue_pct}%)` : ''}`,
            )
            .join(' · ')
        : '–';
      return `<div class="lab-rescue-row" data-rescue="${_esc(r.tf)}-${_esc(r.event_type)}">
        <div><b>${_esc(r.tf)} · ${_esc(eventLabel(r.event_type))}</b>
          <span class="fp-badge">หลัก ${_esc(r.primary_horizon_min)} นาที</span>
          <small class="mdl-dim"> Forex: WIN ${_esc(r.primary_forex_wins)} · FAIL ${_esc(r.primary_forex_fail)} · TIMEOUT ${_esc(r.primary_forex_timeout)} · Option: ถูก ${_esc(r.primary_option_wins)} · ผิด ${_esc(r.primary_option_losses)}</small>
        </div>
        <div class="lab-note">ถ้าหลัก Forex แพ้ (${_esc(r.primary_forex_fail)} ไม้) → ${_esc(forexTxt)}</div>
        <div class="lab-note">ถ้าหลัก Option ผิดทาง (${_esc(r.primary_option_losses)} ไม้) → ${_esc(optTxt)}</div>
      </div>`;
    })
    .join('');
  return `<div class="lab-rescue">${lines}</div>`;
}

export {
  EVENT_DESC,
  EVENT_TH,
  FEATURE_TH,
  LABEL_TH,
  eventLabel,
  labelThai,
  renderEventDetail,
  renderEventRow,
  renderHorizons,
  renderProfiles,
  renderRescue,
  renderSummaryCards,
  summarizeCards,
  wilsonPct,
};

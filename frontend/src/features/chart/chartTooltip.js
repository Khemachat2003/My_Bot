// chartTooltip.js — tooltip ตรึงด้านบนสำหรับ crosshair/touch + รายละเอียด marker เมื่อแตะ
import { lwChart } from './lwChartInit.js';

let _bound = false;

function _fmtTime(time) {
  if (typeof time !== 'number') return '';
  return new Date(time * 1000).toLocaleString('th-TH', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function _tooltip() { return document.getElementById('chartTooltip'); }

function _hide() { _tooltip()?.classList.remove('show'); }

function _show(html) {
  const el = _tooltip();
  if (!el) return;
  el.innerHTML = html;
  el.classList.add('show');
}

function _showCrosshair(param) {
  if (!param?.time || !param.seriesData?.size) { _hide(); return; }
  const bar = [...param.seriesData.values()].find((v) => v && typeof v.close === 'number');
  if (!bar) { _hide(); return; }
  const chg = typeof bar.open === 'number' ? ((bar.close - bar.open) / bar.open) * 100 : 0;
  const cls = chg >= 0 ? 'var(--bull)' : 'var(--bear)';
  _show(`<span>${_fmtTime(param.time)}</span> · O <b>${bar.open?.toFixed(2) ?? '–'}</b> H <b>${bar.high?.toFixed(2) ?? '–'}</b> L <b>${bar.low?.toFixed(2) ?? '–'}</b> C <b style="color:${cls}">${bar.close.toFixed(2)}</b> <b style="color:${cls}">${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%</b>`);
}

function _markerHtml(marker) {
  const m = marker.raw || {};
  if (m.type === 'PA') {
    const z = (m.sr_zone_low != null && m.sr_zone_high != null)
      ? ` · โซน ${Number(m.sr_zone_low).toFixed(2)}–${Number(m.sr_zone_high).toFixed(2)}`
      : '';
    const pz = (m.pa_zone_low != null && m.pa_zone_high != null)
      ? ` · โซน PA ${Number(m.pa_zone_low).toFixed(2)}–${Number(m.pa_zone_high).toFixed(2)}`
      : '';
    const kind = String(m.pa_kind || '').toUpperCase();
    const kindTxt = kind === 'A' ? 'A (Near ≤15 แท่ง)' : kind === 'B' ? 'B (ย้อนหลัง ≥16 แท่ง)' : '';
    const proof = kind === 'B' && m.pa_proof_close != null
      ? ` · พิสูจน์ 30m: ปิด ${Number(m.pa_proof_close).toFixed(5)} ${m.direction === 'PUT' ? '<' : '>'} open ${Number(m.pa_proof_ref_open).toFixed(5)}`
      : '';
    return `<b style="color:#F59E0B">PA${kindTxt ? ' ประเภท ' + kindTxt : ''} ${m.pa_type || ''}</b> · ${m.symbol ? String(m.symbol).replace(/^frx/, '') : ''}${m.timeframe ? ' · ' + m.timeframe : ''} · แท่ง <b>${_fmtTime(marker.time)}</b>${z}${pz}${proof}`;
  }
  const dirCls = m.direction === 'CALL' ? 'var(--bull)' : 'var(--bear)';
  const source = m.type === 'ML' ? 'ML' : 'Rule-Based';
  const symbol = m.symbol ? ` · ${String(m.symbol).replace(/^frx/, '')}` : '';
  const tf = m.timeframe ? ` · ${m.timeframe}` : '';
  const touch = m.type !== 'ML' && m.touch_case ? ` · ${m.touch_case}` : '';
  const score = m.type !== 'ML' && m.score != null ? ` · <b>${m.score}/${m.total ?? 11}</b>` : '';
  const pattern = m.entry_pattern ? ` · <b>${String(m.entry_pattern).replace(/_/g, ' ')}</b>` : '';
  const pa = m.type !== 'ML'
    ? (Array.isArray(m.pa_items) && m.pa_items.length
        ? ` · PA ${m.pa_items.map(p => `${p.pa_kind || ''} ${p.pa_type || ''}`.trim()).filter(Boolean).join(' + ')}`
        : (m.pa_passed && m.pa_type ? ` · PA <b>${m.pa_type}</b>` : ''))
    : '';
  const extra = m.type === 'ML' && m.confidence != null ? ` · Conf <b>${(m.confidence * 100).toFixed(1)}%</b>` : '';
  return `<b style="color:${dirCls}">${m.direction || '–'}</b> · ${source}${symbol}${tf}${touch}${pattern}${pa}${score} · Entry <b>${Number(m.price || 0).toFixed(2)}</b> · แท่ง <b>${_fmtTime(marker.time)}</b>${extra}`;
}

function _showNearestMarker(param) {
  if (!param?.point || param.logical == null) return;
  const placed = Array.isArray(window._signalMarkersPlaced) ? window._signalMarkersPlaced : [];
  if (!placed.length) return;
  const range = lwChart?.timeScale().getVisibleLogicalRange();
  const span = range ? Math.max(1, range.to - range.from) : 80;
  const tolerance = Math.max(2, span * 0.025);
  let best = null;
  for (const marker of placed) {
    const dist = Math.abs(marker.logical - param.logical);
    if (dist <= tolerance && (!best || dist < best.dist)) best = { marker, dist };
  }
  if (best) _show(_markerHtml(best.marker));
}

function initChartTooltip() {
  if (_bound || !lwChart) return;
  _bound = true;
  lwChart.subscribeCrosshairMove(_showCrosshair);
  lwChart.subscribeClick(_showNearestMarker);
}

export { initChartTooltip };

// refreshLab.js — EMA200 Lab (Phase 3): status, summary, profiles, recent events, CSV
import { fetchJSON } from '../../shared/api/client.js';
import {
  eventLabel,
  labelThai,
  renderEventDetail,
  renderEventRow,
  renderHorizons,
  renderProfiles,
  renderRescue,
  renderSummaryCards,
} from './render.js';

let _bound = false;
let _activeDetailId = null;
const _esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function _val(id, fallback = '') {
  const el = document.getElementById(id);
  return el && el.value != null && el.value !== '' ? el.value : fallback;
}

function _filters() {
  return {
    tf: _val('labTf', 'M5'),
    type: _val('labType', 'retest_hold_long'),
    session: _val('labSession', 'all'),
    symbol: _val('labSymbol', 'all'),
    period: _val('labPeriod', 'all'),
    start: _val('labStart', ''),
    end: _val('labEnd', ''),
  };
}

function _query(obj, includePeriod = false) {
  const usp = new URLSearchParams();
  for (const [k, v] of Object.entries(obj)) {
    if (v == null || v === '' || v === 'all') continue;
    if (!includePeriod && k === 'period') continue;
    usp.set(k === 'type' ? 'event_type' : k, v);
  }
  return usp.toString();
}

function _updateExportLink() {
  const f = _filters();
  const a = document.getElementById('labExport');
  if (!a) return;
  const qs = _query(f);
  const params = new URLSearchParams(qs);
  params.set('include_duplicates', 'true');
  a.href = '/api/ema200-lab/export.csv' + (params.toString() ? '?' + params.toString() : '');
}

function _statusHtml(st) {
  const sym = String(st.symbol || '').replace(/^frx/, '');
  const tf = st.tf || 'M5';
  const dirEl = document.getElementById('labStatusDir');
  const priceEl = document.getElementById('labStatusPrice');
  const distEl = document.getElementById('labStatusDist');
  const pendEl = document.getElementById('labStatusPending');
  const pendSub = document.getElementById('labStatusPendingSub');
  if (dirEl) {
    if (st.above_ema200 == null) {
      dirEl.textContent = '–';
      dirEl.className = 'lab-stat-val';
    } else {
      const up = !!st.above_ema200;
      dirEl.textContent = up ? '▲ เหนือ EMA200' : '▼ ใต้ EMA200';
      dirEl.className = 'lab-stat-val ' + (up ? 'up' : 'down');
    }
  }
  if (priceEl) priceEl.textContent = st.price != null ? `${sym} ${tf} · ราคา ${Number(st.price).toFixed(5)} · EMA200 ${Number(st.ema200).toFixed(5)}` : `${sym} ${tf}`;
  if (distEl) {
    if (st.distance_atr == null) distEl.textContent = '–';
    else distEl.textContent = `${st.distance_atr > 0 ? '+' : ''}${Number(st.distance_atr).toFixed(2)} ATR`;
  }
  if (pendEl) pendEl.textContent = String(st.pending_events ?? 0);
  if (pendSub) {
    const lp = st.latest_pending;
    pendSub.textContent = lp
      ? `${eventLabel(lp.event_type)} · เหลือ ${lp.remaining_bars}/${lp.needed_bars} แท่ง`
      : 'ไม่มีรายการรอผล';
  }
}

async function _loadDetail(id) {
  const box = document.getElementById('labDetail');
  if (!box) return;
  _activeDetailId = id;
  document.querySelectorAll('#labEvents .lab-ev-row').forEach((r) => r.classList.toggle('selected', String(r.dataset.id) === String(id)));
  box.hidden = false;
  box.innerHTML = '<div class="lab-note">กำลังโหลดรายละเอียด…</div>';
  try {
    const detail = await fetchJSON('/api/ema200-lab/events/' + encodeURIComponent(id));
    box.innerHTML = renderEventDetail(detail);
    const close = document.getElementById('labDetailClose');
    if (close) {
      close.addEventListener('click', () => {
        _activeDetailId = null;
        box.hidden = true;
        box.innerHTML = '';
        document.querySelectorAll('#labEvents .lab-ev-row.selected').forEach((r) => r.classList.remove('selected'));
      });
    }
  } catch (e) {
    box.innerHTML = '<div class="fp-state"><i class="ti ti-alert-triangle"></i><strong>โหลดรายละเอียดไม่สำเร็จ</strong><p>ลองใหม่อีกครั้ง</p></div>';
  }
}

function _bind() {
  if (_bound || typeof document === 'undefined') return;
  _bound = true;
  const filterIds = ['labTf', 'labType', 'labSession', 'labSymbol', 'labPeriod', 'labStart', 'labEnd'];
  filterIds.forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('change', () => {
        _updateExportLink();
        refreshEma200Lab();
      });
    }
  });
  const list = document.getElementById('labEvents');
  if (list) {
    list.addEventListener('click', (e) => {
      const row = e.target.closest ? e.target.closest('.lab-ev-row') : null;
      if (!row) return;
      _loadDetail(row.dataset.id);
    });
  }
  _updateExportLink();
}

async function refreshEma200Lab() {
  const pane = document.getElementById('pane-lab');
  if (!pane) return;
  _bind();
  const f = _filters();
  const tfForStatus = f.tf === 'all' ? 'M5' : f.tf;
  const symbolForStatus = f.symbol === 'all' ? 'frxXAUUSD' : f.symbol;
  const baseQs = _query(f);
  const profileQs = _query(f, true);
  const statusQs = new URLSearchParams({ symbol: symbolForStatus, tf: tfForStatus }).toString();

  const tasks = await Promise.allSettled([
    fetchJSON('/api/ema200-lab/status?' + statusQs, 30000),
    fetchJSON('/api/ema200-lab/summary' + (baseQs ? '?' + baseQs : ''), 30000),
    fetchJSON('/api/ema200-lab/horizons' + (profileQs ? '?' + profileQs : ''), 30000),
    fetchJSON('/api/ema200-lab/profiles' + (profileQs ? '?' + profileQs : ''), 30000),
    fetchJSON('/api/ema200-lab/events?limit=20' + (baseQs ? '&' + baseQs : ''), 30000),
  ]);
  const [stRes, sumRes, hzRes, profRes, evRes] = tasks;

  if (stRes.status === 'fulfilled') _statusHtml(stRes.value);

  const summaryEl = document.getElementById('labSummary');
  if (summaryEl) {
    if (sumRes.status === 'fulfilled') {
      const data = sumRes.value;
      summaryEl.innerHTML = renderSummaryCards(data.rows || [], f.period);
      const note = document.getElementById('labSplitNote');
      if (note) {
        const pr = data.primary_horizon_by_tf || {};
        const prTxt = Object.keys(pr).length
          ? Object.entries(pr)
              .map(([k, v]) => `${k} ${v} แท่ง`)
              .join(' · ')
          : `horizon ${data.label_horizon_bars || 20} แท่ง`;
        note.textContent = data.split_time_utc
          ? `แบ่งเวลา Train 70% / Test 30% ณ ${String(data.split_time_utc).replace('T', ' ').slice(0, 16)} UTC · ผล MFE/MAE วัดที่ primary horizon (${prTxt})`
          : 'ยังไม่มีข้อมูลพอแบ่งช่วงเวลา';
      }
    } else {
      summaryEl.innerHTML = '<div class="fp-state"><i class="ti ti-alert-triangle"></i><strong>โหลดสรุปไม่สำเร็จ</strong><p>ระบบจะลองใหม่ในรอบ refresh ถัดไป</p></div>';
    }
  }

  const hzEl = document.getElementById('labHorizons');
  const rescueEl = document.getElementById('labRescue');
  if (hzEl || rescueEl) {
    if (hzRes.status === 'fulfilled') {
      const hz = hzRes.value;
      if (hzEl) hzEl.innerHTML = renderHorizons(hz, f.period);
      if (rescueEl) rescueEl.innerHTML = renderRescue(hz, f.period);
      const hzNote = document.getElementById('labHorizonNote');
      if (hzNote) {
        const cfgPr = hz.primary_horizon_by_tf || {};
        hzNote.textContent = Object.keys(cfgPr).length
          ? Object.entries(cfgPr)
              .map(([k, v]) => `${k}=${v} แท่ง`)
              .join(' · ') + ` · ${f.tf === 'all' ? 'ทุก TF' : f.tf}`
          : `${f.tf === 'all' ? 'ทุก TF' : f.tf}`;
      }
    } else {
      if (hzEl) hzEl.innerHTML = '<div class="fp-state"><i class="ti ti-alert-triangle"></i><strong>โหลดผลตามเวลาถือไม่สำเร็จ</strong><p>ระบบจะลองใหม่ในรอบ refresh ถัดไป</p></div>';
      if (rescueEl) rescueEl.innerHTML = '';
    }
  }

  const profEl = document.getElementById('labProfiles');
  if (profEl) {
    if (profRes.status === 'fulfilled') {
      const p = profRes.value;
      profEl.innerHTML = renderProfiles(p);
      const groupEl = document.getElementById('labProfileGroup');
      if (groupEl) groupEl.textContent = `${eventLabel(f.type)} · ${f.tf === 'all' ? 'M1+M5' : f.tf} · ${f.session === 'all' ? 'ทุก session' : f.session}`;
      const metaEl = document.getElementById('labProfileMeta');
      if (metaEl) {
        const split = p.split_time_utc ? ` · split ${String(p.split_time_utc).replace('T', ' ').slice(0, 16)} UTC` : '';
        metaEl.innerHTML = `กลุ่มสำเร็จ n=${p.success_n ?? 0} · กลุ่มไม่สำเร็จ n=${p.non_success_n ?? 0} · ${p.period === 'all' ? 'ทั้งหมด' : p.period === 'train' ? 'Train 70%' : 'Test 30%'}${split}${p.little_data ? ' <span class="fp-badge warn">ข้อมูลน้อย (<' + (p.min_group_n || 30) + ') — ยังไม่สรุปเป็นเกณฑ์</span>' : ''}`;
      }
    } else {
      profEl.innerHTML = '<div class="fp-state"><i class="ti ti-alert-triangle"></i><strong>โหลดโปรไฟล์ไม่สำเร็จ</strong><p>ระบบจะลองใหม่ในรอบ refresh ถัดไป</p></div>';
    }
  }

  const evEl = document.getElementById('labEvents');
  if (evEl) {
    if (evRes.status === 'fulfilled') {
      const data = evRes.value;
      const items = data.items || [];
      evEl.innerHTML = items.length
        ? items.map(renderEventRow).join('')
        : '<div class="fp-state"><i class="ti ti-inbox"></i><strong>ยังไม่มีเหตุการณ์</strong><p>ลองเปลี่ยนตัวกรองหรือช่วงวันที่</p></div>';
      const note = document.getElementById('labEventsNote');
      if (note) note.textContent = `ทั้งหมด ${data.total ?? items.length} · แสดง ${items.length}`;
      if (_activeDetailId != null && items.some((x) => String(x.id) === String(_activeDetailId))) {
        _loadDetail(_activeDetailId);
      }
    } else {
      evEl.innerHTML = '<div class="fp-state"><i class="ti ti-alert-triangle"></i><strong>โหลดรายการเหตุการณ์ไม่สำเร็จ</strong><p>ระบบจะลองใหม่ในรอบ refresh ถัดไป</p></div>';
    }
  }
}

// Gauge in Rule-Based checklist tab (only fetch when that tab is actually visible → no extra initial load)
async function refreshEma200Gauge() {
  const pane = document.getElementById('pane-setup');
  if (!pane || pane.style.display === 'none') return;
  const el = document.getElementById('labSetupGauge');
  if (!el) return;
  try {
    const data = await fetchJSON('/api/ema200-lab/events?limit=1&symbol=frxXAUUSD&tf=M5&status=resolved');
    const item = (data.items || [])[0];
    if (!item) {
      el.innerHTML = '<b>EMA200 Lab</b> · ยังไม่มีเหตุการณ์ resolved';
      return;
    }
    const fit = item.profile_fit || {};
    const label = fit.sufficient ? fit.label : 'ข้อมูลน้อย (<30) — ยังไม่สรุปเป็นเกณฑ์';
    el.innerHTML = `<b>EMA200 Lab (XAUUSD M5 ล่าสุด)</b> · ${_esc(eventLabel(item.event_type))} · ${_esc(labelThai(item.label || item.status))} · <span class="fp-num">${_esc(label)}</span>`;
  } catch (e) {
    /* observer gauge ต้องไม่รบกวนหน้า checklist */
    if (el && /กำลังโหลด/.test(el.textContent || '')) el.innerHTML = '<b>EMA200 Lab</b> · ยังไม่มีข้อมูล';
  }
}

export { refreshEma200Lab, refreshEma200Gauge };

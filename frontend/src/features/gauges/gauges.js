// Probability panel — ตัวเลขใหญ่ + progress บาง (แทน ring gauge ที่ทับเนื้อหา)
// ย้ายจาก index.html เดิม (_archive/index.legacy.html) บรรทัด 1907–1939 และออกแบบใหม่ตาม redesign core

import { fetchJSON } from '../../shared/api/client.js';
import { stateHtml } from '../../shared/ui/states.js';

function _dir(g) {
  const up = Math.min((g?.prob_up || 0) * 100, 100);
  const down = Math.min((g?.prob_down || 0) * 100, 100);
  const signal = g?.signal || (up >= down ? 'CALL' : 'PUT');
  const conf = Math.min((g?.confidence || Math.max(up, down) / 100 || 0) * 100, 100);
  const threshold = g?.env_threshold != null ? g.env_threshold : g?.threshold_used;
  return { up, down, signal, conf, threshold };
}

function renderGauge(g, tf) {
  if (!g) return stateHtml({ type: 'empty', title: `รอข้อมูล ${tf}`, message: 'ยังไม่มี probability ล่าสุดจาก ML engine' });
  const d = _dir(g);
  const dirCls = d.signal === 'CALL' ? 'bull' : d.signal === 'PUT' ? 'bear' : 'muted';
  const arrow = d.signal === 'CALL' ? '▲' : d.signal === 'PUT' ? '▼' : '○';
  const thresholdPct = d.threshold != null ? Math.round(d.threshold * 100) : null;
  const gate = d.signal !== 'NEUTRAL' && d.threshold != null && (g.confidence || 0) >= d.threshold;
  const gateText = d.signal === 'NEUTRAL' ? 'Neutral' : gate ? 'ผ่านเกต' : 'ต่ำกว่าเกต';
  return `<section class="signal-panel gauge-row" data-tf="${tf}">
    <div class="signal-head">
      <div><div class="signal-title">${tf} Probability</div><div class="fp-muted" style="font-size:10px;margin-top:2px;">ML latest</div></div>
      ${thresholdPct != null ? `<span class="fp-badge muted">เกต ${thresholdPct}%</span>` : ''}
    </div>
    <div class="signal-main">
      <div class="signal-dir ${dirCls}">${arrow} ${d.signal}</div>
      <div class="signal-conf">${d.conf.toFixed(1)}<small>%</small></div>
    </div>
    <div class="prob-rows">
      <div class="prob-row"><span class="tf">Up</span><span class="prob-track bull"><i style="width:${d.up}%"></i></span><span class="prob-value">${d.up.toFixed(1)}%</span></div>
      <div class="prob-row"><span class="tf">Dn</span><span class="prob-track bear"><i style="width:${d.down}%"></i></span><span class="prob-value">${d.down.toFixed(1)}%</span></div>
    </div>
    <div class="signal-meta"><span>${gateText}</span><span>${g.ts ? new Date(g.ts).toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' }) : ''}</span></div>
  </section>`;
}

function renderSignal(g) { return g?.signal || '–'; }

async function refreshGauges() {
  try {
    const data = await fetchJSON('/api/ml/latest');
    const panel = document.getElementById('gaugePanel'); if (!panel) return true;
    panel.innerHTML = renderGauge(data['M1'], 'M1') + renderGauge(data['M5'], 'M5');
    return true;
  } catch (e) {
    const panel = document.getElementById('gaugePanel');
    if (panel && !panel.children.length) {
      panel.innerHTML = stateHtml({ type: 'error', title: 'โหลด probability ไม่สำเร็จ', message: 'ระบบจะลองใหม่ในรอบ refresh ถัดไป' });
    }
    throw e;
  }
}

export { refreshGauges, renderGauge, renderSignal };

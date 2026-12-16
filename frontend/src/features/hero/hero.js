// Hero Signal Card — ML M1/M5 แบบอ่านเร็ว (ตัวเลข + bar บาง)
// ข้อมูลจาก /api/ml/latest; countdown เป็น client-side จากนาฬิกา UTC

import { fetchJSON } from '../../shared/api/client.js';
import { formatCandleCountdown } from '../../shared/lib/candleCountdown.js';

function _els() {
  return {
    dir: document.getElementById('heroDir'),
    conf: document.getElementById('heroConf'),
    gate: document.getElementById('heroGate'),
    barUp: document.getElementById('heroBarUp'),
    barDn: document.getElementById('heroBarDn'),
    upPct: document.getElementById('heroUpPct'),
    dnPct: document.getElementById('heroDnPct'),
    m5: document.getElementById('heroM5'),
  };
}

function _setDir(el, signal) {
  if (!el) return;
  el.classList.remove('bull', 'bear', 'muted');
  if (signal === 'CALL') { el.textContent = '▲ CALL'; el.classList.add('bull'); }
  else if (signal === 'PUT') { el.textContent = '▼ PUT'; el.classList.add('bear'); }
  else { el.textContent = '○ รอสัญญาณ'; el.classList.add('muted'); }
}

function updateHeroCard(g, els = _els()) {
  if (!g) {
    if (els.conf) els.conf.textContent = '–';
    return;
  }
  const up = Math.round((g.prob_up || 0) * 100);
  const dn = Math.round((g.prob_down || 0) * 100);
  const conf = Math.round((g.confidence || 0) * 100);
  const threshold = g.env_threshold != null ? g.env_threshold : g.threshold_used;
  const thPct = threshold == null ? null : Math.round(threshold * 100);
  const pass = g.signal !== 'NEUTRAL' && threshold != null && (g.confidence || 0) >= threshold;
  _setDir(els.dir, g.signal);
  if (els.conf) els.conf.innerHTML = `${conf}<small>%</small>`;
  if (els.barUp) els.barUp.style.width = `${Math.min(up, 100)}%`;
  if (els.barDn) els.barDn.style.width = `${Math.min(dn, 100)}%`;
  if (els.upPct) els.upPct.textContent = `${up}%`;
  if (els.dnPct) els.dnPct.textContent = `${dn}%`;
  if (els.gate) {
    els.gate.className = `fp-badge ${g.signal === 'NEUTRAL' ? 'muted' : pass ? 'bull' : 'warn'}`;
    els.gate.textContent = g.signal === 'NEUTRAL'
      ? (thPct == null ? 'Neutral' : `เกต ${thPct}%`)
      : (pass ? `ผ่านเกต ${thPct ?? '–'}%` : `ต่ำกว่าเกต ${thPct ?? '–'}%`);
  }
}

function updateHeroCountdown() {
  const m1 = document.getElementById('heroCdM1');
  const m5 = document.getElementById('heroCdM5');
  if (m1) m1.textContent = formatCandleCountdown(60);
  if (m5) m5.textContent = formatCandleCountdown(300);
}

async function refreshHero() {
  const els = _els();
  try {
    const latest = await fetchJSON('/api/ml/latest');
    updateHeroCard(latest['M1'], els);
    const m5 = latest['M5'];
    if (els.m5) {
      if (m5) {
        const dir = m5.signal === 'CALL' ? '▲ CALL' : m5.signal === 'PUT' ? '▼ PUT' : '○ NEUTRAL';
        els.m5.textContent = `${dir} ${Math.round((m5.confidence || 0) * 100)}%`;
      } else els.m5.textContent = 'รอข้อมูล';
    }
    return true;
  } catch (e) {
    if (els.m5) els.m5.textContent = 'เชื่อมต่อไม่ได้';
    throw e;
  }
}

setInterval(updateHeroCountdown, 1000);
updateHeroCountdown();

export { refreshHero, updateHeroCard, updateHeroCountdown };

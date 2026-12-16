// หน้า Log/Alert — sub-tab "ประวัติสัญญาณ": รวมสัญญาณล่าสุดจาก /api/ml/signals + /api/signals
// (Phase C-2 — เฉพาะข้อมูลจริง ไม่มีสถานะการส่ง Telegram / ไม่มี system log — design_system Section 7)
// (C-6 — ปรับเฉพาะหน้าตาตาม design_system 5.4: คอลัมน์ทิศเปลี่ยนเป็น badge แบบเดียวกับตารางหลัก C-4
//  — คง mergeRows/sort/slice เดิมทุกค่า ไม่แตะโครงข้อมูล/API)
import { fetchJSON } from '../../shared/api/client.js';
import { fmtTime } from '../../shared/lib/formatTime.js';
import { stateHtml } from '../../shared/ui/states.js';

function pill(result) {
  const cls = result === 'WIN' ? 'bull' : result === 'LOSE' ? 'bear' : 'warn';
  return `<span class="fp-badge ${cls}">${result || 'PENDING'}</span>`;
}

// badge ทิศทาง — markup เดียวกับ dirBadge ของตารางหลัก (shared/lib/signalRows.js, CSS .dir-badge ใน tables.css)
// ต่างกันตรงที่แถว log เจอ BUY/SELL ได้ (จาก API เดิม) → โชว์ทิศจริงคู่ ▲/▼ ตามเดิม, ทิศอื่น/ขาด → ○ รอ แบบตารางหลัก
function dirBadge(d) {
  if (d === 'CALL' || d === 'BUY') return `<span class="fp-badge bull">▲ ${d}</span>`;
  if (d === 'PUT' || d === 'SELL') return `<span class="fp-badge bear">▼ ${d}</span>`;
  return '<span class="fp-badge warn">○ รอ</span>';
}

function mergeRows(ml, setup) {
  const rows = [
    ...ml.map((r) => ({
      t: r.signal_time,
      kind: 'ML',
      dir: r.direction,
      price: r.entry_price,
      strength: r.confidence != null ? (r.confidence * 100).toFixed(1) + '%' : '–',
      result: r.result,
    })),
    ...setup.map((r) => ({
      t: r.signal_time,
      kind: 'Setup',
      dir: r.direction,
      price: r.entry_price,
      strength: r.score != null ? `${r.score.toFixed(1)}/${r.total ?? '–'}` : '–',
      result: r.result,
    })),
  ];
  rows.sort((a, b) => String(b.t || '').localeCompare(String(a.t || '')));
  return rows.slice(0, 100);
}

async function refreshRecentSignalsLog() {
  try {
    const [ml, setup] = await Promise.allSettled([
      fetchJSON('/api/ml/signals?limit=100'),
      fetchJSON('/api/signals?limit=100'),
    ]);
    const mlRows = ml.status === 'fulfilled' ? ml.value : [];
    const setupRows = setup.status === 'fulfilled' ? setup.value : [];
    const body = document.getElementById('sigLogFeed');
    const empty = document.getElementById('sigLogEmpty');
    if (!body) return;
    const rows = mergeRows(mlRows, setupRows);
    if (!rows.length) {
      body.innerHTML = '';
      if (empty) empty.style.display = 'block';
      return;
    }
    if (empty) empty.style.display = 'none';
    // C-8: timeline ledger — จุดสีตามระบบ (ML=accent, Rule-Based=bull) + การ์ดย่อยต่อเหตุการณ์
    body.innerHTML = rows.map((r) => `<div class="tl-row">
      <span class="tl-time">${fmtTime(r.t)}</span>
      <span class="tl-dot ${r.kind === 'ML' ? 'ml' : 'setup'}"></span>
      <div class="tl-card">
        <div class="tl-head">
          <span class="tl-kind ${r.kind === 'ML' ? 'ml' : 'setup'}">${r.kind}</span>
          ${dirBadge(r.dir)}
          <span class="tl-price">${r.price != null ? r.price.toFixed(2) : '–'}</span>
          ${pill(r.result)}
        </div>
        <div class="tl-sub">${r.kind === 'ML' ? 'Prob' : 'Score'} <b>${r.strength}</b></div>
      </div>
    </div>`).join('');
  } catch (e) {
    const body = document.getElementById('sigLogFeed');
    if (body && !body.children.length) {
      body.innerHTML = stateHtml({ type: 'error', title: 'โหลดประวัติไม่สำเร็จ', message: 'ระบบจะลองใหม่ในรอบ refresh ถัดไป' });
    }
  }
}

export { refreshRecentSignalsLog, mergeRows };
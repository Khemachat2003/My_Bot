// statusPopover.js — ยุบ statusbar ล่างเดิมมาเป็นจุดสถานะ + popover บน topbar
const STATE = {
  live: { label: 'LIVE', title: 'เชื่อมต่อสด' },
  stale: { label: 'STALE', title: 'ข้อมูลค้าง' },
  offline: { label: 'OFFLINE', title: 'เชื่อมต่อไม่ได้' },
};

function setConnectionStatus(status = 'offline') {
  const key = STATE[status] ? status : 'offline';
  const dot = document.getElementById('statusDot');
  const label = document.getElementById('statusLabel');
  const conn = document.getElementById('statusConn');
  const trigger = document.getElementById('statusTrigger');
  if (dot) dot.className = `fp-status-dot ${key}`;
  if (label) label.textContent = STATE[key].title;
  if (conn) {
    conn.textContent = STATE[key].label;
    conn.className = `v st-${key === 'offline' ? 'bad' : key === 'stale' ? 'warn' : 'ok'}`;
  }
  trigger?.setAttribute('aria-label', `สถานะการเชื่อมต่อ: ${STATE[key].title}`);
}

function closeStatusPop() {
  const pop = document.getElementById('statusPop');
  const trigger = document.getElementById('statusTrigger');
  if (!pop || !trigger) return;
  pop.classList.remove('open');
  trigger.setAttribute('aria-expanded', 'false');
}

function initStatusPopover() {
  const trigger = document.getElementById('statusTrigger');
  const pop = document.getElementById('statusPop');
  if (!trigger || !pop || trigger.dataset.bound) return;
  trigger.dataset.bound = '1';
  trigger.addEventListener('click', (e) => {
    e.stopPropagation();
    const open = !pop.classList.contains('open');
    pop.classList.toggle('open', open);
    trigger.setAttribute('aria-expanded', String(open));
  });
  pop.addEventListener('click', (e) => e.stopPropagation());
  document.addEventListener('click', closeStatusPop);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeStatusPop(); });
}

function initTopSymbolShortcut() {
  const btn = document.getElementById('topSymbolBtn');
  if (!btn || btn.dataset.bound) return;
  btn.dataset.bound = '1';
  btn.addEventListener('click', () => {
    const overviewTab = document.querySelector('.nav-item[data-tab="overview"]');
    if (!document.getElementById('btnSymPick') || document.getElementById('tab-overview')?.style.display === 'none') {
      overviewTab?.click();
    }
    setTimeout(() => document.getElementById('btnSymPick')?.click(), 60);
  });
}

if (typeof document !== 'undefined') {
  const boot = () => { initStatusPopover(); initTopSymbolShortcut(); setConnectionStatus('offline'); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
}

export { closeStatusPop, initStatusPopover, setConnectionStatus };

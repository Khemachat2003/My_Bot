// primitives.js — helper HTML สำหรับ component ใหม่ (ไม่มี side effect)
function directionMeta(direction) {
  if (direction === 'CALL' || direction === 'BUY') return { cls: 'bull', arrow: '▲', text: direction };
  if (direction === 'PUT' || direction === 'SELL') return { cls: 'bear', arrow: '▼', text: direction };
  return { cls: 'muted', arrow: '○', text: 'รอสัญญาณ' };
}

function directionBadge(direction) {
  const d = directionMeta(direction);
  return `<span class="fp-badge ${d.cls}">${d.arrow} ${d.text}</span>`;
}

function statusDot(status = 'offline', label = '') {
  const cls = status === 'live' || status === 'stale' ? status : 'offline';
  return `<span class="fp-status-dot ${cls}" aria-hidden="true"></span>${label ? `<span class="sr-only">${label}</span>` : ''}`;
}

function progressBar(value, cls = '') {
  const v = Math.max(0, Math.min(100, Number(value) || 0));
  return `<span class="prob-track ${cls}"><i style="width:${v}%"></i></span>`;
}

export { directionBadge, directionMeta, progressBar, statusDot };

// chartState.js — loading/error state ของกราฟ (UI เท่านั้น)
function setChartState(kind = 'loading', title = '', message = '', showRetry = false) {
  const root = document.getElementById('chartState');
  const titleEl = document.getElementById('chartStateTitle');
  const msgEl = document.getElementById('chartStateMsg');
  const retry = document.getElementById('chartRetry');
  if (!root || !titleEl || !msgEl || !retry) return;
  root.classList.add('show');
  root.dataset.kind = kind;
  titleEl.textContent = title || (kind === 'error' ? 'โหลดกราฟไม่สำเร็จ' : 'กำลังโหลดกราฟ');
  msgEl.textContent = message || (kind === 'error' ? 'ตรวจสอบการเชื่อมต่อแล้วลองใหม่อีกครั้ง' : 'กำลังดึงข้อมูลราคาและสัญญาณ');
  retry.style.display = showRetry ? '' : 'none';
}

function clearChartState() {
  document.getElementById('chartState')?.classList.remove('show');
}

function initChartState() {
  const retry = document.getElementById('chartRetry');
  if (!retry || retry.dataset.bound) return;
  retry.dataset.bound = '1';
  retry.addEventListener('click', () => document.dispatchEvent(new CustomEvent('chart:retry')));
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initChartState);
  else initChartState();
}

export { clearChartState, setChartState };

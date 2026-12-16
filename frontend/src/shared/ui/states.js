// states.js — empty/loading/error state กลางของ redesign core
const ICONS = {
  loading: 'ti-loader-2',
  empty: 'ti-database-off',
  error: 'ti-alert-triangle',
  offline: 'ti-wifi-off',
};

function stateHtml({ type = 'empty', title = 'ไม่มีข้อมูล', message = '', actionText = '', actionId = '' } = {}) {
  const icon = ICONS[type] || ICONS.empty;
  const spin = type === 'loading' ? ' style="animation:skelSweep 1.2s linear infinite"' : '';
  return `<div class="fp-state fp-state-${type}" role="${type === 'error' ? 'alert' : 'status'}">
    <i class="ti ${icon}"${spin}></i>
    <strong>${title}</strong>
    ${message ? `<p>${message}</p>` : ''}
    ${actionText ? `<button type="button" class="fp-btn ghost" data-state-action${actionId ? ` id="${actionId}"` : ''}>${actionText}</button>` : ''}
  </div>`;
}

function bindStateAction(root, onAction) {
  const btn = root?.querySelector('[data-state-action]');
  if (!btn || btn.dataset.stateBound) return;
  btn.dataset.stateBound = '1';
  btn.addEventListener('click', onAction);
}

function renderState(root, options, onAction) {
  if (!root) return;
  root.innerHTML = stateHtml(options);
  bindStateAction(root, onAction);
}

export { renderState, stateHtml };

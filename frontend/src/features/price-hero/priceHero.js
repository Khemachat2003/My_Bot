// priceHero.js — countdown แท่งปัจจุบัน + symbol label ของ Price Hero
// ไม่ยิง API เอง: refreshPrice.js อัปเดตราคา/high-low ด้วย response /api/candles เดิม
import { formatCandleCountdown } from '../../shared/lib/candleCountdown.js';

const TF_SECONDS = { '1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400 };

function activeTfSeconds() {
  const tf = document.querySelector('#tfGroup .tf-btn.active')?.dataset.tf || '1m';
  return TF_SECONDS[tf] || 60;
}

function updatePriceCountdown() {
  const el = document.getElementById('phCountdown');
  if (!el) return;
  el.textContent = formatCandleCountdown(activeTfSeconds());
}

function updatePriceHeroSymbol(symbol = '', label = '') {
  const short = String(symbol || 'frxXAUUSD').replace(/^frx/, '').replace(/_/g, '');
  const title = document.getElementById('phSymbol');
  const sub = document.getElementById('phSymbolSub');
  const icon = document.getElementById('phSymbolIc');
  if (title) title.textContent = short || 'XAUUSD';
  if (sub) sub.textContent = label || 'ทองคำ · Gold Spot';
  if (icon) {
    const iconText = short.includes('XAU') ? 'Au' : short.includes('XAG') ? 'Ag' : short.startsWith('R_') ? 'V' : short.slice(0, 2);
    icon.textContent = iconText.toUpperCase();
  }
}

function initPriceHero() {
  updatePriceCountdown();
  setInterval(updatePriceCountdown, 1000);
  document.addEventListener('click', (e) => {
    if (e.target instanceof Element && e.target.closest('#tfGroup .tf-btn')) setTimeout(updatePriceCountdown, 0);
  });
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initPriceHero);
  else initPriceHero();
}

export { activeTfSeconds, initPriceHero, updatePriceCountdown, updatePriceHeroSymbol };

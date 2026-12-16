// candleCountdown.js — นับถอยหลังถึงแท่งถัดไปของ timeframe (ใช้ร่วมกัน price hero / hero)
const pad2 = (n) => String(n).padStart(2, '0');

function secondsToNextCandle(tfSec, nowMs = Date.now()) {
  const sec = Math.max(1, Number(tfSec) || 60);
  const now = nowMs / 1000;
  return Math.max(0, Math.ceil(sec - (now % sec)));
}

function formatCandleCountdown(tfSec, nowMs = Date.now()) {
  const left = secondsToNextCandle(tfSec, nowMs);
  return `${pad2(Math.floor(left / 60))}:${pad2(Math.floor(left % 60))}`;
}

export { formatCandleCountdown, secondsToNextCandle };

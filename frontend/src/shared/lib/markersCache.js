// markersCache.js — แคชผล /api/signals/markers ที่ refreshPrice ดึงมาวาดกราฟอยู่แล้ว
// C-4 Signal Center: ตารางสัญญาณอ่านจากแคชนี้แทนการ fetch ซ้ำ (ไม่เพิ่ม request ใหม่)
// เก็บไว้ 60 วิ — ถ้าเกิน (หรือยังไม่มีข้อมูลเลย) refreshLoop จะ prefetch ให้ก่อน render
// แคชแยกตาม symbol: กราฟ EURUSD ต้องไม่ทำให้ตาราง ML (XAUUSD) อ่าน marker ผิด symbol

import { fetchJSON } from '../api/client.js';

const MAX_AGE_MS = 60000;
const caches = new Map();   // symbol → { markers, fetchedAt }
const inflight = new Map(); // symbol → Promise (dedupe ต่อ symbol)

function selectedSymbol() {
  let sym = 'frxXAUUSD';
  try {
    const el = typeof document !== 'undefined' ? document.getElementById('chartSymbol') : null;
    if (el && el.value) sym = el.value;
  } catch (e) { /* ไม่มี DOM — ใช้ default */ }
  return sym;
}

function keyOf(symbol) {
  return symbol || selectedSymbol();
}

function markersAge(entry) {
  return entry && entry.markers && entry.markers.length ? Date.now() - entry.fetchedAt : Infinity;
}

function setMarkersCache(markers, symbol) {
  if (!Array.isArray(markers) || !markers.length) return false;
  caches.set(keyOf(symbol), { markers, fetchedAt: Date.now() });
  return true;
}

function cachedMarkers(symbol) {
  const entry = caches.get(keyOf(symbol));
  return markersAge(entry) <= MAX_AGE_MS ? entry.markers : null;
}

// URL/params เดียวกับที่ refreshPrice ยิง — symbol ที่ระบุ > #chartSymbol > default
function markersUrl(symbol) {
  const sym = keyOf(symbol);
  return '/api/signals/markers?symbol=' + encodeURIComponent(sym) + '&limit=50';
}

// ถ้าแคชสดอยู่แล้ว คืนทันที — ไม่งั้นยิง /api/signals/markers เอง ด้วย timeout สั้น (2.5 วิ)
// เพื่อไม่ให้ render ตารางรอนาน — concurrent เรียกซ้อนกันรอ promise เดียวกัน (dedupe)
async function ensureMarkers(symbol) {
  const key = keyOf(symbol);
  const fresh = cachedMarkers(key);
  if (fresh) return fresh;
  if (!inflight.has(key)) {
    const p = fetchJSON(markersUrl(key), 2500)
      .then((m) => { setMarkersCache(m, key); return m; })
      .catch(() => null)                     // fetch พัง → ใช้แคชเดิม/ว่างต่อ ห้ามบล็อก render ตาราง
      .finally(() => { inflight.delete(key); });
    inflight.set(key, p);
  }
  await inflight.get(key);
  return cachedMarkers(key) || [];
}

// เทสต์เท่านั้น — เคลียร์แคช + in-flight ระหว่าง case
function resetForTest() {
  caches.clear();
  inflight.clear();
}

export { cachedMarkers, ensureMarkers, resetForTest, setMarkersCache };

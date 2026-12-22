// paZones.js — โซนแนวนอนจากแท่ง PA A/B (2026-12-21)
// - โซน = ไส้ปฏิเสธราคาของแท่ง PA (CALL: low..body bottom / PUT: body top..high)
// - เส้นเริ่มที่แท่ง PA แล้วลากไปข้างหน้าอย่างเดียว (ไม่ย้อนหลัง)
// - ถ้าเจอแท่งเปิด/ปิดสลับฝั่งโซน ≥3 ครั้งภายใน 30 นาที → หยุดเส้นที่แท่งนั้น
//   (แท่ง PA marker ยังแสดงอยู่; เฉพาะเส้น/โซนที่สิ้นสุดความหมาย)

const PA_ZONE_WINDOW_SEC = 30 * 60;
const PA_ZONE_INVALIDATE_CROSSINGS = 3;

function _toBarSec(paBar) {
  if (paBar == null) return null;
  if (typeof paBar === 'number') return Math.floor(paBar);
  const s = String(paBar).trim().replace(' ', 'T');
  let ms;
  if (/[Zz]$/.test(s) || /[+-]\d{2}:?\d{2}$/.test(s)) ms = new Date(s).getTime();
  else ms = new Date(s + 'Z').getTime();
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

function extractPaItems(m) {
  if (!m || m.type !== 'SETUP') return [];
  const items = (Array.isArray(m.pa_items) && m.pa_items.length)
    ? m.pa_items
    : (m.pa_passed && m.pa_bar ? [{
        pa_kind: m.pa_kind,
        pa_type: m.pa_type,
        pa_bar: m.pa_bar,
        sr_zone_low: m.sr_zone_low,
        sr_zone_high: m.sr_zone_high,
        pa_zone_low: m.pa_zone_low,
        pa_zone_high: m.pa_zone_high,
        pa_bars_back: m.pa_bars_back,
        pa_proof_bar: m.pa_proof_bar,
        pa_proof_close: m.pa_proof_close,
        pa_proof_ref_open: m.pa_proof_ref_open,
        pa_relation: m.pa_relation,
      }] : []);
  return items.filter((it) => it && it.pa_bar);
}

function _zoneFromPa(pa, bar, direction) {
  let lo = Number(pa.pa_zone_low);
  let hi = Number(pa.pa_zone_high);
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) {
    const o = Number(bar && bar.open);
    const h = Number(bar && bar.high);
    const l = Number(bar && bar.low);
    const c = Number(bar && bar.close);
    if (![o, h, l, c].every(Number.isFinite)) return null;
    if (String(direction || '').toUpperCase() === 'PUT') {
      lo = Math.max(o, c);
      hi = h;
    } else {
      lo = l;
      hi = Math.min(o, c);
    }
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  if (lo > hi) [lo, hi] = [hi, lo];
  return { lo, hi };
}

function _findInvalidation(bars, paIdx, lo, hi) {
  let lastSide = 0;
  const crossings = [];
  for (let i = paIdx + 1; i < bars.length; i++) {
    const b = bars[i];
    const c = Number(b.close);
    if (!Number.isFinite(c)) continue;
    const side = c > hi ? 1 : (c < lo ? -1 : 0);
    if (side === 0 || side === lastSide) continue;
    lastSide = side;
    crossings.push(b.time);
    while (crossings.length && b.time - crossings[0] > PA_ZONE_WINDOW_SEC) crossings.shift();
    if (crossings.length >= PA_ZONE_INVALIDATE_CROSSINGS) {
      return { index: i, time: b.time, crossings: crossings.slice() };
    }
  }
  return null;
}

function computePaZones(bars, markers, opts = {}) {
  const out = [];
  const seen = new Set();
  if (!Array.isArray(bars) || !bars.length) return out;
  const idxByTime = new Map(bars.map((b, i) => [b.time, i]));
  const snap = typeof opts.snapToBar === 'function' ? opts.snapToBar : null;

  for (const m of markers || []) {
    if (!m || m.type !== 'SETUP') continue;
    const direction = String(m.direction || '').toUpperCase();
    for (const pa of extractPaItems(m)) {
      let t = snap ? snap({ t: pa.pa_bar }, 0) : _toBarSec(pa.pa_bar);
      if (t == null) t = _toBarSec(pa.pa_bar);
      if (t == null || !idxByTime.has(t)) continue;
      const paIdx = idxByTime.get(t);
      const z = _zoneFromPa(pa, bars[paIdx], direction);
      if (!z) continue;
      const kind = String(pa.pa_kind || '').toUpperCase();
      const key = `${t}|${kind}|${direction}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const inv = _findInvalidation(bars, paIdx, z.lo, z.hi);
      const isCall = direction === 'CALL';
      out.push({
        startTime: bars[paIdx].time,
        endTime: inv ? inv.time : null,
        invalidated: !!inv,
        invalidatedAtIdx: inv ? inv.index : null,
        low: z.lo,
        high: z.hi,
        direction,
        paKind: kind,
        paType: pa.pa_type || '',
        fillColor: isCall ? 'rgba(38,166,154,0.10)' : 'rgba(239,83,80,0.10)',
        lineColor: isCall ? 'rgba(38,166,154,0.55)' : 'rgba(239,83,80,0.55)',
      });
    }
  }
  return out;
}

class PaZonePaneView {
  constructor(primitive) {
    this._p = primitive;
  }
  renderer() {
    const p = this._p;
    return {
      draw: (target) => {
        const series = p._series;
        const chart = p._chart;
        const zones = p._zones;
        if (!series || !chart || !zones.length) return;
        const timeScale = chart.timeScale();
        target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
          for (const z of zones) {
            const x1Raw = timeScale.timeToCoordinate(z.startTime);
            if (x1Raw == null) continue;
            let x2Raw;
            if (z.endTime != null) {
              x2Raw = timeScale.timeToCoordinate(z.endTime);
              if (x2Raw == null) continue;
            } else {
              x2Raw = mediaSize.width;
            }
            const x1 = Math.max(0, Math.min(Number(x1Raw), mediaSize.width));
            const x2 = Math.max(0, Math.min(Number(x2Raw), mediaSize.width));
            if (x2 <= x1) continue;
            const yHigh = series.priceToCoordinate(z.high);
            const yLow = series.priceToCoordinate(z.low);
            if (yHigh == null || yLow == null) continue;
            const yTop = Math.min(Number(yHigh), Number(yLow));
            const yBot = Math.max(Number(yHigh), Number(yLow));
            const h = Math.max(1, yBot - yTop);
            ctx.save();
            ctx.fillStyle = z.fillColor;
            ctx.fillRect(x1, yTop, x2 - x1, h);
            ctx.strokeStyle = z.lineColor;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(x1, yTop);
            ctx.lineTo(x2, yTop);
            ctx.moveTo(x1, yBot);
            ctx.lineTo(x2, yBot);
            ctx.stroke();
            ctx.restore();
          }
        });
      },
    };
  }
  zOrder() {
    return 'bottom';
  }
}

class PaZonePrimitive {
  constructor() {
    this._zones = [];
    this._series = null;
    this._chart = null;
    this._requestUpdate = null;
    this._view = new PaZonePaneView(this);
    this._views = [this._view];
  }
  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate || null;
  }
  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }
  setZones(zones) {
    this._zones = Array.isArray(zones) ? zones : [];
    if (this._requestUpdate) this._requestUpdate();
  }
  updateAllViews() {}
  paneViews() {
    return this._views;
  }
}

export {
  PA_ZONE_INVALIDATE_CROSSINGS,
  PA_ZONE_WINDOW_SEC,
  PaZonePrimitive,
  computePaZones,
  extractPaItems,
};

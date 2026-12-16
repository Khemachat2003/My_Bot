// markerStyle.js — รูป/สี marker บนกราฟ แยกระบบและทิศทางให้เห็นชัด
//   Rule-Based (SETUP): เขียว CALL / แดง PUT   · รูป ▲▼
//   ML:                ฟ้า CALL / ม่วง PUT     · รูป ▲▼
//   Fractal:           ทอง (สูง/ต้าน) / เทา (ต่ำ/รับ) · รูปวงกลม (ไม่ซ้ำกับลูกศรสัญญาณ)

const MARKER_COLORS = {
  rbCall: '#16C784',
  rbPut: '#F0465C',
  mlCall: '#3D7BFF',
  mlPut: '#B388FF',
  fractalHigh: '#D9A441',
  fractalLow: '#9AA3AF',
};

function signalMarkerStyle(m) {
  const isMl = m?.type === 'ML';
  const isCall = m?.direction === 'CALL';
  const color = isMl
    ? (isCall ? MARKER_COLORS.mlCall : MARKER_COLORS.mlPut)
    : (isCall ? MARKER_COLORS.rbCall : MARKER_COLORS.rbPut);
  return {
    color,
    position: isCall ? 'belowBar' : 'aboveBar',
    shape: isCall ? 'arrowUp' : 'arrowDown',
  };
}

function fractalMarkerStyle(kind) {
  const high = kind === 'H';
  return {
    color: high ? MARKER_COLORS.fractalHigh : MARKER_COLORS.fractalLow,
    position: high ? 'aboveBar' : 'belowBar',
    shape: 'circle',
  };
}

// SETUP ถูกบันทึกหลังแท่งที่ประเมินปิดแล้ว (signal_time = เวลา poll) → ลูกศรต้องย้อนไปแท่งที่ประเมินจริง
const SIGNAL_TF_SECONDS = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400 };

function markerBarShiftSec(m) {
  if (!m || m.type !== 'SETUP') return 0;
  return SIGNAL_TF_SECONDS[String(m.timeframe || 'M5').toUpperCase()] || 300;
}

// กัน marker ต่าง symbol หลุดเข้ามาในกราฟ (response เก่าที่ไม่มี symbol → คงไว้)
function filterMarkersForSymbol(markers, symbol) {
  if (!Array.isArray(markers)) return [];
  if (!symbol) return markers.slice();
  return markers.filter((m) => !m || !m.symbol || m.symbol === symbol);
}

export {
  MARKER_COLORS,
  SIGNAL_TF_SECONDS,
  filterMarkersForSymbol,
  fractalMarkerStyle,
  markerBarShiftSec,
  signalMarkerStyle,
};

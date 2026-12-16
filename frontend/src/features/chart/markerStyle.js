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

// กัน marker ต่าง symbol หลุดเข้ามาในกราฟ (response เก่าที่ไม่มี symbol → คงไว้)
function filterMarkersForSymbol(markers, symbol) {
  if (!Array.isArray(markers)) return [];
  if (!symbol) return markers.slice();
  return markers.filter((m) => !m || !m.symbol || m.symbol === symbol);
}

export { MARKER_COLORS, filterMarkersForSymbol, fractalMarkerStyle, signalMarkerStyle };

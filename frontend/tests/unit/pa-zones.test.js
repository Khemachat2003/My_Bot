import { describe, expect, it } from 'vitest';

import {
  PA_ZONE_INVALIDATE_CROSSINGS,
  PA_ZONE_WINDOW_SEC,
  computePaZones,
  extractPaItems,
} from '../../src/features/chart/paZones.js';

function bar(time, o, h, l, c) {
  return { time, open: o, high: h, low: l, close: c, volume: 0 };
}

function setupMarker(pa, direction = 'CALL', extra = {}) {
  return {
    type: 'SETUP',
    ts: '2026-12-21T02:05:00+00:00',
    direction,
    pa_items: [{
      pa_kind: 'A',
      pa_type: direction === 'CALL' ? 'LowerWick_Rejection' : 'UpperWick_Rejection',
      pa_bar: '2026-12-21 02:00:00+00:00',
      pa_zone_low: pa.low,
      pa_zone_high: pa.high,
      ...extra,
    }],
  };
}

describe('paZones — zone จาก PA A/B', () => {
  it('เริ่มที่แท่ง PA เท่านั้น (ไม่ย้อนหลัง) และโซน CALL เป็นสีเขียว', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const bars = [
      bar(t0, 100, 101, 98, 100.5),
      bar(t0 + 300, 100.5, 101.5, 100, 101),
      bar(t0 + 600, 101, 102, 100.5, 101.5),
    ];
    const zones = computePaZones(bars, [setupMarker({ low: 98, high: 100 }, 'CALL')], {
      snapToBar: () => t0,
    });
    expect(zones).toHaveLength(1);
    expect(zones[0].startTime).toBe(t0);
    expect(zones[0].endTime).toBeNull();
    expect(zones[0].low).toBe(98);
    expect(zones[0].high).toBe(100);
    expect(zones[0].fillColor).toContain('38,166,154');
  });

  it('คำนวณโซนจาก OHLC ถ้าไม่มี pa_zone_low/high (CALL เขียว low..open, แดง low..close)', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const greenBars = [bar(t0, 100, 101, 98, 100.5), bar(t0 + 300, 100.5, 101, 100, 100.8)];
    const redBars = [bar(t0, 100, 101, 98, 99), bar(t0 + 300, 99, 99.5, 98.5, 98.8)];
    const m = setupMarker({ low: undefined, high: undefined }, 'CALL');
    const zg = computePaZones(greenBars, [m], { snapToBar: () => t0 });
    const zr = computePaZones(redBars, [m], { snapToBar: () => t0 });
    expect([zg[0].low, zg[0].high]).toEqual([98, 100]);
    expect([zr[0].low, zr[0].high]).toEqual([98, 99]);
  });

  it('โซน PUT ใช้สีแดง และ fallback เป็น body top..high', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const bars = [bar(t0, 100, 103, 99, 101), bar(t0 + 300, 101, 102, 100, 100.5)];
    const zones = computePaZones(bars, [setupMarker({ low: undefined, high: undefined }, 'PUT')], {
      snapToBar: () => t0,
    });
    expect(zones).toHaveLength(1);
    expect([zones[0].low, zones[0].high]).toEqual([101, 103]);
    expect(zones[0].fillColor).toContain('239,83,80');
  });

  it('invalidate เมื่อเปิด/ปิดสลับฝั่งโซน 3 ครั้งภายใน 30 นาที และหยุดเส้นที่แท่งนั้น', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const bars = [
      bar(t0, 100, 101, 99, 100), // PA bar (โซน 99–101)
      bar(t0 + 300, 100, 102, 100, 101.5), // above #1
      bar(t0 + 600, 101.5, 102, 98.5, 98.5), // below #2
      bar(t0 + 900, 99.5, 102, 99.5, 101.5), // above #3 → invalidate
      bar(t0 + 1200, 101.5, 102, 100, 100.5), // after invalidation
    ];
    const zones = computePaZones(bars, [setupMarker({ low: 99, high: 101 })], {
      snapToBar: () => t0,
    });
    expect(PA_ZONE_INVALIDATE_CROSSINGS).toBe(3);
    expect(zones[0].invalidated).toBe(true);
    expect(zones[0].endTime).toBe(t0 + 900);
    expect(zones[0].invalidatedAtIdx).toBe(3);
  });

  it('ไม่ invalidate ถ้าครั้งที่ 3 เกิน 30 นาที หรือปิดฝั่งเดิมซ้ำ', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const barsSpread = [
      bar(t0, 100, 101, 99, 100),
      bar(t0 + 300, 100, 102, 100, 101.5), // above #1
      bar(t0 + 600, 101.5, 102, 100, 101.2), // above ซ้ำ — ไม่นับ
      bar(t0 + 900, 101.2, 102, 98.5, 98.5), // below #2
      bar(t0 + 2700, 99.5, 102, 99.5, 101.5), // above #3 แต่เกิน 30 นาทีจาก #1
      bar(t0 + 3000, 101.5, 102, 100, 100.5), // ยังไม่ครบ 3 ในหน้าต่าง 30 นาที
    ];
    const zones = computePaZones(barsSpread, [setupMarker({ low: 99, high: 101 })], {
      snapToBar: () => t0,
    });
    expect(zones[0].invalidated).toBe(false);
    expect(zones[0].endTime).toBeNull();
    expect(PA_ZONE_WINDOW_SEC).toBe(1800);
  });

  it('dedupe โซนที่ PA แท่งเดียวกันซ้ำจากหลายสัญญาณ และ extractPaItems รองรับ flat เดิม', () => {
    const t0 = Date.UTC(2026, 11, 21, 2, 0) / 1000;
    const bars = [bar(t0, 100, 101, 99, 100), bar(t0 + 300, 100, 100.5, 99.5, 100.2)];
    const m = setupMarker({ low: 99, high: 101 });
    const zones = computePaZones(bars, [m, { ...m, id: 2 }], { snapToBar: () => t0 });
    expect(zones).toHaveLength(1);
    const legacy = extractPaItems({
      type: 'SETUP',
      direction: 'CALL',
      pa_passed: true,
      pa_bar: '2026-12-21 02:00:00+00:00',
      pa_type: 'Hammer',
    });
    expect(legacy).toHaveLength(1);
    expect(legacy[0].pa_type).toBe('Hammer');
  });
});

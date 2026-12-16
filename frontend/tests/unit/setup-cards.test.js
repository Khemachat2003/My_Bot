// setup-cards.test.js — Phase 2.3: ชิป SHADOW V2 บนการ์ด 11-Checklist
// ล็อกพฤติกรรม: มี _v2_gate → ชิป PASS/FAIL + ลูกศร H1 · ไม่มี → ไม่มีชิป (ข้อมูลเก่า/ปิดเกต)
import { describe, expect, it } from 'vitest';
import { renderSetupCompact } from '../../src/features/setup-signals/setupCards.js';

const baseRow = {
  symbol: 'frxXAUUSD',
  timeframe: 'M5',
  tier: 'WATCH',
  direction: 'CALL',
  bias: 'BULLISH_TREND',
  importance: 1,
  conditions_passed: 5,
  conditions_total: 11,
  details: { c1_fractal_sr: { frac: 1, note: 'ok' } },
};

describe('SHADOW V2 chip (Phase 2.3)', () => {
  it('ผ่านเกต → ชิปเขียว V2 ✓ + ลูกศร H1 ตามทิศจริง', () => {
    const html = renderSetupCompact({
      ...baseRow,
      conditions_log: {
        c1_fractal_sr: { frac: 1, note: 'ok' },
        _v2_gate: { pass: true, reasons: [], shadow: true },
        _h1_trend: 'UP',
      },
    });
    expect(html).toContain('v2-chip pass');
    expect(html).toContain('V2 ✓ ▲');
    expect(html).toContain('PASS');
  });

  it('ไม่ผ่านเกต → ชิปแดง V2 ✕ + ลูกศรขาลง', () => {
    const html = renderSetupCompact({
      ...baseRow,
      conditions_log: {
        c1_fractal_sr: { frac: 1, note: 'ok' },
        _v2_gate: { pass: false, reasons: ['adx'], shadow: true },
        _h1_trend: 'DOWN',
      },
    });
    expect(html).toContain('v2-chip fail');
    expect(html).toContain('V2 ✕ ▼');
  });

  it('ไม่มี _v2_gate (ข้อมูลเก่า/ปิดเกต) → ไม่มีชิป หน้าการ์ดเหมือนเดิม', () => {
    const html = renderSetupCompact({
      ...baseRow,
      conditions_log: { c1_fractal_sr: { frac: 1, note: 'ok' } },
    });
    expect(html).not.toContain('v2-chip');
  });

  it('ไม่มีทิศเทรน H1 → ชิปโชว์แต่ไม่มีลูกศรต่อท้าย', () => {
    const html = renderSetupCompact({
      ...baseRow,
      conditions_log: {
        c1_fractal_sr: { frac: 1, note: 'ok' },
        _v2_gate: { pass: true, reasons: [], shadow: true },
        _h1_trend: '',
      },
    });
    expect(html).toContain('v2-chip pass');
    expect(html).not.toContain('V2 ✓ ▲');
    expect(html).not.toContain('V2 ✓ ▼');
  });
});

describe('professional checklist (Redesign core)', () => {
  it('แสดง checklist ครบ 11 ข้อรวม c11_ema_slope และสรุปผ่าน x/11', () => {
    const details = Object.fromEntries([
      'c1_fractal_sr', 'c2_bb_break', 'c3_rsi_ob_os', 'c4_rsi_div', 'c5_adx', 'c6_pa',
      'c7_fractal_trend', 'c8_grip', 'c9_bb_width', 'c10_mtf', 'c11_ema_slope',
    ].map((key) => [key, { frac: 1, note: 'ok' }]));
    const html = renderSetupCompact({ ...baseRow, conditions_passed: 11, conditions_total: 11, details });
    expect(html).toContain('11. EMA Slope');
    expect(html).toContain('11/11');
    expect((html.match(/class="check-row"/g) || []).length).toBe(11);
  });

  it('ไม่ใช้ emoji decoration ใน TIER/action หลัก', () => {
    const html = renderSetupCompact({ ...baseRow, tier: 'FIRE' });
    expect(html).toContain('พร้อมเข้า');
    expect(html).not.toContain('🔥');
    expect(html).not.toContain('⏳');
    expect(html).not.toContain('🚨');
  });
});

// signal-panels.test.js — gauges แบบ textual ของ redesign core
import { describe, expect, it } from 'vitest';
import { renderGauge } from '../../src/features/gauges/gauges.js';

const sample = {
  prob_up: 0.389,
  prob_down: 0.611,
  signal: 'PUT',
  confidence: 0.611,
  threshold_used: 0.53,
  ts: '2026-02-08T19:50:00',
};

describe('renderGauge', () => {
  it('ใช้ตัวเลข + progress bar แทน ring gauge', () => {
    const html = renderGauge(sample, 'M5');
    expect(html).toContain('M5 Probability');
    expect(html).toContain('▼ PUT');
    expect(html).toContain('61.1');
    expect(html).toContain('prob-track bear');
    expect(html).not.toContain('ringGauge');
    expect(html).not.toContain('box-shadow');
  });

  it('ข้อมูลว่างแสดง empty state ที่ไม่หลอกเป็นสัญญาณ', () => {
    const html = renderGauge(null, 'M1');
    expect(html).toContain('รอข้อมูล M1');
    expect(html).toContain('fp-state');
  });
});

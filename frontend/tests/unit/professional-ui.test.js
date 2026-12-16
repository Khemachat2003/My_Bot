// professional-ui.test.js — redesign core primitives/countdown/state markup
import { describe, expect, it } from 'vitest';
import { formatCandleCountdown, secondsToNextCandle } from '../../src/shared/lib/candleCountdown.js';
import { directionBadge, progressBar, statusDot } from '../../src/shared/ui/primitives.js';
import { stateHtml } from '../../src/shared/ui/states.js';

describe('candleCountdown', () => {
  it('คำนวณเวลาถึง boundary ถัดไปของ M1/M5 จากนาฬิกา UTC', () => {
    expect(secondsToNextCandle(60, Date.UTC(2026, 0, 1, 10, 30, 10))).toBe(50);
    expect(secondsToNextCandle(300, Date.UTC(2026, 0, 1, 10, 32, 0))).toBe(180);
    expect(formatCandleCountdown(300, Date.UTC(2026, 0, 1, 10, 32, 1))).toBe('02:59');
  });
});

describe('professional primitives', () => {
  it('direction badge ใช้สัญลักษณ์และ semantic class ถูกทิศ', () => {
    expect(directionBadge('CALL')).toContain('fp-badge bull');
    expect(directionBadge('CALL')).toContain('▲');
    expect(directionBadge('PUT')).toContain('fp-badge bear');
    expect(directionBadge('')).toContain('fp-badge muted');
  });
  it('progress bar clamp ค่า 0-100', () => {
    expect(progressBar(120)).toContain('width:100%');
    expect(progressBar(-2)).toContain('width:0%');
    expect(progressBar(42, 'bull')).toContain('prob-track bull');
  });
  it('status dot รองรับ live/stale/offline', () => {
    expect(statusDot('live')).toContain('fp-status-dot live');
    expect(statusDot('stale')).toContain('fp-status-dot stale');
    expect(statusDot('unknown')).toContain('fp-status-dot offline');
  });
});

describe('stateHtml', () => {
  it('error state มี role=alert และปุ่ม retry เมื่อระบุ', () => {
    const html = stateHtml({ type: 'error', title: 'โหลดไม่สำเร็จ', message: 'ลองใหม่อีกครั้ง', actionText: 'ลองใหม่' });
    expect(html).toContain('role="alert"');
    expect(html).toContain('ti-alert-triangle');
    expect(html).toContain('data-state-action');
  });
  it('empty state เป็น role=status และไม่บังคับมีปุ่ม', () => {
    const html = stateHtml({ type: 'empty', title: 'ยังไม่มีสัญญาณ' });
    expect(html).toContain('role="status"');
    expect(html).not.toContain('data-state-action');
  });
});

// ema200-lab.test.js — EMA200 Lab UI pure render helpers
import { describe, expect, it } from 'vitest';
import {
  eventLabel,
  labelThai,
  renderEventDetail,
  renderEventRow,
  renderHorizons,
  renderProfiles,
  renderRescue,
  renderSummaryCards,
  summarizeCards,
  wilsonPct,
} from '../../src/features/ema200-lab/index.js';

describe('EMA200 Lab labels + wilson', () => {
  it('แปลชนิดเหตุการณ์/ป้ายผลเป็นภาษาไทย', () => {
    expect(eventLabel('retest_hold_long')).toContain('Retest Hold Long');
    expect(labelThai('success')).toBe('สำเร็จ');
    expect(labelThai('true_break')).toBe('ทะลุจริง');
    expect(labelThai('false_break')).toBe('ทะลุหลอก');
  });
  it('Wilson CI อยู่ในช่วง 0-100 และคร่อมอัตราจริง', () => {
    const [lo, hi] = wilsonPct(60, 100);
    expect(lo).toBeGreaterThan(0);
    expect(hi).toBeLessThan(100);
    expect(lo).toBeLessThan(60);
    expect(hi).toBeGreaterThan(60);
  });
});

describe('summarizeCards + renderSummaryCards', () => {
  const rows = [
    {
      event_type: 'retest_hold_long',
      tf: 'M5',
      session: 'Asia',
      period: 'all',
      n: 35,
      n_success: 20,
      baseline_rate: 50,
      baseline_n: 100,
      labels: { success: 20, fail: 15 },
      mean_mfe_atr: 1.2,
    },
    {
      event_type: 'retest_hold_long',
      tf: 'M5',
      session: 'London',
      period: 'all',
      n: 15,
      n_success: 10,
      baseline_rate: 50,
      baseline_n: 100,
      labels: { success: 10, fail: 5 },
      mean_mfe_atr: 0.8,
    },
    {
      event_type: 'retest_hold_long',
      tf: 'M5',
      session: 'Asia',
      period: 'train',
      n: 30,
      n_success: 18,
      labels: { success: 18, fail: 12 },
    },
    {
      event_type: 'retest_hold_long',
      tf: 'M5',
      session: 'Asia',
      period: 'test',
      n: 20,
      n_success: 12,
      labels: { success: 12, fail: 8 },
    },
  ];
  it('รวม session เป็นการ์ดเดียวต่อชนิด event และคำนวณ CI/base/Δ', () => {
    const cards = summarizeCards(rows, 'all');
    expect(cards).toHaveLength(1);
    const c = cards[0];
    expect(c.n).toBe(50);
    expect(c.n_success).toBe(30);
    expect(c.success_rate).toBe(60);
    expect(c.ci_low).toBeLessThan(60);
    expect(c.ci_high).toBeGreaterThan(60);
    expect(c.edge_vs_baseline).toBe(10);
    expect(c.train).toEqual({ n: 30, success_rate: 60 });
    expect(c.test).toEqual({ n: 20, success_rate: 60 });
  });
  it('n < 30 ติดป้ายข้อมูลน้อย และแสดงผลใน HTML', () => {
    const html = renderSummaryCards([rows[1]], 'all');
    expect(html).toContain('ข้อมูลน้อย');
    expect(html).toContain('66.67');
    expect(html).toContain('n=15');
  });
});

describe('renderProfiles', () => {
  const prof = {
    period: 'all',
    success_n: 40,
    non_success_n: 35,
    little_data: false,
    rows: [
      {
        key: 'adx',
        kind: 'indicator',
        success: { n: 40, min: 20, p10: 22, p25: 25, median: 28, mean: 27, p75: 30, p90: 33, pass_rate: null },
        non_success: { n: 35, min: 15, p10: 18, p25: 20, median: 21, mean: 21, p75: 23, p90: 25, pass_rate: null },
        deltas: { median: 7, mean: 6, pass_rate: null },
        little_data: false,
      },
      {
        key: 'c5_adx',
        kind: 'checklist',
        success: { n: 40, p10: 1, p90: 1, median: 1, mean: 1, pass_rate: 80 },
        non_success: { n: 35, p10: 0, p90: 1, median: 0, mean: 0.4, pass_rate: 40 },
        deltas: { median: 1, mean: 0.6, pass_rate: 40 },
        little_data: false,
      },
    ],
  };
  it('แสดงแถบ p10-p90 success/fail + ค่า delta และข้อมูลน้อย', () => {
    const html = renderProfiles(prof);
    expect(html).toContain('ADX (14)');
    expect(html).toContain('Δ +7.00');
    expect(html).toContain('lab-range-line');
    expect(html).toContain('5. ADX ≥ 20');
    const little = renderProfiles({ ...prof, little_data: true, rows: [] });
    expect(little).toContain('fp-state');
  });
});

describe('renderEventRow / renderEventDetail', () => {
  const ev = {
    id: 7,
    symbol: 'frxNZDUSD',
    tf: 'M5',
    event_type: 'retest_hold_long',
    direction: 'CALL',
    bar_time_utc: '2026-12-16T00:00:00+00:00',
    session: 'Asia',
    reference_price: 0.53575,
    ema200: 0.53584,
    atr: 0.0003,
    label: 'success',
    status: 'resolved',
    params_version: 'ema200_lab_v1',
    profile_fit: { sufficient: true, label: '12/20 อยู่ในช่วงปกติของเหตุการณ์ที่สำเร็จ' },
  };
  it('แถวรายการมี 6 คอลัมน์ตามสเปก', () => {
    const html = renderEventRow(ev);
    expect(html).toContain('Retest Hold Long');
    expect(html).toContain('สำเร็จ');
    expect(html).toContain('12/20 อยู่ในช่วงปกติ');
    expect(html).toContain('NZDUSD');
  });
  it('รายละเอียดแสดงผลตามกรอบเวลา + checklist', () => {
    const html = renderEventDetail({
      event: ev,
      outcomes: [{ horizon: 20, mfe_atr: 1.1, mae_atr: 0.4, close_ret_atr: 0.7, reclaimed: 0, bars_to_reclaim: null, first_touch: '+1R_first' }],
      features: [
        { key: 'c5_adx', kind: 'checklist', passed: 1, value: 1, note: 'ADX>=20' },
        { key: 'adx', kind: 'indicator', passed: null, value: 27.3, threshold: 20, note: null },
      ],
      profile_fit: ev.profile_fit,
    });
    expect(html).toContain('H20');
    expect(html).toContain('+1R_first');
    expect(html).toContain('5. ADX ≥ 20');
    expect(html).toContain('ADX (14)');
  });
  it('รายละเอียดแสดง horizon_min / option / close_price เมื่อมีข้อมูล v2', () => {
    const html = renderEventDetail({
      event: ev,
      outcomes: [
        {
          horizon: 6,
          horizon_min: 30,
          close_price: 0.5361,
          direction_win: 1,
          mfe_atr: 1.1,
          mae_atr: 0.4,
          close_ret_atr: 0.7,
          reclaimed: 0,
          bars_to_reclaim: null,
          first_touch: '+1R_first',
        },
      ],
      features: [],
      profile_fit: ev.profile_fit,
    });
    expect(html).toContain('H6 · 30 นาที');
    expect(html).toContain('Option');
    expect(html).toContain('ถูกทาง');
    expect(html).toContain('0.53610');
  });
});

describe('renderHorizons + renderRescue (เวลาถือ)', () => {
  const data = {
    period: 'all',
    rows: [
      {
        tf: 'M5',
        event_type: 'retest_hold_long',
        period: 'all',
        horizon: 1,
        horizon_min: 5,
        is_primary: false,
        n: 40,
        forex_wins: 20,
        forex_rate: 50,
        forex_baseline_rate: 48,
        forex_edge_vs_baseline: 2,
        option_wins: 22,
        option_n: 40,
        option_rate: 55,
        option_baseline_rate: 50,
        option_edge_vs_baseline: 5,
        mean_mfe_atr: 1.2,
        mean_mae_atr: 0.6,
        little_data: false,
      },
      {
        tf: 'M5',
        event_type: 'retest_hold_long',
        period: 'all',
        horizon: 6,
        horizon_min: 30,
        is_primary: true,
        n: 40,
        forex_wins: 12,
        forex_rate: 30,
        forex_baseline_rate: 48,
        forex_edge_vs_baseline: -18,
        option_wins: 18,
        option_n: 40,
        option_rate: 45,
        option_baseline_rate: 50,
        option_edge_vs_baseline: -5,
        mean_mfe_atr: 1.5,
        mean_mae_atr: 1.1,
        little_data: false,
      },
    ],
    rescue: [
      {
        tf: 'M5',
        event_type: 'retest_hold_long',
        period: 'all',
        primary_horizon: 6,
        primary_horizon_min: 30,
        n: 40,
        primary_forex_wins: 12,
        primary_forex_fail: 10,
        primary_forex_timeout: 18,
        primary_option_wins: 18,
        primary_option_losses: 20,
        shorter: [
          {
            horizon: 1,
            horizon_min: 5,
            forex_n: 10,
            forex_rescued: 6,
            forex_rescue_pct: 60,
            option_n: 20,
            option_rescued: 15,
            option_rescue_pct: 75,
          },
        ],
      },
    ],
  };
  it('ตาราง horizon แสดง primary + option/forex + Δ', () => {
    const html = renderHorizons(data, 'all');
    expect(html).toContain('5 นาที');
    expect(html).toContain('30 นาที');
    expect(html).toContain('หลัก');
    expect(html).toContain('55.00%');
    expect(html).toContain('+5.00');
    expect(html).toContain('lab-hz-primary');
  });
  it('rescue แสดงว่าถ้าหลักแพ้แล้วถือสั้นกว่าชนะเท่าไหร่', () => {
    const html = renderRescue(data, 'all');
    expect(html).toContain('หลัก 30 นาที');
    expect(html).toContain('FAIL 10');
    expect(html).toContain('ถือ 5 น. ชนะ 6/10 (60%)');
    expect(html).toContain('ถือ 5 น. ถูกทิศ 15/20 (75%)');
  });
  it('period train/test กรองแถวตาม period', () => {
    expect(renderHorizons({ rows: data.rows, rescue: [] }, 'test')).toContain('fp-state');
  });
});

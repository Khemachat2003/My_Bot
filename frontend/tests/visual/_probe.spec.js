// _probe.spec.js — วัดตำแหน่ง canvas ของกราฟหลักระหว่าง session (หาสาเหตุ A/B ของ overview screenshot)
import { test, expect } from '@playwright/test';
import { writeFileSync } from 'node:fs';

const FIXED_NOW = new Date('2026-10-02T10:30:00Z');

test('probe canvas rect', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.clock.setFixedTime(FIXED_NOW);
  await page.route(/^https?:\/\/(fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.jsdelivr\.net)\//, (r) =>
    r.fulfill({ status: 200, contentType: 'text/css', body: '' }));
  await page.goto('/');
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(1500);
  const info = await page.evaluate(() => {
    const rects = {};
    for (const sel of ['#candleChart', '#lwWrap', '#chartLegendBar', '.chart-toolbar', '#volChart']) {
      const el = document.querySelector(sel);
      if (el) rects[sel] = el.getBoundingClientRect().toJSON();
    }
    return {
      rects,
      fonts: document.fonts.status,
      loaded: [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family + ' ' + f.weight).slice(0, 8),
    };
  });
  await page.screenshot({ path: 'probe-out/probe.png' });
  writeFileSync(`probe-out/probe-${Date.now()}.json`, JSON.stringify(info, null, 1));
});

// Phase 2.3: หลัง mask canvas ใน dashboard.spec — probe นี้รับหน้าที่ยืนยันว่า "กราฟวาดข้อมูลจริง"
// (canvas ไม่ว่าง + legend มีค่าราคา + pane RSI/ADX มี canvas) แทนการ pixel-compare ที่เป็นไปไม่ได้
test('probe chart painted content', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.clock.setFixedTime(FIXED_NOW);
  await page.route(/^https?:\/\/(fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.jsdelivr\.net)\//, (r) =>
    r.fulfill({ status: 200, contentType: 'text/css', body: '' }));
  await page.goto('/');
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(1500);
  const painted = await page.evaluate(() => {
    const sample = (cv) => {
      if (!cv) return null;
      const ctx = cv.getContext('2d');
      if (!ctx) return null;
      const colors = new Set();
      for (let i = 0; i < 80; i++) {
        const x = Math.floor((i * 97 + 13) % cv.width);
        const y = Math.floor((i * 53 + 7) % cv.height);
        const d = ctx.getImageData(x, y, 1, 1).data;
        colors.add(`${d[0]},${d[1]},${d[2]},${d[3]}`);
      }
      return colors.size;
    };
    const main = document.querySelector('#candleChart canvas');
    const rsi = document.querySelector('#rsiChart canvas');
    const adx = document.querySelector('#adxChart canvas');
    const legend = (document.getElementById('chartLegendBar')?.textContent || '').trim();
    return {
      mainColors: sample(main),
      rsiColors: sample(rsi),
      adxColors: sample(adx),
      legendHasDigits: /\d/.test(legend),
      legendSample: legend.slice(0, 80),
    };
  });
  // กราฟหลักต้องมีหลายสี (= วาดแท่งเทียน/เส้น ไม่ใช่ผืนเปล่า) · RSI/ADX วาดเช่นกัน · legend มีเลขราคา
  expect(painted.mainColors, 'main chart must be painted').toBeGreaterThan(1);
  expect(painted.rsiColors, 'RSI pane must be painted').toBeGreaterThan(1);
  expect(painted.adxColors, 'ADX pane must be painted').toBeGreaterThan(1);
  expect(painted.legendHasDigits, 'legend must show price digits').toBe(true);
});

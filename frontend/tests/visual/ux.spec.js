// ux.spec.js — redesign core interaction/layout checks (ไม่ใช้ screenshot baseline)
import { expect, test } from '@playwright/test';

async function prepareDashboard(page, tabs) {
  await page.goto('/');
  await page.waitForSelector('#candleChart canvas', { timeout: 20000 });
  await page.waitForTimeout(600);
  for (const tab of tabs) {
    await page.locator(`.nav-item[data-tab="${tab}"]:visible`).first().click();
    await page.waitForSelector(`#tab-${tab}`, { state: 'visible' });
    await page.waitForTimeout(250);
  }
}

const MOBILE_WIDTHS = [360, 390, 430];

for (const width of MOBILE_WIDTHS) {
  test(`mobile shell ${width}px — hero/nav/status/no-horizontal-scroll`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await prepareDashboard(page, ['overview']);

    await expect(page.locator('.price-hero')).toBeVisible();
    const heroBox = await page.locator('.price-hero').boundingBox();
    expect(heroBox?.height || 0).toBeGreaterThan(45);
    await expect(page.locator('#tickerPrice')).not.toHaveText(/^\s*[–-]\s*$/);

    await expect(page.locator('.bottom-nav .bn-item')).toHaveCount(4);
    const navBox = await page.locator('.bottom-nav .bn-item').first().boundingBox();
    expect(navBox?.height || 0).toBeGreaterThanOrEqual(44);

    const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(horizontalOverflow).toBeLessThanOrEqual(1);

    const summaryBox = await page.locator('#sigSummary').boundingBox();
    const wrapBox = await page.locator('#lwWrap').boundingBox();
    expect(summaryBox).toBeTruthy();
    expect(wrapBox).toBeTruthy();
    expect(summaryBox.y).toBeGreaterThanOrEqual(wrapBox.y + wrapBox.height - 1);

    await page.locator('#statusTrigger').click();
    await expect(page.locator('#statusPop')).toBeVisible();
    await expect(page.locator('#statusConn')).toHaveText(/LIVE|STALE|OFFLINE/);
  });
}

test('tablet shell 768px — no horizontal scroll, hero and chart usable', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await prepareDashboard(page, ['overview']);
  await expect(page.locator('.price-hero')).toBeVisible();
  await expect(page.locator('#candleChart canvas').first()).toBeVisible();
  const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(horizontalOverflow).toBeLessThanOrEqual(1);
});

test('desktop shell — 3 zones, hero, status popover', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await prepareDashboard(page, ['overview']);
  await expect(page.locator('.price-hero')).toBeVisible();
  await expect(page.locator('.wlist')).toBeVisible();
  await expect(page.locator('.side-col')).toBeVisible();
  await expect(page.locator('#statusTrigger')).toBeVisible();
  await expect(page.locator('.statusbar')).toHaveCount(0);
  await page.locator('#statusTrigger').click();
  await expect(page.locator('#statusPop')).toBeVisible();
});

test('internal style guide — tokens/components/accordion render', async ({ page }) => {
  await page.goto('/static/dist/styleguide.html');
  await expect(page.locator('.fp-panel').first()).toBeVisible();
  await expect(page.locator('.fp-badge.bull')).toContainText('BUY');
  await page.locator('[data-accordion-head]').click();
  await expect(page.locator('[data-accordion].open .fp-state')).toBeVisible();
});

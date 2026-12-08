import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ trace: 'off' });

async function expectNoHorizontalOverflow(page: Page) {
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scrollWidth).toBeLessThanOrEqual(innerWidth);
}

test('1024×768 keeps a wide workspace without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '市場總覽' })).toBeVisible();

  const bounds = await page.locator('.workspace').boundingBox();
  expect(bounds?.width).toBeGreaterThan(750);
  await expectNoHorizontalOverflow(page);
});

test('390×844 fits the workspace with or without the assistant, and Escape closes it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '市場總覽' })).toBeVisible();

  const toggle = page.getByRole('button', { name: '查詢助手', exact: true });
  const drawer = page.getByRole('complementary', { name: '聊天助手' });
  await expect(drawer).toBeHidden();
  await expectNoHorizontalOverflow(page);

  await toggle.click();
  await expect(drawer).toBeVisible();
  const drawerBox = await drawer.boundingBox();
  expect(drawerBox?.x).toBeGreaterThanOrEqual(0);
  expect((drawerBox?.x ?? 0) + (drawerBox?.width ?? 0)).toBeLessThanOrEqual(390);
  await expectNoHorizontalOverflow(page);

  await page.keyboard.press('Escape');
  await expect(drawer).toBeHidden();
  await expect(toggle).toHaveAttribute('aria-pressed', 'false');
});

test('the theme defaults to dark and keeps light mode after a reload', async ({ page }) => {
  await page.goto('/');
  const html = page.locator('html');
  await expect(html).toHaveAttribute('data-theme', 'dark');
  expect(await page.evaluate(() => localStorage.getItem('gabfin-theme'))).toBeNull();

  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  await expect(html).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(html).toHaveAttribute('data-theme', 'light');
});

test('body text is 14px, key UI text is at least 12px, and neither theme uses gradients', async ({ page }) => {
  await page.goto('/#stock/AAPL');
  await page.getByText('檢視 K 線明細（最近 10 根）', { exact: true }).click();
  await expect(page.locator('.chart-data').getByRole('cell').first()).toBeVisible();
  await expect(page.locator('body')).toHaveCSS('font-size', '14px');

  for (const selector of ['.nav-label', '.bbo-side-label', 'footer span', '.chart-data th', '.chart-data td', 'button']) {
    const sizes = await page.locator(selector).evaluateAll((elements) =>
      elements.filter((element) => element.getClientRects().length > 0)
        .map((element) => Number.parseFloat(getComputedStyle(element).fontSize)),
    );
    expect(sizes.length, selector).toBeGreaterThan(0);
    expect(Math.min(...sizes), selector).toBeGreaterThanOrEqual(12);
  }

  for (const theme of ['dark', 'light']) {
    const toggle = page.getByRole('button', { name: '切換淺色／深色主題' });
    if (theme === 'light') await toggle.click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);

    const gradients = await page.evaluate(() => {
      const pattern = /gradient\(/i;
      const sheets = [...document.styleSheets, ...document.adoptedStyleSheets];
      const rules = sheets.flatMap((sheet) => Array.from(sheet.cssRules, (rule) => rule.cssText));
      const computed = Array.from(document.querySelectorAll('*')).flatMap((element) =>
        ['', '::before', '::after'].flatMap((pseudo) => {
          const style = getComputedStyle(element, pseudo || null);
          return Array.from(style)
            .map((property) => style.getPropertyValue(property))
            .filter((value) => pattern.test(value));
        }),
      );
      return { rules: rules.filter((rule) => pattern.test(rule)), computed };
    });
    expect(gradients, theme).toEqual({ rules: [], computed: [] });
  }
});

test('typing in the top search keeps the current workspace until Enter', async ({ page }) => {
  for (const [hash, tab, heading] of [
    ['#account', '帳戶與委託', '帳戶與委託'],
    ['#options', '期權鏈', '期權研究'],
    ['#stock/AAPL', '個股行情', '個股行情'],
  ]) {
    await page.goto('/' + hash);
    const nav = page.getByRole('button', { name: tab, exact: true });
    const view = page.getByRole('heading', { name: heading, exact: true });
    await expect(nav).toHaveAttribute('aria-current', 'page');
    await expect(view).toBeVisible();

    const search = page.getByRole('searchbox', { name: '搜尋示範股票' });
    await search.clear();
    await search.pressSequentially('msft');
    await expect(search).toHaveValue('msft');
    expect(new URL(page.url()).hash).toBe(hash);
    await expect(nav).toHaveAttribute('aria-current', 'page');
    await expect(view).toBeVisible();

    await search.press('Enter');
    await expect(page).toHaveURL(/#stock\/MSFT$/);
    await expect(page.getByTestId('selected-symbol')).toHaveText('MSFT');
  }
});

test('account, options, and research navigation keep the active tab across reloads', async ({ page }) => {
  await page.goto('/');
  const researchHash = /#research(?:\/[^/]+)?$/;
  for (const [name, hash, heading] of [
    ['帳戶與委託', /#account$/, '帳戶與委託'],
    ['期權鏈', /#options$/, '期權研究'],
    ['研究報告', researchHash, '研究中心'],
  ] as const) {
    const tab = page.getByRole('button', { name, exact: true });
    const view = page.getByRole('heading', { name: heading, exact: true });
    await tab.click();
    await expect(page).toHaveURL(hash);
    await expect(tab).toHaveAttribute('aria-current', 'page');
    await expect(view).toBeVisible();

    const beforeReload = page.url();
    await page.reload();
    await expect(page).toHaveURL(beforeReload);
    await expect(tab).toHaveAttribute('aria-current', 'page');
    await expect(view).toBeVisible();
  }
});

test.describe('paired server mode', () => {
  test.use({ ignoreHTTPSErrors: true });

  test('returning to a visible page preserves the paired session and draft text', async ({ page, market }) => {
    await page.goto(market.origin);
    const { code } = await market.command('pair');
    await page.getByLabel('配對碼', { exact: true }).fill(String(code));
    await page.getByRole('button', { name: '配對登入', exact: true }).click();

    const logout = page.getByRole('button', { name: '登出', exact: true });
    await expect(logout).toBeVisible();
    await expect(page.getByRole('combobox', { name: '資料模式' })).toHaveValue('server');

    const candidates = page.locator('#candidate-symbols');
    const candidateDraft = 'AAPL\nMSFT';
    await candidates.fill(candidateDraft);
    await page.getByRole('button', { name: '查詢助手', exact: true }).click();
    const chat = page.locator('#chat-message');
    const chatDraft = '幫我查看 AAPL 的最新研究';
    await chat.fill(chatDraft);

    const sessionCheck = page.waitForResponse(
      (response) => new URL(response.url()).pathname === '/session' &&
        response.request().method() === 'GET',
    );
    await page.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
      document.dispatchEvent(new Event('visibilitychange'));
    });
    const response = await sessionCheck;
    expect(response.status()).toBe(200);
    await page.evaluate(() => new Promise<void>((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    }));

    await expect(logout).toBeVisible();
    await expect(page.getByRole('heading', { name: '登入行情工作台' })).toBeHidden();
    await expect(candidates).toHaveValue(candidateDraft);
    await expect(chat).toHaveValue(chatDraft);
  });
});

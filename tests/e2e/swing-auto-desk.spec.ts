import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';
import {
  DEMO_CUSTOM_STRATEGIES,
  DEMO_SWING_CONFIG,
  DEMO_SWING_JOURNAL,
  DEMO_SWING_POSITIONS,
  DEMO_SWING_PROPOSALS,
  DEMO_SWING_STATUS,
} from '../../apps/desk-web/src/features/swing/demo-data';

test.use({ ignoreHTTPSErrors: true, trace: 'off' });

async function expectNoHorizontalOverflow(page: Page) {
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scrollWidth).toBeLessThanOrEqual(innerWidth);
}

test('Auto-Trading Console exposes V3 metrics, three strategy states, and keyboard evidence inspection', async ({ page }) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto('/');

  // Navigate via sidebar button to #swing
  await page.getByTestId('nav-swing').click();
  await expect(page.getByTestId('auto-trade-desk')).toBeVisible();
  const bfBadge = page.getByTestId('bf-monogram-badge');
  await expect(bfBadge).toBeVisible();
  await expect(bfBadge.locator('path[d="M40.5 46.5 V19.7 H50.8"]')).toHaveCount(1);
  await expect(page.getByRole('heading', { name: '自動交易控制台' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '即時成交價', exact: true })).toBeVisible();
  await expect(page.getByTestId('proposal-row-NVDA').getByRole('cell', { name: '$142.68', exact: true })).toBeVisible();
  const desktopQueue = page.getByRole('region', { name: '預規劃買入隊列' });
  await expect(desktopQueue.locator('table')).toHaveCSS('font-variant-numeric', 'tabular-nums');
  expect(await desktopQueue.evaluate((el) => el.querySelector('table')!.offsetWidth)).toBeGreaterThan(850);

  // Verify display-only sector wording & Total Open Risk metric
  await expect(page.getByText('純風險顯示不擋單')).toBeVisible();
  await expect(page.getByText('組合總止損風險', { exact: true })).toBeVisible();
  await expect(page.getByText('總權益與可用買力', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '純量化快掃', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '完整盤前掃描', exact: true })).toBeVisible();

  // Verify execution modes and expand the strategy list.
  await expect(page.getByTestId('mode-full-auto')).toContainText('全自動交易');
  await expect(page.getByTestId('mode-semi-auto')).toContainText('半人工操作');

  const builtInIds = [
    'rsi2_trend_pullback',
    'avwap_bear_trap_swing',
    'donchian_trend_atr',
    'stage2_vcp_breakout',
    'qullamaggie_flag_breakout',
    'dual_momentum_rotation',
  ];
  await expect(page.getByTestId('swing-strategy-switches')).toBeHidden();
  await page.getByTestId('swing-strategy-summary').click();
  for (const id of builtInIds) {
    await expect(page.getByTestId(`strat-toggle-${id}`)).toBeVisible();
  }
  const vcpToggle = page.getByTestId('strat-toggle-stage2_vcp_breakout');
  await expect(vcpToggle).toHaveValue('off');
  await vcpToggle.selectOption('research_only');
  await expect(vcpToggle).toHaveValue('research_only');
  await vcpToggle.selectOption('armed');
  await expect(vcpToggle).toHaveValue('armed');

  // Switch to 半人工操作 -> approve button appears on NVDA -> approve flips to waiting_trigger
  await page.getByTestId('mode-semi-auto').click();
  await expect(page.getByTestId('approve-NVDA')).toBeVisible();
  await page.getByTestId('approve-NVDA').click();
  await expect(page.getByTestId('approve-NVDA')).toBeHidden();

  // Verify plain-Chinese verdicts and 0-10 scorecard selection
  await expect(page.getByTestId('scorecard-moment')).toBeHidden();
  const nvdaEvidence = page.getByTestId('proposal-row-NVDA').getByRole('button', { name: 'NVDA', exact: true });
  await nvdaEvidence.focus();
  await nvdaEvidence.press('Enter');
  await expect(page.getByTestId('scorecard-moment')).toContainText('8.4');
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('scorecard-moment')).toContainText('6.6');
  await expect(page.getByTestId('scorecard-moment')).toContainText('買入 · 半倉');
  await expect(page.getByRole('heading', { name: '價位階梯' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '倉位公式' })).toBeVisible();
  await page.keyboard.press('ArrowUp');
  await expect(page.getByTestId('scorecard-moment')).toContainText('8.4');
  await page.keyboard.press('x');
  await expect(page.getByTestId('scorecard-moment')).toBeHidden();
  await expect(nvdaEvidence).toBeFocused();

  // Tab 2: Active Positions & Isolated External Holdings
  await page.getByTestId('swing-tab-positions').click();
  await expect(page.getByRole('columnheader', { name: '執行策略', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '現價', exact: true })).toBeVisible();
  await expect(page.getByText('券商 GTC 保護停損', { exact: true })).toBeVisible();
  await expect(page.getByText('LLY', { exact: true })).toBeVisible();

  const customToggle = page.getByTestId('strat-toggle-custom-my_ema21_pullback');
  await expect(customToggle).toBeVisible();
  await customToggle.selectOption('research_only');
  await expect(customToggle).toHaveValue('research_only');

  // Tab 3: Daily Journal & Counterfactuals
  await page.getByTestId('swing-tab-journal').click();
  await expect(page.getByText('AI 攔截避損率')).toBeVisible();
  await expect(page.getByText('83.33%')).toBeVisible();

  // 2-step Panic Flatten modal requires typing exact 'FLAT'
  await page.getByTestId('swing-panic-btn').click();
  const submitPanic = page.getByTestId('panic-confirm-submit');
  await expect(submitPanic).toBeDisabled();
  await page.getByTestId('panic-confirm-input').fill('NOPE');
  await expect(submitPanic).toBeDisabled();
  await page.getByTestId('panic-confirm-input').fill('FLAT');
  await expect(submitPanic).toBeEnabled();
  await submitPanic.click();
  await expect(page.getByTestId('swing-unlock-btn')).toBeVisible();

  expect(pageErrors).toEqual([]);
  await expectNoHorizontalOverflow(page);
});

test('Auto-Trading Console links to the shared Strategy Studio', async ({ page }) => {
  await page.goto('/#swing');
  const handoff = page.getByTestId('swing-strategy-studio-link');
  await expect(handoff).toHaveAttribute('href', '#strategies');
  await expect(page.getByTestId('toggle-custom-editor')).toHaveCount(0);
  await handoff.click();
  await expect(page).toHaveURL(/#strategies$/);
  await expect(page.getByTestId('strategy-studio')).toBeVisible();
});

test('paired console sends three-state and scan-mode contracts and refreshes executor status', async ({ page, market }) => {
  let statusCalls = 0;
  let failJournal = false;
  let config = DEMO_SWING_CONFIG;
  const [firstPosition, ...otherPositions] = DEMO_SWING_POSITIONS.system_positions;
  const waitingProposals = {
    ...DEMO_SWING_PROPOSALS,
    proposals: DEMO_SWING_PROPOSALS.proposals.map((row) =>
      row.symbol === 'NVDA' ? { ...row, execution_status: 'waiting_manual' } : row),
  };
  const scans: unknown[] = [];
  const updates: unknown[] = [];
  await page.clock.install();
  await page.route('**/v1/swing/**', async (route) => {
    const request = route.request();
    const endpoint = new URL(request.url()).pathname.split('/').at(-1);
    switch (endpoint) {
      case 'config':
        if (request.method() === 'PUT') {
          const update = request.postDataJSON();
          updates.push(update);
          config = {
            ...config,
            built_in_strategies: config.built_in_strategies.map((row) => ({
              ...row, mode: update.strategy_states?.[row.id] ?? row.mode,
            })),
          };
        }
        return route.fulfill({ json: config });
      case 'status':
        statusCalls++;
        return route.fulfill({ json: {
          ...DEMO_SWING_STATUS, controls_connected: true, paused: statusCalls > 1,
          as_of: statusCalls > 1 ? '2026-12-11T14:43:00Z' : DEMO_SWING_STATUS.as_of,
          equity_source: statusCalls > 1 ? 'fallback' : 'broker_observation',
          equity_quality: statusCalls > 1 ? 'unavailable' : 'fresh',
          equity: statusCalls > 1 ? '100000.00' : DEMO_SWING_STATUS.equity_usd,
          system_positions: [
            { ...firstPosition, qty: statusCalls > 1 ? '42' : firstPosition.qty, principal_risk_usd: '0', mtm_risk_usd: '450' },
            ...otherPositions,
          ],
        } });
      case 'positions':
        return route.fulfill({ json: DEMO_SWING_POSITIONS });
      case 'proposals':
        return route.fulfill({ json: waitingProposals });
      case 'journal':
        if (failJournal) return route.fulfill({ status: 503, json: { detail: 'fixture journal unavailable' } });
        return route.fulfill({ json: DEMO_SWING_JOURNAL });
      case 'custom-strategies':
        return route.fulfill({ json: { strategies: DEMO_CUSTOM_STRATEGIES } });
      case 'scan':
        scans.push(request.postDataJSON());
        return route.fulfill({ json: { scan: DEMO_SWING_STATUS.latest_scan, proposals: [] } });
      default:
        return route.abort();
    }
  });
  await page.goto(market.origin);
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await page.getByTestId('nav-swing').click();
  await expect(page.getByText('運行中', { exact: true })).toBeVisible();
  await page.clock.fastForward(15_001);
  await expect(page.getByText('已暫停新單', { exact: true })).toBeVisible();
  const pulseTime = page.locator('.swing-desk .metric time');
  await expect(pulseTime).toHaveText('2026-12-11 09:43 ET');
  await page.getByTestId('timezone-toggle').click();
  await expect(pulseTime).toHaveText('2026-12-11 22:43 HKT');
  await expect(page.getByText('帳戶資料不可用', { exact: true })).toBeVisible();
  await expect(page.getByText('$100,000', { exact: true })).toHaveCount(0);
  await expect(page.locator('.metric').filter({ hasText: '組合總止損風險' })).not.toContainText('1.50%');

  await page.getByTestId('swing-strategy-summary').click();
  await expect(page.getByTestId('approve-NVDA')).toBeEnabled();
  const rsi = page.getByTestId('strat-toggle-rsi2_trend_pullback');
  await rsi.selectOption('research_only');
  await expect(rsi).toHaveValue('research_only');
  await expect(page.getByTestId('approve-NVDA')).toBeDisabled();
  await expect(page.getByTestId('reject-NVDA')).toBeEnabled();
  expect(updates).toEqual([{ strategy_states: { rsi2_trend_pullback: 'research_only' } }]);
  await page.getByRole('button', { name: '純量化快掃', exact: true }).click();
  await page.getByRole('button', { name: '完整盤前掃描', exact: true }).click();
  await expect.poll(() => scans).toEqual([{ mode: 'quant_only' }, { mode: 'full_premarket' }]);
  await page.getByTestId('swing-tab-positions').click();
  const positions = page.getByRole('region', { name: '系統活躍持倉', exact: true });
  await expect(positions.getByRole('columnheader', { name: '本金風險', exact: true })).toBeVisible();
  await expect(positions.getByRole('columnheader', { name: '淨值風險', exact: true })).toBeVisible();
  await expect(positions.getByRole('cell', { name: '42', exact: true })).toBeVisible();
  failJournal = true;
  await page.reload();
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  await expect(page.getByRole('alert')).toContainText('fixture journal unavailable');
  await expect(page.getByText('已暫停新單', { exact: true })).toBeVisible();
  await page.getByTestId('swing-tab-positions').click();
  await expect(positions.getByRole('cell', { name: '42', exact: true })).toBeVisible();
  await expect(page.getByText('LLY', { exact: true })).toBeVisible();
});

test('Auto-Trading Console honors >=12px fonts, zero gradients in dark/light themes, and 390px mobile layout', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#swing');
  await expect(page.getByTestId('auto-trade-desk')).toBeVisible();
  await expectNoHorizontalOverflow(page);

  // Every visible text element inside .swing-desk must be >= 12px and have zero CSS gradients
  for (const theme of ['dark', 'light']) {
    if (theme === 'light') {
      await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
    }
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);

    await page.getByTestId('swing-tab-queue').click();
    for (const [tab, label] of [['queue', '預規劃買入隊列'], ['positions', '系統活躍持倉']]) {
      await page.getByTestId(`swing-tab-${tab}`).click();
      const table = page.getByRole('region', { name: label, exact: true });
      await expect(table).toBeVisible();
      expect(await table.evaluate((el) => {
        el.scrollLeft = 100;
        return el.scrollLeft;
      })).toBeGreaterThan(0);
      await expectNoHorizontalOverflow(page);
    }
    await expect(page.getByTestId('swing-strategy-studio-link')).toBeVisible();
    await expectNoHorizontalOverflow(page);

    const audit = await page.locator('.swing-desk').evaluate((root) => {
      const nodes = [root, ...Array.from(root.querySelectorAll('*'))];
      let minFont = 999;
      let minFontTag = '';
      const gradientHits: string[] = [];
      for (const el of nodes) {
        if (el.getClientRects().length === 0) continue;
        const cs = getComputedStyle(el);
        const fs = Number.parseFloat(cs.fontSize);
        if (Number.isFinite(fs) && fs > 0 && fs < minFont) {
          minFont = fs;
          minFontTag = `${el.tagName}.${el.className}`;
        }
        if (cs.backgroundImage && cs.backgroundImage !== 'none' && cs.backgroundImage.includes('gradient')) {
          gradientHits.push(`${el.tagName}.${el.className}: ${cs.backgroundImage}`);
        }
      }
      return { minFont, minFontTag, gradientHits };
    });

    expect(audit.minFont, `theme=${theme} smallest=${audit.minFontTag}`).toBeGreaterThanOrEqual(12);
    expect(audit.gradientHits, `theme=${theme} gradients`).toEqual([]);

    await page.getByTestId('swing-tab-queue').click();
    await page.getByTestId('proposal-row-NVDA').getByRole('button', { name: 'NVDA', exact: true }).click();
    const drawer = page.getByTestId('scorecard-moment');
    await expect(drawer).toBeVisible();
    expect(await drawer.evaluate((el) => el.scrollWidth)).toBeLessThanOrEqual(390);
    await expectNoHorizontalOverflow(page);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
  }
});

test('paired console hides non-today proposals by default and marks them Historical / Expired when toggled', async ({ page, market }) => {
  const historicalRow = {
    ...DEMO_SWING_PROPOSALS.proposals[0],
    proposal_id: '2026-12-10:COST:rsi2_trend_pullback',
    trading_day: '2026-12-10',
    symbol: 'COST',
    execution_status: 'waiting_manual' as const,
  };
  await page.route('**/v1/swing/**', async (route) => {
    const endpoint = new URL(route.request().url()).pathname.split('/').at(-1);
    switch (endpoint) {
      case 'config':
        return route.fulfill({ json: DEMO_SWING_CONFIG });
      case 'status':
        return route.fulfill({
          json: {
            ...DEMO_SWING_STATUS,
            controls_connected: true,
            auto_scan: {
              enabled: true,
              schedule_et: '08:45-09:20 ET',
              last_trading_day: DEMO_SWING_STATUS.trading_day,
              last_status: 'completed',
            },
          },
        });
      case 'positions':
        return route.fulfill({ json: DEMO_SWING_POSITIONS });
      case 'proposals':
        return route.fulfill({
          json: {
            ...DEMO_SWING_PROPOSALS,
            historical_count: 1,
            proposals: [...DEMO_SWING_PROPOSALS.proposals, historicalRow],
          },
        });
      case 'journal':
        return route.fulfill({ json: DEMO_SWING_JOURNAL });
      case 'custom-strategies':
        return route.fulfill({ json: { strategies: DEMO_CUSTOM_STRATEGIES } });
      default:
        return route.abort();
    }
  });
  await page.goto(market.origin);
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await page.getByTestId('nav-swing').click();

  await expect(page.getByTestId('swing-auto-scan-status')).toContainText('今日已完成');
  await expect(page.getByTestId('proposal-row-NVDA')).toBeVisible();
  await expect(page.getByTestId('proposal-row-COST')).toHaveCount(0);

  const toggle = page.getByTestId('toggle-historical-proposals');
  await expect(toggle).toContainText('顯示歷史／已過期 (1)');
  await toggle.click();
  await expect(page.getByTestId('proposal-row-COST')).toBeVisible();
  await expect(page.getByTestId('proposal-row-COST')).toContainText('歷史／已過期');
  await expect(page.getByTestId('approve-COST')).toHaveCount(0);
});

test('Auto-Trading Console renders pure English in EN mode and localized Chinese sectors in ZH-HK mode', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto('/#swing');
  await expect(page.getByTestId('auto-trade-desk')).toBeVisible();

  // In default ZH-HK mode, sectors in KPI and Positions are Traditional Chinese
  await expect(page.locator('.swing-desk')).toContainText('科技／半導體');
  await page.getByTestId('swing-tab-positions').click();
  await expect(page.locator('.swing-desk')).toContainText('醫療保健');
  await expect(page.locator('.swing-desk')).toContainText('金融');

  // Switch to EN mode -> ZERO CJK across Queue, Trade Evidence (NVDA, AMD, MU), Positions, and Journal
  await page.getByTestId('lang-toggle').click();
  await expect(page.getByRole('heading', { name: 'Auto-Trading Console' })).toBeVisible();
  await page.getByTestId('swing-tab-queue').click();

  const assertNoCjkInDesk = async (label: string) => {
    const cjk = await page.evaluate(() => {
      const text = document.body.innerText || '';
      return (text.match(/[^\n]*[\u4e00-\u9fff][^\n]*/g) ?? []).slice(0, 8);
    });
    expect(cjk, `Found CJK in EN mode at ${label}`).toEqual([]);
  };

  await assertNoCjkInDesk('Queue EN');
  for (const sym of ['NVDA', 'AMD', 'MU']) {
    await page.getByTestId(`proposal-row-${sym}`).getByRole('button', { name: sym, exact: true }).click();
    await expect(page.getByTestId('scorecard-moment')).toBeVisible();
    await assertNoCjkInDesk(`Trade Evidence ${sym} EN`);
    await page.keyboard.press('x');
    await expect(page.getByTestId('scorecard-moment')).toBeHidden();
  }
  await page.getByTestId('swing-tab-positions').click();
  await assertNoCjkInDesk('Positions EN');
  await page.getByTestId('swing-tab-journal').click();
  await assertNoCjkInDesk('Journal EN');
});

import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ ignoreHTTPSErrors: true, trace: 'off' });

async function login(
  page: Page,
  market: { origin: string; command: (action: string) => Promise<Record<string, unknown>> },
) {
  await page.goto(market.origin);
  const modeSelect = page.getByRole('combobox', { name: '資料模式' });
  if ((await modeSelect.inputValue()) !== 'server') {
    await modeSelect.selectOption('server');
  }
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByRole('button', { name: '登出', exact: true })).toBeVisible();
}

function mockPreMarketRadarPayload() {
  return {
    as_of: '2026-12-09',
    mode: 'local_first_windows',
    execution_authority: 'none',
    account_equity: '100000',
    risk_per_trade_pct: '0.01',
    holdout_cutoff: '2025-11-18',
    market_regime: {
      regime: 'RISK_ON',
      exposure_cap_pct: 70,
      degraded: false,
    },
    event_shield: {
      status: 'clear',
      blocked_entry: false,
      exit_due: false,
      next_event_date: '2026-12-16',
      next_event_kind: 'FOMC',
      trading_days_away: 5,
      upcoming_events: [{ date: '2026-12-16', kind: 'FOMC', trading_days_away: 5 }],
      coverage_start: '2025-01-01',
      coverage_end: '2026-12-31',
      reason: 'no_blocking_event',
    },
    spy_options_readiness: {
      direction: 'call',
      rv20_percentile: 22.5,
      reference_atm_mid: '6.80',
      reference_atm_source: 'research_preview',
      v1_budget_usd: '500',
      v1_qty: 0,
      v2_qty: 1,
      gates: [
        { id: 'direction', label: 'SPY 20d/60d Trend', passed: true, detail: 'CALL bias' },
        { id: 'rv20', label: 'RV20 Percentile', passed: true, detail: '22.5%' },
        { id: 'event_shield', label: 'CPI/FOMC Shield', passed: true, detail: 'Clear' },
        { id: 'sizing', label: 'Risk Budget Sizing', passed: false, detail: 'v1=0, v2=1' },
        { id: 'oms_lock', label: 'Task 7 Paper Lock', passed: false, detail: 'execution_authority=none' },
      ],
    },
    top_battle_plans: [
      {
        rank: 1,
        symbol: 'NVDA',
        as_of: '2026-12-09',
        setup_style: 'VCP Breakout',
        matched_strategies: ['jlaw_vcp'],
        composite_score: 92,
        close: '142.50',
        entry_trigger: 'Breakout above $144.00 pivot on >=1.5x rel vol',
        pivot_price: '144.00',
        structural_stop: '136.80',
        target_2r: '158.40',
        target_3r: '165.60',
        risk_pct_distance: '5.0',
        suggested_shares: 138,
        dollar_risk: '993.60',
        rs_vs_spy: '0.184',
        stage2_score: '8/8',
        vcp_tight: true,
        hazards: [],
        matched_playbook_cards: [{ id: 'pb-vcp', title: 'Tight VCP Pivot' }],
        advisory: true,
        execution_authority: 'none',
      },
      {
        rank: 2,
        symbol: 'AAPL',
        as_of: '2026-12-09',
        setup_style: 'EMA10 Pullback',
        matched_strategies: ['pullback_reclaim'],
        composite_score: 84,
        close: '210.00',
        entry_trigger: 'Reclaim $211.50 opening high above 10EMA',
        pivot_price: '211.50',
        structural_stop: '204.50',
        target_2r: '225.50',
        target_3r: '232.50',
        risk_pct_distance: '3.3',
        suggested_shares: 142,
        dollar_risk: '994.00',
        rs_vs_spy: '0.092',
        stage2_score: '7/8',
        vcp_tight: false,
        hazards: ['near_macro_event'],
        matched_playbook_cards: [{ id: 'pb-ema10', title: 'EMA10 Support' }],
        advisory: true,
        execution_authority: 'none',
      },
      {
        rank: 3,
        symbol: 'MSFT',
        as_of: '2026-12-09',
        setup_style: 'Tight Flag',
        matched_strategies: ['tight_flag'],
        composite_score: 79,
        close: '425.00',
        entry_trigger: 'Dry-volume inside day breakout above $428.00',
        pivot_price: '428.00',
        structural_stop: '416.00',
        target_2r: '452.00',
        target_3r: '464.00',
        risk_pct_distance: '2.8',
        suggested_shares: 83,
        dollar_risk: '996.00',
        rs_vs_spy: '0.061',
        stage2_score: '6/8',
        vcp_tight: true,
        hazards: [],
        matched_playbook_cards: [],
        advisory: true,
        execution_authority: 'none',
      },
    ],
    evaluated_count: 12,
    universe_alerts: [],
  };
}

async function assertLayoutInvariants(page: Page, label: string) {
  const result = await page.evaluate(() => {
    const scrollWidth = document.documentElement.scrollWidth;
    const innerWidth = window.innerWidth;

    let sub12pxCount = 0;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node: Node | null;
    while ((node = walker.nextNode())) {
      if (!node.textContent || !node.textContent.trim()) continue;
      const el = node.parentElement;
      if (!el || el.getClientRects().length === 0) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      if (el.classList.contains('sr-only')) continue;
      const fontSize = Number.parseFloat(style.fontSize);
      if (Number.isFinite(fontSize) && fontSize < 12) {
        sub12pxCount++;
      }
    }

    const pattern = /(?:linear|radial|conic)-gradient\(/i;
    const sheets = [...document.styleSheets, ...document.adoptedStyleSheets];
    const rules = sheets
      .flatMap((sheet) => {
        try {
          return Array.from(sheet.cssRules, (rule) => rule.cssText);
        } catch {
          return [];
        }
      })
      .filter((rule) => pattern.test(rule));

    return { scrollWidth, innerWidth, sub12pxCount, rules };
  });

  expect(result.scrollWidth, `${label} horizontal overflow`).toBeLessThanOrEqual(result.innerWidth);
  expect(result.sub12pxCount, `${label} sub-12px font`).toBe(0);
  expect(result.rules, `${label} CSS gradients`).toEqual([]);
}

test('Session 7/8 pre-market radar, interactive payoff SVG, portfolio budget and 20-day ledger render cleanly across dark/light desktop and 390px mobile', async ({
  page,
  market,
}) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.route('**/v1/strategies/radar*', (route) =>
    route.fulfill({ json: mockPreMarketRadarPayload() }),
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market);

  // Record console errors after pre-login /session 401 completes.
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  // 1. HomePage Pre-Market Radar + Event Shield + Top 3 Battle Plan (dark desktop)
  await expect(page.getByTestId('radar-exposure-cap')).toContainText('70%');
  await expect(page.getByTestId('home-event-shield')).toContainText('FOMC 2026-12-16');
  await expect(page.getByTestId('daily-top3-radar')).toBeVisible();
  await expect(page.getByTestId('radar-plan-NVDA')).toContainText('#1');
  await expect(page.getByTestId('radar-plan-AAPL')).toBeVisible();
  await expect(page.getByTestId('radar-plan-MSFT')).toBeVisible();
  await assertLayoutInvariants(page, 'home-desktop-dark');

  // Toggle light theme on HomePage and verify invariants
  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  await assertLayoutInvariants(page, 'home-desktop-light');
  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();

  // 2. OptionsWorkspace hitting LIVE /v1/options/analytics on fixture + payoff slider interaction
  await page.getByRole('button', { name: '期權鏈', exact: true }).click();
  await expect(page.getByTestId('options-event-shield')).toBeVisible();
  await expect(page.getByTestId('options-six-gates')).toContainText('DISABLED');
  await expect(page.getByTestId('options-six-gates')).toContainText('Unverified');
  const payoffPanel = page.getByTestId('options-payoff-visualizer');
  await expect(payoffPanel).toBeVisible();
  await expect(payoffPanel.locator('svg')).toBeVisible();
  const equitySlider = payoffPanel.locator('input[type="range"]').first();
  await equitySlider.fill('200000');
  await expect(payoffPanel).toContainText('200,000');
  await expect(payoffPanel).toContainText('v1 0.5% = 1');

  // Existing chain entitlement refusal still intact
  await page.getByRole('button', { name: '讀取期權鏈', exact: true }).click();
  await expect(page.getByText(/options_entitlement_not_verified/)).toBeVisible();
  await assertLayoutInvariants(page, 'options-desktop-dark');

  // 3. AccountWorkspace hitting LIVE /v1/ops/observation on fixture + preserving /v1/account & /v1/controls
  await page.getByRole('button', { name: '帳戶與委託', exact: true }).click();
  await expect(page.getByTestId('portfolio-risk-budget')).toBeVisible();
  await expect(page.getByTestId('portfolio-risk-budget')).toContainText('spy_options_paper');
  await expect(page.getByTestId('paper-observation-ledger')).toBeVisible();
  await expect(page.getByTestId('paper-observation-ledger')).toContainText('0 / 20');
  await expect(page.getByTestId('ops-sentinel-panel')).toBeVisible();
  await expect(page.getByText('executor_not_connected')).toBeVisible();
  await expect(page.getByRole('button', { name: '暫停新增 paper 委託', exact: true })).toBeDisabled();
  await assertLayoutInvariants(page, 'account-desktop-dark');

  // 4. Mobile 390x844 responsive check across HomePage, OptionsWorkspace, AccountWorkspace, and Top-3 click -> StockDetail
  await page.setViewportSize({ width: 390, height: 844 });
  await assertLayoutInvariants(page, 'account-mobile-390');
  await page.getByRole('button', { name: '期權鏈', exact: true }).click();
  await expect(page.getByTestId('options-payoff-visualizer')).toBeVisible();
  await assertLayoutInvariants(page, 'options-mobile-390');
  await page.getByRole('button', { name: '市場總覽', exact: true }).click();
  await expect(page.getByTestId('daily-top3-radar')).toBeVisible();
  await assertLayoutInvariants(page, 'home-mobile-390');

  // Click Top-3 Open Chart button -> navigates cleanly to #stock/NVDA (and fetches live /v1/options/analytics without error)
  await page.getByTestId('radar-open-NVDA').click();
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

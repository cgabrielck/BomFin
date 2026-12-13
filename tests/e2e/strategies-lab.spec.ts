import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ barsEnabled: true, ignoreHTTPSErrors: true, trace: 'off' });

test('Strategy Studio clones a built-in and keeps visual rules, YAML, and translation in sync', async ({ page }) => {
  await page.goto('/#strategies');
  const studio = page.getByTestId('strategy-studio');
  await expect(studio).toBeVisible();
  await expect(studio.locator('[data-studio-module]')).toHaveCount(7);
  await expect(studio.getByTestId('studio-indicator-category')).toHaveCount(5);
  await studio.getByText('動能與震盪', { exact: true }).click();
  for (const id of ['rsi14', 'stoch_k', 'roc']) await studio.getByTestId(`studio-indicator-${id}`).check();
  await expect(studio.getByTestId('studio-collinearity')).toBeVisible();
  await studio.getByTestId('studio-indicator-roc').uncheck();
  await expect(studio.getByTestId('studio-collinearity')).toHaveCount(0);

  await page.getByTestId('studio-clone-rsi2_trend_pullback').click();
  await expect(studio.getByLabel('策略代碼')).toHaveValue('custom_rsi2_trend_pullback');
  const entry = studio.getByTestId('studio-rules-entry');
  await entry.getByLabel('視窗持續條件').first().selectOption('at_least');
  await entry.getByLabel('回看偏移').first().fill('1');
  await entry.getByLabel('右側倍數').first().fill('1.05');
  await expect(studio.getByTestId('studio-translation')).toContainText('過去 3 個交易日中至少 2 日符合');
  await studio.getByRole('button', { name: '進階 YAML' }).click();
  const yaml = studio.getByTestId('studio-yaml');
  await expect(yaml).toHaveValue(/at_least\(rsi2\[1\] <= 10 \* 1\.05, 2, 3\)/);
  const draft = `strategy_id: from_yaml\nguards: ["close > sma200"]\nentry: ["consecutive(close > high[1], 2)"]\nranking: {"by": "volume_ratio_50"}\nstop: {"atr_multiple": 2.75}\nexits: {"any": ["close < ema10"], "max_holding_bars": 19}`;
  await yaml.fill(draft);
  await studio.getByRole('button', { name: '視覺編輯' }).click();
  await expect(studio.getByLabel('策略代碼')).toHaveValue('from_yaml');
  await expect(studio.getByLabel('硬停損 ATR 倍數')).toHaveValue('2.75');
  await expect(studio.getByLabel('最大持有天數')).toHaveValue('19');
  await expect(entry.getByLabel('右側回看偏移')).toHaveValue('1');
  await page.getByRole('button', { name: /切換介面語言/ }).click();
  await expect(studio.getByTestId('studio-translation')).toContainText('For 2 consecutive sessions');
  await expect(studio.getByRole('button', { name: 'Run backtest' })).toBeDisabled();
});

async function login(
  page: Page,
  market: { origin: string; command: (action: string) => Promise<Record<string, unknown>> },
  hash = '',
) {
  await page.goto(`${market.origin}/${hash}`);
  const modeSelect = page.getByRole('combobox', { name: '資料模式' });
  if ((await modeSelect.inputValue()) !== 'server') {
    await modeSelect.selectOption('server');
  }
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByRole('button', { name: '登出', exact: true })).toBeVisible();
}

test('Strategy Studio polls and cancels research jobs and displays completed audit evidence', async ({ page, market }) => {
  const runningId = '11111111-1111-4111-8111-111111111111';
  const completedId = '22222222-2222-4222-8222-222222222222';
  const saved = {
    job_id: completedId, strategy_version_id: 'saved-v1', status: 'completed', progress_pct: 100, audit_passed: true,
  };
  const audit = {
    passed: true,
    holdout: { view_count: 2, holdout_overused: false },
    trade_gate: { independent_closed_trades: 45, minimum_trades: 40, passed: true,
      filter_attribution: [{ rule_path: 'entry[0]', failed_candidates: 7, evaluated_candidates: 12 }] },
    outliers: { concentration_code: 'PASS', top_profit_share: '0.35',
      stresses: [{ removal_pct: 10, passed: true }, { removal_pct: 20, passed: true }] },
    plateau: { code: 'PASS' }, prefix: { passed: true, checked_cutpoints: 20 }, warmup: { passed: true },
  };
  let submitted: { source: string; eval_end: string; indicator_names: string[] } | undefined;
  let canceled = false;
  let polls = 0;
  const postHeaders: string[] = [];
  let validatedSource: string | undefined;
  await page.route('**/v1/backtests/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const post = request.method() === 'POST';
    if (post) postHeaders.push(request.headers()['x-csrf-token']);
    if (path.endsWith('/validate-dsl')) {
      validatedSource = request.postDataJSON().source;
      return route.fulfill({ json: { valid: true, translation_lines: ['伺服器已驗證選股規則'],
        filter_attribution: [{ rule_path: 'entry[0]', failed_candidates: null, evaluated_candidates: null }] } });
    }
    if (path.endsWith('/audited-strategies')) return route.fulfill({ json: { strategies: [saved] } });
    if (path.endsWith('/indicators')) return route.continue();
    if (path.endsWith('/jobs') && !post) return route.fulfill({ json: { jobs: [saved] } });
    if (path.endsWith('/jobs')) submitted = request.postDataJSON();
    else if (path.endsWith('/cancel')) canceled = true;
    else if (path.endsWith(completedId)) return route.fulfill({ json: { ...saved, audit, source: validatedSource } });
    else if (path.endsWith(runningId)) polls++;
    const status = canceled ? 'canceled' : polls ? 'running' : 'queued';
    return route.fulfill({ json: { job_id: runningId, strategy_version_id: 'run-v1', status,
      progress_pct: polls ? 42 : 0, source: submitted?.source } });
  });
  await login(page, market, '#strategies');
  const studio = page.getByTestId('strategy-studio');
  await expect(studio.getByTestId('studio-translation')).toContainText('伺服器已驗證選股規則');
  const stop = studio.getByLabel('硬停損 ATR 倍數');
  await stop.fill('5.1');
  await expect(studio.getByRole('button', { name: '執行回測' })).toBeDisabled();
  await expect(studio.getByTestId('studio-translation')).toContainText('0.5 至 5 倍');
  await stop.fill('2');
  await studio.getByRole('button', { name: '執行回測' }).click();
  await expect(studio.getByRole('progressbar')).toHaveAttribute('value', '42');
  expect(submitted?.source).toContain('atr_multiple');
  expect(submitted?.eval_end).toBe('2025-11-18');
  await studio.getByRole('button', { name: '取消回測' }).click();
  await expect(studio.getByTestId('studio-job-progress')).toContainText('已取消');
  await studio.getByRole('list', { name: '工作紀錄' }).getByRole('button', { name: /saved-v1/ }).click();
  const report = studio.getByTestId('studio-audit');
  await expect(report.getByTestId('studio-holdout-views')).toContainText('2');
  await expect(report).toContainText('45 / 40');
  await expect(report).toContainText('20');
  await expect(studio.getByTestId('studio-filter-counts')).toContainText('7 / 12');
  await expect(studio.locator('[aria-current="step"]')).toHaveText('審計通過');
  expect(postHeaders.length).toBeGreaterThanOrEqual(3);
  expect(postHeaders.every(Boolean)).toBe(true);
});

function mockCatalogPayload() {
  const period = {
    net_return: '0.3520',
    cagr: '0.0810',
    max_drawdown: '0.0659',
    sharpe: '0.98',
    calmar: '1.23',
    win_rate: '0.5091',
    profit_factor: '2.66',
    trade_count: 55,
    excess_vs_spy: '0.0420',
  };
  const periods = {
    fold_1: period,
    fold_2: period,
    fold_3: period,
    main: period,
    continuous: period,
    fold_summary: {
      ...period,
      compounded_net_return: '0.1050',
      worst_fold_drawdown: '0.0523',
      positive_folds: 1,
    },
  };
  const defensivePeriod = {
    net_return: '0.1840',
    cagr: '0.0450',
    max_drawdown: '0.0820',
    sharpe: '0.84',
    calmar: '0.55',
    win_rate: '0.6250',
    profit_factor: '1.75',
    trade_count: 32,
    excess_vs_spy: '-0.0210',
  };
  const defensivePeriods = {
    fold_1: defensivePeriod,
    fold_2: defensivePeriod,
    fold_3: defensivePeriod,
    main: defensivePeriod,
    continuous: defensivePeriod,
    fold_summary: defensivePeriod,
  };
  return {
    strategies: [
      {
        strategy_id: 'stage2_vcp_breakout',
        version: 'stage2_vcp_breakout-v1',
        name: '第二階段與 VCP 突破',
        style: 'JLaw／Minervini',
        regime: '多頭領漲股收縮後放量突破',
        risk_tier: 'growth_swing',
        description: '強勢股先收縮，越過整理區上緣且放量時觸發。',
        params: { breakout: 10, holding_limit: 40 },
        required_indicator_preset: 'jlaw_vcp',
        recommended_playbook_lens: 'jlaw_vcp',
        playbook_topics: [
          {
            lens: 'jlaw_vcp',
            category: '02-chart-patterns-vcp',
            href: '/v1/strategies/playbooks?category=02-chart-patterns-vcp',
          },
        ],
        g7_status: 'G7_rejected_research_only',
        execution_authority: 'none',
        enabled_for_scan: true,
        default_preset: 'jlaw_vcp',
        default_playbook_lens: 'standard',
        benchmark: periods,
        metrics: periods,
      },
      {
        strategy_id: 'rsi2_trend_pullback',
        version: 'rsi2_trend_pullback-v1',
        name: 'RSI(2) 趨勢回檔',
        style: '短期均值回歸',
        regime: '長期升勢中的短期拉回',
        risk_tier: 'defensive',
        description: '在長期上升趨勢中觀察短期超賣，以反彈或持有日數離場。',
        params: { rsi_period: 2, holding_limit: 10 },
        required_indicator_preset: 'mean_reversion',
        recommended_playbook_lens: 'defensive',
        playbook_topics: [
          {
            lens: 'defensive',
            category: '04-risk-position-sizing',
            href: '/v1/strategies/playbooks?category=04-risk-position-sizing',
          },
        ],
        g7_status: 'G7_rejected_research_only',
        execution_authority: 'none',
        enabled_for_scan: false,
        default_preset: 'jlaw_vcp',
        default_playbook_lens: 'standard',
        benchmark: periods,
        metrics: defensivePeriods,
      },
    ],
    scoreboard_available: true,
    preferences: {
      enabled_strategy_ids: ['stage2_vcp_breakout'],
      chart_preset: 'jlaw_vcp',
      playbook_lens: 'standard',
      risk_per_trade_pct: '1.0',
      execution_authority: 'none',
      mode: 'semi_auto_copilot',
    },
    execution_authority: 'none',
  };
}

function mockReportPayload() {
  const base = mockCatalogPayload().strategies[0];
  return {
    ...base,
    scoreboard_available: true,
    metrics: {
      ...base.metrics,
      continuous: {
        ...base.metrics.continuous,
        yearly: {
          '2022': {
            net_return: '-0.0147',
            cagr: '-0.0148',
            max_drawdown: '0.0552',
            sharpe: '-0.47',
            calmar: '-0.27',
            profit_factor: '0.64',
            win_rate: '0.4444',
            trade_count: 9,
            regime: 'bear',
            excess_vs_spy: '0.1877',
          },
          '2023': {
            net_return: '0.1290',
            cagr: '0.1310',
            max_drawdown: '0.0437',
            sharpe: '1.59',
            calmar: '3.00',
            profit_factor: '3.68',
            win_rate: '0.4167',
            trade_count: 12,
            regime: 'bull',
            excess_vs_spy: '-0.1132',
          },
          '2024': {
            net_return: '0.2466',
            cagr: '0.2476',
            max_drawdown: '0.0463',
            sharpe: '1.85',
            calmar: '5.35',
            profit_factor: '3.23',
            win_rate: '0.6190',
            trade_count: 21,
            regime: 'bull',
            excess_vs_spy: '0.0141',
          },
          '2025': {
            net_return: '-0.0251',
            cagr: '-0.0286',
            max_drawdown: '0.0400',
            sharpe: '-0.38',
            calmar: '-0.71',
            profit_factor: '2.56',
            win_rate: '0.4615',
            trade_count: 13,
            regime: 'chop',
            excess_vs_spy: '-0.1010',
          },
        },
      },
    },
    g7_checks: {
      positive_main_and_continuous: true,
      drawdown_at_most_20pct: true,
      positive_majority_of_folds: false,
      single_symbol_at_most_half_net_pnl: false,
      sharpe_and_calmar_above_random_medians_main: false,
    },
    limitations: [
      '固定觀察名單並未按歷史當時成分重建，存在選樣與存活偏差。',
      '價格已按拆股調整，績效不含股息。',
      '最終保留區間未納入此記分板，歷史數據只供研究。',
    ],
  };
}

function mockScanPayload() {
  return {
    as_of: '2025-11-18',
    cards: [
      {
        symbol: 'AAPL',
        as_of: '2025-11-18',
        close: '210.00',
        price_scale: 'split_adjusted',
        stage2_score: '8/8',
        stage2_passed: true,
        vcp_tight: true,
        vcp_legs: [
          {
            high_day: '2025-10-10',
            high_confirmed: '2025-10-15',
            low_day: '2025-10-20',
            low_confirmed: '2025-10-24',
            depth: '0.08',
          },
          {
            high_day: '2025-10-29',
            high_confirmed: '2025-11-03',
            low_day: '2025-11-07',
            low_confirmed: '2025-11-11',
            depth: '0.04',
          },
        ],
        volume_ratio_50: '1.62',
        rs_vs_spy: '0.1450',
        matched_strategies: ['stage2_vcp_breakout'],
        suggested_stop: '198.50',
        suggested_shares_1pct: 86,
        red_flags: [],
      },
      {
        symbol: 'NVDA',
        as_of: '2025-11-18',
        close: '140.00',
        price_scale: 'split_adjusted',
        stage2_score: '6/8',
        stage2_passed: false,
        vcp_tight: false,
        vcp_legs: [],
        volume_ratio_50: '0.88',
        rs_vs_spy: '-0.0230',
        matched_strategies: [],
        suggested_stop: null,
        suggested_shares_1pct: null,
        red_flags: ['extended_from_pivot'],
      },
    ],
    missing_symbols: [],
    account_equity: '100000',
    risk_per_trade_pct: '1.0',
    mode: 'semi_auto_copilot',
    execution_authority: 'none',
  };
}

function mockPlaybooksPayload(query: string) {
  const all = [
    {
      card_id: 'playbook:jlaw-vcp-v1',
      title: 'JLaw Stage 2 與 VCP 收縮檢核規則卡',
      youtuber: 'jlaw',
      category: '02-chart-patterns-vcp',
      summary: '確認股價位於 50/150/200 日均線之上，波動由左至右逐步收窄且量能萎縮後放量突破。',
      evidence_id: '11111111-1111-4111-8111-111111111111',
      content_hash: 'abcdef1234567890',
      source_urls: ['https://www.youtube.com/watch?v=example1'],
      verification_status: 'verified',
    },
    {
      doc_id: 'jlaw-ep-04',
      title: '單筆風險 1% 部位控管與停損紀律',
      youtuber: 'jlaw',
      category: '04-risk-position-sizing',
      summary: '以進場價與結構性停損距離反推股數，嚴格限制單筆虧損上限。',
      evidence_id: '22222222-2222-4222-8222-222222222222',
      content_hash: '9876543210fedcba',
      source_urls: ['https://www.youtube.com/watch?v=example2'],
      verification_status: 'unverified_transcript',
    },
  ];
  const lowered = query.trim().toLowerCase();
  return {
    playbooks_available: true,
    results: lowered
      ? all.filter(
          (item) =>
            item.title.toLowerCase().includes(lowered) ||
            item.summary.toLowerCase().includes(lowered),
        )
      : all,
    execution_authority: 'none',
  };
}

function mockSwingIndicatorsPayload(symbol: string) {
  const dates = ['2025-11-12', '2025-11-13', '2025-11-14', '2025-11-17', '2025-11-18'];
  const seriesOf = (values: string[]) =>
    dates.map((time, idx) => ({ time, value: values[idx] }));
  return {
    symbol,
    as_of: '2025-11-18',
    timeframe: '1day',
    price_scale: 'split_adjusted',
    series: {
      ema10: seriesOf(['205.10', '206.20', '207.00', '208.40', '209.25']),
      ema21: seriesOf(['201.40', '202.10', '203.00', '204.20', '205.10']),
      sma50: seriesOf(['195.00', '195.40', '195.90', '196.40', '197.00']),
      sma150: seriesOf(['182.00', '182.20', '182.50', '182.80', '183.10']),
      sma200: seriesOf(['176.50', '176.70', '176.90', '177.20', '177.50']),
      rs_vs_spy: seriesOf(['0.110', '0.118', '0.124', '0.138', '0.145']),
      volume_ratio_50: seriesOf(['0.72', '0.68', '0.64', '1.15', '1.62']),
      vcp_tightness: seriesOf(['0.06', '0.05', '0.04', '0.03', '0.03']),
    },
    checklist: {
      symbol,
      as_of: '2025-11-18',
      price_scale: 'split_adjusted',
      stage2: {
        checks: {
          close_above_sma50: true,
          sma50_above_sma150: true,
          sma150_above_sma200: true,
          sma50_above_sma200: true,
          sma200_slope_positive: true,
          at_least_30pct_above_52w_low: true,
          at_most_25pct_below_52w_high: true,
          relative_strength_positive: false,
        },
        pass: false,
        points: 7,
      },
      vcp: {
        atr10_over_close: '0.021',
        range_ratio: '0.32',
        prior_range_ratio: '0.35',
        prior_dry_volume_ratio: '0.65',
        contracting_legs: 2,
        last_leg_low: '198.50',
        prior_confirmed_legs_pass: true,
        prior_tight_dry_pass: true,
        legs: [],
      },
      volume_ratio_50: '1.62',
      relative_strength_spy: '0.145',
      ema_10: '209.25',
      ema_21: '205.10',
      sma_50: '197.00',
      donchian_upper_20: '209.50',
      spy_close: '590.10',
      spy_sma_200: '540.20',
      rsi_2: '64.20',
      sma_200: '177.50',
      setups: {},
      sizing_basis: {
        estimated_raw_open: '210.00',
        capital_usd: '100000',
        risk_fraction: '0.01',
        allocation_cap: '0.20',
      },
      suggested_stop: '198.50',
      suggested_shares: 86,
    },
    execution_authority: 'none',
  };
}

test('Strategy Lab renders scoreboard, filters, report breakdown, preference toggle, daily scan jump, and playbook search', async ({
  page,
  market,
}) => {
  const savedPayloads: Array<{ body: Record<string, unknown>; csrf: string | undefined }> = [];
  const playbookRequests: string[] = [];

  await page.route('**/v1/strategies/catalog', (route) =>
    route.fulfill({ json: mockCatalogPayload() }),
  );
  await page.route('**/v1/strategies/stage2_vcp_breakout/report', (route) =>
    route.fulfill({ json: mockReportPayload() }),
  );
  await page.route('**/v1/strategies/preferences', async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    savedPayloads.push({ body, csrf: route.request().headers()['x-csrf-token'] });
    return route.fulfill({
      json: {
        ...body,
        execution_authority: 'none',
        mode: 'semi_auto_copilot',
      },
    });
  });
  await page.route('**/v1/strategies/scan**', (route) =>
    route.fulfill({ json: mockScanPayload() }),
  );
  await page.route('**/v1/strategies/playbooks**', (route) => {
    const url = new URL(route.request().url());
    playbookRequests.push(url.search);
    return route.fulfill({
      json: mockPlaybooksPayload(url.searchParams.get('query') ?? ''),
    });
  });

  await login(page, market);
  await page.getByTestId('nav-strategies').click();
  await expect(page).toHaveURL(/#strategies$/);
  await expect(page.getByRole('heading', { name: '策略實驗室', exact: true })).toBeVisible();
  await expect(page.getByTestId('strategy-mode-badge')).toContainText('不會自動下單');

  // Scoreboard & filter pills
  await expect(page.getByTestId('strategy-row-stage2_vcp_breakout')).toBeVisible();
  await expect(page.getByTestId('strategy-row-rsi2_trend_pullback')).toBeVisible();
  await expect(page.getByTestId('strategy-g7-stage2_vcp_breakout')).toHaveText('研究驗證（未達 G7）');

  await page.getByTestId('strategy-filter-defensive').click();
  await expect(page.getByTestId('strategy-row-stage2_vcp_breakout')).toHaveCount(0);
  await expect(page.getByTestId('strategy-row-rsi2_trend_pullback')).toBeVisible();

  await page.getByTestId('strategy-filter-growth_swing').click();
  await expect(page.getByTestId('strategy-row-stage2_vcp_breakout')).toBeVisible();
  await expect(page.getByTestId('strategy-row-rsi2_trend_pullback')).toHaveCount(0);

  await page.getByTestId('strategy-filter-all').click();
  await expect(page.getByTestId('strategy-row-rsi2_trend_pullback')).toBeVisible();

  // Detail report expansion
  await page.getByTestId('strategy-expand-stage2_vcp_breakout').click();
  const detail = page.getByTestId('strategy-detail-stage2_vcp_breakout');
  await expect(detail).toBeVisible();
  await expect(detail.getByTestId('strategy-detail-non-exec')).toContainText('不會自動下單');
  await expect(detail.getByTestId('strategy-beginner-explanation')).toContainText('怎麼賺錢');
  const yearly = detail.getByTestId('strategy-yearly-breakdown');
  await expect(yearly).toContainText('2022');
  await expect(yearly).toContainText('熊市');
  await expect(yearly).toContainText('2023');
  await expect(yearly).toContainText('2024');
  await expect(yearly).toContainText('2025');
  await expect(yearly).toContainText('震盪');
  await expect(detail.getByTestId('strategy-limitations')).toContainText('存活偏差');

  // Toggle strategy preference POST
  await page.getByTestId('strategy-toggle-rsi2_trend_pullback').click();
  await expect(page.getByTestId('strategy-preferences-status')).toContainText('已儲存副駕駛掃描偏好');
  expect(savedPayloads.length).toBe(1);
  expect(savedPayloads[0].csrf).toBeTruthy();
  expect(savedPayloads[0].body.enabled_strategy_ids).toEqual([
    'stage2_vcp_breakout',
    'rsi2_trend_pullback',
  ]);

  // Playbook section starts collapsed and lazy-loads only when expanded
  const playbookToggle = page.getByTestId('playbook-toggle');
  await expect(playbookToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('playbook-card')).toHaveCount(0);
  expect(playbookRequests.length).toBe(0);

  await playbookToggle.click();
  await expect(playbookToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByTestId('playbook-card')).toHaveCount(2);
  await expect(page.getByTestId('playbook-verification-badge').first()).toContainText('已驗證來源');
  await page.getByTestId('playbook-search-input').fill('VCP');
  await page.getByTestId('playbook-search-submit').click();
  await expect(page.getByTestId('playbook-card')).toHaveCount(1);
  expect(playbookRequests.some((qs) => qs.includes('query=VCP'))).toBe(true);

  // Clicking toggle collapses Part C again
  await playbookToggle.click();
  await expect(playbookToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('playbook-card')).toHaveCount(0);

  // Daily Scan & jump-to-stock
  const scanRow = page.getByTestId('scan-row-AAPL');
  await expect(scanRow).toBeVisible();
  await expect(page.getByTestId('scan-stage2-AAPL')).toContainText('Stage 2 (8/8)');
  await expect(page.getByTestId('scan-vcp-AAPL')).toContainText('VCP 收縮達標');
  await expect(scanRow).toContainText('86 股');
  await expect(page.getByTestId('scan-row-NVDA')).toContainText('遠離樞紐點');

  await page.getByTestId('scan-inspect-AAPL').click();
  await expect(page).toHaveURL(/#stock\/AAPL$/);
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
});

test('Strategy Lab Part C auto-expands on section tab and renders full English translations in EN mode', async ({
  page,
  market,
}) => {
  await page.route('**/v1/strategies/catalog', (route) =>
    route.fulfill({ json: mockCatalogPayload() }),
  );
  await page.route('**/v1/strategies/scan**', (route) =>
    route.fulfill({ json: mockScanPayload() }),
  );
  await page.route('**/v1/strategies/playbooks**', (route) =>
    route.fulfill({
      json: {
        playbooks_available: true,
        results: [
          {
            doc_id: 'episode:jlaw:-pVodnx1PK0',
            title: '【股票實操教學】Anthropic 上市在即｜新股IPO應該買入還是沽空？@jlawstock',
            youtuber: 'jlaw',
            category: '03-entry-exit-execution',
            summary: '1. **新股上市（IPO）本質是大股東與早期投資者在高估值窗口募資套現，務必等待「IPO Base」成型才進場**',
            evidence_id: '11111111-1111-4111-8111-111111111111',
            content_hash: '1d6640063c17abcdef',
            source_urls: ['https://www.youtube.com/watch?v=-pVodnx1PK0'],
            verification_status: 'unverified_transcript',
          },
          {
            card_id: 'minervini.entry.turn-up-pyramid',
            title: '拉回轉強才買與三段金字塔加碼',
            youtuber: 'mark-minervini',
            category: '03-entry-exit-execution',
            summary: 'Stage 2 股拉回時等價格升穿前一日高點才進場，以週線量能標記確認賣壓真空。',
            evidence_id: '22222222-2222-4222-8222-222222222222',
            content_hash: '9876543210fedcba',
            source_urls: ['https://www.youtube.com/watch?v=VXM0QbEgziE'],
            verification_status: 'verified',
          },
        ],
        execution_authority: 'none',
      },
    }),
  );

  await login(page, market);
  await page.getByTestId('lang-toggle').click();
  await page.getByTestId('nav-strategies').click();
  await expect(page.getByRole('heading', { name: 'Strategy Lab', exact: true })).toBeVisible();

  // Collapsed by default in All Panels
  await expect(page.getByTestId('playbook-toggle')).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('playbook-card')).toHaveCount(0);

  // Clicking the Part C tab auto-expands Part C
  await page.getByTestId('strategy-section-tab-playbooks').click();
  await expect(page.getByTestId('playbook-toggle')).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByTestId('playbook-card')).toHaveCount(2);

  const playbooksSection = page.getByTestId('strategy-playbooks-section');
  await expect(playbooksSection).toContainText('Anthropic IPO Approaching');
  await expect(playbooksSection).toContainText('IPOs let insiders and early investors raise capital');
  await expect(playbooksSection).toContainText('Turn-Up Pullback Entry & Three-Stage Pyramid Adding');
  await expect(playbooksSection).toContainText('Wait for Stage 2 pullbacks to break above the prior day');
  await expect(playbooksSection).not.toContainText('switch to ZH-TW');

  const cjkMatches = await playbooksSection.evaluate((el) => {
    const text = el.textContent || '';
    return text.match(/[\u4e00-\u9fff]+/g) ?? [];
  });
  expect(cjkMatches).toEqual([]);
});

test('Strategy Lab demo mode handles preference toggle honestly without crashing', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('/#strategies');
  await expect(page.getByTestId('strategy-demo-notice')).toBeVisible();
  await page.getByTestId('strategy-toggle-stage2_vcp_breakout').click();
  await expect(page.getByTestId('strategy-preferences-status')).toContainText('示範');
  expect(errors).toEqual([]);
});

test.describe('Chart indicator presets with live candle canvas', () => {
  test('Chart indicator preset JLaw 波段組 fetches swing indicators and renders cleanly without errors', async ({
    page,
    market,
  }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));

    const swingUrls: string[] = [];
    await page.route('**/v1/macro**', (route) =>
      route.fulfill({
        json: {
          schema_version: '1.0',
          observed_at: '2026-11-27T00:00:00Z',
          as_of: '2026-03-01',
          points: [],
        },
      }),
    );
    await page.route('**/v1/capabilities**', (route) =>
      route.fulfill({
        json: {
          schema_version: '1.0',
          checked_at: '2026-11-27T00:00:00Z',
          sources: [],
        },
      }),
    );
    await page.route('**/v1/research/status', (route) =>
      route.fulfill({ json: { configured: false, reason: 'model_not_configured' } }),
    );
    await page.route('**/v1/research/jobs**', (route) =>
      route.fulfill({ json: { jobs: [] } }),
    );
    await page.route('**/v1/indicators**', (route) =>
      route.fulfill({
        json: {
          schema_version: '1.0',
          instrument_id: '11111111-1111-4111-8111-111111111111',
          timeframe: { count: 1, unit: 'minute' },
          source_coverage: 'sip',
          computed_by: 'local',
          series: [
            {
              schema_version: '1.0',
              instrument_id: '11111111-1111-4111-8111-111111111111',
              indicator: 'sma',
              params: { period: '20' },
              timeframe: { count: 1, unit: 'minute' },
              source_coverage: 'sip',
              points: [
                {
                  schema_version: '1.0',
                  instrument_id: '11111111-1111-4111-8111-111111111111',
                  indicator: 'sma',
                  params: { period: '20' },
                  timeframe: { count: 1, unit: 'minute' },
                  value: '209.50',
                  event_at: '2026-11-25T14:31:00Z',
                  computed_at: '2026-11-25T14:31:00Z',
                  source_coverage: 'sip',
                  computed_by: 'local',
                },
              ],
            },
          ],
          statuses: [],
        },
      }),
    );
    await page.route('**/v1/strategies/swing-indicators**', (route) => {
      swingUrls.push(route.request().url());
      return route.fulfill({ json: mockSwingIndicatorsPayload('AAPL') });
    });

    await login(page, market, '#stock/AAPL');
    await expect(page.getByTestId('chart-count')).toHaveText('3');
    await expect(page.getByRole('region', { name: 'K 線圖' }).locator('canvas').first()).toBeVisible();

    // Start recording console errors after pre-login /session 401 completes.
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    await expect(page.getByTestId('indicator-preset-standard')).toHaveAttribute('aria-pressed', 'true');

    // Switch to JLaw 波段組
    await page.getByTestId('indicator-preset-jlaw_vcp').click();
    await expect(page.getByTestId('indicator-preset-jlaw_vcp')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('swing-status-strip')).toBeVisible();
    await expect(page.getByTestId('swing-stage2-badge')).toHaveText('Stage 2: 7/8');
    await expect(page.getByTestId('swing-vcp-badge')).toContainText('VCP: 收縮達標');
    await expect(page.getByTestId('indicator-legend-ema10')).toContainText('209.25');
    await expect(page.getByTestId('indicator-legend-sma200')).toContainText('177.50');
    await expect(page.getByTestId('indicator-legend-rs_vs_spy')).toContainText('0.145');
    expect(swingUrls.some((url) => url.includes('symbol=AAPL'))).toBe(true);

    // Switch to 經典趨勢組 and 均值回歸組
    await page.getByTestId('indicator-preset-classic_trend').click();
    await expect(page.getByTestId('indicator-legend-sma200')).toContainText('177.50');
    await page.getByTestId('indicator-preset-mean_reversion').click();
    await expect(page.getByTestId('indicator-legend-sma200')).toContainText('177.50');

    // Switch back to 標準 and verify standard toggle still works
    await page.getByTestId('indicator-preset-standard').click();
    await expect(page.getByTestId('swing-status-strip')).toHaveCount(0);
    await page.getByTestId('indicator-toggle-SMA20').click();
    await expect(page.getByTestId('indicator-legend-sma')).toContainText('209.50');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});

test('ChatDrawer playbook lens selector sends playbook_lens when non-standard and omits it for standard', async ({
  page,
  market,
}) => {
  const postedBodies: Array<Record<string, unknown>> = [];

  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({
        json: {
          configured: true,
          reason: null,
          mode: 'model',
          tools: ['read_account', 'resolve_symbols', 'read_report'],
        },
      });
    }
    const body = route.request().postDataJSON() as Record<string, unknown>;
    postedBodies.push(body);
    return route.fulfill({
      json: {
        answer: `已套用視角：${String(body.playbook_lens ?? 'standard')}`,
        mode: 'model',
        ok: true,
        reason: null,
        tools: [],
        reports: [],
        report: null,
        data: null,
      },
    });
  });

  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  const lensSelect = page.getByTestId('chat-playbook-lens');
  await expect(lensSelect).toHaveValue('standard');

  // Select JLaw VCP
  await lensSelect.selectOption('jlaw_vcp');
  await page.getByLabel('聊天訊息', { exact: true }).fill('檢查 AAPL VCP 條件');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.locator('.chat-answer')).toContainText('jlaw_vcp');
  expect(postedBodies[0]).toEqual({
    message: '檢查 AAPL VCP 條件',
    playbook_lens: 'jlaw_vcp',
    language: 'zh-TW',
  });

  // Switch back to standard -> playbook_lens omitted
  await lensSelect.selectOption('standard');
  await page.getByLabel('聊天訊息', { exact: true }).fill('標準查詢 AAPL');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.locator('.chat-answer')).toContainText('standard');
  expect(postedBodies[1]).toEqual({ message: '標準查詢 AAPL', language: 'zh-TW' });
  expect('playbook_lens' in postedBodies[1]).toBe(false);

  // Escape keeps pinned assistant open; Close button hides it
  await page.keyboard.press('Escape');
  await expect(page.getByRole('complementary', { name: '聊天助手' })).toBeVisible();
  await page.getByRole('button', { name: '關閉聊天', exact: true }).click();
  await expect(page.getByRole('complementary', { name: '聊天助手' })).toBeHidden();
});

test('Strategy Lab meets 1440x900 (Dark & Light) and 390x844 layout, >=12px font floor, and zero-gradient invariants', async ({
  page,
}) => {
  const checkLayoutInvariants = async (label: string) => {
    const metrics = await page.evaluate(() => {
      const scrollWidth = document.documentElement.scrollWidth;
      const clientWidth = document.documentElement.clientWidth;

      let sub12pxCount = 0;
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let node: Node | null;
      while ((node = walker.nextNode())) {
        if (!node.textContent || !node.textContent.trim()) continue;
        const el = node.parentElement;
        if (!el || el.getClientRects().length === 0) continue;
        const style = getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none') continue;
        // Skip screen-reader-only visually hidden text
        if (el.classList.contains('sr-only')) continue;
        const fontSize = Number.parseFloat(style.fontSize);
        if (Number.isFinite(fontSize) && fontSize < 12) {
          sub12pxCount++;
        }
      }

      const pattern = /gradient\(/i;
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
      const computed = Array.from(document.querySelectorAll('*')).flatMap((element) =>
        ['', '::before', '::after'].flatMap((pseudo) => {
          const style = getComputedStyle(element, pseudo || null);
          return ['background-image', 'border-image-source', 'mask-image', 'list-style-image', 'content']
            .map((property) => style.getPropertyValue(property))
            .filter((value) => pattern.test(value));
        }),
      );

      return { scrollWidth, clientWidth, sub12pxCount, rules, computed };
    });

    expect(metrics.scrollWidth, `${label} overflow`).toBeLessThanOrEqual(metrics.clientWidth);
    expect(metrics.sub12pxCount, `${label} sub-12px text`).toBe(0);
    expect(metrics.rules, `${label} css gradient rules`).toEqual([]);
    expect(metrics.computed, `${label} computed gradients`).toEqual([]);
  };

  // 1440x900 Dark
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/#strategies');
  await expect(page.getByRole('heading', { name: '策略實驗室', exact: true })).toBeVisible();
  await page.getByTestId('strategy-expand-stage2_vcp_breakout').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await checkLayoutInvariants('1440x900 dark');

  // 1440x900 Light
  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await checkLayoutInvariants('1440x900 light');

  // 390x844 Mobile
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('nav-strategies')).toBeVisible();
  const studio = page.getByTestId('strategy-studio');
  for (const override of await studio.locator('[data-studio-module="override"] summary').all()) await override.click();
  for (const enable of await studio.getByRole('checkbox', { name: '覆寫此策略設定' }).all()) await enable.check();
  await studio.getByText('趨勢與均線', { exact: true }).click();
  await expect(studio).toHaveCSS('font-variant-numeric', 'tabular-nums');
  const studioFonts = await studio.evaluate((root) => [...root.querySelectorAll('button, input, select, summary')]
    .filter((element) => element.getClientRects().length)
    .map((element) => Number.parseFloat(getComputedStyle(element).fontSize)));
  expect(Math.min(...studioFonts)).toBeGreaterThanOrEqual(12);
  await checkLayoutInvariants('390x844 light');
  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  await checkLayoutInvariants('390x844 dark');
});

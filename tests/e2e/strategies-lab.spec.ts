import type { Page } from '@playwright/test';
import type {
  BacktestAudit, BacktestJob, BacktestReportV1, SubmitBacktestInput,
} from '../../apps/desk-web/src/features/strategies/backtestsClient';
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

test('Strategy Lab Part B caches scan across page switches and only rescans on empty, manual Rescan, or strategy toggle', async ({
  page,
  market,
}) => {
  let catalogCount = 0;
  let scanCount = 0;

  await page.route('**/v1/strategies/catalog', (route) => {
    catalogCount += 1;
    return route.fulfill({ json: mockCatalogPayload() });
  });
  await page.route('**/v1/strategies/preferences', (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({
      json: {
        ...body,
        execution_authority: 'none',
        mode: 'semi_auto_copilot',
      },
    });
  });
  await page.route('**/v1/strategies/scan**', (route) => {
    scanCount += 1;
    const payload = mockScanPayload();
    payload.cards[0].close = scanCount === 1 ? '248.10' : scanCount === 2 ? '251.25' : '253.80';
    return route.fulfill({ json: payload });
  });

  await login(page, market);
  await page.getByTestId('nav-strategies').click();
  await expect(page).toHaveURL(/#strategies$/);
  await expect(page.getByTestId('scan-row-AAPL')).toContainText('$248.10');
  await expect(page.getByTestId('strategy-scan-section')).toContainText('已快取');
  expect(scanCount).toBe(1);
  expect(catalogCount).toBe(1);

  // Navigate away to stock detail and overview, then return to Strategy Lab:
  // Part B must hydrate immediately from session memory cache with ZERO extra scan calls.
  await page.getByTestId('scan-inspect-AAPL').click();
  await expect(page).toHaveURL(/#stock\/AAPL$/);
  await page.getByTestId('nav-overview').click();
  await expect(page).toHaveURL(/#home$/);
  await page.getByTestId('nav-strategies').click();
  await expect(page).toHaveURL(/#strategies$/);
  await expect(page.getByTestId('scan-row-AAPL')).toContainText('$248.10');
  expect(scanCount).toBe(1);
  expect(catalogCount).toBe(1);

  // Manual Rescan explicitly triggers a fresh scan and updates the cache.
  await page.getByTestId('strategy-scan-refresh').click();
  await expect(page.getByTestId('scan-row-AAPL')).toContainText('$251.25');
  expect(scanCount).toBe(2);

  // Navigating away and back again still uses the updated cache (no extra scan).
  await page.getByTestId('nav-overview').click();
  await expect(page).toHaveURL(/#home$/);
  await page.getByTestId('nav-strategies').click();
  await expect(page.getByTestId('scan-row-AAPL')).toContainText('$251.25');
  expect(scanCount).toBe(2);

  // Changing enabled strategies in Part A explicitly rescans Part B.
  await page.getByTestId('strategy-toggle-rsi2_trend_pullback').click();
  await expect(page.getByTestId('scan-row-AAPL')).toContainText('$253.80');
  expect(scanCount).toBe(3);

  // Security redline: ZERO scan or auth data persisted to Web Storage.
  const storageDump = await page.evaluate(() => ({
    local: Object.entries(window.localStorage),
    session: Object.entries(window.sessionStorage),
  }));
  const serialized = JSON.stringify(storageDump);
  expect(serialized).not.toContain('253.80');
  expect(serialized).not.toContain('stage2_vcp_breakout');
  expect(storageDump.session).toEqual([]);
});

const primaryReportId = '33333333-3333-4333-8333-333333333333';
const comparisonReportId = '44444444-4444-4444-8444-444444444444';
const legacyReportId = '55555555-5555-4555-8555-555555555555';

function visualReportJob(jobId: string, version: string, finalExitPrice: number): BacktestJob {
  const initialCapital = 100_000;
  const decimal = (value: number) => value.toFixed(6);
  const periodReturn = (ending: number, starting: number) => ending / starting - 1;
  const fills = [
    { symbol: 'AAPL', entry: '2023-12-27', exit: '2023-12-29', entryPrice: 100, exitPrice: 110.01, reason: 'signal' },
    { symbol: 'MSFT', entry: '2024-05-29', exit: '2024-05-31', entryPrice: 100, exitPrice: 95.01, reason: 'hard_stop' },
    { symbol: 'NVDA', entry: '2024-12-27', exit: '2024-12-31', entryPrice: 100, exitPrice: finalExitPrice, reason: 'max_holding' },
  ];
  const shares = 1000;
  const commission = 10;
  const pnls = fills.map(({ entryPrice, exitPrice }) => Math.round((exitPrice - entryPrice) * shares - commission));
  const trades = fills.map(({ symbol, entry, exit, entryPrice, exitPrice, reason }, index) => ({
    symbol, entry_day: entry, exit_day: exit, entry_price: entryPrice.toFixed(2), exit_price: exitPrice.toFixed(2),
    shares, commission: commission.toFixed(2), net_pnl: pnls[index].toFixed(2),
    return_pct: decimal(pnls[index] / (entryPrice * shares)), holding_days: 2, reason, delisted_exit: false,
  }));
  const firstYearClose = initialCapital + pnls[0];
  const mayClose = firstYearClose + pnls[1];
  const endingEquity = mayClose + pnls[2];
  // Sample period endpoints for the charts and seed the statistical audit separately.
  const equity = [initialCapital, firstYearClose, mayClose, endingEquity];
  const spy = [100, 103, 101, 112];
  const days = [fills[0].entry, ...fills.map(({ exit }) => exit)];
  const equitySeries = days.map((day, index) => ({
    day, equity: equity[index].toFixed(2), ret: decimal(periodReturn(equity[index], initialCapital)),
    dd: decimal(periodReturn(equity[index], Math.max(...equity.slice(0, index + 1)))),
    spy_ret: decimal(periodReturn(spy[index], spy[0])), exposure: '0.0000', open_positions: 0,
  }));
  const monthlyReturns = fills.map(({ entry, exit }, index) => ({
    year: Number(exit.slice(0, 4)), month: Number(exit.slice(5, 7)), start_day: entry, end_day: exit,
    strat_ret: decimal(periodReturn(equity[index + 1], equity[index])),
    spy_ret: decimal(periodReturn(spy[index + 1], spy[index])),
    cum_strat_ret: equitySeries[index + 1].ret, cum_spy_ret: equitySeries[index + 1].spy_ret,
  }));
  const netProfit = endingEquity - initialCapital;
  const grossProfit = netProfit + fills.length * commission + 120;
  const drawdown = -Number(equitySeries[2].dd);
  const elapsedDays = (Date.parse(days[3]) - Date.parse(days[0])) / 86_400_000;
  const cagr = (1 + netProfit / initialCapital) ** (365 / elapsedDays) - 1;
  const spyCagr = (spy[3] / spy[0]) ** (365 / elapsedDays) - 1;
  const profitFactor = (pnls[0] + pnls[2]) / -pnls[1];
  const report: BacktestReportV1 = {
    schema_version: 1, initial_capital: String(initialCapital), cost_profile: 'realistic_retail',
    eval_start: days[0], eval_end: days[3], benchmark_symbol: 'SPY',
    verdict: {
      grade: 'C', headline_code: 'POSITIVE_BUT_AUDIT_FAILED', strength_codes: ['ZERO_LOOKAHEAD', 'OUTPERFORMED_BENCHMARK'],
      improvement_codes: ['INSUFFICIENT_TRADE_SAMPLE', 'HIGH_SYMBOL_CONCENTRATION', 'PARAMETER_OVERFIT_CLIFF'],
    },
    extended_metrics: {
      net_return: equitySeries[3].ret, cagr: decimal(cagr), spy_net_return: equitySeries[3].spy_ret,
      spy_cagr: decimal(spyCagr), excess_cagr: decimal(cagr - spyCagr), alpha_annualized: null, beta: null,
      max_drawdown: decimal(drawdown), max_drawdown_trough_day: days[2],
      max_recovery_days: 2, drawdown_unrecovered: false, sharpe_sample: null, sortino: null,
      calmar: decimal(cagr / drawdown), sqn: null, payoff_ratio: decimal(profitFactor / 2),
      expectancy_usd: (netProfit / trades.length).toFixed(2), avg_holding_days: '2.000000',
      max_consecutive_wins: 1, max_consecutive_losses: 1, avg_gross_exposure: '0.000000', time_in_market: '0.000000',
      psr: '0.999900', dsr_job: '0.970000', dsr_cumulative: '0.930000', cumulative_trial_count: 8,
      sharpe_ci95_low: null, sharpe_ci95_high: null,
      total_commission_usd: (trades.length * commission).toFixed(2), estimated_slippage_usd: '120.00',
      gross_profit_usd: grossProfit.toFixed(2), net_profit_usd: netProfit.toFixed(2),
      cost_drag_pct: decimal((grossProfit - netProfit) / grossProfit),
      adv_capped_fills: 0, delisted_trades_count: 0, delisted_pnl_impact_usd: '0.00',
    },
    equity_series: equitySeries,
    yearly_summary: [
      { year: 2023, regime_label: 'chop', start_day: days[0], end_day: days[1],
        strat_ret: monthlyReturns[0].strat_ret, spy_ret: monthlyReturns[0].spy_ret },
      { year: 2024, regime_label: 'chop', start_day: fills[1].entry, end_day: days[3],
        strat_ret: decimal(periodReturn(endingEquity, firstYearClose)), spy_ret: decimal(periodReturn(spy[3], spy[1])) },
    ],
    monthly_returns: monthlyReturns,
    regime_breakdown: [
      { regime: 'bull', days: 2, strat_ret: monthlyReturns[2].strat_ret, spy_ret: monthlyReturns[2].spy_ret,
        max_dd: '0', trades: 1, win_rate: '1' },
      { regime: 'bear', days: 1, strat_ret: monthlyReturns[1].strat_ret, spy_ret: monthlyReturns[1].spy_ret,
        max_dd: decimal(drawdown), trades: 1, win_rate: '0' },
      { regime: 'chop', days: 1, strat_ret: monthlyReturns[0].strat_ret, spy_ret: monthlyReturns[0].spy_ret,
        max_dd: '0', trades: 1, win_rate: '1' },
    ],
    trade_analytics: {
      return_histogram: [
        { bucket_low: '-0.10', bucket_high: '0.00', count: 1 },
        { bucket_low: '0.00', bucket_high: '0.10', count: 0 },
        { bucket_low: '0.10', bucket_high: '0.20', count: 2 },
      ],
      exit_reasons: trades.map(({ reason, net_pnl }) => ({ reason, count: 1, net_pnl })),
      rejected_by_reason: { max_positions: 2 },
      symbol_pnl_top: [trades[2], trades[0], trades[1]].map(({ symbol, net_pnl }) => ({ symbol, trades: 1, net_pnl })),
    },
    trades,
    trades_truncated: false,
  };
  const summary = {
    net_return: report.extended_metrics.net_return, cagr: report.extended_metrics.cagr,
    max_drawdown: report.extended_metrics.max_drawdown,
    starting_equity: initialCapital.toFixed(2), ending_equity: endingEquity.toFixed(2),
    trade_count: trades.length, win_rate: decimal(2 / 3), profit_factor: decimal(profitFactor),
  };
  const audit: BacktestAudit = {
    passed: false, failure_codes: ['INSUFFICIENT_TRADES', 'SYMBOL_CONCENTRATION', 'OVERFIT_CLIFF'],
    holdout: { view_count: 0, holdout_overused: false, start: '2025-11-19', end: '2026-11-18' },
    trade_gate: {
      independent_closed_trades: trades.length, minimum_trades: 40, passed: false,
      candidate_signals: 12, entry_intents: 5,
      filter_attribution: [{ rule_path: 'entry[0]', evaluated_candidates: 12, failed_candidates: 7 }],
    },
    plateau: {
      code: 'OVERFIT_CLIFF', pass_ratio: '0.00', minimum_pass_ratio: '0.70', minimum_return_retention: '0.50',
      parameters: [{ name: 'atr_multiple', points: [-15, 0, 15].map((delta) => ({
        delta_pct: delta, value: (2 * (1 + delta / 100)).toFixed(2),
        net_return: decimal(netProfit / initialCapital * (1 - Math.abs(delta) / 100)),
        independent_closed_trades: trades.length, code: 'OVERFIT_CLIFF',
      })) }],
    },
    outliers: {
      total_net_profit: netProfit.toFixed(2), top_perm_id: 'NVDA', top_profit_share: decimal(pnls[2] / netProfit),
      concentration_code: 'SYMBOL_CONCENTRATION',
      stresses: [10, 20].map((removal_pct) => ({
        removal_pct, passed: true, removed_perm_ids: ['NVDA'], remaining_net_profit: (netProfit - pnls[2]).toFixed(2),
        net_return: decimal((netProfit - pnls[2]) / initialCapital), profit_factor: decimal(pnls[0] / -pnls[1]),
      })),
    },
    prefix: { passed: true, checked_cutpoints: 20, code: 'PASS', mismatches: [] },
    warmup: { passed: true, code: 'PASS', warmup_sessions: 200, first_eval_session: report.eval_start },
    sharpe: { observations: 250, trial_count: 3, daily_sharpe: null, psr: '0.999900', dsr: '0.970000' },
    baseline_metrics: summary, holdout_cutoff: '2025-11-18', holdout_consumed: false,
    execution_authority: 'none', g7_status: 'G7_not_passed',
  };
  return {
    job_id: jobId, strategy_version_id: version, status: 'completed', progress_pct: 100,
    stage_label: 'completed', cancel_requested: false, audit_passed: audit.passed, error_code: null,
    config: { eval_start: report.eval_start, eval_end: report.eval_end, mode: 'dsl',
      initial_capital: report.initial_capital, cost_profile: report.cost_profile },
    summary, audit, report,
  };
}

async function mockVisualBacktests(page: Page) {
  const primary = visualReportJob(primaryReportId, 'visual-v1', 120.01);
  const compare = visualReportJob(comparisonReportId, 'compare-v1', 117.01);
  const legacy: BacktestJob = { ...primary, job_id: legacyReportId, strategy_version_id: 'legacy-v1', report: null };
  const jobs = [primary, compare, legacy];
  const history = jobs.map(({ report: _report, audit: _audit, ...row }) => row);
  const requests = { comparisonFetches: 0, submissions: [] as SubmitBacktestInput[] };
  let queued: BacktestJob | undefined;

  await page.route('**/v1/backtests/**', (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    switch (path) {
      case '/v1/backtests/indicators':
        return route.continue();
      case '/v1/backtests/validate-dsl':
        return route.fulfill({ json: { valid: true, ast: { rules: {} }, translation_lines: [], filter_attribution: [] } });
      case '/v1/backtests/audited-strategies':
        return route.fulfill({ json: { strategies: [] } });
      case '/v1/backtests/jobs':
        if (request.method() === 'POST') {
          const submission: SubmitBacktestInput = request.postDataJSON();
          requests.submissions.push(submission);
          queued = {
            job_id: '66666666-6666-4666-8666-666666666666', strategy_version_id: 'submitted-v1',
            status: 'queued', progress_pct: 0, stage_label: 'queued', audit_passed: false, cancel_requested: false,
            error_code: null, config: { ...submission, mode: 'dsl' },
          };
          return route.fulfill({ status: 202, json: queued });
        }
        return route.fulfill({ json: { jobs: history } });
      default: {
        if (queued && path === `/v1/backtests/jobs/${queued.job_id}`) return route.fulfill({ json: queued });
        const job = jobs.find((row) => path === `/v1/backtests/jobs/${row.job_id}`);
        if (!job) return route.fulfill({ status: 404, json: { detail: 'Unexpected backtest endpoint' } });
        if (job.job_id === comparisonReportId) requests.comparisonFetches += 1;
        return route.fulfill({ json: job });
      }
    }
  });
  return requests;
}

async function openVisualReport(page: Page, version: string) {
  const studio = page.getByTestId('strategy-studio');
  await studio.getByRole('button', { name: new RegExp(`^${version} ·`) }).click();
  await studio.getByTestId('studio-expand-report').click();
  const modal = page.getByTestId('backtest-report-modal');
  await expect(modal).toBeVisible();
  await expect(modal).toContainText(version);
  return modal;
}

test('Strategy Studio visual report links overview, comparison, trades, and audit in both languages and themes', async ({ page, market }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const pageErrors: string[] = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  const requests = await mockVisualBacktests(page);
  await login(page, market, '#strategies');
  await expect(page.getByTestId('strategy-studio').locator('[data-studio-module]')).toHaveCount(7);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  const initialOverflow = await page.evaluate(() => document.body.style.overflow);
  const modal = await openVisualReport(page, 'visual-v1');
  await expect(modal.getByRole('heading', { name: '回測詳細報告' })).toBeVisible();
  await expect(modal.getByTestId('report-tab-overview')).toHaveAttribute('aria-selected', 'true');
  await expect(modal.getByTestId('report-kpi-grid').locator('dt')).toHaveCount(5);
  await expect(modal.getByText(/PSR >99\.9%/)).toBeVisible();
  await expect(modal.getByText(/PSR 100\.0%/)).toHaveCount(0);
  const equityPane = modal.getByTestId('backtest-equity-pane');
  await expect(equityPane.locator('canvas').first()).toBeVisible();
  await expect(equityPane.getByTestId('bomfin-chart-badge')).toBeVisible();
  await expect(modal.getByTestId('backtest-drawdown-pane').locator('canvas').first()).toBeVisible();
  await expect(modal.getByTestId('backtest-year-strip')).toContainText(/2023.*2024/);

  const dollars = modal.getByTestId('backtest-unit-usd');
  const percent = modal.getByTestId('backtest-unit-pct');
  const log = modal.getByTestId('backtest-scale-log');
  await dollars.click();
  await expect(dollars).toHaveAttribute('aria-pressed', 'true');
  await log.click();
  await expect(log).toHaveAttribute('aria-pressed', 'true');
  await percent.click();
  await expect(percent).toHaveAttribute('aria-pressed', 'true');
  await log.click();
  await expect(log).toHaveAttribute('aria-pressed', 'false');

  const heatmap = modal.getByTestId('backtest-monthly-heatmap');
  await heatmap.getByTestId('heatmap-cell-2024-05').click();
  const activeMonth = heatmap.getByTestId('heatmap-active-month');
  const tooltip = equityPane.getByTestId('backtest-chart-tooltip');
  await expect(activeMonth).toHaveText(/^2024-05\b/);
  await expect(tooltip).toContainText('2024 年 5 月');
  await heatmap.getByTestId('heatmap-clear-selection').click();
  await expect(activeMonth).toHaveCount(0);
  await expect(tooltip).toHaveCount(0);

  const select = modal.getByTestId('backtest-compare-select');
  const comparisonLegend = modal.locator('.studio-report-chart-legend').getByText(/compare-v1/);
  await expect(select.locator(`option[value="${comparisonReportId}"]`)).toContainText('compare-v1');
  expect(requests.comparisonFetches).toBe(0);
  await select.selectOption(comparisonReportId);
  await expect(comparisonLegend).toBeVisible();
  expect(requests.comparisonFetches).toBe(1);
  await select.selectOption('');
  await expect(comparisonLegend).toHaveCount(0);
  await select.selectOption(comparisonReportId);
  await expect(comparisonLegend).toBeVisible();
  await expect(select).toHaveAttribute('aria-busy', 'false');
  expect(requests.comparisonFetches).toBe(1);
  const backtestStorageKeys = await page.evaluate((markers) => {
    const find = (storage: Storage) => Object.keys(storage).filter((key) =>
      /backtest/i.test(key) || markers.some((marker) => storage.getItem(key)?.includes(marker)));
    return { local: find(localStorage), session: find(sessionStorage) };
  }, [primaryReportId, comparisonReportId, 'visual-v1', 'compare-v1']);
  expect(backtestStorageKeys).toEqual({ local: [], session: [] });

  await modal.getByTestId('report-tab-trades').click();
  await expect(modal.getByTestId('backtest-trades-tab')).toBeVisible();
  const trades = modal.getByTestId('backtest-trades-table');
  await expect(trades).toBeVisible();
  await trades.getByTestId('trade-inspect-NVDA').click();
  await expect(modal).toBeHidden();
  await expect(page).toHaveURL(/#stock\/NVDA$/);
  await expect(page.getByTestId('cockpit-verdict-bar')).toBeVisible();

  await page.getByTestId('nav-strategies').click();
  await openVisualReport(page, 'visual-v1');
  await modal.getByTestId('report-tab-audit').click();
  for (const id of [
    'audit-plateau-chart', 'audit-outlier-stress', 'audit-regime-table', 'audit-filter-funnel', 'audit-statistical-rigor',
  ]) await expect(modal.getByTestId(id)).toBeVisible();
  await expect(modal.getByTestId('audit-plateau-chart')).toContainText('atr_multiple');
  await expect(modal.getByTestId('audit-statistical-rigor')).toContainText(/20\s*\/\s*20/);
  await modal.getByTestId('report-modal-close').click();

  await page.getByRole('button', { name: /切換介面語言/ }).click();
  await page.getByRole('button', { name: 'Toggle Light / Dark Theme' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await openVisualReport(page, 'visual-v1');
  await expect(modal.getByRole('heading', { name: 'Backtest report' })).toBeVisible();
  await expect(modal.getByTestId('report-tab-overview')).toHaveText('Overview & curves');
  await expect(equityPane.locator('canvas').first()).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('hidden');
  await page.keyboard.press('Escape');
  await expect(modal).toBeHidden();
  expect(initialOverflow).not.toBe('hidden');
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe(initialOverflow);
  expect(pageErrors).toEqual([]);
});

test('Strategy Studio submits collapsed execution assumptions and shows legacy audit evidence', async ({ page, market }) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  const requests = await mockVisualBacktests(page);
  await login(page, market, '#strategies');
  const studio = page.getByTestId('strategy-studio');
  const assumptions = studio.getByText('執行假設', { exact: true });
  const profile = studio.getByLabel('成本模型');
  const capital = studio.getByLabel('初始資金（美元）');
  await expect(profile).toBeHidden();
  await expect(capital).toBeHidden();
  await assumptions.click();
  await profile.selectOption('conservative_institutional');
  await capital.fill('250000');
  await assumptions.click();
  await expect(profile).toBeHidden();
  await expect(capital).toBeHidden();
  await studio.getByRole('button', { name: '執行回測', exact: true }).click();
  await expect.poll(() => requests.submissions).toEqual([expect.objectContaining({
    cost_profile: 'conservative_institutional', initial_capital: 250000,
  })]);
  await expect(studio.getByRole('button', { name: /^submitted-v1 ·/ })).toHaveAttribute('aria-pressed', 'true');

  const modal = await openVisualReport(page, 'legacy-v1');
  await expect(modal.getByTestId('report-legacy-fallback')).toBeVisible();
  await expect(modal.getByTestId('backtest-equity-pane')).toHaveCount(0);
  await modal.getByTestId('report-tab-audit').click();
  await expect(modal.getByTestId('report-tab-audit')).toHaveAttribute('aria-selected', 'true');
  await expect(modal.getByTestId('audit-plateau-chart')).toContainText('atr_multiple');
  expect(pageErrors).toEqual([]);
});

test('Strategy Studio full report fits a 390px viewport in dark and light themes', async ({ page, market }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockVisualBacktests(page);
  await login(page, market, '#strategies');

  for (const theme of ['dark', 'light']) {
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const modal = await openVisualReport(page, 'visual-v1');
    await expect(modal.getByTestId('backtest-equity-pane').locator('canvas').first()).toBeVisible();
    for (const tab of ['overview', 'trades', 'audit']) {
      const tabButton = modal.getByTestId(`report-tab-${tab}`);
      await tabButton.click();
      await expect(tabButton).toHaveAttribute('aria-selected', 'true');
      await expect.poll(() => page.evaluate(() =>
        document.documentElement.scrollWidth - window.innerWidth), { message: `${theme} ${tab} horizontal overflow` })
        .toBeLessThanOrEqual(0);
    }
    await modal.getByTestId('report-modal-close').click();
    if (theme === 'dark') await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  }
});

import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ barsEnabled: true, ignoreHTTPSErrors: true, trace: 'off' });

async function login(
  page: Page,
  market: { origin: string; command: (action: string) => Promise<Record<string, unknown>> },
  hash = '#stock/NVDA',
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

function mockUniversePayload() {
  return {
    source_mode: 'manual',
    candidates: [
      {
        instrument: {
          symbol: 'NVDA',
          name: 'NVIDIA Corporation',
          instrument_id: '33333333-3333-4333-8333-333333333333',
        },
        observation: {
          observation_id: 'obs-nvda',
          instrument: '33333333-3333-4333-8333-333333333333',
          reason: 'Stage 2 候選',
          observed_at: '2026-12-04T21:00:00Z',
          expires_at: '2026-12-11T21:00:00Z',
        },
        evidence: [],
      },
      {
        instrument: {
          symbol: 'AAPL',
          name: 'Apple Inc.',
          instrument_id: '11111111-1111-4111-8111-111111111111',
        },
        observation: {
          observation_id: 'obs-aapl',
          instrument: '11111111-1111-4111-8111-111111111111',
          reason: '大型權值觀察',
          observed_at: '2026-12-04T21:00:00Z',
          expires_at: '2026-12-11T21:00:00Z',
        },
        evidence: [],
      },
      {
        instrument: {
          symbol: 'MSFT',
          name: 'Microsoft Corporation',
          instrument_id: '22222222-2222-4222-8222-222222222222',
        },
        observation: {
          observation_id: 'obs-msft',
          instrument: '22222222-2222-4222-8222-222222222222',
          reason: '雲端趨勢觀察',
          observed_at: '2026-12-04T21:00:00Z',
          expires_at: '2026-12-11T21:00:00Z',
        },
        evidence: [],
      },
    ],
  };
}

function mockAccountPayload() {
  return {
    mode: 'paper',
    source: 'alpaca',
    as_of: '2026-12-04T21:00:00Z',
    quality: 'fresh',
    controls_connected: false,
    account: {
      equity: { amount: '150000.00', currency: 'USD' },
      buying_power: { amount: '112500.00', currency: 'USD' },
    },
    broker_observation: {
      quality: 'fresh',
      reason: null,
      observation: {
        capture_id: 'cap-1',
        source: 'alpaca',
        as_of: '2026-12-04T21:00:00Z',
        received_at: '2026-12-04T21:00:01Z',
        complete: true,
        reasons: [],
        account: {
          equity: '150000.00',
          buying_power: '112500.00',
          currency: 'USD',
          cash: '112500.00',
          status: 'ACTIVE',
          trading_blocked: false,
          account_blocked: false,
        },
        positions: [
          {
            symbol: 'NVDA',
            quantity: '100',
            market_value: '14200.00',
            mapping: 'matched',
          },
        ],
        orders: [],
        max_weight: '0.20',
      },
    },
    gross_exposure: '37500.00',
    paused: false,
    entry_ready: false,
    protection_authorized: false,
    mismatches: [],
    positions: [
      {
        instrument_id: '33333333-3333-4333-8333-333333333333',
        quantity: '100',
      },
    ],
    orders: [
      {
        order_id: 'ord-nvda-1',
        intent_id: 'int-nvda-1',
        instrument: 'NVDA',
        side: 'buy',
        quantity: '100',
        filled_quantity: '100',
        fill_price: '135.00',
        status: 'filled',
      },
    ],
  };
}

function generateTradingDays(count: number): string[] {
  const days: string[] = [];
  const cursor = new Date('2026-09-01T00:00:00Z');
  while (days.length < count) {
    const dow = cursor.getUTCDay();
    if (dow !== 0 && dow !== 6) {
      days.push(cursor.toISOString().slice(0, 10));
    }
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return days;
}

function mockDailyAnnotations(symbol: string, lens = 'jlaw_vcp') {
  const days = generateTradingDays(30);
  const basePrice = symbol === 'AAPL' ? 210 : symbol === 'MSFT' ? 420 : 132;
  const bars = days.map((day, idx) => {
    const wave = Math.sin(idx / 3.5) * 2.5 + idx * 0.35;
    const open = basePrice + wave - 0.8;
    const close = basePrice + wave + (idx % 3 === 0 ? 1.1 : -0.4);
    const high = Math.max(open, close) + 1.4;
    const low = Math.min(open, close) - 1.2;
    return {
      day,
      open: open.toFixed(2),
      high: high.toFixed(2),
      low: low.toFixed(2),
      close: close.toFixed(2),
      volume: String(38000000 + idx * 450000),
    };
  });
  const lastBar = bars[bars.length - 1];
  const lastClose = Number(lastBar.close);
  const pivot = (lastClose + 1.2).toFixed(2);
  const antiChase = (Number(pivot) * 1.03).toFixed(2);
  const stop = (Number(pivot) - 6.0).toFixed(2);
  const target = (Number(pivot) + 18.0).toFixed(2);

  const profileBuckets = Array.from({ length: 24 }, (_, idx) => {
    const low = basePrice - 4 + idx * 0.85;
    const high = low + 0.85;
    const share = idx === 14 ? 0.14 : 0.02 + ((idx * 7) % 5) * 0.015;
    return {
      price_low: low.toFixed(2),
      price_high: high.toFixed(2),
      volume: String(Math.round(share * 800000000)),
      volume_share: share.toFixed(4),
      is_poc: idx === 14,
    };
  });

  return {
    execution_authority: 'none' as const,
    symbol,
    lens,
    timeframe: '1day',
    cutoff_day: lastBar.day,
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars,
    warnings: [],
    active_structure: {
      day: lastBar.day,
      is_complete_week: null,
      weekly: null,
      jlaw:
        lens === 'jlaw_vcp'
          ? {
              stage2: {
                checks: {
                  close_above_sma50: true,
                  sma50_above_sma150: true,
                  sma150_above_sma200: true,
                  sma50_above_sma200: true,
                  sma200_slope_positive: true,
                  at_least_30pct_above_52w_low: true,
                  at_most_25pct_below_52w_high: true,
                  relative_strength_positive: true,
                },
                pass: true,
                points: 8,
              },
              zones: [
                {
                  day: days[6],
                  price: (basePrice + 1).toFixed(2),
                  confirmed_day: days[8],
                  kind: 'support' as const,
                  low: (basePrice - 0.5).toFixed(2),
                  high: (basePrice + 1).toFixed(2),
                },
                {
                  day: days[14],
                  price: pivot,
                  confirmed_day: days[16],
                  kind: 'resistance' as const,
                  low: (Number(pivot) - 1.2).toFixed(2),
                  high: pivot,
                },
              ],
              pivot,
              anti_chase_limit: antiChase,
              extended_from_pivot: false,
              hard_stop: stop,
              risk_reward: {
                entry: pivot,
                stop,
                target,
                target_r: '3' as const,
              },
              dtl: [
                { day: days[5], price: (basePrice + 9.5).toFixed(2), confirmed_day: days[7] },
                { day: days[18], price: (basePrice + 7.2).toFixed(2), confirmed_day: days[20] },
              ],
              vcp: {
                legs: [
                  {
                    high: { day: days[5], price: (basePrice + 9.5).toFixed(2), confirmed_day: days[7] },
                    low: { day: days[11], price: (basePrice + 1.8).toFixed(2), confirmed_day: days[13] },
                    depth: '0.082',
                  },
                  {
                    high: { day: days[16], price: (basePrice + 8.8).toFixed(2), confirmed_day: days[18] },
                    low: { day: days[22], price: (basePrice + 5.2).toFixed(2), confirmed_day: days[24] },
                    depth: '0.041',
                  },
                ],
                base_depth: '0.082',
                base_weeks: '5.4',
                contracting_legs: 2,
              },
              avwap_anchor_day: days[11],
              anchored_vwap: (lastClose - 1.75).toFixed(2),
              order_flow: {
                pocket_pivot: true,
                up_down_volume_ratio: '1.68',
                close_location_value: '0.842',
                undercut_and_rally: true,
                undercut_reclaim_level: (lastClose - 3.1).toFixed(2),
              },
            }
          : null,
      qullamaggie: null,
      donchian_atr: null,
      rsi2_pullback: null,
      signal: { qualifies: true, reason: 'stage2_vcp_ready' },
      spy_regime: {
        close: '545.20',
        sma_200: '560.40',
        below_sma_200: true,
      },
    },
    historical_setups: [
      {
        signal_day: days[12],
        entry_day: days[13],
        entry_price: bars[13].open,
        entry_reason: 'vcp_breakout',
        initial_stop: (Number(bars[13].open) - 5).toFixed(2),
        shares: 200,
        realized_r: '2.4',
        exit: {
          day: days[21],
          price: (Number(bars[13].open) + 12).toFixed(2),
          reason: 'trailing_ema21',
          hard_stop: false,
        },
      },
    ],
    overlays: {
      series: {
        ema21: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 1.5).toFixed(2) })),
        sma50: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 4.0).toFixed(2) })),
        sma200: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 12.0).toFixed(2) })),
        rs_line: bars.map((b, i) => ({ time: b.day, value: (0.24 + i * 0.002).toFixed(4) })),
      },
      anchored_vwap: bars.slice(11).map((b) => ({
        time: b.day,
        value: (Number(b.close) - 1.8).toFixed(2),
        anchor_day: days[11],
      })),
      markers: [
        {
          day: days[19],
          rs_blue_dot: true,
          pocket_pivot: false,
          undercut_and_rally: false,
          undercut_reclaim_level: null,
        },
        {
          day: days[27],
          rs_blue_dot: false,
          pocket_pivot: true,
          undercut_and_rally: true,
          undercut_reclaim_level: (lastClose - 3.1).toFixed(2),
        },
      ],
      volume_profile: profileBuckets,
    },
  };
}

function mockWeeklyIncompleteAnnotations(symbol: string) {
  const weeks = [
    { start: '2026-10-12', end: '2026-10-16', complete: true, o: 128, h: 135, l: 126, c: 133 },
    { start: '2026-10-19', end: '2026-10-23', complete: true, o: 133, h: 138, l: 131, c: 137 },
    { start: '2026-10-26', end: '2026-10-30', complete: true, o: 137, h: 141, l: 135, c: 139 },
    { start: '2026-11-02', end: '2026-11-06', complete: true, o: 139, h: 143, l: 137, c: 141 },
    { start: '2026-11-09', end: '2026-11-11', complete: false, o: 141, h: 144, l: 139, c: 142.5 },
  ];
  const bars = weeks.map((w, idx) => ({
    day: w.end,
    start_day: w.start,
    week_start: w.start,
    open: w.o.toFixed(2),
    high: w.h.toFixed(2),
    low: w.l.toFixed(2),
    close: w.c.toFixed(2),
    volume: String(w.complete ? 190000000 : 88000000),
    is_complete_week: w.complete,
    sma10w: w.complete ? (130 + idx).toFixed(2) : null,
    sma30w: w.complete ? (120 + idx * 0.8).toFixed(2) : null,
    sma40w: w.complete ? (114 + idx * 0.6).toFixed(2) : null,
    sma30w_slope: w.complete ? '0.0245' : null,
    stage: 2 as const,
    three_weeks_tight: w.complete ? true : null,
    base_depth: w.complete ? '0.115' : null,
    volume_ratio_10w: w.complete ? '1.18' : null,
    dry_volume: w.complete ? false : null,
    sma30w_breakdown: w.complete ? false : null,
  }));
  const last = bars[bars.length - 1];
  return {
    execution_authority: 'none' as const,
    symbol,
    lens: 'jlaw_vcp' as const,
    timeframe: '1week' as const,
    cutoff_day: last.day,
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars,
    warnings: ['當週尚未收盤，量能枯竭與 SMA30W 跌破判定已維持空值。'],
    active_structure: {
      day: last.day,
      is_complete_week: false,
      weekly: last,
      jlaw: null,
      qullamaggie: null,
      donchian_atr: null,
      rsi2_pullback: null,
      signal: null,
      spy_regime: {
        close: '590.00',
        sma_200: '550.00',
        below_sma_200: false,
      },
    },
    historical_setups: [],
    overlays: {
      series: {
        sma10w: bars.map((b) => ({ time: b.day, value: b.sma10w })),
        sma30w: bars.map((b) => ({ time: b.day, value: b.sma30w })),
        sma40w: bars.map((b) => ({ time: b.day, value: b.sma40w })),
      },
      anchored_vwap: [],
      markers: [],
      volume_profile: [],
    },
  };
}

async function setupCommonRoutes(page: Page) {
  await page.route('**/v1/universe', (route) =>
    route.fulfill({ json: mockUniversePayload() }),
  );
  await page.route('**/v1/macro**', (route) =>
    route.fulfill({
      json: {
        schema_version: '1.0',
        observed_at: '2026-12-04T21:00:00Z',
        as_of: '2026-12-04',
        points: [],
      },
    }),
  );
  await page.route('**/v1/capabilities**', (route) =>
    route.fulfill({
      json: {
        schema_version: '1.0',
        checked_at: '2026-12-04T21:00:00Z',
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
        instrument_id: '33333333-3333-4333-8333-333333333333',
        timeframe: { count: 1, unit: 'minute' },
        source_coverage: 'sip',
        computed_by: 'local',
        series: [],
        statuses: [],
      },
    }),
  );
  await page.route('**/v1/account', (route) =>
    route.fulfill({ json: mockAccountPayload() }),
  );
  await page.route('**/v1/strategies/chart-annotations**', (route) => {
    const url = new URL(route.request().url());
    const symbol = url.searchParams.get('symbol') ?? 'NVDA';
    const timeframe = url.searchParams.get('timeframe') ?? '1day';
    const lens = url.searchParams.get('lens') ?? 'jlaw_vcp';
    if (timeframe === '1week') {
      return route.fulfill({ json: mockWeeklyIncompleteAnnotations(symbol) });
    }
    return route.fulfill({ json: mockDailyAnnotations(symbol, lens) });
  });
  await page.route('**/v1/strategies/breadth', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        cutoff_day: '2026-10-12',
        track_a: {
          SPY: {
            close: '545.20',
            sma50: '552.10',
            sma200: '560.40',
            above_sma50: false,
            above_sma200: false,
            sma50_slope_positive: false,
          },
        },
        track_b: {
          sectors: [],
          sector_pct_above_sma50: '0.27',
          sector_pct_above_sma200: '0.36',
          reference_symbols: ['SPY', 'QQQ'],
          reference_pct_above_sma50: '0.25',
        },
        regime: 'defensive',
        exposure_cap: 25,
        degraded: false,
        missing_symbols: [],
        coverage_ratio: '1.0',
      },
    }),
  );
  await page.route('**/v1/strategies/pinescript**', (route) => {
    const url = new URL(route.request().url());
    const lens = url.searchParams.get('lens') ?? 'jlaw_vcp';
    return route.fulfill({
      json: {
        execution_authority: 'none',
        lens,
        version: 5,
        script: '//@version=5\nindicator("GabFin JLaw VCP Reference", overlay=true)\nplot(ta.ema(close, 21))',
        caveat: '此 PineScript 僅為視覺參考，與本機嚴格因果 Parquet 計算可能因供應商除權息口徑而有細微差異。',
      },
    });
  });
  await page.route('**/v1/chat', (route) => {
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
    return route.fulfill({
      json: {
        answer: 'JLaw 視角回覆',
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

    return { scrollWidth, innerWidth, sub12pxCount, rules };
  });

  expect(result.scrollWidth, `${label} horizontal overflow`).toBeLessThanOrEqual(result.innerWidth);
  expect(result.sub12pxCount, `${label} sub-12px font`).toBe(0);
  expect(result.rules, `${label} CSS gradients`).toEqual([]);
}

test('Swing D/W charts render overlays in Dark & Light modes, toggle layers, show incomplete week honestly, and run What-If + PineScript + Inspector collapse', async ({
  page,
  market,
}) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on('pageerror', (err) => pageErrors.push(err.message));
  await setupCommonRoutes(page);

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');

  // Record console errors after pre-login /session 401 completes
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  // Default 1m tab is active on initial load
  await expect(page.getByTestId('tf-1m')).toHaveAttribute('aria-pressed', 'true');

  // Switch to D 日K
  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('tf-1day')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('swing-chart-workspace')).toBeVisible();
  await expect(page.getByTestId('swing-candle-canvas').locator('canvas').first()).toBeVisible();
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('NVDA · 日');
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('已調整拆股');

  // Verify default 4 core layers ON and 4 advanced layers OFF
  for (const core of ['ma', 'zones', 'patterns', 'rr']) {
    await expect(page.getByTestId(`layer-toggle-${core}`)).toHaveAttribute('aria-pressed', 'true');
  }
  for (const adv of ['avwap', 'vpfr', 'flow', 'dtl']) {
    await expect(page.getByTestId(`layer-toggle-${adv}`)).toHaveAttribute('aria-pressed', 'false');
  }

  // Toggle all 4 advanced layers ON cleanly
  for (const adv of ['avwap', 'vpfr', 'flow', 'dtl']) {
    await page.getByTestId(`layer-toggle-${adv}`).click();
    await expect(page.getByTestId(`layer-toggle-${adv}`)).toHaveAttribute('aria-pressed', 'true');
  }
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('AVWAP');

  // Verify Inspector Stage 2 (8/8), Order-Flow Proxy, Open Position, What-If, SPY<SMA200, Honest Earnings
  await expect(page.getByTestId('inspector-stage2-score')).toHaveText('8/8');
  await expect(page.getByTestId('inspector-vcp-legs')).toContainText('2 段');
  await expect(page.getByTestId('flow-ud-ratio')).toHaveText('1.68×');
  await expect(page.getByTestId('flow-clv')).toHaveText('84.2%');
  await expect(page.getByTestId('flow-pp')).toContainText('觸發 PP');
  await expect(page.getByTestId('flow-ur')).toContainText('$');
  await expect(page.getByTestId('flow-avwap')).toContainText('$');

  // Live equity ($150,000) & USD gross_exposure ($37,500 -> 25%) hydrated; open NVDA position without avg_entry_price shows 成本未知
  await expect(page.getByTestId('whatif-equity')).toHaveValue('150000');
  await expect(page.getByTestId('whatif-exposure')).toHaveValue('25');
  await expect(page.getByTestId('inspector-open-position')).toContainText('100 股');
  await expect(page.getByTestId('inspector-open-position')).toContainText('成本未知');

  // SPY < SMA200 warning & honest earnings notice
  await expect(page.getByTestId('spy-regime-warning')).toContainText('SPY < SMA200');
  await expect(page.getByTestId('earnings-honest-notice')).toHaveText('財報日未接入・下單前請核對');

  // Update What-If inputs and verify calculation updates dynamically
  await page.getByTestId('whatif-equity').fill('200000');
  await page.getByTestId('whatif-risk').selectOption('1.0');
  await page.getByTestId('whatif-exposure').fill('20');
  await page.getByTestId('whatif-entry').fill('150.00');
  await page.getByTestId('whatif-stop').fill('140.00');
  // 200,000 * 1% / (150 - 140) = 200 shares; weight = 30,000 / 200,000 = 15.0%; max loss = $2,000.00; total = 35.0%
  await expect(page.getByTestId('whatif-shares')).toHaveText('200 股');
  await expect(page.getByTestId('whatif-weight')).toHaveText('15.0%');
  await expect(page.getByTestId('whatif-max-loss')).toHaveText('$2,000.00');
  await expect(page.getByTestId('whatif-total-exposure')).toHaveText('35.0%');

  // Copy PineScript fetches /v1/strategies/pinescript and displays honest caveat
  await page.getByTestId('action-copy-pinescript').click();
  await expect(page.getByTestId('pinescript-caveat')).toContainText('視覺參考');

  // Check Dark theme invariants at 1440x900
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await assertLayoutInvariants(page, '1440x900 dark daily');

  // Switch to Light theme and check invariants
  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await assertLayoutInvariants(page, '1440x900 light daily');

  // Switch to W 週K and verify incomplete week badge + honest null dry_volume / sma30w_breakdown
  await page.getByTestId('tf-1week').click();
  await expect(page.getByTestId('incomplete-week-badge')).toHaveText('當週未收盤');
  await expect(page.getByTestId('inspector-incomplete-week')).toContainText('當週未收盤');
  await expect(page.getByTestId('weekly-dry-volume')).toHaveText('—');
  await expect(page.getByTestId('weekly-sma30w-breakdown')).toHaveText('—');
  await expect(page.getByTestId('swing-warnings')).toContainText('當週尚未收盤');

  // Collapsible Inspector toggles sidebar visibility and expands chart
  const chartBefore = (await page.getByTestId('swing-candle-canvas').boundingBox())!.width;
  await page.getByTestId('inspector-collapse-toggle').click();
  await expect(page.getByTestId('stock-inspector-aside')).toBeHidden();
  await expect(page.getByTestId('inspector-collapse-toggle')).toHaveText('展開側欄');
  await expect
    .poll(async () => (await page.getByTestId('swing-candle-canvas').boundingBox())!.width)
    .toBeGreaterThan(chartBefore);
  await page.getByTestId('inspector-collapse-toggle').click();
  await expect(page.getByTestId('stock-inspector-aside')).toBeVisible();

  // Quick Action: Ask AI JLaw lens opens ChatDrawer with jlaw_vcp lens + NVDA context
  await page.getByTestId('action-ask-ai').click();
  await expect(page.getByRole('complementary', { name: '聊天助手' })).toBeVisible();
  await expect(page.getByTestId('chat-playbook-lens')).toHaveValue('jlaw_vcp');
  await expect(page.getByLabel('聊天訊息', { exact: true })).toHaveValue(/NVDA/);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('complementary', { name: '聊天助手' })).toBeVisible();
  await page.getByRole('button', { name: '關閉聊天', exact: true }).click();
  await expect(page.getByRole('complementary', { name: '聊天助手' })).toBeHidden();

  // Mobile 390x844 layout check (switch back to D 日K so full inspector renders)
  await page.getByTestId('tf-1day').click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('swing-chart-workspace')).toBeVisible();
  await assertLayoutInvariants(page, '390x844 mobile daily');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('Keyboard tab navigation switches watchlist, ignores input focus, and keeps triage removed', async ({
  page,
  market,
}) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  let triageRequests = 0;

  page.on('pageerror', (err) => pageErrors.push(err.message));
  page.on('request', (req) => {
    if (req.url().includes('/v1/strategies/triage')) triageRequests++;
  });
  await setupCommonRoutes(page);

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');

  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  // Switch to D 日K and verify triage UI & numeric triage shortcuts are gone
  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-chart-workspace')).toBeVisible();
  await expect(page.locator('[data-testid^="triage-btn-"]')).toHaveCount(0);
  await expect(page.locator('[data-testid^="ticker-triage-"]')).toHaveCount(0);

  await page.locator('h1').click();
  await page.keyboard.press('1');
  await page.keyboard.press('2');
  await page.keyboard.press('3');
  expect(triageRequests).toBe(0);

  // Focus topbar add-ticker input and type '1' and ' ' -> MUST NOT switch symbol!
  const addInput = page.getByTestId('stock-tab-add-input');
  await addInput.focus();
  await addInput.press('2');
  await addInput.press(' ');
  await expect(addInput).toHaveValue('2 ');
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');

  // Focus What-If equity input and press '3' -> stays on NVDA without triage requests
  const equity = page.getByTestId('whatif-equity');
  await equity.focus();
  await equity.press('3');
  expect(triageRequests).toBe(0);

  // Blur input and test Space on a focused <button> MUST trigger the button rather than skipping tickers
  const collapseBtn = page.getByTestId('inspector-collapse-toggle');
  await collapseBtn.focus();
  await page.keyboard.press('Space');
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('stock-inspector-aside')).toBeHidden();
  await page.keyboard.press('Space');
  await expect(page.getByTestId('stock-inspector-aside')).toBeVisible();

  // Blur button and press Space -> switches to next watchlist symbol (AAPL) while keeping D 日K mode!
  await page.locator('h1').click();
  await page.keyboard.press('Space');
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
  await expect(page.getByTestId('tf-1day')).toHaveAttribute('aria-pressed', 'true');

  // ArrowDown -> MSFT; ArrowUp -> back to AAPL
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('selected-symbol')).toHaveText('MSFT');
  await page.keyboard.press('ArrowUp');
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');

  // Quick action: go to account navigates to #account
  await page.getByTestId('action-goto-account').click();
  await expect(page).toHaveURL(/#account$/);

  expect(triageRequests).toBe(0);
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('Demo mode D/W switch displays honest unpaired notice without fabricating candles', async ({
  page,
}) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/#stock/AAPL');
  await expect(page.getByTestId('tf-1m')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-chart-unpaired')).toContainText(
    '需連線已登入工作台以讀取本機日／週線因果資料',
  );
  await expect(page.getByTestId('swing-candle-canvas')).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test('BF 3C badge replaces TradingView chart branding, 1m live hydrates from 1min history, and expanded limits are requested', async ({
  page,
  market,
}) => {
  const seenParams: Array<{ timeframe: string; limit: string }> = [];
  await setupCommonRoutes(page);
  await page.route('**/v1/strategies/chart-annotations**', (route) => {
    const url = new URL(route.request().url());
    const symbol = url.searchParams.get('symbol') ?? 'NVDA';
    const timeframe = url.searchParams.get('timeframe') ?? '1day';
    const lens = url.searchParams.get('lens') ?? 'jlaw_vcp';
    const limit = url.searchParams.get('limit') ?? '';
    seenParams.push({ timeframe, limit });
    if (timeframe === '1week') {
      return route.fulfill({ json: mockWeeklyIncompleteAnnotations(symbol) });
    }
    if (timeframe === '1day') {
      return route.fulfill({ json: mockDailyAnnotations(symbol, lens) });
    }
    const baseSec = Math.floor(Date.parse('2026-11-12T14:30:00Z') / 1000);
    const step = timeframe === '4hour' ? 14400 : 60;
    const intraday_candles = Array.from({ length: 30 }, (_, idx) => {
      const c = 150 + idx * 0.25;
      return {
        time: baseSec + idx * step,
        day: '2026-11-12',
        et_date: '2026-11-12',
        et_time: `${String(9 + Math.floor((30 + idx) / 60)).padStart(2, '0')}:${String((30 + idx) % 60).padStart(2, '0')}`,
        session_tag: 'rth' as const,
        open: (c - 0.1).toFixed(2),
        high: (c + 0.3).toFixed(2),
        low: (c - 0.2).toFixed(2),
        close: c.toFixed(2),
        volume: '125000',
      };
    });
    return route.fulfill({
      json: {
        execution_authority: 'none',
        symbol,
        lens,
        timeframe,
        cutoff_day: '2026-11-12',
        price_scale: 'split_adjusted',
        supported_for_timeframe: false,
        bars: [],
        intraday_candles,
        session_mode: '23h',
        warnings: ['波段形態與註解僅適用於日 K / 週 K'],
        active_structure: null,
        historical_setups: [],
        overlays: { series: {}, anchored_vwap: [], markers: [], volume_profile: [] },
      },
    });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');

  // 1m live hydrates immediately from 1min REST history (never shows unavailable placeholder!)
  await expect(page.getByTestId('tf-1m')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('swing-chart-workspace')).toBeVisible();
  await expect(page.getByTestId('bomfin-chart-badge')).toBeVisible();
  await expect(page.getByText('尚無可靠 K 線資料')).toHaveCount(0);
  await expect(page.getByTestId('swing-chart-workspace')).not.toContainText('TradingView Lightweight Charts');
  await expect(page.getByTestId('footer-licenses-link')).toBeVisible();

  // Switch to 4H, D, W and verify expanded limits
  await page.getByTestId('tf-4hour').click();
  await expect(page.getByTestId('tf-4hour')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('bomfin-chart-badge')).toBeVisible();

  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('tf-1day')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('tf-1week').click();
  await expect(page.getByTestId('tf-1week')).toHaveAttribute('aria-pressed', 'true');

  expect(seenParams.some((p) => p.timeframe === '1min' && p.limit === '1200')).toBe(true);
  expect(seenParams.some((p) => p.timeframe === '4hour' && p.limit === '750')).toBe(true);
  expect(seenParams.some((p) => p.timeframe === '1day' && p.limit === '1260')).toBe(true);
  expect(seenParams.some((p) => p.timeframe === '1week' && p.limit === '520')).toBe(true);
});

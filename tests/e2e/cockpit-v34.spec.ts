import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ barsEnabled: true, ignoreHTTPSErrors: true, trace: 'off' });

const INSTRUMENT_NVDA = '33333333-3333-4333-8333-333333333333';
const INSTRUMENT_AAPL = '11111111-1111-4111-8111-111111111111';
const SNAPSHOT_UUID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const EVIDENCE_UUID = '44444444-5555-4666-8777-888888888888';
const COUNTER_UUID = '99999999-aaaa-4bbb-8ccc-dddddddddddd';
const CARD_SHA256 = 'a'.repeat(64);
const PREFIXED_SNAPSHOT = `snap:${SNAPSHOT_UUID}`;

function generateTradingDays(count: number): string[] {
  const days: string[] = [];
  const cursor = new Date('2026-09-01T00:00:00Z');
  while (days.length < count) {
    const dow = cursor.getUTCDay();
    if (dow !== 0 && dow !== 6) days.push(cursor.toISOString().slice(0, 10));
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return days;
}

const DAILY_DAYS = generateTradingDays(40);

function mockDailyAnnotations(symbol: string, lens = 'jlaw_vcp') {
  const basePrice = symbol === 'AAPL' ? 210 : 140;
  const bars = DAILY_DAYS.map((day, idx) => {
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
  const stop = (Number(pivot) - 6.0).toFixed(2);
  const target = (Number(pivot) + 18.0).toFixed(2);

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
    earnings: {
      symbol,
      configured: true,
      next_date: '2026-11-19',
      days_to_earnings: 2,
      earnings_risk_flag: true,
      notice: null,
    },
    active_structure: {
      day: lastBar.day,
      is_complete_week: null,
      weekly: null,
      jlaw:
        lens === 'none'
          ? null
          : {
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
                  day: DAILY_DAYS[8],
                  price: (basePrice + 1).toFixed(2),
                  confirmed_day: DAILY_DAYS[10],
                  kind: 'support' as const,
                  low: (basePrice - 0.5).toFixed(2),
                  high: (basePrice + 1).toFixed(2),
                },
              ],
              pivot,
              anti_chase_limit: (Number(pivot) * 1.03).toFixed(2),
              extended_from_pivot: false,
              hard_stop: stop,
              risk_reward: { entry: pivot, stop, target, target_r: '3' as const },
              dtl: [
                { day: DAILY_DAYS[6], price: (basePrice + 9.5).toFixed(2), confirmed_day: DAILY_DAYS[8] },
                { day: DAILY_DAYS[20], price: (basePrice + 7.2).toFixed(2), confirmed_day: DAILY_DAYS[22] },
              ],
              vcp: {
                legs: [
                  {
                    high: { day: DAILY_DAYS[6], price: (basePrice + 9.5).toFixed(2), confirmed_day: DAILY_DAYS[8] },
                    low: { day: DAILY_DAYS[14], price: (basePrice + 1.8).toFixed(2), confirmed_day: DAILY_DAYS[16] },
                    depth: '0.082',
                  },
                  {
                    high: { day: DAILY_DAYS[18], price: (basePrice + 8.8).toFixed(2), confirmed_day: DAILY_DAYS[20] },
                    low: { day: DAILY_DAYS[26], price: (basePrice + 5.2).toFixed(2), confirmed_day: DAILY_DAYS[28] },
                    depth: '0.041',
                  },
                ],
                base_depth: '0.082',
                base_weeks: '5.4',
                contracting_legs: 2,
              },
              avwap_anchor_day: DAILY_DAYS[12],
              anchored_vwap: (lastClose - 1.75).toFixed(2),
              order_flow: {
                pocket_pivot: true,
                up_down_volume_ratio: '1.68',
                close_location_value: '0.842',
                undercut_and_rally: true,
                undercut_reclaim_level: (lastClose - 3.1).toFixed(2),
              },
            },
      qullamaggie: null,
      donchian_atr: null,
      rsi2_pullback: null,
      signal: { qualifies: true, reason: 'stage2_vcp_ready' },
      spy_regime: { close: '588.20', sma_200: '550.40', below_sma_200: false },
    },
    historical_setups: [],
    overlays: {
      series: {
        ema21: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 1.5).toFixed(2) })),
        sma50: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 4.0).toFixed(2) })),
        sma200: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 12.0).toFixed(2) })),
        rs_line: bars.map((b, i) => ({ time: b.day, value: (0.24 + i * 0.002).toFixed(4) })),
      },
      anchored_vwap: bars.slice(12).map((b) => ({
        time: b.day,
        value: (Number(b.close) - 1.8).toFixed(2),
        anchor_day: DAILY_DAYS[12],
      })),
      markers: [],
      volume_profile: [
        { price_low: '140.00', price_high: '141.00', volume: '5000000', volume_share: '0.25', is_poc: true },
      ],
    },
  };
}

function mockIntradayAnnotations(symbol: string, timeframe: string, sessionMode: string) {
  const base = Date.UTC(2026, 9, 15, sessionMode === 'rth' ? 13 : 8, 30) / 1000;
  const intraday_candles = Array.from({ length: 16 }, (_, idx) => {
    const close = 152 + Math.sin(idx / 3) * 1.4;
    const hour = 9 + Math.floor((30 + idx * 5) / 60);
    const min = (30 + idx * 5) % 60;
    return {
      time: base + idx * 300,
      day: '2026-10-15',
      et_date: '2026-10-15',
      et_time: `${String(hour).padStart(2, '0')}:${String(min).padStart(2, '0')}`,
      session_tag: sessionMode === 'rth' ? ('rth' as const) : ('pre' as const),
      open: (close - 0.4).toFixed(2),
      high: (close + 0.6).toFixed(2),
      low: (close - 0.6).toFixed(2),
      close: close.toFixed(2),
      volume: String(120000 + idx * 5000),
    };
  });
  return {
    execution_authority: 'none' as const,
    symbol,
    lens: 'jlaw_vcp',
    timeframe,
    cutoff_day: '2026-10-15',
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: false,
    bars: [],
    intraday_candles,
    session_mode: sessionMode,
    warnings: [],
    active_structure: null,
    historical_setups: [],
    overlays: { series: {}, anchored_vwap: [], markers: [], volume_profile: [] },
  };
}

function mockV2ResearchJob() {
  return {
    job_id: 'job-v2-0001',
    status: 'completed',
    snapshot_id: SNAPSHOT_UUID,
    role: null,
    instrument_id: INSTRUMENT_NVDA,
    result: {
      reports: {
        technical: {
          role: 'technical',
          snapshot_id: SNAPSHOT_UUID,
          verdict_summary: `Stage 2 tightening near pivot ${PREFIXED_SNAPSHOT}`,
          horizon: '2-6 weeks swing',
          invalidation: `Close below hard stop (${EVIDENCE_UUID})`,
          findings: [
            {
              text: `Dry volume inside handle; see hash ${CARD_SHA256}`,
              evidence_id: EVIDENCE_UUID,
              evidence_label: 'Daily Swing Snapshot',
            },
          ],
          counter_evidence: [
            {
              text: `Overhead supply test near prior peak (${COUNTER_UUID})`,
              evidence_id: COUNTER_UUID,
              evidence_label: 'Volume Node Resistance',
            },
          ],
          missing_data: [],
          gap_disclosures: ['quote_unavailable'],
          playbook_refs: [
            {
              card_id: 'jlaw_vcp_pivot_01',
              status: 'aligned',
              note: `Contracting volume matches ${CARD_SHA256}`,
              evidence_id: EVIDENCE_UUID,
              content_hash: CARD_SHA256,
            },
          ],
        },
      },
    },
    checks: [
      {
        role: 'technical',
        execution_result: 'success',
        reasons: [],
        model_version: 'fixture-model',
        prompt_version: 2,
        checked_at: '2026-12-08T12:00:00Z',
        snapshot_id: SNAPSHOT_UUID,
      },
    ],
    snapshot: {
      snapshot_id: SNAPSHOT_UUID,
      as_of: '2026-12-08T12:00:00Z',
      data_quality: ['bars:complete'],
    },
  };
}

interface MockConfig {
  visionEnabled?: boolean;
  translateRequests?: Array<{ articleId: string; csrf: string | undefined }>;
  annotationRequests?: Array<URLSearchParams>;
  chatPosts?: Array<Record<string, unknown>>;
  chatReply?: Record<string, unknown>;
}

async function setupRoutes(page: Page, cfg: MockConfig = {}) {
  await page.route('**/v1/universe', (route) =>
    route.fulfill({
      json: {
        source_mode: 'manual',
        candidates: [
          {
            instrument: { symbol: 'NVDA', name: 'NVIDIA Corporation', instrument_id: INSTRUMENT_NVDA },
            observation: {
              observation_id: 'obs-nvda',
              instrument: INSTRUMENT_NVDA,
              reason: 'Stage 2',
              observed_at: '2026-12-04T21:00:00Z',
              expires_at: '2026-12-11T21:00:00Z',
            },
            evidence: [],
          },
          {
            instrument: { symbol: 'AAPL', name: 'Apple Inc.', instrument_id: INSTRUMENT_AAPL },
            observation: {
              observation_id: 'obs-aapl',
              instrument: INSTRUMENT_AAPL,
              reason: 'Large Cap',
              observed_at: '2026-12-04T21:00:00Z',
              expires_at: '2026-12-11T21:00:00Z',
            },
            evidence: [],
          },
        ],
      },
    }),
  );
  await page.route('**/v1/macro**', (route) =>
    route.fulfill({ json: { schema_version: '1.0', observed_at: '2026-12-04T21:00:00Z', as_of: '2026-12-04', points: [] } }),
  );
  await page.route('**/v1/capabilities**', (route) =>
    route.fulfill({ json: { schema_version: '1.0', checked_at: '2026-12-04T21:00:00Z', sources: [] } }),
  );
  await page.route('**/v1/indicators**', (route) =>
    route.fulfill({
      json: {
        schema_version: '1.0',
        instrument_id: INSTRUMENT_NVDA,
        timeframe: { count: 1, unit: 'minute' },
        source_coverage: 'sip',
        computed_by: 'local',
        series: [],
        statuses: [],
      },
    }),
  );
  await page.route('**/v1/account', (route) =>
    route.fulfill({
      json: {
        mode: 'paper',
        source: 'alpaca',
        as_of: '2026-12-04T21:00:00Z',
        quality: 'fresh',
        controls_connected: false,
        account: { equity: { amount: '150000.00', currency: 'USD' }, buying_power: { amount: '120000.00', currency: 'USD' } },
        gross_exposure: '30000.00',
        paused: false,
        entry_ready: false,
        protection_authorized: false,
        mismatches: [],
        positions: [{ instrument_id: INSTRUMENT_NVDA, quantity: '50' }],
        orders: [],
      },
    }),
  );
  await page.route('**/v1/strategies/chart-annotations**', (route) => {
    const url = new URL(route.request().url());
    cfg.annotationRequests?.push(url.searchParams);
    const symbol = url.searchParams.get('symbol') ?? 'NVDA';
    const timeframe = url.searchParams.get('timeframe') ?? '1day';
    const lens = url.searchParams.get('lens') ?? 'jlaw_vcp';
    const sessionMode = url.searchParams.get('session_mode') ?? '23h';
    if (timeframe !== '1day' && timeframe !== '1week') {
      return route.fulfill({ json: mockIntradayAnnotations(symbol, timeframe, sessionMode) });
    }
    return route.fulfill({ json: mockDailyAnnotations(symbol, lens) });
  });
  await page.route('**/v1/strategies/breadth**', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        cutoff_day: '2026-10-20',
        track_a: { SPY: { close: '588.20', sma50: '575.00', sma200: '550.40', above_sma50: true, above_sma200: true, sma50_slope_positive: true } },
        track_b: { sectors: [], sector_pct_above_sma50: '0.73', sector_pct_above_sma200: '0.82', reference_symbols: ['SPY'], reference_pct_above_sma50: '0.75' },
        regime: 'risk_on',
        exposure_cap: 100,
        degraded: false,
        missing_symbols: [],
        coverage_ratio: '1.0',
      },
    }),
  );
  await page.route('**/v1/strategies/pinescript**', (route) =>
    route.fulfill({ json: { execution_authority: 'none', lens: 'jlaw_vcp', version: 5, script: '//@version=5', caveat: 'Ref only' } }),
  );
  const v2Job = mockV2ResearchJob();
  await page.route('**/v1/research/status', (route) =>
    route.fulfill({ json: { configured: true, reason: null } }),
  );
  await page.route('**/v1/research/jobs', (route) =>
    route.fulfill({ json: { jobs: [{ job_id: v2Job.job_id, status: 'completed', snapshot_id: SNAPSHOT_UUID, role: null, instrument_id: INSTRUMENT_NVDA, origin: 'manual', created_at: '2026-12-08T12:00:00Z' }] } }),
  );
  await page.route(`**/v1/research/jobs/${v2Job.job_id}`, (route) =>
    route.fulfill({ json: v2Job }),
  );
  await page.route('**/v1/news/NVDA', (route) =>
    route.fulfill({
      json: {
        symbol: 'NVDA',
        configured: true,
        reason: null,
        articles: [
          {
            article_id: 'art-ok',
            title: 'NVIDIA expands Blackwell data center shipments',
            summary: 'Hyperscaler demand rises in Q4.',
            url: 'https://example.com/nvda-blackwell',
            source: 'finnhub',
            publisher: 'Reuters',
            published_at: '2026-10-08T14:00:00Z',
            published_et_date: DAILY_DAYS[20],
          },
          {
            article_id: 'art-quota',
            title: 'Legacy archive headline outside range',
            summary: 'Old article body.',
            url: 'javascript:alert(1)',
            source: 'finnhub',
            publisher: 'Wire',
            published_at: '2020-01-15T14:00:00Z',
            published_et_date: '2020-01-15',
          },
        ],
      },
    }),
  );
  await page.route('**/v1/earnings/NVDA', (route) =>
    route.fulfill({
      json: {
        symbol: 'NVDA',
        configured: true,
        events: [],
        next_date: '2026-11-19',
        days_to_earnings: 2,
        earnings_risk_flag: true,
        notice: null,
      },
    }),
  );
  await page.route('**/v1/news/translate', (route) => {
    const body = route.request().postDataJSON() as { article_id: string };
    cfg.translateRequests?.push({
      articleId: body.article_id,
      csrf: route.request().headers()['x-csrf-token'],
    });
    if (body.article_id === 'art-quota') {
      return route.fulfill({ status: 429, json: { detail: 'translation_daily_cap' } });
    }
    return route.fulfill({
      json: {
        article_id: body.article_id,
        target_lang: 'zh-TW',
        title_zh: '輝達擴大 Blackwell 資料中心出貨',
        summary_zh: '第四季超大規模需求升溫。',
        cached: true,
        usage: { input_tokens: 20, output_tokens: 18 },
      },
    });
  });
  await page.route('**/v1/chat', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({
        json: {
          configured: true,
          reason: null,
          vision_enabled: cfg.visionEnabled ?? false,
          mode: 'model',
          tools: ['read_account', 'resolve_symbols', 'read_report'],
        },
      });
    }
    cfg.chatPosts?.push(route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill({
      json: cfg.chatReply ?? {
        answer: '已完成檢視。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: [],
        reports: [],
        report: null,
        chart_actions: [],
        requires_confirmation: false,
      },
    });
  });
}

async function login(page: Page, market: { origin: string; command: (a: string) => Promise<Record<string, unknown>> }, hash = '#stock/NVDA') {
  await page.goto(`${market.origin}/${hash}`);
  const modeSelect = page.getByRole('combobox', { name: '資料模式' });
  if ((await modeSelect.inputValue()) !== 'server') await modeSelect.selectOption('server');
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByRole('button', { name: '登出', exact: true })).toBeVisible();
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
      if (style.visibility === 'hidden' || style.display === 'none' || el.classList.contains('sr-only')) continue;
      const fontSize = Number.parseFloat(style.fontSize);
      if (Number.isFinite(fontSize) && fontSize < 12) sub12pxCount++;
    }
    const pattern = /gradient\(/i;
    const rules = [...document.styleSheets, ...document.adoptedStyleSheets]
      .flatMap((s) => { try { return Array.from(s.cssRules, (r) => r.cssText); } catch { return []; } })
      .filter((r) => pattern.test(r));
    return { scrollWidth, innerWidth, sub12pxCount, rules };
  });
  expect(result.scrollWidth, `${label} horizontal overflow`).toBeLessThanOrEqual(result.innerWidth);
  expect(result.sub12pxCount, `${label} sub-12px`).toBe(0);
  expect(result.rules, `${label} CSS gradients`).toEqual([]);
}

test('Cockpit presets, rule-layer memory isolation, 8 custom lines, 60-symbol LRU, Zen sizing sync, and shortcuts', async ({ page, market }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await setupRoutes(page);
  await page.addInitScript(() => {
    const symbols: Record<string, unknown> = {};
    const symbolOrder: string[] = [];
    for (let i = 1; i <= 60; i++) {
      const sym = `SYM${String(i).padStart(2, '0')}`;
      symbolOrder.push(sym);
      symbols[sym] = { customLines: [{ id: `l-${i}`, price: 10 + i, createdAt: i }] };
    }
    window.localStorage.setItem('gabfin-cockpit-prefs-v1', JSON.stringify({
      savedTimeframe: null, sessionMode: '23h', vpWindow: 60, activePreset: null,
      baseLayers: { ma: true, zones: true, patterns: true, rr: true, avwap: false, vpfr: false, flow: false, dtl: false },
      activeTab: 'checkup', presetQueries: {}, symbols, symbolOrder,
    }));
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });

  await expect(page.getByTestId('cockpit-verdict-bar')).toHaveAttribute('data-execution-authority', 'none');
  await page.getByTestId('cockpit-preset-breakout').click();
  await expect(page.getByTestId('tf-1day')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();

  // Rule-added layers apply temporarily in memory and do NOT persist into localStorage baseLayers
  const flowApplyBtn = page.getByRole('button', { name: /量價與收回訊號/ });
  await flowApplyBtn.click();
  await expect(flowApplyBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('AVWAP');

  // Alt+Click draws up to 8 custom lines and evicts oldest of 60 pre-seeded symbols (SYM01).
  // Switch immediately via ']' before 150ms debounce finishes to verify shared store prevents stale overwrite or LRU reversal.
  const canvas = page.getByTestId('swing-candle-canvas');
  await canvas.scrollIntoViewIfNeeded();
  const canvasBox = (await canvas.boundingBox())!;
  await page.keyboard.down('Alt');
  try {
    for (let i = 0; i < 10; i++) {
      await page.mouse.click(canvasBox.x + canvasBox.width * 0.45, canvasBox.y + 40 + i * 22);
    }
  } finally {
    await page.keyboard.up('Alt');
  }
  await page.keyboard.press(']');
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
  await expect.poll(async () => page.evaluate(() => {
    const raw = JSON.parse(localStorage.getItem('gabfin-cockpit-prefs-v1') || '{}');
    return {
      count: raw.symbols?.NVDA?.customLines?.length ?? 0,
      orderLen: raw.symbolOrder?.length ?? 0,
      hasOldest: Boolean(raw.symbols?.SYM01),
      flowPersisted: raw.baseLayers?.flow,
    };
  })).toEqual({ count: 8, orderLen: 60, hasOldest: false, flowPersisted: false });

  await page.keyboard.press('[');
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();

  // Double-click deletes one custom line; Clean chart preserves the remaining 7 custom lines
  const nvdaCanvas = page.getByTestId('swing-candle-canvas');
  await nvdaCanvas.scrollIntoViewIfNeeded();
  const nvdaBox = (await nvdaCanvas.boundingBox())!;
  await page.mouse.dblclick(nvdaBox.x + nvdaBox.width * 0.45, nvdaBox.y + 40);
  await expect.poll(async () => page.evaluate(() => JSON.parse(localStorage.getItem('gabfin-cockpit-prefs-v1') || '{}').symbols?.NVDA?.customLines?.length)).toBe(7);

  await page.getByTestId('cockpit-preset-clean').click();
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'false');
  await expect.poll(async () => page.evaluate(() => JSON.parse(localStorage.getItem('gabfin-cockpit-prefs-v1') || '{}').symbols?.NVDA?.customLines?.length)).toBe(7);

  // Restore breakout preset and test PositionSizing invalid-order draft guard & Zen Mode live sync
  await page.getByTestId('cockpit-preset-breakout').click();
  await page.getByTestId('cockpit-tab-sizing').click();
  await page.getByTestId('cockpit-sizing-equity').fill('200000');
  await page.getByTestId('cockpit-sizing-risk').selectOption('1');
  await page.getByTestId('cockpit-sizing-stop').fill('140');
  await page.getByTestId('cockpit-sizing-target').fill('180');
  await page.getByTestId('cockpit-sizing-entry').fill('150');
  await expect(page.getByTestId('cockpit-sizing-shares')).toHaveText('200');
  const workspace = page.getByTestId('swing-chart-workspace');
  await expect(workspace).toHaveAttribute('data-sizing-shares', '200');
  await expect(workspace).toHaveAttribute('data-sizing-max-loss', '2000');

  // Invalid draft (entry <= stop) warns unapplied & does NOT overwrite committed plan on chart
  await page.getByTestId('cockpit-sizing-entry').fill('135');
  await expect(page.getByTestId('cockpit-sizing-unapplied')).toBeVisible();
  await expect(workspace).toHaveAttribute('data-sizing-shares', '200');
  await page.getByTestId('cockpit-sizing-entry').fill('150');
  await expect(page.getByTestId('cockpit-sizing-unapplied')).toHaveCount(0);

  // Enter Zen Mode (F): CockpitTabs stay mounted hidden, chart drag updates sizingHint live, Alt+Arrow not hijacked
  await page.locator('[data-testid="selected-symbol"]').first().click();
  await page.keyboard.press('f');
  await expect(page.getByTestId('zen-mode-banner')).toBeVisible();
  await expect(page.getByTestId('cockpit-panel-sizing')).toBeHidden();
  await expect(page.getByTestId('cockpit-sizing-equity')).toHaveValue('200000');
  await expect(workspace).toHaveAttribute('data-sizing-shares', '200');

  const zenCanvas = page.getByTestId('swing-candle-canvas');
  await zenCanvas.scrollIntoViewIfNeeded();
  const zenBox = (await zenCanvas.boundingBox())!;
  const dragX = zenBox.x + zenBox.width * 0.45;
  let planY: number | null = null;
  for (let offset = 280; offset >= 40; offset -= 4) {
    await page.mouse.move(dragX, zenBox.y + offset);
    const cursor = await zenCanvas.evaluate((el) => (el as HTMLElement).style.cursor);
    if (cursor === 'ns-resize') {
      planY = zenBox.y + offset;
      break;
    }
  }
  expect(planY, 'Expected draggable trade plan line on Zen chart').not.toBeNull();
  await page.mouse.move(dragX, planY!);
  await page.mouse.down();
  await page.mouse.move(dragX, planY! + 20, { steps: 6 });
  await page.mouse.up();
  await expect.poll(async () => workspace.getAttribute('data-sizing-shares')).not.toBe('200');
  const updatedShares = Number(await workspace.getAttribute('data-sizing-shares'));
  expect(updatedShares).toBeGreaterThan(0);

  await page.keyboard.press('Alt+ArrowLeft');
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('zen-mode-banner')).toHaveCount(0);
  await expect(page.getByTestId('cockpit-sizing-equity')).toHaveValue('200000');

  await page.keyboard.press(']');
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
  await page.keyboard.press('[');
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('Intraday 23H/RTH, VP 60D/120D, ruler button, News Choice 2 CSRF/429 & safe links, i18n EN & v2 redaction', async ({ page, market }) => {
  const translateRequests: Array<{ articleId: string; csrf: string | undefined }> = [];
  const annotationRequests: Array<URLSearchParams> = [];
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await setupRoutes(page, { translateRequests, annotationRequests });
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });

  // Intraday 5min -> requests session_mode=23h without vp_window; toggles to RTH
  await page.getByTestId('tf-5min').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('ET');
  await expect.poll(() => annotationRequests.at(-1)?.get('session_mode')).toBe('23h');
  expect(annotationRequests.at(-1)?.has('vp_window')).toBe(false);
  await page.getByTestId('chart-session-toggle').click();
  await expect(page.getByTestId('chart-session-toggle')).toHaveText('RTH');
  await expect.poll(() => annotationRequests.at(-1)?.get('session_mode')).toBe('rth');

  // Daily 1day -> uses canonical vp_window=60 (served from 0ms cache if pre-fetched) without session_mode; toggles VP 120D
  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('chart-vp-window-toggle')).toHaveText('VP 60D');
  await expect.poll(() =>
    annotationRequests.some(
      (params) =>
        params.get('timeframe') === '1day' &&
        params.get('vp_window') === '60' &&
        !params.has('session_mode'),
    ),
  ).toBe(true);
  await page.getByTestId('chart-vp-window-toggle').click();
  await expect(page.getByTestId('chart-vp-window-toggle')).toHaveText('VP 120D');
  await expect.poll(() => annotationRequests.at(-1)?.get('vp_window')).toBe('120');

  // Ruler arm button toggles with Escape
  await page.getByTestId('chart-ruler-btn').click();
  await expect(page.getByTestId('chart-ruler-btn')).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('chart-ruler-btn')).toHaveAttribute('aria-pressed', 'false');

  // Bilingual News in zh-TW: auto-translates top untranslated articles with CSRF, surfaces 429 daily cap,
  // drops javascript: URLs, supports toggling back to English original, andLocate on Chart works.
  await page.getByTestId('cockpit-tab-news').click();
  const newsPanel = page.getByTestId('cockpit-panel-news');
  await expect(newsPanel).toContainText('輝達擴大 Blackwell 資料中心出貨');
  await expect(newsPanel).toContainText('今日翻譯配額已用完');
  await expect.poll(() =>
    translateRequests.some((entry) => entry.articleId === 'art-ok' && Boolean(entry.csrf)),
  ).toBe(true);
  await expect(newsPanel.locator('a[href^="javascript:"]')).toHaveCount(0);
  await expect(newsPanel.locator('a[href="https://example.com/nvda-blackwell"]')).toHaveAttribute('rel', 'noopener noreferrer');

  await newsPanel.getByRole('button', { name: '顯示英文原文' }).first().click();
  await expect(newsPanel).toContainText('NVIDIA expands Blackwell data center shipments');

  await newsPanel.getByRole('button', { name: '圖上標記' }).nth(1).click();
  await expect(page.getByTestId('chart-news-out-of-range')).toBeVisible();
  await page.getByTestId('chart-news-dismiss').click();
  await expect(page.getByTestId('chart-news-highlight')).toHaveCount(0);

  // AI tab + Research v2 + Full EN toggle + UUID/SHA256 redaction (including prefixed snap:<uuid>)
  await page.getByTestId('cockpit-tab-ai').click();
  await page.getByTestId('lang-toggle').click();
  await expect(page.getByTestId('nav-stock')).toContainText('Stock Cockpit');
  const aiPanel = page.getByTestId('cockpit-panel-ai');
  const aiReportCards = aiPanel.locator('section.inspector-card');
  await expect(aiReportCards.first()).toContainText('Stage 2 tightening near pivot [see Evidence Drawer]');
  await expect(aiReportCards.first()).not.toContainText('snap:');
  await expect(aiReportCards.first()).not.toContainText(EVIDENCE_UUID);
  await expect(aiReportCards.first()).not.toContainText(CARD_SHA256);
  // Raw IDs remain safely inside Evidence Drawer
  await expect(page.getByTestId('cockpit-evidence-drawer')).toContainText(EVIDENCE_UUID);
  await expect(page.getByTestId('cockpit-evidence-drawer')).toContainText(CARD_SHA256);

  expect(pageErrors).toEqual([]);
  expect(consoleErrors.filter((text) => !text.includes('status of 429 (Too Many Requests)'))).toEqual([]);
});

test('ChatDrawer enforces fail-closed vision, allowlisted chart_actions, and confirmed AI-only clear preserving customLines', async ({ page, market }) => {
  const chatPosts: Array<Record<string, unknown>> = [];
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await setupRoutes(page, {
    visionEnabled: false,
    chatPosts,
    chatReply: {
      answer: '建議切換 15 分線並標註參考位。',
      mode: 'model',
      ok: true,
      reason: null,
      tools: [],
      reports: [],
      report: null,
      requires_confirmation: true,
      chart_actions: [
        { kind: 'set_timeframe', timeframe: '15min', session_mode: 'rth' },
        { kind: 'toggle_overlays', layers: { vpfr: true } },
        {
          kind: 'draw_batch',
          drawings: [
            { kind: 'hline', price: '155.50', label: 'Ref Pivot' },
            { kind: 'zone', low: '148.00', high: '151.00', label: 'Handle Zone' },
          ],
        },
        { kind: 'focus_date', date: DAILY_DAYS[15], label: 'Breakout Bar' },
        { kind: 'submit_order', side: 'buy' },
        { kind: 'clear_ai_drawings', scope: 'ai_only', requires_confirmation: true },
      ],
    },
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });

  // Switch to daily & draw a user custom line first (wait for bars to bind scale)
  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();
  const canvasBox = (await page.getByTestId('swing-candle-canvas').boundingBox())!;
  await page.keyboard.down('Alt');
  try {
    await page.mouse.click(canvasBox.x + canvasBox.width * 0.4, canvasBox.y + 80);
  } finally {
    await page.keyboard.up('Alt');
  }
  await expect.poll(async () => page.evaluate(() => JSON.parse(localStorage.getItem('gabfin-cockpit-prefs-v1') || '{}').symbols?.NVDA?.customLines?.length ?? 0)).toBe(1);

  // Vision disabled -> NO attach checkbox and NO image_data_url in POST
  const workspace = page.getByTestId('swing-chart-workspace');
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '0');
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await expect(page.getByTestId('chat-attach-chart')).toHaveCount(0);
  await page.getByLabel('聊天訊息', { exact: true }).fill('幫我畫出參考位');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect.poll(() => chatPosts.length).toBe(1);
  expect(chatPosts[0].image_data_url).toBeUndefined();
  expect(chatPosts[0].chart_context).toMatchObject({ symbol: 'NVDA', timeframe: '1day' });

  // Invalid submit_order action was dropped -> 4 safe apply buttons + 1 confirmation card
  await expect(page.getByTestId('chat-chart-actions')).toHaveAttribute('data-execution-authority', 'none');
  await expect(page.locator('[data-testid^="chat-action-apply-"]')).toHaveCount(4);
  await expect(page.getByTestId('chat-action-confirm-clear')).toBeVisible();

  // Apply draw_batch individually first -> 2 AI drawings; then Apply all applies remaining safe actions ONCE without replaying draw_batch -> stays 2 and disables Apply all
  await page.getByTestId('chat-action-apply-2').click();
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '2');
  await expect(page.getByTestId('chat-action-apply-2')).toBeDisabled();
  await page.getByTestId('chat-actions-apply-all').click();
  await expect(page.getByTestId('tf-15min')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('chart-session-toggle')).toHaveText('RTH');
  await expect(page.getByTestId('layer-toggle-vpfr')).toHaveAttribute('aria-pressed', 'true');
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '2');
  await expect(page.getByTestId('chat-actions-apply-all')).toBeDisabled();
  await expect(page.getByTestId('chart-news-highlight')).toContainText('Breakout Bar');
  await expect(page.getByTestId('chat-action-confirm-clear')).toBeVisible();

  // Switch to AAPL while NVDA's reply is open -> symbol mismatch warning & clear confirmation disabled
  await page.evaluate(() => { window.location.hash = '#stock/AAPL'; });
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
  await expect(page.getByTestId('chat-action-symbol-mismatch')).toBeVisible();
  await expect(page.getByTestId('chat-confirm-clear-btn')).toBeDisabled();

  // Switch back to NVDA -> confirm clear AI drawings clears AI drawings only while preserving user customLine
  await page.evaluate(() => { window.location.hash = '#stock/NVDA'; });
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('chat-action-symbol-mismatch')).toHaveCount(0);
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '2');
  await page.getByTestId('chat-confirm-clear-btn').click();
  await expect(page.getByText('已清除 AI 繪圖')).toBeVisible();
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '0');
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('gabfin-cockpit-prefs-v1') || '{}').symbols?.NVDA?.customLines?.length)).toBe(1);

  // Close assistant explicitly, verify Escape no longer closes it and consumed focus_date did not replay across AAPL->NVDA, switch to 1week, leave & re-enter NVDA -> consumed set_timeframe MUST NOT replay
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('chat-drawer')).toBeVisible();
  await page.getByRole('button', { name: '關閉聊天', exact: true }).click();
  await expect(page.getByTestId('chat-chart-actions')).toHaveCount(0);
  await expect(page.getByTestId('chart-news-highlight')).toHaveCount(0);
  await page.getByTestId('tf-1week').click();
  await expect(page.getByTestId('tf-1week')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('nav-overview').click();
  await expect(page.getByTestId('nav-overview')).toHaveAttribute('aria-current', 'page');
  await page.evaluate(() => { window.location.hash = '#stock/NVDA'; });
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('tf-1week')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('chart-news-highlight')).toHaveCount(0);
  await expect(workspace).toHaveAttribute('data-ai-drawings-count', '0');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('ChatDrawer sends bounded chart screenshot only when vision_enabled is true and explicitly attached, keeping all responsive viewports gradient-free', async ({ page, market }) => {
  const chatPosts: Array<Record<string, unknown>> = [];
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await setupRoutes(page, { visionEnabled: true, chatPosts });
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });

  // On 1m Live chart backed by SwingChartCanvas, ChatDrawer offers optional screenshot attach (unchecked by default)
  await expect(page.getByTestId('tf-1m')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('swing-candle-canvas')).toBeVisible();
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('1m 狀態檢查');
  await expect(page.getByRole('button', { name: '送出問題', exact: true })).toBeEnabled();
  await expect(page.getByTestId('chat-attach-chart')).toBeVisible();
  await expect(page.getByTestId('chat-attach-chart')).not.toBeChecked();
  await page.getByRole('button', { name: '關閉聊天', exact: true }).click();
  await expect(page.getByRole('button', { name: '送出問題', exact: true })).toHaveCount(0);

  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-candle-canvas')).toBeVisible();

  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await expect(page.getByTestId('chat-attach-chart')).toBeVisible();

  // 1) vision_enabled is true but NOT checked -> NO image_data_url sent
  await page.getByLabel('聊天訊息', { exact: true }).fill('只送文字問題');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect.poll(() => chatPosts.length).toBe(1);
  expect(chatPosts[0].image_data_url).toBeUndefined();

  // 2) Explicitly attach -> verify image format, longest-edge <= 1024px, and decoded bytes <= 340,000
  await page.getByTestId('chat-attach-chart').check();
  await page.getByLabel('聊天訊息', { exact: true }).fill('檢視目前圖表型態');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect.poll(() => chatPosts.length).toBe(2);
  const shotUrl = String(chatPosts[1].image_data_url);
  expect(shotUrl).toMatch(/^data:image\/(?:png|jpeg|webp);base64,/);
  const shotMetrics = await page.evaluate(async (url) => {
    const b64 = url.slice(url.indexOf(',') + 1);
    const pad = b64.endsWith('==') ? 2 : b64.endsWith('=') ? 1 : 0;
    const decodedBytes = Math.floor((b64.length * 3) / 4) - pad;
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error('Image decode failed'));
      img.src = url;
    });
    return { decodedBytes, width: img.naturalWidth, height: img.naturalHeight };
  }, shotUrl);
  expect(shotMetrics.decodedBytes).toBeGreaterThan(0);
  expect(shotMetrics.decodedBytes).toBeLessThanOrEqual(340_000);
  expect(shotMetrics.width).toBeGreaterThan(0);
  expect(shotMetrics.width).toBeLessThanOrEqual(1024);
  expect(shotMetrics.height).toBeGreaterThan(0);
  expect(shotMetrics.height).toBeLessThanOrEqual(1024);

  // 3) Oversized capture fails closed -> omits image_data_url and displays fail-closed notice
  await page.evaluate(() => {
    const win = window as unknown as { __origToDataUrl?: typeof HTMLCanvasElement.prototype.toDataURL };
    win.__origToDataUrl = HTMLCanvasElement.prototype.toDataURL;
    const huge = `data:image/png;base64,${'A'.repeat(480_000)}`;
    HTMLCanvasElement.prototype.toDataURL = () => huge;
  });
  try {
    await page.getByLabel('聊天訊息', { exact: true }).fill('超大截圖測試');
    await page.getByRole('button', { name: '送出問題', exact: true }).click();
    await expect.poll(() => chatPosts.length).toBe(3);
  } finally {
    await page.evaluate(() => {
      const win = window as unknown as { __origToDataUrl?: typeof HTMLCanvasElement.prototype.toDataURL };
      if (win.__origToDataUrl) {
        HTMLCanvasElement.prototype.toDataURL = win.__origToDataUrl;
        delete win.__origToDataUrl;
      }
    });
  }
  expect(chatPosts[2].image_data_url).toBeUndefined();
  await expect(page.getByText(/無法擷取目前 K 線截圖/)).toBeVisible();

  // 4) Switch away from stock chart (no canvas) -> attach option hidden & no image_data_url sent
  await page.evaluate(() => { window.location.hash = '#overview'; });
  await expect(page.getByTestId('chat-attach-chart')).toHaveCount(0);
  await page.getByLabel('聊天訊息', { exact: true }).fill('無畫布狀態測試');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect.poll(() => chatPosts.length).toBe(4);
  expect(chatPosts[3].image_data_url).toBeUndefined();
  await page.evaluate(() => { window.location.hash = '#stock/NVDA'; });
  await expect(page.getByTestId('swing-candle-canvas')).toBeVisible();

  // 5) Responsive layout invariants across ALL 4 viewports in both Dark & Light modes
  await assertLayoutInvariants(page, '1440x900 dark + chat');
  await page.keyboard.press('Escape');

  for (const vp of [
    { width: 1440, height: 900 },
    { width: 1024, height: 768 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(vp);
    await assertLayoutInvariants(page, `${vp.width}x${vp.height} dark`);
  }

  await page.getByRole('button', { name: '切換淺色／深色主題' }).click();
  for (const vp of [
    { width: 1440, height: 900 },
    { width: 1024, height: 768 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(vp);
    await assertLayoutInvariants(page, `${vp.width}x${vp.height} light`);
  }

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('Clean chart auto-exits on any indicator, subpane, layer, rule, or manual none-lens selection while preserving lens & syncing MA pill', async ({ page, market }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await setupRoutes(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });

  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();
  await page.getByTestId('cockpit-custom-toggle-btn').click();
  await expect(page.getByTestId('cockpit-custom-panel')).toBeVisible();

  // 1) Clean chart clears layers/indicators/rules while keeping underlying lens & Plain Checkup alive
  await page.getByTestId('cockpit-preset-clean').click();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('swing-lens-select')).toHaveValue('jlaw_vcp');
  await expect(page.getByTestId('cockpit-panel-checkup')).toContainText('8/8');
  await expect(page.getByTestId('swing-ohlcv-legend')).not.toContainText('SMA20');
  await expect(page.getByTestId('swing-ohlcv-legend')).not.toContainText('RSI');

  // 2) Ticking SMA 20 auto-exits clean chart and draws ONLY SMA 20
  await page.getByTestId('cockpit-ind-chk-sma20').check();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('cockpit-ind-chk-sma50')).not.toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-bollinger')).not.toBeChecked();
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('SMA20');
  await expect(page.getByTestId('swing-ohlcv-legend')).not.toContainText('SMA50');

  // 3) Unchecking the last MA indicator turns off the top MA layer pill cleanly
  await page.getByTestId('cockpit-ind-chk-sma20').uncheck();
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('swing-ohlcv-legend')).not.toContainText('SMA20');

  // 4) Clean -> ticking RSI 14 auto-exits clean chart, keeps MA off, and renders RSI subpane immediately
  await page.getByTestId('cockpit-preset-clean').click();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('cockpit-ind-chk-rsi14').check();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('RSI');

  // 5) Clean -> clicking top MA pill auto-exits clean chart & hydrates default MA set
  await page.getByTestId('cockpit-preset-clean').click();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('layer-toggle-ma').click();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('layer-toggle-ma')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('cockpit-ind-chk-sma20')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-sma50')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-sma200')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-bollinger')).toBeChecked();
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('SMA20');

  // 6) Clean -> ticking a practical rule auto-exits clean chart
  await page.getByTestId('cockpit-preset-clean').click();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('cockpit-rule-chk-jlaw.stage2.trend-template').check();
  await expect(page.getByTestId('cockpit-preset-clean')).toHaveAttribute('aria-pressed', 'false');

  // 7) Manually selecting lens="none" -> ticking SMA 20 restores previous lens ("jlaw_vcp") and draws SMA20
  await page.getByTestId('swing-lens-select').selectOption('none');
  await expect(page.getByTestId('swing-lens-select')).toHaveValue('none');
  await expect(page.getByTestId('swing-ohlcv-legend')).not.toContainText('SMA20');
  await page.getByTestId('cockpit-ind-chk-sma20').check();
  await expect(page.getByTestId('swing-lens-select')).toHaveValue('jlaw_vcp');
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('SMA20');

  // 8) Tweaking any other preset (Breakout) also clears preset highlight into custom mode
  await page.getByTestId('cockpit-preset-breakout').click();
  await expect(page.getByTestId('cockpit-preset-breakout')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('cockpit-ind-chk-rsi14').check();
  await expect(page.getByTestId('cockpit-preset-breakout')).toHaveAttribute('aria-pressed', 'false');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

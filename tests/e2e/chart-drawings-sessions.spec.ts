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
          observed_at: '2026-12-10T21:00:00Z',
          expires_at: '2026-12-17T21:00:00Z',
        },
        evidence: [],
      },
    ],
  };
}

function mockIntradayAnnotations(symbol: string, sessionMode: string) {
  const schedule: Array<{ tag: 'pre' | 'rth' | 'post' | 'overnight'; count: number; startHourEt: number; startMinEt: number }> = [
    { tag: 'overnight', count: 6, startHourEt: 3, startMinEt: 30 },
    { tag: 'pre', count: 16, startHourEt: 4, startMinEt: 0 },
    { tag: 'rth', count: 32, startHourEt: 9, startMinEt: 30 },
    { tag: 'post', count: 20, startHourEt: 16, startMinEt: 0 },
    { tag: 'overnight', count: 16, startHourEt: 20, startMinEt: 0 },
  ];
  const baseDay = '2026-12-10';
  const baseUtcMidnight = Date.parse(`${baseDay}T05:00:00Z`) / 1000; // 00:00 EST in winter
  let price = 128.0;
  const candles: Array<{
    time: number;
    day: string;
    et_date: string;
    et_time: string;
    session_tag: 'pre' | 'rth' | 'post' | 'overnight';
    open: string;
    high: string;
    low: string;
    close: string;
    volume: string;
  }> = [];

  for (const seg of schedule) {
    if (sessionMode === 'rth' && seg.tag !== 'rth') continue;
    for (let i = 0; i < seg.count; i++) {
      const mins = seg.startHourEt * 60 + seg.startMinEt + i * 5;
      const hh = Math.floor(mins / 60);
      const mm = mins % 60;
      const open = price;
      const delta = Math.sin((candles.length + 1) / 4) * 0.25 + 0.02;
      const close = open + delta;
      const high = Math.max(open, close) + 0.18;
      const low = Math.min(open, close) - 0.16;
      candles.push({
        time: baseUtcMidnight + mins * 60,
        day: baseDay,
        et_date: baseDay,
        et_time: `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`,
        session_tag: seg.tag,
        open: open.toFixed(2),
        high: high.toFixed(2),
        low: low.toFixed(2),
        close: close.toFixed(2),
        volume: String(250000 + i * 4500),
      });
      price = close;
    }
  }

  return {
    execution_authority: 'none' as const,
    symbol,
    lens: 'jlaw_vcp',
    timeframe: '5min',
    cutoff_day: baseDay,
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars: [],
    intraday_candles: candles,
    session_mode: sessionMode === 'rth' ? 'rth' : '23h',
    warnings: [],
    active_structure: null,
    historical_setups: [],
    overlays: {},
  };
}

function mockDailyAnnotations(symbol: string) {
  const days = [
    '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-07',
    '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11',
  ];
  const bars = days.map((day, idx) => {
    const base = 125 + idx * 0.6;
    return {
      day,
      open: base.toFixed(2),
      high: (base + 1.4).toFixed(2),
      low: (base - 1.1).toFixed(2),
      close: (base + 0.5).toFixed(2),
      volume: String(40_000_000 + idx * 500_000),
    };
  });
  return {
    execution_authority: 'none' as const,
    symbol,
    lens: 'jlaw_vcp',
    timeframe: '1day',
    cutoff_day: '2026-12-11',
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars,
    warnings: [],
    active_structure: null,
    historical_setups: [],
    overlays: {},
  };
}

async function setupRoutes(page: Page) {
  page.on('pageerror', (err) => {
    console.error('PAGEERROR:', err.stack ?? err.message);
  });
  await page.route('**/v1/universe', (route) =>
    route.fulfill({ json: mockUniversePayload() }),
  );
  await page.route('**/v1/macro**', (route) =>
    route.fulfill({
      json: { schema_version: '1.0', observed_at: '2026-12-10T21:00:00Z', as_of: '2026-12-10', points: [] },
    }),
  );
  await page.route('**/v1/capabilities**', (route) =>
    route.fulfill({ json: { schema_version: '1.0', checked_at: '2026-12-10T21:00:00Z', sources: [] } }),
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
    route.fulfill({
      json: {
        mode: 'paper',
        source: 'alpaca',
        as_of: '2026-12-10T21:00:00Z',
        quality: 'fresh',
        controls_connected: false,
        account: { equity: { amount: '150000.00', currency: 'USD' }, buying_power: { amount: '112500.00', currency: 'USD' } },
        broker_observation: null,
        gross_exposure: '0.00',
        paused: false,
        entry_ready: false,
        protection_authorized: false,
        mismatches: [],
        positions: [],
        orders: [],
      },
    }),
  );
  await page.route('**/v1/strategies/chart-annotations**', (route) => {
    const url = new URL(route.request().url());
    const symbol = url.searchParams.get('symbol') ?? 'NVDA';
    const timeframe = url.searchParams.get('timeframe') ?? '1day';
    const sessionMode = url.searchParams.get('session_mode') ?? '23h';
    const payload =
      timeframe === '1day' || timeframe === '1week'
        ? mockDailyAnnotations(symbol)
        : mockIntradayAnnotations(symbol, sessionMode);
    return route.fulfill({ json: payload });
  });
  await page.route('**/v1/strategies/breadth**', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        cutoff_day: '2026-12-10',
        track_a: {
          SPY: { close: '590.00', sma50: '575.00', sma200: '550.00', above_sma50: true, above_sma200: true, sma50_slope_positive: true },
        },
        track_b: { sectors: [], sector_pct_above_sma50: '0.68', sector_pct_above_sma200: '0.72', reference_symbols: ['SPY'], reference_pct_above_sma50: '0.75' },
        regime: 'risk_on',
        exposure_cap: 100,
        degraded: false,
        missing_symbols: [],
        coverage_ratio: '1.0',
      },
    }),
  );
}

test('collapsible Futubull drawing toolbar, 12 tools, style bar, undo, and cross-timeframe day persistence', async ({
  page,
  market,
}) => {
  await setupRoutes(page);
  await login(page, market, '#stock/NVDA');

  // Switch to 5m intraday chart
  await page.getByTestId('tf-5min').click();
  const workspace = page.getByTestId('swing-chart-workspace');
  await expect(workspace).toBeVisible();

  // Drawing toolbar is collapsed (zero footprint) by default
  await expect(page.getByTestId('chart-drawing-toolbar')).toHaveCount(0);

  // Expand drawing toolbar and verify all 12 tools + utilities render
  await page.getByTestId('chart-drawing-toggle').click();
  await expect(page.getByTestId('chart-drawing-toolbar')).toBeVisible();
  for (const tool of [
    'select', 'segment', 'hline', 'hray', 'hsegment', 'vline',
    'ray', 'extline', 'infoline', 'crossline', 'channel', 'fib', 'rect',
  ]) {
    await expect(page.getByTestId(`draw-tool-${tool}`)).toBeVisible();
  }

  const canvas = page.getByTestId('swing-candle-canvas');
  await canvas.scrollIntoViewIfNeeded();
  const box = await canvas.boundingBox();
  expect(box).not.toBeNull();
  const cx = (ratio: number) => box!.x + box!.width * ratio;
  const cy = (ratio: number) => box!.y + box!.height * ratio;

  // 1-point tool: Horizontal Ray (hray)
  await page.getByTestId('draw-tool-hray').click();
  await canvas.scrollIntoViewIfNeeded();
  const box1 = (await canvas.boundingBox())!;
  await page.mouse.click(box1.x + box1.width * 0.32, box1.y + box1.height * 0.40);
  await expect(workspace).toHaveAttribute('data-drawings-count', '1');
  await expect(page.getByTestId('drawing-style-popover')).toBeVisible();

  // Update color, width, dash via floating style bar
  await page.getByTestId('drawing-color-F59E0B').click();
  await page.getByTestId('drawing-width-3').click();
  await page.getByTestId('drawing-dash-dashed').click();
  await expect(page.getByTestId('drawing-dash-dashed')).toHaveAttribute('aria-pressed', 'true');

  // 2-point tool: Info Line (infoline)
  await page.getByTestId('draw-tool-infoline').click();
  await canvas.scrollIntoViewIfNeeded();
  const box2 = (await canvas.boundingBox())!;
  await page.mouse.click(box2.x + box2.width * 0.28, box2.y + box2.height * 0.52);
  await page.mouse.move(box2.x + box2.width * 0.58, box2.y + box2.height * 0.28);
  await page.mouse.click(box2.x + box2.width * 0.58, box2.y + box2.height * 0.28);
  await expect(workspace).toHaveAttribute('data-drawings-count', '2');

  // 3-point tool: Parallel Channel (channel)
  await page.getByTestId('draw-tool-channel').click();
  await canvas.scrollIntoViewIfNeeded();
  const box3 = (await canvas.boundingBox())!;
  await page.mouse.click(box3.x + box3.width * 0.25, box3.y + box3.height * 0.48);
  await page.mouse.move(box3.x + box3.width * 0.52, box3.y + box3.height * 0.32);
  await page.mouse.click(box3.x + box3.width * 0.52, box3.y + box3.height * 0.32);
  await page.mouse.move(box3.x + box3.width * 0.52, box3.y + box3.height * 0.45);
  await page.mouse.click(box3.x + box3.width * 0.52, box3.y + box3.height * 0.45);
  await expect(workspace).toHaveAttribute('data-drawings-count', '3');

  // Undo drops count back to 2
  await page.getByTestId('draw-undo-btn').click();
  await expect(workspace).toHaveAttribute('data-drawings-count', '2');

  // Cross-timeframe persistence: switch 5m -> 1D and verify required `day` is persisted after 150ms debounce flush
  await page.getByTestId('tf-1day').click();
  await expect(workspace).toHaveAttribute('data-drawings-count', '2');

  await expect.poll(async () => {
    const raw = await page.evaluate(() => window.localStorage.getItem('gabfin-cockpit-prefs-v1'));
    if (!raw) return 0;
    const parsed = JSON.parse(raw) as {
      symbols?: { NVDA?: { drawings?: Array<{ points: Array<{ day: string; timeSec: number }> }> } };
    };
    return parsed.symbols?.NVDA?.drawings?.length ?? 0;
  }).toBe(2);

  const storedRaw = await page.evaluate(() => window.localStorage.getItem('gabfin-cockpit-prefs-v1'));
  const stored = JSON.parse(storedRaw!) as {
    symbols?: { NVDA?: { drawings?: Array<{ points: Array<{ day: string; timeSec: number }> }> } };
  };
  const savedDrawings = stored.symbols?.NVDA?.drawings ?? [];
  for (const drawing of savedDrawings) {
    for (const pt of drawing.points) {
      expect(pt.day).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(typeof pt.timeSec).toBe('number');
    }
  }

  // Clear all removes drawings cleanly
  await page.getByTestId('draw-clear-btn').click();
  await expect(workspace).toHaveAttribute('data-drawings-count', '0');
});

test('23H sun/moon session markers render, hover auto-hides on leave, toggleable, and zero overflow at 390px', async ({
  page,
  market,
}) => {
  await setupRoutes(page);
  await login(page, market, '#stock/NVDA');

  await page.getByTestId('tf-5min').click();
  await expect(page.getByTestId('session-axis-strip')).toBeVisible();
  await expect(page.getByTestId('session-marker-pre').first()).toBeVisible();
  await expect(page.getByTestId('session-marker-post').first()).toBeVisible();
  await expect(page.getByTestId('session-marker-overnight').first()).toBeVisible();

  // OHLCV legend displays live session badge
  await expect(page.getByTestId('legend-session-overnight')).toBeVisible();

  // Hover onto pre-market sun marker -> popover appears with ET & HKT hours
  const preMarker = page.getByTestId('session-marker-pre').first();
  await preMarker.hover();
  const popover = page.getByTestId('session-axis-popover');
  await expect(popover).toBeVisible();
  await expect(popover).toContainText('04:00 – 09:30 ET');
  await expect(popover).toContainText('HKT');

  // Move mouse away -> popover automatically hides without clicking close
  await page.getByTestId('swing-ohlcv-legend').hover();
  await expect(popover).toHaveCount(0);

  // '?' guide button opens & closes full 23H session legend
  await page.getByTestId('chart-session-guide-btn').click();
  await expect(page.getByTestId('session-guide-panel')).toBeVisible();
  await page.getByTestId('session-guide-close').click();
  await expect(page.getByTestId('session-guide-panel')).toHaveCount(0);

  // Toggle session markers OFF -> bottom strip hides; ON -> reappears
  await page.getByTestId('chart-session-markers-toggle').click();
  await expect(page.getByTestId('session-axis-strip')).toHaveCount(0);
  await page.getByTestId('chart-session-markers-toggle').click();
  await expect(page.getByTestId('session-axis-strip')).toBeVisible();

  // Switch to RTH -> bottom strip hides
  await page.getByTestId('chart-session-toggle').click();
  await expect(page.getByTestId('session-axis-strip')).toHaveCount(0);

  // Mobile 390px zero horizontal overflow check with drawing bar expanded
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId('chart-drawing-toggle').click();
  await expect(page.getByTestId('chart-drawing-toolbar')).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
});

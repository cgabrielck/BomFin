import { test, expect } from './fixtures/secure-market';
import type { Page } from '@playwright/test';

async function paired(
  page: Page,
  market: {
    origin: string;
    command: (action: string) => Promise<Record<string, unknown>>;
  },
) {
  await page.goto(market.origin);
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  await expect(
    page.getByRole('heading', { name: '登入行情工作台' }),
  ).toBeVisible();
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(
    page.getByRole('button', { name: '登出', exact: true }),
  ).toBeVisible();
  await page.getByRole('button', { name: '個股行情', exact: true }).click();
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
  await expect(page.getByTestId('market-health')).toContainText('連線：已連線');
}

// Self-signed certificate exception is confined to this test context.
test.use({ ignoreHTTPSErrors: true, trace: 'off' });

test('server mode requires pairing and receives private TLS market state', async ({
  page,
  market,
}, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(market.origin);
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  await expect(
    page.getByRole('heading', { name: '登入行情工作台' }),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath('pairing-desktop.png'),
    fullPage: true,
  });
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await page.getByRole('button', { name: '個股行情', exact: true }).click();
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
  await market.command('price', { symbol: 'AAPL', price: '211.25' });
  await expect(page.getByTestId('last-price')).toHaveText('211.25');
  await expect(page.getByTestId('market-source')).toContainText('fixture');
  await page.screenshot({
    path: testInfo.outputPath('market-desktop.png'),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: testInfo.outputPath('market-desktop.png'),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
  ).toBe(false);
});

test('BBO-only quotes show independent bid and ask times, updates, missing sides and logout clearing', async ({ page, market }) => {
  const bidAt = '2026-11-27T09:15:10.600Z';
  const askAt = '2026-11-27T09:15:11.600Z';
  let bidOnly = false;
  const bbo = (event: any) => {
    if (event?.kind !== 'quote') return;
    const point = event.payload.last;
    if (!point) return;
    event.payload.bid = { ...point, event_at: bidAt };
    event.payload.ask = bidOnly ? null : { ...point, price: '359.17', event_at: askAt };
    event.payload.last = null;
  };
  await page.route('**/market/snapshot', async route => {
    const response = await route.fetch();
    const body = await response.json();
    body.quotes?.forEach(bbo);
    await route.fulfill({ response, json: body });
  });
  await page.routeWebSocket('**/market/stream', route => {
    const server = route.connectToServer();
    server.onMessage(message => {
      const frame = JSON.parse(String(message));
      if (frame.kind === 'snapshot') frame.payload.quotes.forEach(bbo);
      if (frame.kind === 'update') bbo(frame.payload.event);
      route.send(JSON.stringify(frame));
    });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(market.origin);
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await page.getByRole('button', { name: '個股行情', exact: true }).click();
  await expect(page.getByTestId('bid-price')).toHaveText('210.00');
  await expect(page.getByTestId('ask-price')).toHaveText('359.17');
  await expect(page.getByTestId('bid-source')).toContainText(bidAt);
  await expect(page.getByTestId('ask-source')).toContainText(askAt);
  await expect(page.getByTestId('last-price')).toHaveText('—');
  await expect(page.getByTestId('market-source')).toContainText('fixture');
  bidOnly = true;
  await market.command('price', { symbol: 'AAPL', price: '359.00' });
  await expect(page.getByTestId('bid-price')).toHaveText('359.00');
  await expect(page.getByTestId('ask-price')).toHaveText('—');
  await expect(page.getByTestId('ask-source')).toContainText('未知');
  await page.getByRole('button', { name: '登出', exact: true }).click();
  await expect(page.getByTestId('bid-price')).toHaveCount(0);
  await expect(page.getByTestId('ask-price')).toHaveCount(0);
  await expect(page.getByTestId('bid-source')).toHaveCount(0);
});

test('logout clears the quote before network confirmation', async ({
  page,
  market,
}) => {
  await paired(page, market);
  let requested!: () => void, release!: () => void;
  const started = new Promise<void>((resolve) => (requested = resolve));
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/logout', async (route) => {
    requested();
    await held;
    await route.continue().catch(() => {});
  });
  try {
    await page.getByRole('button', { name: '登出', exact: true }).click();
    await started;
    await expect(page.getByTestId('last-price')).toHaveCount(0);
    await expect(
      page.getByRole('heading', { name: '登入行情工作台' }),
    ).toBeVisible();
  } finally {
    release();
  }
});

test('quiet expired session clears prices and reconnects with a new pairing', async ({
  page,
  market,
}) => {
  await paired(page, market);
  await market.command('expire');
  await expect(
    page.getByRole('heading', { name: '登入行情工作台' }),
  ).toBeVisible();
  await expect(page.getByTestId('last-price')).toHaveCount(0);
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
  await expect(page.getByTestId('market-health')).toContainText('連線：已連線');
});

test('expired session still clears prices when the close code is a generic transport error', async ({
  page,
  market,
}) => {
  await page.routeWebSocket('**/market/stream', (route) => {
    const server = route.connectToServer();
    server.onClose(() => route.close({ code: 1011 }));
  });
  await paired(page, market);
  await market.command('expire');
  await expect(
    page.getByRole('heading', { name: '登入行情工作台' }),
  ).toBeVisible();
  await expect(page.getByTestId('last-price')).toHaveCount(0);
});

test('reload restores same-origin session without storing tokens and logout revokes it', async ({
  page,
  market,
}) => {
  await paired(page, market);
  const timezone = page.getByTestId('timezone-toggle');
  await expect(timezone).toHaveText('ET');
  await timezone.click();
  await expect(timezone).toHaveText('HKT');
  await page.reload();
  await page.getByRole('combobox', { name: '資料模式' }).selectOption('server');
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
  await expect(timezone).toHaveText('HKT');
  expect(
    await page.evaluate(() => ({
      local: Object.entries(localStorage),
      session: sessionStorage.length,
      hasAuth: document.cookie.includes('gabfin_session='),
    })),
  ).toEqual({ local: [['gabfin-timezone', 'Asia/Hong_Kong']], session: 0, hasAuth: false });
  await page.getByRole('button', { name: '登出', exact: true }).click();
  await expect(page.getByTestId('last-price')).toHaveCount(0);
  await expect
    .poll(async () =>
      (await page.request.get(market.origin + '/session')).status(),
    )
    .toBe(401);
});

test('late server snapshot cannot replace a newer selected instrument', async ({
  page,
  market,
}) => {
  await paired(page, market);
  let requested!: () => void, release!: () => void;
  const started = new Promise<void>((resolve) => (requested = resolve)),
    held = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/market/snapshot', async (route) => {
    const keys = route.request().postDataJSON().keys;
    if (keys[0].instrument_id.startsWith('2222')) {
      requested();
      await held;
    }
    await route.continue().catch(() => {});
  });
  await page.getByTestId('stock-tab-MSFT').click();
  await started;
  await page.getByTestId('stock-tab-NVDA').click();
  await expect(page.getByTestId('last-price')).toHaveText('140.00');
  release();
  await market.command('price', { symbol: 'MSFT', price: '999.00' });
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('last-price')).toHaveText('140.00');
});

test('provider gap is visible despite an open browser connection', async ({
  page,
  market,
}) => {
  await paired(page, market);
  await market.command('gap');
  await expect(page.getByTestId('market-health')).toContainText('缺口：未補齊');
  await expect(page.getByTestId('market-health')).toContainText(
    '來源連線：已斷線',
  );
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
});

test('canonical validation refuses a foreign instrument in an HTTP snapshot', async ({
  page,
  market,
}) => {
  await paired(page, market);
  await page.route('**/market/snapshot', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (!body.quotes?.length) {
      await route.fulfill({ response });
      return;
    }
    body.quotes[0].instrument_id = '11111111-1111-4111-8111-111111111111';
    await route.fulfill({ response, json: body });
  });
  await page.getByTestId('stock-tab-MSFT').click();
  await expect(page.getByTestId('last-price')).toHaveText('—');
  await expect(page.getByTestId('market-error')).toContainText('行情股票或來源不一致');
});

for (const failure of ['snapshot_required', 'slow_consumer', 'sequence_hole']) {
  test(`${failure} recovers from a new full snapshot`, async ({
    page,
    market,
  }) => {
    let connections = 0,
      injected = false;
    const firstFrames: string[] = [];
    await page.routeWebSocket('**/market/stream', (route) => {
      const index = connections++;
      const server = route.connectToServer();
      let first = true;
      server.onMessage((message) => {
        const frame = JSON.parse(String(message));
        if (first) {
          firstFrames[index] = frame.kind;
          first = false;
        }
        if (
          !injected &&
          frame.kind === 'update' &&
          frame.payload.event?.kind === 'quote'
        ) {
          injected = true;
          if (failure === 'sequence_hole') {
            frame.payload.sequence += 2;
            route.send(JSON.stringify(frame));
          } else
            route.send(
              JSON.stringify({ version: 1, kind: 'error', code: failure }),
            );
        } else route.send(message);
      });
    });
    await paired(page, market);
    await market.command('price', { symbol: 'AAPL', price: '212.50' });
    await expect(page.getByTestId('last-price')).toHaveText('212.50');
    await expect(page.getByTestId('market-health')).toContainText(
      '連線：已連線',
    );
    expect(injected).toBe(true);
    expect(connections).toBe(2);
    expect(firstFrames).toEqual(['snapshot', 'snapshot']);
  });
}

test('stream auto-recovers after more than 4 consecutive websocket drops', async ({
  page,
  market,
}) => {
  let connections = 0;
  let firstRoute: Parameters<Parameters<typeof page.routeWebSocket>[1]>[0] | undefined;
  await page.routeWebSocket('**/market/stream', (route) => {
    const attempt = ++connections;
    if (attempt === 1) {
      firstRoute = route;
      const server = route.connectToServer();
      server.onMessage((message) => route.send(message));
      route.onMessage((message) => server.send(message));
      return;
    }
    if (attempt <= 5) {
      route.close({ code: 1011, reason: 'simulated drop' });
      return;
    }
    const server = route.connectToServer();
    server.onMessage((message) => route.send(message));
    route.onMessage((message) => server.send(message));
  });
  await paired(page, market);
  // Drop active connection, then reject 4 consecutive reconnects; attempt #6 must still recover
  await firstRoute?.close({ code: 1011, reason: 'initial drop' });
  await expect(page.getByTestId('market-health')).toContainText('連線：已斷線');
  await expect(page.getByTestId('market-health')).toContainText('連線：已連線', {
    timeout: 20000,
  });
  await market.command('price', { symbol: 'AAPL', price: '215.25' });
  await expect(page.getByTestId('last-price')).toHaveText('215.25');
  expect(connections).toBeGreaterThanOrEqual(6);
});

test('cached stock switching deduplicates requests, omits unverified yellow pill, and wipes on logout', async ({
  page,
  market,
}) => {
  const counts = { resolve: 0, account: 0, breadth: 0 };
  page.on('request', (req) => {
    const pathname = new URL(req.url()).pathname;
    if (pathname === '/v1/universe/resolve') counts.resolve += 1;
    if (pathname === '/v1/account') counts.account += 1;
    if (pathname === '/v1/strategies/breadth') counts.breadth += 1;
  });

  await paired(page, market);

  // Yellow unverified-equity badge is removed from the quote header.
  await expect(page.locator('.quote-head-badges').getByText('即時權益未驗證')).toHaveCount(0);
  await expect(page.getByTestId('last-price')).toHaveText('210.00');

  const resolveAfterFirstAapl = counts.resolve;
  const accountAfterFirstAapl = counts.account;
  const breadthAfterFirstAapl = counts.breadth;

  // Switch AAPL -> MSFT: uses pre-warmed watchlist resolution, never leaks AAPL's 210.00 price.
  await page.getByTestId('stock-tab-MSFT').click();
  await expect(page.getByTestId('selected-symbol')).toHaveText('MSFT');
  await expect(page.getByTestId('last-price')).not.toHaveText('210.00');
  await expect(page.getByTestId('last-price')).not.toHaveText('—');

  // Switch MSFT -> AAPL: instant cached switch with zero redundant resolve/account/breadth requests.
  await page.getByTestId('stock-tab-AAPL').click();
  await expect(page.getByTestId('selected-symbol')).toHaveText('AAPL');
  await expect(page.getByTestId('last-price')).toHaveText('210.00');
  expect(counts.resolve).toBe(resolveAfterFirstAapl);
  expect(counts.account).toBe(accountAfterFirstAapl);
  expect(counts.breadth).toBe(breadthAfterFirstAapl);

  // Logout wipes session state and cached quotes synchronously.
  await page.getByRole('button', { name: '登出', exact: true }).click();
  await expect(page.getByRole('heading', { name: '登入行情工作台' })).toBeVisible();
  await expect(page.getByTestId('last-price')).toHaveCount(0);
});

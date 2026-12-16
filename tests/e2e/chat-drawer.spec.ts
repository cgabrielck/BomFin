import { test, expect } from './fixtures/secure-market';
test.use({ ignoreHTTPSErrors: true, trace: 'off' });

/**
 * The chat drawer's natural-language path.
 *
 * These tests mock the chat route so they exercise the browser's
 * behaviour, not the model's. What is pinned here is that the drawer
 * tells the truth: it offers the model path only when the deployment
 * says it has one, it shows a refusal as a refusal, and it never
 * presents a report the server did not send.
 */
async function login(
  page: import('@playwright/test').Page,
  market: { origin: string; command: (a: string) => Promise<Record<string, unknown>> },
) {
  await page.goto(market.origin);
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByRole('button', { name: '登出', exact: true })).toBeVisible();
}

test('a deployment with a model offers the natural-language box', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: {
          configured: true,
          reason: null,
          mode: 'model',
          tools: ['read_account', 'read_report', 'resolve_symbols'],
        },
      });
    return route.fulfill({
      json: {
        answer: '你的持倉以 AAPL 為主。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: ['read_account'],
        reports: [],
        report: null,
        data: null,
        model_version: 'served-v1',
        usage: { input_tokens: 10, output_tokens: 5 },
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  const send = page.getByRole('button', { name: '送出問題', exact: true });
  // With nothing typed there is nothing to ask.
  await expect(send).toBeDisabled();
  await page.getByLabel('聊天訊息', { exact: true }).fill('我有哪些持倉？');
  await expect(send).toBeEnabled();
  await send.click();
  await expect(page.locator('.chat-answer')).toContainText('你的持倉以 AAPL 為主');
});

test('a deployment without a model says so and keeps the read-only path', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: {
          configured: false,
          reason: 'budget_not_configured',
          mode: 'read_only',
          tools: ['read_account', 'resolve_symbols', 'read_report'],
        },
      });
    return route.fulfill({
      json: {
        answer: '聊天為唯讀：可查看帳戶、解析股票代號及讀取研究報告。',
        mode: 'read_only',
        tools: ['read_account', 'resolve_symbols', 'read_report'],
        data: { mode: 'paper', quality: 'unavailable' },
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  // The model path is off, and the drawer says why instead of failing
  // silently when the user types a question.
  await expect(page.getByTestId('chat-unavailable')).toContainText('預算');
  await expect(page.getByRole('button', { name: '送出問題', exact: true })).toBeDisabled();
  // The single-tool path still works.
  await page.getByText('改用單一唯讀工具', { exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('account');
  await page.getByRole('button', { name: '送出唯讀查詢', exact: true }).click();
  await expect(page.locator('.chat-answer')).toContainText('聊天為唯讀');
});

test('a refused chat turn is shown as a refusal, not as an answer', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: { configured: true, reason: null, mode: 'model', tools: [] },
      });
    return route.fulfill({
      json: {
        answer: '',
        mode: 'budget_refused',
        ok: false,
        reason: 'budget_exhausted',
        tools: [],
        reports: [],
        report: null,
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('分析 AAPL');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: '預算' })).toBeVisible();
  // A refusal produces no answer text at all.
  await expect(page.locator('.chat-answer')).toHaveCount(0);
});

test('the drawer shows only the reports the server actually cited', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: { configured: true, reason: null, mode: 'model', tools: [] },
      });
    return route.fulfill({
      json: {
        answer: '根據既有研究報告。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: ['read_report'],
        reports: ['job-123'],
        report: 'job-123',
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('引用報告');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.getByTestId('chat-cited')).toContainText('job-123');
});

test('a research job the chat started is labelled as such', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: { configured: true, reason: null, mode: 'model', tools: [] },
      });
    return route.fulfill({
      json: {
        answer: '已為 AAPL 啟動研究。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: ['start_research'],
        reports: [],
        report: null,
        data: {
          started_jobs: [
            {
              job_id: 'aaaaaaaa-1111-4111-8111-111111111111',
              instrument_id: '11111111-1111-4111-8111-111111111111',
              role: 'technical',
              origin: 'chat',
              status: 'queued',
            },
          ],
        },
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('啟動 AAPL 研究');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  // The job the turn started is shown, and it says where it came from.
  await expect(page.getByTestId('chat-started-jobs')).toBeVisible();
  await expect(page.getByTestId('chat-started-origin')).toContainText('由聊天發起');
  await expect(page.getByTestId('chat-started-job-id')).toContainText('aaaaaaaa');
  // The drawer says that the job is bounded like any other research.
  await expect(page.getByTestId('chat-started-jobs')).toContainText('月預算');
});

test('a turn that started no research shows no started job', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: { configured: true, reason: null, mode: 'model', tools: [] },
      });
    return route.fulfill({
      json: {
        answer: '只是回答問題。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: [],
        reports: [],
        report: null,
        data: { started_jobs: [] },
      },
    });
  });
  await login(page, market);
  await page.getByRole('button', { name: '查詢助手', exact: true }).click();
  await page.getByLabel('聊天訊息', { exact: true }).fill('你好');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.locator('.chat-answer')).toContainText('只是回答問題');
  // Nothing is claimed that the server did not start.
  await expect(page.getByTestId('chat-started-jobs')).toHaveCount(0);
});

test('pinned assistant stays open across menu tabs and workspace collapse until Close is clicked', async ({
  page,
  market,
}) => {
  await page.route('**/v1/chat', async (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({
        json: { configured: true, reason: null, mode: 'model', tools: [] },
      });
    }
    return route.fulfill({
      json: {
        answer: '助手已釘選保持開啟。',
        mode: 'model',
        ok: true,
        reason: null,
        tools: [],
        reports: [],
        report: null,
        data: { started_jobs: [] },
      },
    });
  });

  await login(page, market);
  await page.getByTestId('nav-chat').click();
  const drawer = page.getByTestId('chat-drawer');
  await expect(drawer).toBeVisible();

  await page.getByLabel('聊天訊息', { exact: true }).fill('測試釘選');
  await page.getByRole('button', { name: '送出問題', exact: true }).click();
  await expect(page.locator('.chat-answer')).toContainText('助手已釘選保持開啟');

  await page.getByRole('button', { name: '帳戶與委託', exact: true }).click();
  await expect(page.getByRole('heading', { name: '帳戶與委託', exact: true })).toBeVisible();
  await expect(drawer).toBeVisible();
  await expect(page.locator('.chat-answer')).toContainText('助手已釘選保持開啟');

  await page.getByTestId('workspace-accordion-toggle').click();
  await expect(page.getByTestId('workspace-nav-items')).toBeHidden();
  await expect(drawer).toBeVisible();

  await page.getByRole('button', { name: '關閉聊天', exact: true }).click();
  await expect(drawer).toHaveCount(0);
});

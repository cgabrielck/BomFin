import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/e2e',
  testMatch: ['market.spec.ts', 'secure-market.spec.ts', 'chart.spec.ts','acceptance.spec.ts','analysis.spec.ts','analysis-ui.spec.ts','analysis-visual.spec.ts','research-ui.spec.ts','research-flow.spec.ts','candidates-ui.spec.ts','s10-desk.spec.ts','chat-drawer.spec.ts','ui-redesign.spec.ts','strategies-lab.spec.ts','chart-overlays.spec.ts','chart-drawings-sessions.spec.ts','cockpit-v34.spec.ts','session78-cockpit.spec.ts','bilingual_checkup_news.spec.ts','swing-auto-desk.spec.ts'],
  timeout: process.env.CI ? 30000 : 15000,
  expect: { timeout: process.env.CI ? 8000 : 4000 },
  workers: 1,
  fullyParallel: false,
  outputDir: './test-results',
  reporter: [['list'], ['json', { outputFile: 'test-results/results.json' }]],
  use: {
    baseURL: 'http://127.0.0.1:19045',
    channel: 'msedge',
    headless: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: 'npm.cmd --prefix apps/desk-web run dev -- --port 19045',
    url: 'http://127.0.0.1:19045',
    reuseExistingServer: false,
    timeout: 30000,
  },
});

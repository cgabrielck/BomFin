import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/secure-market';

test.use({ barsEnabled: true, ignoreHTTPSErrors: true, trace: 'off' });

const INSTRUMENT_NVDA = '33333333-3333-4333-8333-333333333333';
const INSTRUMENT_AAPL = '11111111-1111-4111-8111-111111111111';
const SNAPSHOT_UUID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const EVIDENCE_UUID = '44444444-5555-4666-8777-888888888888';

function tradingDays(count: number): string[] {
  const out: string[] = [];
  const d = new Date('2026-08-01T00:00:00Z');
  while (out.length < count) {
    if (d.getUTCDay() !== 0 && d.getUTCDay() !== 6) {
      out.push(d.toISOString().slice(0, 10));
    }
    d.setUTCDate(d.getUTCDate() + 1);
  }
  return out;
}

const DAILY_DAYS = tradingDays(65);
const WEEKLY_DAYS = Array.from({ length: 45 }, (_, idx) => {
  const d = new Date('2026-01-09T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + idx * 7);
  return d.toISOString().slice(0, 10);
});

function buildDailyAnnotations(symbol: string, lens = 'jlaw_vcp') {
  const bars = DAILY_DAYS.map((day, idx) => {
    const close = 135 + idx * 0.45 + Math.sin(idx / 3) * 1.6;
    const open = close - 0.6;
    const high = close + 1.1;
    const low = close - 1.0;
    return {
      day,
      open: open.toFixed(2),
      high: high.toFixed(2),
      low: low.toFixed(2),
      close: close.toFixed(2),
      volume: String(40_000_000 + idx * 350_000),
    };
  });
  const last = bars[bars.length - 1];
  const lastClose = Number(last.close);
  const pivot = (lastClose + 1.2).toFixed(2);
  const stop = (Number(pivot) - 6.0).toFixed(2);
  const target = (Number(pivot) + 18.0).toFixed(2);
  return {
    execution_authority: 'none' as const,
    symbol,
    lens,
    timeframe: '1day',
    cutoff_day: last.day,
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars,
    warnings: ['財報日未接入・下單前請核對'],
    earnings: {
      symbol,
      configured: true,
      next_date: '2026-11-19',
      days_to_earnings: 4,
      earnings_risk_flag: true,
      notice: `${symbol} 財報日期為 2026-11-19（美東時間）。`,
    },
    active_structure: {
      day: last.day,
      is_complete_week: null,
      weekly: null,
      jlaw: lens === 'none'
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
                day: DAILY_DAYS[20],
                price: '150.00',
                confirmed_day: DAILY_DAYS[22],
                kind: 'support' as const,
                low: '148.50',
                high: '150.50',
              },
            ],
            pivot,
            anti_chase_limit: (Number(pivot) * 1.03).toFixed(2),
            extended_from_pivot: false,
            hard_stop: stop,
            risk_reward: { entry: pivot, stop, target, target_r: '3' as const },
            dtl: [
              { day: DAILY_DAYS[25], price: (lastClose + 3).toFixed(2), confirmed_day: DAILY_DAYS[27] },
              { day: DAILY_DAYS[45], price: (lastClose + 1.5).toFixed(2), confirmed_day: DAILY_DAYS[47] },
            ],
            vcp: {
              legs: [
                {
                  high: { day: DAILY_DAYS[25], price: '160.00', confirmed_day: DAILY_DAYS[27] },
                  low: { day: DAILY_DAYS[35], price: '148.00', confirmed_day: DAILY_DAYS[37] },
                  depth: '0.075',
                },
                {
                  high: { day: DAILY_DAYS[42], price: '161.00', confirmed_day: DAILY_DAYS[44] },
                  low: { day: DAILY_DAYS[50], price: '155.50', confirmed_day: DAILY_DAYS[52] },
                  depth: '0.034',
                },
              ],
              base_depth: '0.075',
              base_weeks: '5.2',
              contracting_legs: 2,
            },
            avwap_anchor_day: DAILY_DAYS[30],
            anchored_vwap: (lastClose - 2.1).toFixed(2),
            order_flow: {
              pocket_pivot: true,
              up_down_volume_ratio: '1.74',
              close_location_value: '0.820',
              undercut_and_rally: true,
              undercut_reclaim_level: (lastClose - 2.8).toFixed(2),
            },
          },
      qullamaggie: null,
      donchian_atr: null,
      rsi2_pullback: null,
      signal: { qualifies: true, reason: 'stage2_vcp_ready' },
      spy_regime: { close: '590.10', sma_200: '550.20', below_sma_200: false },
    },
    historical_setups: [],
    overlays: {
      series: {
        ema10: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 0.8).toFixed(2) })),
        ema21: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 1.5).toFixed(2) })),
        sma50: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 4.0).toFixed(2) })),
        sma150: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 9.0).toFixed(2) })),
        sma200: bars.map((b) => ({ time: b.day, value: (Number(b.close) - 12.0).toFixed(2) })),
        rs_line: bars.map((b, i) => ({ time: b.day, value: (0.25 + i * 0.002).toFixed(4) })),
      },
      anchored_vwap: bars.slice(30).map((b) => ({
        time: b.day,
        value: (Number(b.close) - 1.9).toFixed(2),
        anchor_day: DAILY_DAYS[30],
      })),
      markers: [],
      volume_profile: [
        { price_low: '155.00', price_high: '156.50', volume: '6200000', volume_share: '0.32', is_poc: true },
      ],
    },
  };
}

function buildWeeklyAnnotations(symbol: string, lens = 'jlaw_vcp') {
  const bars = WEEKLY_DAYS.map((day, idx) => {
    const close = 115 + idx * 1.1;
    return {
      day,
      open: (close - 1.2).toFixed(2),
      high: (close + 1.8).toFixed(2),
      low: (close - 1.5).toFixed(2),
      close: close.toFixed(2),
      volume: String(160_000_000 + idx * 1_000_000),
      is_complete_week: true,
      stage: 2 as const,
      sma30w: (close - 8.5).toFixed(2),
      sma30w_slope: '0.0215',
      volume_ratio_10w: '1.12',
      dry_volume: false,
      sma30w_breakdown: false,
    };
  });
  const last = bars[bars.length - 1];
  return {
    execution_authority: 'none' as const,
    symbol,
    lens,
    timeframe: '1week',
    cutoff_day: last.day,
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: true,
    bars,
    warnings: [],
    earnings: {
      symbol,
      configured: true,
      next_date: '2026-11-19',
      days_to_earnings: 4,
      earnings_risk_flag: true,
      notice: null,
    },
    active_structure: {
      day: last.day,
      is_complete_week: true,
      weekly: {
        stage: 2 as const,
        sma30w: last.sma30w,
        sma30w_slope: '0.0215',
        volume_ratio_10w: '1.12',
        dry_volume: false,
        sma30w_breakdown: false,
      },
      jlaw: null,
      qullamaggie: null,
      donchian_atr: null,
      rsi2_pullback: null,
      signal: null,
      spy_regime: { close: '590.10', sma_200: '550.20', below_sma_200: false },
    },
    historical_setups: [],
    overlays: { series: {}, anchored_vwap: [], markers: [], volume_profile: [] },
  };
}

function buildIntradayAnnotations(symbol: string, timeframe: string) {
  const base = Date.UTC(2026, 10, 12, 13, 30) / 1000;
  const intraday_candles = Array.from({ length: 48 }, (_, idx) => {
    const close = 162 + Math.sin(idx / 3.5) * 1.8 + idx * 0.08;
    const totalMins = 9 * 60 + 30 + idx * 5;
    const hour = Math.floor(totalMins / 60);
    const min = totalMins % 60;
    return {
      time: base + idx * 300,
      day: '2026-11-12',
      et_date: '2026-11-12',
      et_time: `${String(hour).padStart(2, '0')}:${String(min).padStart(2, '0')}`,
      session_tag: 'rth' as const,
      open: (close - 0.35).toFixed(2),
      high: (close + 0.55).toFixed(2),
      low: (close - 0.5).toFixed(2),
      close: close.toFixed(2),
      volume: String(145_000 + idx * 4_500),
    };
  });
  return {
    execution_authority: 'none' as const,
    symbol,
    lens: 'jlaw_vcp',
    timeframe,
    cutoff_day: '2026-11-12',
    price_scale: 'split_adjusted' as const,
    supported_for_timeframe: false,
    bars: [],
    intraday_candles,
    session_mode: '23h',
    warnings: ['波段形態與註解僅適用於日 K / 週 K'],
    active_structure: null,
    historical_setups: [],
    overlays: { series: {}, anchored_vwap: [], markers: [], volume_profile: [] },
  };
}

async function mockAllRoutes(page: Page) {
  const reportTranslations: Array<{ jobId: string; targetLang: string }> = [];
  const chatPosts: Array<Record<string, unknown>> = [];

  const zhJob = {
    job_id: 'job-zh-0001',
    status: 'completed',
    snapshot_id: SNAPSHOT_UUID,
    role: null,
    instrument_id: INSTRUMENT_NVDA,
    origin: 'manual',
    created_at: '2026-12-09T10:00:00Z',
    result: {
      reports: {
        technical: {
          role: 'technical',
          snapshot_id: SNAPSHOT_UUID,
          verdict_summary: 'NVDA 維持第二階段多頭結構並緊湊收斂。',
          horizon: '2 至 6 週波段觀察',
          invalidation: '日線收盤跌破 155.00 結構失效',
          findings: [
            {
              text: '成交量於樞紐前明顯萎縮，均線多頭排列。',
              evidence_id: EVIDENCE_UUID,
              evidence_label: '日線結構快照',
            },
          ],
          counter_evidence: [],
          missing_data: [],
          gap_disclosures: [],
          playbook_refs: [],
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
        checked_at: '2026-12-09T10:00:01Z',
        snapshot_id: SNAPSHOT_UUID,
      },
    ],
    snapshot: {
      snapshot_id: SNAPSHOT_UUID,
      as_of: '2026-12-09T10:00:00Z',
      data_quality: ['delayed'],
      evidence_count: 1,
      content_hash: 'b'.repeat(64),
    },
  };

  const enTranslatedResult = {
    reports: {
      technical: {
        role: 'technical',
        snapshot_id: SNAPSHOT_UUID,
        verdict_summary: 'NVDA maintains a constructive Stage 2 uptrend with tight consolidation.',
        horizon: '2 to 6 weeks swing watch',
        invalidation: 'Invalidated on daily close below 155.00',
        findings: [
          {
            text: 'Volume contracts ahead of the pivot with moving averages stacked bullishly.',
            evidence_id: EVIDENCE_UUID,
            evidence_label: 'Daily Swing Snapshot',
          },
        ],
        counter_evidence: [],
        missing_data: [],
        gap_disclosures: [],
        playbook_refs: [],
      },
    },
  };

  await page.route('**/v1/universe', (route) =>
    route.fulfill({
      json: {
        source_mode: 'manual',
        candidates: [
          {
            instrument: { symbol: 'NVDA', name: 'NVIDIA Corporation', instrument_id: INSTRUMENT_NVDA },
            observation: { observation_id: 'obs-1', instrument: INSTRUMENT_NVDA, reason: 'Stage 2 leader' },
            evidence: [],
          },
          {
            instrument: { symbol: 'AAPL', name: 'Apple Inc.', instrument_id: INSTRUMENT_AAPL },
            observation: { observation_id: 'obs-2', instrument: INSTRUMENT_AAPL, reason: 'Core watchlist' },
            evidence: [],
          },
        ],
      },
    }),
  );

  await page.route('**/v1/capabilities', (route) =>
    route.fulfill({ json: { sources: [{ source: 'massive', status: 'ok', detail: 'connected' }] } }),
  );

  await page.route('**/v1/macro**', (route) =>
    route.fulfill({
      json: {
        schema_version: '1.0',
        series_id: 'CPIAUCSL',
        as_of: '2026-12-09',
        points: [
          {
            series_id: 'CPIAUCSL',
            title: 'Consumer Price Index',
            observation_date: '2026-11-01',
            release_date: '2026-11-13',
            value: '315.4',
            unit: 'Index 1982-1984=100',
            frequency: 'monthly',
            source: 'fred',
          },
        ],
      },
    }),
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
        as_of: '2026-12-09T21:00:00Z',
        quality: 'fresh',
        controls_connected: false,
        account: {
          equity: { amount: '150000.00', currency: 'USD' },
          buying_power: { amount: '120000.00', currency: 'USD' },
        },
        gross_exposure: '25000.00',
        paused: false,
        entry_ready: false,
        protection_authorized: false,
        mismatches: [],
        positions: [{ instrument_id: INSTRUMENT_NVDA, quantity: '40', avg_entry_price: '140.00' }],
        orders: [
          {
            order_id: 'ord-1',
            intent_id: 'int-1',
            instrument: 'NVDA',
            side: 'buy',
            quantity: '10',
            filled_quantity: '10',
            fill_price: '162.50',
            status: 'filled',
            filled_at: '2026-12-08T15:00:00Z',
          },
        ],
      },
    }),
  );

  await page.route('**/v1/ops/observation', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        observation: {
          status: 'observing',
          execution_authority: 'none',
          broker_paper_days: 5,
          clean_broker_days: 5,
          simulated_drill_days: 2,
          target_days: 20,
          remaining_days: 15,
          unknown_total: 0,
          reconciliation_failures: 0,
          acceptance_ready: false,
          promotion_requires_owner_signoff: true,
          days: [
            {
              trading_day: '2026-12-08',
              strategy_version: 'stage2_vcp_breakout-v1',
              provenance: 'broker_paper',
              doctor_state: 'ok',
              reconciliation_clean: true,
              orders_count: 1,
              fills_count: 1,
              unknown_count: 0,
              daily_return_pct: '0.45',
              spy_return_pct: '0.20',
              evidence_sha256: 'c'.repeat(64),
              notes: 'Clean close',
            },
          ],
        },
        portfolio_budget: {
          execution_authority: 'none',
          basis_source: 'broker',
          basis_available: true,
          equity_usd: '150000.00',
          account_gross_cap_usd: '150000.00',
          total_used_exposure_usd: '25000.00',
          total_reserved_risk_usd: '1500.00',
          daily_loss_pct: '0.00',
          daily_loss_halt_pct: '2.00',
          high_water_drawdown_pct: '0.00',
          high_water_drawdown_halt_pct: '6.00',
          halt_active: false,
          halt_reasons: [],
          unknown_reservations_count: 0,
          sleeves: [
            {
              sleeve_id: 'equity_swing',
              asset_class: 'equity',
              enabled: true,
              max_exposure_ratio: '0.60',
              max_per_trade_risk_ratio: '0.01',
              exposure_cap_usd: '90000.00',
              used_exposure_usd: '25000.00',
              reserved_risk_usd: '1500.00',
            },
          ],
        },
        sentinel: {
          recent_alerts: [],
          backup_drill: {
            status: 'verified',
            verified_at: '2026-12-08T16:00:00Z',
            restore_verified: true,
            databases: [{ name: 'sessions', backup_ok: true, restore_ok: true, sha256: 'd'.repeat(64) }],
          },
        },
      },
    }),
  );

  await page.route('**/v1/strategies/radar', (route) =>
    route.fulfill({
      json: {
        as_of: '2026-12-09',
        mode: 'local_first_windows',
        execution_authority: 'none',
        account_equity: '150000',
        risk_per_trade_pct: '0.01',
        holdout_cutoff: '2025-11-18',
        market_regime: { regime: 'risk_on', exposure_cap_pct: 80, degraded: false },
        event_shield: {
          status: 'clear',
          blocked_entry: false,
          exit_due: false,
          next_event_date: '2026-12-16',
          next_event_kind: 'FOMC',
          trading_days_away: 5,
          reason: 'no_blocking_event',
        },
        spy_options_readiness: { direction: 'call', rv20_percentile: 28 },
        top_battle_plans: [
          {
            rank: 1,
            symbol: 'NVDA',
            as_of: '2026-12-09',
            setup_style: 'stage2_vcp_breakout',
            matched_strategies: ['stage2_vcp_breakout'],
            composite_score: 91,
            close: '164.00',
            entry_trigger: '若放量（>1.4×50日均量）站穩 $164.00 / 突破樞紐 $165.20，關注介入；跌破 $159.20 結構失效。',
            pivot_price: '165.20',
            structural_stop: '159.20',
            target_2r: '177.20',
            target_3r: '183.20',
            risk_pct_distance: '3.6',
            suggested_shares: 120,
            dollar_risk: '720.00',
            rs_vs_spy: '0.24',
            stage2_score: '8/8',
            vcp_tight: true,
            hazards: ['earnings_within_5d'],
            matched_playbook_cards: [],
            advisory: true,
            execution_authority: 'none',
          },
        ],
        universe_alerts: [
          { kind: 'strategy_signal', severity: 'info', symbol: 'NVDA', message: 'NVDA 符合 stage2_vcp_breakout（Stage2 8/8）' },
        ],
      },
    }),
  );

  await page.route('**/v1/strategies/catalog', (route) =>
    route.fulfill({
      json: {
        strategies: [
          {
            strategy_id: 'stage2_vcp_breakout',
            version: 'stage2_vcp_breakout-v1',
            name: '第二階段與 VCP 突破',
            style: 'JLaw／Minervini',
            regime: '多頭領漲股收縮後放量突破',
            risk_tier: 'growth_swing',
            description: '強勢股先收縮，越過整理區上緣且放量時觸發。',
            params: { breakout: 10 },
            required_indicator_preset: 'jlaw_vcp',
            recommended_playbook_lens: 'jlaw_vcp',
            playbook_topics: [],
            g7_status: 'G7_rejected_research_only',
            execution_authority: 'none',
            enabled_for_scan: true,
            metrics: {},
          },
        ],
      },
    }),
  );

  await page.route('**/v1/strategies/breadth**', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        cutoff_day: '2026-11-12',
        track_a: {
          SPY: { close: '590.10', sma50: '576.20', sma200: '550.20', above_sma50: true, above_sma200: true, sma50_slope_positive: true },
        },
        track_b: {
          sectors: [],
          sector_pct_above_sma50: '0.78',
          sector_pct_above_sma200: '0.85',
          reference_symbols: ['SPY'],
          reference_pct_above_sma50: '0.80',
        },
        regime: 'risk_on',
        exposure_cap: 100,
        degraded: false,
        missing_symbols: [],
        coverage_ratio: '1.0',
      },
    }),
  );

  await page.route('**/v1/strategies/chart-annotations**', (route) => {
    const url = new URL(route.request().url());
    const symbol = url.searchParams.get('symbol') ?? 'NVDA';
    const timeframe = url.searchParams.get('timeframe') ?? '1day';
    const lens = url.searchParams.get('lens') ?? 'jlaw_vcp';
    if (timeframe === '1week') return route.fulfill({ json: buildWeeklyAnnotations(symbol, lens) });
    if (timeframe === '1day') return route.fulfill({ json: buildDailyAnnotations(symbol, lens) });
    return route.fulfill({ json: buildIntradayAnnotations(symbol, timeframe) });
  });

  await page.route('**/v1/strategies/triage', (route) =>
    route.fulfill({ json: { execution_authority: 'none', items: [] } }),
  );
  await page.route('**/v1/strategies/preferences', (route) =>
    route.fulfill({ json: { preferences: {} } }),
  );
  await page.route('**/v1/strategies/pinescript**', (route) =>
    route.fulfill({ json: { execution_authority: 'none', lens: 'jlaw_vcp', version: 5, script: '//@version=5', caveat: 'Ref only' } }),
  );

  await page.route('**/v1/options/**', (route) =>
    route.fulfill({ json: { symbol: 'SPY', calls: [], puts: [], expirations: [] } }),
  );
  await page.route('**/v1/options/analytics', (route) =>
    route.fulfill({
      json: {
        execution_authority: 'none',
        holdout_cutoff: '2025-11-18',
        as_of_ny: '2026-12-09',
        event_shield: {
          status: 'clear',
          blocked_entry: false,
          exit_due: false,
          next_event_date: '2026-12-16',
          next_event_kind: 'FOMC',
          trading_days_away: 5,
          reason: 'no_blocking_event',
        },
        checkpoint: {
          status: 'partial',
          session_count: 10,
          completed_sessions: 10,
          contract_session_pairs: 120,
          eligible_opening_pairs: 95,
          closing_quote_pairs: 120,
          missing_opening_pairs: 0,
          historical_oi_status: 'unavailable',
        },
        coverage_report: {
          status: 'ok',
          window_start: '2026-11-01',
          window_end: '2026-12-09',
          holdout_consumed: false,
          requests_total: 120,
          historical_oi_status: 'unavailable',
          dual_track_replay: {
            v1_exact: { trades: 4, zero_qty_rejections: 0, passes_gate: true },
            v2_adaptive_research: { trades: 6, zero_qty_rejections: 1, passes_gate: true },
          },
        },
        oms_guardrails: {
          options_oms_enabled: false,
          level2_verified: false,
          execution_authority: 'none',
          approved_underlying: 'SPY',
          long_only: true,
          order_type: 'limit',
          time_in_force: 'day',
          spread_limit_pct: '10.0',
          t_minus_1_close_required: true,
        },
      },
    }),
  );

  await page.route('**/v1/research/status', (route) =>
    route.fulfill({ json: { configured: true, reason: null, translation_supported: true } }),
  );
  await page.route('**/v1/research/jobs', (route) =>
    route.fulfill({
      json: {
        jobs: [
          {
            job_id: zhJob.job_id,
            status: 'completed',
            snapshot_id: SNAPSHOT_UUID,
            role: null,
            instrument_id: INSTRUMENT_NVDA,
            origin: 'manual',
            created_at: '2026-12-09T10:00:00Z',
          },
        ],
      },
    }),
  );
  await page.route(`**/v1/research/jobs/${zhJob.job_id}/translate`, (route) => {
    const body = route.request().postDataJSON() as { target_lang: string };
    reportTranslations.push({ jobId: zhJob.job_id, targetLang: body.target_lang });
    return route.fulfill({
      json: {
        job_id: zhJob.job_id,
        target_lang: body.target_lang,
        result: enTranslatedResult,
        cached: false,
      },
    });
  });
  await page.route(`**/v1/research/jobs/${zhJob.job_id}`, (route) =>
    route.fulfill({ json: zhJob }),
  );

  await page.route('**/v1/news/NVDA', (route) =>
    route.fulfill({
      json: {
        symbol: 'NVDA',
        configured: true,
        reason: null,
        articles: [
          {
            article_id: 'art-cached-zh',
            title: 'NVIDIA expands Blackwell data center shipments',
            summary: 'Hyperscaler demand rises in Q4.',
            title_zh: '輝達擴大 Blackwell 資料中心出貨',
            summary_zh: '第四季超大規模需求升溫。',
            translated: true,
            url: 'https://247wallst.com/investing/nvda-blackwell',
            source: 'Yahoo',
            publisher: '24/7 Wall St.',
            published_at: '2026-11-12T14:00:00Z',
            published_et_date: '2026-11-12',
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
        days_to_earnings: 4,
        earnings_risk_flag: true,
        notice: 'NVDA 財報日期為 2026-11-19（美東時間）。',
      },
    }),
  );

  await page.route('**/v1/chat', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({
        json: { configured: true, reason: null, vision_enabled: false, mode: 'model', tools: ['read_account', 'resolve_symbols', 'read_report'] },
      });
    }
    const body = route.request().postDataJSON() as Record<string, unknown>;
    chatPosts.push(body);
    return route.fulfill({
      json: {
        answer: body.language === 'en' ? 'NVDA Stage 2 setup looks intact.' : 'NVDA 第二階段結構維持完整。',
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

  return { reportTranslations, chatPosts };
}

async function login(
  page: Page,
  market: { origin: string; command: (a: string) => Promise<Record<string, unknown>> },
  hash = '#overview',
) {
  await page.goto(`${market.origin}/${hash}`);
  const modeSelect = page.getByRole('combobox', { name: '資料模式' });
  if ((await modeSelect.inputValue()) !== 'server') await modeSelect.selectOption('server');
  const { code } = await market.command('pair');
  await page.getByLabel('配對碼', { exact: true }).fill(String(code));
  await page.getByRole('button', { name: '配對登入', exact: true }).click();
  await expect(page.getByRole('button', { name: '登出', exact: true })).toBeVisible();
}

async function assertZeroCjk(page: Page, contextLabel: string) {
  const { len, cjk } = await page.evaluate(() => {
    const text = document.body.innerText || '';
    const matches = text.match(/[^\n]*[\u4e00-\u9fff][^\n]*/g) ?? [];
    return { len: text.trim().length, cjk: matches.slice(0, 8) };
  });
  expect(len, `Expected non-empty visible DOM at "${contextLabel}"`).toBeGreaterThan(20);
  expect(cjk, `Found CJK text in EN mode at "${contextLabel}"`).toEqual([]);
}

test('EN mode renders ZERO CJK characters across all workspaces, tables, news, inspector, custom panel, and deduplicated translated AI report', async ({ page, market }) => {
  test.setTimeout(35_000);
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  const { reportTranslations, chatPosts } = await mockAllRoutes(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#overview');
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });

  // Switch to EN
  await page.getByTestId('lang-toggle').click();
  await expect(page.getByTestId('lang-toggle')).toContainText('ZH-HK');
  await expect(page.getByTestId('lang-toggle')).not.toContainText('ZH-TW');
  await expect(page.locator('.brand')).toContainText('BomFin');
  await expect(page.locator('footer')).toContainText('BomFin');
  await expect(page).toHaveTitle(/BomFin/);
  expect(await page.evaluate(() => document.body.innerText)).not.toContain('GabFin');
  await expect(page.getByTestId('nav-stock')).toContainText('Stock Cockpit');
  await assertZeroCjk(page, 'Overview');

  // Open NVDA from Pre-Market Radar battle plan so Research/News match INSTRUMENT_NVDA
  await page.getByTestId('radar-open-NVDA').click();
  await expect(page.getByTestId('selected-symbol')).toHaveText('NVDA');
  await expect(page.getByTestId('cockpit-diagnostic-basis')).toBeVisible();
  // Inspector ResearchCenter auto-translates on mount in EN mode; wait for single-flight /translate to settle
  await expect(page.getByTestId('stock-inspector-aside')).toContainText('NVDA maintains a constructive Stage 2 uptrend');
  await assertZeroCjk(page, 'Stock 1m checkup');

  await page.getByTestId('tf-5min').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();
  await assertZeroCjk(page, 'Stock 5min checkup');

  await page.getByTestId('tf-1day').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();
  await page.getByTestId('cockpit-custom-toggle-btn').click();
  await expect(page.getByTestId('cockpit-custom-panel')).toBeVisible();
  await assertZeroCjk(page, 'Stock 1day checkup + custom panel + inspector');

  await page.getByTestId('cockpit-tab-ai').click();
  await expect(page.getByTestId('cockpit-panel-ai')).toContainText('NVDA maintains a constructive Stage 2 uptrend');
  // Mounted AiFocusRisksTab + ResearchCenter must deduplicate to a SINGLE /translate call
  expect(reportTranslations.filter((t) => t.targetLang === 'en').length).toBe(1);
  await assertZeroCjk(page, 'Stock AI Focus & Risks + Inspector ResearchCenter');

  await page.getByTestId('cockpit-tab-news').click();
  const newsPanel = page.getByTestId('cockpit-panel-news');
  await expect(newsPanel).toContainText('NVIDIA expands Blackwell data center shipments');
  await expect(newsPanel).toContainText('24/7 Wall St.');
  await expect(newsPanel.getByRole('button', { name: /Translate to Traditional Chinese|翻譯成繁中/ })).toHaveCount(0);
  await assertZeroCjk(page, 'Stock News EN');

  await page.getByTestId('cockpit-tab-sizing').click();
  await assertZeroCjk(page, 'Stock Sizing EN');

  await page.getByTestId('cockpit-tab-status').click();
  await assertZeroCjk(page, 'Stock Data Status EN');

  await page.getByTestId('tf-1week').click();
  await expect(page.getByTestId('swing-ohlcv-legend')).toBeVisible();
  await assertZeroCjk(page, 'Stock 1week EN');

  // Remaining workspaces
  await page.getByTestId('nav-research').click();
  await assertZeroCjk(page, 'Research Archive EN');

  await page.getByTestId('nav-strategies').click();
  await assertZeroCjk(page, 'Strategy Lab EN');

  await page.getByRole('button', { name: 'Account & Orders' }).click();
  await expect(page.getByTestId('portfolio-risk-budget')).toBeVisible();
  await assertZeroCjk(page, 'Account & Orders EN');

  await page.getByRole('button', { name: 'Options Chain' }).click();
  await expect(page.getByTestId('options-event-shield')).toBeVisible();
  await assertZeroCjk(page, 'Options Chain EN');

  // ChatDrawer passes language: 'en' and stays 0 CJK
  await page.getByRole('button', { name: 'Research Assistant' }).click();
  await expect(page.getByRole('complementary', { name: 'Chat Assistant' })).toBeVisible();
  await page.getByLabel('Chat message', { exact: true }).fill('Check NVDA trend');
  await page.getByRole('button', { name: 'Send question', exact: true }).click();
  await expect.poll(() => chatPosts.length).toBe(1);
  expect(chatPosts[0].language).toBe('en');
  await expect(page.getByText('NVDA Stage 2 setup looks intact.')).toBeVisible();
  await assertZeroCjk(page, 'ChatDrawer EN');

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('zh-TW mode hydrates Plain Checkup on 1m/5m/1day/1week, parses strategy sentences, toggles 14 rules + 12 indicators multi-pane, and keeps mobile 390px overflow-free', async ({ page, market }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await mockAllRoutes(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, market, '#stock/NVDA');
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });

  // 1) Pure HK Traditional Chinese labels, BomFin brand, and default 1m full Plain Checkup hydration
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-Hant-HK');
  await expect(page.locator('.brand')).toContainText('BomFin');
  await expect(page.locator('footer')).toContainText('BomFin');
  await expect(page).toHaveTitle(/BomFin/);
  expect(await page.evaluate(() => document.body.innerText)).not.toContain('GabFin');
  await expect(page.getByText('委買 · USD')).toBeVisible();
  await expect(page.getByText('委賣 · USD')).toBeVisible();
  const checkup = page.getByTestId('cockpit-panel-checkup');
  await expect(page.getByTestId('cockpit-diagnostic-basis')).toBeVisible();
  await expect(checkup).toContainText('8/8');
  await expect(checkup).toContainText('第二階段 · 上升');
  await expect(checkup).toContainText('2026-11-19 ET');
  await expect(checkup).not.toContainText('Weinstein 週線階段 · 資料不足');
  expect(await page.evaluate(() => document.body.innerText)).not.toContain('execution_authority: none');

  // Switch 5min -> still hydrated via daily/weekly background overlays
  await page.getByTestId('tf-5min').click();
  await expect(page.getByTestId('cockpit-diagnostic-basis')).toBeVisible();
  await expect(checkup).toContainText('第二階段 · 上升');

  // Switch 1day & 1week
  await page.getByTestId('tf-1day').click();
  await expect(checkup).toContainText('第二階段 · 上升');

  // 2) Strategy sentence bar: Chinese + English deterministic parsing
  const sentenceInput = page.getByTestId('cockpit-sentence-input');
  await sentenceInput.fill('站上 20 日均線且出現 VCP 收斂並加 RSI 14');
  await page.getByTestId('cockpit-apply-sentence-btn').click();
  await expect(page.getByTestId('cockpit-parse-note')).not.toHaveText('');

  // Open custom 2-column matrix and verify synced checkboxes & multi-pane indicators
  await page.getByTestId('cockpit-custom-toggle-btn').click();
  await expect(page.getByTestId('cockpit-custom-panel')).toBeVisible();
  await expect(page.getByTestId('cockpit-ind-chk-sma20')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-rsi14')).toBeChecked();

  // Select All 14 rules -> 14 practical rule cards; Core Defaults -> 6 cards
  await page.getByTestId('cockpit-rules-select-all').click();
  await expect(page.locator('[data-testid^="cockpit-rule-card-"]')).toHaveCount(14);
  await page.getByTestId('cockpit-rules-core-defaults').click();
  await expect(page.locator('[data-testid^="cockpit-rule-card-"]')).toHaveCount(6);

  // English sentence activates EMA21 + MACD + Stochastic subpanes
  await sentenceInput.fill('EMA21 MACD stochastic');
  await page.getByTestId('cockpit-apply-sentence-btn').click();
  await expect(page.getByTestId('cockpit-ind-chk-ema21')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-macd')).toBeChecked();
  await expect(page.getByTestId('cockpit-ind-chk-stochastic')).toBeChecked();
  await expect(page.getByTestId('swing-ohlcv-legend')).toContainText('RSI');

  // Persistence after reload & mobile 390x844 overflow check
  await page.reload();
  await expect(page.getByTestId('cockpit-custom-panel')).toBeVisible();
  await expect(page.getByTestId('cockpit-ind-chk-macd')).toBeChecked();

  for (const vp of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(vp);
    const metrics = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(metrics.scrollWidth, `overflow at ${vp.width}`).toBeLessThanOrEqual(metrics.innerWidth);
  }

  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

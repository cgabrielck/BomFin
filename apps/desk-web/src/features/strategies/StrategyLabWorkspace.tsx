import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { useTimezone } from '../../app/TimezoneContext';
import {
  getCachedStrategyCatalog,
  getCachedStrategyReports,
  getCachedStrategyScan,
  getSessionCacheEpoch,
  runStrategyScanCached,
  setCachedStrategyCatalog,
  setCachedStrategyReport,
  subscribeSessionCacheClear,
} from '../../shared/cache/deskCache';
import {
  containsCjk,
  localizeExecutionAuthority,
  localizePlaybookCard,
  localizeStrategyDetails,
  localizeStrategyLimitation,
  localizeStrategyName,
} from '../../shared/i18n/backendText';
import { useI18n, tMsg, type I18nContextValue, type Lang } from '../../shared/i18n/I18nContext';
import {
  fetchStrategiesCatalog,
  fetchStrategyReport,
  fetchStrategyScan,
  readStrategyCsrfToken,
  saveStrategyPreferences,
  searchPlaybooks,
  type PeriodMetrics,
  type PlaybookEntry,
  type StrategyCatalogItem,
  type StrategyCatalogResponse,
  type StrategyPreferencesView,
  type StrategyReportResponse,
  type StrategyScanCard,
  type StrategyScanResponse,
} from '../../shared/transport/strategies';
import { CompressIcon, ExpandIcon, RefreshIcon, SearchIcon } from '../../shared/ui/Icons';
import { StrategyStudio } from './StrategyStudio';
import { canCloneStrategy, cloneStrategy, initialSource } from './studioDraft';

type RiskFilter = 'all' | 'growth_swing' | 'defensive';
type SectionView = 'all' | 'scoreboard' | 'scan' | 'playbooks';

interface StrategyLabWorkspaceProps {
  onInspectSymbol: (symbol: string) => void;
}

const BEGINNER_EXPLANATIONS: Record<
  string,
  { howItEarns: readonly [string, string]; whenItLoses: readonly [string, string] }
> = {
  stage2_vcp_breakout: {
    howItEarns: [
      '專注處於多頭排列（Stage 2）的領漲股，等波動與量能收縮（VCP）後放量突破進場，順勢吃主升段。',
      'Focuses on Stage 2 uptrending leaders, entering as volatility and volume contract (VCP) and break out on high volume.',
    ],
    whenItLoses: [
      '震盪市或假突破頻繁時容易被洗盤止損；大盤轉空時機會大幅減少。',
      'Choppy markets and frequent false breakouts trigger whipsaw stops; opportunities shrink sharply in bear regimes.',
    ],
  },
  qullamaggie_flag_breakout: {
    howItEarns: [
      '先找近期已有顯著漲幅的強勢股，等縮量旗形整理貼近均線後突破，並用短期均線移動停利。',
      'Finds strong recent movers consolidating in tight dry-volume flags near short MAs, trailing stops with short moving averages.',
    ],
    whenItLoses: [
      '高波動題材股若遇到隔夜跳空缺口，可能直接跌穿止損位造成滑價虧損。',
      'High-beta names can gap overnight directly through stop levels, causing slippage beyond planned risk.',
    ],
  },
  donchian_trend_atr: {
    howItEarns: [
      '僅在大盤（SPY）站上 200 日線時追蹤 20 日通道突破，以 2 倍 ATR 作為紀律化止損保護。',
      'Trades 20-day channel breakouts only while SPY holds above its 200-day SMA, using disciplined 2x ATR stops.',
    ],
    whenItLoses: [
      '橫盤區間震盪容易出現連續小幅止損，需靠少數大波段趨勢拉高整體期望值。',
      'Sideways range-bound markets generate strings of small stop-outs; expectancy relies on catching outsized trends.',
    ],
  },
  rsi2_trend_pullback: {
    howItEarns: [
      '在股價高於長期均線的前提下，等待短線急跌（RSI(2) 超賣）分批承接，反彈即獲利了結。',
      'Buys short-term RSI(2) oversold dips while price stays above its long-term SMA, taking profits quickly on bounces.',
    ],
    whenItLoses: [
      '若拉回演變成趨勢反轉或基本面利空暴跌，短線承接可能面臨較大單筆回撤。',
      'If a pullback turns into a trend breakdown or earnings shock, catching dips can suffer larger single-trade drawdowns.',
    ],
  },
  dual_momentum_rotation: {
    howItEarns: [
      '每月底比較 SPY 與 QQQ 的中長期動能，持有較強勢 ETF；若兩者皆轉弱則全數退回現金防守。',
      'Compares SPY vs. QQQ momentum at month-end, holding the stronger ETF or rotating fully to cash when both weaken.',
    ],
    whenItLoses: [
      'V 型急跌急漲行情中，月末切換訊號可能略顯滯後，產生進出場磨損。',
      'Sharp V-shaped selloffs and rebounds can lag monthly rebalancing signals, causing rotation whipsaw.',
    ],
  },
  avwap_bear_trap_swing: {
    howItEarns: [
      '在長期上升趨勢中尋找跌破支撐與錨定 VWAP 後迅速放量收復的誘空型態，順勢跟進波段。',
      'Spots bear-trap shakeouts below support and anchored VWAP that reclaim cleanly on strong volume in primary uptrends.',
    ],
    whenItLoses: [
      '弱勢大盤下假跌破往往演變成真破位，若收復失敗未即時止損會擴大虧損。',
      'In weak broad markets, failed shakeouts often turn into real breakdowns if reclaim stops are not respected.',
    ],
  },
};

const STRATEGY_SHORT_NAMES: Record<string, readonly [string, string]> = {
  stage2_vcp_breakout: ['Stage 2 / VCP', 'Stage 2 / VCP'],
  qullamaggie_flag_breakout: ['Qullamaggie 旗形', 'Qullamaggie Flag'],
  donchian_trend_atr: ['Donchian / ATR', 'Donchian / ATR'],
  rsi2_trend_pullback: ['RSI(2) 回檔', 'RSI(2) Pullback'],
  dual_momentum_rotation: ['雙動能輪動', 'Dual Momentum'],
  avwap_bear_trap_swing: ['AVWAP 假跌破', 'AVWAP Bear Trap'],
};

const PRESET_LABELS: Record<string, readonly [string, string]> = {
  standard: ['標準', 'Standard'],
  jlaw_vcp: ['JLaw 波段組', 'JLaw Swing Pack'],
  qullamaggie: ['Qullamaggie 波段組', 'Qullamaggie Swing Pack'],
  classic_trend: ['經典趨勢組', 'Classic Trend Pack'],
  mean_reversion: ['均值回歸組', 'Mean Reversion Pack'],
};

const LENS_LABELS: Record<string, readonly [string, string]> = {
  standard: ['標準綜合', 'Standard Overview'],
  jlaw_vcp: ['JLaw VCP', 'JLaw VCP'],
  qullamaggie: ['Qullamaggie 動能', 'Qullamaggie Momentum'],
  defensive: ['穩健防禦', 'Defensive Risk'],
};

const REGIME_LABELS: Record<string, readonly [string, string]> = {
  bear: ['熊市', 'Bear'],
  bull: ['牛市', 'Bull'],
  chop: ['震盪', 'Chop'],
};

const G7_CHECK_LABELS: Record<string, readonly [string, string]> = {
  positive_main_and_continuous: [
    '主驗證與連續期間皆為正報酬',
    'Positive return across main & continuous periods',
  ],
  drawdown_at_most_20pct: ['各視窗最大回撤 ≤ 20%', 'Max drawdown ≤ 20% across windows'],
  drawdown_at_most_15pct: ['防禦型最大回撤 ≤ 15%', 'Defensive max drawdown ≤ 15%'],
  positive_majority_of_folds: [
    '多數滾動折疊視窗為正報酬',
    'Majority of walk-forward folds positive',
  ],
  single_symbol_at_most_half_net_pnl: [
    '單一標的淨利占比 ≤ 50%',
    'Single symbol share of net PnL ≤ 50%',
  ],
  sharpe_and_calmar_above_random_medians_main: [
    '主驗證 Sharpe / Calmar 優於隨機進場對照組',
    'Main Sharpe / Calmar exceed random-entry medians',
  ],
  profit_factor_at_least_1_3_main_and_continuous: [
    '主驗證與連續期間 PF ≥ 1.30',
    'Profit factor ≥ 1.30 in main & continuous',
  ],
  bear_drawdown_5pp_below_spy: [
    '2022 熊市回撤低於 SPY 至少 5 個百分點',
    '2022 bear drawdown at least 5pp below SPY',
  ],
};

const RED_FLAG_LABELS: Record<string, readonly [string, string]> = {
  extended_from_pivot: ['遠離樞紐點 (>3%)', 'Extended from pivot (>3%)'],
  below_sma200: ['跌破 200 日線', 'Below 200-day SMA'],
};

const PLAYBOOK_CATEGORIES: ReadonlyArray<{ value: string; label: readonly [string, string] }> = [
  { value: '', label: ['全部分類', 'All Categories'] },
  { value: '01-stock-selection', label: ['01 選股與領漲結構', '01 Stock Selection & Leadership'] },
  { value: '02-chart-patterns-vcp', label: ['02 型態與 VCP 收縮', '02 Chart Patterns & VCP'] },
  { value: '03-entry-exit-execution', label: ['03 進出場與執行紀律', '03 Entry, Exit & Execution'] },
  { value: '04-risk-position-sizing', label: ['04 風控與部位管理', '04 Risk & Position Sizing'] },
  { value: '05-market-regime-breadth', label: ['05 大盤環境與廣度', '05 Market Regime & Breadth'] },
  { value: '06-mindset-postmortem', label: ['06 心法與復盤檢討', '06 Mindset & Post-Mortem'] },
];

const PLAYBOOK_YOUTUBERS: ReadonlyArray<{ value: string; label: readonly [string, string] }> = [
  { value: '', label: ['全部創作者', 'All Creators'] },
  { value: 'jlaw', label: ['JLaw', 'JLaw'] },
  { value: 'qullamaggie', label: ['Qullamaggie', 'Qullamaggie'] },
  { value: 'minervini', label: ['Minervini', 'Minervini'] },
];

function categoryLabel(category: string, lang: Lang): string {
  const found = PLAYBOOK_CATEGORIES.find((item) => item.value === category);
  if (found) return lang === 'en' ? found.label[1] : found.label[0];
  return category;
}

function getDemoStrategies(lang: Lang): StrategyCatalogItem[] {
  const copy = (id: string, fbName: string, fbStyle: string, fbRegime: string, fbDesc: string) =>
    localizeStrategyDetails(id, { name: fbName, style: fbStyle, regime: fbRegime, description: fbDesc }, lang);

  const s1 = copy(
    'stage2_vcp_breakout',
    '第二階段與 VCP 突破',
    'JLaw／Minervini',
    '多頭領漲股收縮後放量突破',
    '強勢股先收縮，越過整理區上緣且放量時觸發。',
  );
  const s2 = copy(
    'qullamaggie_flag_breakout',
    '旗形動能突破',
    'Qullamaggie',
    '強勢股上漲後縮量整理的多頭盤',
    '先有一段漲幅，經縮幅、縮量整理後突破旗形。',
  );
  const s3 = copy(
    'donchian_trend_atr',
    '唐奇安通道與 ATR 趨勢',
    '經典趨勢追蹤',
    '大盤偏多且價格走出明確趨勢',
    'SPY 在長期均線上時跟進通道突破，以 ATR 追蹤止損。',
  );
  const s4 = copy(
    'rsi2_trend_pullback',
    'RSI(2) 趨勢回檔',
    '短期均值回歸',
    '長期升勢中的短期拉回',
    '在長期上升趨勢中觀察短期超賣，以反彈或持有日數離場。',
  );
  const s5 = copy(
    'dual_momentum_rotation',
    '雙動能 ETF 輪動',
    '相對與絕對動能',
    '中長期趨勢分化或大盤普遍轉弱',
    '月末比較 SPY 和 QQQ 的中長期動能，兩者皆弱時持現金。',
  );

  return [
    {
      strategy_id: 'stage2_vcp_breakout',
      version: 'stage2_vcp_breakout-v1',
      ...s1,
      risk_tier: 'growth_swing',
      params: { breakout: 10, holding_limit: 40 },
      required_indicator_preset: 'jlaw_vcp',
      recommended_playbook_lens: 'jlaw_vcp',
      playbook_topics: [],
      g7_status: 'G7_not_passed',
      execution_authority: 'none',
      enabled_for_scan: true,
      default_preset: 'jlaw_vcp',
      default_playbook_lens: 'standard',
      benchmark: null,
      metrics: null,
    },
    {
      strategy_id: 'qullamaggie_flag_breakout',
      version: 'qullamaggie_flag_breakout-v1',
      ...s2,
      risk_tier: 'growth_swing',
      params: { flag_min: 5, flag_max: 20, trail_period: 21 },
      required_indicator_preset: 'qullamaggie',
      recommended_playbook_lens: 'qullamaggie',
      playbook_topics: [],
      g7_status: 'G7_not_passed',
      execution_authority: 'none',
      enabled_for_scan: true,
      default_preset: 'jlaw_vcp',
      default_playbook_lens: 'standard',
      benchmark: null,
      metrics: null,
    },
    {
      strategy_id: 'donchian_trend_atr',
      version: 'donchian_trend_atr-v1',
      ...s3,
      risk_tier: 'growth_swing',
      params: { entry_period: 20, exit_period: 10 },
      required_indicator_preset: 'classic_trend',
      recommended_playbook_lens: 'standard',
      playbook_topics: [],
      g7_status: 'G7_not_passed',
      execution_authority: 'none',
      enabled_for_scan: true,
      default_preset: 'jlaw_vcp',
      default_playbook_lens: 'standard',
      benchmark: null,
      metrics: null,
    },
    {
      strategy_id: 'rsi2_trend_pullback',
      version: 'rsi2_trend_pullback-v1',
      ...s4,
      risk_tier: 'defensive',
      params: { rsi_period: 2, holding_limit: 10 },
      required_indicator_preset: 'mean_reversion',
      recommended_playbook_lens: 'defensive',
      playbook_topics: [],
      g7_status: 'G7_not_passed',
      execution_authority: 'none',
      enabled_for_scan: true,
      default_preset: 'jlaw_vcp',
      default_playbook_lens: 'standard',
      benchmark: null,
      metrics: null,
    },
    {
      strategy_id: 'dual_momentum_rotation',
      version: 'dual_momentum_rotation-v1',
      ...s5,
      risk_tier: 'defensive',
      params: { lookback_months: [6, 12], allocation: '1.00' },
      required_indicator_preset: 'classic_trend',
      recommended_playbook_lens: 'defensive',
      playbook_topics: [],
      g7_status: 'G7_not_passed',
      execution_authority: 'none',
      enabled_for_scan: true,
      default_preset: 'jlaw_vcp',
      default_playbook_lens: 'standard',
      benchmark: null,
      metrics: null,
    },
  ];
}

function formatPercent(value: string | null | undefined, signed = false): string {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return '—';
  const pct = parsed * 100;
  const sign = signed && pct > 0 ? '+' : '';
  return `${sign}${pct.toFixed(1)}%`;
}

function formatRatio(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return '—';
  return parsed.toFixed(2);
}

function formatPrice(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return value;
  return `$${parsed.toFixed(2)}`;
}

function signedTone(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '';
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed === 0) return '';
  return parsed > 0 ? 'up' : 'down';
}

function g7BadgeText(status: string, msg: I18nContextValue['msg']): string {
  if (status === 'G7_passed') return msg('已通過 G7', 'G7 Passed');
  return msg('研究驗證（未達 G7）', 'Research Only (Unmet G7)');
}

function verificationBadgeText(status: string, msg: I18nContextValue['msg']): string {
  if (status === 'verified') return msg('已驗證來源', 'Verified Source');
  if (status === 'unverified_transcript' || status === 'extracted_unverified') {
    return msg('字幕待人工覆核', 'Unverified Transcript');
  }
  if (status === 'partial') return msg('部分驗證', 'Partially Verified');
  return status || msg('研究參考', 'Research Ref');
}

function yearlyRows(report: StrategyReportResponse): Array<{ year: string; metrics: PeriodMetrics }> {
  const yearly = report.metrics?.continuous?.yearly;
  if (!yearly) return [];
  const preferredOrder = ['2022', '2023', '2024', '2025'];
  const keys = [
    ...preferredOrder.filter((year) => Boolean(yearly[year])),
    ...Object.keys(yearly).filter((year) => !preferredOrder.includes(year)),
  ];
  return keys.map((year) => ({ year, metrics: yearly[year] }));
}

function safeErrorText(raw: string, lang: Lang, fallbackEn: string): string {
  if (!raw) return '';
  if (lang === 'en' && containsCjk(raw)) return fallbackEn;
  return raw;
}

export default function StrategyLabWorkspace({ onInspectSymbol }: StrategyLabWorkspaceProps) {
  const session = useServerSession();
  const { zone } = useTimezone();
  const { lang, msg } = useI18n();
  const demo = session.mode === 'demo';
  const paired = session.mode === 'server' && session.status === 'paired';

  const [sectionView, setSectionView] = useState<SectionView>('all');
  const [riskFilter, setRiskFilter] = useState<RiskFilter>('all');
  const [studioSource, setStudioSource] = useState(initialSource);
  const [cloneLabel, setCloneLabel] = useState('');

  // Section A: Catalog, preferences & expanded report (synchronously hydrated from session cache)
  const [catalog, setCatalog] = useState<StrategyCatalogResponse | null>(() =>
    paired ? (getCachedStrategyCatalog() ?? null) : null,
  );
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [reports, setReports] = useState<Record<string, StrategyReportResponse>>(() =>
    paired ? getCachedStrategyReports() : {},
  );
  const [reportLoadingId, setReportLoadingId] = useState<string | null>(null);
  const [reportError, setReportError] = useState('');
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [prefsNoticeState, setPrefsNoticeState] = useState<{ zh: string; en: string } | null>(null);
  const [prefsError, setPrefsError] = useState('');

  // Section B: Daily swing scan (session-cached; only scans when empty, manually rescanned, or strategy toggled)
  const [scan, setScan] = useState<StrategyScanResponse | null>(() =>
    paired ? (getCachedStrategyScan()?.data ?? null) : null,
  );
  const [scanCachedAt, setScanCachedAt] = useState<number | null>(() =>
    paired ? (getCachedStrategyScan()?.cachedAt ?? null) : null,
  );
  const [scanLoading, setScanLoading] = useState(false);
  const [scanError, setScanError] = useState('');

  // Section C: Playbooks search (collapsed by default; lazy-loaded on expand)
  const [playbooksExpanded, setPlaybooksExpanded] = useState(false);
  const [playbooksLoaded, setPlaybooksLoaded] = useState(false);
  const [playbookQuery, setPlaybookQuery] = useState('');
  const [playbookYoutuber, setPlaybookYoutuber] = useState('');
  const [playbookCategory, setPlaybookCategory] = useState('');
  const [playbooks, setPlaybooks] = useState<PlaybookEntry[]>([]);
  const [playbooksAvailable, setPlaybooksAvailable] = useState<boolean | null>(null);
  const [playbooksLoading, setPlaybooksLoading] = useState(false);
  const [playbooksError, setPlaybooksError] = useState('');

  const scanGen = useRef(0);
  const playbookGen = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    return subscribeSessionCacheClear(() => {
      scanGen.current += 1;
      playbookGen.current += 1;
      setCatalog(null);
      setScan(null);
      setScanCachedAt(null);
      setScanLoading(false);
      setScanError('');
      setPlaybooks([]);
      setPlaybooksAvailable(null);
      setPlaybooksLoaded(false);
      setReports({});
      setExpandedId(null);
      setCatalogError('');
      setPlaybooksError('');
      setReportError('');
      setPrefsNoticeState(null);
      setPrefsError('');
    });
  }, []);

  const loadCatalog = useCallback(async (signal?: AbortSignal) => {
    const startEpoch = getSessionCacheEpoch();
    setCatalogLoading(true);
    setCatalogError('');
    try {
      const data = await fetchStrategiesCatalog(signal);
      setCachedStrategyCatalog(data, startEpoch);
      if (mountedRef.current && !signal?.aborted && getSessionCacheEpoch() === startEpoch) {
        setCatalog(data);
      }
    } catch (error) {
      if (signal?.aborted) return;
      if (mountedRef.current && getSessionCacheEpoch() === startEpoch) {
        setCatalogError(
          error instanceof Error
            ? error.message
            : tMsg('無法載入策略目錄', 'Unable to load strategy catalog'),
        );
      }
    } finally {
      if (mountedRef.current && !signal?.aborted && getSessionCacheEpoch() === startEpoch) {
        setCatalogLoading(false);
      }
    }
  }, []);

  const loadScan = useCallback(async (force = false) => {
    const current = ++scanGen.current;
    const startEpoch = getSessionCacheEpoch();
    if (!force) {
      const cached = getCachedStrategyScan();
      if (cached) {
        setScan(cached.data);
        setScanCachedAt(cached.cachedAt);
        setScanError('');
        setScanLoading(false);
        return;
      }
    }
    setScanLoading(true);
    setScanError('');
    try {
      const entry = await runStrategyScanCached(() => fetchStrategyScan(), { force });
      if (
        mountedRef.current &&
        current === scanGen.current &&
        getSessionCacheEpoch() === startEpoch
      ) {
        setScan(entry.data);
        setScanCachedAt(entry.cachedAt);
      }
    } catch (error) {
      if (
        mountedRef.current &&
        current === scanGen.current &&
        getSessionCacheEpoch() === startEpoch
      ) {
        setScanError(
          error instanceof Error
            ? error.message
            : tMsg('無法載入波段掃描', 'Unable to load daily swing scan'),
        );
      }
    } finally {
      if (
        mountedRef.current &&
        current === scanGen.current &&
        getSessionCacheEpoch() === startEpoch
      ) {
        setScanLoading(false);
      }
    }
  }, []);

  const loadPlaybooks = useCallback(
    async (
      params: { query?: string; youtuber?: string; category?: string },
      signal?: AbortSignal,
    ) => {
      const current = ++playbookGen.current;
      setPlaybooksLoading(true);
      setPlaybooksError('');
      try {
        const data = await searchPlaybooks({ ...params, limit: 20 }, signal);
        if (current === playbookGen.current && !signal?.aborted) {
          setPlaybooks(data.results);
          setPlaybooksAvailable(data.playbooks_available);
          setPlaybooksLoaded(true);
        }
      } catch (error) {
        if (current === playbookGen.current && !signal?.aborted) {
          setPlaybooksError(
            error instanceof Error
              ? error.message
              : tMsg('無法檢索交易員知識庫', 'Unable to search trader playbooks'),
          );
        }
      } finally {
        if (current === playbookGen.current && !signal?.aborted) {
          setPlaybooksLoading(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (!paired) {
      setCatalog(null);
      setScan(null);
      setScanCachedAt(null);
      setPlaybooks([]);
      setPlaybooksAvailable(null);
      setPlaybooksLoaded(false);
      setReports({});
      setExpandedId(null);
      setCatalogError('');
      setScanError('');
      setPlaybooksError('');
      setReportError('');
      setPrefsNoticeState(null);
      setPrefsError('');
      return;
    }
    const controller = new AbortController();
    const cachedCatalog = getCachedStrategyCatalog();
    if (cachedCatalog) {
      setCatalog(cachedCatalog);
    } else {
      void loadCatalog(controller.signal);
    }
    const cachedReports = getCachedStrategyReports();
    if (Object.keys(cachedReports).length > 0) {
      setReports(cachedReports);
    }
    const cachedScan = getCachedStrategyScan();
    if (cachedScan) {
      setScan(cachedScan.data);
      setScanCachedAt(cachedScan.cachedAt);
    } else {
      void loadScan(false);
    }
    return () => controller.abort();
  }, [paired, loadCatalog, loadScan]);

  useEffect(() => {
    if (!paired || !playbooksExpanded || playbooksLoaded) return;
    const controller = new AbortController();
    void loadPlaybooks(
      {
        query: playbookQuery,
        youtuber: playbookYoutuber,
        category: playbookCategory,
      },
      controller.signal,
    );
    return () => controller.abort();
  }, [
    paired,
    playbooksExpanded,
    playbooksLoaded,
    loadPlaybooks,
    playbookQuery,
    playbookYoutuber,
    playbookCategory,
  ]);

  const strategies = useMemo(() => {
    const source = paired ? (catalog?.strategies ?? []) : demo ? getDemoStrategies(lang) : [];
    if (riskFilter === 'all') return source;
    return source.filter((item) => item.risk_tier === riskFilter);
  }, [paired, demo, catalog, riskFilter, lang]);

  const handleExpandStrategy = useCallback(
    async (strategyId: string) => {
      setReportError('');
      if (expandedId === strategyId) {
        setExpandedId(null);
        return;
      }
      setExpandedId(strategyId);
      if (!paired || reports[strategyId]) return;
      setReportLoadingId(strategyId);
      const startEpoch = getSessionCacheEpoch();
      try {
        const detail = await fetchStrategyReport(strategyId);
        setCachedStrategyReport(strategyId, detail, startEpoch);
        if (mountedRef.current && getSessionCacheEpoch() === startEpoch) {
          setReports((prev) => ({ ...prev, [strategyId]: detail }));
        }
      } catch (error) {
        setReportError(
          error instanceof Error
            ? error.message
            : tMsg('無法載入策略詳細報告', 'Unable to load detailed strategy report'),
        );
      } finally {
        setReportLoadingId((current) => (current === strategyId ? null : current));
      }
    },
    [expandedId, paired, reports],
  );

  const handleToggleStrategy = useCallback(
    async (strategyId: string) => {
      setPrefsError('');
      setPrefsNoticeState(null);
      if (demo || !paired || !catalog) {
        setPrefsNoticeState({
          zh: '示範／離線模式無法儲存副駕駛偏好；請切換至「伺服器行情」並配對登入。',
          en: 'Cannot save copilot preferences in demo/offline mode; switch to Server Feed and pair first.',
        });
        return;
      }
      const currentPrefs: StrategyPreferencesView = catalog.preferences;
      const enabledSet = new Set(currentPrefs.enabled_strategy_ids);
      if (enabledSet.has(strategyId)) {
        enabledSet.delete(strategyId);
      } else {
        enabledSet.add(strategyId);
      }
      const nextIds = Array.from(enabledSet);
      setSavingPrefs(true);
      const startEpoch = getSessionCacheEpoch();
      try {
        const saved = await saveStrategyPreferences(
          {
            enabled_strategy_ids: nextIds,
            chart_preset: currentPrefs.chart_preset || 'jlaw_vcp',
            playbook_lens: currentPrefs.playbook_lens || 'standard',
            risk_per_trade_pct: currentPrefs.risk_per_trade_pct ?? '1.0',
          },
          readStrategyCsrfToken(),
        );
        const nextCatalog: StrategyCatalogResponse = {
          ...catalog,
          preferences: saved,
          strategies: catalog.strategies.map((item) => ({
            ...item,
            enabled_for_scan: saved.enabled_strategy_ids.includes(item.strategy_id),
          })),
        };
        setCachedStrategyCatalog(nextCatalog, startEpoch);
        setCatalog(nextCatalog);
        setPrefsNoticeState({
          zh: `已儲存副駕駛掃描偏好（已啟用 ${saved.enabled_strategy_ids.length} 項策略 · 僅供每日掃描，不會自動下單）。`,
          en: `Saved copilot scan preferences (${saved.enabled_strategy_ids.length} enabled · daily scan only, no auto-orders).`,
        });
        void loadScan(true);
      } catch (error) {
        setPrefsError(
          error instanceof Error
            ? error.message
            : tMsg('儲存策略偏好失敗', 'Failed to save strategy preferences'),
        );
      } finally {
        setSavingPrefs(false);
      }
    },
    [demo, paired, catalog, loadScan],
  );

  const handlePlaybookSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!paired) return;
    void loadPlaybooks({
      query: playbookQuery,
      youtuber: playbookYoutuber,
      category: playbookCategory,
    });
  };

  const handleTopicJump = (category: string) => {
    setPlaybookCategory(category);
    setSectionView('all');
    setPlaybooksExpanded(true);
    if (paired && playbooksLoaded) {
      void loadPlaybooks({
        query: playbookQuery,
        youtuber: playbookYoutuber,
        category,
      });
    }
  };

  const showScoreboard = sectionView === 'all' || sectionView === 'scoreboard';
  const showScan = sectionView === 'all' || sectionView === 'scan';
  const showPlaybooks = sectionView === 'all' || sectionView === 'playbooks';

  const prefsNotice = prefsNoticeState ? msg(prefsNoticeState.zh, prefsNoticeState.en) : '';
  const labTitle = msg('策略實驗室', 'Strategy Lab');

  return (
    <section className="desk-section strategy-lab" aria-label={labTitle}>
      <div className="heading">
        <div>
          <h1>{labTitle}</h1>
          <p>
            {msg(
              '統一美股歷史回測記分板、每日波段副駕駛掃描與交易員知識庫檢索；所有設定僅供研究輔助。',
              'Unified US equity backtest scoreboard, daily swing copilot scan, and trader playbook archive; all settings are research-only.',
            )}
          </p>
        </div>
        <span className="pill amber" data-testid="strategy-mode-badge">
          {msg('半自動副駕駛模式 · 不會自動下單', 'Semi-Auto Copilot · No Auto-Orders')}
        </span>
      </div>

      {demo && (
        <div className="notice" role="status" data-testid="strategy-demo-notice">
          <div>
            <strong>{msg('示範資料模式（唯讀架構預覽）', 'Demo Mode (Read-Only Preview)')}</strong>
            <p>
              {msg(
                '目前未連接本機策略與回測服務，介面不顯示模擬績效數字。切換右上角至「伺服器行情」並完成配對登入後，即可檢視完整回測成績單、每日波段掃描與知識庫。',
                'Local strategy and backtest services are not connected; synthetic performance figures are withheld. Switch to Server Feed and pair to inspect full backtests, daily scans, and playbooks.',
              )}
            </p>
          </div>
        </div>
      )}

      {!demo && !paired && (
        <div className="state-banner" role="alert" data-testid="strategy-unpaired-notice">
          {msg(
            '請先於上方完成配對登入，即可載入策略回測記分板、今日波段掃描與交易員知識庫。',
            'Please pair and sign in above to load the backtest scoreboard, daily swing scan, and trader playbooks.',
          )}
        </div>
      )}

      <StrategyStudio key={String(paired)} paired={paired} source={studioSource} cloneLabel={cloneLabel}
        onChange={(source) => { setStudioSource(source); setCloneLabel(''); }} onInspectSymbol={onInspectSymbol} />

      <div
        className="filters strategy-section-tabs"
        role="tablist"
        aria-label={msg('實驗室檢視區段', 'Lab view sections')}
      >
        {(
          [
            ['all', msg('全部面板', 'All Panels')],
            ['scoreboard', msg('A. 回測評分板', 'A. Backtest Scoreboard')],
            ['scan', msg('B. 今日波段掃描', 'B. Daily Swing Scan')],
            ['playbooks', msg('C. 交易員知識庫', 'C. Trader Playbooks')],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={sectionView === key}
            className={`tab ${sectionView === key ? 'active' : ''}`}
            data-testid={`strategy-section-tab-${key}`}
            onClick={() => {
              setSectionView(key);
              if (key === 'playbooks') {
                setPlaybooksExpanded(true);
              }
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Section A: Scoreboard */}
      {showScoreboard && (
        <article className="card strategy-panel" data-testid="strategy-scoreboard-section">
          <div className="section-title">
            <div>
              <h2>{msg('A. 策略與統一回測評分板', 'A. Strategies & Unified Backtest Scoreboard')}</h2>
              <small>
                {msg(
                  '所有策略以相同美股歷史考卷與摩擦成本評分；點選任一策略展開年度拆解與限制說明。',
                  'All strategies are scored on identical US historical splits and friction assumptions; click a strategy to inspect yearly breakdowns and limitations.',
                )}
              </small>
            </div>
            <div
              className="filters strategy-risk-filters"
              aria-label={msg('策略風格篩選', 'Strategy style filter')}
            >
              {(
                [
                  ['all', msg('全部', 'All')],
                  ['growth_swing', msg('進取波段', 'Growth Swing')],
                  ['defensive', msg('穩健防禦', 'Defensive')],
                ] as const
              ).map(([tier, label]) => (
                <button
                  key={tier}
                  type="button"
                  className={`filter ${riskFilter === tier ? 'active' : ''}`}
                  aria-pressed={riskFilter === tier}
                  data-testid={`strategy-filter-${tier}`}
                  onClick={() => setRiskFilter(tier)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {prefsNotice && (
            <p className="strategy-status-ok" role="status" data-testid="strategy-preferences-status">
              {prefsNotice}
            </p>
          )}
          {prefsError && (
            <p className="state-banner" role="alert" data-testid="strategy-preferences-error">
              {safeErrorText(prefsError, lang, 'Failed to save strategy preferences')}
            </p>
          )}
          {catalogError && (
            <p className="state-banner" role="alert" data-testid="strategy-catalog-error">
              {safeErrorText(catalogError, lang, 'Unable to load strategy catalog')}
            </p>
          )}
          {catalogLoading && (
            <p className="tiny" role="status">
              {msg('載入策略回測記分板…', 'Loading strategy backtest scoreboard…')}
            </p>
          )}

          {paired && catalog && !catalog.scoreboard_available && (
            <p className="tiny muted-copy" data-testid="strategy-scoreboard-missing">
              {msg(
                '本機尚未找到回測記分板封存檔，目前僅顯示策略目錄與掃描偏好。',
                'Local backtest scoreboard archive not found; showing strategy catalog and scan preferences only.',
              )}
            </p>
          )}

          <div className="desk-table">
            <table>
              <thead>
                <tr>
                  <th>{msg('策略名稱與流派', 'Strategy & Style')}</th>
                  <th>{msg('連續淨報酬', 'Net Return')}</th>
                  <th>{msg('最大回撤', 'Max DD')}</th>
                  <th>Sharpe</th>
                  <th>Calmar</th>
                  <th>PF</th>
                  <th>{msg('勝率', 'Win Rate')}</th>
                  <th>{msg('對標 SPY', 'vs SPY')}</th>
                  <th>{msg('G7 狀態', 'G7 Status')}</th>
                  <th>{msg('副駕駛掃描', 'Copilot Scan')}</th>
                </tr>
              </thead>
              <tbody>
                {strategies.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="muted-copy">
                      {paired
                        ? msg('此分類暫無符合策略。', 'No matching strategies in this tier.')
                        : msg('登入後顯示策略回測記分板。', 'Sign in to view the strategy backtest scoreboard.')}
                    </td>
                  </tr>
                ) : (
                  strategies.map((item) => {
                    const cachedReport = reports[item.strategy_id];
                    const continuous =
                      cachedReport?.metrics?.continuous ?? item.metrics?.continuous ?? null;
                    const isExpanded = expandedId === item.strategy_id;
                    const explanation = BEGINNER_EXPLANATIONS[item.strategy_id];
                    const localized = localizeStrategyDetails(item.strategy_id, item, lang);

                    return (
                      <Fragment key={item.strategy_id}>
                        <tr
                          className={isExpanded ? 'strategy-row-expanded' : ''}
                          data-testid={`strategy-row-${item.strategy_id}`}
                        >
                          <td>
                            <button
                              type="button"
                              className="strategy-name-btn"
                              aria-expanded={isExpanded}
                              data-testid={`strategy-expand-${item.strategy_id}`}
                              onClick={() => void handleExpandStrategy(item.strategy_id)}
                            >
                              <strong>{localized.name}</strong>
                              <span className="tiny">
                                {localized.style} ·{' '}
                                {item.risk_tier === 'defensive'
                                  ? msg('穩健防禦', 'Defensive')
                                  : msg('進取波段', 'Growth Swing')}
                              </span>
                            </button>
                            {canCloneStrategy(item.strategy_id) && <button type="button" className="studio-button"
                              data-testid={'studio-clone-' + item.strategy_id}
                              onClick={() => {
                                setStudioSource(cloneStrategy(item.strategy_id));
                                setCloneLabel(localized.name);
                                document.getElementById('studio-title')?.focus();
                              }}>
                              {msg('以此為藍本自訂', 'Clone Built-in Strategy')}
                            </button>}
                          </td>
                          <td className={signedTone(continuous?.net_return)}>
                            {formatPercent(continuous?.net_return, true)}
                          </td>
                          <td>{formatPercent(continuous?.max_drawdown)}</td>
                          <td>{formatRatio(continuous?.sharpe)}</td>
                          <td>{formatRatio(continuous?.calmar)}</td>
                          <td>{formatRatio(continuous?.profit_factor)}</td>
                          <td>{formatPercent(continuous?.win_rate)}</td>
                          <td className={signedTone(continuous?.excess_vs_spy)}>
                            {formatPercent(continuous?.excess_vs_spy, true)}
                          </td>
                          <td>
                            <span
                              className={`pill ${item.g7_status === 'G7_passed' ? 'up' : 'amber'}`}
                              data-testid={`strategy-g7-${item.strategy_id}`}
                            >
                              {g7BadgeText(item.g7_status, msg)}
                            </span>
                          </td>
                          <td>
                            <button
                              type="button"
                              role="switch"
                              aria-checked={item.enabled_for_scan}
                              disabled={savingPrefs}
                              className={`btn btn-sm ${
                                item.enabled_for_scan ? 'btn-primary' : 'btn-secondary'
                              }`}
                              data-testid={`strategy-toggle-${item.strategy_id}`}
                              onClick={() => void handleToggleStrategy(item.strategy_id)}
                            >
                              {item.enabled_for_scan
                                ? msg('已啟用掃描', 'Scan Enabled')
                                : msg('未啟用', 'Disabled')}
                            </button>
                          </td>
                        </tr>

                        {isExpanded && (
                          <tr className="strategy-detail-row">
                            <td colSpan={10}>
                              <div
                                className="strategy-detail-panel"
                                data-testid={`strategy-detail-${item.strategy_id}`}
                              >
                                <div className="strategy-detail-head">
                                  <div>
                                    <h3>
                                      {localized.name}
                                      {msg('（', ' (')}
                                      <code>{item.version}</code>
                                      {msg('）', ')')}
                                    </h3>
                                    <p className="muted-copy">{localized.description}</p>
                                  </div>
                                  <span
                                    className="pill amber"
                                    data-testid="strategy-detail-non-exec"
                                  >
                                    {msg('半自動副駕駛模式 · 不會自動下單', 'Semi-Auto Copilot · No Auto-Orders')}
                                  </span>
                                </div>

                                <div className="strategy-detail-meta">
                                  <div>
                                    <span className="tiny">{msg('適用盤勢', 'Target Regime')}</span>
                                    <p>{localized.regime}</p>
                                  </div>
                                  <div>
                                    <span className="tiny">{msg('建議圖表指標組', 'Recommended Indicator Preset')}</span>
                                    <p>
                                      {PRESET_LABELS[item.required_indicator_preset]
                                        ? msg(
                                            PRESET_LABELS[item.required_indicator_preset][0],
                                            PRESET_LABELS[item.required_indicator_preset][1],
                                          )
                                        : item.required_indicator_preset}
                                    </p>
                                  </div>
                                  <div>
                                    <span className="tiny">{msg('建議名師視角', 'Recommended Playbook Lens')}</span>
                                    <p>
                                      {LENS_LABELS[item.recommended_playbook_lens]
                                        ? msg(
                                            LENS_LABELS[item.recommended_playbook_lens][0],
                                            LENS_LABELS[item.recommended_playbook_lens][1],
                                          )
                                        : item.recommended_playbook_lens}
                                    </p>
                                  </div>
                                  <div>
                                    <span className="tiny">{msg('執行權限', 'Execution Authority')}</span>
                                    <p>
                                      {item.execution_authority === 'none'
                                        ? msg('無自動下單權限（僅研究掃描）', 'Read-only · No execution authority (scan only)')
                                        : localizeExecutionAuthority(item.execution_authority, lang)}
                                    </p>
                                  </div>
                                </div>

                                {explanation && (
                                  <div
                                    className="strategy-beginner-box"
                                    data-testid="strategy-beginner-explanation"
                                  >
                                    <div>
                                      <h4>{msg('白話解釋：怎麼賺錢', 'Plain Guide: How It Makes Money')}</h4>
                                      <p>{msg(explanation.howItEarns[0], explanation.howItEarns[1])}</p>
                                    </div>
                                    <div>
                                      <h4>{msg('什麼時候會虧錢', 'When It Loses')}</h4>
                                      <p>{msg(explanation.whenItLoses[0], explanation.whenItLoses[1])}</p>
                                    </div>
                                  </div>
                                )}

                                {reportLoadingId === item.strategy_id && (
                                  <p className="tiny" role="status">
                                    {msg('載入詳細回測拆解…', 'Loading detailed backtest breakdown…')}
                                  </p>
                                )}
                                {reportError && (
                                  <p className="state-banner" role="alert">
                                    {safeErrorText(reportError, lang, 'Unable to load detailed strategy report')}
                                  </p>
                                )}

                                {demo && (
                                  <p className="tiny muted-copy">
                                    {msg(
                                      '示範模式不含歷史年度回測拆解；配對登入後將載入 2022–2025 牛熊震盪年度成績單。',
                                      'Demo mode excludes yearly backtest splits; pair and sign in to load 2022–2025 bull/bear/chop breakdowns.',
                                    )}
                                  </p>
                                )}

                                {cachedReport && (
                                  <>
                                    {yearlyRows(cachedReport).length > 0 && (
                                      <div
                                        className="strategy-yearly-block"
                                        data-testid="strategy-yearly-breakdown"
                                      >
                                        <h4>
                                          {msg(
                                            '年度與盤勢拆解（2022 熊 / 2023 牛 / 2024 牛 / 2025 震盪）',
                                            'Yearly & Regime Breakdown (2022 Bear / 2023 Bull / 2024 Bull / 2025 Chop)',
                                          )}
                                        </h4>
                                        <div className="desk-table">
                                          <table>
                                            <thead>
                                              <tr>
                                                <th>{msg('年度／盤勢', 'Year / Regime')}</th>
                                                <th>{msg('淨報酬', 'Net Return')}</th>
                                                <th>{msg('最大回撤', 'Max DD')}</th>
                                                <th>Sharpe</th>
                                                <th>Calmar</th>
                                                <th>PF</th>
                                                <th>{msg('勝率', 'Win Rate')}</th>
                                                <th>{msg('交易筆數', 'Trades')}</th>
                                                <th>{msg('對標 SPY', 'vs SPY')}</th>
                                              </tr>
                                            </thead>
                                            <tbody>
                                              {yearlyRows(cachedReport).map(({ year, metrics }) => {
                                                const reg = REGIME_LABELS[metrics.regime ?? ''];
                                                return (
                                                  <tr key={year}>
                                                    <td>
                                                      <strong>{year}</strong>{' '}
                                                      <span className="pill gray">
                                                        {reg ? msg(reg[0], reg[1]) : (metrics.regime ?? '—')}
                                                      </span>
                                                    </td>
                                                    <td className={signedTone(metrics.net_return)}>
                                                      {formatPercent(metrics.net_return, true)}
                                                    </td>
                                                    <td>{formatPercent(metrics.max_drawdown)}</td>
                                                    <td>{formatRatio(metrics.sharpe)}</td>
                                                    <td>{formatRatio(metrics.calmar)}</td>
                                                    <td>{formatRatio(metrics.profit_factor)}</td>
                                                    <td>{formatPercent(metrics.win_rate)}</td>
                                                    <td>{metrics.trade_count}</td>
                                                    <td className={signedTone(metrics.excess_vs_spy)}>
                                                      {formatPercent(metrics.excess_vs_spy, true)}
                                                    </td>
                                                  </tr>
                                                );
                                              })}
                                            </tbody>
                                          </table>
                                        </div>
                                      </div>
                                    )}

                                    {cachedReport.g7_checks && (
                                      <div className="strategy-g7-checks">
                                        <h4>{msg('G7 門檻逐項檢核', 'G7 Gate Checks')}</h4>
                                        <ul>
                                          {Object.entries(cachedReport.g7_checks).map(
                                            ([checkKey, passed]) => {
                                              const lbl = G7_CHECK_LABELS[checkKey];
                                              return (
                                                <li key={checkKey}>
                                                  <span
                                                    className={`pill ${passed ? 'up' : 'down'}`}
                                                  >
                                                    {passed ? msg('通過', 'Passed') : msg('未達標', 'Unmet')}
                                                  </span>{' '}
                                                  <span>
                                                    {lbl ? msg(lbl[0], lbl[1]) : checkKey.replaceAll('_', ' ')}
                                                  </span>
                                                </li>
                                              );
                                            },
                                          )}
                                        </ul>
                                      </div>
                                    )}

                                    {cachedReport.limitations.length > 0 && (
                                      <div
                                        className="strategy-limitations"
                                        data-testid="strategy-limitations"
                                      >
                                        <h4>{msg('已知限制與研究警語', 'Known Limitations & Caveats')}</h4>
                                        <ul>
                                          {cachedReport.limitations.map((text) => (
                                            <li key={text}>{localizeStrategyLimitation(text, lang)}</li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}

                                    {cachedReport.playbook_topics.length > 0 && (
                                      <div className="strategy-topic-links">
                                        <span className="tiny">{msg('關聯知識主題：', 'Related Playbook Topics: ')}</span>
                                        {cachedReport.playbook_topics.map((topic) => (
                                          <button
                                            key={topic.category}
                                            type="button"
                                            className="text-button"
                                            onClick={() => handleTopicJump(topic.category)}
                                          >
                                            {msg('檢視', 'Browse')} {categoryLabel(topic.category, lang)}
                                          </button>
                                        ))}
                                      </div>
                                    )}
                                  </>
                                )}
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </article>
      )}

      {/* Section B: Daily Swing Scan */}
      {showScan && (
        <article className="card strategy-panel" data-testid="strategy-scan-section">
          <div className="section-title">
            <div>
              <h2>{msg('B. 今日波段副駕駛掃描（Daily Scan）', 'B. Daily Swing Copilot Scan')}</h2>
              <small>
                {scan
                  ? (() => {
                      const cachedTime = scanCachedAt
                        ? new Intl.DateTimeFormat(lang === 'en' ? 'en-US' : 'zh-HK', {
                            timeZone: zone,
                            hour: '2-digit',
                            minute: '2-digit',
                            second: '2-digit',
                            hour12: false,
                          }).format(new Date(scanCachedAt))
                        : null;
                      const tzLabel = zone === 'Asia/Hong_Kong' ? 'HKT' : 'ET';
                      return msg(
                        `資料日期：${scan.as_of ?? '—'} · 試算淨值 USD ${Number(
                          scan.account_equity,
                        ).toLocaleString('en-US')} · 單筆風險 ${scan.risk_per_trade_pct}%${
                          cachedTime ? ` · 已快取 ${cachedTime} ${tzLabel}` : ''
                        }`,
                        `As of: ${scan.as_of ?? '—'} · Sizing equity USD ${Number(
                          scan.account_equity,
                        ).toLocaleString('en-US')} · Risk/trade ${scan.risk_per_trade_pct}%${
                          cachedTime ? ` · Cached ${cachedTime} ${tzLabel}` : ''
                        }`,
                      );
                    })()
                  : msg(
                      '依已啟用策略對本機美股日線觀察清單執行掃描與 1% 風險部位試算。',
                      'Scans the local US daily watchlist using enabled strategies with 1% risk share sizing.',
                    )}
              </small>
            </div>
            {paired && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={scanLoading}
                data-testid="strategy-scan-refresh"
                onClick={() => void loadScan(true)}
              >
                <RefreshIcon />
                <span>{scanLoading ? msg('掃描中…', 'Scanning…') : msg('重新掃描', 'Rescan')}</span>
              </button>
            )}
          </div>

          {scanError && (
            <p className="state-banner" role="alert" data-testid="strategy-scan-error">
              {safeErrorText(scanError, lang, 'Unable to load daily swing scan')}
            </p>
          )}
          {scanLoading && (
            <p className="tiny" role="status">
              {msg('正在掃描日線候選標的…', 'Scanning daily watchlist symbols…')}
            </p>
          )}

          {demo ? (
            <div className="empty" data-testid="strategy-scan-demo">
              <strong>{msg('示範模式未接入本機日線行情帶', 'Local daily tape disconnected in demo mode')}</strong>
              <p>
                {msg(
                  '配對登入後將自動掃描觀察名單，提供 Stage 2 評分、VCP 狀態與 1% 風險股數試算。',
                  'Pair and sign in to scan your watchlist for Stage 2 scores, VCP tightness, and 1% risk share sizing.',
                )}
              </p>
            </div>
          ) : !paired ? (
            <p className="muted-copy">
              {msg('配對登入後顯示今日波段掃描清單。', 'Pair and sign in to view today’s swing scan.')}
            </p>
          ) : scan && scan.cards.length === 0 ? (
            <div className="empty">
              <strong>{msg('目前沒有可掃描的日線標的', 'No scannable daily symbols available')}</strong>
              <p>{msg('請確認本機日線行情帶已完成同步。', 'Verify that the local daily market tape is synced.')}</p>
            </div>
          ) : (
            <div className="desk-table">
              <table>
                <thead>
                  <tr>
                    <th>{msg('代號／收盤', 'Symbol / Close')}</th>
                    <th>{msg('第二階段', 'Stage 2')}</th>
                    <th>{msg('VCP 狀態', 'VCP Status')}</th>
                    <th>{msg('相對強弱 (RS)', 'RS vs SPY')}</th>
                    <th>{msg('符合策略', 'Matched Strategies')}</th>
                    <th>{msg('建議止損價', 'Suggested Stop')}</th>
                    <th>{msg('1% 風險估算股數', '1% Risk Shares')}</th>
                    <th>{msg('紅旗警示', 'Red Flags')}</th>
                    <th>{msg('操作', 'Action')}</th>
                  </tr>
                </thead>
                <tbody>
                  {(scan?.cards ?? []).map((card: StrategyScanCard) => (
                    <tr key={card.symbol} data-testid={`scan-row-${card.symbol}`}>
                      <td>
                        <strong>{card.symbol}</strong>
                        <div className="tiny">
                          {formatPrice(card.close)} · {card.as_of}
                        </div>
                      </td>
                      <td>
                        <span
                          className={`pill ${card.stage2_passed ? 'up' : 'gray'}`}
                          data-testid={`scan-stage2-${card.symbol}`}
                        >
                          Stage 2 ({card.stage2_score})
                        </span>
                      </td>
                      <td>
                        <span
                          className={`pill ${card.vcp_tight ? 'up' : 'gray'}`}
                          data-testid={`scan-vcp-${card.symbol}`}
                        >
                          {card.vcp_tight
                            ? msg('VCP 收縮達標', 'VCP Tight')
                            : msg('整理觀察', 'Consolidating')}
                        </span>
                        {card.vcp_legs.length > 0 && (
                          <div className="tiny">
                            {msg(`${card.vcp_legs.length} 段收縮`, `${card.vcp_legs.length} contraction legs`)}
                          </div>
                        )}
                      </td>
                      <td className={signedTone(card.rs_vs_spy)}>
                        {formatPercent(card.rs_vs_spy, true)}
                      </td>
                      <td>
                        {card.matched_strategies.length > 0 ? (
                          <div className="strategy-chip-list">
                            {card.matched_strategies.map((id) => {
                              const pair = STRATEGY_SHORT_NAMES[id];
                              return (
                                <span key={id} className="pill up">
                                  {pair ? msg(pair[0], pair[1]) : localizeStrategyName(id, id, lang)}
                                </span>
                              );
                            })}
                          </div>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>{formatPrice(card.suggested_stop)}</td>
                      <td>
                        {card.suggested_shares_1pct !== null
                          ? msg(`${card.suggested_shares_1pct} 股`, `${card.suggested_shares_1pct} sh`)
                          : '—'}
                      </td>
                      <td>
                        {card.red_flags.length > 0 ? (
                          <div className="strategy-chip-list">
                            {card.red_flags.map((flag) => {
                              const pair = RED_FLAG_LABELS[flag];
                              return (
                                <span key={flag} className="pill down">
                                  {pair ? msg(pair[0], pair[1]) : flag.replaceAll('_', ' ')}
                                </span>
                              );
                            })}
                          </div>
                        ) : (
                          <span className="tiny">{msg('無', 'None')}</span>
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          data-testid={`scan-inspect-${card.symbol}`}
                          onClick={() => onInspectSymbol(card.symbol)}
                        >
                          {msg('檢視個股', 'Inspect')}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {scan && scan.missing_symbols.length > 0 && (
            <p className="tiny muted-copy">
              {msg('缺少完整日線資料而略過的標的：', 'Symbols skipped due to incomplete daily bars: ')}
              {scan.missing_symbols.join(msg('、', ', '))}
            </p>
          )}
        </article>
      )}

      {/* Section C: Trader Playbooks */}
      {showPlaybooks && (
        <article className="card strategy-panel" data-testid="strategy-playbooks-section">
          <div className={`section-title ${playbooksExpanded ? '' : 'section-title-collapsed'}`}>
            <div>
              <h2>{msg('C. 交易員知識庫檢索（JLaw Playbooks）', 'C. Trader Playbook Search (JLaw Playbooks)')}</h2>
              <small>
                {msg(
                  '檢索整理自交易員影片的逐集筆記與結構化規則卡，附帶原始來源連結與驗證狀態。',
                  'Search episode notes and structured rule cards distilled from trader videos with source links and verification status.',
                )}
              </small>
            </div>
            <button
              type="button"
              className="btn btn-sm"
              data-testid="playbook-toggle"
              aria-expanded={playbooksExpanded}
              aria-controls="strategy-playbooks-body"
              onClick={() => setPlaybooksExpanded((prev) => !prev)}
            >
              {playbooksExpanded ? <CompressIcon /> : <ExpandIcon />}
              <span>
                {playbooksExpanded
                  ? msg('收合知識庫', 'Collapse Playbooks')
                  : msg('展開知識庫', 'Expand Playbooks')}
              </span>
            </button>
          </div>

          {playbooksExpanded && (
            <div id="strategy-playbooks-body" className="playbook-body">
              <form className="playbook-search-bar" onSubmit={handlePlaybookSubmit}>
            <div className="playbook-search-field">
              <label htmlFor="playbook-query" className="sr-only">
                {msg('搜尋知識庫關鍵字', 'Search playbook keywords')}
              </label>
              <SearchIcon />
              <input
                id="playbook-query"
                type="search"
                className="input"
                placeholder={msg('輸入關鍵字，如 VCP、止損、Stage 2…', 'Keywords, e.g. VCP, hard stop, Stage 2…')}
                value={playbookQuery}
                data-testid="playbook-search-input"
                disabled={!paired}
                onChange={(event) => setPlaybookQuery(event.target.value)}
              />
            </div>

            <label htmlFor="playbook-youtuber" className="sr-only">
              {msg('篩選創作者', 'Filter by creator')}
            </label>
            <select
              id="playbook-youtuber"
              className="select"
              aria-label={msg('篩選創作者', 'Filter by creator')}
              value={playbookYoutuber}
              data-testid="playbook-youtuber-filter"
              disabled={!paired}
              onChange={(event) => {
                const next = event.target.value;
                setPlaybookYoutuber(next);
                if (paired) {
                  void loadPlaybooks({
                    query: playbookQuery,
                    youtuber: next,
                    category: playbookCategory,
                  });
                }
              }}
            >
              {PLAYBOOK_YOUTUBERS.map((option) => (
                <option key={option.value} value={option.value}>
                  {msg(option.label[0], option.label[1])}
                </option>
              ))}
            </select>

            <label htmlFor="playbook-category" className="sr-only">
              {msg('篩選分類', 'Filter by category')}
            </label>
            <select
              id="playbook-category"
              className="select"
              aria-label={msg('篩選分類', 'Filter by category')}
              value={playbookCategory}
              data-testid="playbook-category-filter"
              disabled={!paired}
              onChange={(event) => {
                const next = event.target.value;
                setPlaybookCategory(next);
                if (paired) {
                  void loadPlaybooks({
                    query: playbookQuery,
                    youtuber: playbookYoutuber,
                    category: next,
                  });
                }
              }}
            >
              {PLAYBOOK_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {msg(option.label[0], option.label[1])}
                </option>
              ))}
            </select>

            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={!paired || playbooksLoading}
              data-testid="playbook-search-submit"
            >
              {playbooksLoading ? msg('搜尋中…', 'Searching…') : msg('搜尋知識庫', 'Search Playbooks')}
            </button>
          </form>

          {playbooksError && (
            <p className="state-banner" role="alert" data-testid="playbook-error">
              {safeErrorText(playbooksError, lang, 'Unable to search trader playbooks')}
            </p>
          )}

          {demo ? (
            <div className="empty" data-testid="playbook-demo">
              <strong>{msg('示範模式未掛載本機交易員知識庫', 'Local trader playbooks disconnected in demo mode')}</strong>
              <p>
                {msg(
                  '配對登入後即可全文檢索 JLaw / Qullamaggie 繁中筆記與規則卡。',
                  'Pair and sign in to search JLaw / Qullamaggie notes and structured rule cards.',
                )}
              </p>
            </div>
          ) : !paired ? (
            <p className="muted-copy">
              {msg('配對登入後即可檢索交易員知識庫。', 'Pair and sign in to search trader playbooks.')}
            </p>
          ) : playbooksAvailable === false ? (
            <div className="empty">
              <strong>{msg('本機尚未建置知識庫索引', 'Playbook index not built locally')}</strong>
              <p>
                {msg(
                  '請先確認本機 Playbook 筆記與規則卡目錄已就緒。',
                  'Ensure local playbook notes and rule cards directory are initialized.',
                )}
              </p>
            </div>
          ) : playbooks.length === 0 && !playbooksLoading ? (
            <div className="empty" data-testid="playbook-empty">
              <strong>{msg('查無相符的筆記或規則卡', 'No matching notes or rule cards')}</strong>
              <p>
                {msg(
                  '請嘗試放寬關鍵字、創作者或分類篩選條件。',
                  'Try broadening your keyword, creator, or category filters.',
                )}
              </p>
            </div>
          ) : (
            <div className="playbook-grid" data-testid="playbook-results">
              {playbooks.map((entry) => {
                const key = entry.card_id ?? entry.doc_id ?? entry.evidence_id;
                const isCard = Boolean(entry.card_id);
                const localizedCard = localizePlaybookCard(
                  key,
                  entry.title,
                  entry.summary,
                  lang,
                );
                return (
                  <div className="playbook-card" key={key} data-testid="playbook-card">
                    <div className="playbook-card-head">
                      <span className={`pill ${isCard ? 'up' : 'gray'}`}>
                        {isCard ? msg('規則卡', 'Rule Card') : msg('逐集筆記', 'Episode Note')}
                      </span>
                      <span className="pill gray">{entry.youtuber}</span>
                      <span className="pill gray">{categoryLabel(entry.category, lang)}</span>
                      <span
                        className={`pill ${
                          entry.verification_status === 'verified' ? 'up' : 'amber'
                        }`}
                        data-testid="playbook-verification-badge"
                      >
                        {verificationBadgeText(entry.verification_status, msg)}
                      </span>
                    </div>
                    <h3>{localizedCard.title}</h3>
                    <p className="muted-copy">{localizedCard.summary}</p>
                    <div className="playbook-card-foot">
                      <code className="tiny">
                        {key} · {entry.content_hash.slice(0, 12)}
                      </code>
                      {entry.source_urls.length > 0 && (
                        <div className="playbook-sources">
                          {entry.source_urls.map((url, idx) => (
                            <a
                              key={url}
                              href={url}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {msg('來源影片', 'Source video')}
                              {entry.source_urls.length > 1 ? ` ${idx + 1}` : ''} ↗
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
            </div>
          )}
        </article>
      )}
    </section>
  );
}

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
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
import { RefreshIcon, SearchIcon } from '../../shared/ui/Icons';

type RiskFilter = 'all' | 'growth_swing' | 'defensive';
type SectionView = 'all' | 'scoreboard' | 'scan' | 'playbooks';

interface StrategyLabWorkspaceProps {
  onInspectSymbol: (symbol: string) => void;
}

const BEGINNER_EXPLANATIONS: Record<string, { howItEarns: string; whenItLoses: string }> = {
  stage2_vcp_breakout: {
    howItEarns: '專注處於多頭排列（Stage 2）的領漲股，等波動與量能收縮（VCP）後放量突破進場，順勢吃主升段。',
    whenItLoses: '震盪市或假突破頻繁時容易被洗盤停損；大盤轉空時機會大幅減少。',
  },
  qullamaggie_flag_breakout: {
    howItEarns: '先找近期已有顯著漲幅的強勢股，等縮量旗形整理貼近均線後突破，並用短期均線移動停利。',
    whenItLoses: '高波動題材股若遇到隔夜跳空缺口，可能直接跌穿停損位造成滑價虧損。',
  },
  donchian_trend_atr: {
    howItEarns: '僅在大盤（SPY）站上 200 日線時追蹤 20 日通道突破，以 2 倍 ATR 作為紀律化停損保護。',
    whenItLoses: '橫盤區間震盪容易出現連續小幅停損，需靠少數大波段趨勢拉高整體期望值。',
  },
  rsi2_trend_pullback: {
    howItEarns: '在股價高於長期均線的前提下，等待短線急跌（RSI(2) 超賣）分批承接，反彈即獲利了結。',
    whenItLoses: '若拉回演變成趨勢反轉或基本面利空暴跌，短線承接可能面臨較大單筆回撤。',
  },
  dual_momentum_rotation: {
    howItEarns: '每月底比較 SPY 與 QQQ 的中長期動能，持有較強勢 ETF；若兩者皆轉弱則全數退回現金防守。',
    whenItLoses: 'V 型急跌急漲行情中，月末切換訊號可能略顯滯後，產生進出場磨損。',
  },
};

const STRATEGY_SHORT_NAMES: Record<string, string> = {
  stage2_vcp_breakout: 'Stage 2 / VCP',
  qullamaggie_flag_breakout: 'Qullamaggie 旗形',
  donchian_trend_atr: 'Donchian / ATR',
  rsi2_trend_pullback: 'RSI(2) 回檔',
  dual_momentum_rotation: '雙動能輪動',
};

const PRESET_LABELS: Record<string, string> = {
  standard: '標準',
  jlaw_vcp: 'JLaw 波段組',
  qullamaggie: 'JLaw 波段組',
  classic_trend: '經典趨勢組',
  mean_reversion: '均值回歸組',
};

const LENS_LABELS: Record<string, string> = {
  standard: '標準綜合',
  jlaw_vcp: 'JLaw VCP',
  qullamaggie: 'Qullamaggie 動能',
  defensive: '穩健防禦',
};

const REGIME_LABELS: Record<string, string> = {
  bear: '熊市',
  bull: '牛市',
  chop: '震盪',
};

const G7_CHECK_LABELS: Record<string, string> = {
  positive_main_and_continuous: '主驗證與連續期間皆為正報酬',
  drawdown_at_most_20pct: '各視窗最大回撤 ≤ 20%',
  drawdown_at_most_15pct: '防禦型最大回撤 ≤ 15%',
  positive_majority_of_folds: '多數滾動折疊視窗為正報酬',
  single_symbol_at_most_half_net_pnl: '單一標的淨利占比 ≤ 50%',
  sharpe_and_calmar_above_random_medians_main: '主驗證 Sharpe / Calmar 優於隨機進場對照組',
  profit_factor_at_least_1_3_main_and_continuous: '主驗證與連續期間 PF ≥ 1.30',
  bear_drawdown_5pp_below_spy: '2022 熊市回撤低於 SPY 至少 5 個百分點',
};

const RED_FLAG_LABELS: Record<string, string> = {
  extended_from_pivot: '遠離樞紐點 (>3%)',
  below_sma200: '跌破 200 日線',
};

const PLAYBOOK_CATEGORIES = [
  { value: '', label: '全部分類' },
  { value: '01-stock-selection', label: '01 選股與領漲結構' },
  { value: '02-chart-patterns-vcp', label: '02 型態與 VCP 收縮' },
  { value: '03-entry-exit-execution', label: '03 進出場與執行紀律' },
  { value: '04-risk-position-sizing', label: '04 風控與部位管理' },
  { value: '05-market-regime-breadth', label: '05 大盤環境與廣度' },
];

const PLAYBOOK_YOUTUBERS = [
  { value: '', label: '全部創作者' },
  { value: 'jlaw', label: 'JLaw' },
  { value: 'qullamaggie', label: 'Qullamaggie' },
  { value: 'minervini', label: 'Minervini' },
];

const DEMO_STRATEGIES: StrategyCatalogItem[] = [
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
    name: '旗形動能突破',
    style: 'Qullamaggie',
    regime: '強勢股上漲後縮量整理的多頭盤',
    risk_tier: 'growth_swing',
    description: '先有一段漲幅，經縮幅、縮量整理後突破旗形。',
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
    name: '唐奇安通道與 ATR 趨勢',
    style: '經典趨勢追蹤',
    regime: '大盤偏多且價格走出明確趨勢',
    risk_tier: 'growth_swing',
    description: 'SPY 在長期均線上時跟進通道突破，以 ATR 追蹤停損。',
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
    name: 'RSI(2) 趨勢回檔',
    style: '短期均值回歸',
    regime: '長期升勢中的短期拉回',
    risk_tier: 'defensive',
    description: '在長期上升趨勢中觀察短期超賣，以反彈或持有日數離場。',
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
    name: '雙動能 ETF 輪動',
    style: '相對與絕對動能',
    regime: '中長期趨勢分化或大盤普遍轉弱',
    risk_tier: 'defensive',
    description: '月末比較 SPY 和 QQQ 的中長期動能，兩者皆弱時持現金。',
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

function g7BadgeText(status: string): string {
  if (status === 'G7_passed') return '已通過 G7';
  return '研究驗證（未達 G7）';
}

function verificationBadgeText(status: string): string {
  if (status === 'verified') return '已驗證來源';
  if (status === 'unverified_transcript') return '字幕待人工覆核';
  if (status === 'partial') return '部分驗證';
  return status || '研究參考';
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

export default function StrategyLabWorkspace({ onInspectSymbol }: StrategyLabWorkspaceProps) {
  const session = useServerSession();
  const demo = session.mode === 'demo';
  const paired = session.mode === 'server' && session.status === 'paired';

  const [sectionView, setSectionView] = useState<SectionView>('all');
  const [riskFilter, setRiskFilter] = useState<RiskFilter>('all');

  // Section A: Catalog, preferences & expanded report
  const [catalog, setCatalog] = useState<StrategyCatalogResponse | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [reports, setReports] = useState<Record<string, StrategyReportResponse>>({});
  const [reportLoadingId, setReportLoadingId] = useState<string | null>(null);
  const [reportError, setReportError] = useState('');
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [prefsNotice, setPrefsNotice] = useState('');
  const [prefsError, setPrefsError] = useState('');

  // Section B: Daily swing scan
  const [scan, setScan] = useState<StrategyScanResponse | null>(null);
  const [scanLoading, setScanLoading] = useState(false);
  const [scanError, setScanError] = useState('');

  // Section C: Playbooks search
  const [playbookQuery, setPlaybookQuery] = useState('');
  const [playbookYoutuber, setPlaybookYoutuber] = useState('');
  const [playbookCategory, setPlaybookCategory] = useState('');
  const [playbooks, setPlaybooks] = useState<PlaybookEntry[]>([]);
  const [playbooksAvailable, setPlaybooksAvailable] = useState<boolean | null>(null);
  const [playbooksLoading, setPlaybooksLoading] = useState(false);
  const [playbooksError, setPlaybooksError] = useState('');

  const scanGen = useRef(0);
  const playbookGen = useRef(0);

  const loadCatalog = useCallback(async (signal?: AbortSignal) => {
    setCatalogLoading(true);
    setCatalogError('');
    try {
      const data = await fetchStrategiesCatalog(signal);
      setCatalog(data);
    } catch (error) {
      if (signal?.aborted) return;
      setCatalogError(error instanceof Error ? error.message : '無法載入策略目錄');
    } finally {
      if (!signal?.aborted) setCatalogLoading(false);
    }
  }, []);

  const loadScan = useCallback(async (signal?: AbortSignal) => {
    const current = ++scanGen.current;
    setScanLoading(true);
    setScanError('');
    try {
      const data = await fetchStrategyScan(undefined, undefined, signal);
      if (current === scanGen.current && !signal?.aborted) {
        setScan(data);
      }
    } catch (error) {
      if (current === scanGen.current && !signal?.aborted) {
        setScanError(error instanceof Error ? error.message : '無法載入波段掃描');
      }
    } finally {
      if (current === scanGen.current && !signal?.aborted) {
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
        }
      } catch (error) {
        if (current === playbookGen.current && !signal?.aborted) {
          setPlaybooksError(error instanceof Error ? error.message : '無法檢索交易員知識庫');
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
      setPlaybooks([]);
      setPlaybooksAvailable(null);
      setReports({});
      setExpandedId(null);
      setCatalogError('');
      setScanError('');
      setPlaybooksError('');
      setReportError('');
      setPrefsNotice('');
      setPrefsError('');
      return;
    }
    const controller = new AbortController();
    void loadCatalog(controller.signal);
    void loadScan(controller.signal);
    void loadPlaybooks({}, controller.signal);
    return () => controller.abort();
  }, [paired, loadCatalog, loadScan, loadPlaybooks]);

  const strategies = useMemo(() => {
    const source = paired ? (catalog?.strategies ?? []) : demo ? DEMO_STRATEGIES : [];
    if (riskFilter === 'all') return source;
    return source.filter((item) => item.risk_tier === riskFilter);
  }, [paired, demo, catalog, riskFilter]);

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
      try {
        const detail = await fetchStrategyReport(strategyId);
        setReports((prev) => ({ ...prev, [strategyId]: detail }));
      } catch (error) {
        setReportError(error instanceof Error ? error.message : '無法載入策略詳細報告');
      } finally {
        setReportLoadingId((current) => (current === strategyId ? null : current));
      }
    },
    [expandedId, paired, reports],
  );

  const handleToggleStrategy = useCallback(
    async (strategyId: string) => {
      setPrefsError('');
      setPrefsNotice('');
      if (demo || !paired || !catalog) {
        setPrefsNotice('示範／離線模式無法儲存副駕駛偏好；請切換至「伺服器行情」並配對登入。');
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
        setCatalog((prev) =>
          prev
            ? {
                ...prev,
                preferences: saved,
                strategies: prev.strategies.map((item) => ({
                  ...item,
                  enabled_for_scan: saved.enabled_strategy_ids.includes(item.strategy_id),
                })),
              }
            : prev,
        );
        setPrefsNotice(
          `已儲存副駕駛掃描偏好（已啟用 ${saved.enabled_strategy_ids.length} 項策略 · 僅供每日掃描，不會自動下單）。`,
        );
        void loadScan();
      } catch (error) {
        setPrefsError(error instanceof Error ? error.message : '儲存策略偏好失敗');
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
    if (paired) {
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

  return (
    <section className="desk-section strategy-lab" aria-label="策略實驗室">
      <div className="heading">
        <div>
          <h1>策略實驗室</h1>
          <p>
            統一美股歷史回測記分板、每日波段副駕駛掃描與交易員知識庫檢索；所有設定僅供研究輔助。
          </p>
        </div>
        <span className="pill amber" data-testid="strategy-mode-badge">
          半自動副駕駛模式 · 不會自動下單
        </span>
      </div>

      {demo && (
        <div className="notice" role="status" data-testid="strategy-demo-notice">
          <div>
            <strong>示範資料模式（唯讀架構預覽）</strong>
            <p>
              目前未連接本機策略與回測服務，介面不顯示模擬績效數字。切換右上角至「伺服器行情」並完成配對登入後，即可檢視完整回測成績單、每日波段掃描與知識庫。
            </p>
          </div>
        </div>
      )}

      {!demo && !paired && (
        <div className="state-banner" role="alert" data-testid="strategy-unpaired-notice">
          請先於上方完成配對登入，即可載入策略回測記分板、今日波段掃描與交易員知識庫。
        </div>
      )}

      <div className="filters strategy-section-tabs" role="tablist" aria-label="實驗室檢視區段">
        {(
          [
            ['all', '全部面板'],
            ['scoreboard', 'A. 回測評分板'],
            ['scan', 'B. 今日波段掃描'],
            ['playbooks', 'C. 交易員知識庫'],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={sectionView === key}
            className={`tab ${sectionView === key ? 'active' : ''}`}
            data-testid={`strategy-section-tab-${key}`}
            onClick={() => setSectionView(key)}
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
              <h2>A. 策略與統一回測評分板</h2>
              <small>
                所有策略以相同美股歷史考卷與摩擦成本評分；點選任一策略展開年度拆解與限制說明。
              </small>
            </div>
            <div className="filters strategy-risk-filters" aria-label="策略風格篩選">
              {(
                [
                  ['all', '全部'],
                  ['growth_swing', '進取波段'],
                  ['defensive', '穩健防禦'],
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
              {prefsError}
            </p>
          )}
          {catalogError && (
            <p className="state-banner" role="alert" data-testid="strategy-catalog-error">
              {catalogError}
            </p>
          )}
          {catalogLoading && (
            <p className="tiny" role="status">
              載入策略回測記分板…
            </p>
          )}

          {paired && catalog && !catalog.scoreboard_available && (
            <p className="tiny muted-copy" data-testid="strategy-scoreboard-missing">
              本機尚未找到回測記分板封存檔，目前僅顯示策略目錄與掃描偏好。
            </p>
          )}

          <div className="desk-table">
            <table>
              <thead>
                <tr>
                  <th>策略名稱與流派</th>
                  <th>連續淨報酬</th>
                  <th>最大回撤</th>
                  <th>Sharpe</th>
                  <th>Calmar</th>
                  <th>PF</th>
                  <th>勝率</th>
                  <th>對標 SPY</th>
                  <th>G7 狀態</th>
                  <th>副駕駛掃描</th>
                </tr>
              </thead>
              <tbody>
                {strategies.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="muted-copy">
                      {paired ? '此分類暫無符合策略。' : '登入後顯示策略回測記分板。'}
                    </td>
                  </tr>
                ) : (
                  strategies.map((item) => {
                    const cachedReport = reports[item.strategy_id];
                    const continuous =
                      cachedReport?.metrics?.continuous ?? item.metrics?.continuous ?? null;
                    const isExpanded = expandedId === item.strategy_id;
                    const explanation = BEGINNER_EXPLANATIONS[item.strategy_id];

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
                              <strong>{item.name}</strong>
                              <span className="tiny">
                                {item.style} ·{' '}
                                {item.risk_tier === 'defensive' ? '穩健防禦' : '進取波段'}
                              </span>
                            </button>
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
                              {g7BadgeText(item.g7_status)}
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
                              {item.enabled_for_scan ? '已啟用掃描' : '未啟用'}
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
                                      {item.name}（<code>{item.version}</code>）
                                    </h3>
                                    <p className="muted-copy">{item.description}</p>
                                  </div>
                                  <span
                                    className="pill amber"
                                    data-testid="strategy-detail-non-exec"
                                  >
                                    半自動副駕駛模式 · 不會自動下單
                                  </span>
                                </div>

                                <div className="strategy-detail-meta">
                                  <div>
                                    <span className="tiny">適用盤勢</span>
                                    <p>{item.regime}</p>
                                  </div>
                                  <div>
                                    <span className="tiny">建議圖表指標組</span>
                                    <p>
                                      {PRESET_LABELS[item.required_indicator_preset] ??
                                        item.required_indicator_preset}
                                    </p>
                                  </div>
                                  <div>
                                    <span className="tiny">建議名師視角</span>
                                    <p>
                                      {LENS_LABELS[item.recommended_playbook_lens] ??
                                        item.recommended_playbook_lens}
                                    </p>
                                  </div>
                                  <div>
                                    <span className="tiny">執行權限</span>
                                    <p>
                                      {item.execution_authority === 'none'
                                        ? '無自動下單權限（僅研究掃描）'
                                        : item.execution_authority}
                                    </p>
                                  </div>
                                </div>

                                {explanation && (
                                  <div
                                    className="strategy-beginner-box"
                                    data-testid="strategy-beginner-explanation"
                                  >
                                    <div>
                                      <h4>白話解釋：怎麼賺錢</h4>
                                      <p>{explanation.howItEarns}</p>
                                    </div>
                                    <div>
                                      <h4>什麼時候會虧錢</h4>
                                      <p>{explanation.whenItLoses}</p>
                                    </div>
                                  </div>
                                )}

                                {reportLoadingId === item.strategy_id && (
                                  <p className="tiny" role="status">
                                    載入詳細回測拆解…
                                  </p>
                                )}
                                {reportError && (
                                  <p className="state-banner" role="alert">
                                    {reportError}
                                  </p>
                                )}

                                {demo && (
                                  <p className="tiny muted-copy">
                                    示範模式不含歷史年度回測拆解；配對登入後將載入 2022–2025 牛熊震盪年度成績單。
                                  </p>
                                )}

                                {cachedReport && (
                                  <>
                                    {yearlyRows(cachedReport).length > 0 && (
                                      <div
                                        className="strategy-yearly-block"
                                        data-testid="strategy-yearly-breakdown"
                                      >
                                        <h4>年度與盤勢拆解（2022 熊 / 2023 牛 / 2024 牛 / 2025 震盪）</h4>
                                        <div className="desk-table">
                                          <table>
                                            <thead>
                                              <tr>
                                                <th>年度／盤勢</th>
                                                <th>淨報酬</th>
                                                <th>最大回撤</th>
                                                <th>Sharpe</th>
                                                <th>Calmar</th>
                                                <th>PF</th>
                                                <th>勝率</th>
                                                <th>交易筆數</th>
                                                <th>對標 SPY</th>
                                              </tr>
                                            </thead>
                                            <tbody>
                                              {yearlyRows(cachedReport).map(({ year, metrics }) => (
                                                <tr key={year}>
                                                  <td>
                                                    <strong>{year}</strong>{' '}
                                                    <span className="pill gray">
                                                      {REGIME_LABELS[metrics.regime ?? ''] ??
                                                        metrics.regime ??
                                                        '—'}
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
                                              ))}
                                            </tbody>
                                          </table>
                                        </div>
                                      </div>
                                    )}

                                    {cachedReport.g7_checks && (
                                      <div className="strategy-g7-checks">
                                        <h4>G7 門檻逐項檢核</h4>
                                        <ul>
                                          {Object.entries(cachedReport.g7_checks).map(
                                            ([checkKey, passed]) => (
                                              <li key={checkKey}>
                                                <span
                                                  className={`pill ${passed ? 'up' : 'down'}`}
                                                >
                                                  {passed ? '通過' : '未達標'}
                                                </span>{' '}
                                                <span>
                                                  {G7_CHECK_LABELS[checkKey] ?? checkKey}
                                                </span>
                                              </li>
                                            ),
                                          )}
                                        </ul>
                                      </div>
                                    )}

                                    {cachedReport.limitations.length > 0 && (
                                      <div
                                        className="strategy-limitations"
                                        data-testid="strategy-limitations"
                                      >
                                        <h4>已知限制與研究警語</h4>
                                        <ul>
                                          {cachedReport.limitations.map((text) => (
                                            <li key={text}>{text}</li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}

                                    {cachedReport.playbook_topics.length > 0 && (
                                      <div className="strategy-topic-links">
                                        <span className="tiny">關聯知識主題：</span>
                                        {cachedReport.playbook_topics.map((topic) => (
                                          <button
                                            key={topic.category}
                                            type="button"
                                            className="text-button"
                                            onClick={() => handleTopicJump(topic.category)}
                                          >
                                            檢視 {topic.category}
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
              <h2>B. 今日波段副駕駛掃描（Daily Scan）</h2>
              <small>
                {scan
                  ? `資料日期：${scan.as_of ?? '—'} · 試算淨值 USD ${Number(
                      scan.account_equity,
                    ).toLocaleString('en-US')} · 單筆風險 ${scan.risk_per_trade_pct}%`
                  : '依已啟用策略對本機美股日線觀察清單執行掃描與 1% 風險部位試算。'}
              </small>
            </div>
            {paired && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={scanLoading}
                data-testid="strategy-scan-refresh"
                onClick={() => void loadScan()}
              >
                <RefreshIcon />
                <span>{scanLoading ? '掃描中…' : '重新掃描'}</span>
              </button>
            )}
          </div>

          {scanError && (
            <p className="state-banner" role="alert" data-testid="strategy-scan-error">
              {scanError}
            </p>
          )}
          {scanLoading && (
            <p className="tiny" role="status">
              正在掃描日線候選標的…
            </p>
          )}

          {demo ? (
            <div className="empty" data-testid="strategy-scan-demo">
              <strong>示範模式未接入本機日線行情帶</strong>
              <p>配對登入後將自動掃描觀察名單，提供 Stage 2 評分、VCP 狀態與 1% 風險股數試算。</p>
            </div>
          ) : !paired ? (
            <p className="muted-copy">配對登入後顯示今日波段掃描清單。</p>
          ) : scan && scan.cards.length === 0 ? (
            <div className="empty">
              <strong>目前沒有可掃描的日線標的</strong>
              <p>請確認本機日線行情帶已完成同步。</p>
            </div>
          ) : (
            <div className="desk-table">
              <table>
                <thead>
                  <tr>
                    <th>代號／收盤</th>
                    <th>Stage 2</th>
                    <th>VCP 狀態</th>
                    <th>RS vs SPY</th>
                    <th>符合策略</th>
                    <th>建議停損價</th>
                    <th>1% 風險估算股數</th>
                    <th>紅旗警示</th>
                    <th>操作</th>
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
                          {card.vcp_tight ? 'VCP 收縮達標' : '整理觀察'}
                        </span>
                        {card.vcp_legs.length > 0 && (
                          <div className="tiny">{card.vcp_legs.length} 段收縮</div>
                        )}
                      </td>
                      <td className={signedTone(card.rs_vs_spy)}>
                        {formatPercent(card.rs_vs_spy, true)}
                      </td>
                      <td>
                        {card.matched_strategies.length > 0 ? (
                          <div className="strategy-chip-list">
                            {card.matched_strategies.map((id) => (
                              <span key={id} className="pill up">
                                {STRATEGY_SHORT_NAMES[id] ?? id}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>{formatPrice(card.suggested_stop)}</td>
                      <td>
                        {card.suggested_shares_1pct !== null
                          ? `${card.suggested_shares_1pct} 股`
                          : '—'}
                      </td>
                      <td>
                        {card.red_flags.length > 0 ? (
                          <div className="strategy-chip-list">
                            {card.red_flags.map((flag) => (
                              <span key={flag} className="pill down">
                                {RED_FLAG_LABELS[flag] ?? flag}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="tiny">無</span>
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          data-testid={`scan-inspect-${card.symbol}`}
                          onClick={() => onInspectSymbol(card.symbol)}
                        >
                          檢視個股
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
              缺少完整日線資料而略過的標的：{scan.missing_symbols.join('、')}
            </p>
          )}
        </article>
      )}

      {/* Section C: Trader Playbooks */}
      {showPlaybooks && (
        <article className="card strategy-panel" data-testid="strategy-playbooks-section">
          <div className="section-title">
            <div>
              <h2>C. 交易員知識庫檢索（JLaw Playbooks）</h2>
              <small>
                檢索整理自交易員影片的逐集筆記與結構化規則卡，附帶原始來源連結與驗證狀態。
              </small>
            </div>
          </div>

          <form className="playbook-search-bar" onSubmit={handlePlaybookSubmit}>
            <div className="playbook-search-field">
              <label htmlFor="playbook-query" className="sr-only">
                搜尋知識庫關鍵字
              </label>
              <SearchIcon />
              <input
                id="playbook-query"
                type="search"
                className="input"
                placeholder="輸入關鍵字，如 VCP、停損、Stage 2…"
                value={playbookQuery}
                data-testid="playbook-search-input"
                disabled={!paired}
                onChange={(event) => setPlaybookQuery(event.target.value)}
              />
            </div>

            <label htmlFor="playbook-youtuber" className="sr-only">
              篩選創作者
            </label>
            <select
              id="playbook-youtuber"
              className="select"
              aria-label="篩選創作者"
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
                  {option.label}
                </option>
              ))}
            </select>

            <label htmlFor="playbook-category" className="sr-only">
              篩選分類
            </label>
            <select
              id="playbook-category"
              className="select"
              aria-label="篩選分類"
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
                  {option.label}
                </option>
              ))}
            </select>

            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={!paired || playbooksLoading}
              data-testid="playbook-search-submit"
            >
              {playbooksLoading ? '搜尋中…' : '搜尋知識庫'}
            </button>
          </form>

          {playbooksError && (
            <p className="state-banner" role="alert" data-testid="playbook-error">
              {playbooksError}
            </p>
          )}

          {demo ? (
            <div className="empty" data-testid="playbook-demo">
              <strong>示範模式未掛載本機交易員知識庫</strong>
              <p>配對登入後即可全文檢索 JLaw / Qullamaggie 繁中筆記與規則卡。</p>
            </div>
          ) : !paired ? (
            <p className="muted-copy">配對登入後即可檢索交易員知識庫。</p>
          ) : playbooksAvailable === false ? (
            <div className="empty">
              <strong>本機尚未建置知識庫索引</strong>
              <p>請先確認本機 Playbook 筆記與規則卡目錄已就緒。</p>
            </div>
          ) : playbooks.length === 0 && !playbooksLoading ? (
            <div className="empty" data-testid="playbook-empty">
              <strong>查無相符的筆記或規則卡</strong>
              <p>請嘗試放寬關鍵字、創作者或分類篩選條件。</p>
            </div>
          ) : (
            <div className="playbook-grid" data-testid="playbook-results">
              {playbooks.map((entry) => {
                const key = entry.card_id ?? entry.doc_id ?? entry.evidence_id;
                const isCard = Boolean(entry.card_id);
                return (
                  <div className="playbook-card" key={key} data-testid="playbook-card">
                    <div className="playbook-card-head">
                      <span className={`pill ${isCard ? 'up' : 'gray'}`}>
                        {isCard ? '規則卡' : '逐集筆記'}
                      </span>
                      <span className="pill gray">{entry.youtuber}</span>
                      <span className="pill gray">{entry.category}</span>
                      <span
                        className={`pill ${
                          entry.verification_status === 'verified' ? 'up' : 'amber'
                        }`}
                        data-testid="playbook-verification-badge"
                      >
                        {verificationBadgeText(entry.verification_status)}
                      </span>
                    </div>
                    <h3>{entry.title}</h3>
                    <p className="muted-copy">{entry.summary}</p>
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
                              來源影片{entry.source_urls.length > 1 ? ` ${idx + 1}` : ''} ↗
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
        </article>
      )}
    </section>
  );
}

import { useCallback, useEffect, useMemo, useRef, useState, type JSX, type KeyboardEvent } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { useTimezone } from '../../app/TimezoneContext';
import { formatTimestamp } from '../../shared/time/formatters';
import { getSessionCacheEpoch, subscribeSessionCacheClear } from '../../shared/cache/deskCache';
import { localizeOrderStatus, localizeStrategyName } from '../../shared/i18n/backendText';
import { useI18n } from '../../shared/i18n/I18nContext';
import {
  localizeCustomStrategyName,
  localizeSector,
  localizeSwingBlockLabel,
  localizeSwingBlockSummary,
  localizeSwingError,
  localizeSwingJournalNote,
  localizeSwingLifecycleEvent,
  localizeSwingVetoReason,
} from '../../shared/i18n/swingText';
import {
  decideSwingProposal,
  fetchCustomStrategies,
  fetchSwingConfig,
  fetchSwingJournal,
  fetchSwingPositions,
  fetchSwingProposals,
  fetchSwingStatus,
  translateSwingProposal,
  triggerPanicFlatten,
  triggerPanicUnlock,
  triggerSwingScan,
  updateSwingConfig,
  type CustomStrategyRecord,
  type SwingAiProfile,
  type SwingConfigResponse,
  type SwingExecutionMode,
  type SwingJournalResponse,
  type SwingPositionsResponse,
  type SwingProposalRecord,
  type SwingProposalsResponse,
  type SwingStatusResponse,
  type SwingScanMode,
  type SwingStrategyMode,
} from '../../shared/transport/swing';
import { readStrategyCsrfToken } from '../../shared/transport/strategies';
import { BomFinMarkSvg } from '../../shared/ui/BomFinMarkSvg';
import {
  DEMO_CUSTOM_STRATEGIES,
  DEMO_SWING_CONFIG,
  DEMO_SWING_JOURNAL,
  DEMO_SWING_POSITIONS,
  DEMO_SWING_PROPOSALS,
  DEMO_SWING_STATUS,
} from './demo-data';

type DeskSubTab = 'queue' | 'positions' | 'journal';

const blockEEnCache = new Map<string, string>();
const blockEInflight = new Map<string, Promise<string>>();
const blockEFailed = new Set<string>();

subscribeSessionCacheClear(() => {
  blockEEnCache.clear();
  blockEInflight.clear();
  blockEFailed.clear();
});

function requestProposalSummaryEn(proposalId: string): Promise<string> {
  const existing = blockEInflight.get(proposalId);
  if (existing) return existing;
  const startEpoch = getSessionCacheEpoch();
  const req = translateSwingProposal(proposalId)
    .then((res) => {
      const text = (res.summary_en ?? '').trim();
      if (text && getSessionCacheEpoch() === startEpoch) {
        blockEEnCache.set(proposalId, text);
      }
      return text;
    })
    .finally(() => {
      if (blockEInflight.get(proposalId) === req) {
        blockEInflight.delete(proposalId);
      }
    });
  blockEInflight.set(proposalId, req);
  return req;
}

interface AutoTradeDeskProps {
  onInspectSymbol?: (symbol: string) => void;
}

const PROFILE_OPTIONS: Array<{
  key: SwingAiProfile;
  shortZh: string;
  shortEn: string;
  gateHint: string;
}> = [
  { key: 'conservative', shortZh: '穩健', shortEn: 'Conservative', gateHint: '>=8.0' },
  { key: 'balanced', shortZh: '均衡', shortEn: 'Balanced', gateHint: '>=7.2' },
  { key: 'aggressive', shortZh: '積極', shortEn: 'Aggressive', gateHint: '>=6.2' },
  { key: 'rules_only', shortZh: '純規則', shortEn: 'Rules Only', gateHint: '7.0→10' },
];

function fmtUsd(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === '') return '--';
  const n = Number(raw);
  if (!Number.isFinite(n)) return String(raw);
  const sign = n < 0 ? '-' : '';
  return `${sign}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;
}

function fmtPrice(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === '') return '--';
  const n = Number(raw);
  if (!Number.isFinite(n)) return String(raw);
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function fmtSignedUsd(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === '') return '--';
  const n = Number(raw);
  if (!Number.isFinite(n)) return String(raw);
  const sign = n > 0 ? '+' : n < 0 ? '-' : '';
  return `${sign}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;
}

function verdictPillClass(code: SwingProposalRecord['verdict_code']): string {
  if (code === 'APPROVE') return 'pill up';
  if (code === 'REDUCE') return 'pill amber';
  return 'pill down';
}

function statusPillClass(status: SwingProposalRecord['execution_status']): string {
  if (status === 'filled_protected') return 'pill up';
  if (status === 'waiting_manual') return 'pill amber';
  if (status === 'blocked') return 'pill down';
  return 'pill gray';
}

function executionStatusLabel(
  status: SwingProposalRecord['execution_status'],
  msg: (zh: string, en: string) => string,
): string {
  switch (status) {
    case 'waiting_trigger':
      return msg('等待觸價買入', 'Waiting Trigger');
    case 'waiting_manual':
      return msg('等待手動核准', 'Needs Approval');
    case 'filled_protected':
      return msg('已買入 · 止損保護中', 'Filled · GTC Stop');
    case 'blocked':
      return msg('已攔截（未下單）', 'Blocked');
    case 'skipped_expired':
      return msg('歷史／已過期', 'Historical / Expired');
    case 'research_only':
      return msg('僅掃描', 'Scan only');
  }
}

function isHistoricalProposal(proposal: SwingProposalRecord, tradingDay: string): boolean {
  return Boolean(tradingDay && proposal.trading_day && proposal.trading_day < tradingDay);
}

function localizeControlError(detail: string, msg: (zh: string, en: string) => string): string {
  switch (detail) {
    case 'executor_not_connected':
    case 'Paper executor not connected':
      return msg(
        '交易執行器未連線（請先確認持倉對帳一致並重啟服務）',
        'Trading executor is not connected (reconcile positions and restart server)',
      );
    case 'control_queue_full':
      return msg('控制指令佇列已滿，請稍後再試', 'Control command queue is full; try again shortly');
    case 'invalid_control':
      return msg('控制指令無效', 'Invalid control command');
    default:
      return detail;
  }
}

function EvidenceSizing({ proposal, msg }: {
  proposal: SwingProposalRecord;
  msg: (zh: string, en: string) => string;
}) {
  const levels = [
    { label: msg('2R 目標', '2R target'), price: proposal.target_2r_price },
    { label: msg('追價上限', 'Max chase'), price: proposal.max_chase_price },
    { label: msg('觸發買價', 'Buy trigger'), price: proposal.entry_price },
    { label: msg('硬停損', 'Hard stop'), price: proposal.stop_price },
  ].sort((a, b) => Number(b.price) - Number(a.price));
  const riskPerShare = Number(proposal.entry_price) - Number(proposal.stop_price);

  return (
    <section className="swing-evidence-sizing">
      <h3>{msg('價位階梯', 'Price Ladder')}</h3>
      <div className="swing-price-ladder">
        <svg viewBox="0 0 32 96" aria-hidden="true">
          <path d="M8 12V84 M8 12H32 M8 36H32 M8 60H32 M8 84H32" fill="none" stroke="currentColor" />
        </svg>
        <ul>
          {levels.map(({ label, price }) => <li key={label}>{label} <b className="swing-num">{fmtPrice(price)}</b></li>)}
        </ul>
      </div>
      <h3>{msg('倉位公式', 'Position Sizing')}</h3>
      <p>{msg('風險預算 ÷ 每股風險，與倉位上限 ÷ 觸發買價，取較小值後捨去小數。',
        'Divide the risk budget by risk per share and the position cap by the buy trigger. Take the smaller result and round down.')}</p>
      <p className="swing-num">
        {proposal.suggested_shares} {msg('股', 'shares')} × {fmtPrice(proposal.entry_price)} = {fmtPrice(proposal.notional_usd)}
        {riskPerShare > 0 && <><br />{msg('每股風險', 'Risk per share')} {fmtPrice(riskPerShare)}</>}
        {' · '}{msg('最大止損', 'Max stop loss')} {fmtPrice(proposal.max_loss_usd)}
      </p>
    </section>
  );
}

export default function AutoTradeDesk({ onInspectSymbol }: AutoTradeDeskProps): JSX.Element {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const { zone } = useTimezone();
  const evidence = useRef<HTMLDialogElement>(null);
  const evidenceTrigger = useRef<HTMLButtonElement | null>(null);
  const latestStatusAt = useRef(-Infinity);
  const isLive = session.mode === 'server' && session.status === 'paired';

  const [subTab, setSubTab] = useState<DeskSubTab>('queue');
  const [statusData, setStatusData] = useState<SwingStatusResponse>(DEMO_SWING_STATUS);
  const [configData, setConfigData] = useState<SwingConfigResponse>(DEMO_SWING_CONFIG);
  const [loadedProposals, setProposalsData] = useState<SwingProposalsResponse>(DEMO_SWING_PROPOSALS);
  const [loadedPositions, setPositionsData] = useState<SwingPositionsResponse>(DEMO_SWING_POSITIONS);
  const [hasLiveRows, setHasLiveRows] = useState(false);
  const [hasLiveStatus, setHasLiveStatus] = useState(false);
  const [hasLivePositions, setHasLivePositions] = useState(false);
  const [journalData, setJournalData] = useState<SwingJournalResponse>(DEMO_SWING_JOURNAL);
  const [customList, setCustomList] = useState<CustomStrategyRecord[]>(DEMO_CUSTOM_STRATEGIES);

  const [selectedPid, setSelectedPid] = useState<string>(
    DEMO_SWING_PROPOSALS.proposals[0]?.proposal_id ?? '',
  );
  const [loading, setLoading] = useState<boolean>(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: 'info' | 'error'; text: string } | null>(null);
  const [showHistorical, setShowHistorical] = useState<boolean>(false);
  const [evidenceOpen, setEvidenceOpen] = useState<boolean>(false);
  const [translatedBlockE, setTranslatedBlockE] = useState<Record<string, string>>({});
  const [translatingPid, setTranslatingPid] = useState<string>('');

  // Panic / Flat All 2-step modal state
  const [panicOpen, setPanicOpen] = useState<boolean>(false);
  const [panicToken, setPanicToken] = useState<string>('');
  const [unlockOpen, setUnlockOpen] = useState<boolean>(false);
  const [unlockToken, setUnlockToken] = useState<string>('');

  const proposalsData = useMemo(() => isLive && !hasLiveRows
    ? { ...loadedProposals, proposals: [], latest_scan: null } : loadedProposals, [isLive, hasLiveRows, loadedProposals]);
  const positionsData = isLive ? {
    ...loadedPositions,
    system_positions: (hasLiveStatus ? statusData.system_positions : undefined)
      ?? (hasLivePositions ? loadedPositions.system_positions : []),
    external_positions: hasLivePositions ? loadedPositions.external_positions : [],
  } : loadedPositions;

  const refreshStatus = useCallback(async (signal?: AbortSignal) => {
    const status = await fetchSwingStatus(signal);
    const observedAt = Date.parse(status.as_of);
    if (signal?.aborted || observedAt < latestStatusAt.current) return;
    if (Number.isFinite(observedAt)) latestStatusAt.current = observedAt;
    setStatusData(status);
    setHasLiveStatus(true);
  }, []);

  const refreshPositions = useCallback(async (signal?: AbortSignal) => {
    const positions = await fetchSwingPositions(signal);
    if (signal?.aborted) return;
    setPositionsData(positions);
    setHasLivePositions(true);
  }, []);

  const loadAll = useCallback(
    async (signal?: AbortSignal) => {
      if (!isLive) {
        latestStatusAt.current = -Infinity;
        setHasLiveRows(false);
        setHasLiveStatus(false);
        setHasLivePositions(false);
        setStatusData(DEMO_SWING_STATUS);
        setConfigData(DEMO_SWING_CONFIG);
        setProposalsData(DEMO_SWING_PROPOSALS);
        setPositionsData(DEMO_SWING_POSITIONS);
        setJournalData(DEMO_SWING_JOURNAL);
        setCustomList(DEMO_CUSTOM_STRATEGIES);
        setSelectedPid((prev) => prev || DEMO_SWING_PROPOSALS.proposals[0]?.proposal_id || '');
        return;
      }
      setLoading(true);
      try {
        const [cfg, props, jrn, cust] = await Promise.all([
          fetchSwingConfig(signal),
          fetchSwingProposals(80, signal),
          fetchSwingJournal(30, signal),
          fetchCustomStrategies(signal),
          refreshStatus(signal),
          refreshPositions(signal),
        ]);
        if (signal?.aborted) return;
        setConfigData(cfg);
        setProposalsData(props);
        setHasLiveRows(true);
        setJournalData(jrn);
        setCustomList(cust.strategies);
        setSelectedPid((prev) => {
          if (prev && props.proposals.some((p) => p.proposal_id === prev)) return prev;
          return props.proposals[0]?.proposal_id ?? '';
        });
      } catch (err) {
        if (!signal?.aborted) {
          setNotice({
            tone: 'error',
            text: err instanceof Error ? err.message : msg('無法載入自動交易狀態', 'Failed to load auto-trading state'),
          });
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [isLive, msg, refreshPositions, refreshStatus],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadAll(controller.signal);
    return () => controller.abort();
  }, [loadAll]);

  useEffect(() => {
    if (!isLive || busyAction !== null) return;
    const controller = new AbortController();
    let pending = false;
    const timer = window.setInterval(async () => {
      if (pending || document.visibilityState !== 'visible' || !navigator.onLine) return;
      pending = true;
      try {
        await Promise.allSettled([
          refreshStatus(controller.signal),
          subTab === 'positions' ? refreshPositions(controller.signal) : undefined,
        ]);
      } finally {
        pending = false;
      }
    }, 15000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [busyAction, isLive, refreshPositions, refreshStatus, subTab]);

  useEffect(() => {
    if (!isLive || subTab !== 'queue') return;
    const controller = new AbortController();
    let pending = false;
    const timer = window.setInterval(async () => {
      if (pending || document.visibilityState !== 'visible' || !navigator.onLine) return;
      pending = true;
      try {
        const { proposals } = await fetchSwingProposals(80, controller.signal);
        if (controller.signal.aborted) return;
        const prices = new Map(proposals.map((row) => [row.proposal_id, row.live_price ?? null]));
        setProposalsData((current) => ({
          ...current,
          proposals: current.proposals.map((row) => prices.has(row.proposal_id)
            ? { ...row, live_price: prices.get(row.proposal_id) } : row),
        }));
      } catch {
        // The next refresh can recover without disturbing queue actions.
      } finally {
        pending = false;
      }
    }, 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [isLive, subTab]);

  const activeQueueProposals = useMemo(
    () => proposalsData.proposals.filter((p) => !isHistoricalProposal(p, statusData.trading_day)),
    [proposalsData.proposals, statusData.trading_day],
  );
  const historicalProposals = useMemo(
    () => proposalsData.proposals.filter((p) => isHistoricalProposal(p, statusData.trading_day)),
    [proposalsData.proposals, statusData.trading_day],
  );
  const visibleProposals = useMemo(
    () => (showHistorical ? proposalsData.proposals : activeQueueProposals),
    [activeQueueProposals, proposalsData.proposals, showHistorical],
  );

  const selectedProposal = useMemo(
    () =>
      visibleProposals.find((p) => p.proposal_id === selectedPid) ??
      visibleProposals[0] ??
      null,
    [visibleProposals, selectedPid],
  );

  const verdictLabel = (proposal: SwingProposalRecord) => ({
    APPROVE: msg('買入 · 標準倉', 'Buy · Full Size'),
    REDUCE: msg('買入 · 半倉', 'Buy · Half Size'),
    VETO: msg('不買入', 'No Trade'),
  })[proposal.verdict_code];
  useEffect(() => {
    return subscribeSessionCacheClear(() => {
      setTranslatedBlockE({});
      setTranslatingPid('');
    });
  }, []);

  function openEvidence(proposalId: string, trigger: HTMLButtonElement | null) {
    setSelectedPid(proposalId);
    setEvidenceOpen(true);
    if (!evidence.current || evidence.current.open) return;
    evidenceTrigger.current = trigger;
    evidence.current.showModal();
  }

  function navigateEvidence(event: KeyboardEvent, inDrawer: boolean) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (inDrawer && event.key.toLowerCase() === 'x') {
      event.preventDefault();
      evidence.current?.close();
      return;
    }
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
    const target = event.target as HTMLElement;
    if (!inDrawer && !target.matches('[data-evidence-trigger]')) return;
    const row = target.closest<HTMLTableRowElement>('tr[data-proposal-id]');
    const proposals = visibleProposals;
    const current = proposals.findIndex((proposal) => proposal.proposal_id ===
      (inDrawer ? selectedProposal?.proposal_id : row?.dataset.proposalId));
    const next = current + (event.key === 'ArrowDown' ? 1 : -1);
    event.preventDefault();
    if (!proposals[next]) return;
    setSelectedPid(proposals[next].proposal_id);
    if (!inDrawer) {
      row?.parentElement?.querySelectorAll<HTMLButtonElement>('[data-evidence-trigger]')[next]?.focus();
    }
  }
  const selectedAiBlock = selectedProposal?.scorecard.blocks?.find((b) => b.key === 'ai_qualitative');
  const selectedProposalId = selectedProposal?.proposal_id ?? '';
  const cachedRemoteSummaryEn = selectedProposalId
    ? (translatedBlockE[selectedProposalId] ?? blockEEnCache.get(selectedProposalId))
    : undefined;
  const needsBlockETranslate = Boolean(
    isLive &&
      evidenceOpen &&
      lang === 'en' &&
      selectedProposalId &&
      selectedAiBlock &&
      !cachedRemoteSummaryEn &&
      !blockEFailed.has(selectedProposalId) &&
      localizeSwingBlockSummary(selectedAiBlock, 'en').needsRemoteTranslation,
  );

  useEffect(() => {
    if (!needsBlockETranslate || !selectedProposalId) return;
    let cancelled = false;
    const startEpoch = getSessionCacheEpoch();
    setTranslatingPid(selectedProposalId);
    void requestProposalSummaryEn(selectedProposalId)
      .then((text) => {
        if (cancelled || getSessionCacheEpoch() !== startEpoch) return;
        if (text) {
          setTranslatedBlockE((prev) => ({ ...prev, [selectedProposalId]: text }));
        } else {
          blockEFailed.add(selectedProposalId);
        }
      })
      .catch(() => {
        if (!cancelled && getSessionCacheEpoch() === startEpoch) {
          blockEFailed.add(selectedProposalId);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setTranslatingPid((cur) => (cur === selectedProposalId ? '' : cur));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [needsBlockETranslate, selectedProposalId]);

  const strategyLabel = (key: string, fallback: string) => localizeStrategyName(key, fallback, lang);

  const handleModeChange = async (nextMode: SwingExecutionMode) => {
    if (configData.config.execution_mode === nextMode) return;
    if (!isLive) {
      setConfigData((prev) => ({
        ...prev,
        config: { ...prev.config, execution_mode: nextMode },
      }));
      setStatusData((prev) => ({ ...prev, execution_mode: nextMode }));
      setProposalsData((prev) => ({
        ...prev,
        execution_mode: nextMode,
        proposals: prev.proposals.map((p) =>
          p.verdict_code !== 'VETO' && p.execution_status !== 'filled_protected'
            ? {
                ...p,
                execution_status: nextMode === 'semi_auto' ? 'waiting_manual' : 'waiting_trigger',
                status_detail_zh:
                  nextMode === 'semi_auto'
                    ? '半人工操作：等待你確認核准下單'
                    : '全自動模式：等待正常盤觸價買入',
              }
            : p,
        ),
      }));
      return;
    }
    setBusyAction('mode');
    setNotice(null);
    try {
      const updated = await updateSwingConfig({ execution_mode: nextMode });
      setConfigData(updated);
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('執行模式更新失敗', 'Mode update failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleProfileChange = async (nextProfile: SwingAiProfile) => {
    if (configData.config.ai_profile === nextProfile) return;
    if (!isLive) {
      const nextPreset = configData.presets[nextProfile] ?? configData.preset;
      setConfigData((prev) => ({
        ...prev,
        config: { ...prev.config, ai_profile: nextProfile },
        preset: nextPreset,
      }));
      setStatusData((prev) => ({
        ...prev,
        ai_profile: nextProfile,
        preset: nextPreset,
        portfolio_risk: {
          ...prev.portfolio_risk,
          max_positions: nextPreset.max_positions,
          max_total_open_risk_pct: (Number(nextPreset.max_total_open_risk) * 100).toFixed(2),
        },
      }));
      return;
    }
    setBusyAction('profile');
    setNotice(null);
    try {
      const updated = await updateSwingConfig({ ai_profile: nextProfile });
      setConfigData(updated);
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('AI 風格更新失敗', 'Profile update failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleStrategyMode = async (strategyId: string, mode: SwingStrategyMode, custom: boolean) => {
    if (!isLive) {
      if (custom) {
        setCustomList((list) => list.map((row) =>
          row.strategy_id === strategyId ? { ...row, mode, enabled_for_auto_trade: mode === 'armed' } : row));
      } else {
        setConfigData((prev) => ({
          ...prev,
          built_in_strategies: prev.built_in_strategies.map((row) =>
            row.id === strategyId ? { ...row, mode, enabled: mode === 'armed' } : row),
        }));
      }
      return;
    }
    setBusyAction(`strat:${strategyId}`);
    setNotice(null);
    try {
      const modes = { [strategyId]: mode };
      const updated = await updateSwingConfig(custom ? { custom_strategy_states: modes } : { strategy_states: modes });
      setConfigData(updated);
      if (custom) setCustomList(updated.custom_strategies);
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('策略狀態切換失敗', 'Toggle failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleProposalDecision = async (proposalId: string, decision: 'approve' | 'reject') => {
    if (!isLive) {
      setProposalsData((prev) => ({
        ...prev,
        proposals: prev.proposals.map((p) =>
          p.proposal_id === proposalId
            ? {
                ...p,
                manual_approved: decision === 'approve',
                execution_status: decision === 'approve' ? 'waiting_trigger' : 'blocked',
                status_detail_zh:
                  decision === 'approve' ? '已人工核准 · 等待觸價買入' : '已人工拒絕（未下單）',
              }
            : p,
        ),
      }));
      return;
    }
    setBusyAction(`dec:${proposalId}`);
    setNotice(null);
    try {
      const res = await decideSwingProposal(proposalId, decision);
      setProposalsData((prev) => ({
        ...prev,
        proposals: prev.proposals.map((p) => (p.proposal_id === proposalId ? { ...p, ...res.proposal } : p)),
      }));
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('方案核准／略過失敗', 'Decision failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunScan = async (mode: SwingScanMode) => {
    if (!isLive) {
      setNotice({
        tone: 'info',
        text: msg('目前為示範預覽模式，配對連線後即可執行全市場四段式盤前掃描。', 'Preview mode: pair with live server to run the 4-stage scan.'),
      });
      return;
    }
    setBusyAction(mode);
    setNotice(null);
    try {
      const res = await triggerSwingScan({ mode });
      setNotice({
        tone: 'info',
        text: msg(
          `盤前掃描完成：全掃 ${res.scan.stage1_scanned_count} 檔，命中 ${res.scan.stage2_raw_hits_count} 檔，寫入 ${res.proposals.length} 筆預規劃方案。`,
          `Scan complete: ${res.scan.stage1_scanned_count} scanned, ${res.scan.stage2_raw_hits_count} hits, ${res.proposals.length} proposals saved.`,
        ),
      });
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('盤前掃描失敗', 'Scan failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handlePauseToggle = async () => {
    const nextAction = statusData.paused ? 'resume' : 'pause';
    if (!isLive) {
      setStatusData((prev) => ({ ...prev, paused: !prev.paused }));
      return;
    }
    setBusyAction('pause');
    setNotice(null);
    try {
      const res = await fetch('/v1/controls', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'x-csrf-token': readStrategyCsrfToken(),
        },
        body: JSON.stringify({
          action: nextAction,
          request_id: crypto.randomUUID(),
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        const rawDetail = typeof body?.detail === 'string' ? body.detail : `HTTP ${res.status}`;
        throw new Error(localizeControlError(rawDetail, msg));
      }
      setNotice({
        tone: 'info',
        text: nextAction === 'pause' ? msg('已送出暫停新單指令。', 'Pause command sent.') : msg('已送出恢復運行指令。', 'Resume command sent.'),
      });
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('控制指令送出失敗', 'Control command failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmPanicFlatten = async () => {
    if (panicToken.trim() !== 'FLAT') return;
    if (!isLive) {
      setStatusData((prev) => ({
        ...prev,
        paused: true,
        hard_locked: true,
        panic_lock: { locked: true, locked_at: new Date().toISOString(), reason: 'demo_panic', actor: 'demo' },
      }));
      setPanicOpen(false);
      setPanicToken('');
      setNotice({ tone: 'info', text: msg('示範模式：已鎖定為緊急全平狀態（DISARMED）。', 'Demo: system locked DISARMED.') });
      return;
    }
    setBusyAction('panic');
    setNotice(null);
    try {
      await triggerPanicFlatten('FLAT');
      setPanicOpen(false);
      setPanicToken('');
      setNotice({ tone: 'info', text: msg('已觸發緊急全平並鎖定系統（DISARMED）。', 'Panic flatten executed and system locked DISARMED.') });
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('緊急全平送出失敗', 'Panic flatten failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmUnlock = async () => {
    if (unlockToken.trim() !== 'UNLOCK') return;
    if (!isLive) {
      setStatusData((prev) => ({
        ...prev,
        hard_locked: false,
        panic_lock: { locked: false, locked_at: null, reason: null, actor: null },
      }));
      setUnlockOpen(false);
      setUnlockToken('');
      return;
    }
    setBusyAction('unlock');
    setNotice(null);
    try {
      await triggerPanicUnlock('UNLOCK');
      setUnlockOpen(false);
      setUnlockToken('');
      await loadAll();
    } catch (err) {
      setNotice({
        tone: 'error',
        text: err instanceof Error
          ? localizeSwingError(err.message, lang)
          : msg('解除緊急鎖定失敗', 'Unlock failed'),
      });
    } finally {
      setBusyAction(null);
    }
  };

  const risk = statusData.portfolio_risk;
  const scan = statusData.latest_scan ?? proposalsData.latest_scan;
  const macro = statusData.macro_event_shield;
  const statusAvailable = !isLive || hasLiveStatus;
  const balancesAvailable = statusAvailable && statusData.equity_source !== 'fallback' &&
    statusData.equity_quality !== 'unavailable';
  const balancesStale = balancesAvailable && statusData.equity_quality === 'stale';
  const equity = balancesAvailable ? statusData.equity ?? statusData.equity_usd : null;
  const riskPercentAvailable = equity !== null && Number(equity) > 0;
  const gap = statusAvailable ? risk.overnight_gap_stress : undefined;
  const executorState = !statusAvailable ? '—' : statusData.hard_locked
    ? msg('緊急鎖定', 'Locked')
    : statusData.paused ? msg('已暫停新單', 'Paused')
    : statusData.controls_connected ? msg('運行中', 'Active') : msg('預覽 / 唯讀', 'Standby');
  const strategies = [
    ...configData.built_in_strategies.map((row) => ({
      id: row.id, label: strategyLabel(row.id, row.label_zh), custom: false, canArm: true,
      mode: row.mode ?? configData.config.strategy_states?.[row.id] ?? (row.enabled ? 'armed' : 'off'),
    })),
    ...customList.map((row) => ({
      id: row.strategy_id,
      label: localizeCustomStrategyName(row.strategy_id, row.name, lang),
      custom: true,
      canArm: row.gate_passed,
      mode: row.mode ?? configData.config.custom_strategy_states?.[row.strategy_id] ?? (row.enabled_for_auto_trade ? 'armed' : 'off'),
    })),
  ];
  const armedCount = strategies.filter((row) => row.mode === 'armed').length;
  const scanOnlyCount = strategies.filter((row) => row.mode === 'research_only').length;
  const armedStrategies = new Set(strategies.filter((row) => row.mode === 'armed').map((row) => row.id));

  return (
    <section className="swing-desk" data-testid="auto-trade-desk" aria-label={msg('自動交易控制台', 'Auto-Trading Console')}>
      {/* 1. Native GabFin Heading with Canonical Chamfered BF Logo */}
      <div className="heading">
        <div>
          <div className="swing-title-lockup">
            <span className="swing-brand-logo" data-testid="bf-monogram-badge" aria-hidden="true">
              <BomFinMarkSvg size={30} darkBackdrop="#151A22" lightBackdrop="#FFFFFF" />
            </span>
            <h1>{msg('自動交易控制台', 'Auto-Trading Console')}</h1>
            {!isLive && (
              <span className="pill gray">{msg('示範預覽', 'Demo Preview')}</span>
            )}
            {statusData.hard_locked && (
              <span className="pill down">{msg('已緊急鎖定（停機）', 'LOCKED DISARMED')}</span>
            )}
          </div>
          <p>
            {msg(
              'Alpaca Paper 24/7 波段自動交易 · 盤前四段式全市場掃描與 0–10 證據評分卡 · 券商端 GTC 硬停損保護',
              'Alpaca Paper 24/7 Swing Auto-Trading · 4-stage pre-market scan, 0–10 evidence scorecard & broker-side GTC stops',
            )}
          </p>
        </div>
        <div className="swing-heading-actions">
          <button type="button" className="btn btn-sm" disabled={busyAction !== null}
            onClick={() => handleRunScan('quant_only')} data-testid="swing-scan-btn">
            {busyAction === 'quant_only' ? msg('掃描中…', 'Scanning…') : msg('純量化快掃', 'Quant Scan')}
          </button>
          <button type="button" className="btn btn-sm btn-primary" disabled={busyAction !== null}
            onClick={() => handleRunScan('full_premarket')}>
            {busyAction === 'full_premarket' ? msg('掃描中…', 'Scanning…') : msg('完整盤前掃描', 'Full Pre-Market Scan')}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busyAction !== null || statusData.hard_locked}
            onClick={handlePauseToggle}
            data-testid="swing-pause-btn"
          >
            {statusData.paused ? msg('恢復新單', 'Resume Entries') : msg('暫停新單', 'Pause Entries')}
          </button>
          {statusData.hard_locked ? (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => setUnlockOpen(true)}
              data-testid="swing-unlock-btn"
            >
              {msg('解除緊急鎖定', 'Unlock System')}
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-sm swing-btn-danger-quiet"
              onClick={() => setPanicOpen(true)}
              data-testid="swing-panic-btn"
            >
              {msg('緊急全平', 'Panic / Flat All')}
            </button>
          )}
        </div>
      </div>

      {/* 2. Quiet Liveness Bar */}
      <div className="swing-liveness-bar" role="status">
        <div className="swing-liveness-items">
          <span className="swing-live-item">
            <span className={`swing-live-dot ${statusData.health.market?.state === 'healthy' ? '' : 'warn'}`} />
            <span>{msg('行情 WS', 'Market WS')}</span>
            <span className="swing-live-val">
              {statusData.health.market?.state === 'healthy' ? msg('正常', 'Healthy') : msg('待命', 'Standby')}
            </span>
          </span>
          <span className="swing-live-item">
            <span className={`swing-live-dot ${macro.block_entries ? 'down' : macro.status === 'caution' ? 'warn' : ''}`} />
            <span>{msg('總經事件護盾', 'Macro Shield')}</span>
            <span className="swing-live-val swing-num">
              {macro.next_event
                ? msg(
                    `距 ${macro.next_event.label} ${macro.days_to_next_event ?? '--'} 日`,
                    `${macro.next_event.label} in ${macro.days_to_next_event ?? '--'}d`,
                  )
                : msg('近期無衝擊', 'Clear')}
            </span>
          </span>
          <span className="swing-live-item">
            <span>{msg('大盤狀態', 'Regime')}</span>
            <span className="swing-live-val">
              {scan?.regime === 'risk_on'
                ? msg('多頭偏強', 'Risk-On')
                : scan?.regime === 'risk_off'
                  ? msg('防禦偏弱', 'Risk-Off')
                  : msg('中性震盪', 'Neutral')}
              {scan?.breadth_above_sma50_pct ? ` (${scan.breadth_above_sma50_pct}%)` : ''}
            </span>
          </span>
          {statusData.auto_scan?.enabled && (
            <span className="swing-live-item" data-testid="swing-auto-scan-status">
              <span>{msg('盤前自動掃描', 'Pre-Market Auto-Scan')}</span>
              <span className="swing-live-val swing-num">
                {statusData.auto_scan.last_trading_day === statusData.trading_day &&
                statusData.auto_scan.last_status === 'completed'
                  ? msg('今日已完成', 'Done today')
                  : (statusData.auto_scan.schedule_et ?? '08:45-09:20 ET')}
              </span>
            </span>
          )}
        </div>
        <span className="swing-num">
          {loading ? msg('同步中…', 'Syncing…') : `${msg('交易日', 'NY Day')} ${statusData.trading_day}`}
        </span>
      </div>

      {notice && (
        <div
          className={`state-banner ${notice.tone === 'error' ? 'swing-banner-error' : ''}`}
          role={notice.tone === 'error' ? 'alert' : 'status'}
        >
          <span>{notice.text}</span>
          <button type="button" className="swing-text-btn" onClick={() => setNotice(null)}>
            {msg('關閉', 'Dismiss')}
          </button>
        </div>
      )}

      <div className="metrics">
        <div className="metric">
          <div className="label">{msg('總權益與可用買力', 'Equity & Buying Power')}</div>
          <div className="number swing-num">{fmtUsd(equity)}</div>
          <div className="foot">
            {balancesAvailable
              ? `${msg('可用買力', 'Buying power')} ${fmtUsd(statusData.buying_power ?? statusData.buying_power_usd)}`
              : msg('帳戶資料不可用', 'Account data unavailable')}
            {balancesStale && <><br />{msg('帳戶快照已過時', 'Account snapshot is stale')}</>}
          </div>
        </div>
        <div className="metric">
          <div className="label">{msg('組合總止損風險', 'Total Open Risk')}</div>
          <div className="number swing-num">
            {riskPercentAvailable ? `${risk.total_open_risk_pct}%` : '—'} <small>/ {statusAvailable ? `${risk.max_total_open_risk_pct}%` : '—'}</small>
          </div>
          <div className="foot">
            {msg('本金風險', 'Principal risk')} {fmtUsd(statusAvailable ? risk.total_principal_risk_usd : null)}
            {' · '}{msg('淨值風險', 'Mark-to-market risk')} {fmtUsd(statusAvailable ? risk.total_mtm_risk_usd : null)}
          </div>
        </div>
        <div className="metric">
          <div className="label">{msg('隔夜跳空壓力', 'Overnight Gap Stress')}</div>
          <div className="number swing-num">
            {fmtUsd(gap?.gap_through_extra_loss_usd)}
            {riskPercentAvailable && gap?.gap_through_extra_loss_pct != null && <small> / {gap.gap_through_extra_loss_pct}%</small>}
          </div>
          <div className="foot">
            {gap && <span>{localizeSector(gap.sector, lang)} {gap.gap_shock_pct}% · {msg('推算總損失', 'Projected loss')} {fmtUsd(gap.projected_total_gap_loss_usd)}<br /></span>}
            {msg('純風險顯示不擋單', 'Risk display only')}
          </div>
        </div>
        <div className="metric">
          <div className="label">{msg('24/7 執行脈搏', '24/7 Execution Pulse')}</div>
          <div className="number">{executorState}</div>
          <div className="foot">
            {statusAvailable && msg(`待命 ${statusData.armed_proposals_count} · 待核准 ${statusData.waiting_manual_count}`,
              `${statusData.armed_proposals_count} armed · ${statusData.waiting_manual_count} awaiting approval`)}
            {statusAvailable && <><br /><time dateTime={statusData.as_of}>{formatTimestamp(statusData.as_of, zone)}</time></>}
          </div>
        </div>
      </div>

      <div className="card swing-config-card">
        <div className="swing-controls-row">
          <div className="swing-ctrl-group">
            <span className="swing-ctrl-label">{msg('執行模式', 'Execution Mode')}</span>
            <div className="swing-seg" role="group" aria-label={msg('執行模式', 'Execution Mode')}>
              <button
                type="button"
                className={configData.config.execution_mode === 'full_auto' ? 'active' : ''}
                disabled={busyAction !== null}
                onClick={() => handleModeChange('full_auto')}
                data-testid="mode-full-auto"
              >
                {msg('全自動交易', 'Full Auto')}
              </button>
              <button
                type="button"
                className={configData.config.execution_mode === 'semi_auto' ? 'active' : ''}
                disabled={busyAction !== null}
                onClick={() => handleModeChange('semi_auto')}
                data-testid="mode-semi-auto"
              >
                {msg('半人工操作', 'Semi-Manual')}
              </button>
            </div>
          </div>

          <div className="swing-ctrl-group">
            <span className="swing-ctrl-label">{msg('AI 風格', 'AI Profile')}</span>
            <div className="swing-seg" role="group" aria-label={msg('AI 風格', 'AI Profile')}>
              {PROFILE_OPTIONS.map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  className={configData.config.ai_profile === opt.key ? 'active' : ''}
                  disabled={busyAction !== null}
                  onClick={() => handleProfileChange(opt.key)}
                  data-testid={`profile-${opt.key}`}
                >
                  {msg(opt.shortZh, opt.shortEn)}{' '}
                  <span className="swing-num swing-seg-hint">{opt.gateHint}</span>
                </button>
              ))}
            </div>
          </div>
        </div>

        <details className="swing-sub-section">
          <summary className="swing-strategy-summary" data-testid="swing-strategy-summary">
            <strong>{msg('策略設定', 'Strategies')}</strong>
            <span className="muted swing-num">
              {msg(`${armedCount + scanOnlyCount} / ${strategies.length} 啟用 · ${armedCount} 自動交易 · ${scanOnlyCount} 僅掃描`,
                `${armedCount + scanOnlyCount} / ${strategies.length} enabled · ${armedCount} auto-trade · ${scanOnlyCount} scan only`)}
            </span>
          </summary>
          <div className="swing-strat-grid" data-testid="swing-strategy-switches">
            {strategies.map((row) => (
              <label key={`${row.custom}:${row.id}`} className="swing-strat-item">
                <span className="swing-strat-name">{row.label}</span>
                <select
                  className="ctrl-select"
                  value={row.mode}
                  disabled={busyAction !== null || (isLive && !hasLiveRows)}
                  onChange={(event) => handleStrategyMode(row.id, event.target.value as SwingStrategyMode, row.custom)}
                  data-testid={`strat-toggle-${row.custom ? 'custom-' : ''}${row.id}`}
                >
                  <option value="off">{msg('停用', 'Off')}</option>
                  <option value="research_only">{msg('僅掃描', 'Scan only')}</option>
                  <option value="armed" disabled={!row.canArm}>
                    {row.canArm ? msg('自動交易', 'Auto-trade') : msg('自動交易（須通過回測）', 'Auto-trade (backtest required)')}
                  </option>
                </select>
              </label>
            ))}
          </div>
        </details>
      </div>

      {/* 5. Native GabFin .filters / .tab Navigation */}
      <div className="filters" role="tablist" aria-label={msg('自動交易分頁', 'Auto-trading sections')}>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'queue'}
          className={`tab ${subTab === 'queue' ? 'active' : ''}`}
          onClick={() => setSubTab('queue')}
          data-testid="swing-tab-queue"
        >
          {msg('預規劃隊列', 'Armed Queue')}{' '}
          <span className="swing-num swing-tab-cnt">{activeQueueProposals.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'positions'}
          className={`tab ${subTab === 'positions' ? 'active' : ''}`}
          onClick={() => setSubTab('positions')}
          data-testid="swing-tab-positions"
        >
          {msg('活躍持倉與停損', 'Positions & Stops')}{' '}
          <span className="swing-num swing-tab-cnt">{statusAvailable ? statusData.system_positions_count : positionsData.system_positions.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'journal'}
          className={`tab ${subTab === 'journal' ? 'active' : ''}`}
          onClick={() => setSubTab('journal')}
          data-testid="swing-tab-journal"
        >
          {msg('每日日誌與反事實', 'Daily Journal & VETO')}{' '}
          <span className="swing-num swing-tab-cnt">{journalData.daily_rows.length}</span>
        </button>
      </div>

      <div className="filters">
        <a href="#strategies" className="tab" data-testid="swing-strategy-studio-link">
          {msg('自訂策略工作室', 'Custom Strategy Studio')}
        </a>
      </div>

      {/* TAB 1: Pre-Planned Queue + 0-10 Evidence Scorecard & Vertical Execution Rail */}
      {subTab === 'queue' && (
        <div className="card">
          <div className="section-title">
            <h2>{msg('盤前審查與預規劃買入隊列', 'Pre-Market Audited Trade Queue')}</h2>
            <div className="swing-row-actions">
              {historicalProposals.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setShowHistorical((prev) => !prev)}
                  data-testid="toggle-historical-proposals"
                >
                  {showHistorical
                    ? msg('隱藏歷史／已過期', 'Hide Historical / Expired')
                    : msg(`顯示歷史／已過期 (${historicalProposals.length})`, `Show Historical / Expired (${historicalProposals.length})`)}
                </button>
              )}
              <small>
                {msg(
                  '↑／↓ 選擇標的 · Enter 查看證據 · X 關閉',
                  '↑ / ↓ Select a symbol · Enter Open evidence · X Close',
                )}
              </small>
            </div>
          </div>

          {visibleProposals.length === 0 ? (
            <p className="muted">
              {historicalProposals.length > 0
                ? msg(
                    '今日尚無有效候選方案（可點上方「顯示歷史／已過期」查看往日紀錄，或執行今日掃描）。',
                    'No active proposals for today yet (toggle Historical / Expired above or run a scan).',
                  )
                : msg(
                    '目前尚無候選方案。可執行純量化快掃或完整盤前掃描。',
                    'No proposals yet. Run a quant scan or full pre-market scan.',
                  )}
            </p>
          ) : (
            <div className="desk-table swing-trading-table" tabIndex={0} role="region"
              onKeyDown={(event) => navigateEvidence(event, false)}
              aria-label={msg('預規劃買入隊列', 'Pre-Planned Buy Queue')}>
              <table>
                <thead>
                  <tr>
                    <th>{msg('股票', 'Stock')}</th>
                    <th>{msg('執行策略', 'Strategy')}</th>
                    <th className="r">{msg('即時成交價', 'Live Price')}</th>
                    <th className="r">{msg('觸發買價', 'Buy Trigger')}</th>
                    <th className="r">{msg('硬停損', 'Hard Stop')}</th>
                    <th className="r">{msg('預計股數', 'Shares')}</th>
                    <th className="r">{msg('止損最多虧', 'Max Stop Loss')}</th>
                    <th className="r">{msg('綜合評分', 'Score')}</th>
                    <th>{msg('買賣裁決', 'Verdict')}</th>
                    <th>{msg('執行狀態', 'Status')}</th>
                    <th className="r">{msg('操作', 'Actions')}</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleProposals.map((prop) => {
                    const isSel = selectedProposal?.proposal_id === prop.proposal_id;
                    const isHistorical = isHistoricalProposal(prop, statusData.trading_day);
                    const effectiveStatus: SwingProposalRecord['execution_status'] =
                      isHistorical && (prop.execution_status === 'waiting_trigger' || prop.execution_status === 'waiting_manual')
                        ? 'skipped_expired'
                        : prop.execution_status;
                    const canApprove = !isHistorical && effectiveStatus !== 'skipped_expired' && armedStrategies.has(prop.strategy);
                    return (
                      <tr
                        key={prop.proposal_id}
                        className={`swing-row-click ${isSel ? 'selected' : ''}`}
                        onClick={(event) => openEvidence(prop.proposal_id, event.currentTarget.querySelector('[data-evidence-trigger]'))}
                        data-proposal-id={prop.proposal_id}
                        data-testid={`proposal-row-${prop.symbol}`}
                      >
                        <td>
                          <button type="button" className="swing-text-btn swing-ticker" data-evidence-trigger
                            aria-haspopup="dialog"
                            onClick={(event) => {
                              event.stopPropagation();
                              openEvidence(prop.proposal_id, event.currentTarget);
                            }}>{prop.symbol}</button>
                          {isHistorical && <small className="muted swing-num"> {prop.trading_day}</small>}
                        </td>
                        <td>{strategyLabel(prop.strategy, prop.strategy_label_zh)}</td>
                        <td className="r swing-num">{fmtPrice(prop.live_price)}</td>
                        <td className="r swing-num">{fmtPrice(prop.entry_price)}</td>
                        <td className="r swing-num">{fmtPrice(prop.stop_price)}</td>
                        <td className="r swing-num">{prop.suggested_shares}</td>
                        <td className="r swing-num">{fmtPrice(prop.max_loss_usd)}</td>
                        <td className="r swing-num">
                          {prop.total_score_10 !== null ? (
                            <><strong>{prop.total_score_10}</strong> / 10</>
                          ) : (
                            <span className="muted">{msg('規則攔截', 'Blocked by rules')}</span>
                          )}
                        </td>
                        <td>
                          <span className={verdictPillClass(prop.verdict_code)}>
                            {verdictLabel(prop)}
                          </span>
                          {(prop.size_subtitle_zh || prop.scorecard.size_subtitle_zh) && (
                            <small className="swing-verdict-subtitle muted">{msg('同板塊集中降倉', 'Reduced for sector concentration')}</small>
                          )}
                        </td>
                        <td>
                          <span className={statusPillClass(effectiveStatus)}>
                            {executionStatusLabel(effectiveStatus, msg)}
                          </span>
                        </td>
                        <td className="r" onClick={(e) => e.stopPropagation()}>
                          <div className="swing-row-actions">
                            {!isHistorical && effectiveStatus === 'waiting_manual' && prop.verdict_code !== 'VETO' && (
                              <>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-primary"
                                  disabled={busyAction !== null || !canApprove}
                                  title={!canApprove ? msg('策略須設為自動交易才可核准', 'Enable auto-trade for this strategy to approve') : undefined}
                                  onClick={() => handleProposalDecision(prop.proposal_id, 'approve')}
                                  data-testid={`approve-${prop.symbol}`}
                                >
                                  {msg('核准', 'Approve')}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={busyAction !== null}
                                  onClick={() => handleProposalDecision(prop.proposal_id, 'reject')}
                                  data-testid={`reject-${prop.symbol}`}
                                >
                                  {msg('略過', 'Skip')}
                                </button>
                              </>
                            )}
                            {onInspectSymbol && (
                              <button
                                type="button"
                                className="swing-text-btn"
                                onClick={() => onInspectSymbol(prop.symbol)}
                              >
                                {msg('圖表', 'Chart')}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* THE MOMENT: 0-10 Evidence Scorecard & Vertical Execution Audit Rail */}
          {selectedProposal && (
            <dialog
              ref={evidence}
              className="swing-moment swing-evidence"
              data-testid="scorecard-moment"
              aria-labelledby="swing-evidence-title"
              onKeyDown={(event) => navigateEvidence(event, true)}
              onClose={() => {
                setEvidenceOpen(false);
                evidenceTrigger.current?.focus();
              }}
            >
              <div className="swing-evidence-top">
                <h2 id="swing-evidence-title">{msg('交易證據', 'Trade Evidence')} · {selectedProposal.symbol}</h2>
                <button type="button" className="btn btn-sm" onClick={() => evidence.current?.close()}>
                  {msg('關閉', 'Close')} <kbd>X</kbd>
                </button>
              </div>
              <div className="swing-moment-head">
                <div className="swing-score-hero">
                  <span className="swing-score-big swing-num">
                    {selectedProposal.total_score_10 !== null ? (
                      <>
                        {selectedProposal.total_score_10} <span>/ 10.0</span>
                      </>
                    ) : (
                      msg('規則攔截', 'Blocked by rules')
                    )}
                  </span>
                  <strong>
                    {selectedProposal.symbol} · {strategyLabel(selectedProposal.strategy, selectedProposal.strategy_label_zh)}
                  </strong>
                  <span className={verdictPillClass(selectedProposal.verdict_code)}>
                    {verdictLabel(selectedProposal)}
                  </span>
                </div>
                <span className="muted swing-num">
                  {selectedProposal.suggested_shares > 0
                    ? msg(
                        `建議投入 ${fmtUsd(selectedProposal.notional_usd)}（${selectedProposal.suggested_shares} 股）· 觸及 ${fmtPrice(selectedProposal.stop_price)} 停損最多虧 ${fmtUsd(selectedProposal.max_loss_usd)}`,
                        `Size ${fmtUsd(selectedProposal.notional_usd)} (${selectedProposal.suggested_shares} sh) · Max risk ${fmtUsd(selectedProposal.max_loss_usd)} at ${fmtPrice(selectedProposal.stop_price)}`,
                      )
                    : (localizeSwingVetoReason(selectedProposal.scorecard, lang)
                      || executionStatusLabel(selectedProposal.execution_status, msg))}
                </span>
                <span className="muted swing-num">
                  {localizeSector(selectedProposal.sector, lang)} · {msg('追價上限', 'Max Chase')} {fmtPrice(selectedProposal.max_chase_price)}
                  {' · '}{msg('2R 目標', '2R Target')} {fmtPrice(selectedProposal.target_2r_price)}
                  {' · '}{msg('客觀', 'Objective')} {selectedProposal.objective_score_7}/7
                  {selectedProposal.ai_score_3 !== null && ` · AI ${selectedProposal.ai_score_3}/3`}
                </span>
              </div>

              <EvidenceSizing proposal={selectedProposal} msg={msg} />
              <div className="swing-moment-grid">
                {/* Left: 5-Block Evidence Breakdown */}
                <div className="swing-factor-list">
                  {(selectedProposal.scorecard.blocks ?? []).map((blk) => {
                    const sc = Number(blk.score);
                    const mx = Math.max(0.01, Number(blk.max_score));
                    const pct = Math.max(0, Math.min(100, (sc / mx) * 100));
                    const barTone =
                      blk.tone === 'down'
                        ? 'down-bar'
                        : blk.tone === 'warn'
                          ? 'warn-bar'
                          : blk.tone === 'muted'
                            ? 'muted-bar'
                            : '';
                    const isTranslatingThisBlock =
                      lang === 'en' &&
                      blk.key === 'ai_qualitative' &&
                      translatingPid === selectedProposal.proposal_id;
                    const localizedSummary = localizeSwingBlockSummary(
                      blk,
                      lang,
                      blk.key === 'ai_qualitative' ? cachedRemoteSummaryEn : undefined,
                    );
                    return (
                      <div key={blk.key} className="swing-factor">
                        <div className="swing-factor-head">
                          <span className="swing-factor-name">{localizeSwingBlockLabel(blk, lang)}</span>
                          <span className="swing-factor-score swing-num">
                            {blk.score} / {blk.max_score}
                          </span>
                        </div>
                        <div className="swing-meter">
                          <div className={`swing-meter-fill ${barTone}`} style={{ width: `${pct}%` }} />
                        </div>
                        <div className="swing-factor-note">
                          {isTranslatingThisBlock
                            ? 'Translating AI audit summary…'
                            : localizedSummary.text}
                          {blk.evidence_ids.length > 0 && (
                            <span className="swing-code-id"> [{blk.evidence_ids.join(', ')}]</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Right: Vertical Execution Audit Rail */}
                <div>
                  <div className="swing-rail-title">
                    {msg('執行生命週期軌道（非阻塞審計）', 'Execution Lifecycle Rail (Non-Blocking)')}
                  </div>
                  <div className="swing-rail">
                    {selectedProposal.lifecycle_events.map((ev, idx) => {
                      const localizedEv = localizeSwingLifecycleEvent(ev, lang);
                      return (
                        <div key={`${ev.stage}-${idx}`} className="swing-rail-step">
                          <span className={`swing-rail-dot ${ev.state}`} />
                          <div className="swing-rail-time swing-num">{formatTimestamp(ev.at, zone)}</div>
                          <div className="swing-rail-label">{localizedEv.label}</div>
                          <div className="swing-rail-detail">{localizedEv.detail}</div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            </dialog>
          )}
        </div>
      )}

      {/* TAB 2: Active System Positions & Broker GTC Protective Stops + Isolated External Holdings */}
      {subTab === 'positions' && (
        <div className="card">
          <div className="section-title">
            <h2>{msg('系統活躍持倉與券商端 GTC 硬停損', 'Active System Positions & Broker GTC Stops')}</h2>
            <small>
              {msg(
                '僅於美股正常盤（RTH）掛單與維護券商原生 GTC 停損單，斷線或重開機期間仍於券商端獨立生效',
                'Broker-native GTC protective stops remain active on Alpaca even if local workstation disconnects',
              )}
            </small>
          </div>

          {positionsData.system_positions.length === 0 ? (
            <p className="muted">
              {isLive && !hasLivePositions && (!hasLiveStatus || !statusData.system_positions)
                ? msg('系統持倉資料尚未取得。', 'System positions are unavailable.')
                : msg('目前沒有系統策略持倉。', 'No active strategy-managed positions.')}
            </p>
          ) : (
            <div className="desk-table swing-trading-table" tabIndex={0} role="region"
              aria-label={msg('系統活躍持倉', 'Active System Positions')}>
              <table>
                <thead>
                  <tr>
                    <th>{msg('股票', 'Stock')}</th>
                    <th>{msg('執行策略', 'Strategy')}</th>
                    <th>{msg('板塊', 'Sector')}</th>
                    <th className="r">{msg('股數', 'Qty')}</th>
                    <th className="r">{msg('進場價', 'Entry Price')}</th>
                    <th className="r">{msg('現價', 'Last Price')}</th>
                    <th className="r">{msg('券商 GTC 保護停損', 'Broker GTC Stop')}</th>
                    <th>{msg('停損狀態', 'Stop Status')}</th>
                    <th className="r">{msg('本金風險', 'Principal Risk')}</th>
                    <th className="r">{msg('淨值風險', 'Mark-to-Market Risk')}</th>
                    <th className="r">{msg('未實現損益', 'Unrealized P&L')}</th>
                    <th className="r">R</th>
                  </tr>
                </thead>
                <tbody>
                  {positionsData.system_positions.map((pos) => {
                    const pl = Number(pos.unrealized_pnl_usd);
                    return (
                      <tr key={pos.entry_id}>
                        <td><strong>{pos.symbol}</strong></td>
                        <td>{strategyLabel(pos.strategy, pos.strategy_label_zh)}</td>
                        <td>{localizeSector(pos.sector, lang)}</td>
                        <td className="r swing-num">{pos.qty}</td>
                        <td className="r swing-num">{fmtPrice(pos.entry_price)}</td>
                        <td className="r swing-num">{fmtPrice(pos.current_price)}</td>
                        <td className="r swing-num">{fmtPrice(pos.active_stop)}</td>
                        <td>{localizeOrderStatus(pos.broker_stop_status, lang)}</td>
                        <td className="r swing-num">{fmtUsd(pos.principal_risk_usd)}</td>
                        <td className="r swing-num">{fmtUsd(pos.mtm_risk_usd)}</td>
                        <td className={`r swing-num ${pl > 0 ? 'swing-text-up' : pl < 0 ? 'swing-text-down' : ''}`}>
                          {fmtSignedUsd(pos.unrealized_pnl_usd)}
                        </td>
                        <td className="r swing-num">{pos.r_multiple}R</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* External Manual Holdings (Two-Tier Reconciliation) */}
          <div className="swing-sub-section">
            <div className="section-title">
              <h2>{msg('外部手動持倉（系統隔離，不干涉平倉）', 'External Manual Holdings (Isolated)')}</h2>
              <small>
                {msg(
                  '帳戶中非策略開倉的既有部位（例如 LLY / MA）不觸發對帳鎖死，亦不會被策略自動平倉',
                  'Pre-existing manual positions are excluded from strategy exit logic and do not trigger reconciliation lockouts',
                )}
              </small>
            </div>
            {positionsData.external_positions.length === 0 ? (
              <p className="muted">
                {isLive && !hasLivePositions
                  ? msg('外部持倉資料尚未取得。', 'External positions are unavailable.')
                  : msg('帳戶無外部手動持倉。', 'No external manual holdings.')}
              </p>
            ) : (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>{msg('標的', 'Symbol')}</th>
                      <th>{msg('板塊', 'Sector')}</th>
                      <th className="r">{msg('股數', 'Qty')}</th>
                      <th className="r">{msg('均價 / 現價', 'Avg / Last')}</th>
                      <th className="r">{msg('市值', 'Market Value')}</th>
                      <th className="r">{msg('未實現損益', 'Unrealized P&L')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {positionsData.external_positions.map((ext) => {
                      const pl = Number(ext.unrealized_pnl_usd);
                      return (
                        <tr key={ext.symbol}>
                          <td>
                            <strong>{ext.symbol}</strong>{' '}
                            <span className="pill gray">{msg('外部手動', 'External')}</span>
                          </td>
                          <td>{localizeSector(ext.sector, lang)}</td>
                          <td className="r swing-num">{ext.qty}</td>
                          <td className="r swing-num">
                            {fmtPrice(ext.avg_entry_price)} / {fmtPrice(ext.current_price)}
                          </td>
                          <td className="r swing-num">{fmtUsd(ext.market_value_usd)}</td>
                          <td className={`r swing-num ${pl > 0 ? 'swing-text-up' : pl < 0 ? 'swing-text-down' : ''}`}>
                            {fmtSignedUsd(ext.unrealized_pnl_usd)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: Daily Journal & AI VETO Counterfactual Attribution */}
      {subTab === 'journal' && (
        <div className="card">
          <div className="section-title">
            <h2>{msg('每日交易日誌（美東交易日）與 AI 反事實績效', 'NY-Day Trade Journal & AI Counterfactuals')}</h2>
            <small>
              {msg(
                '以美東交易日歸戶損益，並追蹤所有 AI VETO 攔截標的在 5/10/20 日後的真實走勢，實證 AI 排雷價值',
                'NY trading-day settlement plus 5D/10D/20D counterfactual tracking of every AI VETO',
              )}
            </small>
          </div>

          <div className="metrics swing-journal-metrics">
            <div className="metric">
              <div className="label">{msg('30 日累計損益', '30D Net P&L')}</div>
              <div className="number swing-num">{fmtSignedUsd(journalData.total_pnl)}</div>
              <div className="foot swing-num">
                {msg(`平倉 ${journalData.closed_count} 筆（勝 ${journalData.wins} / 負 ${journalData.losses}）`, `${journalData.closed_count} closed (${journalData.wins}W / ${journalData.losses}L)`)}
              </div>
            </div>
            <div className="metric">
              <div className="label">{msg('勝率 / 獲利因子', 'Win Rate / PF')}</div>
              <div className="number swing-num">
                {journalData.win_rate_pct ? `${journalData.win_rate_pct}%` : '--'}
                <small> · PF {journalData.profit_factor ?? '--'}</small>
              </div>
              <div className="foot swing-num">{msg(`平均 R 倍數 ${journalData.avg_r ?? '--'}R`, `Avg R: ${journalData.avg_r ?? '--'}R`)}</div>
            </div>
            <div className="metric">
              <div className="label">{msg('AI 攔截避損率', 'AI VETO Avoidance')}</div>
              <div className="number swing-num">
                {journalData.veto_avoidance_rate_pct ? `${journalData.veto_avoidance_rate_pct}%` : '--'}
              </div>
              <div className="foot swing-num">
                {msg(`共攔截 ${journalData.ai_vetoed_count} 筆高危標的`, `${journalData.ai_vetoed_count} risky trades vetoed`)}
              </div>
            </div>
            <div className="metric">
              <div className="label">{msg('AI 淨節省風險（R）', 'AI Net R Saved')}</div>
              <div className="number swing-num swing-text-up">
                {journalData.ai_net_r_saved ? `+${journalData.ai_net_r_saved}R` : '--'}
              </div>
              <div className="foot">{msg('反事實 5 日結算累計', '5D counterfactual net saved')}</div>
            </div>
          </div>

          <div className="desk-table swing-sub-gap">
            <table>
              <thead>
                <tr>
                  <th>{msg('美東交易日', 'NY Day')}</th>
                  <th className="r">{msg('日損益', 'Day P&L')}</th>
                  <th className="r">{msg('日報酬 / SPY', 'Return / SPY')}</th>
                  <th className="r">{msg('回撤', 'Drawdown')}</th>
                  <th className="r">{msg('開 / 平 / 攔截', 'Open / Close / VETO')}</th>
                  <th>{msg('盤後復盤摘要', 'Notes')}</th>
                </tr>
              </thead>
              <tbody>
                {journalData.daily_rows.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      {msg('目前尚無每日結算紀錄。', 'No daily journal rows yet.')}
                    </td>
                  </tr>
                ) : (
                  journalData.daily_rows.map((row) => {
                    const p = Number(row.day_pnl);
                    return (
                      <tr key={row.trading_day}>
                        <td className="swing-num">{row.trading_day}</td>
                        <td className={`r swing-num ${p > 0 ? 'swing-text-up' : p < 0 ? 'swing-text-down' : ''}`}>
                          {fmtSignedUsd(row.day_pnl)}
                        </td>
                        <td className="r swing-num">
                          {row.day_return_pct}%{' '}
                          {row.spy_return_pct !== null ? <span className="muted">/ {row.spy_return_pct}%</span> : null}
                        </td>
                        <td className="r swing-num">{row.drawdown_pct}%</td>
                        <td className="r swing-num">
                          {row.trades_opened} / {row.trades_closed} / {row.ai_vetoed}
                        </td>
                        <td>{localizeSwingJournalNote(row.notes, lang)}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 2-Step Panic / Flat All Confirmation Modal */}
      {panicOpen && (
        <div className="swing-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="panic-modal-title">
          <div className="swing-modal">
            <h2 id="panic-modal-title">{msg('確認執行緊急全平', 'Confirm Panic / Flat All')}</h2>
            <p className="muted">
              {msg(
                '此操作將立即暫停所有新單、撤銷掛單並送出系統持倉平倉指令，並將自動交易鎖定停機直到你手動解鎖。請輸入 FLAT 確認：',
                'This will immediately pause new entries, dispatch close orders for system lots, and lock the engine DISARMED. Type FLAT to confirm:',
              )}
            </p>
            <input
              type="text"
              className="swing-modal-input"
              value={panicToken}
              onChange={(e) => setPanicToken(e.target.value)}
              placeholder="FLAT"
              autoFocus
              data-testid="panic-confirm-input"
            />
            <div className="swing-modal-actions">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setPanicOpen(false);
                  setPanicToken('');
                }}
              >
                {msg('取消', 'Cancel')}
              </button>
              <button
                type="button"
                className="btn btn-sm swing-btn-danger-solid"
                disabled={panicToken.trim() !== 'FLAT' || busyAction !== null}
                onClick={handleConfirmPanicFlatten}
                data-testid="panic-confirm-submit"
              >
                {msg('確認緊急全平並鎖定', 'Confirm Flatten & Lock')}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Unlock Modal after Panic Lock */}
      {unlockOpen && (
        <div className="swing-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="unlock-modal-title">
          <div className="swing-modal">
            <h2 id="unlock-modal-title">{msg('解除緊急鎖定', 'Unlock DISARMED Lock')}</h2>
            <p className="muted">
              {msg(
                '解鎖後系統仍維持暫停新單狀態，須另按「恢復新單」才會開始進場。請輸入 UNLOCK 確認：',
                'Unlocking keeps entries paused until you explicitly resume. Type UNLOCK to confirm:',
              )}
            </p>
            <input
              type="text"
              className="swing-modal-input"
              value={unlockToken}
              onChange={(e) => setUnlockToken(e.target.value)}
              placeholder="UNLOCK"
              autoFocus
            />
            <div className="swing-modal-actions">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setUnlockOpen(false);
                  setUnlockToken('');
                }}
              >
                {msg('取消', 'Cancel')}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={unlockToken.trim() !== 'UNLOCK' || busyAction !== null}
                onClick={handleConfirmUnlock}
              >
                {msg('確認解鎖', 'Confirm Unlock')}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

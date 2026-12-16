import type {
  SwingLifecycleEvent,
  SwingProposalBlock,
  SwingProposalRecord,
} from '../transport/swing';
import { containsCjk, localizeStrategyName } from './backendText';
import type { Lang } from './I18nContext';

const SECTOR_MAP: Record<string, readonly [string, string]> = {
  'tech/semi': ['科技／半導體', 'Tech/Semi'],
  technology: ['科技', 'Technology'],
  healthcare: ['醫療保健', 'Healthcare'],
  financials: ['金融', 'Financials'],
  energy: ['能源', 'Energy'],
  consumer: ['消費', 'Consumer'],
  industrials: ['工業', 'Industrials'],
  utilities: ['公用事業', 'Utilities'],
  'index etf': ['指數 ETF', 'Index ETF'],
  other: ['其他', 'Other'],
  unknown: ['未知', 'Unknown'],
};

export function localizeSector(sector: string | null | undefined, lang: Lang): string {
  const raw = (sector ?? '').trim();
  if (!raw) return lang === 'en' ? 'Other' : '其他';
  const entry = SECTOR_MAP[raw.toLowerCase()];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(raw)) return 'Other';
  return raw;
}

const BLOCK_LABEL_MAP: Record<string, readonly [string, string]> = {
  trend_volume: ['A. 趨勢結構與量價品質', 'A. Trend Structure & Volume Quality'],
  rr_strategy_proof: ['B. 風報比幾何與策略實證', 'B. Risk/Reward Geometry & Strategy Proof'],
  regime_sector: ['C. 大盤環境與板塊強度', 'C. Market Regime & Sector Strength'],
  portfolio_fit: ['D. 組合適配與風險餘裕', 'D. Portfolio Fit & Open-Risk Headroom'],
  ai_qualitative: ['E. AI 質性排雷與催化審查', 'E. AI Qualitative Risk & Catalyst Audit'],
  layer0_veto: ['Layer-0 確定性規則攔截（零成本）', 'Layer-0 Deterministic Rule Block'],
};

export function localizeSwingBlockLabel(block: SwingProposalBlock, lang: Lang): string {
  if (lang === 'zh-TW') {
    return block.label_zh || BLOCK_LABEL_MAP[block.key]?.[0] || block.key;
  }
  if (block.label_en && !containsCjk(block.label_en)) {
    return block.label_en;
  }
  const mapped = BLOCK_LABEL_MAP[block.key];
  if (mapped) return mapped[1];
  if (block.label_zh && !containsCjk(block.label_zh)) return block.label_zh;
  return block.key.replaceAll('_', ' ');
}

function replaceSectorsInZh(text: string): string {
  return text.replace(
    /所屬\s+(Tech\/Semi|Healthcare|Financials|Energy|Consumer|Industrials|Utilities|Index ETF|Other|Technology)\s+相對動能/,
    (_full, sec: string) => `所屬 ${localizeSector(sec, 'zh-TW')} 相對動能`,
  );
}

const REGIME_ZH_TO_EN: Record<string, string> = {
  大盤偏多: 'Market risk-on',
  大盤震盪中性: 'Market neutral / choppy',
  大盤偏防禦: 'Market defensive',
};

const STRATEGY_ZH_TO_KEY: Record<string, string> = {
  'RSI(2) 趨勢回檔': 'rsi2_trend_pullback',
  'AVWAP 假跌破': 'avwap_bear_trap_swing',
  '錨定 VWAP 假跌破收復': 'avwap_bear_trap_swing',
  'Donchian ATR 趨勢': 'donchian_trend_atr',
  '唐奇安通道與 ATR 趨勢': 'donchian_trend_atr',
  'Stage 2 / VCP 突破': 'stage2_vcp_breakout',
  '第二階段與 VCP 突破': 'stage2_vcp_breakout',
  'Qullamaggie 旗形': 'qullamaggie_flag_breakout',
  '旗形動能突破': 'qullamaggie_flag_breakout',
  '雙動能 ETF 輪動': 'dual_momentum_rotation',
};

const VERDICT_ZH_TO_EN: Record<string, string> = {
  '買入 · 標準倉': 'Buy · Full Size',
  '買入 · 半倉': 'Buy · Half Size',
  不買入: 'No Trade',
  '不買入 · 重大利空': 'No Trade · Material Risk',
  '不買入 · 弱勢大盤': 'No Trade · Weak Market',
  '不買入 · 評分不足': 'No Trade · Below Score Threshold',
  '不買入 · 規則': 'No Trade · Rule Block',
  '已持有 · 略過': 'Already Held · Skipped',
  '臨近財報 · 暫避': 'Near Earnings · Skipped',
};

const EXACT_SUMMARY_EN: Record<string, string> = {
  '盤前新聞與風險審查無重大異常。': 'No material anomalies found in pre-market news and risk screening.',
  '盤前質性審查完成。': 'Pre-market qualitative audit completed.',
  '近期無重大新聞催化或負面異常，維持中性基礎質性評分。':
    'No material recent news catalysts or negative anomalies; neutral baseline qualitative score applied.',
  'AI 質性審查暫時無法完成，以保守基礎分計入。':
    'AI qualitative audit is temporarily unavailable; conservative baseline applied.',
  '同標的已由評分更高策略選中，不重複買入':
    'Symbol already selected by a higher-scoring strategy; duplicate entry skipped.',
  '帳戶已持有同一檔標的，不重複買入':
    'Symbol is already held or pending in account; duplicate entry skipped.',
  '未通過確定性初篩規則，不開單。':
    'Blocked by deterministic Layer-0 screening rules; no order placed.',
  '目前大盤偏防禦，穩健風格自動暫停開新倉。':
    'Broad market is defensive; Conservative profile pauses new entries.',
  '組合總止損風險餘裕充足。': 'Portfolio open stop-risk headroom is ample.',
  '大盤偏多，但同板塊波動度偏高。': 'Market is risk-on, though same-sector volatility is elevated.',
  '假跌破收復 AVWAP，但中期量能尚未顯著放大。':
    'Reclaimed anchored VWAP after bear-trap shakeout, though intermediate volume has not expanded markedly.',
  '資料中心需求指引穩健，無財報黑窗或增發稀釋利空（fin#418）。':
    'Data-center demand guidance remains solid with no earnings blackout or dilutive offering risk (fin#418).',
  '同業競爭新聞中性偏審慎，建議以半倉試單控管波動。':
    'Peer competition headlines are neutral-to-cautious; half-size starter recommended to manage volatility.',
};

const FATAL_ZH_PREFIXES: ReadonlyArray<readonly [string, string]> = [
  ['新聞出現 SEC 調查或傳票事件', 'News indicates an SEC investigation or subpoena'],
  ['新聞出現審計延遲或財報重編風險', 'News indicates an accounting restatement or filing delay risk'],
  ['新聞出現折價增發稀釋股本風險', 'News indicates a dilutive equity offering risk'],
  ['新聞出現 FDA 遭拒或臨床失敗利空', 'News indicates an FDA rejection or clinical trial failure'],
  ['新聞出現核心高層突發離職風險', 'News indicates an abrupt senior executive departure'],
];

function translateKnownClauseEn(raw: string): string | null {
  const s = raw.trim();
  if (!s) return '';
  if (!containsCjk(s)) return s;
  if (Object.hasOwn(EXACT_SUMMARY_EN, s)) return EXACT_SUMMARY_EN[s];

  // Hard veto prefix wrapper
  if (s.startsWith('重大利空否決：')) {
    const inner = translateKnownClauseEn(s.slice('重大利空否決：'.length));
    return inner ? `Hard veto: ${inner}` : null;
  }

  // Deterministic fatal headline vetoes with optional （ev#...）
  for (const [zhPrefix, enPrefix] of FATAL_ZH_PREFIXES) {
    if (s.startsWith(zhPrefix)) {
      const ev = s.match(/（([^）]+)）/);
      return ev ? `${enPrefix} (${ev[1]}).` : `${enPrefix}.`;
    }
  }

  // Block A: trend & volume
  const mA = s.match(
    /^(多頭均線排列完整|中期均線結構過渡)，相對強度百分位\s*(\d+)，量能(?:為基準的\s*([\d.]+)\s*倍|比\s*([\d.]+)x)。?$/,
  );
  if (mA) {
    const ma = mA[1] === '多頭均線排列完整'
      ? 'Bullish moving-average stack intact'
      : 'Intermediate moving-average structure in transition';
    const vr = mA[3] ?? mA[4];
    return `${ma}, RS percentile ${mA[2]}, volume ${vr}x baseline.`;
  }

  // Block B: R:R & strategy proof
  const mB = s.match(
    /^硬停損(?:距離為 ATR 的\s*([\d.]+)\s*倍|\s*([\d.]+)x ATR|\s*\$([\d.]+))，原始風報比\s*([\d.]+)R，策略基準 PF\s*([\d.]+)。?$/,
  );
  if (mB) {
    const atrText = mB[1] ?? mB[2]
      ? `Hard stop distance is ${mB[1] ?? mB[2]}x ATR`
      : `Hard stop at $${mB[3]}`;
    return `${atrText}, initial reward-to-risk ${mB[4]}R, strategy baseline PF ${mB[5]}.`;
  }

  // Block C: regime & sector
  const mC = s.match(
    /^(大盤偏多|大盤震盪中性|大盤偏防禦)(?:（廣度\s*([\d.]+)%）)?，所屬\s*(.+?)\s*相對動能(?:評估完成|領先)，(.+?)。?$/,
  );
  if (mC) {
    const regEn = REGIME_ZH_TO_EN[mC[1]] ?? 'Market neutral';
    const breadth = mC[2] ? ` (breadth ${mC[2]}%)` : '';
    const secEn = localizeSector(mC[3], 'en');
    let macEn = 'macro shield evaluated';
    if (mC[4].includes('近期無 CPI/FOMC 衝擊')) {
      macEn = 'no near-term CPI/FOMC shock';
    } else if (mC[4].includes('當日有重大總經事件')) {
      macEn = 'major macro event today';
    } else {
      const mDays = mC[4].match(/距 CPI\/FOMC 僅\s*(\d+)\s*日/);
      if (mDays) macEn = `CPI/FOMC in ${mDays[1]}d`;
    }
    return `${regEn}${breadth}, ${secEn} relative momentum evaluated, ${macEn}.`;
  }

  // Block D: portfolio fit
  const mD = s.match(
    /^同板塊目前\s*(\d+)\s*檔(?:（[^）]*）)?，組合總止損風險\s*([\d.]+)%\s*\/\s*([\d.]+)%。?$/,
  );
  if (mD) {
    return `${mD[1]} open position(s) in same sector; total open stop risk ${mD[2]}% / ${mD[3]}%.`;
  }

  // Block E offline news count
  const mNews = s.match(/^已檢視近\s*(\d+)\s*則新聞，未見重大利空或違規訊號。?$/);
  if (mNews) {
    return `Reviewed ${mNews[1]} recent headline(s); no material adverse risk or compliance red flags found.`;
  }

  // Layer-0 earnings blackout
  const mEarn = s.match(/^(\d+)\s*個交易日後公布業績(?:（[^）]*）)?(?:，.+)?$/);
  if (mEarn) {
    return `Earnings in ${mEarn[1]} trading days (<= 5-day earnings blackout); skipped to avoid gap risk.`;
  }

  // Layer-0 macro event day
  const mMacro = s.match(/^今日為重大總經事件日（([^）]+)），暫停開新倉。?$/);
  if (mMacro) {
    return `Major macro event day (${mMacro[1]}); new entries paused.`;
  }

  // Score below threshold
  const mScore = s.match(/^總分\s*([\d.]+)\s*低於最低進場門檻\s*([\d.]+)。?$/);
  if (mScore) {
    return `Composite score ${mScore[1]} is below the minimum entry threshold ${mScore[2]}.`;
  }

  return null;
}

export interface LocalizedBlockSummary {
  text: string;
  needsRemoteTranslation: boolean;
}

export function localizeSwingBlockSummary(
  block: SwingProposalBlock,
  lang: Lang,
  remoteSummaryEn?: string,
): LocalizedBlockSummary {
  if (lang === 'zh-TW') {
    return { text: replaceSectorsInZh(block.summary_zh || ''), needsRemoteTranslation: false };
  }
  const direct = (remoteSummaryEn || block.summary_en || '').trim();
  if (direct && !containsCjk(direct)) {
    return { text: direct, needsRemoteTranslation: false };
  }
  const deterministic = translateKnownClauseEn(block.summary_zh || '');
  if (deterministic !== null) {
    return { text: deterministic, needsRemoteTranslation: false };
  }
  const needsRemote = block.key === 'ai_qualitative' && containsCjk(block.summary_zh || '');
  return {
    text: needsRemote
      ? 'Pre-market AI qualitative audit completed (switch to ZH-HK for original Chinese note).'
      : 'Quantitative evidence check completed.',
    needsRemoteTranslation: needsRemote,
  };
}

export function localizeSwingVetoReason(
  scorecard: SwingProposalRecord['scorecard'],
  lang: Lang,
): string | null {
  if (lang === 'zh-TW') {
    return scorecard.veto_reason_zh || null;
  }
  if (scorecard.veto_reason_en && !containsCjk(scorecard.veto_reason_en)) {
    return scorecard.veto_reason_en;
  }
  if (scorecard.veto_reason_zh) {
    const parsed = translateKnownClauseEn(scorecard.veto_reason_zh);
    if (parsed) return parsed;
  }
  switch (scorecard.veto_reason_code) {
    case 'already_held':
      return 'Symbol is already held or pending in account; duplicate entry skipped.';
    case 'dedup_cross_strategy_same_day':
      return 'Symbol already selected by a higher-scoring strategy; duplicate entry skipped.';
    case 'macro_event_shield_day':
      return 'Major macro event day; new entries paused.';
    case 'weak_market_halt':
      return 'Broad market is defensive; Conservative profile pauses new entries.';
    case 'score_below_threshold':
      return 'Composite score is below the minimum entry threshold.';
    default:
      if (scorecard.veto_reason_code?.startsWith('earnings_blackout_')) {
        const d = scorecard.veto_reason_code.slice('earnings_blackout_'.length);
        return `Earnings in ${d}; skipped to avoid gap risk.`;
      }
      return null;
  }
}

const EVENT_LABEL_MAP: Record<string, readonly [string, string]> = {
  stage1_scan: ['盤前全市場掃描命中', 'Pre-market universe scan hit'],
  layer0_passed: ['確定性規則初篩通過', 'Deterministic Layer-0 checks passed'],
  layer0_blocked: ['規則攔截 · 略過', 'Blocked by Layer-0 rules'],
  day_expired: ['歷史／已過期', 'Historical / Expired'],
  manual_approved: ['已人工確認核准', 'Manually Approved'],
  manual_rejected: ['已人工拒絕', 'Manually Rejected'],
};

function translateStrategyZhInline(raw: string): string {
  const key = STRATEGY_ZH_TO_KEY[raw.trim()];
  if (key) return localizeStrategyName(key, raw, 'en');
  return containsCjk(raw) ? 'Swing strategy' : raw;
}

export function localizeSwingLifecycleEvent(
  ev: SwingLifecycleEvent,
  lang: Lang,
): { label: string; detail: string } {
  if (lang === 'zh-TW') {
    return { label: ev.label_zh, detail: ev.detail_zh };
  }

  let label = ev.label_en && !containsCjk(ev.label_en) ? ev.label_en : '';
  if (!label) {
    const zh = (ev.label_zh || '').trim();
    if (!containsCjk(zh)) {
      label = zh;
    } else if (Object.hasOwn(VERDICT_ZH_TO_EN, zh)) {
      label = VERDICT_ZH_TO_EN[zh];
    } else if (zh === '等待正常盤 WS 觸價') {
      label = 'Waiting for RTH WS trigger';
    } else if (zh === '等待半人工確認') {
      label = 'Awaiting manual approval';
    } else {
      const mScore = zh.match(/^綜合評分\s*([\d.]+)\s*\/\s*10（([^）]+)）$/);
      if (mScore) {
        const vEn = VERDICT_ZH_TO_EN[mScore[2]] ?? 'Evaluated';
        label = `Composite Score ${mScore[1]} / 10 (${vEn})`;
      } else {
        label = EVENT_LABEL_MAP[ev.stage]?.[1] ?? ev.stage.replaceAll('_', ' ');
      }
    }
  }

  let detail = ev.detail_en && !containsCjk(ev.detail_en) ? ev.detail_en : '';
  if (!detail) {
    const zh = (ev.detail_zh || '').trim();
    if (!containsCjk(zh)) {
      detail = zh;
    } else {
      const mScan = zh.match(/^全掃流動性前\s*(\d+)\s*檔，(.+?)\s*(?:條件)?達標$/);
      const mScanShort = zh.match(/^(.+?)\s*條件達標$/);
      const mPlan = zh.match(/^(?:預計買入|減半倉位)\s*(\d+)\s*股（\$([\d,.]+)），(?:觸及止損最多虧|最大止損虧)\s*\$([\d,.]+)$/);
      const mArm = zh.match(/^觸及\s*\$([\d,.]+)\s*且不高於(?:追價上限\s*)?\$([\d,.]+)\s*時(.+)$/);
      const mOpApprove = zh.match(/^操作者\s+(.+?)\s+核准送入盤中觸價執行$/);
      const mOpReject = zh.match(/^操作者\s+(.+?)\s+取消此筆候選單$/);

      if (mScan) {
        detail = `Scanned top ${mScan[1]} liquid symbols; ${translateStrategyZhInline(mScan[2])} criteria matched.`;
      } else if (mScanShort) {
        detail = `${translateStrategyZhInline(mScanShort[1])} criteria matched.`;
      } else if (zh.startsWith('非已持有重複標的')) {
        detail = 'No duplicate holding, no 5-day earnings blackout, liquidity verified.';
      } else if (mPlan) {
        detail = `Planned ${mPlan[1]} shares ($${mPlan[2]}); max stop-loss risk $${mPlan[3]}.`;
      } else if (mArm) {
        detail = `Dispatch order with broker GTC stop when price hits $${mArm[1]} and stays at or below $${mArm[2]}.`;
      } else if (zh.includes('距離業績發布 <= 5 交易日')) {
        detail = 'Earnings within 5 trading days; automatically blocked.';
      } else if (zh.startsWith('歷史／已過期')) {
        detail = 'Historical / expired (prior trading day; no entry will be executed).';
      } else if (mOpApprove) {
        detail = `Operator ${mOpApprove[1]} approved this plan for intraday trigger execution.`;
      } else if (mOpReject) {
        detail = `Operator ${mOpReject[1]} skipped this candidate proposal.`;
      } else {
        const clause = translateKnownClauseEn(zh);
        detail = clause ?? 'Execution lifecycle milestone recorded.';
      }
    }
  }

  return { label, detail };
}

const DEMO_JOURNAL_NOTES_EN: Record<string, string> = {
  'AVGO 移動止損上移保護利潤；MU 臨近財報自動暫避':
    'AVGO trailing stop raised to lock profit; MU auto-skipped ahead of earnings.',
  '盤前 AI 排雷擋下增發利空標的':
    'Pre-market AI audit vetoed dilutive offering risk.',
};

export function localizeSwingJournalNote(note: string | null | undefined, lang: Lang): string {
  const raw = (note ?? '').trim();
  if (!raw) return '—';
  if (lang === 'zh-TW') return raw;
  if (Object.hasOwn(DEMO_JOURNAL_NOTES_EN, raw)) return DEMO_JOURNAL_NOTES_EN[raw];
  if (containsCjk(raw)) return 'Daily post-market journal note recorded.';
  return raw;
}

const CUSTOM_STRATEGY_NAMES: Record<string, readonly [string, string]> = {
  my_ema21_pullback: ['自訂 EMA21 縮量回測', 'Custom EMA21 Dry-Volume Pullback'],
};

export function localizeCustomStrategyName(
  strategyId: string,
  name: string,
  lang: Lang,
): string {
  const known = CUSTOM_STRATEGY_NAMES[strategyId];
  if (known) return lang === 'en' ? known[1] : known[0];
  if (lang === 'en' && containsCjk(name)) {
    return strategyId.replaceAll('_', ' ');
  }
  return name;
}

const SWING_ERROR_MAP: Record<string, readonly [string, string]> = {
  executor_not_connected: [
    '交易執行器未連線（請先確認持倉對帳一致並重啟服務）',
    'Trading executor is not connected (reconcile positions and restart server)',
  ],
  'Paper executor not connected': [
    '交易執行器未連線（請先確認持倉對帳一致並重啟服務）',
    'Trading executor is not connected (reconcile positions and restart server)',
  ],
  control_queue_full: [
    '控制指令佇列已滿，請稍後再試',
    'Control command queue is full; try again shortly',
  ],
  invalid_control: ['控制指令無效', 'Invalid control command'],
  proposal_not_found: ['找不到該預規劃方案', 'Proposal not found'],
  proposal_expired: ['此方案已過期（非今日交易日），不可核准下單', 'Proposal has expired and cannot be approved'],
  proposal_strategy_not_armed: [
    '此策略未設為「自動交易」，不可核准下單',
    'Strategy is not armed for auto-trade and cannot be approved',
  ],
  scan_in_progress: ['盤前掃描正在進行中，請稍候再試', 'A scan is already in progress; please wait'],
  no_daily_bars_available: ['本機尚無可用日線資料，無法掃描', 'No local daily bars available for scanning'],
};

export function localizeSwingError(raw: string, lang: Lang): string {
  const trimmed = raw.trim();
  const mapped = SWING_ERROR_MAP[trimmed];
  if (mapped) return lang === 'en' ? mapped[1] : mapped[0];
  if (lang === 'en' && containsCjk(trimmed)) {
    return 'Auto-trading request failed; please retry shortly.';
  }
  return trimmed;
}

import { useEffect, useState } from 'react';
import { getSessionCacheEpoch, subscribeSessionCacheClear } from '../cache/deskCache';
import {
  csrfNonce,
  translateResearchJob,
  type ResearchGraphResult,
  type ResearchJobDetail,
  type ResearchRoleResult,
} from '../transport/research';
import type { Lang } from './I18nContext';
import { PLAYBOOK_TRANSLATIONS_EN } from './playbookTranslationsEn';

const CJK_PATTERN = /[\u4e00-\u9fff]/;

export function containsCjk(text: string): boolean {
  return CJK_PATTERN.test(text);
}

const CHART_WARNING_EXACT_EN: Record<string, string> = {
  '財報日未接入・下單前請核對': 'Earnings calendar not connected · Verify before placing orders',
  '波段形態與註解僅適用於日 K / 週 K': 'Swing patterns and annotations apply to Daily / Weekly charts only',
  '當週未收盤': 'Current week has not closed yet',
  '最終保留區歷史訊號回放已遮蔽以維持 0 消耗':
    'Holdout replay signals redacted to preserve zero holdout leakage',
  'SPY 低於 200 日均線・大盤偏弱': 'SPY below 200-day SMA · Broad market weak',
  '沒有已收盤日 K': 'No finalized daily bars available',
  'TradingView 的資料來源、交易時段與拆股調整可能不同。腳本只提供圖層參考，GabFin 的因果樞紐、成交量缺口、XNYS 完整週、型態與回放成交以本機結果為準。':
    'TradingView feeds, sessions, and split adjustments may differ. This script is for visual reference only; BomFin causal pivots, volume gaps, XNYS complete weeks, patterns, and replay fills follow local calculations.',
  'TradingView 的資料來源、交易時段與拆股調整可能不同。腳本只提供圖層參考，BomFin 的因果樞紐、成交量缺口、XNYS 完整週、型態與回放成交以本機結果為準。':
    'TradingView feeds, sessions, and split adjustments may differ. This script is for visual reference only; BomFin causal pivots, volume gaps, XNYS complete weeks, patterns, and replay fills follow local calculations.',
};

const CHART_WARNING_EXACT_ZH: Record<string, string> = Object.fromEntries(
  Object.entries(CHART_WARNING_EXACT_EN).map(([zh, en]) => [en, zh]),
);

const NEXT_EARNINGS_RE = /^([A-Z0-9.-]+) 下次財報日 (\d{4}-\d{2}-\d{2})(?:（距今 (\d+) 交易日）)?$/;
const NO_EARNINGS_90D_RE = /^([A-Z0-9.-]+) 未來 90 日無已公布財報日（Finnhub）$/;
const EARNINGS_DATE_ET_RE = /^([A-Z0-9.-]+) 財報日期為 (\d{4}-\d{2}-\d{2})（美東時間）。?$/;
const MISSING_HOLD_BARS_RE = /^(\d{4}-\d{2}-\d{2}) 缺少持倉日線・歷史回放中止$/;

export function localizeChartWarning(text: string, lang: Lang): string {
  const trimmed = text.trim();
  if (!trimmed) return text;
  if (lang === 'zh-TW') {
    return Object.hasOwn(CHART_WARNING_EXACT_ZH, trimmed)
      ? CHART_WARNING_EXACT_ZH[trimmed]
      : text;
  }

  if (Object.hasOwn(CHART_WARNING_EXACT_EN, trimmed)) {
    return CHART_WARNING_EXACT_EN[trimmed];
  }

  const nextEarnings = trimmed.match(NEXT_EARNINGS_RE);
  if (nextEarnings) {
    const [, sym, date, days] = nextEarnings;
    return days
      ? `${sym} next earnings: ${date} (${days} trading days away)`
      : `${sym} next earnings: ${date}`;
  }

  const noEarnings = trimmed.match(NO_EARNINGS_90D_RE);
  if (noEarnings) {
    return `No announced earnings for ${noEarnings[1]} in next 90 days (Finnhub)`;
  }

  const earningsEt = trimmed.match(EARNINGS_DATE_ET_RE);
  if (earningsEt) {
    return `${earningsEt[1]} earnings date: ${earningsEt[2]} (ET)`;
  }

  const missingBars = trimmed.match(MISSING_HOLD_BARS_RE);
  if (missingBars) {
    return `Missing position daily bars on ${missingBars[1]} · Historical replay halted`;
  }

  if (containsCjk(trimmed)) {
    return 'Chart / event notice (switch to ZH-HK for original details)';
  }
  return text;
}

const RADAR_TRIGGER_RE =
  /^若放量（>1\.4×50日均量）站穩 \$?([\d.]+) \/ 突破樞紐 \$?([\d.]+)，關注介入；跌破 \$?([\d.]+) 結構失效。?$/;

export function localizeRadarTrigger(text: string, lang: Lang): string {
  const trimmed = text.trim();
  if (!trimmed) return text;
  if (lang === 'zh-TW') return text;

  const match = trimmed.match(RADAR_TRIGGER_RE);
  if (match) {
    const [, hold, pivot, stop] = match;
    return `Watch entry if volume (>1.4x 50D avg) holds $${hold} / breaks pivot $${pivot}; invalidated below $${stop}.`;
  }

  if (containsCjk(trimmed)) {
    return 'Watch volume-confirmed pivot breakout; monitor structural stop.';
  }
  return text;
}

const RADAR_EVENT_ALERT_RE =
  /^(.+?) 事件窗內（(\d{4}-\d{2}-\d{2})），新倉受保護門檻限制。?$/;
const RADAR_EARNINGS_DTE_RE = /^([A-Z0-9.-]+) 財報距今 (\d+) 交易日$/;
const RADAR_MATCH_STAGE2_RE = /^([A-Z0-9.-]+) 符合 (.+?)（Stage2 (\d+\/\d+)）$/;

export function localizeRadarAlert(text: string, lang: Lang): string {
  const trimmed = text.trim();
  if (!trimmed) return text;

  const eventMatch = trimmed.match(RADAR_EVENT_ALERT_RE);
  if (eventMatch) {
    const [, kind, date] = eventMatch;
    return lang === 'en'
      ? `${kind} event window (${date}) — new entries restricted by event shield.`
      : trimmed;
  }

  const earningsMatch = trimmed.match(RADAR_EARNINGS_DTE_RE);
  if (earningsMatch) {
    const [, sym, days] = earningsMatch;
    return lang === 'en' ? `${sym} earnings in ${days} trading days` : trimmed;
  }

  const strategyMatch = trimmed.match(RADAR_MATCH_STAGE2_RE);
  if (strategyMatch) {
    const [, sym, rawMatches, score] = strategyMatch;
    const names = rawMatches
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
      .map((key) => localizeStrategyName(key, key, lang))
      .join(lang === 'en' ? ', ' : '、');
    return lang === 'en'
      ? `${sym} matches ${names} (Stage 2 ${score})`
      : `${sym} 符合 ${names}（第二階段 ${score}）`;
  }

  const warningFallback = localizeChartWarning(trimmed, lang);
  if (warningFallback !== trimmed) return warningFallback;

  if (lang === 'en' && containsCjk(trimmed)) {
    return 'Pre-market radar alert';
  }
  return text;
}

const EVENT_SHIELD_REASON_MAP: Record<string, readonly [string, string]> = {
  no_blocking_event: ['無鄰近阻擋事件', 'No blocking macro event'],
  event_shield_clear: ['事件護盾正常（無鄰近重大事件）', 'Event shield clear'],
  macro_event_within_entry_window: ['2 交易日內有總經事件（暫緩新倉）', 'Macro event within 2 trading days'],
  macro_event_approaching: ['總經事件接近中（留意風險）', 'Macro event approaching'],
  event_calendar_unverified: ['事件日曆尚未驗證', 'Event calendar unverified'],
  exchange_calendar_unavailable: ['交易所日曆暫時不可用', 'Exchange calendar unavailable'],
  coverage_incomplete_or_market_closed: ['日曆涵蓋未完整或目前休市', 'Calendar coverage incomplete or market closed'],
};

export function localizeEventShieldReason(reason: string, lang: Lang): string {
  const key = reason.trim().toLowerCase();
  const entry = Object.hasOwn(EVENT_SHIELD_REASON_MAP, key)
    ? EVENT_SHIELD_REASON_MAP[key]
    : undefined;
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(reason)) return 'Event shield status check';
  return reason.replaceAll('_', ' ');
}

const MARKET_REGIME_MAP: Record<string, readonly [string, string]> = {
  risk_on: ['積極偏多 (Risk-On)', 'Risk-On'],
  selective: ['精選布局 (Selective)', 'Selective'],
  defensive: ['防禦保守 (Defensive)', 'Defensive'],
  cash_preservation: ['現金保全 (Cash Preservation)', 'Cash Preservation'],
  bull: ['多頭偏強', 'Bullish'],
  bear: ['空頭偏弱', 'Bearish'],
  chop: ['區間震盪', 'Choppy'],
  neutral: ['中性觀察', 'Neutral'],
};

export function localizeMarketRegimeCode(regime: string, lang: Lang): string {
  const key = regime.trim().toLowerCase();
  const entry = Object.hasOwn(MARKET_REGIME_MAP, key) ? MARKET_REGIME_MAP[key] : undefined;
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(regime)) return 'Regime check';
  return regime;
}

export function localizeExecutionAuthority(val: string, lang: Lang): string {
  const normalized = val.trim().toLowerCase();
  if (normalized === 'none' || normalized === '') {
    return lang === 'en' ? 'Read-only · No execution authority' : '唯讀研究（無下單權限）';
  }
  if (normalized === 'paper') {
    return lang === 'en' ? 'Paper desk only' : '僅模擬盤環境';
  }
  if (lang === 'en' && containsCjk(val)) {
    return 'Read-only · No execution authority';
  }
  return val;
}

const MARKET_QUALITY_MAP: Record<string, readonly [string, string]> = {
  fresh: ['即時新鮮', 'Fresh'],
  ok: ['正常', 'OK'],
  delayed: ['延遲報價', 'Delayed'],
  iex: ['IEX 交易所報價', 'IEX'],
  sip: ['SIP 全市場彙總', 'SIP'],
  synthetic: ['模擬測試報價', 'Synthetic'],
  stale: ['資料過時', 'Stale'],
  cached: ['快取資料', 'Cached'],
  partial: ['部分資料', 'Partial'],
  unavailable: ['無法取得', 'Unavailable'],
  unknown: ['未知', 'Unknown'],
  not_configured: ['尚未配置', 'Not configured'],
  not_initialized: ['尚未初始化', 'Not initialized'],
  live: ['即時連線', 'Live'],
  realtime: ['即時', 'Realtime'],
  pending_run: ['待執行', 'Pending run'],
};

export function localizeMarketQuality(code: string, lang: Lang): string {
  const key = code.trim().toLowerCase();
  const entry = Object.hasOwn(MARKET_QUALITY_MAP, key) ? MARKET_QUALITY_MAP[key] : undefined;
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(code)) return 'Unknown quality';
  return code;
}

interface StrategyCopy {
  name: readonly [string, string];
  style: readonly [string, string];
  regime: readonly [string, string];
  description: readonly [string, string];
}

const STRATEGY_COPY: Record<string, StrategyCopy> = {
  stage2_vcp_breakout: {
    name: ['第二階段與 VCP 突破', 'Stage 2 & VCP Breakout'],
    style: ['JLaw／Minervini', 'JLaw / Minervini'],
    regime: ['多頭領漲股收縮後放量突破', 'Bullish leaders breaking out after VCP contraction'],
    description: [
      '強勢股先收縮，越過整理區上緣且放量時觸發。',
      'Leading stocks contract in volatility and volume, then trigger on high-volume pivot breakouts.',
    ],
  },
  qullamaggie_flag_breakout: {
    name: ['旗形動能突破', 'Qullamaggie Flag Breakout'],
    style: ['Qullamaggie', 'Qullamaggie'],
    regime: ['強勢股上漲後縮量整理的多頭盤', 'Bullish momentum stocks consolidating tightly on dry volume'],
    description: [
      '先有一段漲幅，經縮幅、縮量整理後突破旗形。',
      'Targets strong prior movers after tight, low-volume flag consolidation near short moving averages.',
    ],
  },
  donchian_trend_atr: {
    name: ['唐奇安通道與 ATR 趨勢', 'Donchian Channel & ATR Trend'],
    style: ['經典趨勢追蹤', 'Classic Trend Following'],
    regime: ['大盤偏多且價格走出明確趨勢', 'Uptrending market regime with clear directional breakouts'],
    description: [
      'SPY 在長期均線上時跟進通道突破，以 ATR 追蹤止損。',
      'Follows 20-day channel breakouts while SPY is above its 200-day SMA, using 2x ATR stops.',
    ],
  },
  rsi2_trend_pullback: {
    name: ['RSI(2) 趨勢回檔', 'RSI(2) Trend Pullback'],
    style: ['短期均值回歸', 'Short-Term Mean Reversion'],
    regime: ['長期升勢中的短期拉回', 'Short-term pullbacks within a long-term uptrend'],
    description: [
      '在長期上升趨勢中觀察短期超賣，以反彈或持有日數離場。',
      'Looks for short-term oversold dips in primary uptrends, exiting on bounce or holding-period cap.',
    ],
  },
  dual_momentum_rotation: {
    name: ['雙動能 ETF 輪動', 'Dual Momentum ETF Rotation'],
    style: ['相對與絕對動能', 'Relative & Absolute Momentum'],
    regime: ['中長期趨勢分化或大盤普遍轉弱', 'Medium/long-term trend divergence or broad market weakness'],
    description: [
      '月末比較 SPY 與 QQQ 的中長期動能，兩者皆弱時持現金。',
      'Compares SPY and QQQ momentum at month-end and rotates to cash when both show negative trend.',
    ],
  },
  avwap_bear_trap_swing: {
    name: ['錨定 VWAP 假跌破收復', 'Anchored VWAP Bear-Trap Reclaim'],
    style: ['價量與支撐收復', 'Price/Volume Support Reclaim'],
    regime: ['長期升勢中假跌破後收復支撐', 'Support reclaim after shakeout in a primary uptrend'],
    description: [
      '多頭趨勢中收復跌破的支撐及錨定 VWAP，以量價代理確認。',
      'Captures bull-trend shakeouts that reclaim broken support and anchored VWAP with volume confirmation.',
    ],
  },
  jlaw_vcp: {
    name: ['JLaw VCP', 'JLaw VCP'],
    style: ['JLaw／Minervini', 'JLaw / Minervini'],
    regime: ['多頭領漲股收縮突破', 'Bullish leader contraction breakout'],
    description: ['Stage 2 與 VCP 收縮突破視角。', 'Stage 2 & VCP contraction lens.'],
  },
  pullback_reclaim: {
    name: ['均線回踩收復', 'Pullback Reclaim'],
    style: ['短期均線回踩', 'Short-Term MA Pullback'],
    regime: ['強勢趨勢拉回後轉強', 'Strong trend pullback reclaim'],
    description: ['觀察強勢股回踩均線後的收復買點。', 'Tracks reclaim entries after pullbacks to key moving averages.'],
  },
  tight_flag: {
    name: ['緊縮旗形', 'Tight Flag'],
    style: ['動能整理', 'Momentum Consolidation'],
    regime: ['強勢股窄幅縮量整理', 'Tight dry-volume flag consolidation'],
    description: ['追蹤強勢股窄幅整理後的突破。', 'Monitors tight flag consolidations before breakout.'],
  },
  watchlist_monitor: {
    name: ['觀察清單追蹤', 'Watchlist Monitor'],
    style: ['結構觀察', 'Structure Watch'],
    regime: ['待突破或整理觀察', 'Pending breakout / consolidation'],
    description: ['尚未觸發買點，持續追蹤結構變化。', 'Tracking setup structure pending trigger.'],
  },
};

export function localizeStrategyName(key: string, fallback: string, lang: Lang): string {
  const entry = Object.hasOwn(STRATEGY_COPY, key) ? STRATEGY_COPY[key] : undefined;
  if (entry) return lang === 'en' ? entry.name[1] : entry.name[0];
  if (lang === 'en' && containsCjk(fallback)) {
    return key ? key.replaceAll('_', ' ') : 'Strategy';
  }
  return fallback || key;
}

export function localizeStrategyDetails(
  strategyId: string,
  fallback: { name?: string; style?: string; regime?: string; description?: string },
  lang: Lang,
): { name: string; style: string; regime: string; description: string } {
  const entry = Object.hasOwn(STRATEGY_COPY, strategyId) ? STRATEGY_COPY[strategyId] : undefined;
  if (entry) {
    const idx = lang === 'en' ? 1 : 0;
    return {
      name: entry.name[idx],
      style: entry.style[idx],
      regime: entry.regime[idx],
      description: entry.description[idx],
    };
  }
  const clean = (val: string | undefined, def: string) => {
    if (!val) return def;
    if (lang === 'en' && containsCjk(val)) return def;
    return val;
  };
  return {
    name: localizeStrategyName(strategyId, fallback.name ?? strategyId, lang),
    style: clean(fallback.style, strategyId.replaceAll('_', ' ')),
    regime: clean(fallback.regime, 'Market-dependent'),
    description: clean(fallback.description, 'Research strategy profile'),
  };
}

const LIMITATION_EXACT_EN: Record<string, string> = {
  '固定觀察名單並未按歷史當時成分重建，存在選樣與存活偏差。':
    'The fixed watchlist is not point-in-time constituent reconstructed and carries selection and survivorship bias.',
  '價格已按拆股調整，績效不含股息。':
    'Prices are split-adjusted and performance excludes dividends.',
  '主驗證、三段折疊和連續期間有重疊，應分開解讀。':
    'Main validation, 3-fold splits, and continuous periods overlap and should be interpreted separately.',
  '最終保留區間未納入此記分板，歷史數據只供研究。':
    'The final holdout window is excluded from this scoreboard; historical figures are for research only.',
};

export function localizeStrategyLimitation(text: string, lang: Lang): string {
  if (lang === 'zh-TW') return text;
  const trimmed = text.trim();
  if (Object.hasOwn(LIMITATION_EXACT_EN, trimmed)) {
    return LIMITATION_EXACT_EN[trimmed];
  }
  if (containsCjk(trimmed)) {
    return 'Historical backtest limitation — see ZH-HK view for raw research caveat.';
  }
  return text;
}

const ORDER_STATUS_MAP: Record<string, readonly [string, string]> = {
  filled: ['已成交', 'Filled'],
  partially_filled: ['部分成交', 'Partially Filled'],
  partial_fill: ['部分成交', 'Partial Fill'],
  canceled: ['已取消', 'Canceled'],
  cancelled: ['已取消', 'Canceled'],
  rejected: ['已拒絕', 'Rejected'],
  pending: ['委託中', 'Pending'],
  pending_new: ['待送出', 'Pending New'],
  pending_cancel: ['取消處理中', 'Pending Cancel'],
  new: ['新委託', 'New'],
  accepted: ['已受理', 'Accepted'],
  submitted: ['已送出', 'Submitted'],
  open: ['委託中', 'Open'],
  queued: ['排隊中', 'Queued'],
  expired: ['已過期', 'Expired'],
  done_for_day: ['當日結束', 'Done for Day'],
  unknown: ['未知 (UNKNOWN)', 'Unknown'],
  mapped: ['已映射', 'Mapped'],
  unmapped: ['未映射 (unmapped)', 'Unmapped'],
  active: ['啟用中', 'Active'],
};

export function localizeOrderStatus(status: string, lang: Lang): string {
  const key = status.trim().toLowerCase();
  const entry = Object.hasOwn(ORDER_STATUS_MAP, key) ? ORDER_STATUS_MAP[key] : undefined;
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(status)) return 'Unknown';
  return status;
}

export function localizeOrderSide(side: string, lang: Lang): string {
  const key = side.trim().toLowerCase();
  if (key === 'buy') return lang === 'en' ? 'Buy' : '買入';
  if (key === 'sell') return lang === 'en' ? 'Sell' : '沽出';
  if (key === 'short') return lang === 'en' ? 'Short' : '沽空';
  return side;
}

const MACRO_SERIES_MAP: Record<string, readonly [string, string]> = {
  FEDFUNDS: ['聯邦基金有效利率', 'Federal Funds Effective Rate'],
  DGS2: ['美國 2 年期國債孳息率', '2-Year Treasury Constant Maturity Rate'],
  DGS10: ['美國 10 年期國債孳息率', '10-Year Treasury Constant Maturity Rate'],
  T10Y2Y: ['10 年減 2 年美債孳息率息差', '10-Year Minus 2-Year Treasury Yield Spread'],
  DFEDTARU: ['聯儲局目標利率區間上限', 'Federal Funds Target Range Upper Limit'],
  DFEDTARL: ['聯儲局目標利率區間下限', 'Federal Funds Target Range Lower Limit'],
  SOFR: ['擔保隔夜融資利率 (SOFR)', 'Secured Overnight Financing Rate (SOFR)'],
  DTB3: ['美國 3 個月期國庫券利率', '3-Month Treasury Bill Secondary Market Rate'],
  RRPONTSYD: ['隔夜逆回購利率', 'Overnight Reverse Repo Rate'],
  CPIAUCSL: ['美國消費者物價指數 (CPI-U)', 'Consumer Price Index (CPI-U)'],
  PCEPILFE: ['核心 PCE 物價指數', 'Core PCE Price Index'],
  CPIREL: ['CPI 相對 2015 年基期比值', 'CPI All Items Relative to 2015'],
  UNRATE: ['美國失業率', 'Unemployment Rate'],
  PAYEMS: ['非農就業總人數', 'All Employees, Total Nonfarm'],
  JTSJOL: ['非農職位空缺數 (JOLTS)', 'Job Openings: Total Nonfarm'],
  CIVPART: ['勞動參與率', 'Labor Force Participation Rate'],
  NFCI: ['芝加哥聯儲金融狀況指數 (NFCI)', 'Chicago Fed National Financial Conditions Index'],
  BAMLH0A0HYM2: ['ICE BofA 美國高收益債利差', 'ICE BofA US High Yield OAS'],
  STLFSI4: ['聖路易聯儲金融壓力指數', 'St. Louis Fed Financial Stress Index'],
};

export function localizeMacroTitle(idOrTitle: string, lang: Lang): string {
  const trimmed = idOrTitle.trim();
  const upper = trimmed.toUpperCase();
  if (Object.hasOwn(MACRO_SERIES_MAP, upper)) {
    const entry = MACRO_SERIES_MAP[upper];
    return lang === 'en' ? entry[1] : entry[0];
  }
  for (const [, [zh, en]] of Object.entries(MACRO_SERIES_MAP)) {
    if (trimmed === zh || trimmed.toLowerCase() === en.toLowerCase()) {
      return lang === 'en' ? en : zh;
    }
  }
  if (lang === 'en' && containsCjk(trimmed)) {
    return 'Macroeconomic series';
  }
  return idOrTitle;
}

function slugToTitle(id: string): string {
  const normalized = id.startsWith('episode:')
    ? id.split(':').slice(1).join(' ')
    : id.startsWith('playbook:')
      ? id.slice('playbook:'.length)
      : id;
  const parts = normalized.split('_');
  const slug = parts.length >= 3 ? parts.slice(2).join(' ') : normalized;
  return slug
    .replaceAll('-', ' ')
    .replaceAll('.', ' ')
    .replaceAll(':', ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function localizePlaybookCard(
  idOrDocId: string,
  fallbackTitle: string,
  fallbackSummary: string,
  lang: Lang,
): { title: string; summary: string } {
  if (lang === 'zh-TW') {
    return { title: fallbackTitle, summary: fallbackSummary };
  }
  const known = Object.hasOwn(PLAYBOOK_TRANSLATIONS_EN, idOrDocId)
    ? PLAYBOOK_TRANSLATIONS_EN[idOrDocId]
    : undefined;
  if (known) return known;
  return {
    title: containsCjk(fallbackTitle) ? slugToTitle(idOrDocId) : fallbackTitle,
    summary: containsCjk(fallbackSummary)
      ? 'Structured trader playbook summary (see source video for full details).'
      : fallbackSummary,
  };
}

export function localizeFeedReason(reason: string, lang: Lang): string {
  const trimmed = reason.trim();
  if (lang === 'zh-TW') {
    if (trimmed === 'options_entitlement_not_verified') {
      return '未驗證期權行情權限 (options_entitlement_not_verified)';
    }
    if (trimmed === 'Snapshot entitlement and model assumptions require verification') {
      return '快照權限與定價模型假設仍需人工核對';
    }
    return reason;
  }
  if (trimmed === '期權 OPRA 無權限') return 'No OPRA options entitlement';
  if (trimmed === 'options_entitlement_not_verified') {
    return 'Options entitlement not verified (options_entitlement_not_verified)';
  }
  if (containsCjk(trimmed)) return 'Feed permission restriction';
  return reason;
}

export function localizeMismatchCode(code: string, lang: Lang): string {
  const trimmed = code.trim();
  if (trimmed === 'executor_not_connected') {
    return lang === 'en'
      ? 'Executor not connected (executor_not_connected)'
      : '執行器未連線 (executor_not_connected)';
  }
  if (trimmed === 'desktop_storage_unavailable') {
    return lang === 'en'
      ? 'Desktop storage unavailable (desktop_storage_unavailable)'
      : '本機帳戶資料庫暫時無法讀取 (desktop_storage_unavailable)';
  }
  if (lang === 'en' && containsCjk(trimmed)) return 'Reconciliation mismatch';
  return code;
}

export function localizeEventShieldStatus(status: string, lang: Lang): string {
  const key = status.trim().toLowerCase();
  if (key === 'clear') return lang === 'en' ? 'Clear' : '正常';
  if (key === 'caution') return lang === 'en' ? 'Caution' : '警戒';
  if (key === 'blocked') return lang === 'en' ? 'Blocked' : '阻擋新倉';
  if (key === 'unverified') return lang === 'en' ? 'Unverified' : '未驗證';
  return status;
}

export function localizeOptionsDirection(dir: 'call' | 'put' | null, lang: Lang): string {
  if (dir === 'call') return lang === 'en' ? 'Call' : '偏多 (Call)';
  if (dir === 'put') return lang === 'en' ? 'Put' : '偏空 (Put)';
  return lang === 'en' ? 'Neutral' : '中性';
}

export function localizeBackupStatus(status: string, lang: Lang): string {
  const key = status.trim().toLowerCase();
  if (key === 'not_run') return lang === 'en' ? 'Not run' : '尚未執行';
  if (key === 'passed' || key === 'ok' || key === 'verified') {
    return lang === 'en' ? 'Verified' : '已驗證';
  }
  if (key === 'failed' || key === 'error') return lang === 'en' ? 'Failed' : '失敗';
  return status;
}

export function localizeChatReadOnlyAnswer(answer: string, lang: Lang): string {
  if (lang !== 'en') return answer;
  if (answer.startsWith('聊天為唯讀')) {
    return 'Chat is read-only: inspect account, resolve symbols, and read research reports. Start research in Research Archive; use Account & Orders for paper controls.';
  }
  return answer;
}

const CHART_LENS_LABELS: Record<string, readonly [string, string]> = {
  jlaw_vcp: ['JLaw VCP', 'JLaw VCP'],
  qullamaggie: ['Qullamaggie 旗形', 'Qullamaggie Flag'],
  donchian_atr: ['唐奇安 ATR', 'Donchian ATR'],
  rsi2_pullback: ['RSI(2) 回檔', 'RSI(2) Pullback'],
  none: ['純淨 K 線', 'Candlesticks only'],
};

export function localizeChartLens(lens: string | null | undefined, lang: Lang): string {
  const key = (lens ?? '').trim();
  if (!key) return '';
  const entry = CHART_LENS_LABELS[key];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  return key.replaceAll('_', ' ');
}

const SIGNAL_REASON_LABELS: Record<string, readonly [string, string]> = {
  stage2_vcp_ready: ['第二階段與 VCP 結構就緒', 'Stage 2 & VCP setup ready'],
  stage2_vcp_breakout: ['第二階段與 VCP 放量突破', 'Stage 2 & VCP breakout'],
  qullamaggie_flag_breakout: ['旗形緊縮突破', 'Tight flag breakout'],
  donchian_breakout: ['唐奇安通道突破', 'Donchian channel breakout'],
  rsi2_oversold_pullback: ['RSI(2) 短線超賣拉回', 'RSI(2) oversold pullback'],
  avwap_bear_trap_reclaim: ['錨定 VWAP 假跌破收復', 'AVWAP bear-trap reclaim'],
  below_sma200: ['低於 200 日均線', 'Below 200-day SMA'],
  insufficient_bars: ['日線歷史不足', 'Insufficient daily bars'],
  no_setup: ['尚未形成標準買點結構', 'No qualifying setup yet'],
};

export function localizeSignalReason(reason: string | null | undefined, lang: Lang): string {
  const raw = (reason ?? '').trim();
  if (!raw) return '';
  const key = raw.toLowerCase();
  const entry = SIGNAL_REASON_LABELS[key];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(raw)) return 'Structure evaluated';
  return raw.replaceAll('_', ' ');
}

const MACRO_UNITS_MAP: Record<string, readonly [string, string]> = {
  percent: ['百分比', 'Percent'],
  'percentage points': ['百分點', 'Percentage points'],
  'basis points': ['基點', 'Basis points'],
  index: ['指數', 'Index'],
  'index 1982-1984=100': ['指數（1982–1984=100）', 'Index 1982-1984=100'],
  'index 2015=100': ['指數（2015=100）', 'Index 2015=100'],
  'index 2017=100': ['指數（2017=100）', 'Index 2017=100'],
  ratio: ['比值', 'Ratio'],
  'thousands of persons': ['千人', 'Thousands of persons'],
  'billions of dollars': ['十億美元', 'Billions of dollars'],
  'millions of dollars': ['百萬美元', 'Millions of dollars'],
};

export function localizeMacroUnits(units: string | null | undefined, lang: Lang): string {
  const raw = (units ?? '').trim();
  if (!raw) return '';
  const key = raw.toLowerCase();
  const entry = MACRO_UNITS_MAP[key];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  if (lang === 'en' && containsCjk(raw)) return 'Units';
  return raw;
}

const SLEEVE_LABELS: Record<string, readonly [string, string]> = {
  equity_swing: ['股票波段', 'Equity Swing'],
  equity_orb: ['股票開盤區間', 'Equity ORB'],
  spy_options_paper: ['SPY 期權模擬', 'SPY Options Paper'],
  options_long_premium: ['期權買方', 'Options Long Premium'],
};

export function localizeSleeveLabel(sleeveId: string | null | undefined, lang: Lang): string {
  const raw = (sleeveId ?? '').trim();
  if (!raw) return '';
  const entry = SLEEVE_LABELS[raw.toLowerCase()];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  return raw;
}

const ASSET_CLASS_LABELS: Record<string, readonly [string, string]> = {
  equity: ['股票', 'Equity'],
  equities: ['股票', 'Equities'],
  options: ['期權', 'Options'],
  option: ['期權', 'Option'],
  etf: ['ETF', 'ETF'],
  cash: ['現金', 'Cash'],
};

export function localizeAssetClass(assetClass: string | null | undefined, lang: Lang): string {
  const raw = (assetClass ?? '').trim();
  if (!raw) return '';
  const entry = ASSET_CLASS_LABELS[raw.toLowerCase()];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  return raw;
}

const BASIS_SOURCE_LABELS: Record<string, readonly [string, string]> = {
  broker: ['券商帳戶', 'Broker'],
  broker_observation: ['券商唯讀觀察', 'Broker observation'],
  risk_basis: ['本機風控基準', 'Risk basis'],
  preview: ['預覽基準', 'Preview'],
  fallback: ['備援基準', 'Fallback'],
};

export function localizeBasisSource(source: string | null | undefined, lang: Lang): string {
  const key = (source ?? 'preview').trim().toLowerCase();
  const entry = BASIS_SOURCE_LABELS[key];
  if (entry) return lang === 'en' ? entry[1] : entry[0];
  return source ?? (lang === 'en' ? 'Preview' : '預覽基準');
}

function collectProseFields(
  result: ResearchRoleResult | ResearchGraphResult | null | undefined,
): string[] {
  if (!result || typeof result !== 'object') return [];
  const roles: ResearchRoleResult[] = [];
  if ('role' in result && typeof result.role === 'string') {
    roles.push(result);
  } else if ('reports' in result && result.reports && typeof result.reports === 'object') {
    for (const item of Object.values(result.reports)) {
      if (item && typeof item === 'object' && 'role' in item) {
        roles.push(item);
      }
    }
  }
  const texts: string[] = [];
  for (const r of roles) {
    if (r.verdict_summary) texts.push(r.verdict_summary);
    if (r.horizon) texts.push(r.horizon);
    if (r.invalidation) texts.push(r.invalidation);
    for (const finding of r.findings ?? []) {
      if (finding.text) texts.push(finding.text);
      if (finding.evidence_label) texts.push(finding.evidence_label);
    }
    for (const counter of r.counter_evidence ?? []) {
      if (counter.text) texts.push(counter.text);
      if (counter.evidence_label) texts.push(counter.evidence_label);
    }
    for (const missing of r.missing_data ?? []) {
      if (missing) texts.push(missing);
    }
    for (const gap of r.gap_disclosures ?? []) {
      if (gap) texts.push(gap);
    }
    for (const ref of r.playbook_refs ?? []) {
      if (ref.note) texts.push(ref.note);
    }
    for (const level of r.key_levels ?? []) {
      if (level.rationale) texts.push(level.rationale);
      if (level.evidence_label) texts.push(level.evidence_label);
    }
    for (const scenario of r.scenarios ?? []) {
      if (scenario.trigger) texts.push(scenario.trigger);
      if (scenario.outcome) texts.push(scenario.outcome);
      if (scenario.risk_reward) texts.push(scenario.risk_reward);
      if (scenario.evidence_label) texts.push(scenario.evidence_label);
    }
    if (r.sizing_guidance?.rationale) texts.push(r.sizing_guidance.rationale);
    if (r.sizing_guidance?.est_shares_range) texts.push(r.sizing_guidance.est_shares_range);
  }
  if ('synthesis' in result && result.synthesis && typeof result.synthesis === 'object') {
    const s = result.synthesis;
    if (s.one_line_verdict) texts.push(s.one_line_verdict);
    if (s.verdict_summary) texts.push(s.verdict_summary);
    if (s.bull_case) texts.push(s.bull_case);
    if (s.bear_case) texts.push(s.bear_case);
    if (s.conflict_resolution) texts.push(s.conflict_resolution);
    if (s.horizon) texts.push(s.horizon);
    if (s.invalidation) texts.push(s.invalidation);
    if (s.risk_reward) texts.push(s.risk_reward);
    for (const reason of s.downgrade_reasons ?? []) {
      if (reason) texts.push(reason);
    }
    for (const level of s.key_levels ?? []) {
      if (level.rationale) texts.push(level.rationale);
      if (level.evidence_label) texts.push(level.evidence_label);
    }
    if (s.sizing?.rationale) texts.push(s.sizing.rationale);
    if (s.sizing?.est_shares_range) texts.push(s.sizing.est_shares_range);
    for (const finding of s.findings ?? []) {
      if (finding.text) texts.push(finding.text);
      if (finding.evidence_label) texts.push(finding.evidence_label);
    }
    for (const counter of s.counter_evidence ?? []) {
      if (counter.text) texts.push(counter.text);
      if (counter.evidence_label) texts.push(counter.evidence_label);
    }
    for (const missing of s.missing_data ?? []) {
      if (missing) texts.push(missing);
    }
    for (const gap of s.gap_disclosures ?? []) {
      if (gap) texts.push(gap);
    }
  }
  if ('decision_packet' in result && result.decision_packet && typeof result.decision_packet === 'object') {
    const p = result.decision_packet;
    if (p.one_line_verdict) texts.push(p.one_line_verdict);
    if (p.invalidation) texts.push(p.invalidation);
    for (const reason of p.downgrade_reasons ?? []) {
      if (reason) texts.push(reason);
    }
    for (const level of p.key_levels ?? []) {
      if (level.rationale) texts.push(level.rationale);
    }
    if (p.sizing?.rationale) texts.push(p.sizing.rationale);
  }
  return texts;
}

const MULTI_WORD_ENGLISH_PROSE_RE = /[A-Za-z]{2,}\s+[A-Za-z]{2,}/;

export function needsReportTranslation(
  result: ResearchRoleResult | ResearchGraphResult | null | undefined,
  lang: Lang,
): boolean {
  const texts = collectProseFields(result);
  if (texts.length === 0) return false;
  if (lang === 'en') {
    return texts.some((item) => containsCjk(item));
  }
  // For zh-TW: translate only if there is multi-word English prose and no CJK prose yet.
  if (texts.some((item) => containsCjk(item))) return false;
  return texts.some((item) => MULTI_WORD_ENGLISH_PROSE_RE.test(item));
}

const MAX_TRANSLATED_RESEARCH_CACHE = 30;
const MAX_FAILED_TRANSLATION_KEYS = 100;
const translatedResearchCache = new Map<string, ResearchRoleResult | ResearchGraphResult>();
const inflightTranslations = new Map<string, Promise<ResearchRoleResult | ResearchGraphResult>>();
const failedTranslationKeys = new Set<string>();

subscribeSessionCacheClear(() => {
  translatedResearchCache.clear();
  inflightTranslations.clear();
  failedTranslationKeys.clear();
});

export interface TranslatedResearchState {
  result: ResearchRoleResult | ResearchGraphResult | null;
  translating: boolean;
  failed: boolean;
  retry: () => void;
}

function getOrTranslateResearchResult(
  jobId: string,
  lang: Lang,
  cacheKey: string,
): Promise<ResearchRoleResult | ResearchGraphResult> {
  const existing = inflightTranslations.get(cacheKey);
  if (existing) return existing;

  const startEpoch = getSessionCacheEpoch();
  const request = translateResearchJob(jobId, lang)
    .then((response) => {
      if (getSessionCacheEpoch() === startEpoch) {
        translatedResearchCache.delete(cacheKey);
        translatedResearchCache.set(cacheKey, response.result);
        while (translatedResearchCache.size > MAX_TRANSLATED_RESEARCH_CACHE) {
          const oldest = translatedResearchCache.keys().next().value;
          if (oldest === undefined) break;
          translatedResearchCache.delete(oldest);
        }
      }
      return response.result;
    })
    .finally(() => {
      if (inflightTranslations.get(cacheKey) === request) {
        inflightTranslations.delete(cacheKey);
      }
    });
  inflightTranslations.set(cacheKey, request);
  return request;
}

export function useTranslatedResearchResult(
  job: ResearchJobDetail | null,
  lang: Lang,
  enabled = true,
): TranslatedResearchState {
  const jobId = job?.job_id ?? '';
  const jobStatus = job?.status ?? '';
  const rawResult = job?.result ?? null;
  const cacheKey = jobId ? `${jobId}:${lang}` : '';

  const [translatedEntry, setTranslatedEntry] = useState<{
    key: string;
    result: ResearchRoleResult | ResearchGraphResult;
  } | null>(null);
  const [inflightKey, setInflightKey] = useState<string>('');
  const [failedKey, setFailedKey] = useState<string>('');
  const [retryNonce, setRetryNonce] = useState(0);

  useEffect(() => {
    return subscribeSessionCacheClear(() => {
      setTranslatedEntry(null);
      setInflightKey('');
      setFailedKey('');
    });
  }, []);

  const embeddedTranslation =
    job?.translations && Object.hasOwn(job.translations, lang)
      ? job.translations[lang]
      : undefined;

  const cachedResult =
    embeddedTranslation ??
    (cacheKey
      ? (translatedResearchCache.get(cacheKey) ??
        (translatedEntry?.key === cacheKey ? translatedEntry.result : undefined))
      : undefined);

  const isFailed = Boolean(
    cacheKey && !cachedResult && (failedKey === cacheKey || failedTranslationKeys.has(cacheKey)),
  );

  const shouldTranslate = Boolean(
    enabled &&
      jobId &&
      jobStatus === 'completed' &&
      rawResult &&
      !cachedResult &&
      !failedTranslationKeys.has(cacheKey) &&
      needsReportTranslation(rawResult, lang) &&
      csrfNonce(),
  );

  useEffect(() => {
    if (!shouldTranslate || !jobId || !cacheKey) return;
    let cancelled = false;
    const startEpoch = getSessionCacheEpoch();
    setInflightKey(cacheKey);
    setFailedKey((current) => (current === cacheKey ? '' : current));
    void getOrTranslateResearchResult(jobId, lang, cacheKey)
      .then((result) => {
        if (!cancelled && getSessionCacheEpoch() === startEpoch) {
          setTranslatedEntry({ key: cacheKey, result });
          setFailedKey((current) => (current === cacheKey ? '' : current));
        }
      })
      .catch(() => {
        if (!cancelled && getSessionCacheEpoch() === startEpoch) {
          failedTranslationKeys.add(cacheKey);
          setFailedKey(cacheKey);
          while (failedTranslationKeys.size > MAX_FAILED_TRANSLATION_KEYS) {
            const oldest = failedTranslationKeys.values().next().value;
            if (oldest === undefined) break;
            failedTranslationKeys.delete(oldest);
          }
        }
      })
      .finally(() => {
        if (!cancelled) {
          setInflightKey((current) => (current === cacheKey ? '' : current));
        }
      });
    return () => {
      cancelled = true;
      setInflightKey((current) => (current === cacheKey ? '' : current));
    };
  }, [shouldTranslate, jobId, lang, cacheKey, retryNonce]);

  const retry = () => {
    if (!cacheKey) return;
    failedTranslationKeys.delete(cacheKey);
    setFailedKey((current) => (current === cacheKey ? '' : current));
    setRetryNonce((value) => value + 1);
  };

  return {
    result: cachedResult ?? rawResult,
    translating: inflightKey === cacheKey && shouldTranslate,
    failed: isFailed && Boolean(enabled && rawResult && needsReportTranslation(rawResult, lang)),
    retry,
  };
}

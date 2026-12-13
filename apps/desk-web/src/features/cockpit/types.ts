import type { Lens, SessionMode, Timeframe, VpWindow } from '../../shared/transport/strategies';

export type { ChartDrawing } from '../chart/drawing-types';

export type ChartTimeframeMode = '1m' | Timeframe;

export type ChartLayerKey =
  | 'ma'
  | 'zones'
  | 'patterns'
  | 'rr'
  | 'avwap'
  | 'vpfr'
  | 'flow'
  | 'dtl';

export type OverlayLayerMap = Record<ChartLayerKey, boolean>;

export const DEFAULT_COCKPIT_LAYERS: OverlayLayerMap = {
  ma: true,
  zones: true,
  patterns: true,
  rr: true,
  avwap: false,
  vpfr: false,
  flow: false,
  dtl: false,
};

export interface TradePlanOverride {
  entry: number;
  stop: number;
  target: number;
  customized: boolean;
}

export interface TradePlanSizingHint {
  shares: number;
  maxLossUsd: number;
  riskPct: number;
}

export interface CustomPriceLine {
  id: string;
  price: number;
  label?: string;
  createdAt: number;
}

export interface NewsChartHighlight {
  day: string;
  title: string;
  publishedAt?: string;
}

export type CockpitTabId = 'checkup' | 'ai' | 'news' | 'sizing' | 'status';

export type ChartIndicatorId =
  | 'sma20'
  | 'ema10'
  | 'ema21'
  | 'sma50'
  | 'sma150'
  | 'sma200'
  | 'bollinger'
  | 'rs_line'
  | 'avwap'
  | 'rsi14'
  | 'macd'
  | 'stochastic';

export type PracticalRuleId =
  | 'jlaw.stage2.trend-template'
  | 'jlaw.vcp.contraction-pivot'
  | 'jlaw.entry.anti-chase-2pct'
  | 'jlaw.risk.8pct-hard-stop'
  | 'jlaw.risk.expectancy-2r'
  | 'jlaw.risk.progressive-exposure'
  | 'jlaw.regime.bear-sit-out'
  | 'jlaw.meta.ma-zone-layered-stop'
  | 'minervini.vcp.failure-reset-dryup'
  | 'qullamaggie.flag.20ma-tight-breakout'
  | 'traderlion.leadership.rs-line-accumulation'
  | 'uspa.avwap.institutional-cost'
  | 'uspa.orderflow.daily-proxy'
  | 'uspa.trap.failed-breakdown-bear-trap';

export type ViewPresetId = 'breakout' | 'pullback' | 'vpfr' | 'clean';

export interface ViewPresetDef {
  id: ViewPresetId;
  lens?: Lens;
  defaultQueryZh: string;
  defaultQueryEn: string;
  labelZh: string;
  labelEn: string;
  descriptionZh: string;
  descriptionEn: string;
  layers: OverlayLayerMap;
  indicators?: readonly ChartIndicatorId[];
  rules?: readonly PracticalRuleId[];
  recommendedSessionMode?: SessionMode;
  recommendedVpWindow?: VpWindow;
}

export const VIEW_PRESETS: readonly ViewPresetDef[] = [
  {
    id: 'breakout',
    lens: 'jlaw_vcp',
    labelZh: '波段突破',
    labelEn: 'Breakout',
    descriptionZh: 'VCP 收斂 + RS 藍點 + 買賣止損框',
    descriptionEn: 'VCP contraction + RS blue dots + R:R trade plan',
    defaultQueryZh: 'Stage 2 多頭且量縮突破樞紐，嚴守 +3% 禁追高與硬止損',
    defaultQueryEn: 'Stage 2 uptrend VCP pivot breakout with <=3% chase limit and hard stop',
    layers: {
      ma: true,
      zones: true,
      patterns: true,
      rr: true,
      avwap: false,
      vpfr: false,
      flow: false,
      dtl: true,
    },
    indicators: ['ema10', 'ema21', 'sma50', 'sma150', 'sma200', 'rs_line'],
    rules: [
      'jlaw.stage2.trend-template',
      'jlaw.vcp.contraction-pivot',
      'jlaw.entry.anti-chase-2pct',
      'jlaw.risk.8pct-hard-stop',
      'jlaw.risk.expectancy-2r',
      'qullamaggie.flag.20ma-tight-breakout',
      'traderlion.leadership.rs-line-accumulation',
    ],
  },
  {
    id: 'pullback',
    lens: 'jlaw_vcp',
    labelZh: '回測支撐',
    labelEn: 'Pullback',
    descriptionZh: '均線支撐 + Auto-AVWAP 機構平均成本 + U&R 收回',
    descriptionEn: 'MA support + Auto-AVWAP anchored cost + U&R reclaim',
    defaultQueryZh: '檢視回測 21EMA/50MA 與 AVWAP 支撐後的資金流收回訊號',
    defaultQueryEn: 'Check pullback to 21EMA/50MA and AVWAP support with order-flow reclaim',
    layers: {
      ma: true,
      zones: true,
      patterns: false,
      rr: true,
      avwap: true,
      vpfr: false,
      flow: true,
      dtl: false,
    },
    indicators: ['sma20', 'ema10', 'ema21', 'sma50', 'sma200', 'avwap'],
    rules: [
      'jlaw.stage2.trend-template',
      'jlaw.meta.ma-zone-layered-stop',
      'jlaw.risk.8pct-hard-stop',
      'jlaw.risk.progressive-exposure',
      'uspa.avwap.institutional-cost',
      'uspa.orderflow.daily-proxy',
      'uspa.trap.failed-breakdown-bear-trap',
    ],
  },
  {
    id: 'vpfr',
    lens: 'jlaw_vcp',
    labelZh: '籌碼壓力',
    labelEn: 'Volume Profile',
    descriptionZh: 'VPFR 籌碼密集區 / POC 支撐阻力帶',
    descriptionEn: 'VPFR volume profile / POC + support-resistance zones',
    defaultQueryZh: '比對滾動 60D/120D 籌碼密集區 HVN/LVN 與上方供給壓力帶',
    defaultQueryEn: 'Compare rolling 60D/120D HVN/LVN volume nodes and overhead supply zones',
    layers: {
      ma: true,
      zones: true,
      patterns: false,
      rr: false,
      avwap: true,
      vpfr: true,
      flow: false,
      dtl: false,
    },
    indicators: ['sma20', 'sma50', 'sma200', 'bollinger', 'avwap'],
    rules: [
      'jlaw.stage2.trend-template',
      'jlaw.risk.progressive-exposure',
      'jlaw.regime.bear-sit-out',
      'uspa.avwap.institutional-cost',
      'uspa.orderflow.daily-proxy',
      'uspa.trap.failed-breakdown-bear-trap',
    ],
    recommendedVpWindow: 60,
  },
  {
    id: 'clean',
    labelZh: '趨勢純看',
    labelEn: 'Pure Trend',
    descriptionZh: '純淨 K 線圖面（保留使用者自訂水平線）',
    descriptionEn: 'Clean candlestick view (preserves user custom lines)',
    defaultQueryZh: '切換純淨 K 線觀察裸 K 結構與自訂關鍵價位線',
    defaultQueryEn: 'Clean candlestick view with raw price structure and custom levels',
    layers: {
      ma: false,
      zones: false,
      patterns: false,
      rr: false,
      avwap: false,
      vpfr: false,
      flow: false,
      dtl: false,
    },
    indicators: [],
    rules: [],
  },
];

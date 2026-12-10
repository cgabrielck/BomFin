import type { ChartIndicatorId, ChartLayerKey, PracticalRuleId } from './types';

export interface PracticalRuleDef {
  id: PracticalRuleId;
  titleZh: string;
  titleEn: string;
  questionZh: string;
  questionEn: string;
  layers: ChartLayerKey[];
  indicators: ChartIndicatorId[];
  defaultSelected: boolean;
}

export type ChartIndicatorGroup = 'overlay' | 'subpane' | 'linked';

export interface ChartIndicatorDef {
  id: ChartIndicatorId;
  labelZh: string;
  labelEn: string;
  group: ChartIndicatorGroup;
  defaultSelected: boolean;
}

export const CHART_INDICATOR_CATALOG: readonly ChartIndicatorDef[] = [
  { id: 'sma20', labelZh: 'SMA 20（20 日均線）', labelEn: 'SMA 20', group: 'overlay', defaultSelected: true },
  { id: 'ema10', labelZh: 'EMA 10（10 日指數均線）', labelEn: 'EMA 10', group: 'overlay', defaultSelected: false },
  { id: 'ema21', labelZh: 'EMA 21（21 日指數均線）', labelEn: 'EMA 21', group: 'overlay', defaultSelected: false },
  { id: 'sma50', labelZh: 'SMA 50（50 日均線）', labelEn: 'SMA 50', group: 'overlay', defaultSelected: true },
  { id: 'sma150', labelZh: 'SMA 150（150 日均線）', labelEn: 'SMA 150', group: 'overlay', defaultSelected: false },
  { id: 'sma200', labelZh: 'SMA 200（200 日均線）', labelEn: 'SMA 200', group: 'overlay', defaultSelected: true },
  { id: 'bollinger', labelZh: '布林通道 (20, 2)', labelEn: 'Bollinger Bands (20, 2)', group: 'overlay', defaultSelected: true },
  { id: 'rs_line', labelZh: 'RS 相對強弱線 (vs SPY)', labelEn: 'RS Line (vs SPY)', group: 'linked', defaultSelected: false },
  { id: 'avwap', labelZh: 'Auto-AVWAP 機構成本線', labelEn: 'Auto-AVWAP Cost', group: 'linked', defaultSelected: false },
  { id: 'rsi14', labelZh: 'RSI 14', labelEn: 'RSI 14', group: 'subpane', defaultSelected: false },
  { id: 'macd', labelZh: 'MACD 12/26/9', labelEn: 'MACD 12/26/9', group: 'subpane', defaultSelected: false },
  { id: 'stochastic', labelZh: '隨機指標 14/3', labelEn: 'Stochastic 14/3', group: 'subpane', defaultSelected: false },
];

export const PRACTICAL_RULE_CATALOG: readonly PracticalRuleDef[] = [
  {
    id: 'jlaw.stage2.trend-template',
    titleZh: 'Stage 2 趨勢樣板（8 項檢核）',
    titleEn: 'Stage 2 Trend Template (8 Checks)',
    questionZh: '50/150/200 日線是否呈多頭排列、200MA 上升，且處於 52 週強勢區並勝過 SPY？',
    questionEn: 'Are 50/150/200 SMAs bullishly aligned with a rising 200 SMA, strong 52W placement, and positive RS?',
    layers: ['ma'],
    indicators: ['sma50', 'sma150', 'sma200', 'rs_line'],
    defaultSelected: true,
  },
  {
    id: 'jlaw.vcp.contraction-pivot',
    titleZh: 'VCP 逐次收斂與 Pivot 買點',
    titleEn: 'VCP Contraction & Pivot Breakout',
    questionZh: '右側波動是否逐次收斂至少 2 段，並已定義明確 Pivot 樞紐突破上緣？',
    questionEn: 'Has volatility contracted across >= 2 progressive legs with a defined Pivot breakout level?',
    layers: ['patterns', 'dtl'],
    indicators: ['ema21', 'sma50'],
    defaultSelected: true,
  },
  {
    id: 'jlaw.entry.anti-chase-2pct',
    titleZh: '距 Pivot 2–3% 禁追高檢核',
    titleEn: '2–3% Pivot Anti-Chase Limit',
    questionZh: '現價距離 Pivot 買點是否維持在 +2%～+3% 禁追高區間內？',
    questionEn: 'Is current price within the +2% to +3% anti-chase band above the Pivot?',
    layers: ['zones', 'rr'],
    indicators: ['ema10', 'ema21'],
    defaultSelected: true,
  },
  {
    id: 'jlaw.risk.8pct-hard-stop',
    titleZh: '8% 個股結構硬止損檢核',
    titleEn: '8% Structural Hard Stop Cap',
    questionZh: '入場價至結構硬止損的風險距離是否控制於 8% 上限內？',
    questionEn: 'Is the distance from planned entry to structural hard stop within the 8% maximum limit?',
    layers: ['rr', 'zones'],
    indicators: ['ema21', 'sma50'],
    defaultSelected: true,
  },
  {
    id: 'jlaw.risk.expectancy-2r',
    titleZh: '2R 入場門檻與正期望值',
    titleEn: '2R Entry Gate & Positive Expectancy',
    questionZh: '依入場、止損與目標價估算，剩餘盈虧比空間是否達到至少 2R？',
    questionEn: 'Does the trade plan offer at least 2R reward-to-risk before entry?',
    layers: ['rr'],
    indicators: [],
    defaultSelected: false,
  },
  {
    id: 'jlaw.risk.progressive-exposure',
    titleZh: '以利潤墊推進漸進曝險',
    titleEn: 'Progressive Exposure & Breadth Cap',
    questionZh: '大盤市寬體制與目前總曝險是否符合漸進式曝險上限？',
    questionEn: 'Do the market breadth regime and current portfolio exposure fit the progressive exposure cap?',
    layers: ['ma', 'rr'],
    indicators: ['sma50', 'sma200'],
    defaultSelected: true,
  },
  {
    id: 'jlaw.regime.bear-sit-out',
    titleZh: '熊市保留現金與觀望紀律',
    titleEn: 'Bear Regime Cash Sit-Out',
    questionZh: '當 SPY 跌破 200 日線或大盤轉保留現金時，是否維持觀望不盲目搶反彈？',
    questionEn: 'When SPY is below 200 SMA or breadth signals cash preservation, are you sitting out rebound traps?',
    layers: ['ma'],
    indicators: ['sma200', 'rs_line'],
    defaultSelected: false,
  },
  {
    id: 'jlaw.meta.ma-zone-layered-stop',
    titleZh: 'SMA + EMA 雙層均線支撐與外緣止損',
    titleEn: 'SMA + EMA Layered Zone & Outer Stop',
    questionZh: '價格是否守住 10/20/21/50 均線緩衝區，且止損位於整個支撐區外側？',
    questionEn: 'Is price holding the 10/20/21/50 MA zone with the stop placed outside the entire zone?',
    layers: ['ma', 'zones'],
    indicators: ['sma20', 'ema10', 'ema21', 'sma50'],
    defaultSelected: false,
  },
  {
    id: 'minervini.vcp.failure-reset-dryup',
    titleZh: 'Minervini 失敗重置與右側量縮乾涸',
    titleEn: 'Minervini Failure Reset & Volume Dry-Up',
    questionZh: '右側整理是否仍處 52 週高 25% 內並伴隨極致縮量（未破基底低點）？',
    questionEn: 'Is the right side tightening within 25% of 52W high with drying volume and intact lows?',
    layers: ['patterns', 'zones'],
    indicators: ['sma50', 'sma150', 'sma200'],
    defaultSelected: false,
  },
  {
    id: 'qullamaggie.flag.20ma-tight-breakout',
    titleZh: 'Qullamaggie 沿 20MA 緊縮旗形突破',
    titleEn: 'Qullamaggie 20MA Tight Flag Breakout',
    questionZh: '強勢股是否沿上升 20 日均線／10–21EMA 緊縮橫盤，準備放量突破旗形？',
    questionEn: 'Is the leader tightening along rising 20 SMA / 10–21 EMA in a flag setup ready for breakout?',
    layers: ['ma', 'patterns'],
    indicators: ['sma20', 'ema10', 'ema21'],
    defaultSelected: false,
  },
  {
    id: 'traderlion.leadership.rs-line-accumulation',
    titleZh: 'TraderLion RS 領先創高與吸籌足跡',
    titleEn: 'TraderLion RS Leadership & Accumulation',
    questionZh: '相對強弱線（RS）是否領先或強於 SPY，並伴隨機構吸籌量能？',
    questionEn: 'Is the RS line outperforming SPY (or flashing blue dots) with accumulation volume?',
    layers: ['patterns', 'flow'],
    indicators: ['rs_line', 'sma50'],
    defaultSelected: false,
  },
  {
    id: 'uspa.avwap.institutional-cost',
    titleZh: 'Auto-AVWAP 機構平均成本線',
    titleEn: 'Auto-AVWAP Institutional Cost Anchor',
    questionZh: '現價是否站穩於近期確認轉折錨點計算的機構平均成本（AVWAP）之上？',
    questionEn: 'Is price holding above the institutional Anchored VWAP from the confirmed swing anchor?',
    layers: ['avwap', 'zones'],
    indicators: ['avwap'],
    defaultSelected: true,
  },
  {
    id: 'uspa.orderflow.daily-proxy',
    titleZh: '日線資金流代理（PP / U/D / CLV）',
    titleEn: 'Daily Order-Flow Proxy (PP / U/D / CLV)',
    questionZh: '是否出現 Pocket Pivot、U/D 量比大於 1 或日內高收盤位置（CLV）？',
    questionEn: 'Do daily proxies show accumulation (Pocket Pivot, U/D volume > 1, or strong CLV)?',
    layers: ['flow'],
    indicators: ['ema21', 'sma50'],
    defaultSelected: false,
  },
  {
    id: 'uspa.trap.failed-breakdown-bear-trap',
    titleZh: '失敗跌破與 U&R 空頭陷阱收回',
    titleEn: 'Failed Breakdown & U&R Bear Trap Reclaim',
    questionZh: '假跌破前低或均線後，是否迅速於日線收回（Undercut & Rally）？',
    questionEn: 'After undercutting support or MAs, did price swiftly reclaim via Undercut & Rally?',
    layers: ['flow', 'zones', 'avwap'],
    indicators: ['avwap', 'sma50'],
    defaultSelected: false,
  },
];

export const DEFAULT_SELECTED_INDICATORS: readonly ChartIndicatorId[] = [
  'sma20',
  'sma50',
  'sma200',
  'bollinger',
];

export const DEFAULT_SELECTED_RULES: readonly PracticalRuleId[] = [
  'jlaw.stage2.trend-template',
  'jlaw.vcp.contraction-pivot',
  'jlaw.entry.anti-chase-2pct',
  'jlaw.risk.8pct-hard-stop',
  'jlaw.risk.progressive-exposure',
  'uspa.avwap.institutional-cost',
];

export const CHART_INDICATOR_BY_ID: Readonly<Record<ChartIndicatorId, ChartIndicatorDef>> =
  Object.fromEntries(CHART_INDICATOR_CATALOG.map((item) => [item.id, item])) as Record<
    ChartIndicatorId,
    ChartIndicatorDef
  >;

export const PRACTICAL_RULE_BY_ID: Readonly<Record<PracticalRuleId, PracticalRuleDef>> =
  Object.fromEntries(PRACTICAL_RULE_CATALOG.map((item) => [item.id, item])) as Record<
    PracticalRuleId,
    PracticalRuleDef
  >;

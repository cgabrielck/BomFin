import type { IndicatorCatalog, IndicatorCategoryId } from './backtestsClient';

export type Bilingual = readonly [string, string];

export const categoryLabels: Record<IndicatorCategoryId, Bilingual> = {
  trend: ['趨勢與均線', 'Trend & MAs'],
  momentum: ['動能與震盪', 'Momentum & Oscillators'],
  volatility: ['波動與價格通道', 'Volatility & Channels'],
  volume: ['成交量與資金流', 'Volume & Money Flow'],
  market: ['大盤與相對強弱', 'Market & Relative Strength'],
};

const trend: Record<string, Bilingual> = {
  macd: ['趨勢快慢線差', 'MACD line'],
  macd_signal: ['趨勢訊號線', 'MACD signal'],
  macd_hist: ['趨勢強度柱', 'MACD histogram'],
  adx: ['趨勢強度', 'Trend strength'],
  plus_di: ['向上力道', 'Positive directional movement'],
  minus_di: ['向下力道', 'Negative directional movement'],
  supertrend: ['趨勢追蹤線', 'Supertrend'],
  ema8: ['8 日加權均線', '8-day EMA'],
  ema50: ['50 日加權均線', '50-day EMA'],
  sma10: ['10 日均線', '10-day SMA'],
  sma20: ['20 日均線', '20-day SMA'],
};

const momentum: Record<string, Bilingual> = {
  rsi14: ['14 日漲跌強度', '14-day RSI'],
  stoch_k: ['價格區間位置', 'Stochastic %K'],
  stoch_d: ['平滑價格區間位置', 'Stochastic %D'],
  roc: ['價格變動幅度', 'Rate of change'],
  williams_r: ['離區間高點的距離', 'Williams %R'],
};

const volatility: Record<string, Bilingual> = {
  bb_upper: ['波動通道上緣', 'Upper Bollinger band'],
  bb_mid: ['波動通道中線', 'Middle Bollinger band'],
  bb_lower: ['波動通道下緣', 'Lower Bollinger band'],
  bb_width: ['波動通道寬度', 'Bollinger bandwidth'],
  keltner_upper: ['日均波幅通道上緣', 'Upper Keltner channel'],
  keltner_lower: ['日均波幅通道下緣', 'Lower Keltner channel'],
  atr_pct: ['近期平均真實波幅比率', 'Average true range percentage'],
  adr_pct: ['近期平均日內波幅比率', 'Average daily range percentage'],
  pct_from_52w_high: ['離一年高點的幅度', 'Distance from 52-week high'],
};

const volume: Record<string, Bilingual> = {
  obv: ['累計漲跌成交量', 'On-balance volume'],
  mfi: ['成交量加權漲跌強度', 'Money flow index'],
  cmf: ['近期資金流向', 'Chaikin money flow'],
  dollar_volume_20: ['20 日平均成交金額', '20-day average dollar volume'],
};

const market: Record<string, Bilingual> = {
  spy_sma50: ['美股大盤 50 日均線', 'SPY 50-day SMA'],
  qqq_close: ['那斯達克大型股收盤價', 'QQQ close'],
  qqq_sma50: ['那斯達克大型股 50 日均線', 'QQQ 50-day SMA'],
  rs_percentile: ['相對強弱排名', 'Relative strength percentile'],
};

const base: Record<string, Bilingual> = {
  open: ['開盤價', 'Opening price'],
  high: ['最高價', 'High'],
  low: ['最低價', 'Low'],
  close: ['收盤價', 'Closing price'],
  volume: ['成交量', 'Volume'],
  atr14: ['14 日平均真實波幅', '14-day average true range'],
  ema10: ['10 日加權均線', '10-day EMA'],
  ema21: ['21 日加權均線', '21-day EMA'],
  sma50: ['50 日均線', '50-day SMA'],
  sma150: ['150 日均線', '150-day SMA'],
  sma200: ['200 日均線', '200-day SMA'],
  spy_close: ['美股大盤收盤價', 'SPY close'],
  spy_sma200: ['美股大盤 200 日均線', 'SPY 200-day SMA'],
  rsi2: ['2 日漲跌強度', '2-day RSI'],
  volume_ratio_50: ['成交量相對於 50 日平均的比率', 'Volume relative to its 50-day average'],
};

export const baseIndicators = Object.keys(base);
export const indicatorLabels = { ...base, ...trend, ...momentum, ...volatility, ...volume, ...market };
const groups = { trend, momentum, volatility, volume, market };

export const fallbackIndicators: IndicatorCatalog = {
  categories: (Object.keys(groups) as IndicatorCategoryId[]).map((id) => ({
    id,
    label: categoryLabels[id][0],
    indicators: Object.entries(groups[id]).map(([key, label]) => ({ id: key, label: label[0] })),
  })),
  oscillator_group: {
    indicator_ids: Object.keys(momentum),
    warn_above: 2,
    warning: '同時選用三個以上震盪指標，可能重複衡量同一段漲跌。',
  },
  holdout_cutoff: '2025-11-18',
};

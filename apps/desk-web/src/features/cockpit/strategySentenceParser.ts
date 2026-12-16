import { CHART_INDICATOR_BY_ID, PRACTICAL_RULE_BY_ID } from './strategyCatalog';
import type { ChartIndicatorId, ChartLayerKey, OverlayLayerMap, PracticalRuleId } from './types';

export interface ParsedStrategyResult {
  matched: boolean;
  isClean: boolean;
  layers: Partial<OverlayLayerMap>;
  indicators?: ChartIndicatorId[];
  rules?: PracticalRuleId[];
  summaryZh: string;
  summaryEn: string;
}

const CLEAN_PATTERN = /(?:純淨|纯净|清空|全關|全关|裸\s*k|\b(?:clean|clear|naked|none)\b)/i;

const LAYER_NAME_ZH: Record<ChartLayerKey, string> = {
  ma: '均線 MA',
  zones: '支撐阻力帶',
  patterns: 'VCP / RS',
  rr: '盈虧比 R:R',
  avwap: 'AVWAP',
  vpfr: 'VPFR 籌碼',
  flow: '資金流代理',
  dtl: 'DTL 趨勢線',
};

const LAYER_NAME_EN: Record<ChartLayerKey, string> = {
  ma: 'MA',
  zones: 'S/R Zones',
  patterns: 'VCP / RS',
  rr: 'R:R Box',
  avwap: 'AVWAP',
  vpfr: 'VPFR',
  flow: 'Order Flow',
  dtl: 'DTL',
};

function addUnique<T>(list: T[], items: readonly T[]): void {
  for (const item of items) {
    if (!list.includes(item)) list.push(item);
  }
}

export function parseStrategySentence(raw: string): ParsedStrategyResult {
  const normalized = raw.normalize('NFKC').trim().toLowerCase();
  if (!normalized) {
    return {
      matched: false,
      isClean: false,
      layers: {},
      summaryZh: '請輸入策略條件或指標關鍵字（例如：Stage 2、VCP、AVWAP、VPFR、20MA、RSI、MACD）。',
      summaryEn: 'Enter strategy conditions or indicators (e.g. Stage 2, VCP, AVWAP, VPFR, SMA20, RSI, MACD).',
    };
  }

  if (CLEAN_PATTERN.test(normalized)) {
    return {
      matched: true,
      isClean: true,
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
      summaryZh: '已切換為純淨裸 K 圖面（清空指標與疊層，保留自訂價位線）。',
      summaryEn: 'Switched to clean candlestick view (overlays & indicators cleared; custom lines preserved).',
    };
  }

  const layers: Partial<OverlayLayerMap> = {};
  const indicators: ChartIndicatorId[] = [];
  const rules: PracticalRuleId[] = [];

  const addIndicator = (...ids: ChartIndicatorId[]) => addUnique(indicators, ids);
  const addRule = (...ids: PracticalRuleId[]) => addUnique(rules, ids);

  // 1. Moving Averages & Bollinger Bands
  let anyMaOrBand = false;
  if (/(?:sma\s*20\b|\bma\s*20\b|(?<!\d)20\s*(?:ma|sma|日)|月線|月线)/.test(normalized)) {
    addIndicator('sma20');
    anyMaOrBand = true;
  }
  if (/(?:ema\s*10\b|(?<!\d)10\s*(?:ema|日))/.test(normalized)) {
    addIndicator('ema10');
    anyMaOrBand = true;
  }
  if (/(?:ema\s*21\b|(?<!\d)21\s*(?:ema|日)|ema\s*20\b|(?<!\d)20\s*ema)/.test(normalized)) {
    addIndicator('ema21');
    anyMaOrBand = true;
  }
  if (/(?:sma\s*50\b|\bma\s*50\b|(?<!\d)50\s*(?:ma|sma|日)|季線|季线)/.test(normalized)) {
    addIndicator('sma50');
    anyMaOrBand = true;
  }
  if (/(?:sma\s*150\b|\bma\s*150\b|(?<!\d)150\s*(?:ma|sma|日)|30\s*[週周])/.test(normalized)) {
    addIndicator('sma150');
    anyMaOrBand = true;
  }
  if (/(?:sma\s*200\b|\bma\s*200\b|(?<!\d)200\s*(?:ma|sma|日)|年線|年线)/.test(normalized)) {
    addIndicator('sma200');
    anyMaOrBand = true;
  }
  if (/(?:布林|bollinger|\bbb\b)/.test(normalized)) {
    addIndicator('bollinger');
    anyMaOrBand = true;
  }
  if (/(?:均線|均线|moving\s*average)/.test(normalized)) {
    anyMaOrBand = true;
  }
  if (anyMaOrBand) {
    layers.ma = true;
  }

  // 2. Subpane Oscillators
  if (/(?:\brsi(?:\s*14|\s*2)?\b|相對強弱指標|相对强弱指标)/.test(normalized)) {
    addIndicator('rsi14');
  }
  if (/\bmacd\b/.test(normalized)) {
    addIndicator('macd');
  }
  if (/(?:隨機|随机|stochastic|\bkd\b)/.test(normalized)) {
    addIndicator('stochastic');
  }

  // 3. Stage 2 & Trend Template
  if (/(?:stage\s*2|第二階段|第二阶段|趨勢樣板|趋势模板|trend\s*template|多頭排列|多头排列|\buptrend\b)/.test(normalized)) {
    layers.ma = true;
    addIndicator('sma50', 'sma150', 'sma200');
    addRule('jlaw.stage2.trend-template');
  }

  // 4. VCP / Pivot / Breakout / Failure Reset / Tight Flag
  if (/(?:\bvcp\b|收斂|收敛|收縮|收缩|量縮|量缩|dry[-\s]*up|樞紐|枢纽|\bpivot\b)/.test(normalized)) {
    layers.patterns = true;
    layers.zones = true;
    layers.ma = true;
    addIndicator('ema21', 'sma50');
    addRule('jlaw.vcp.contraction-pivot');
  }
  if (/(?:失敗重置|失败重置|極致量縮|极致量缩|minervini|failure\s*reset|dry[-\s]*up)/.test(normalized)) {
    layers.patterns = true;
    layers.zones = true;
    addIndicator('sma50', 'sma150', 'sma200');
    addRule('minervini.vcp.failure-reset-dryup');
  }
  if (/(?:旗形|高窄|\bflag\b|qullamaggie|tight\s*breakout)/.test(normalized)) {
    layers.patterns = true;
    layers.ma = true;
    addIndicator('sma20', 'ema10', 'ema21');
    addRule('qullamaggie.flag.20ma-tight-breakout');
  }
  if (/(?:突破|breakout)/.test(normalized)) {
    layers.patterns = true;
    layers.zones = true;
    layers.dtl = true;
    layers.rr = true;
    addRule('jlaw.vcp.contraction-pivot');
  }

  // 5. Anti-Chase (+2% / +3%)
  if (/(?:禁追高|追高|anti[-\s]*chase|chase\s*limit|(?<!\d)[23]\s*%)/.test(normalized)) {
    layers.zones = true;
    layers.rr = true;
    addRule('jlaw.entry.anti-chase-2pct');
  }

  // 6. RS Line & Leadership Accumulation
  if (/(?:\brs\b|rs\s*線|rs\s*线|rs\s*line|藍點|蓝点|blue\s*dot|relative\s*strength|traderlion|吸籌|吸筹|leadership)/.test(normalized)) {
    layers.patterns = true;
    addIndicator('rs_line');
    addRule('traderlion.leadership.rs-line-accumulation');
  }

  // 7. Pullback / S-R Zones / Layered MA Stop
  if (/(?:回測|回测|回檔|回档|拉回|支撐|支撑|阻力|壓力|压力|pullback|support|resistance|s\/r|\bzones?\b|雙層|双层|緩衝|缓冲|layered)/.test(normalized)) {
    layers.zones = true;
    layers.ma = true;
    addIndicator('sma20', 'ema10', 'ema21', 'sma50');
    addRule('jlaw.meta.ma-zone-layered-stop');
  }

  // 8. 8% Hard Stop & 2R/3R Expectancy
  if (/(?:硬止損|硬停損|硬停损|hard\s*stop|stop\s*loss|止損|停損|停损|(?<!\d)8\s*%)/.test(normalized)) {
    layers.rr = true;
    layers.zones = true;
    addRule('jlaw.risk.8pct-hard-stop');
  }
  if (/(?:\b[23]\s*r\b|盈虧|盈亏|風報|风报|期望值|expectancy|risk[-\s/]*reward|r:r|\brr\b|買賣.*框|买卖.*框)/.test(normalized)) {
    layers.rr = true;
    addRule('jlaw.risk.expectancy-2r', 'jlaw.risk.8pct-hard-stop');
  }

  // 9. Progressive Exposure & Bear Sit-Out
  if (/(?:大盤|大盘|廣度|广度|市寬|市宽|\bspy\b|熊市|保留現金|保留现金|漸進|渐进|曝險|曝险|breadth|regime|\bbear\b|progressive|cash\s*preservation|sit[-\s]*out)/.test(normalized)) {
    layers.ma = true;
    layers.rr = true;
    addIndicator('sma50', 'sma200');
    addRule('jlaw.risk.progressive-exposure', 'jlaw.regime.bear-sit-out');
  }

  // 10. AVWAP
  if (/(?:avwap|vwap|錨定|锚定|機構成本|机构成本|institutional\s*cost)/.test(normalized)) {
    layers.avwap = true;
    layers.zones = true;
    addIndicator('avwap');
    addRule('uspa.avwap.institutional-cost');
  }

  // 11. VPFR / HVN / LVN / POC
  if (/(?:vpfr|籌碼|筹码|volume\s*profile|\bpoc\b|\bhvn\b|\blvn\b|供給|供给|supply|密集區|密集区)/.test(normalized)) {
    layers.vpfr = true;
    layers.zones = true;
  }

  // 12. Order Flow (PP / U-D / CLV)
  if (/(?:資金流|资金流|order[-\s]*flow|pocket\s*pivot|\bpp\b|u\/d|up\/down|\bclv\b|量價|量价)/.test(normalized)) {
    layers.flow = true;
    addRule('uspa.orderflow.daily-proxy');
  }

  // 13. U&R / Bear Trap / Failed Breakdown
  if (/(?:u\s*&\s*r|undercut|reclaim|收回|洗盤|洗盘|空頭陷阱|空头陷阱|假跌破|bear\s*trap|failed\s*breakdown)/.test(normalized)) {
    layers.flow = true;
    layers.zones = true;
    addRule('uspa.trap.failed-breakdown-bear-trap');
  }

  // 14. DTL / Trendline
  if (/(?:\bdtl\b|下降趨勢線|下降趋势线|趨勢線|趋势线|trendline)/.test(normalized)) {
    layers.dtl = true;
    layers.patterns = true;
  }

  const activeLayerKeys = (Object.keys(layers) as ChartLayerKey[]).filter((k) => layers[k] === true);
  const matched = activeLayerKeys.length > 0 || indicators.length > 0 || rules.length > 0;

  if (!matched) {
    return {
      matched: false,
      isClean: false,
      layers: {},
      summaryZh: '未辨識到已知策略或指標關鍵字，可試試：VCP、Stage 2、AVWAP、VPFR、20MA、RSI、MACD、2R、清空。',
      summaryEn: 'No recognized strategy or indicator keywords found. Try: VCP, Stage 2, AVWAP, VPFR, SMA20, RSI, MACD, 2R, or clean.',
    };
  }

  const zhParts: string[] = [];
  const enParts: string[] = [];
  if (activeLayerKeys.length > 0) {
    zhParts.push(`圖層：${activeLayerKeys.map((k) => LAYER_NAME_ZH[k]).join('、')}`);
    enParts.push(`Layers: ${activeLayerKeys.map((k) => LAYER_NAME_EN[k]).join(', ')}`);
  }
  if (indicators.length > 0) {
    zhParts.push(`指標：${indicators.map((id) => CHART_INDICATOR_BY_ID[id].labelZh.split('（')[0]).join('、')}`);
    enParts.push(`Indicators: ${indicators.map((id) => CHART_INDICATOR_BY_ID[id].labelEn).join(', ')}`);
  }
  if (rules.length > 0) {
    zhParts.push(`規則 ${rules.length} 項（${rules.slice(0, 2).map((id) => PRACTICAL_RULE_BY_ID[id].titleZh.split('（')[0]).join('、')}${rules.length > 2 ? ' 等' : ''}）`);
    enParts.push(`${rules.length} rule(s) (${rules.slice(0, 2).map((id) => PRACTICAL_RULE_BY_ID[id].titleEn).join(', ')}${rules.length > 2 ? ', ...' : ''})`);
  }

  return {
    matched: true,
    isClean: false,
    layers,
    ...(indicators.length > 0 ? { indicators } : {}),
    ...(rules.length > 0 ? { rules } : {}),
    summaryZh: `已套用條件 — ${zhParts.join(' · ')}`,
    summaryEn: `Applied — ${enParts.join(' · ')}`,
  };
}

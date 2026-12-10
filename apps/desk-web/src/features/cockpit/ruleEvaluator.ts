import type { DeskView } from '../../shared/transport/desk';
import type { EarningsResponse } from '../../shared/transport/news';
import type {
  ChartAnnotationsResponse,
  ChartOverlays,
  MarketBreadthResponse,
  SwingWeeklyBar,
} from '../../shared/transport/strategies';
import { hasChartOverlays, parseFiniteDecimal } from '../chart/jlaw-primitives';
import { PRACTICAL_RULE_BY_ID, PRACTICAL_RULE_CATALOG } from './strategyCatalog';
import type { ChartIndicatorId, ChartLayerKey, PracticalRuleId, TradePlanOverride } from './types';

export type RuleEvalStatus = 'pass' | 'warn' | 'fail' | 'missing';

export interface PracticalRuleEvaluation {
  id: PracticalRuleId;
  status: RuleEvalStatus;
  metric: string;
  detailZh: string;
  detailEn: string;
  layers: ChartLayerKey[];
  indicators: ChartIndicatorId[];
}

export interface RuleEvaluatorInput {
  paired: boolean;
  structureSource: ChartAnnotationsResponse | null;
  weeklySwingData?: ChartAnnotationsResponse | null;
  marketBreadth: MarketBreadthResponse | null;
  account?: DeskView | null;
  tradePlan?: TradePlanOverride | null;
  earnings?: EarningsResponse | null;
  dailyLoading?: boolean;
  weeklyLoading?: boolean;
}

function latestSeriesNumber(overlays: ChartOverlays | null, key: keyof ChartOverlays['series']): number | null {
  const points = overlays?.series?.[key];
  if (!points || points.length === 0) return null;
  for (let i = points.length - 1; i >= 0; i--) {
    const val = parseFiniteDecimal(points[i]?.value);
    if (val !== null) return val;
  }
  return null;
}

function simpleMovingAverageClose(bars: ChartAnnotationsResponse['bars'], windowSize: number): number | null {
  if (bars.length < windowSize) return null;
  let sum = 0;
  for (let i = bars.length - windowSize; i < bars.length; i++) {
    const close = parseFiniteDecimal(bars[i]?.close);
    if (close === null) return null;
    sum += close;
  }
  return sum / windowSize;
}

function lastVolumeRatio(bars: ChartAnnotationsResponse['bars'], lookback = 20): number | null {
  if (bars.length < lookback + 1) return null;
  const lastVol = parseFiniteDecimal(bars[bars.length - 1]?.volume);
  if (lastVol === null) return null;
  let sum = 0;
  let count = 0;
  for (let i = bars.length - 1 - lookback; i < bars.length - 1; i++) {
    const v = parseFiniteDecimal(bars[i]?.volume);
    if (v !== null && v > 0) {
      sum += v;
      count++;
    }
  }
  if (count === 0 || sum <= 0) return null;
  return lastVol / (sum / count);
}

function accountGrossExposurePct(account: DeskView | null | undefined): number | null {
  if (!account) return null;
  const observation = account.broker_observation?.observation;
  const directEquity = account.account?.equity.currency === 'USD'
    ? parseFiniteDecimal(account.account.equity.amount)
    : null;
  const observedEquity = observation?.account.currency === 'USD'
    ? parseFiniteDecimal(observation.account.equity)
    : null;
  const equity = (directEquity !== null && directEquity > 0)
    ? directEquity
    : (observedEquity !== null && observedEquity > 0)
      ? observedEquity
      : null;
  if (equity === null) return null;
  let gross = parseFiniteDecimal(account.gross_exposure);
  if (gross === null && observation?.complete && observation.account.currency === 'USD') {
    const values = observation.positions.map((pos) => parseFiniteDecimal(pos.market_value));
    if (values.every((val) => val !== null)) {
      gross = values.reduce((acc, val) => acc + Math.abs(val), 0);
    }
  }
  return gross !== null && gross >= 0 ? (gross / equity) * 100 : null;
}

function makeEval(
  id: PracticalRuleId,
  status: RuleEvalStatus,
  metric: string,
  detailZh: string,
  detailEn: string,
): PracticalRuleEvaluation {
  const def = PRACTICAL_RULE_BY_ID[id];
  return {
    id,
    status,
    metric,
    detailZh,
    detailEn,
    layers: [...def.layers],
    indicators: [...def.indicators],
  };
}

function noStructureReason(
  source: ChartAnnotationsResponse | null,
  dailyLoading?: boolean,
): { zh: string; en: string } {
  if (dailyLoading && !source) {
    return {
      zh: '正在背景載入日線波段結構…',
      en: 'Loading daily swing structure in background…',
    };
  }
  if (source?.lens === 'none') {
    return {
      zh: '目前為純淨 K 線模式，請切換至策略預設以計算結構。',
      en: 'Clean chart mode active; select a strategy preset to evaluate swing structure.',
    };
  }
  const barCount = source?.bars?.length ?? 0;
  if (barCount > 0 && barCount < 200) {
    return {
      zh: `僅載入 ${barCount} 個交易日（完整評估需 >= 200 個交易日）。`,
      en: `Only ${barCount} daily sessions loaded (>= 200 sessions needed for full template).`,
    };
  }
  return {
    zh: '尚未取得日線波段結構資料。',
    en: 'Daily swing structure data unavailable.',
  };
}

export function evaluatePracticalRule(
  id: PracticalRuleId,
  input: RuleEvaluatorInput,
): PracticalRuleEvaluation {
  const {
    paired,
    structureSource,
    weeklySwingData,
    marketBreadth,
    account,
    tradePlan,
    earnings,
    dailyLoading,
  } = input;

  if (!paired) {
    return makeEval(id, 'missing', '—', '配對連線後即可進行實戰規則檢核。', 'Pair your session to evaluate practical rules.');
  }

  const active = structureSource?.active_structure ?? null;
  const jlaw = active?.jlaw ?? null;
  const weekly: SwingWeeklyBar | null = weeklySwingData?.active_structure?.weekly ?? active?.weekly ?? null;
  const bars = structureSource?.bars ?? [];
  const latestBar = bars.length > 0 ? bars[bars.length - 1] : null;
  const latestClose = parseFiniteDecimal(latestBar?.close);
  const overlays = hasChartOverlays(structureSource?.overlays) ? structureSource.overlays : null;
  const spyBreadth = marketBreadth?.track_a.SPY?.above_sma200;
  const spyBelow = active?.spy_regime?.below_sma_200 ?? (spyBreadth == null ? null : !spyBreadth);
  const missingStruct = noStructureReason(structureSource, dailyLoading);

  switch (id) {
    case 'jlaw.stage2.trend-template': {
      if (!jlaw) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const { checks, pass, points } = jlaw.stage2;
      const values = Object.values(checks);
      const known = values.filter((v) => v != null).length;
      const weeklyNoteZh = weekly?.stage ? `（週線 Stage ${weekly.stage}）` : '';
      const weeklyNoteEn = weekly?.stage ? ` (Weekly Stage ${weekly.stage})` : '';
      if (known < 8) {
        const status: RuleEvalStatus = points >= 6 ? 'warn' : values.some((v) => v === false) && points < 5 ? 'fail' : 'missing';
        return makeEval(
          id,
          status,
          `${points}/8`,
          `目前達成 ${points}/8 項，尚有 ${8 - known} 項因歷史不足（< 200 日或缺少基準）未確認${weeklyNoteZh}。`,
          `${points}/8 met; ${8 - known} check(s) unconfirmed (< 200 sessions or missing benchmark)${weeklyNoteEn}.`,
        );
      }
      if (pass) {
        return makeEval(
          id,
          'pass',
          '8/8',
          `8 項 Stage 2 均線排列與 52 週強勢條件全數達標${weeklyNoteZh}。`,
          `All 8 Stage 2 MA alignment and 52-week strength criteria met${weeklyNoteEn}.`,
        );
      }
      return makeEval(
        id,
        points >= 5 ? 'warn' : 'fail',
        `${points}/8`,
        `達成 ${points}/8 項 Stage 2 條件；部分均線排列或相對強度尚未到位${weeklyNoteZh}。`,
        `${points}/8 Stage 2 checks met; MA stack or RS template is not fully aligned${weeklyNoteEn}.`,
      );
    }

    case 'jlaw.vcp.contraction-pivot': {
      if (!jlaw) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const legs = jlaw.vcp.contracting_legs;
      const pivot = parseFiniteDecimal(jlaw.pivot);
      const depth = parseFiniteDecimal(jlaw.vcp.base_depth);
      const metric = `${legs}L${pivot !== null ? ` · $${pivot.toFixed(2)}` : ''}`;
      const depthZh = depth !== null ? `，基底深度 ${(depth * 100).toFixed(1)}%` : '';
      const depthEn = depth !== null ? `, base depth ${(depth * 100).toFixed(1)}%` : '';
      if (legs >= 2 && pivot !== null) {
        return makeEval(
          id,
          'pass',
          metric,
          `已確認 ${legs} 段逐次收斂${depthZh}，Pivot 參考位 $${pivot.toFixed(2)}。`,
          `Confirmed ${legs} contracting legs${depthEn}; Pivot reference at $${pivot.toFixed(2)}.`,
        );
      }
      if (legs === 1 || pivot !== null) {
        return makeEval(
          id,
          'warn',
          metric,
          `目前僅 ${legs} 段收斂${depthZh}，右側緊縮尚未完全成熟。`,
          `Only ${legs} contraction leg(s)${depthEn}; right-side tightening is still developing.`,
        );
      }
      return makeEval(
        id,
        'fail',
        metric,
        `尚未形成逐次收斂（0 段）${depthZh}，不具 VCP 樞紐突破結構。`,
        `No progressive contraction legs (0) detected${depthEn}; VCP structure absent.`,
      );
    }

    case 'jlaw.entry.anti-chase-2pct': {
      const pivot = parseFiniteDecimal(jlaw?.pivot);
      const refPrice = tradePlan?.entry ?? latestClose;
      if (!jlaw || pivot === null || pivot <= 0 || refPrice === null) {
        return makeEval(
          id,
          'missing',
          dailyLoading ? '…' : '—',
          jlaw ? '缺少確認 Pivot 或現價，無法計算距買點追價幅度。' : missingStruct.zh,
          jlaw ? 'Confirmed Pivot or latest price unavailable to measure chase distance.' : missingStruct.en,
        );
      }
      const distPct = (refPrice / pivot - 1) * 100;
      const metric = `${distPct >= 0 ? '+' : ''}${distPct.toFixed(2)}%`;
      if (distPct > 3.0 || jlaw.extended_from_pivot === true) {
        return makeEval(
          id,
          'fail',
          metric,
          `現價高於 Pivot $${pivot.toFixed(2)} 達 ${metric}，已超過 +3% 禁追高上限。`,
          `Price is ${metric} above Pivot $${pivot.toFixed(2)}, exceeding the +3% anti-chase limit.`,
        );
      }
      if (distPct > 2.0) {
        return makeEval(
          id,
          'warn',
          metric,
          `現價距 Pivot $${pivot.toFixed(2)} 為 ${metric}，落於 2%–3% 警戒邊緣，須嚴控止損距離。`,
          `Price is ${metric} above Pivot $${pivot.toFixed(2)} (2%–3% caution band); watch stop distance.`,
        );
      }
      if (distPct < -5.0) {
        return makeEval(
          id,
          'warn',
          metric,
          `現價仍低於 Pivot $${pivot.toFixed(2)}（${metric}），尚未突破樞紐買點。`,
          `Price is ${metric} below Pivot $${pivot.toFixed(2)}; breakout has not triggered yet.`,
        );
      }
      return makeEval(
        id,
        'pass',
        metric,
        `參考價位於 Pivot $${pivot.toFixed(2)} 的 ${metric} 範圍內，符合不追高紀律。`,
        `Reference price sits ${metric} vs Pivot $${pivot.toFixed(2)}, within the anti-chase zone.`,
      );
    }

    case 'jlaw.risk.8pct-hard-stop': {
      const entry = tradePlan?.entry ?? parseFiniteDecimal(jlaw?.risk_reward?.entry) ?? parseFiniteDecimal(jlaw?.pivot) ?? latestClose;
      const stop = tradePlan?.stop ?? parseFiniteDecimal(jlaw?.risk_reward?.stop) ?? parseFiniteDecimal(jlaw?.hard_stop);
      if (entry === null || stop === null || entry <= 0 || entry <= stop) {
        return makeEval(
          id,
          'missing',
          dailyLoading ? '…' : '—',
          jlaw ? '缺少有效入場價或結構硬止損價，無法計算止損距離。' : missingStruct.zh,
          jlaw ? 'Valid entry or structural hard-stop price missing to compute stop distance.' : missingStruct.en,
        );
      }
      const stopPct = ((entry - stop) / entry) * 100;
      const metric = `${stopPct.toFixed(2)}%`;
      if (stopPct <= 8.0) {
        return makeEval(
          id,
          'pass',
          metric,
          `入場 $${entry.toFixed(2)} 至止損 $${stop.toFixed(2)} 距離 ${metric}，符合 <= 8% 硬止損上限。`,
          `Stop distance from $${entry.toFixed(2)} to $${stop.toFixed(2)} is ${metric} (within 8% hard cap).`,
        );
      }
      return makeEval(
        id,
        'fail',
        metric,
        `結構止損距離達 ${metric}（$${entry.toFixed(2)} → $${stop.toFixed(2)}），超過 8% 硬上限應放棄追單。`,
        `Structural stop distance is ${metric} ($${entry.toFixed(2)} -> $${stop.toFixed(2)}), exceeding the 8% cap.`,
      );
    }

    case 'jlaw.risk.expectancy-2r': {
      const entry = tradePlan?.entry ?? parseFiniteDecimal(jlaw?.risk_reward?.entry);
      const stop = tradePlan?.stop ?? parseFiniteDecimal(jlaw?.risk_reward?.stop);
      const target = tradePlan?.target ?? parseFiniteDecimal(jlaw?.risk_reward?.target);
      if (entry === null || stop === null || target === null || entry <= stop || target <= entry) {
        return makeEval(
          id,
          'missing',
          dailyLoading ? '…' : '—',
          '尚未取得完整的入場／止損／目標價（可於「部位試算」設定），無法估算 R 倍數。',
          'Complete entry, stop, and target prices unavailable (set in Position Sizing) to compute R multiple.',
        );
      }
      const rMultiple = (target - entry) / (entry - stop);
      const metric = `${rMultiple.toFixed(2)}R`;
      if (rMultiple >= 2.0) {
        return makeEval(
          id,
          'pass',
          metric,
          `目標價 $${target.toFixed(2)} 相對 1R 風險具備 ${metric} 空間，符合 >= 2R 門檻。`,
          `Target $${target.toFixed(2)} offers ${metric} reward-to-risk, meeting the >= 2R threshold.`,
        );
      }
      if (rMultiple >= 1.5) {
        return makeEval(
          id,
          'warn',
          metric,
          `目前僅 ${metric} 空間，略低於 2R 入場紀律門檻。`,
          `Reward-to-risk is ${metric}, slightly below the 2R entry discipline gate.`,
        );
      }
      return makeEval(
        id,
        'fail',
        metric,
        `盈虧比僅 ${metric}，低於 2R 最低期待報酬要求。`,
        `Reward-to-risk is only ${metric}, below the 2R minimum expectancy gate.`,
      );
    }

    case 'jlaw.risk.progressive-exposure': {
      if (!marketBreadth) {
        return makeEval(
          id,
          'missing',
          '—',
          '尚未載入市場廣度與曝險上限快照。',
          'Market breadth and exposure-cap snapshot not loaded yet.',
        );
      }
      const cap = marketBreadth.exposure_cap;
      const exposurePct = accountGrossExposurePct(account);
      const metric = exposurePct !== null ? `${exposurePct.toFixed(0)}% / ${cap}%` : `Cap ${cap}%`;
      if (exposurePct !== null && exposurePct > cap) {
        return makeEval(
          id,
          'fail',
          metric,
          `目前帳戶總曝險 ${exposurePct.toFixed(1)}% 高於市寬建議上限 ${cap}%，宜先減碼保留餘裕。`,
          `Current gross exposure (${exposurePct.toFixed(1)}%) exceeds the breadth cap (${cap}%).`,
        );
      }
      if (marketBreadth.regime === 'cash_preservation' || marketBreadth.regime === 'defensive') {
        return makeEval(
          id,
          'warn',
          metric,
          `大盤市寬偏弱（建議曝險上限 ${cap}%），僅宜以小倉試探或持有既有強勢倉。`,
          `Broad market regime is cautious (exposure cap ${cap}%); keep sizing defensive or probe-only.`,
        );
      }
      if (marketBreadth.degraded) {
        return makeEval(
          id,
          'warn',
          metric,
          `廣度涵蓋不完整（上限 ${cap}%），擴大倉位前請確認試倉已有利潤墊。`,
          `Breadth coverage is partial (cap ${cap}%); confirm profit cushion before scaling up.`,
        );
      }
      return makeEval(
        id,
        'pass',
        metric,
        `大盤環境允許（曝險上限 ${cap}%）${exposurePct !== null ? `，目前總曝險 ${exposurePct.toFixed(1)}% 在規範內` : ''}。`,
        `Market regime supports exposure up to ${cap}%${exposurePct !== null ? ` (current gross ${exposurePct.toFixed(1)}% within cap)` : ''}.`,
      );
    }

    case 'jlaw.regime.bear-sit-out': {
      if (spyBelow === null && !marketBreadth) {
        return makeEval(
          id,
          'missing',
          '—',
          'SPY 200 日均線與大盤廣度資料尚未確認。',
          'SPY 200-day SMA and broad-market regime data unconfirmed.',
        );
      }
      const regime = marketBreadth?.regime;
      const metric = spyBelow === true ? 'SPY < 200' : spyBelow === false ? 'SPY >= 200' : (regime ?? '—');
      if (spyBelow === true || regime === 'cash_preservation') {
        return makeEval(
          id,
          'fail',
          metric,
          'SPY 低於 200 日線或大盤進入保留現金體制，依紀律應保留現金、避免搶反彈。',
          'SPY is below 200 SMA or breadth signals cash preservation; sit out rebound traps.',
        );
      }
      if (regime === 'defensive' || marketBreadth?.degraded) {
        return makeEval(
          id,
          'warn',
          metric,
          'SPY 雖站上 200 日線但廣度偏向防守／不完整，應精選領先股並控制部位。',
          'SPY holds 200 SMA but breadth is defensive or partial; stay selective.',
        );
      }
      return makeEval(
        id,
        'pass',
        metric,
        'SPY 守住 200 日均線且大盤未觸發熊市空手警戒。',
        'SPY holds above its 200-day SMA with no bear sit-out warning triggered.',
      );
    }

    case 'jlaw.meta.ma-zone-layered-stop': {
      const ema21 = latestSeriesNumber(overlays, 'ema21');
      const sma50 = latestSeriesNumber(overlays, 'sma50');
      const sma20 = simpleMovingAverageClose(bars, 20);
      const stop = tradePlan?.stop ?? parseFiniteDecimal(jlaw?.risk_reward?.stop) ?? parseFiniteDecimal(jlaw?.hard_stop);
      if (latestClose === null || (ema21 === null && sma50 === null && sma20 === null)) {
        return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      }
      const floorMa = sma50 ?? ema21 ?? sma20!;
      const fastMa = ema21 ?? sma20 ?? sma50!;
      const diff50 = ((latestClose / floorMa) - 1) * 100;
      const metric = `${diff50 >= 0 ? '+' : ''}${diff50.toFixed(1)}% vs MA`;
      if (latestClose < floorMa) {
        return makeEval(
          id,
          'fail',
          metric,
          `現價 $${latestClose.toFixed(2)} 已跌破支撐區下緣 $${floorMa.toFixed(2)}，均線區間失守。`,
          `Close $${latestClose.toFixed(2)} is below the lower MA zone boundary $${floorMa.toFixed(2)}.`,
        );
      }
      if (stop !== null && stop >= Math.min(fastMa, floorMa)) {
        return makeEval(
          id,
          'warn',
          metric,
          `股價守住均線區（$${floorMa.toFixed(2)}），但止損 $${stop.toFixed(2)} 設於均線緩衝區內，易遭正常洗盤掃出。`,
          `Price holds the MA zone ($${floorMa.toFixed(2)}), but stop $${stop.toFixed(2)} sits inside the buffer zone.`,
        );
      }
      return makeEval(
        id,
        stop !== null ? 'pass' : 'warn',
        metric,
        stop !== null
          ? `現價位於多層均線區（$${floorMa.toFixed(2)}～$${fastMa.toFixed(2)}）上方，止損 $${stop.toFixed(2)} 置於區間外側。`
          : `現價站上均線支撐區（$${floorMa.toFixed(2)}），請設定位於區間外側的結構止損。`,
        stop !== null
          ? `Price holds above the MA zone ($${floorMa.toFixed(2)}–$${fastMa.toFixed(2)}) with stop $${stop.toFixed(2)} outside.`
          : `Price holds above MA support ($${floorMa.toFixed(2)}); place structural stop outside the zone.`,
      );
    }

    case 'minervini.vcp.failure-reset-dryup': {
      if (!jlaw) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const nearHigh = jlaw.stage2.checks.at_most_25pct_below_52w_high;
      const legs = jlaw.vcp.contracting_legs;
      const volRatio = lastVolumeRatio(bars, 20) ?? parseFiniteDecimal(weekly?.volume_ratio_10w);
      const isDry = volRatio !== null ? volRatio < 0.75 : weekly?.dry_volume ?? null;
      const metric = `${legs}L${volRatio !== null ? ` · ${volRatio.toFixed(2)}x` : ''}`;
      if (nearHigh === false || legs === 0) {
        return makeEval(
          id,
          'fail',
          metric,
          nearHigh === false
            ? '距 52 週高點超過 25%，基底過深或右側尚未修復。'
            : '尚未出現右側逐次收斂（0 段），未達 Minervini 縮量緊縮條件。',
          nearHigh === false
            ? 'More than 25% below 52-week high; base is too deep or unrecovered.'
            : 'No right-side contraction legs (0); Minervini dry-up setup is absent.',
        );
      }
      if (legs >= 2 && isDry === true) {
        return makeEval(
          id,
          'pass',
          metric,
          `處於 52 週高點 25% 內並有 ${legs} 段收斂，最近量能縮至均量 ${volRatio !== null ? volRatio.toFixed(2) + '×' : '偏低'}，呈現供給乾涸。`,
          `Within 25% of 52W high with ${legs} contractions and dry volume (${volRatio !== null ? volRatio.toFixed(2) + 'x' : 'low'}), signaling supply exhaustion.`,
        );
      }
      return makeEval(
        id,
        'warn',
        metric,
        `具備 ${legs} 段收斂且維持高檔結構，等待末段量能進一步萎縮（< 0.75× 均量）後突破。`,
        `${legs} contraction(s) near highs; watch for tighter volume dry-up (< 0.75x average) on the right side.`,
      );
    }

    case 'qullamaggie.flag.20ma-tight-breakout': {
      const qFlag = active?.qullamaggie?.flag ?? null;
      if (qFlag) {
        const polePct = (parseFiniteDecimal(qFlag.pole_return) ?? 0) * 100;
        return makeEval(
          id,
          'pass',
          `${qFlag.sessions}d · +${polePct.toFixed(0)}%`,
          `偵測到 ${qFlag.sessions} 日緊縮旗形（前波旗桿 +${polePct.toFixed(1)}%），區間 $${qFlag.low}–$${qFlag.high}。`,
          `Detected ${qFlag.sessions}-day tight flag (pole +${polePct.toFixed(1)}%), range $${qFlag.low}–$${qFlag.high}.`,
        );
      }
      const sma20 = simpleMovingAverageClose(bars, 20);
      if (sma20 === null || latestClose === null) {
        return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      }
      const dist20 = ((latestClose / sma20) - 1) * 100;
      const legs = jlaw?.vcp.contracting_legs ?? 0;
      const metric = `${dist20 >= 0 ? '+' : ''}${dist20.toFixed(1)}% vs 20MA`;
      if (latestClose >= sma20 && dist20 <= 8.0 && legs >= 2) {
        return makeEval(
          id,
          'pass',
          metric,
          `股價貼近 20 日均線 $${sma20.toFixed(2)}（${metric}）且有 ${legs} 段收斂整理，具旗形突破雛形。`,
          `Price surfs 20 SMA $${sma20.toFixed(2)} (${metric}) with ${legs} contractions forming a tight flag.`,
        );
      }
      if (latestClose >= sma20 && dist20 <= 15.0) {
        return makeEval(
          id,
          'warn',
          metric,
          `站上 20 日線（${metric}），可等橫盤使 20MA 跟上並進一步收窄波幅。`,
          `Above 20 SMA (${metric}); wait for tighter consolidation as the 20 SMA catches up.`,
        );
      }
      return makeEval(
        id,
        'fail',
        metric,
        dist20 > 15.0
          ? `乖離 20 日線過大（${metric}），不符合緊縮貼線整理。`
          : `收盤低於 20 日均線 $${sma20.toFixed(2)}（${metric}），動能旗形結構轉弱。`,
        dist20 > 15.0
          ? `Overextended from 20 SMA (${metric}); lacks tight consolidation.`
          : `Below 20 SMA $${sma20.toFixed(2)} (${metric}); momentum flag structure is weak.`,
      );
    }

    case 'traderlion.leadership.rs-line-accumulation': {
      if (!jlaw) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const rsPos = jlaw.stage2.checks.relative_strength_positive;
      const hasBlueDot = overlays?.markers?.some((m) => m.rs_blue_dot) ?? false;
      const udRatio = parseFiniteDecimal(jlaw.order_flow.up_down_volume_ratio);
      const metric = `${rsPos === true ? 'RS+' : rsPos === false ? 'RS-' : 'RS?'}${hasBlueDot ? ' · Blue' : ''}${udRatio !== null ? ` · ${udRatio.toFixed(2)}x` : ''}`;
      if (rsPos === null && !hasBlueDot && udRatio === null) {
        return makeEval(id, 'missing', '—', '缺少相對強弱（SPY 基準）或量比數據。', 'Relative strength vs SPY or volume ratio data unavailable.');
      }
      if (rsPos === true && (hasBlueDot || (udRatio !== null && udRatio > 1.0))) {
        return makeEval(
          id,
          'pass',
          metric,
          `相對強度領先 SPY${hasBlueDot ? '且出現 RS 藍點領先創高' : ''}，搭配 U/D 量比 ${udRatio !== null ? udRatio.toFixed(2) + '×' : '偏多'} 顯示吸籌。`,
          `RS outperforms SPY${hasBlueDot ? ' with RS blue-dot highs' : ''} and accumulation flow (U/D ${udRatio !== null ? udRatio.toFixed(2) + 'x' : 'positive'}).`,
        );
      }
      if (rsPos === false) {
        return makeEval(
          id,
          'fail',
          metric,
          '相對強弱線落後 SPY，尚未展現領導股領漲動能。',
          'Relative strength lags SPY; leadership footprint is not established.',
        );
      }
      return makeEval(
        id,
        'warn',
        metric,
        'RS 表現尚可，但尚未看到明顯藍點領先創高或放量吸籌足跡。',
        'RS is constructive, though RS blue-dot highs or strong accumulation volume are pending.',
      );
    }

    case 'uspa.avwap.institutional-cost': {
      const avwap = parseFiniteDecimal(jlaw?.anchored_vwap);
      if (!jlaw || avwap === null || latestClose === null) {
        return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      }
      const diffPct = ((latestClose / avwap) - 1) * 100;
      const anchorDay = jlaw.avwap_anchor_day ?? '—';
      const metric = `$${avwap.toFixed(2)} (${diffPct >= 0 ? '+' : ''}${diffPct.toFixed(1)}%)`;
      if (diffPct >= 0) {
        return makeEval(
          id,
          'pass',
          metric,
          `現價站穩自 ${anchorDay} 錨定之 Auto-AVWAP（$${avwap.toFixed(2)}）上方 ${diffPct.toFixed(1)}%，錨點以來買家平均呈獲利狀態。`,
          `Price holds +${diffPct.toFixed(1)}% above Auto-AVWAP $${avwap.toFixed(2)} (anchored ${anchorDay}); average buyers are in profit.`,
        );
      }
      if (diffPct >= -2.0) {
        return makeEval(
          id,
          'warn',
          metric,
          `現價貼近 AVWAP $${avwap.toFixed(2)}（${diffPct.toFixed(1)}%），觀察能否帶量站回成本線之上。`,
          `Price hovers near AVWAP $${avwap.toFixed(2)} (${diffPct.toFixed(1)}%); watch for a decisive reclaim.`,
        );
      }
      return makeEval(
        id,
        'fail',
        metric,
        `現價低於 AVWAP $${avwap.toFixed(2)}（${diffPct.toFixed(1)}%），自 ${anchorDay} 進場資金平均處於套牢壓力。`,
        `Price is ${diffPct.toFixed(1)}% below AVWAP $${avwap.toFixed(2)} (anchored ${anchorDay}), indicating overhead supply.`,
      );
    }

    case 'uspa.orderflow.daily-proxy': {
      const flow = jlaw?.order_flow;
      if (!flow) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const pp = flow.pocket_pivot;
      const ud = parseFiniteDecimal(flow.up_down_volume_ratio);
      const clv = parseFiniteDecimal(flow.close_location_value);
      const metric = `U/D ${ud !== null ? ud.toFixed(2) + 'x' : '—'} · CLV ${clv !== null ? (clv * 100).toFixed(0) + '%' : '—'}`;
      if (pp || (ud !== null && ud >= 1.2 && clv !== null && clv >= 0.6)) {
        return makeEval(
          id,
          'pass',
          metric,
          `${pp ? '觸發口袋支點（PP），' : ''}20 日漲跌量比 ${ud !== null ? ud.toFixed(2) + '×' : '—'}、收盤位置 CLV ${clv !== null ? (clv * 100).toFixed(0) + '%' : '—'}，資金流偏承接。`,
          `${pp ? 'Pocket Pivot triggered; ' : ''}U/D volume ${ud !== null ? ud.toFixed(2) + 'x' : '—'}, CLV ${clv !== null ? (clv * 100).toFixed(0) + '%' : '—'} indicates accumulation.`,
        );
      }
      if (ud !== null && ud < 0.85 && clv !== null && clv < 0.4) {
        return makeEval(
          id,
          'fail',
          metric,
          `U/D 量比偏弱（${ud.toFixed(2)}×）且收在日內低位（CLV ${(clv * 100).toFixed(0)}%），顯示派發壓力。`,
          `Weak U/D volume (${ud.toFixed(2)}x) and weak close (CLV ${(clv * 100).toFixed(0)}%) indicate distribution.`,
        );
      }
      return makeEval(
        id,
        'warn',
        metric,
        `資金流代理屬中性（PP ${pp ? '是' : '否'}、U/D ${ud !== null ? ud.toFixed(2) + '×' : '—'}），尚待明顯承接放量訊號。`,
        `Order-flow proxies are neutral (PP: ${pp ? 'yes' : 'no'}, U/D ${ud !== null ? ud.toFixed(2) + 'x' : '—'}); awaiting accumulation surge.`,
      );
    }

    case 'uspa.trap.failed-breakdown-bear-trap': {
      const flow = jlaw?.order_flow;
      if (!flow) return makeEval(id, 'missing', dailyLoading ? '…' : '—', missingStruct.zh, missingStruct.en);
      const ur = flow.undercut_and_rally;
      const reclaim = parseFiniteDecimal(flow.undercut_reclaim_level);
      const avwap = parseFiniteDecimal(jlaw?.anchored_vwap);
      const recentUr = ur || (overlays?.markers?.some((m) => m.undercut_and_rally) ?? false);
      const metric = recentUr
        ? (reclaim !== null ? `U&R $${reclaim.toFixed(2)}` : 'U&R Active')
        : 'No Trap';
      if (recentUr) {
        const aboveAvwap = latestClose !== null && avwap !== null ? latestClose >= avwap : true;
        return makeEval(
          id,
          aboveAvwap ? 'pass' : 'warn',
          metric,
          `偵測到失敗跌破收回（U&R${reclaim !== null ? `，收回位 $${reclaim.toFixed(2)}` : ''}）${aboveAvwap ? '且站上 AVWAP 確認空頭陷阱' : '，待站回 AVWAP 進一步確認'}。`,
          `Detected Undercut & Rally reclaim${reclaim !== null ? ` ($${reclaim.toFixed(2)})` : ''}${aboveAvwap ? ' confirmed above AVWAP' : '; watch for AVWAP reclaim'}.`,
        );
      }
      return makeEval(
        id,
        'warn',
        metric,
        earnings?.earnings_risk_flag
          ? '近期無 U&R 假跌破收回訊號；請注意財報預警期內跳空風險。'
          : '近期無觸發跌破收回（U&R）洗盤訊號，目前屬於一般常態整理。',
        earnings?.earnings_risk_flag
          ? 'No recent U&R bear-trap reclaim triggered; watch upcoming earnings gap risk.'
          : 'No recent U&R failed-breakdown trap triggered; price action is in normal consolidation.',
      );
    }
  }
}

export function evaluatePracticalRules(
  input: RuleEvaluatorInput,
  ruleIds?: readonly PracticalRuleId[],
): PracticalRuleEvaluation[] {
  const ids = ruleIds ?? PRACTICAL_RULE_CATALOG.map((rule) => rule.id);
  return ids.map((id) => evaluatePracticalRule(id, input));
}

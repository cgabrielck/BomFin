import { useEffect, useEffectEvent, useState, type JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { DeskView } from '../../shared/transport/desk';
import { parseFiniteDecimal, type PositionCostOverlay } from '../chart/jlaw-primitives';
import type { TradePlanOverride, TradePlanSizingHint } from './types';

const MIN_RISK = 0.25;
const MAX_RISK = 5;
const RISK_OPTIONS = Array.from({ length: 20 }, (_, index) => (index + 1) * MIN_RISK);
const QUICK_RISK_PRESETS = [0.25, 0.5, 1, 1.5] as const;
const PRICE_FIELDS = [
  ['entry', '入場價（USD）', 'Entry (USD)'],
  ['stop', '止損價（USD）', 'Stop (USD)'],
  ['target', '目標價（USD）', 'Target (USD)'],
] as const;

type PriceField = typeof PRICE_FIELDS[number][0];
type PriceInputs = Record<PriceField, string>;

export interface PositionSizingTabProps {
  symbol: string;
  instrumentId?: string | null;
  account: DeskView | null;
  positionOverlay?: PositionCostOverlay | null;
  tradePlanOverride: TradePlanOverride | null;
  suggestedPlan: TradePlanOverride | null;
  equity?: number | null;
  riskPct?: number;
  existingExposurePct?: number | null;
  onTradePlanOverrideChange(next: TradePlanOverride | null): void;
  onEquityChange?(next: number | null): void;
  onRiskPctChange?(next: number): void;
  onExistingExposurePctChange?(next: number | null): void;
  onSizingChange?(next: TradePlanSizingHint | null): void;
}

function positive(value: number | null): value is number {
  return value !== null && Number.isFinite(value) && value > 0;
}

function accountInputs(account: DeskView | null) {
  const observation = account?.broker_observation?.observation;
  const directEquity = account?.account?.equity.currency === 'USD'
    ? parseFiniteDecimal(account.account.equity.amount)
    : null;
  const observedEquity = observation?.account.currency === 'USD'
    ? parseFiniteDecimal(observation.account.equity)
    : null;
  const equity = positive(directEquity) ? directEquity : positive(observedEquity) ? observedEquity : null;
  let gross = parseFiniteDecimal(account?.gross_exposure);
  if (gross === null && observation?.complete && observation.account.currency === 'USD') {
    const marketValues = observation.positions.map(({ market_value }) => parseFiniteDecimal(market_value));
    if (marketValues.every((amount) => amount !== null)) {
      gross = marketValues.reduce((sum, amount) => sum + Math.abs(amount), 0);
    }
  }
  const exposure = equity !== null && gross !== null && gross >= 0 ? gross / equity * 100 : null;
  return { equity, exposure, gross: exposure === null ? null : gross };
}

function positionCost(record: object, quantity: number): number | null {
  const fields = record as Record<string, unknown>;
  for (const field of ['avg_entry_price', 'average_entry_price', 'cost_basis']) {
    const raw = fields[field];
    const amount = typeof raw === 'number' ? raw : typeof raw === 'string' ? parseFiniteDecimal(raw) : null;
    if (positive(amount)) return field === 'cost_basis' ? amount / Math.abs(quantity) : amount;
  }
  return null;
}

function heldPosition(account: DeskView | null, symbol: string, instrumentId: string | null | undefined) {
  const symbolKey = symbol.trim().toUpperCase();
  const observed = account?.broker_observation?.observation?.positions.find(
    (item) => item.symbol.trim().toUpperCase() === symbolKey,
  );
  const ledger = account?.positions.find(
    (item) => item.instrument_id === instrumentId || item.instrument_id.trim().toUpperCase() === symbolKey,
  );
  const matches = [observed, ledger].flatMap((item) => {
    const quantity = parseFiniteDecimal(item?.quantity);
    return item && quantity !== null && quantity !== 0
      ? [{ quantity, entryPrice: positionCost(item, quantity) }]
      : [];
  });
  const held = matches[0];
  if (!held) return null;
  const cost = matches.find((item) => item.quantity === held.quantity && item.entryPrice !== null);
  return { quantity: held.quantity, entryPrice: cost?.entryPrice ?? null };
}

function numericInputs(plan: TradePlanOverride | null): PriceInputs {
  return {
    entry: plan ? String(plan.entry) : '',
    stop: plan ? String(plan.stop) : '',
    target: plan ? String(plan.target) : '',
  };
}

function calculateSizing(
  equity: number | null, riskPct: number, existingExposurePct: number | null, inputs: PriceInputs,
) {
  const { entry, stop, target } = {
    entry: parseFiniteDecimal(inputs.entry),
    stop: parseFiniteDecimal(inputs.stop),
    target: parseFiniteDecimal(inputs.target),
  };
  if (!positive(entry) || !positive(stop) || entry <= stop) return null;
  const riskPerShare = entry - stop;
  if (!positive(equity) || !(riskPct >= MIN_RISK && riskPct <= MAX_RISK)) return null;
  const shares = Math.floor(equity * (riskPct / 100) / riskPerShare);
  const positionValue = shares * entry;
  const weightPct = positionValue / equity * 100;
  const maxLossUsd = shares * riskPerShare;
  if (!Number.isSafeInteger(shares) || !Number.isFinite(positionValue) || !Number.isFinite(weightPct)) return null;
  return {
    shares,
    positionValue,
    weightPct,
    maxLossUsd,
    totalExposurePct: existingExposurePct !== null && existingExposurePct >= 0
      ? existingExposurePct + weightPct : null,
    rMultiple: positive(target) && target > entry ? (target - entry) / riskPerShare : null,
  };
}

export function PositionSizingTab({
  symbol, instrumentId, account, positionOverlay, tradePlanOverride, suggestedPlan,
  equity, riskPct, existingExposurePct, onTradePlanOverrideChange, onEquityChange,
  onRiskPctChange, onExistingExposurePctChange, onSizingChange,
}: PositionSizingTabProps): JSX.Element {
  const { lang, msg } = useI18n();
  const [manualEquity, setManualEquity] = useState<string | null>(null);
  const [manualRisk, setManualRisk] = useState(1);
  const [manualExposure, setManualExposure] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ scope: string; prices: PriceInputs } | null>(null);

  const live = accountInputs(account);
  const held = positionOverlay ?? heldPosition(account, symbol, instrumentId);
  const plan = tradePlanOverride ?? suggestedPlan;
  const scope = [symbol, plan?.entry, plan?.stop, plan?.target, plan?.customized].join('/');
  const prices = draft?.scope === scope ? draft.prices : numericInputs(plan);
  const equityText = equity !== undefined ? String(equity ?? '') : manualEquity ?? String(live.equity ?? '');
  const risk = riskPct ?? manualRisk;
  const exposureText = existingExposurePct !== undefined
    ? String(existingExposurePct ?? '')
    : manualExposure ?? (live.exposure?.toFixed(2) ?? '');
  const sizing = calculateSizing(parseFiniteDecimal(equityText), risk, parseFiniteDecimal(exposureText), prices);
  const committedSizing = calculateSizing(
    parseFiniteDecimal(equityText),
    risk,
    parseFiniteDecimal(exposureText),
    numericInputs(plan),
  );
  const draftEntry = parseFiniteDecimal(prices.entry);
  const draftStop = parseFiniteDecimal(prices.stop);
  const draftTarget = parseFiniteDecimal(prices.target);
  const draftUnapplied =
    draft?.scope === scope &&
    !(
      positive(draftEntry) &&
      positive(draftStop) &&
      positive(draftTarget) &&
      draftEntry > draftStop &&
      draftTarget > draftEntry
    );
  const shares = committedSizing?.shares ?? null;
  const maxLossUsd = committedSizing?.maxLossUsd ?? null;
  const publishSizing = useEffectEvent((next: TradePlanSizingHint | null) => onSizingChange?.(next));

  useEffect(() => {
    publishSizing(shares === null || maxLossUsd === null ? null : { shares, maxLossUsd, riskPct: risk });
  }, [shares, maxLossUsd, risk, symbol]);

  useEffect(() => () => publishSizing(null), []);

  const locale = lang === 'en' ? 'en-US' : 'zh-HK';
  const number = (value: number | null | undefined, digits = 2) =>
    value == null || !Number.isFinite(value) ? '—' : value.toLocaleString(locale, { maximumFractionDigits: digits });
  const money = (value: number | null | undefined) =>
    value == null || !Number.isFinite(value) ? '—' : value.toLocaleString(locale, { style: 'currency', currency: 'USD' });
  const percent = (value: number | null | undefined) => value == null ? '—' : number(value) + '%';

  function applyRiskPreset(next: number) {
    setManualRisk(next);
    onRiskPctChange?.(next);
  }

  function changePrice(field: PriceField, input: string) {
    const next = { ...prices, [field]: input };
    setDraft({ scope, prices: next });
    const entry = parseFiniteDecimal(next.entry);
    const stop = parseFiniteDecimal(next.stop);
    const target = parseFiniteDecimal(next.target);
    if (positive(entry) && positive(stop) && positive(target) && entry > stop && target > entry) {
      onTradePlanOverrideChange({ entry, stop, target, customized: true });
    }
  }

  return (
    <section className="cockpit-tab-stack" aria-label={msg('部位與風險試算', 'Position and risk sizing')}>
      <div className="cockpit-summary-strip">
        <span className="tabular-nums">
          {live.equity === null
            ? msg('目前沒有 USD 帳戶淨值，請輸入試算值。', 'USD account equity is unavailable. Enter an amount to model a position.')
            : <>
              <strong>{msg('帳戶淨值', 'Account equity')} {money(live.equity)}</strong> ·{' '}
              {msg('現有總曝險', 'Current gross exposure')}{' '}
              {live.gross === null ? '—' : money(live.gross) + ' (' + percent(live.exposure) + ')'}
            </>}
        </span>
        <span className="muted tabular-nums">
          {held ? (
            <>
              {msg('既有持倉', 'Held position')} {number(held.quantity, 4)} ·{' '}
              {msg('每股平均成本', 'Average cost per share')}{' '}
              {held.entryPrice === null ? msg('未提供', 'Unavailable') : money(held.entryPrice)}
            </>
          ) : (
            msg('無既有持倉', 'No held position')
          )}
        </span>
      </div>

      <div className="cockpit-presets-row">
        <div className="cockpit-quick-chips" role="group" aria-label={msg('快速風險預設', 'Quick risk presets')}>
          <span className="cockpit-chips-label">{msg('快速風險：', 'Risk presets:')}</span>
          {QUICK_RISK_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              className={'cockpit-chip-btn tabular-nums' + (risk === preset ? ' active' : '')}
              aria-pressed={risk === preset}
              onClick={() => applyRiskPreset(preset)}
            >
              {preset}%
            </button>
          ))}
        </div>
        {tradePlanOverride?.customized && (
          <button
            type="button"
            className="cockpit-tool-btn"
            onClick={() => {
              setDraft(null);
              onTradePlanOverrideChange(null);
            }}
          >
            {msg('重設建議價', 'Reset suggested prices')}
          </button>
        )}
      </div>

      <div className="cockpit-sim-grid">
        <label className="cockpit-sim-field">
          <span>{msg('試算淨值（USD）', 'Sizing equity (USD)')}</span>
          <input
            className="input"
            type="number"
            min="0.01"
            step="any"
            data-testid="cockpit-sizing-equity"
            value={equityText}
            onChange={(event) => {
              setManualEquity(event.target.value);
              onEquityChange?.(parseFiniteDecimal(event.target.value));
            }}
          />
        </label>
        <label className="cockpit-sim-field">
          <span>{msg('單筆風險 %', 'Risk per trade %')}</span>
          <select
            className="select"
            data-testid="cockpit-sizing-risk"
            value={risk}
            onChange={(event) => applyRiskPreset(Number(event.target.value))}
          >
            {!RISK_OPTIONS.includes(risk) && <option value={risk}>{risk}%</option>}
            {RISK_OPTIONS.map((option) => <option key={option} value={option}>{option.toFixed(2)}%</option>)}
          </select>
        </label>
        <label className="cockpit-sim-field">
          <span>{msg('現有曝險 %', 'Existing exposure %')}</span>
          <input
            className="input"
            type="number"
            min="0"
            step="any"
            data-testid="cockpit-sizing-exposure"
            value={exposureText}
            onChange={(event) => {
              setManualExposure(event.target.value);
              onExistingExposurePctChange?.(parseFiniteDecimal(event.target.value));
            }}
          />
        </label>
        {PRICE_FIELDS.map(([field, zh, en]) => (
          <label key={field} className="cockpit-sim-field">
            <span>{msg(zh, en)}</span>
            <input
              className="input"
              type="number"
              min="0.01"
              step="any"
              value={prices[field]}
              data-testid={'cockpit-sizing-' + field}
              onChange={(event) => changePrice(field, event.target.value)}
            />
          </label>
        ))}
      </div>

      <div className="cockpit-kpi-grid">
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('整股股數', 'Whole shares')}</span>
          <b className="tabular-nums tone-primary" data-testid="cockpit-sizing-shares">{number(sizing?.shares, 0)}</b>
        </div>
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('部位市值', 'Position value')}</span>
          <b className="tabular-nums">{money(sizing?.positionValue)}</b>
        </div>
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('部位權重', 'Position weight')}</span>
          <b className={'tabular-nums' + (sizing && sizing.weightPct > 25 ? ' tone-warn' : '')}>
            {percent(sizing?.weightPct)}
          </b>
        </div>
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('按止損價估算虧損', 'Estimated loss at stop')}</span>
          <b className={'tabular-nums' + (sizing ? ' tone-down' : '')}>{money(sizing?.maxLossUsd)}</b>
        </div>
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('交易後總曝險', 'Total exposure after trade')}</span>
          <b className="tabular-nums">{percent(sizing?.totalExposurePct)}</b>
        </div>
        <div className="cockpit-kpi-box">
          <span className="muted">{msg('報酬風險比', 'Reward-to-risk')}</span>
          <b className={'tabular-nums' + (sizing?.rMultiple != null ? ' tone-up' : '')}>
            {sizing?.rMultiple != null ? number(sizing.rMultiple) + ' R' : '—'}
          </b>
        </div>
      </div>

      {draftUnapplied && (
        <p className="cockpit-warn-banner" data-testid="cockpit-sizing-unapplied">{msg(
          '草稿價位尚未套用至圖表（需滿足 目標價 > 入場價 > 止損價）。',
          'Draft prices are not applied to the chart yet (requires Target > Entry > Stop).',
        )}</p>
      )}
      {sizing === null && (
        <p className="tiny muted-copy">{msg(
          '請填寫正數淨值與價位，並使入場價高於止損價。',
          'Enter positive equity and prices with the entry above the stop.',
        )}</p>
      )}
      {sizing && sizing.rMultiple === null && (
        <p className="tiny muted-copy">{msg('請將目標價設在入場價之上以估算報酬風險比。', 'Set a target above entry to calculate reward-to-risk.')}</p>
      )}
    </section>
  );
}

import type { ReactNode } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { FilterAttribution } from './backtestsClient';
import {
  indicatorName, isIdentifier, operators, readComparison, writeComparison,
  type Comparison, type Rule, type Section, type StrategyDraft,
} from './studioDraft';

interface NumberFieldProps {
  label: string;
  value: string | number | undefined;
  min?: number;
  max?: number;
  step?: number | 'any';
  onChange: (value: string | number) => void;
}

function NumberField({ label, value, min, max, step = 'any', onChange }: NumberFieldProps) {
  return <label className="studio-field">
    <span>{label}</span>
    <input type="number" min={min} max={max} step={step} value={value ?? ''}
      onChange={(event) => onChange(event.currentTarget.value === '' ? '' : event.currentTarget.valueAsNumber)} />
  </label>;
}

function Check({ children, checked, onChange }: { children: ReactNode; checked: boolean; onChange: (checked: boolean) => void }) {
  return <label className="studio-check">
    <input type="checkbox" checked={checked} onChange={(event) => onChange(event.currentTarget.checked)} />
    {children}
  </label>;
}

function OperandSelect({ label, choices, value, onChange }: {
  label: string; choices: string[]; value: string; onChange: (value: string) => void;
}) {
  const { msg } = useI18n();
  return <label className="studio-field">
    <span>{label}</span>
    <select value={value} onChange={(event) => onChange(event.currentTarget.value)}>
      {[...new Set([...choices, value])].map((id) => <option key={id} value={id}>{indicatorName(id, msg)} · {id}</option>)}
    </select>
  </label>;
}

function ComparisonFields({ rule, choices, onChange }: {
  rule: Comparison; choices: string[]; onChange: (rule: Rule) => void;
}) {
  const { msg } = useI18n();
  const indicator = isIdentifier(rule.right);
  const set = (patch: Partial<Comparison>) => onChange(writeComparison({ ...rule, ...patch }));
  return <div className="studio-rule-fields">
    <OperandSelect label={msg('左側指標', 'Left indicator')} choices={choices} value={rule.left} onChange={(left) => set({ left })} />
    <NumberField label={msg('回看偏移', 'Lookback offset')} min={0} max={252} step={1}
      value={rule.leftOffset || 0} onChange={(value) => set({ leftOffset: String(Math.max(0, Number(value))) })} />
    <label className="studio-field">
      <span>{msg('比較運算子', 'Comparison operator')}</span>
      <select value={rule.operator} onChange={(event) => set({ operator: event.currentTarget.value })}>
        {operators.map((operator) => <option key={operator}>{operator}</option>)}
      </select>
    </label>
    <label className="studio-field">
      <span>{msg('右側類型', 'Right operand type')}</span>
      <select value={indicator ? 'indicator' : 'number'} onChange={(event) =>
        set({ right: event.currentTarget.value === 'indicator' ? 'ema21' : '1', rightOffset: '' })}>
        <option value="indicator">{msg('指標', 'Indicator')}</option>
        <option value="number">{msg('固定數值', 'Fixed value')}</option>
      </select>
    </label>
    {indicator ? <>
      <OperandSelect label={msg('右側指標', 'Right indicator')} choices={choices} value={rule.right} onChange={(right) => set({ right })} />
      <NumberField label={msg('右側回看偏移', 'Right lookback offset')} min={0} max={252} step={1}
        value={rule.rightOffset || 0} onChange={(value) => set({ rightOffset: String(Math.max(0, Number(value))) })} />
    </> : <NumberField label={msg('數值', 'Value')} value={rule.right} onChange={(value) => set({ right: String(value) })} />}
    <NumberField label={msg('右側倍數', 'Right multiplier')} value={rule.multiplier}
      onChange={(value) => set({ multiplier: String(value) })} />
    <label className="studio-field">
      <span>{msg('視窗持續條件', 'Window persistence')}</span>
      <select value={rule.persistence} onChange={(event) => set({ persistence: event.currentTarget.value })}>
        <option value="">{msg('當日符合', 'Current session')}</option>
        <option value="consecutive">{msg('連續符合', 'Consecutive sessions')}</option>
        <option value="at_least">{msg('指定視窗至少符合', 'At least within window')}</option>
        {rule.persistence === 'within' && <option value="within">{msg('指定天數內符合', 'Within window')}</option>}
      </select>
    </label>
    {rule.persistence && <NumberField label={msg('符合天數', 'Required sessions')}
      min={1} max={252} step={1} value={rule.minimum} onChange={(value) => set({ minimum: String(value || 0) })} />}
    {rule.persistence && rule.persistence !== 'consecutive' && <NumberField label={msg('視窗天數', 'Window length')}
      min={1} max={252} step={1} value={rule.window} onChange={(value) => set({ window: String(value || 0) })} />}
  </div>;
}

function RuleRows({ section, path, label, rules, choices, counts, onChange }: {
  section: Section; path: string; label: string; rules: Rule; choices: string[];
  counts: ReadonlyMap<string, FilterAttribution>; onChange: (rule: Rule) => void;
}) {
  const { msg } = useI18n();
  const all = typeof rules === 'object' && !Array.isArray(rules) && Object.keys(rules).length === 1 && Array.isArray(rules.all);
  const rows = all && !Array.isArray(rules) && typeof rules === 'object' ? rules.all as Rule[] : Array.isArray(rules) ? rules : [rules];
  const indexed = all || Array.isArray(rules);
  const update = (next: Rule[]) => onChange(all ? { all: next } : next);
  return <div role="group" aria-label={label} data-testid={'studio-rules-' + section} className="studio-rules">
    <p className="studio-meta">{label}</p>
    {rows.map((rule, index) => {
      const parsed = readComparison(rule);
      const key = path + (all ? '.all' : '') + (indexed ? '[' + index + ']' : '');
      const count = counts.get(key);
      const replace = (value: Rule) => indexed ? update(rows.map((row, i) => i === index ? value : row)) : onChange(value);
      return <div className="studio-rule" key={key}>
        <div className="studio-rule-head">
          <span>{msg('條件', 'Rule')} {index + 1}</span>
          {count?.failed_candidates != null && <span>{msg('篩除', 'Filtered')} {count.failed_candidates} / {count.evaluated_candidates}</span>}
          <button type="button" className="studio-button" onClick={() => update(rows.filter((_, i) => i !== index))}>
            {msg('移除條件', 'Remove rule')}
          </button>
        </div>
        {parsed ? <ComparisonFields rule={parsed} choices={choices} onChange={replace} /> :
          typeof rule === 'string' ? <label className="studio-field">
            <span>{msg('規則運算式', 'Rule expression')}</span>
            <input value={rule} onChange={(event) => replace(event.currentTarget.value)} />
          </label> : <>
            <code className="studio-expression">{JSON.stringify(rule)}</code>
            <p className="studio-meta">{msg('巢狀或布林規則可在進階 YAML 編輯。', 'Edit nested or boolean rules in Advanced YAML.')}</p>
          </>}
      </div>;
    })}
    <button type="button" className="studio-button" disabled={rows.length >= 32}
      onClick={() => update([...rows, section === 'exits' ? 'close < ema21' : 'close > ema21'])}>
      {msg('新增條件', 'Add rule')}
    </button>
  </div>;
}

function Core({ title, children }: { title: string; children: ReactNode }) {
  return <section className="studio-module" data-studio-module="core">
    <h3>{title}</h3>
    {children}
  </section>;
}

function Override({ title, enabled, onChange, children }: {
  title: string; enabled: boolean; onChange: (checked: boolean) => void; children: ReactNode;
}) {
  const { msg } = useI18n();
  return <details className="studio-module" data-studio-module="override">
    <summary>
      <strong>{title}</strong>
      <span className="studio-meta">{enabled ? msg('已覆寫', 'Override enabled') : msg('繼承全域預設', 'Inherit global defaults')}</span>
    </summary>
    <Check checked={enabled} onChange={onChange}>{msg('覆寫此策略設定', 'Override for this strategy')}</Check>
    {enabled && <div className="studio-fields">{children}</div>}
  </details>;
}

export function StudioEditor({ draft, choices, counts, onChange }: {
  draft: StrategyDraft; choices: string[]; counts: ReadonlyMap<string, FilterAttribution>; onChange: (draft: StrategyDraft) => void;
}) {
  const { msg } = useI18n();
  const entryKey = draft.entry !== undefined ? 'entry' : 'triggers';
  const { stop, exits, protection, concurrency, chase } = draft;
  const patch = (value: Partial<StrategyDraft>) => onChange({ ...draft, ...value });
  const patchStop = (value: Partial<StrategyDraft['stop']>) => patch({ stop: { ...stop, ...value } });
  return <div className="studio-modules">
    <Core title={msg('選股範圍與衝突排序', 'Universe guards & tie-breaker')}>
      <div className="studio-fields">
        <label className="studio-field">
          <span>{msg('策略代碼', 'Strategy ID')}</span>
          <input maxLength={64} value={draft.strategy_id ?? 'dsl_entry'}
            onChange={(event) => patch({ strategy_id: event.currentTarget.value })} />
        </label>
        <OperandSelect label={msg('同日候選排序依據', 'Same-day candidate ranking')} choices={['rs_percentile', 'volume_ratio_50']}
          value={draft.ranking.by} onChange={(by) => patch({ ranking: { ...draft.ranking, by } })} />
        <label className="studio-field">
          <span>{msg('排序方向', 'Ranking direction')}</span>
          <select value={draft.ranking.order ?? 'desc'} onChange={(event) =>
            patch({ ranking: { ...draft.ranking, order: event.currentTarget.value === 'asc' ? 'asc' : 'desc' } })}>
            <option value="desc">{msg('由高至低', 'Highest first')}</option>
            <option value="asc">{msg('由低至高', 'Lowest first')}</option>
          </select>
        </label>
      </div>
      <RuleRows section="guards" path="guards" label={msg('選股條件', 'Universe rules')} rules={draft.guards}
        counts={counts} choices={choices} onChange={(guards) => patch({ guards })} />
    </Core>
    <Core title={msg('進場觸發', 'Entry triggers')}>
      <RuleRows section="entry" path={entryKey} label={msg('進場條件', 'Entry rules')} rules={draft[entryKey] as Rule}
        counts={counts} choices={choices} onChange={(rule) => patch({ [entryKey]: rule })} />
    </Core>
    <Core title={msg('硬停損與獲利管理', 'Hard stop & profit management')}>
      <div className="studio-fields">
        <NumberField label={msg('硬停損 ATR 倍數', 'Hard stop ATR multiple')} min={0.5} max={5}
          value={stop.atr_multiple} onChange={(atr_multiple) => patchStop({ atr_multiple })} />
        <Check checked={stop.breakeven_at_r !== undefined} onChange={(enabled) => patchStop({ breakeven_at_r: enabled ? 2 : undefined })}>
          {msg('獲利後推至保本', 'Move stop to breakeven')}
        </Check>
        {stop.breakeven_at_r !== undefined && <NumberField label={msg('保本觸發（R）', 'Breakeven trigger (R)')}
          min={0} value={stop.breakeven_at_r} onChange={(breakeven_at_r) => patchStop({ breakeven_at_r })} />}
        <Check checked={Boolean(stop.partial_take_profit)} onChange={(enabled) =>
          patchStop({ partial_take_profit: enabled ? { at_r: 3, fraction: 0.5 } : undefined })}>
          {msg('分批停利', 'Partial take-profit')}
        </Check>
        {stop.partial_take_profit && <>
          <NumberField label={msg('分批停利觸發（R）', 'Partial profit trigger (R)')} min={0}
            value={stop.partial_take_profit.at_r} onChange={(at_r) =>
              patchStop({ partial_take_profit: { fraction: stop.partial_take_profit!.fraction, at_r } })} />
          <NumberField label={msg('分批出場比例（%）', 'Partial exit share (%)')} min={0} max={100}
            value={stop.partial_take_profit.fraction === '' || Number.isNaN(Number(stop.partial_take_profit.fraction)) ?
              '' : Number((Number(stop.partial_take_profit.fraction) * 100).toPrecision(12))}
            onChange={(value) => patchStop({ partial_take_profit: {
              at_r: stop.partial_take_profit!.at_r, fraction: value === '' ? '' : Number(value) / 100,
            } })} />
        </>}
      </div>
    </Core>
    <Core title={msg('條件出場與持有期限', 'Conditional exits & holding limit')}>
      <div className="studio-fields">
        <NumberField label={msg('最大持有天數', 'Maximum holding days')} min={1} max={2520} step={1}
          value={exits.max_holding_bars} onChange={(max_holding_bars) => patch({ exits: { ...exits, max_holding_bars } })} />
      </div>
      <RuleRows section="exits" path="exits.any" label={msg('出場條件（任一符合）', 'Exit rules (any match)')} rules={exits.any}
        counts={counts} choices={choices} onChange={(any) => patch({ exits: { ...exits, any: any as Rule[] } })} />
    </Core>
    <Override title={msg('同時持倉上限', 'Concurrent position cap')} enabled={Boolean(concurrency)}
      onChange={(enabled) => patch({ concurrency: enabled ? { max_open_positions: 3 } : undefined })}>
      <NumberField label={msg('同時可持有的標的數', 'Maximum open positions')} min={1} max={1000} step={1}
        value={concurrency?.max_open_positions} onChange={(max_open_positions) => patch({ concurrency: { max_open_positions } })} />
    </Override>
    <Override title={msg('開盤追價上限', 'Opening chase limit')} enabled={Boolean(chase)}
      onChange={(enabled) => patch({ chase: enabled ? { max_chase_pct: 3 } : undefined })}>
      <NumberField label={msg('相對訊號收盤價的最大漲幅（%）', 'Maximum premium to signal close (%)')} min={0} max={100}
        value={chase?.max_chase_pct} onChange={(max_chase_pct) => patch({ chase: { max_chase_pct } })} />
    </Override>
    <Override title={msg('停損冷卻與連敗保護', 'Stop cooldown & loss-streak protection')} enabled={Boolean(protection)}
      onChange={(enabled) => patch({ protection: enabled ? { cooldown_bars: 3, consecutive_losses: 3, pause_bars: 5 } : undefined })}>
      <NumberField label={msg('同一標的停損後冷卻日數', 'Post-stop cooldown (sessions)')} min={0} max={2520} step={1}
        value={protection?.cooldown_bars ?? 0} onChange={(cooldown_bars) => patch({ protection: { ...protection, cooldown_bars } })} />
      <Check checked={protection?.consecutive_losses !== undefined} onChange={(enabled) => patch({
        protection: { ...protection, consecutive_losses: enabled ? 3 : undefined, pause_bars: enabled ? 5 : undefined },
      })}>{msg('連續虧損後僅掃描', 'Scan only after consecutive losses')}</Check>
      {protection?.consecutive_losses !== undefined && <>
        <NumberField label={msg('連續虧損筆數', 'Consecutive losses')} min={1} max={1000} step={1}
          value={protection.consecutive_losses} onChange={(consecutive_losses) => patch({ protection: { ...protection, consecutive_losses } })} />
        <NumberField label={msg('回測暫停開倉日數', 'Backtest entry pause (sessions)')} min={1} max={2520} step={1}
          value={protection.pause_bars} onChange={(pause_bars) => patch({ protection: { ...protection, pause_bars } })} />
      </>}
      <p className="studio-meta">{msg('回測會在暫停期間停止開新倉。實際交易模式由執行器管理。',
        'The backtest pauses new entries for the configured interval. The executor controls live trading modes.')}</p>
    </Override>
  </div>;
}

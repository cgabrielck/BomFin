import { useEffect, useId, useRef, useState, type FormEvent, type JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { PencilIcon } from '../../shared/ui/Icons';
import {
  CHART_INDICATOR_CATALOG,
  DEFAULT_SELECTED_INDICATORS,
  DEFAULT_SELECTED_RULES,
  PRACTICAL_RULE_CATALOG,
} from './strategyCatalog';
import { parseStrategySentence, type ParsedStrategyResult } from './strategySentenceParser';
import {
  VIEW_PRESETS,
  type ChartIndicatorId,
  type PracticalRuleId,
  type ViewPresetDef,
  type ViewPresetId,
} from './types';

export interface ViewPresetsBarProps {
  activePreset: ViewPresetId | null;
  presetQueries: Partial<Record<ViewPresetId, string>>;
  onApplyPreset(presetId: ViewPresetId, query: string): void;
  onSetPresetQuery(presetId: ViewPresetId, query: string | null): void;
  onCleanChart(): void;
  onResetDefaults(): void;
  selectedIndicators?: readonly ChartIndicatorId[];
  selectedRules?: readonly PracticalRuleId[];
  customPanelOpen?: boolean;
  strategySentence?: string;
  onToggleIndicator?(id: ChartIndicatorId): void;
  onToggleRule?(id: PracticalRuleId): void;
  onSetSelectedRules?(rules: PracticalRuleId[]): void;
  onCustomPanelOpenChange?(open: boolean): void;
  onApplyStrategySentence?(result: ParsedStrategyResult, rawSentence: string): void;
}

export function ViewPresetsBar({
  activePreset,
  presetQueries,
  onApplyPreset,
  onSetPresetQuery,
  onCleanChart,
  onResetDefaults,
  selectedIndicators,
  selectedRules,
  customPanelOpen,
  strategySentence,
  onToggleIndicator,
  onToggleRule,
  onSetSelectedRules,
  onCustomPanelOpenChange,
  onApplyStrategySentence,
}: ViewPresetsBarProps): JSX.Element {
  const { msg } = useI18n();
  const customPanelId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);

  const [localPanelOpen, setLocalPanelOpen] = useState(false);
  const [localIndicators, setLocalIndicators] = useState<ChartIndicatorId[]>(() => [
    ...DEFAULT_SELECTED_INDICATORS,
  ]);
  const [localRules, setLocalRules] = useState<PracticalRuleId[]>(() => [
    ...DEFAULT_SELECTED_RULES,
  ]);
  const [draft, setDraft] = useState(strategySentence ?? '');
  const [refiningPresetId, setRefiningPresetId] = useState<ViewPresetId | null>(null);
  const [lastParsed, setLastParsed] = useState<ParsedStrategyResult | null>(null);

  useEffect(() => {
    if (strategySentence !== undefined) {
      setDraft(strategySentence);
    }
  }, [strategySentence]);

  const isCustomPanelOpen = customPanelOpen ?? localPanelOpen;
  const activeIndicators = selectedIndicators ?? localIndicators;
  const activeRules = selectedRules ?? localRules;

  const defaultQuery = (preset: ViewPresetDef) => msg(preset.defaultQueryZh, preset.defaultQueryEn);
  const queryFor = (preset: ViewPresetDef) => presetQueries[preset.id] ?? defaultQuery(preset);
  const active = VIEW_PRESETS.find(({ id }) => id === activePreset);

  function toggleCustomPanel() {
    const next = !isCustomPanelOpen;
    if (customPanelOpen === undefined) setLocalPanelOpen(next);
    onCustomPanelOpenChange?.(next);
  }

  function handleToggleIndicator(id: ChartIndicatorId) {
    if (selectedIndicators === undefined) {
      setLocalIndicators((prev) =>
        prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
      );
    }
    onToggleIndicator?.(id);
  }

  function handleToggleRule(id: PracticalRuleId) {
    if (selectedRules === undefined) {
      setLocalRules((prev) =>
        prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
      );
    }
    onToggleRule?.(id);
  }

  function handleSetRules(nextRules: PracticalRuleId[]) {
    if (selectedRules === undefined) {
      setLocalRules(nextRules);
    }
    onSetSelectedRules?.(nextRules);
  }

  function handleSubmitSentence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = draft.trim();
    const result = parseStrategySentence(trimmed);
    setLastParsed(result);

    if (refiningPresetId) {
      const preset = VIEW_PRESETS.find(({ id }) => id === refiningPresetId);
      if (preset) {
        const fallback = defaultQuery(preset);
        onSetPresetQuery(preset.id, trimmed && trimmed !== fallback ? trimmed : null);
      }
      setRefiningPresetId(null);
    }

    if (onApplyStrategySentence) {
      onApplyStrategySentence(result, trimmed);
    } else if (result.isClean) {
      onCleanChart();
      if (selectedIndicators === undefined) setLocalIndicators([]);
      if (selectedRules === undefined) setLocalRules([]);
    } else if (result.matched) {
      if (selectedIndicators === undefined && result.indicators) {
        setLocalIndicators((prev) => {
          const next = [...prev];
          for (const id of result.indicators!) {
            if (!next.includes(id)) next.push(id);
          }
          return next;
        });
      }
      if (selectedRules === undefined && result.rules) {
        setLocalRules((prev) => {
          const next = [...prev];
          for (const id of result.rules!) {
            if (!next.includes(id)) next.push(id);
          }
          return next;
        });
      }
    }
  }

  function handleApplyPreset(preset: ViewPresetDef) {
    const query = queryFor(preset);
    setRefiningPresetId(null);
    setLastParsed(null);
    if (selectedIndicators === undefined) {
      setLocalIndicators(preset.indicators ? [...preset.indicators] : [...DEFAULT_SELECTED_INDICATORS]);
    }
    if (selectedRules === undefined) {
      setLocalRules(preset.rules ? [...preset.rules] : [...DEFAULT_SELECTED_RULES]);
    }
    onApplyPreset(preset.id, query);
  }

  function handleEditPreset(preset: ViewPresetDef) {
    const query = queryFor(preset);
    setRefiningPresetId(preset.id);
    setDraft(query);
    setLastParsed(null);
    inputRef.current?.focus();
  }

  const parseNoteText = lastParsed
    ? msg(lastParsed.summaryZh, lastParsed.summaryEn)
    : active
      ? queryFor(active)
      : msg(
          '可輸入自然語言條件（例如：「Stage 2 + VCP + AVWAP + RSI 14」或「純淨 K 線」），即時同步圖層、指標與實戰規則。',
          'Enter strategy keywords (e.g. "Stage 2 + VCP + AVWAP + RSI 14" or "clean") to sync layers, indicators, and rules.',
        );

  return (
    <section className="cockpit-view-presets" aria-label={msg('策略條件與圖表預設', 'Strategy conditions & chart presets')}>
      {/* Row 1: Deterministic strategy sentence bar */}
      <form className="cockpit-strategy-form" onSubmit={handleSubmitSentence}>
        <input
          ref={inputRef}
          className="input"
          type="text"
          data-testid="cockpit-sentence-input"
          aria-label={msg('輸入策略條件或指標關鍵字', 'Enter strategy conditions or indicator keywords')}
          placeholder={msg(
            '例如：Stage 2 + VCP + AVWAP + 2R + RSI 14（或「純淨」）',
            'e.g. Stage 2 + VCP + AVWAP + 2R + RSI 14 (or "clean")',
          )}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button
          type="submit"
          className="btn btn-primary btn-sm"
          data-testid="cockpit-apply-sentence-btn"
        >
          {msg('套用條件', 'Apply')}
        </button>
        <button
          type="button"
          className={'cockpit-tool-btn' + (isCustomPanelOpen ? ' active' : '')}
          data-testid="cockpit-custom-toggle-btn"
          aria-expanded={isCustomPanelOpen}
          aria-controls={customPanelId}
          onClick={toggleCustomPanel}
        >
          {msg('自訂條件／指標', 'Custom Rules / Indicators')}
        </button>
      </form>

      {/* Row 2: Quick preset chips + actions + parse note */}
      <div className="cockpit-presets-row">
        <div className="cockpit-quick-chips">
          {VIEW_PRESETS.map((preset) => {
            const label = msg(preset.labelZh, preset.labelEn);
            const isActive = activePreset === preset.id;
            const editing = refiningPresetId === preset.id;
            return (
              <span key={preset.id} className={'cockpit-preset-chip' + (isActive ? ' active' : '')}>
                <button
                  type="button"
                  className={'cockpit-chip-btn' + (isActive ? ' active' : '')}
                  aria-pressed={isActive}
                  title={msg(preset.descriptionZh, preset.descriptionEn)}
                  data-testid={'cockpit-preset-' + preset.id}
                  onClick={() => handleApplyPreset(preset)}
                >
                  {label}
                </button>
                <button
                  type="button"
                  className={'cockpit-chip-btn cockpit-chip-edit' + (editing ? ' editing' : '')}
                  aria-label={msg('編輯條件 · ' + label, 'Edit conditions · ' + label)}
                  aria-pressed={editing}
                  data-testid={'cockpit-preset-edit-' + preset.id}
                  onClick={() => handleEditPreset(preset)}
                >
                  <PencilIcon width={13} height={13} />
                </button>
              </span>
            );
          })}
        </div>
        <div className="cockpit-preset-actions">
          <button
            type="button"
            className="cockpit-tool-btn"
            onClick={() => {
              setRefiningPresetId(null);
              setLastParsed(null);
              if (selectedIndicators === undefined) setLocalIndicators([]);
              if (selectedRules === undefined) setLocalRules([]);
              onCleanChart();
            }}
          >
            {msg('清空圖層', 'Clean chart')}
          </button>
          <button
            type="button"
            className="cockpit-tool-btn"
            onClick={() => {
              setRefiningPresetId(null);
              setLastParsed(null);
              setDraft('');
              if (selectedIndicators === undefined) setLocalIndicators([...DEFAULT_SELECTED_INDICATORS]);
              if (selectedRules === undefined) setLocalRules([...DEFAULT_SELECTED_RULES]);
              onResetDefaults();
            }}
          >
            {msg('恢復預設', 'Reset defaults')}
          </button>
        </div>
      </div>

      <p
        className={'cockpit-parse-note' + (lastParsed && !lastParsed.matched ? ' tone-warn' : '')}
        data-testid="cockpit-parse-note"
      >
        {parseNoteText}
      </p>

      {/* Row 3: Collapsible custom rules & indicators matrix */}
      <div
        id={customPanelId}
        className="cockpit-custom-panel"
        data-testid="cockpit-custom-panel"
        hidden={!isCustomPanelOpen}
      >
        <div className="cockpit-custom-cols">
          <div className="cockpit-custom-col">
            <div className="cockpit-custom-head">
              <strong>
                {msg(
                  `實戰規則檢核（${activeRules.length}/${PRACTICAL_RULE_CATALOG.length}）`,
                  `Practical Rules (${activeRules.length}/${PRACTICAL_RULE_CATALOG.length})`,
                )}
              </strong>
              <div className="cockpit-quick-chips">
                <button
                  type="button"
                  className="cockpit-tool-btn"
                  data-testid="cockpit-rules-select-all"
                  onClick={() => handleSetRules(PRACTICAL_RULE_CATALOG.map((rule) => rule.id))}
                >
                  {msg('全選', 'Select All')}
                </button>
                <button
                  type="button"
                  className="cockpit-tool-btn"
                  data-testid="cockpit-rules-core-defaults"
                  onClick={() => handleSetRules([...DEFAULT_SELECTED_RULES])}
                >
                  {msg('核心預設', 'Core Defaults')}
                </button>
              </div>
            </div>
            <div className="cockpit-chk-list">
              {PRACTICAL_RULE_CATALOG.map((rule) => {
                const checked = activeRules.includes(rule.id);
                return (
                  <label key={rule.id} className="cockpit-chk-item">
                    <input
                      type="checkbox"
                      data-testid={'cockpit-rule-chk-' + rule.id}
                      checked={checked}
                      onChange={() => handleToggleRule(rule.id)}
                    />
                    <span>{msg(rule.titleZh, rule.titleEn)}</span>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="cockpit-custom-col">
            <div className="cockpit-custom-head">
              <strong>
                {msg(
                  `圖表指標與副圖（${activeIndicators.length}/${CHART_INDICATOR_CATALOG.length}）`,
                  `Chart Indicators & Subpanes (${activeIndicators.length}/${CHART_INDICATOR_CATALOG.length})`,
                )}
              </strong>
            </div>
            <div className="cockpit-chk-list">
              {CHART_INDICATOR_CATALOG.map((ind) => {
                const checked = activeIndicators.includes(ind.id);
                const groupTag = ind.group === 'subpane'
                  ? msg('副圖', 'Subpane')
                  : ind.group === 'linked'
                    ? msg('圖層連動', 'Linked')
                    : null;
                return (
                  <label key={ind.id} className="cockpit-chk-item">
                    <input
                      type="checkbox"
                      data-testid={'cockpit-ind-chk-' + ind.id}
                      checked={checked}
                      onChange={() => handleToggleIndicator(ind.id)}
                    />
                    <span>{msg(ind.labelZh, ind.labelEn)}</span>
                    {groupTag && (
                      <span className={'cockpit-ind-tag' + (ind.group === 'subpane' ? ' is-subpane' : '')}>
                        {groupTag}
                      </span>
                    )}
                  </label>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

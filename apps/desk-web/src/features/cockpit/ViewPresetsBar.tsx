import { useId, useState, type JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { PencilIcon } from '../../shared/ui/Icons';
import { VIEW_PRESETS, type ViewPresetDef, type ViewPresetId } from './types';

export interface ViewPresetsBarProps {
  activePreset: ViewPresetId | null;
  presetQueries: Partial<Record<ViewPresetId, string>>;
  onApplyPreset(presetId: ViewPresetId, query: string): void;
  onSetPresetQuery(presetId: ViewPresetId, query: string | null): void;
  onCleanChart(): void;
  onResetDefaults(): void;
}

export function ViewPresetsBar({
  activePreset, presetQueries, onApplyPreset, onSetPresetQuery, onCleanChart, onResetDefaults,
}: ViewPresetsBarProps): JSX.Element {
  const { msg } = useI18n();
  const editorId = useId();
  const [editor, setEditor] = useState<{ preset: ViewPresetDef; draft: string } | null>(null);
  const defaultQuery = (preset: ViewPresetDef) => msg(preset.defaultQueryZh, preset.defaultQueryEn);
  const queryFor = (preset: ViewPresetDef) => presetQueries[preset.id] ?? defaultQuery(preset);
  const active = VIEW_PRESETS.find(({ id }) => id === activePreset);

  return (
    <section className="inspector-card cockpit-view-presets" aria-label={msg('圖表預設', 'Chart presets')}>
      <div className="inspector-action-buttons">
        {VIEW_PRESETS.map((preset) => {
          const label = msg(preset.labelZh, preset.labelEn);
          const editing = editor?.preset.id === preset.id;
          return (
            <span key={preset.id} className="cockpit-preset">
              <button
                type="button"
                className={'btn btn-sm ' + (activePreset === preset.id ? 'btn-primary' : 'btn-secondary')}
                aria-pressed={activePreset === preset.id}
                title={msg(preset.descriptionZh, preset.descriptionEn)}
                data-testid={'cockpit-preset-' + preset.id}
                onClick={() => {
                  setEditor(null);
                  onApplyPreset(preset.id, queryFor(preset));
                }}
              >
                {label}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                aria-label={msg('編輯條件 · ' + label, 'Edit conditions · ' + label)}
                aria-expanded={editing}
                aria-controls={editing ? editorId : undefined}
                data-testid={'cockpit-preset-edit-' + preset.id}
                onClick={() => setEditor(editing ? null : { preset, draft: queryFor(preset) })}
              >
                <PencilIcon width={14} height={14} />
              </button>
            </span>
          );
        })}
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
          setEditor(null);
          onCleanChart();
        }}>
          {msg('清空圖層', 'Clean chart')}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
          setEditor(null);
          onResetDefaults();
        }}>
          {msg('恢復預設', 'Reset defaults')}
        </button>
      </div>
      {editor ? (
        <form id={editorId} className="inspector-action-buttons" onSubmit={(event) => {
          event.preventDefault();
          const query = editor.draft.trim();
          const fallback = defaultQuery(editor.preset);
          onSetPresetQuery(editor.preset.id, query && query !== fallback ? query : null);
          onApplyPreset(editor.preset.id, query || fallback);
          setEditor(null);
        }}>
          <input
            className="input"
            type="text"
            autoFocus
            aria-label={msg('細化預設條件', 'Refine preset conditions')}
            placeholder={defaultQuery(editor.preset)}
            value={editor.draft}
            onChange={(event) => setEditor({ ...editor, draft: event.target.value })}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.stopPropagation();
                setEditor(null);
              }
            }}
          />
          <button type="submit" className="btn btn-primary btn-sm">{msg('套用', 'Apply')}</button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditor(null)}>
            {msg('取消', 'Cancel')}
          </button>
        </form>
      ) : active && (
        <p className="tiny muted-copy">{queryFor(active)}</p>
      )}
    </section>
  );
}

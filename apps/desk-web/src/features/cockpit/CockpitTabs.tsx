import { useId, useRef, type JSX, type KeyboardEvent, type ReactNode } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { CockpitVerdictBar, type CockpitVerdictBarProps } from './CockpitVerdictBar';
import { ViewPresetsBar, type ViewPresetsBarProps } from './ViewPresetsBar';
import type { CockpitTabId } from './types';

const TABS: readonly [CockpitTabId, string, string][] = [
  ['checkup', '白話健檢', 'Plain checkup'],
  ['ai', 'AI 重點與風險', 'AI focus and risks'],
  ['news', '個股新聞', 'Stock news'],
  ['sizing', '部位試算', 'Position sizing'],
  ['status', '資料狀態', 'Data status'],
];

export interface CockpitTabsProps {
  verdict: CockpitVerdictBarProps;
  presets: ViewPresetsBarProps;
  activeTab: CockpitTabId;
  onTabChange(tab: CockpitTabId): void;
  panels: Record<CockpitTabId, ReactNode>;
  children?: ReactNode;
}

export function CockpitTabs({
  verdict, presets, activeTab, onTabChange, panels, children,
}: CockpitTabsProps): JSX.Element {
  const { msg } = useI18n();
  const id = useId();
  const buttons = useRef<Partial<Record<CockpitTabId, HTMLButtonElement>>>({});

  function handleTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    let nextIndex: number;
    switch (event.key) {
      case 'ArrowRight': nextIndex = (index + 1) % TABS.length; break;
      case 'ArrowLeft': nextIndex = (index - 1 + TABS.length) % TABS.length; break;
      case 'Home': nextIndex = 0; break;
      case 'End': nextIndex = TABS.length - 1; break;
      default: return;
    }
    event.preventDefault();
    const next = TABS[nextIndex][0];
    onTabChange(next);
    buttons.current[next]?.focus();
  }

  return (
    <section className="cockpit-workspace">
      <div className="cockpit-strategy-card">
        <ViewPresetsBar {...presets} />
        <CockpitVerdictBar {...verdict} />
      </div>
      {children}
      <div className="cockpit-deck-card">
        <div
          role="tablist"
          aria-label={msg('個股決策頁籤', 'Stock decision tabs')}
          className="cockpit-tab-bar"
        >
          {TABS.map(([tab, zh, en], index) => (
            <button
              key={tab}
              ref={(button) => {
                if (button) buttons.current[tab] = button;
                else delete buttons.current[tab];
              }}
              type="button"
              role="tab"
              id={id + '-tab-' + tab}
              aria-selected={activeTab === tab}
              aria-controls={id + '-panel-' + tab}
              tabIndex={activeTab === tab ? 0 : -1}
              data-testid={'cockpit-tab-' + tab}
              className={'cockpit-tab-btn' + (activeTab === tab ? ' active' : '')}
              onClick={() => onTabChange(tab)}
              onKeyDown={(event) => handleTabKey(event, index)}
            >
              {msg(zh, en)}
            </button>
          ))}
        </div>
        {TABS.map(([tab]) => (
          <section
            key={tab}
            role="tabpanel"
            id={id + '-panel-' + tab}
            aria-labelledby={id + '-tab-' + tab}
            tabIndex={activeTab === tab ? 0 : -1}
            data-testid={'cockpit-panel-' + tab}
            className="cockpit-tab-panel"
            hidden={activeTab !== tab}
          >
            {panels[tab]}
          </section>
        ))}
      </div>
    </section>
  );
}

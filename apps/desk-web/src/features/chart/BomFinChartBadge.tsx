import type { JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { BomFinMarkSvg } from '../../shared/ui/BomFinMarkSvg';

/**
 * BomFin (BF) chart watermark badge — Style 3C (45° chamfered geometric wireframe).
 * Rendered non-interactively at the bottom-left corner of the candlestick pane.
 */
export function BomFinChartBadge(): JSX.Element {
  const { msg } = useI18n();
  return (
    <div
      className="bomfin-chart-badge"
      data-testid="bomfin-chart-badge"
      aria-label={msg('BomFin 圖表', 'BomFin Chart')}
    >
      <BomFinMarkSvg
        size={28}
        darkBackdrop="#12171F"
        lightBackdrop="#FFFFFF"
        darkBackdropOpacity={0.62}
        lightBackdropOpacity={0.78}
      />
    </div>
  );
}

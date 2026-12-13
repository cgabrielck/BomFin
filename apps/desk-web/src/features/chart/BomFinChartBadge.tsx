import type { JSX } from 'react';
import { useTheme } from '../../app/ThemeContext';

/**
 * BomFin (BF) chart watermark badge — Style 3C (45° chamfered geometric wireframe).
 * Rendered non-interactively at the bottom-left corner of the candlestick pane.
 */
export function BomFinChartBadge(): JSX.Element {
  const { theme } = useTheme();
  const isDark = theme === 'dark';
  const stroke = isDark ? '#CBD5E1' : '#0F172A';
  const backdrop = isDark ? '#12171F' : '#FFFFFF';

  return (
    <div
      className="bomfin-chart-badge"
      data-testid="bomfin-chart-badge"
      aria-label="BomFin Chart"
    >
      <svg
        width="28"
        height="28"
        viewBox="0 0 64 64"
        fill="none"
        aria-hidden="true"
      >
        <rect
          x="5"
          y="5"
          width="54"
          height="54"
          rx="10"
          fill={backdrop}
          fillOpacity={isDark ? 0.62 : 0.78}
          stroke={stroke}
          strokeWidth="3.6"
        />
        <path
          d="M14.5 17.5 V46.5"
          stroke={stroke}
          strokeWidth="4.5"
          strokeLinecap="butt"
        />
        <path
          d="M20 19.7 H29.2 L32.8 23.3 V25.8 L29.4 29.2 H14.5"
          stroke={stroke}
          strokeWidth="4.3"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        <path
          d="M14.5 34.4 H30.2 L34 38.2 V40.5 L30.2 44.3 H20"
          stroke={stroke}
          strokeWidth="4.3"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        <path
          d="M40.5 46.5 V19.7 H50.8"
          stroke={stroke}
          strokeWidth="4.5"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        <path
          d="M45.2 32 H50.5"
          stroke={stroke}
          strokeWidth="4.3"
          strokeLinecap="butt"
        />
      </svg>
    </div>
  );
}

import type { JSX } from 'react';
import { useTheme } from '../../app/ThemeContext';

/**
 * BR chamfered geometric monogram badge (matches BomFinChartBadge Style 3C).
 * Displayed beside the 自動交易控制台 title lockup.
 */
export function BrMonogramBadge(): JSX.Element {
  const { theme } = useTheme();
  const isDark = theme === 'dark';
  const stroke = isDark ? '#CBD5E1' : '#0F172A';
  const backdrop = isDark ? '#151A22' : '#FFFFFF';

  return (
    <span className="swing-br-logo" data-testid="br-monogram-badge" aria-hidden="true">
      <svg width="30" height="30" viewBox="0 0 64 64" fill="none">
        <rect
          x="5"
          y="5"
          width="54"
          height="54"
          rx="10"
          fill={backdrop}
          stroke={stroke}
          strokeWidth="3.6"
        />
        {/* B stem & 45-degree chamfered upper/lower bowls */}
        <path d="M13.5 17.5 V46.5" stroke={stroke} strokeWidth="4.4" strokeLinecap="butt" />
        <path
          d="M18.5 19.7 H26.8 L30.2 23.1 V25.8 L26.8 29.2 H13.5"
          stroke={stroke}
          strokeWidth="4.2"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        <path
          d="M13.5 34.4 H27.6 L31.2 38.0 V40.7 L27.6 44.3 H18.5"
          stroke={stroke}
          strokeWidth="4.2"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        {/* R stem, chamfered upper bowl & diagonal leg */}
        <path d="M37.5 46.5 V17.5" stroke={stroke} strokeWidth="4.4" strokeLinecap="butt" />
        <path
          d="M37.5 19.7 H47.2 L50.8 23.3 V27.6 L47.2 31.2 H37.5"
          stroke={stroke}
          strokeWidth="4.2"
          strokeLinecap="butt"
          strokeLinejoin="miter"
          fill="none"
        />
        <path
          d="M44.2 31.2 L51.2 46.5"
          stroke={stroke}
          strokeWidth="4.4"
          strokeLinecap="butt"
        />
      </svg>
    </span>
  );
}

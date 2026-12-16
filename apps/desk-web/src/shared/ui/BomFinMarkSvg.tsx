import type { JSX } from 'react';
import { useTheme } from '../../app/ThemeContext';

interface BomFinMarkSvgProps {
  size?: number;
  darkBackdrop?: string;
  lightBackdrop?: string;
  darkBackdropOpacity?: number;
  lightBackdropOpacity?: number;
}

/**
 * Canonical BomFin (BF) Style 3C monogram SVG (45° chamfered geometric wireframe).
 * Shared by chart watermarks and console heading lockups to keep brand marks identical.
 */
export function BomFinMarkSvg({
  size = 28,
  darkBackdrop = '#12171F',
  lightBackdrop = '#FFFFFF',
  darkBackdropOpacity = 1,
  lightBackdropOpacity = 1,
}: BomFinMarkSvgProps): JSX.Element {
  const { theme } = useTheme();
  const isDark = theme === 'dark';
  const stroke = isDark ? '#CBD5E1' : '#0F172A';
  const backdrop = isDark ? darkBackdrop : lightBackdrop;
  const fillOpacity = isDark ? darkBackdropOpacity : lightBackdropOpacity;

  return (
    <svg width={size} height={size} viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <rect
        x="5"
        y="5"
        width="54"
        height="54"
        rx="10"
        fill={backdrop}
        fillOpacity={fillOpacity}
        stroke={stroke}
        strokeWidth="3.6"
      />
      <path d="M14.5 17.5 V46.5" stroke={stroke} strokeWidth="4.5" strokeLinecap="butt" />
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
      <path d="M45.2 32 H50.5" stroke={stroke} strokeWidth="4.3" strokeLinecap="butt" />
    </svg>
  );
}

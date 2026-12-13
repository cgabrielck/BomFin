import type { SVGProps } from 'react';

type IconProps = SVGProps<SVGSVGElement>;

const BASE_PROPS: IconProps = {
  width: 16,
  height: 16,
  viewBox: '0 0 16 16',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.5,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
};

export function OverviewIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <rect x="2" y="2" width="5" height="5" rx="1" />
      <rect x="9" y="2" width="5" height="5" rx="1" />
      <rect x="2" y="9" width="5" height="5" rx="1" />
      <rect x="9" y="9" width="5" height="5" rx="1" />
    </svg>
  );
}

export function StockIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M2 12.5h12" />
      <path d="M3.5 9.5 6.5 6.5 9 8.5 13 4" />
      <path d="M10.5 4H13v2.5" />
    </svg>
  );
}

export function ResearchIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M4 2h5.5L13 5.5V14H4V2Z" />
      <path d="M9.5 2v3.5H13" />
      <path d="M6 8h5" />
      <path d="M6 10.75h3.5" />
    </svg>
  );
}

export function StrategyIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M6 2.5h4" />
      <path d="M6.75 2.5v3.75L3.25 12.25A1 1 0 0 0 4.1 13.75h7.8a1 1 0 0 0 .85-1.5L9.25 6.25V2.5" />
      <path d="M5.25 9.75h5.5" />
    </svg>
  );
}

export function AccountIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <rect x="2" y="3.5" width="12" height="9" rx="1.25" />
      <path d="M2 6.5h12" />
      <path d="M10.5 9.5h1.5" />
    </svg>
  );
}

export function OptionsIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M2.5 3v10h11" />
      <path d="M4.5 10.5h3.5l4.5-5.5" />
      <circle cx="8" cy="10.5" r="1" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function ChatIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M2.5 3.5h11v7.5H6.5l-3 2.5V11h-1V3.5Z" />
      <path d="M5.5 6.5h5" />
      <path d="M5.5 8.75h3.25" />
    </svg>
  );
}

export function SearchIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <circle cx="7" cy="7" r="4.25" />
      <path d="m10.25 10.25 3.25 3.25" />
    </svg>
  );
}

export function SunIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <circle cx="8" cy="8" r="2.75" />
      <path d="M8 1.75v1.5" />
      <path d="M8 12.75v1.5" />
      <path d="M1.75 8h1.5" />
      <path d="M12.75 8h1.5" />
      <path d="m3.6 3.6 1.05 1.05" />
      <path d="m11.35 11.35 1.05 1.05" />
      <path d="m12.4 3.6-1.05 1.05" />
      <path d="m4.65 11.35-1.05 1.05" />
    </svg>
  );
}

export function MoonIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M12.75 9.9A5.25 5.25 0 0 1 6.1 3.25a5.5 5.5 0 1 0 6.65 6.65Z" />
    </svg>
  );
}

export function MoonStarIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M11.6 10.8A4.8 4.8 0 0 1 5.2 4.4a4.8 4.8 0 1 0 6.4 6.4Z" />
      <path d="M11.8 2.6v2.6" />
      <path d="M10.5 3.9h2.6" />
    </svg>
  );
}

export function SunMoonIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <circle cx="6.2" cy="8" r="2.4" />
      <path d="M6.2 3.2v1.1M6.2 11.7v1.1M1.4 8h1.1" />
      <path d="M13.8 10.6a3.4 3.4 0 0 1-3.3-4.3 3.4 3.4 0 1 0 3.3 4.3Z" />
    </svg>
  );
}

export function CloseIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="m4 4 8 8" />
      <path d="m12 4-8 8" />
    </svg>
  );
}

export function RefreshIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M13 8a5 5 0 1 1-1.35-3.4" />
      <path d="M13 2.5v2.75h-2.75" />
    </svg>
  );
}

export function AlertIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M8 2.25 14 13H2L8 2.25Z" />
      <path d="M8 6.25v3.25" />
      <circle cx="8" cy="11.25" r="0.6" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function ExpandIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M9.5 2.5h4v4" />
      <path d="M13.5 2.5 9 7" />
      <path d="M6.5 13.5h-4v-4" />
      <path d="M2.5 13.5 7 9" />
    </svg>
  );
}

export function CompressIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M13.5 6.5h-4v-4" />
      <path d="M9.5 6.5 14 2" />
      <path d="M2.5 9.5h4v4" />
      <path d="M6.5 9.5 2 14" />
    </svg>
  );
}

export function RulerIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M2.5 11 11 2.5l2.5 2.5L5 13.5 2.5 11Z" />
      <path d="m7.25 6.25 1.25 1.25" />
      <path d="m5.5 8 1.25 1.25" />
      <path d="m9 4.5 1.25 1.25" />
    </svg>
  );
}

export function PencilIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M10.75 2.75 13.25 5.25 5.5 13H3v-2.5l7.75-7.75Z" />
      <path d="m9 4.5 2.5 2.5" />
    </svg>
  );
}

export function PinIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M8 13.75V9.5" />
      <path d="M5 3.25h6l-.75 4 1.5 2.25H4.25l1.5-2.25-.75-4Z" />
    </svg>
  );
}

export function GlobeIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M2.5 8h11" />
      <path d="M8 2.5c1.6 1.5 2.25 3.5 2.25 5.5S9.6 12 8 13.5C6.4 12 5.75 10 5.75 8S6.4 4 8 2.5Z" />
    </svg>
  );
}

export function TrashIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <path d="M3.25 4.5h9.5" />
      <path d="M6 2.75h4" />
      <path d="M4.5 4.5v8a1 1 0 0 0 1 1h5a1 1 0 0 0 1-1v-8" />
      <path d="M6.75 7v4" />
      <path d="M9.25 7v4" />
    </svg>
  );
}

export function AutoTradeIcon(props: IconProps) {
  return (
    <svg {...BASE_PROPS} {...props}>
      <rect x="2.25" y="2.25" width="11.5" height="11.5" rx="2" />
      <path d="M4.75 9.5 7 7.25 8.75 9 11.25 5.75" />
      <path d="M9.5 5.75h1.75V7.5" />
    </svg>
  );
}

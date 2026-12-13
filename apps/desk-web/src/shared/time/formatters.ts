export type DisplayTimezone = 'America/New_York' | 'Asia/Hong_Kong';

export const timezoneLabels = {
  'America/New_York': 'ET',
  'Asia/Hong_Kong': 'HKT',
} as const satisfies Record<DisplayTimezone, string>;

const clocks = {
  'America/New_York': makeClock('America/New_York'),
  'Asia/Hong_Kong': makeClock('Asia/Hong_Kong'),
};

function makeClock(timeZone: DisplayTimezone) {
  const time = { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } as const;
  return {
    time: new Intl.DateTimeFormat('en-GB', time),
    dateTime: new Intl.DateTimeFormat('sv-SE', {
      ...time, year: 'numeric', month: '2-digit', day: '2-digit',
    }),
  };
}

export function formatClock(epochMs: number, zone: DisplayTimezone) {
  return clocks[zone].time.format(epochMs);
}

export function formatTimestamp(value: number | string, zone: DisplayTimezone) {
  const epochMs = typeof value === 'number' ? value : Date.parse(value);
  if (!Number.isFinite(epochMs)) return '—';
  return `${clocks[zone].dateTime.format(epochMs)} ${timezoneLabels[zone]}`;
}

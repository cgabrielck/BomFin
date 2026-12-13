import { createContext, useContext, useState, type PropsWithChildren } from 'react';
import type { DisplayTimezone } from '../shared/time/formatters';

const storageKey = 'gabfin-timezone';
const defaultZone: DisplayTimezone = 'America/New_York';
const TimezoneContext = createContext<{ zone: DisplayTimezone; toggleZone: () => void } | null>(null);

function initialZone(): DisplayTimezone {
  try {
    return localStorage.getItem(storageKey) === 'Asia/Hong_Kong' ? 'Asia/Hong_Kong' : defaultZone;
  } catch {
    return defaultZone;
  }
}

export function TimezoneProvider({ children }: PropsWithChildren) {
  const [zone, setZone] = useState(initialZone);

  function toggleZone() {
    const next = zone === defaultZone ? 'Asia/Hong_Kong' : defaultZone;
    setZone(next);
    try {
      localStorage.setItem(storageKey, next);
    } catch {
      // The selected timezone still applies when storage is unavailable.
    }
  }

  return <TimezoneContext.Provider value={{ zone, toggleZone }}>{children}</TimezoneContext.Provider>;
}

export function useTimezone() {
  const value = useContext(TimezoneContext);
  if (!value) throw new Error('Timezone provider required');
  return value;
}

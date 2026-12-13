import { useCallback, useEffect, useState } from 'react';

export type Workspace = 'overview' | 'stock' | 'research' | 'strategies' | 'swing' | 'account' | 'options';

interface Route {
  tab: Workspace;
  symbol: string | null;
}

const overview: Route = { tab: 'overview', symbol: null };

function currentRoute(): Route {
  const hash = location.hash;
  switch (hash) {
    case '#research':
      return { tab: 'research', symbol: null };
    case '#strategies':
      return { tab: 'strategies', symbol: null };
    case '#swing':
      return { tab: 'swing', symbol: null };
    case '#account':
      return { tab: 'account', symbol: null };
    case '#options':
      return { tab: 'options', symbol: null };
  }

  const match = /^#(stock|research)\/(.+)$/.exec(hash);
  if (!match) return overview;
  try {
    return {
      tab: match[1] === 'stock' ? 'stock' : 'research',
      symbol: decodeURIComponent(match[2]).toUpperCase(),
    };
  } catch {
    return overview;
  }
}

export function useRoute(): Route & {
  navigate: (symbol: string | null) => void;
  navigateTab: (tab: Workspace, symbol?: string | null) => void;
} {
  const [route, setRoute] = useState(currentRoute);
  useEffect(() => {
    const change = () => setRoute(currentRoute());
    window.addEventListener('hashchange', change);
    return () => window.removeEventListener('hashchange', change);
  }, []);

  const navigate = useCallback((symbol: string | null) => {
    location.hash = symbol ? `stock/${encodeURIComponent(symbol.toUpperCase())}` : 'home';
  }, []);

  const navigateTab = useCallback((tab: Workspace, symbol?: string | null) => {
    switch (tab) {
      case 'overview':
        navigate(null);
        break;
      case 'stock':
        navigate(symbol || 'AAPL');
        break;
      case 'research':
        location.hash = symbol ? `research/${encodeURIComponent(symbol.toUpperCase())}` : 'research';
        break;
      case 'strategies':
      case 'swing':
      case 'account':
      case 'options':
        location.hash = tab;
        break;
    }
  }, [navigate]);

  return { ...route, navigate, navigateTab };
}

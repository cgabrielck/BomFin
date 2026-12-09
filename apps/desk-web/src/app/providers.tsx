import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PropsWithChildren } from 'react';
import { I18nProvider } from '../shared/i18n/I18nContext';
import { ServerSession } from './ServerSession';
import { ThemeProvider } from './ThemeContext';

const client = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: 30_000,
      gcTime: 60_000,
      refetchOnWindowFocus: false,
    },
  },
});

export function Providers({ children }: PropsWithChildren) {
  return (
    <QueryClientProvider client={client}>
      <I18nProvider>
        <ThemeProvider>
          <ServerSession>{children}</ServerSession>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}

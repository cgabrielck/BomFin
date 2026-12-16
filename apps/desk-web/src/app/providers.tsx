import { QueryClientProvider } from '@tanstack/react-query';
import type { PropsWithChildren } from 'react';
import { deskQueryClient } from '../shared/cache/deskCache';
import { I18nProvider } from '../shared/i18n/I18nContext';
import { ServerSession } from './ServerSession';
import { ThemeProvider } from './ThemeContext';

export function Providers({ children }: PropsWithChildren) {
  return (
    <QueryClientProvider client={deskQueryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ServerSession>{children}</ServerSession>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}

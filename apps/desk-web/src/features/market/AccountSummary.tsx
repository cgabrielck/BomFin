import { useQuery } from '@tanstack/react-query';
import { useServerSession } from '../../app/ServerSession';
import { useI18n } from '../../shared/i18n/I18nContext';
import { fetchDemoAccount } from '../../shared/transport/market';

export function AccountSummary() {
  const { mode } = useServerSession();
  const { msg } = useI18n();
  const account = useQuery({
    queryKey: ['demo-account'],
    queryFn: ({ signal }) => fetchDemoAccount(signal),
    enabled: mode === 'demo',
  });

  return (
    <div className="aside-panel">
      <div className="section-heading">
        <h3>{msg('帳戶摘要', 'Account Summary')}</h3>
        <span className="pill gray">
          {mode === 'demo' && account.isPending
            ? msg('帳戶摘要載入中', 'Loading account')
            : msg('帳戶未接入', 'Account Disconnected')}
        </span>
      </div>
      <p className="tiny">
        {msg(
          '沒有讀取券商帳戶；資金、持倉與損益保持未知。這個區塊不會阻塞選股或行情。',
          'No broker account is connected; cash, positions, and P&L remain unknown. Other views stay usable.',
        )}
      </p>
      {account.isError && (
        <p role="status" className="tiny">
          {msg(
            '示範帳戶回應失敗，其他區塊仍可使用。',
            'Demo account response failed; other sections remain usable.',
          )}
        </p>
      )}
    </div>
  );
}

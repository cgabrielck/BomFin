import { tMsg } from '../i18n/I18nContext';

interface DeskStock {
  symbol?: string | null;
  name?: string | null;
}

interface DeskHolding extends DeskStock {
  quantity: string;
  market_value?: string | null;
  unrealized_pl?: string | null;
}

export interface DeskView {
  mode: string; source: string; as_of: string | null; quality: string; controls_connected?: boolean;
  account: { equity: { amount: string; currency: string }; buying_power: { amount: string; currency: string } } | null;
  broker_observation?: { quality: string; reason: string | null; observation: {
    capture_id: string; source: string; as_of: string; received_at: string; complete: boolean; reasons: string[];
    account: { equity: string; buying_power: string; currency: string; cash?: string; status: string; trading_blocked: boolean; account_blocked: boolean };
    positions: (DeskHolding & { symbol: string; avg_entry_price?: string | null; mapping: string })[];
    orders: { broker_id: string; symbol: string; side: string; remaining_quantity: string; status: string; mapping: string }[];
    max_weight: string | null;
  } | null };
  cash?: string | null; day_pnl?: string | null; drawdown?: string | null; drawdown_reason?: string;
  gross_exposure?: string; paused: boolean; entry_ready: boolean; protection_authorized: boolean;
  mismatches: string[]; positions: (DeskHolding & { instrument_id: string; avg_entry_price?: string | null })[];
  lots?: (DeskHolding & { entry_id: string; instrument: string; entry_price?: string | null; strategy: string; policy: string })[];
  orders: (DeskStock & { order_id: string; intent_id: string; instrument: string; side: string; quantity: string; filled_quantity: string; fill_price: string | null; status: string })[];
}
export async function deskRequest<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  if (body !== undefined && (!navigator.onLine || document.visibilityState === 'hidden')) {
    throw new Error(tMsg(
      '離線或背景頁面不可操作；請重新連線並刷新狀態。',
      'Offline or background tab; reconnect and refresh before taking action.',
    ));
  }
  const nonce = document.cookie.split('; ').find(v => v.startsWith('__Host-gabfin_csrf='))?.split('=').slice(1).join('=');
  const response = await fetch(path, { method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store', signal,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'X-CSRF-Token': nonce ? decodeURIComponent(nonce) : '' },
    body: body === undefined ? undefined : JSON.stringify(body) });
  if (response.status === 401) {
    window.dispatchEvent(new Event('gabfin-session-expired'));
    throw new Error(tMsg('登入失效，請重新配對。', 'Session expired. Please pair again.'));
  }
  if (!response.ok) {
    throw new Error(
      response.status === 503
        ? tMsg('服務未配置或暫時不可用。', 'Service is unconfigured or temporarily unavailable.')
        : tMsg(`請求被拒絕 (${response.status})`, `Request rejected (${response.status})`),
    );
  }
  return response.json() as Promise<T>;
}

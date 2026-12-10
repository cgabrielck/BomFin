import type { MarketSnapshot, SubscriptionKey } from '../contracts/generated';
import { parseFrame, parseSnapshot } from '../contracts/validate-market';
import type { BrowserMarketFrame } from '../contracts/validate-market';
import { tMsg } from '../i18n/I18nContext';
import {beginQuoteTrace,rememberSnapshot} from './market-trace';
import type {MarketTrace} from './market-trace';

export class SessionRequired extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'SessionRequired';
  }
}

export class MarketNotSubscribedError extends Error {
  constructor(message = tMsg('此股票未獲授權或未接入', 'This symbol is not authorized or not connected')) {
    super(message);
    this.name = 'MarketNotSubscribedError';
  }
}

export class MarketServiceUnavailableError extends Error {
  constructor(message = tMsg('行情服務暫時不可用', 'Market service is temporarily unavailable')) {
    super(message);
    this.name = 'MarketServiceUnavailableError';
  }
}

export type StreamStatus =
  | 'connecting'
  | 'connected'
  | 'recovering'
  | 'disconnected'
  | 'unauthorized'
  | 'unavailable'
  | 'error';
export function csrfNonce() {
  const value = document.cookie
    .split('; ')
    .find((value) => value.startsWith('__Host-gabfin_csrf='));
  try {
    return value
      ? decodeURIComponent(value.slice(value.indexOf('=') + 1))
      : null;
  } catch {
    return null;
  }
}

export type MarketSubscriptionOutcome =
  | { ok: true }
  | { ok: false; status: number; reason: string | null };

const inFlightSubscriptions = new Map<string, Promise<MarketSubscriptionOutcome>>();

export async function requestMarketSubscription(
  keys: SubscriptionKey[],
  signal: AbortSignal,
): Promise<MarketSubscriptionOutcome> {
  if (signal.aborted) return { ok: false, status: 0, reason: 'aborted' };
  if (location.protocol !== 'https:') throw new Error(tMsg('行情模式需要同源 HTTPS', 'Live market mode requires same-origin HTTPS'));
  const uniqueIds = Array.from(
    new Set(keys.map((key) => key.instrument_id).filter(Boolean)),
  ).sort();
  if (uniqueIds.length === 0) return { ok: false, status: 0, reason: 'empty' };
  const flightKey = uniqueIds.join(',');
  let shared = inFlightSubscriptions.get(flightKey);
  if (!shared) {
    const subKeys: SubscriptionKey[] = uniqueIds.flatMap((instrument_id) => [
      { instrument_id, channel: 'quote', timeframe: null },
      { instrument_id, channel: 'trade', timeframe: null },
    ]);
    shared = (async (): Promise<MarketSubscriptionOutcome> => {
      const csrf = csrfNonce();
      if (!csrf) throw new SessionRequired(tMsg('請重新配對登入', 'Please pair and sign in again'));
      let response: Response;
      try {
        response = await fetch('/market/subscriptions', {
          method: 'POST',
          credentials: 'same-origin',
          cache: 'no-store',
          signal: AbortSignal.timeout(20000),
          headers: {
            'Content-Type': 'application/json',
            'X-CSRF-Token': csrf,
          },
          body: JSON.stringify({
            version: 1,
            keys: subKeys,
            expires_in_seconds: 1800,
          }),
        });
      } catch {
        return { ok: false, status: 0, reason: 'timeout' };
      }
      if (response.status === 401) throw new SessionRequired(tMsg('登入已過期', 'Your session has expired'));
      if (response.ok) return { ok: true };
      let reason: string | null = null;
      try {
        const body = (await response.json()) as { detail?: unknown };
        if (typeof body?.detail === 'string') {
          reason = body.detail;
        }
      } catch {
        reason = null;
      }
      return { ok: false, status: response.status, reason };
    })().finally(() => {
      inFlightSubscriptions.delete(flightKey);
    });
    inFlightSubscriptions.set(flightKey, shared);
  }
  const outcome = await shared;
  if (signal.aborted) return { ok: false, status: 0, reason: 'aborted' };
  return outcome;
}

export async function ensureMarketSubscription(
  keys: SubscriptionKey[],
  signal: AbortSignal,
): Promise<boolean> {
  const outcome = await requestMarketSubscription(keys, signal);
  return outcome.ok;
}

export function subscriptionRefusalError(
  outcome: Extract<MarketSubscriptionOutcome, { ok: false }>,
): Error {
  if (
    outcome.status === 403 ||
    outcome.status === 404 ||
    outcome.status === 405 ||
    outcome.reason === 'unknown_instrument'
  ) {
    return new MarketNotSubscribedError();
  }
  if (outcome.reason === 'session_unverified') {
    return new Error(
      tMsg(
        '目前為非交易時段，即時串流暫停',
        'Market is outside live session hours; realtime stream is paused',
      ),
    );
  }
  if (outcome.reason === 'quota_exhausted' || outcome.reason?.endsWith('_quota_exhausted')) {
    return new Error(
      tMsg(
        '即時訂閱配額已滿，請關閉部分股票分頁後重試',
        'Live subscription quota is full; close some stock tabs and retry',
      ),
    );
  }
  return new Error(
    tMsg(
      '即時行情通道切換中，請稍候重試',
      'Live market feed is switching channels; please retry shortly',
    ),
  );
}

export async function fetchSnapshot(
  keys: SubscriptionKey[],
  signal: AbortSignal,
): Promise<MarketSnapshot> {
  if (location.protocol !== 'https:') throw new Error(tMsg('行情模式需要同源 HTTPS', 'Live market mode requires same-origin HTTPS'));
  const csrf = csrfNonce();
  if (!csrf) throw new SessionRequired(tMsg('請重新配對登入', 'Please pair and sign in again'));
  let response: Response;
  try {
    response = await fetch('/market/snapshot', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ version: 1, keys }),
    });
  } catch (err) {
    if (signal.aborted) throw err;
    throw new MarketServiceUnavailableError();
  }
  if (response.status === 401) throw new SessionRequired(tMsg('登入已過期', 'Your session has expired'));
  if (response.status === 403) throw new MarketNotSubscribedError();
  if (!response.ok) throw new MarketServiceUnavailableError();
  const text = await response.text();
  if (text.length > 1048576) throw new Error(tMsg('行情資料過大', 'Market snapshot payload too large'));
  const mono=performance.now(),wall=Date.now();
  const snapshot=parseSnapshot(JSON.parse(text),keys);rememberSnapshot(snapshot,mono,wall,keys);return snapshot;
}

export function subscribeMarket(
  keys: SubscriptionKey[],
  onFrame: (frame: BrowserMarketFrame,trace?:MarketTrace) => void,
  signal: AbortSignal,
  onStatus: (state: StreamStatus) => void,
) {
  let socket: WebSocket | undefined,
    timer: ReturnType<typeof setTimeout> | undefined,
    stopped = false,
    attempts = 0;
  const open = () => {
    if (stopped || signal.aborted) return;
    onStatus(attempts ? 'recovering' : 'connecting');
    let position: { epoch: string; cursor: number } | undefined;
    socket = new WebSocket(
      new URL('/market/stream', location.origin.replace('https:', 'wss:')),
    );
    socket.onopen = () => socket?.send(JSON.stringify({ version: 1, keys }));
    socket.onmessage = (event) => {
      const mono=performance.now(),wall=Date.now();
      try {
        if (typeof event.data !== 'string' || event.data.length > 1048576)
          throw new Error(tMsg('行情訊息過大', 'Market stream message too large'));
        const frame = parseFrame(JSON.parse(event.data), keys);
        if (frame.kind === 'error') {
          onStatus('recovering');
          socket?.close();
          return;
        }
        if (frame.kind === 'snapshot') {
          if (position) throw new Error(tMsg('重複快照', 'Duplicate snapshot frame received'));
          position = {
            epoch: frame.payload.epoch,
            cursor: frame.payload.cursor,
          };
        } else {
          if (
            !position ||
            frame.payload.epoch !== position.epoch ||
            frame.payload.sequence !== position.cursor + 1
          ) {
            onStatus('recovering');
            socket?.close();
            return;
          }
          position.cursor = frame.payload.sequence;
        }
        onFrame(frame,beginQuoteTrace(frame.payload,mono,wall,keys));
        onStatus('connected');
      } catch {
        onStatus('error');
        socket?.close();
      }
    };
    socket.onclose = async (event) => {
      if (stopped || signal.aborted) return;
      if (event.code === 1008) {
        onStatus('unauthorized');
        return;
      }
      onStatus('disconnected');
      // Proxies and a racing upstream expiry can hide the policy close code.
      // The session authority decides expiry, not the transport's error number.
      try {
        const response = await fetch('/session', {
          credentials: 'same-origin',
          cache: 'no-store',
          signal: AbortSignal.any([signal, AbortSignal.timeout(2000)]),
        });
        if (stopped || signal.aborted) return;
        if (response.status === 401) {
          stopped = true;
          onStatus('unauthorized');
          return;
        }
      } catch {
        if (stopped || signal.aborted) return;
      }
      if (attempts < 3) {
        timer = setTimeout(open, 250 * 2 ** attempts);
        attempts++;
      }
    };
    socket.onerror = () => onStatus('disconnected');
  };
  const close = () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    socket?.close();
    signal.removeEventListener('abort', close);
  };
  signal.addEventListener('abort', close, { once: true });
  open();
  return close;
}

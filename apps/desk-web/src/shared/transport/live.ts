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
    probeInterval: ReturnType<typeof setInterval> | undefined,
    stopped = false,
    attempts = 0,
    lastFrameAt = Date.now(),
    probing = false,
    currentPosition: { epoch: string; cursor: number } | undefined;

  const scheduleReconnect = () => {
    if (stopped || signal.aborted) return;
    if (timer !== undefined) clearTimeout(timer);
    const base = Math.min(10000, 300 * 2 ** Math.min(attempts, 5));
    const delay = Math.round(base * (0.85 + Math.random() * 0.3));
    attempts++;
    timer = setTimeout(() => {
      timer = undefined;
      open();
    }, delay);
  };

  const open = () => {
    if (stopped || signal.aborted) return;
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
    onStatus(attempts ? 'recovering' : 'connecting');
    let position: { epoch: string; cursor: number } | undefined;
    currentPosition = undefined;
    lastFrameAt = Date.now();
    const ws = new WebSocket(
      new URL('/market/stream', location.origin.replace('https:', 'wss:')),
    );
    socket = ws;
    ws.onopen = () => {
      if (socket !== ws || stopped || signal.aborted) return;
      lastFrameAt = Date.now();
      ws.send(JSON.stringify({ version: 1, keys }));
    };
    ws.onmessage = (event) => {
      if (socket !== ws || stopped || signal.aborted) return;
      const mono=performance.now(),wall=Date.now();
      try {
        if (typeof event.data !== 'string' || event.data.length > 1048576)
          throw new Error(tMsg('行情訊息過大', 'Market stream message too large'));
        const frame = parseFrame(JSON.parse(event.data), keys);
        if (frame.kind === 'error') {
          onStatus('recovering');
          ws.close();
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
            ws.close();
            return;
          }
          position.cursor = frame.payload.sequence;
        }
        currentPosition = position;
        attempts = 0;
        lastFrameAt = Date.now();
        onFrame(frame,beginQuoteTrace(frame.payload,mono,wall,keys));
        onStatus('connected');
      } catch {
        onStatus('error');
        ws.close();
      }
    };
    ws.onclose = async (event) => {
      if (socket !== ws || stopped || signal.aborted) return;
      currentPosition = undefined;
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
      scheduleReconnect();
    };
    ws.onerror = () => {
      if (socket !== ws || stopped || signal.aborted) return;
      onStatus('disconnected');
    };
  };

  // Non-destructive 30s silent-stall watchdog: only closes WS if the server's
  // epoch/cursor advanced while our socket saw no frames (avoids false closes
  // during legitimately quiet after-hours/weekend sessions).
  probeInterval = setInterval(() => {
    if (
      stopped ||
      signal.aborted ||
      probing ||
      !socket ||
      socket.readyState !== WebSocket.OPEN ||
      !currentPosition ||
      (typeof document !== 'undefined' && document.visibilityState !== 'visible') ||
      Date.now() - lastFrameAt < 30_000
    ) {
      return;
    }
    const probeSocket = socket;
    const baseline = { ...currentPosition };
    probing = true;
    void fetchSnapshot(keys, AbortSignal.any([signal, AbortSignal.timeout(5000)]))
      .then((snap) => {
        if (stopped || signal.aborted || socket !== probeSocket) return;
        if (snap.epoch !== baseline.epoch || snap.cursor > baseline.cursor) {
          onStatus('recovering');
          probeSocket.close();
          return;
        }
        lastFrameAt = Date.now();
      })
      .catch((err) => {
        if (stopped || signal.aborted) return;
        if (err instanceof SessionRequired) {
          stopped = true;
          onStatus('unauthorized');
          probeSocket.close();
        }
      })
      .finally(() => {
        probing = false;
      });
  }, 10_000);

  const wakeNow = () => {
    if (stopped || signal.aborted) return;
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return;
    if (typeof navigator !== 'undefined' && navigator.onLine === false) return;
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
      attempts = 0;
      open();
    }
  };
  if (typeof window !== 'undefined') {
    window.addEventListener('online', wakeNow);
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', wakeNow);
  }

  const close = () => {
    stopped = true;
    if (timer !== undefined) clearTimeout(timer);
    if (probeInterval !== undefined) clearInterval(probeInterval);
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', wakeNow);
    }
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', wakeNow);
    }
    socket?.close();
    signal.removeEventListener('abort', close);
  };
  signal.addEventListener('abort', close, { once: true });
  open();
  return close;
}

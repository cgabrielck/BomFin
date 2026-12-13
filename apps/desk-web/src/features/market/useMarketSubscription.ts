import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import {
  deleteCachedMarketSnapshot,
  getCachedMarketSnapshot,
  getSessionCacheEpoch,
  setCachedMarketSnapshot,
  subscribeSessionCacheClear,
  touchCachedMarketSnapshot,
} from '../../shared/cache/deskCache';
import { tMsg } from '../../shared/i18n/I18nContext';
import type {
  MarketSnapshot,
  SubscriptionKey,
} from '../../shared/contracts/generated';
import { fetchSnapshot } from '../../shared/transport/market';
import type { StreamStatus } from '../../shared/transport/live';
import {snapshotTrace} from '../../shared/transport/market-trace';
import type {MarketTrace} from '../../shared/transport/market-trace';

export interface MarketViewState {
  trace?:MarketTrace;
  selectedInstrumentId: string | undefined;
  snapshot: MarketSnapshot | undefined;
  loading: boolean;
  error: Error | null;
  demo: boolean;
  resetId: string;
  streamStatus: StreamStatus | 'demo' | 'needs_pair';
  retry?: () => void;
}

export function useMarketSubscription(
  keys: SubscriptionKey[],
): MarketViewState {
  const session = useServerSession();
  const expire = useRef(session.expire);
  const resetCounter = useRef(0);
  const [retryNonce, setRetryNonce] = useState(0);
  expire.current = session.expire;
  const triggerRetry = () => setRetryNonce((n) => n + 1);
  const signature = JSON.stringify(keys);
  const [live, setLive] = useState<{
    trace?:MarketTrace;
    signature: string;
    snapshot?: MarketSnapshot;
    error: Error | null;
    status: StreamStatus;
    resetId: string;
  }>({ signature: '', error: null, status: 'connecting', resetId: '' });
  const identity = keys.map((key) => [
    key.instrument_id,
    key.channel,
    key.timeframe,
  ]);
  const query = useQuery({
    queryKey: ['demo-market', identity],
    queryFn: ({ signal }) => fetchSnapshot(keys, signal),
    enabled: session.mode === 'demo' && keys.length > 0,
  });
  // Always listen for synchronous session cache purges, even when keys are
  // temporarily empty (e.g., while viewing 1day/1week bars).
  useEffect(() => {
    return subscribeSessionCacheClear(() => {
      setLive({
        signature: '',
        snapshot: undefined,
        error: null,
        status: 'connecting',
        resetId: '',
      });
    });
  }, []);
  useEffect(() => {
    const selected = JSON.parse(signature) as SubscriptionKey[];
    if (session.mode !== 'server' || session.status !== 'paired' || !selected.length) {
      setLive((prev) =>
        prev.signature === '' &&
        !prev.snapshot &&
        !prev.error &&
        prev.status === 'connecting' &&
        prev.resetId === ''
          ? prev
          : {
              signature: '',
              snapshot: undefined,
              error: null,
              status: 'connecting',
              resetId: '',
            },
      );
      return;
    }
    const cacheEpoch = getSessionCacheEpoch();
    const controller = new AbortController();
    const cached = getCachedMarketSnapshot(signature, selected);
    if (cached) {
      touchCachedMarketSnapshot(signature);
    }
    let cancelStream: (() => void) | undefined,
      fallbackTimer: ReturnType<typeof setInterval> | undefined,
      streamStatus: StreamStatus = 'connecting',
      fallbackInFlight = false,
      sessionCleared = false,
      scheduled = 0,
      snapshot: MarketSnapshot | undefined = cached,
      resetId = cached ? `cached:${cached.epoch}` : '';
    let trace:MarketTrace|undefined;
    setLive({
      signature,
      snapshot: cached,
      error: null,
      status: 'connecting',
      resetId,
    });
    const cancelScheduledPublish = () => {
      if (scheduled) {
        cancelAnimationFrame(scheduled);
        scheduled = 0;
      }
    };
    const unsubscribeClear = subscribeSessionCacheClear(() => {
      sessionCleared = true;
      snapshot = undefined;
      cancelScheduledPublish();
      controller.abort();
      setLive({
        signature: '',
        snapshot: undefined,
        error: null,
        status: 'connecting',
        resetId: '',
      });
    });
    const publish = () => {
      if (scheduled || controller.signal.aborted || sessionCleared) return;
      scheduled = requestAnimationFrame(() => {
        scheduled = 0;
        if(trace&&trace.stateMono===undefined)trace={...trace,stateMono:performance.now()};
        if (!controller.signal.aborted && !sessionCleared)
          setLive((value) => ({
            ...value,
            snapshot,
            resetId,
            trace,
            ...(snapshot ? { error: null } : {}),
          }));
      });
    };
    const fail = (error: Error) => {
      if (controller.signal.aborted || sessionCleared) return;
      snapshot = undefined;
      deleteCachedMarketSnapshot(signature);
      cancelScheduledPublish();
      const status: StreamStatus =
        error.name === 'MarketServiceUnavailableError' ? 'unavailable' : 'error';
      setLive({ signature, snapshot: undefined, error, status, resetId: '' });
      if (error.name === 'SessionRequired') expire.current();
    };
    const waitDelay = (ms: number) =>
      new Promise<void>((resolve) => {
        if (controller.signal.aborted) {
          resolve();
          return;
        }
        const timer = setTimeout(() => {
          controller.signal.removeEventListener('abort', onAbort);
          resolve();
        }, ms);
        const onAbort = () => {
          clearTimeout(timer);
          resolve();
        };
        controller.signal.addEventListener('abort', onAbort, { once: true });
      });
    void import('../../shared/transport/live')
      .then(async (transport) => {
        const fetchOnceWithAutoSub = async (): Promise<MarketSnapshot> => {
          try {
            return await transport.fetchSnapshot(selected, controller.signal);
          } catch (err) {
            if (
              err instanceof transport.MarketNotSubscribedError &&
              !controller.signal.aborted
            ) {
              const outcome = await transport.requestMarketSubscription(
                selected,
                controller.signal,
              );
              if (controller.signal.aborted) throw err;
              if (!outcome.ok) throw transport.subscriptionRefusalError(outcome);
              try {
                return await transport.fetchSnapshot(selected, controller.signal);
              } catch (retryErr) {
                if (
                  controller.signal.aborted ||
                  (retryErr instanceof Error && retryErr.name === 'SessionRequired') ||
                  retryErr instanceof transport.MarketNotSubscribedError
                ) {
                  throw retryErr;
                }
                await waitDelay(400);
                if (controller.signal.aborted) throw err;
                return await transport.fetchSnapshot(selected, controller.signal);
              }
            }
            throw err;
          }
        };
        const retryDelays = [1000, 2500, 5000];
        for (let attempt = 0; ; attempt++) {
          try {
            snapshot = await fetchOnceWithAutoSub();
            break;
          } catch (err) {
            if (controller.signal.aborted || sessionCleared) throw err;
            if (
              err instanceof transport.MarketServiceUnavailableError &&
              attempt < retryDelays.length
            ) {
              snapshot = undefined;
              deleteCachedMarketSnapshot(signature);
              cancelScheduledPublish();
              setLive({
                signature,
                snapshot: undefined,
                error: err,
                status: 'unavailable',
                resetId: '',
              });
              await waitDelay(retryDelays[attempt]);
              if (controller.signal.aborted || sessionCleared) throw err;
              continue;
            }
            throw err;
          }
        }
        if (controller.signal.aborted || sessionCleared || !snapshot) return;
        setCachedMarketSnapshot(signature, snapshot, cacheEpoch);
        trace=snapshotTrace(snapshot);
        if (!cached || cached.epoch !== snapshot.epoch) {
          resetId = `${snapshot.epoch}:${++resetCounter.current}`;
        }
        setLive((value) => ({
          ...value,
          status: 'connecting',
          error: null,
        }));
        publish();
        cancelStream = transport.subscribeMarket(
          selected,
          (frame,incomingTrace) => {
            if (controller.signal.aborted || sessionCleared || frame.kind === 'error') return;
            if(incomingTrace)trace=incomingTrace;
            if (frame.kind === 'snapshot') {
              snapshot = frame.payload;
              resetId = `${snapshot.epoch}:${++resetCounter.current}`;
              setCachedMarketSnapshot(signature, snapshot, cacheEpoch);
            } else if (snapshot) {
              const update = frame.payload,
                event = update.event;
              let quotes = snapshot.quotes,
                bars = snapshot.bars;
              if (event?.kind === 'quote')
                quotes = [
                  ...quotes.filter(
                    (item) => item.instrument_id !== event.instrument_id,
                  ),
                  event,
                ];
              if (event?.kind === 'bar')
                bars = [
                  ...bars.filter(
                    (item) =>
                      !(
                        item.instrument_id === event.instrument_id &&
                        item.payload.start === event.payload.start &&
                        item.payload.timeframe.count ===
                          event.payload.timeframe.count &&
                        item.payload.timeframe.unit ===
                          event.payload.timeframe.unit
                      ),
                  ),
                  event,
                ].slice(-500);
              snapshot = {
                ...snapshot,
                epoch: update.epoch,
                cursor: update.sequence,
                as_of: update.processed_at,
                health: update.health,
                gap: update.gap,
                quotes,
                bars,
              };
              setCachedMarketSnapshot(signature, snapshot, cacheEpoch);
            }
            publish();
          },
          controller.signal,
          (status) => {
            if (controller.signal.aborted || sessionCleared) return;
            streamStatus = status;
            if (status === 'unauthorized') {
              snapshot = undefined;
              deleteCachedMarketSnapshot(signature);
              cancelScheduledPublish();
              expire.current();
            }
            if (status === 'error') {
              snapshot = undefined;
              deleteCachedMarketSnapshot(signature);
              cancelScheduledPublish();
            }
            setLive((value) => ({
              ...value,
              status,
              ...(status === 'unauthorized' ? { snapshot: undefined } : {}),
              ...(status === 'error'
                ? {
                    snapshot: undefined,
                    error: new Error(
                      tMsg('行情訊息驗證失敗，請重新連線', 'Market stream validation failed; please reconnect'),
                    ),
                  }
                : {}),
            }));
          },
        );
        fallbackTimer = setInterval(() => {
          if (
            controller.signal.aborted ||
            sessionCleared ||
            fallbackInFlight ||
            (typeof document !== 'undefined' && document.visibilityState !== 'visible')
          ) {
            return;
          }
          const needsRefresh =
            streamStatus === 'disconnected' ||
            streamStatus === 'recovering' ||
            streamStatus === 'unavailable' ||
            snapshot?.health.connected === false;
          if (!needsRefresh) return;
          fallbackInFlight = true;
          void transport
            .fetchSnapshot(selected, AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]))
            .then((fresh) => {
              if (controller.signal.aborted || sessionCleared) return;
              const prevEpoch = snapshot?.epoch;
              snapshot = fresh;
              setCachedMarketSnapshot(signature, snapshot, cacheEpoch);
              if (prevEpoch && prevEpoch !== fresh.epoch) {
                resetId = `${fresh.epoch}:${++resetCounter.current}`;
              }
              trace = snapshotTrace(fresh);
              publish();
            })
            .catch((err) => {
              if (controller.signal.aborted || sessionCleared) return;
              if (err instanceof Error && err.name === 'SessionRequired') {
                deleteCachedMarketSnapshot(signature);
                expire.current();
                return;
              }
              const isTransient =
                !(err instanceof Error) ||
                err.name === 'AbortError' ||
                err.name === 'TimeoutError' ||
                err instanceof transport.MarketServiceUnavailableError ||
                err instanceof TypeError ||
                /failed to fetch|network|load failed/i.test(err.message);
              if (!isTransient) {
                fail(err);
              }
            })
            .finally(() => {
              fallbackInFlight = false;
            });
        }, 10_000);
      })
      .catch((error) =>
        fail(
          error instanceof Error
            ? error
            : new Error(tMsg('行情載入失敗', 'Failed to load market data')),
        ),
      );
    return () => {
      unsubscribeClear();
      controller.abort();
      if (fallbackTimer !== undefined) clearInterval(fallbackTimer);
      cancelStream?.();
      cancelScheduledPublish();
    };
  }, [signature, session.mode, session.status, retryNonce]);
  if (session.mode === 'server') {
    const paired = session.status === 'paired';
    const visible = paired && live.signature === signature;
    const cachedSnapshot =
      paired && !visible && keys.length > 0
        ? getCachedMarketSnapshot(signature, keys)
        : undefined;
    const activeSnapshot = visible ? live.snapshot : cachedSnapshot;
    return {
      selectedInstrumentId: keys[0]?.instrument_id,
      snapshot: paired ? activeSnapshot : undefined,
      loading:
        paired &&
        keys.length > 0 &&
        (visible ? !live.snapshot && !live.error : !cachedSnapshot),
      error: visible ? live.error : null,
      demo: false,
      resetId: visible
        ? live.resetId
        : cachedSnapshot
          ? `cached:${cachedSnapshot.epoch}`
          : '',
      trace: visible ? live.trace : undefined,
      streamStatus: !paired
        ? 'needs_pair'
        : visible
          ? live.status
          : 'connecting',
      retry: triggerRetry,
    };
  }
  // No keepPreviousData: a different instrument never borrows the prior quote.
  return {
    selectedInstrumentId: keys[0]?.instrument_id,
    snapshot: query.data,
    loading: query.isPending,
    error: query.error,
    demo: true,
    resetId: `${query.data?.epoch ?? 'empty'}:${query.dataUpdatedAt}`,
    streamStatus: 'demo',
  };
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { IChartApi } from 'lightweight-charts';
import { useI18n } from '../../shared/i18n/I18nContext';
import { CloseIcon, MoonIcon, MoonStarIcon, SunIcon } from '../../shared/ui/Icons';
import type { IntradayCandle } from '../../shared/transport/strategies';
import { chartBarTime, type ChartBar } from './jlaw-primitives';

export type TradingSessionTag = IntradayCandle['session_tag'];
export type ExtendedSessionTag = Exclude<TradingSessionTag, 'rth'>;

interface SessionDescriptor {
  shortZh: string;
  shortEn: string;
  titleZh: string;
  titleEn: string;
  etRange: string;
  hktSummer: string;
  hktWinter: string;
  bgZh: string;
  bgEn: string;
  noteZh: string;
  noteEn: string;
}

const SESSION_DESCRIPTORS: Record<TradingSessionTag, SessionDescriptor> = {
  pre: {
    shortZh: '盤前',
    shortEn: 'Pre',
    titleZh: '盤前交易 Pre-market',
    titleEn: 'Pre-market Session',
    etRange: '04:00 – 09:30 ET',
    hktSummer: '16:00 – 21:30 HKT',
    hktWinter: '17:00 – 22:30 HKT',
    bgZh: '淡暖琥珀底色帶 ＋ 垂直虛線分界',
    bgEn: 'Warm amber band + vertical dashed divider',
    noteZh: '盤前流動性較盤中薄、價差較寬，適合觀察財報與新聞跳空，建議以限價單為主。',
    noteEn: 'Thinner liquidity and wider spreads than RTH; useful for earnings/news gap context.',
  },
  rth: {
    shortZh: '盤中',
    shortEn: 'RTH',
    titleZh: '常規盤中 Regular Hours',
    titleEn: 'Regular Trading Hours',
    etRange: '09:30 – 16:00 ET',
    hktSummer: '21:30 – 04:00 HKT',
    hktWinter: '22:30 – 05:00 HKT',
    bgZh: '純淨圖表背景（無額外底色）',
    bgEn: 'Clean chart background',
    noteZh: '美股正式開市時段，流動性最高、成交最集中。',
    noteEn: 'Primary US cash session with highest liquidity and tightest spreads.',
  },
  post: {
    shortZh: '盤後',
    shortEn: 'Post',
    titleZh: '盤後交易 After-hours',
    titleEn: 'After-hours Session',
    etRange: '16:00 – 20:00 ET',
    hktSummer: '04:00 – 08:00 HKT',
    hktWinter: '05:00 – 09:00 HKT',
    bgZh: '淡銀灰底色帶 ＋ 垂直虛線分界',
    bgEn: 'Cool slate band + vertical dashed divider',
    noteZh: '收市後延長時段（常見美股財報公布區間），波動較快但掛單深度較淺，留意假突破。',
    noteEn: 'Post-close session (common earnings window); faster swings on lighter depth.',
  },
  overnight: {
    shortZh: '夜盤',
    shortEn: 'Overnight',
    titleZh: '夜盤交易 Overnight 24H',
    titleEn: 'Overnight 24H Session',
    etRange: '20:00 – 04:00 ET',
    hktSummer: '08:00 – 16:00 HKT',
    hktWinter: '09:00 – 17:00 HKT',
    bgZh: '淡靛藍底色帶 ＋ 垂直虛線分界',
    bgEn: 'Soft indigo band + vertical dashed divider',
    noteZh: '24 小時夜盤交易時段（對應亞洲白天看盤時間），成交量偏低，價位以參考隔夜情緒為主。',
    noteEn: '24H overnight session during Asia daytime; lower volume, mainly indicative of overnight sentiment.',
  },
};

const NY_TZ_NAME = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  timeZoneName: 'short',
});

function isUsDaylightSavingNow(): boolean {
  try {
    const parts = NY_TZ_NAME.formatToParts(Date.now());
    const name = parts.find((p) => p.type === 'timeZoneName')?.value ?? '';
    return name === 'EDT';
  } catch {
    return false;
  }
}

export function SessionGlyph({
  session,
  size = 13,
}: {
  session: TradingSessionTag;
  size?: number;
}) {
  if (session === 'pre') return <SunIcon width={size} height={size} />;
  if (session === 'post') return <MoonIcon width={size} height={size} />;
  if (session === 'overnight') return <MoonStarIcon width={size} height={size} />;
  return null;
}

export function SessionLegendBadge({ session }: { session: TradingSessionTag }) {
  const { msg } = useI18n();
  const info = SESSION_DESCRIPTORS[session];
  return (
    <span
      className={`legend-session-badge ${session}`}
      data-testid={`legend-session-${session}`}
    >
      <SessionGlyph session={session} size={12} />
      {msg(info.shortZh, info.shortEn)}
    </span>
  );
}

interface SessionGuidePopoverProps {
  open: boolean;
  onClose: () => void;
}

export function SessionGuidePopover({ open, onClose }: SessionGuidePopoverProps) {
  const { msg } = useI18n();
  const isDst = useMemo(() => isUsDaylightSavingNow(), []);
  if (!open) return null;

  const rows: readonly TradingSessionTag[] = ['pre', 'rth', 'post', 'overnight'];
  return (
    <div
      className="session-guide-panel"
      role="dialog"
      aria-label={msg('美股 23H 交易時段圖示說明', 'US 23H trading session legend')}
      data-chart-ui="true"
      data-testid="session-guide-panel"
      onPointerDown={(event) => event.stopPropagation()}
    >
      <div className="session-pop-head">
        <span className="session-pop-title">
          {msg('美股 23H 交易時段圖示說明', 'US 23H Session Markers')}
        </span>
        <button
          type="button"
          className="session-pop-close"
          aria-label={msg('關閉時段說明', 'Close session guide')}
          data-testid="session-guide-close"
          onClick={onClose}
        >
          <CloseIcon width={14} height={14} />
        </button>
      </div>
      {rows.map((key) => {
        const desc = SESSION_DESCRIPTORS[key];
        const hkt = isDst ? desc.hktSummer : desc.hktWinter;
        return (
          <div key={key} className="session-guide-row">
            <span className={`session-guide-icon ${key}`}>
              {key === 'rth' ? <span className="session-rth-dot" aria-hidden="true" /> : <SessionGlyph session={key} size={14} />}
            </span>
            <strong className={`session-guide-name ${key}`}>
              {msg(desc.shortZh, desc.shortEn)}
            </strong>
            <span className="session-guide-hours">
              {desc.etRange} ({hkt})
            </span>
          </div>
        );
      })}
      <p className="session-pop-note">
        {msg(
          '滑鼠移過底軸太陽／月亮圖示即顯示該時段詳情，移開滑鼠自動收合。',
          'Hover any sun or moon marker on the axis to inspect session details; move away to dismiss.',
        )}
      </p>
    </div>
  );
}

interface PlacedMarker {
  id: string;
  session: ExtendedSessionTag;
  x: number;
}

interface SessionAxisOverlayProps {
  chart: IChartApi | null;
  bars: readonly ChartBar[];
  visible: boolean;
  onAnyOpen?: () => void;
}

export default function SessionAxisOverlay({
  chart,
  bars,
  visible,
  onAnyOpen,
}: SessionAxisOverlayProps) {
  const { msg } = useI18n();
  const isDst = useMemo(() => isUsDaylightSavingNow(), []);
  const [markers, setMarkers] = useState<PlacedMarker[]>([]);
  const [compactMode, setCompactMode] = useState(false);
  const [stageWidth, setStageWidth] = useState(640);
  const [activePopover, setActivePopover] = useState<{
    session: ExtendedSessionTag;
    x: number;
    pinned: boolean;
  } | null>(null);
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const cancelHide = useCallback(() => {
    if (hideTimerRef.current !== null) {
      clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  }, []);

  const closePopover = useCallback(() => {
    cancelHide();
    setActivePopover(null);
  }, [cancelHide]);

  const scheduleHide = useCallback(() => {
    cancelHide();
    hideTimerRef.current = setTimeout(() => {
      setActivePopover((prev) => (prev?.pinned ? prev : null));
      hideTimerRef.current = null;
    }, 140);
  }, [cancelHide]);

  useEffect(() => () => cancelHide(), [cancelHide]);

  useEffect(() => {
    if (!visible) {
      closePopover();
    }
  }, [visible, closePopover]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closePopover();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [closePopover]);

  useEffect(() => {
    if (!visible || !chart || !bars.length || !('session_tag' in bars[0])) {
      setMarkers([]);
      return;
    }
    const timeScale = chart.timeScale();

    const syncMarkers = () => {
      const paneWidth = chart.paneSize(0)?.width ?? 0;
      if (paneWidth <= 0) return;
      setStageWidth(paneWidth);
      const range = timeScale.getVisibleLogicalRange();
      if (!range) {
        setMarkers([]);
        return;
      }
      const halfBar = timeScale.options().barSpacing / 2;
      const from = Math.max(1, Math.floor(range.from));
      const to = Math.min(bars.length, Math.ceil(range.to) + 1);
      const raw: Array<{ id: string; session: ExtendedSessionTag; x: number }> = [];

      // Only place markers directly beneath TRUE session transition dashed lines (never float/slide on left-truncated segments).
      for (let i = from; i < to; i++) {
        const curr = bars[i] as IntradayCandle;
        const prev = bars[i - 1] as IntradayCandle;
        if (curr.session_tag === prev.session_tag) continue;
        if (curr.session_tag === 'rth') continue;
        const xStart = timeScale.timeToCoordinate(chartBarTime(curr));
        if (xStart === null) continue;
        const boundaryX = Math.round(xStart - halfBar);
        if (boundaryX < 8 || boundaryX > paneWidth - 8) continue;
        raw.push({ id: `${curr.session_tag}-${i}`, session: curr.session_tag, x: boundaryX });
      }

      let minGap = Infinity;
      for (let k = 1; k < raw.length; k++) {
        const gap = raw[k].x - raw[k - 1].x;
        if (gap < minGap) minGap = gap;
      }
      const nextCompact = raw.length >= 4 || minGap < 76 || timeScale.options().barSpacing < 4.5;
      const minSpacing = nextCompact ? 22 : 68;

      const placed: PlacedMarker[] = [];
      let lastX = -999;
      for (const item of raw) {
        if (item.x - lastX < minSpacing) continue;
        lastX = item.x;
        placed.push(item);
      }

      setCompactMode((prev) => (prev === nextCompact ? prev : nextCompact));
      setMarkers((prev) => {
        if (
          prev.length === placed.length &&
          prev.every((p, idx) => p.id === placed[idx].id && p.x === placed[idx].x)
        ) {
          return prev;
        }
        return placed;
      });
    };

    syncMarkers();
    timeScale.subscribeVisibleLogicalRangeChange(syncMarkers);
    timeScale.subscribeSizeChange(syncMarkers);
    return () => {
      timeScale.unsubscribeVisibleLogicalRangeChange(syncMarkers);
      timeScale.unsubscribeSizeChange(syncMarkers);
    };
  }, [chart, bars, visible]);

  if (!visible || !markers.length) return null;

  const activeInfo = activePopover ? SESSION_DESCRIPTORS[activePopover.session] : null;
  const popLeft = activePopover
    ? Math.max(8, Math.min(Math.max(8, stageWidth - 286), activePopover.x - 139))
    : 8;

  return (
    <div className="session-axis-wrapper" data-testid="session-axis-strip">
      {activePopover && activeInfo && (
        <div
          className="session-axis-popover"
          style={{ left: `${popLeft}px` }}
          role="tooltip"
          data-chart-ui="true"
          data-testid="session-axis-popover"
          onPointerEnter={(event) => {
            if (event.pointerType === 'mouse' || event.pointerType === 'pen') cancelHide();
          }}
          onPointerLeave={(event) => {
            if (event.pointerType === 'mouse' || event.pointerType === 'pen') scheduleHide();
          }}
        >
          <div className="session-pop-head">
            <span className={`session-pop-title ${activePopover.session}`}>
              <SessionGlyph session={activePopover.session} size={14} />
              {msg(activeInfo.titleZh, activeInfo.titleEn)}
            </span>
            {activePopover.pinned && (
              <button
                type="button"
                className="session-pop-close"
                aria-label={msg('關閉說明', 'Close')}
                onClick={closePopover}
              >
                <CloseIcon width={13} height={13} />
              </button>
            )}
          </div>
          <div className="session-pop-grid">
            <span>{msg('美東 ET', 'US Eastern')}</span>
            <b>{activeInfo.etRange}</b>
            <span>{msg('香港 HKT', 'Hong Kong')}</span>
            <b>{isDst ? activeInfo.hktSummer : activeInfo.hktWinter}</b>
            <span>{msg('背景標示', 'Visual cue')}</span>
            <b>{msg(activeInfo.bgZh, activeInfo.bgEn)}</b>
          </div>
          <p className="session-pop-note">
            {msg(activeInfo.noteZh, activeInfo.noteEn)}
          </p>
        </div>
      )}

      <div
        className="session-axis-strip"
        data-compact={compactMode ? 'true' : 'false'}
        aria-label={msg('交易時段分界圖示', 'Trading session boundary markers')}
      >
        {markers.map((marker) => {
          const info = SESSION_DESCRIPTORS[marker.session];
          const isActive = activePopover?.session === marker.session && Math.abs(activePopover.x - marker.x) < 4;
          return (
            <button
              key={marker.id}
              type="button"
              className={`session-axis-marker ${marker.session} ${compactMode ? 'compact' : ''} ${isActive ? 'active' : ''}`}
              style={{ left: `${marker.x}px` }}
              data-testid={`session-marker-${marker.session}`}
              aria-label={`${msg(info.titleZh, info.titleEn)} (${info.etRange})`}
              onPointerEnter={(event) => {
                if (event.pointerType === 'mouse' || event.pointerType === 'pen') {
                  cancelHide();
                  onAnyOpen?.();
                  setActivePopover({ session: marker.session, x: marker.x, pinned: false });
                }
              }}
              onPointerLeave={(event) => {
                if (event.pointerType === 'mouse' || event.pointerType === 'pen') {
                  scheduleHide();
                }
              }}
              onFocus={() => {
                cancelHide();
                onAnyOpen?.();
                setActivePopover({ session: marker.session, x: marker.x, pinned: false });
              }}
              onBlur={scheduleHide}
              onClick={(event) => {
                event.stopPropagation();
                onAnyOpen?.();
                const isTouch = event.detail === 0 || ('pointerType' in event.nativeEvent && (event.nativeEvent as PointerEvent).pointerType === 'touch');
                setActivePopover((prev) =>
                  prev && prev.session === marker.session && prev.pinned
                    ? null
                    : { session: marker.session, x: marker.x, pinned: Boolean(isTouch) },
                );
              }}
            >
              <SessionGlyph session={marker.session} size={13} />
              {!compactMode && <span>{msg(info.shortZh, info.shortEn)}</span>}
            </button>
          );
        })}
      </div>
    </div>
  );
}

"""Bounded read-only G2 dual-asset live market data probe (stocks + options).

This operator verification script checks Massive license status, XNYS session,
REST dual-asset stock/option snapshots, ORB 2-second quote ingress parsing, and
bounded WebSocket frame receipt without leaking credentials or modifying runtime state.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
from uuid import NAMESPACE_URL, uuid5

REPO = Path(__file__).resolve().parents[1]
if str(REPO / 'services') not in sys.path:
    sys.path.insert(0, str(REPO / 'services'))

from gabfin.market.session import CalendarSession  # noqa: E402
from gabfin.ops.configuration import collect_environment  # noqa: E402
from gabfin.ops.orb_setup import MassiveORBIngress, _parse_epoch_timestamp  # noqa: E402
from gabfin.providers.massive.config import load_config as load_massive_config  # noqa: E402
from gabfin.providers.massive.license import probe_license  # noqa: E402
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError  # noqa: E402
from gabfin.providers.massive.ws import MassiveWebSocket, MassiveWebSocketError  # noqa: E402

_STOCK_PARAM = re.compile(r'[A-Z][A-Z0-9]*(?:\.[A-Z0-9]+)*')
_OPTION_PARAM = re.compile(r'O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8}')
_ALLOWED_WS_REASONS = frozenset({
    'session_single_use', 'connect_failed', 'provider_rejected', 'subscription_rejected',
    'pending_overflow', 'receive_failed', 'session_closed', 'close_failed',
    'not_connected', 'subscription_uncertain', 'subscribe_failed',
})
_ALLOWED_REST_REASONS = frozenset({
    'invalid_response', 'rate_limited', 'retry_after_exceeds_budget', 'invalid_path',
    'transport_failed', 'http_error', 'provider_error', 'pagination_cycle',
    'invalid_results', 'invalid_pagination', 'pagination_limit',
})


def parse_ws_quote_event(item: object, *, received_at: datetime) -> dict | None:
    """Extract normalized bid/ask/timestamp metrics from one Massive WS 'Q' event."""
    if not isinstance(item, dict) or item.get('ev') != 'Q':
        return None
    sym = item.get('sym')
    if not isinstance(sym, str) or not sym.strip():
        return None
    bid = item.get('bp')
    ask = item.get('ap')
    if bid is None or ask is None:
        return None
    try:
        bid_val = float(bid)
        ask_val = float(ask)
    except (TypeError, ValueError):
        return None
    if bid_val <= 0 or ask_val <= 0:
        return None
    event_at = _parse_epoch_timestamp(item.get('t'))
    if event_at is None:
        return None
    raw_age_ms = (received_at - event_at).total_seconds() * 1000.0
    age_ms = raw_age_ms if raw_age_ms < 0 else round(raw_age_ms, 2)
    return {
        'sym': sym,
        'kind': 'option' if sym.startswith('O:') else 'stock',
        'bid': bid_val,
        'ask': ask_val,
        'event_at': event_at.isoformat(),
        'age_ms': age_ms,
    }


def summarize_option_contracts(payload: object, *, limit: int = 3) -> list[dict]:
    """Summarize up to `limit` option contracts from Massive /v3/snapshot/options response."""
    if not isinstance(payload, dict) or not isinstance(payload.get('results'), list) or limit <= 0:
        return []
    candidates: list[tuple[int, dict, dict, str]] = []
    for row in payload['results']:
        if not isinstance(row, dict):
            continue
        details = row.get('details') if isinstance(row.get('details'), dict) else {}
        ticker = details.get('ticker')
        if not isinstance(ticker, str) or not _OPTION_PARAM.fullmatch(ticker):
            continue
        lq = row.get('last_quote') if isinstance(row.get('last_quote'), dict) else {}
        raw_updated = lq.get('last_updated')
        sort_key = (
            int(raw_updated)
            if isinstance(raw_updated, (int, float)) and not isinstance(raw_updated, bool)
            else 0
        )
        candidates.append((sort_key, details, lq, ticker))
    candidates.sort(key=lambda entry: entry[0], reverse=True)
    items = []
    for _, details, lq, ticker in candidates[:limit]:
        bid = lq.get('bid')
        ask = lq.get('ask')
        event_at = _parse_epoch_timestamp(lq.get('last_updated'))
        items.append({
            'ticker': ticker,
            'contract_type': details.get('contract_type'),
            'strike': details.get('strike_price'),
            'expiration': details.get('expiration_date'),
            'bid': bid,
            'ask': ask,
            'timeframe': lq.get('timeframe'),
            'quote_at': event_at.isoformat() if event_at else None,
        })
    return items


def summarize_stock_rest_snapshot(symbol: str, payload: object, *, now: datetime) -> dict:
    """Extract sanitized price & NBBO timestamp metrics from /v2/snapshot/... stock payload."""
    if not isinstance(payload, dict):
        return {'symbol': symbol, 'ok': False, 'reason': 'invalid_payload'}
    ticker = payload.get('ticker') if isinstance(payload.get('ticker'), dict) else payload
    if not isinstance(ticker, dict):
        return {'symbol': symbol, 'ok': False, 'reason': 'missing_ticker'}
    lq = ticker.get('lastQuote') if isinstance(ticker.get('lastQuote'), dict) else {}
    lt = ticker.get('lastTrade') if isinstance(ticker.get('lastTrade'), dict) else {}
    quote_at = _parse_epoch_timestamp(lq.get('t'))
    trade_at = _parse_epoch_timestamp(lt.get('t'))
    age_ms = round((now - quote_at).total_seconds() * 1000.0, 2) if quote_at else None
    return {
        'symbol': symbol,
        'ok': lq.get('p') is not None and lq.get('P') is not None,
        'bid': lq.get('p'),
        'ask': lq.get('P'),
        'quote_at': quote_at.isoformat() if quote_at else None,
        'quote_age_ms': age_ms,
        'last_trade_price': lt.get('p'),
        'last_trade_at': trade_at.isoformat() if trade_at else None,
    }


def _valid_age_ms(value: object, limit: float) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return False
    try:
        val = float(value)
        lim = float(limit)
    except (OverflowError, TypeError, ValueError):
        return False
    if not math.isfinite(val) or not math.isfinite(lim) or lim < 0.0:
        return False
    if val < 0.0 or math.copysign(1.0, val) < 0.0:
        return False
    return val <= lim


def evaluate_g2_readiness(
    *,
    session: str,
    stocks_realtime: bool,
    options_realtime: bool,
    stock_ws_frames: int,
    option_ws_frames: int,
    stock_ages_ms: list[float] | tuple[float, ...] = (),
    option_ages_ms: list[float] | tuple[float, ...] = (),
    ws_error: str | None = None,
    ws_closed: bool = True,
    max_stock_age_ms: float = 5000.0,
    max_option_age_ms: float = 10000.0,
) -> tuple[bool, list[str]]:
    """Fail-closed G2 RTH evaluation: requires clean WS + regular session + all frames within latency."""
    reasons: list[str] = []
    if ws_error is not None:
        reasons.append('ws_error')
    if ws_closed is not True:
        reasons.append('ws_not_closed')
    if session != 'regular':
        reasons.append('session_not_regular')
    if stocks_realtime is not True:
        reasons.append('stocks_realtime_unverified')
    if options_realtime is not True:
        reasons.append('options_realtime_unverified')
    if isinstance(stock_ws_frames, bool) or not isinstance(stock_ws_frames, int) or stock_ws_frames <= 0:
        reasons.append('stock_ws_no_frames')
    elif not stock_ages_ms or len(stock_ages_ms) != stock_ws_frames:
        reasons.append('stock_ws_latency_missing')
    elif any(not _valid_age_ms(a, max_stock_age_ms) for a in stock_ages_ms):
        reasons.append('stock_ws_latency_exceeded')
    if isinstance(option_ws_frames, bool) or not isinstance(option_ws_frames, int) or option_ws_frames <= 0:
        reasons.append('option_ws_no_frames')
    elif not option_ages_ms or len(option_ages_ms) != option_ws_frames:
        reasons.append('option_ws_latency_missing')
    elif any(not _valid_age_ms(a, max_option_age_ms) for a in option_ages_ms):
        reasons.append('option_ws_latency_exceeded')
    return len(reasons) == 0, reasons


def _latency_stats(ages_ms: list[float]) -> dict:
    if not ages_ms:
        return {'count': 0, 'min_ms': None, 'median_ms': None, 'max_ms': None}
    return {
        'count': len(ages_ms),
        'min_ms': round(min(ages_ms), 2),
        'median_ms': round(float(median(ages_ms)), 2),
        'max_ms': round(max(ages_ms), 2),
    }


def _safe_error(exc: BaseException) -> str:
    if isinstance(exc, MassiveWebSocketError):
        reason = str(exc)
        return f'MassiveWebSocketError: {reason}' if reason in _ALLOWED_WS_REASONS else 'MassiveWebSocketError'
    if isinstance(exc, MassiveRestError):
        reason = getattr(exc, 'reason', None)
        return f'MassiveRestError: {reason}' if reason in _ALLOWED_REST_REASONS else 'MassiveRestError'
    return type(exc).__name__


def _measure_session(now: datetime) -> str:
    try:
        if importlib.util.find_spec('exchange_calendars') is None:
            return 'unknown'
        import exchange_calendars

        return CalendarSession(exchange_calendars.get_calendar('XNYS')).at(now)
    except Exception:
        return 'unknown'


async def _probe_websocket(config, parameters: list[str], *, seconds: int) -> dict:
    stock_counts: dict[str, int] = {}
    option_counts: dict[str, int] = {}
    stock_ages: list[float] = []
    option_ages: list[float] = []
    subscribed_stocks = {p[2:] for p in parameters if p.startswith('Q.') and not p.startswith('Q.O:')}
    subscribed_options = {p[2:] for p in parameters if p.startswith('Q.O:')}
    unsubscribed_ignored = 0
    ws_closed = False
    error = None

    ws = MassiveWebSocket(config)
    try:
        async with ws:
            await ws.subscribe(parameters)
            deadline = asyncio.get_running_loop().time() + seconds
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(ws.receive(), timeout=min(1.0, remaining))
                except TimeoutError:
                    continue
                received_at = datetime.now(timezone.utc)
                items = json.loads(raw)
                if not isinstance(items, list):
                    continue
                for item in items:
                    parsed = parse_ws_quote_event(item, received_at=received_at)
                    if parsed is None:
                        continue
                    sym = parsed['sym']
                    if parsed['kind'] == 'option':
                        if sym not in subscribed_options:
                            unsubscribed_ignored += 1
                            continue
                        option_counts[sym] = option_counts.get(sym, 0) + 1
                        option_ages.append(parsed['age_ms'])
                    else:
                        if sym not in subscribed_stocks:
                            unsubscribed_ignored += 1
                            continue
                        stock_counts[sym] = stock_counts.get(sym, 0) + 1
                        stock_ages.append(parsed['age_ms'])
    except Exception as exc:
        error = _safe_error(exc)
    finally:
        ws_closed = ws.closed

    return {
        'subscribed': parameters,
        'duration_seconds': seconds,
        'ws_closed': ws_closed,
        'error': error,
        'unsubscribed_frames_ignored': unsubscribed_ignored,
        'stock_frames_total': sum(stock_counts.values()),
        'option_frames_total': sum(option_counts.values()),
        'stock_frames_by_symbol': stock_counts,
        'option_frames_by_symbol': option_counts,
        'stock_latency': _latency_stats(stock_ages),
        'option_latency': _latency_stats(option_ages),
        '_stock_ages': stock_ages,
        '_option_ages': option_ages,
    }


def run_live_probe(*, seconds: int = 8, symbols: tuple[str, ...] = ('SPY', 'AAPL'),
                   option_underlying: str = 'SPY', env_path: Path | None = None) -> dict:
    """Run bounded REST + WebSocket G2 probe using process / .env Massive credentials."""
    dotenv = env_path if env_path is not None else (REPO / '.env' if (REPO / '.env').is_file() else None)
    settings = collect_environment(dotenv)
    for k, v in settings.for_component('api').items():
        if k.startswith('MASSIVE_'):
            os.environ[k] = v

    config = load_massive_config()
    client = MassiveRestClient(config)
    now = datetime.now(timezone.utc)
    lic = probe_license(client, now=now)
    session = _measure_session(now)

    stock_rest = [
        summarize_stock_rest_snapshot(sym, client.get(f'/v2/snapshot/locale/us/markets/stocks/tickers/{sym}'), now=now)
        for sym in symbols
    ]

    # Check ORB 2-second quote parser directly against SPY REST snapshot
    orb_quote_ok = False
    orb_quote_age_ms = None
    try:
        ingress = MassiveORBIngress(
            symbol='SPY',
            instrument_id=uuid5(NAMESPACE_URL, 'probe:SPY'),
            source='massive',
            rest=client.get,
            license_probe=lambda _: lic,
            calendar=lambda _: None,
            clock=lambda: now,
        )
        parsed_quote = ingress._quote(now)
        if parsed_quote is not None:
            orb_quote_ok = True
            orb_quote_age_ms = parsed_quote[0].age_ms
    except Exception:
        orb_quote_ok = False

    today_iso = now.date().isoformat()
    opt_payload = client.get(f'/v3/snapshot/options/{option_underlying}?limit=20&expiration_date.gte={today_iso}')
    option_samples = summarize_option_contracts(opt_payload, limit=3)
    if not option_samples:
        opt_payload = client.get(f'/v3/snapshot/options/{option_underlying}?limit=20')
        option_samples = summarize_option_contracts(opt_payload, limit=3)

    ws_params = [f'Q.{sym}' for sym in symbols if _STOCK_PARAM.fullmatch(sym)]
    if option_samples:
        ws_params.append(f"Q.{option_samples[0]['ticker']}")

    ws_result = asyncio.run(_probe_websocket(config, ws_params, seconds=seconds))
    stock_ages = ws_result.pop('_stock_ages')
    option_ages = ws_result.pop('_option_ages')

    stocks_rt = lic.stocks_realtime(now)
    options_rt = lic.options_realtime(now)
    qualified, reasons = evaluate_g2_readiness(
        session=session,
        stocks_realtime=stocks_rt,
        options_realtime=options_rt,
        stock_ws_frames=ws_result['stock_frames_total'],
        option_ws_frames=ws_result['option_frames_total'],
        stock_ages_ms=stock_ages,
        option_ages_ms=option_ages,
        ws_error=ws_result['error'],
        ws_closed=ws_result['ws_closed'],
    )

    return {
        'checked_at': now.isoformat(),
        'xnys_session': session,
        'license': {
            'status': lic.status,
            'products': list(lic.products),
            'stocks_realtime': stocks_rt,
            'options_realtime': options_rt,
            'max_connections': lic.max_connections,
            'rest_requests_per_minute': lic.rest_requests_per_minute,
            'traffic_remaining_gib': round(lic.traffic_remaining_gib, 3) if lic.traffic_remaining_gib is not None else None,
        },
        'rest_stocks': stock_rest,
        'orb_spy_quote_within_2s': orb_quote_ok,
        'orb_spy_quote_age_ms': orb_quote_age_ms,
        'rest_options_sample': option_samples,
        'websocket': ws_result,
        'g2_rth_qualified': qualified,
        'disqualifying_reasons': reasons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only G2 dual-asset Massive stock + options live probe.')
    parser.add_argument('--seconds', type=int, default=8, help='WebSocket observation duration (1-30s).')
    parser.add_argument('--symbols', default='SPY,AAPL', help='Comma-separated equity symbols.')
    parser.add_argument('--option-underlying', default='SPY', help='Underlying equity for options snapshot.')
    parser.add_argument('--output', type=Path, help='Optional path to write sanitized JSON artifact.')
    args = parser.parse_args(argv)

    seconds = max(1, min(30, args.seconds))
    symbols = tuple(s.strip().upper() for s in args.symbols.split(',') if s.strip())
    result = run_live_probe(seconds=seconds, symbols=symbols, option_underlying=args.option_underlying.strip().upper())
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + '\n', encoding='utf-8')
    print(rendered)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Unit tests for the G2 dual-asset live market stream probe."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
if str(REPO / 'scripts') not in sys.path:
    sys.path.insert(0, str(REPO / 'scripts'))


def test_parse_ws_quote_event_extracts_stock_and_option_ages():
    from probe_g2_live_stream import parse_ws_quote_event

    received = datetime(2026, 12, 9, 15, 0, 0, tzinfo=timezone.utc)
    ts_ms = int((received - timedelta(milliseconds=125)).timestamp() * 1000)

    stock = parse_ws_quote_event({'ev': 'Q', 'sym': 'SPY', 'bp': 610.1, 'ap': 610.15, 't': ts_ms}, received_at=received)
    assert stock is not None
    assert stock['kind'] == 'stock'
    assert abs(stock['age_ms'] - 125.0) <= 2.0

    opt = parse_ws_quote_event(
        {'ev': 'Q', 'sym': 'O:SPY261209C00610000', 'bp': 1.25, 'ap': 1.28, 't': ts_ms},
        received_at=received,
    )
    assert opt is not None and opt['kind'] == 'option'

    assert parse_ws_quote_event({'ev': 'T', 'sym': 'SPY', 'p': 610}, received_at=received) is None
    assert parse_ws_quote_event({'ev': 'Q', 'sym': 'SPY', 'bp': 0, 'ap': 1, 't': ts_ms}, received_at=received) is None


def test_evaluate_g2_readiness_fails_closed_outside_regular_hours_or_missing_options():
    from probe_g2_live_stream import evaluate_g2_readiness

    ok, reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=2,
        option_ws_frames=1,
        stock_ages_ms=[120.0, 200.0],
        option_ages_ms=[350.0],
    )
    assert ok is True and reasons == []

    off_ok, off_reasons = evaluate_g2_readiness(
        session='unknown',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=0,
        option_ws_frames=0,
    )
    assert off_ok is False
    assert set(off_reasons) == {'session_not_regular', 'stock_ws_no_frames', 'option_ws_no_frames'}

    stale_ok, stale_reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=2,
        option_ws_frames=2,
        stock_ages_ms=[100.0, 9000.0],
        option_ages_ms=[200.0, 15000.0],
    )
    assert stale_ok is False
    assert set(stale_reasons) == {'stock_ws_latency_exceeded', 'option_ws_latency_exceeded'}

    missing_lat_ok, missing_lat_reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=3,
        option_ws_frames=2,
        stock_ages_ms=[],
        option_ages_ms=[100.0],
        ws_error='MassiveWebSocketError: provider_rejected',
        ws_closed=False,
    )
    assert missing_lat_ok is False
    assert set(missing_lat_reasons) == {
        'ws_error',
        'ws_not_closed',
        'stock_ws_latency_missing',
        'option_ws_latency_missing',
    }

    bad_types_ok, bad_types_reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=1,
        option_ws_frames=1,
        stock_ages_ms=[float('nan')],
        option_ages_ms=[-0.0],
        ws_closed=1,  # non-bool int must fail closed
    )
    assert bad_types_ok is False
    assert set(bad_types_reasons) == {
        'ws_not_closed',
        'stock_ws_latency_exceeded',
        'option_ws_latency_exceeded',
    }

    overflow_ok, overflow_reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=1,
        option_ws_frames=1,
        stock_ages_ms=[10**400],
        option_ages_ms=[100.0],
    )
    assert overflow_ok is False
    assert overflow_reasons == ['stock_ws_latency_exceeded']


def test_parse_ws_quote_event_preserves_submillisecond_negative_age():
    from probe_g2_live_stream import evaluate_g2_readiness, parse_ws_quote_event

    received = datetime(2026, 12, 9, 15, 0, 0, tzinfo=timezone.utc)
    future_us = int((received + timedelta(microseconds=1)).timestamp() * 1_000_000)
    parsed = parse_ws_quote_event(
        {'ev': 'Q', 'sym': 'SPY', 'bp': 610.0, 'ap': 610.1, 't': future_us},
        received_at=received,
    )
    assert parsed is not None
    assert parsed['age_ms'] < 0.0
    ok, reasons = evaluate_g2_readiness(
        session='regular',
        stocks_realtime=True,
        options_realtime=True,
        stock_ws_frames=1,
        option_ws_frames=1,
        stock_ages_ms=[parsed['age_ms']],
        option_ages_ms=[100.0],
    )
    assert ok is False and reasons == ['stock_ws_latency_exceeded']


def test_summarize_option_and_rest_payloads_never_leak_secrets():
    from gabfin.providers.massive.rest import MassiveRestError
    from gabfin.providers.massive.ws import MassiveWebSocketError
    from probe_g2_live_stream import _safe_error, summarize_option_contracts, summarize_stock_rest_snapshot

    now = datetime(2026, 12, 9, 15, 0, 0, tzinfo=timezone.utc)
    ns = int((now - timedelta(seconds=1)).timestamp() * 1_000_000_000)

    stock = summarize_stock_rest_snapshot('SPY', {
        'ticker': {'ticker': 'SPY', 'lastQuote': {'p': 720.5, 'P': 720.6, 't': ns}, 'lastTrade': {'p': 720.55, 't': ns}},
    }, now=now)
    assert stock['ok'] is True and stock['bid'] == 720.5 and abs(stock['quote_age_ms'] - 1000.0) <= 5.0

    older_ns = ns - 10_000_000_000
    opts = summarize_option_contracts({
        'results': [
            {'details': {'ticker': 'O:SPY261209C00605000', 'strike_price': 605, 'expiration_date': '2026-12-09'},
             'last_quote': {'bid': 2.1, 'ask': 2.2, 'timeframe': 'REAL-TIME', 'last_updated': older_ns}},
            {'details': {'ticker': 'O:SPY261209C00610000', 'strike_price': 610, 'expiration_date': '2026-12-09'},
             'last_quote': {'bid': 1.2, 'ask': 1.25, 'timeframe': 'REAL-TIME', 'last_updated': ns}},
        ],
    }, limit=1)
    assert len(opts) == 1 and opts[0]['ticker'] == 'O:SPY261209C00610000'

    sanitized = _safe_error(RuntimeError('raw_unlabeled_secret_xyz'))
    assert sanitized == 'RuntimeError'
    assert _safe_error(MassiveWebSocketError('provider_rejected')) == 'MassiveWebSocketError: provider_rejected'
    assert _safe_error(MassiveWebSocketError('secret_token_999')) == 'MassiveWebSocketError'
    assert _safe_error(MassiveRestError('rate_limited', status=429)) == 'MassiveRestError: rate_limited'
    assert _safe_error(MassiveRestError('secret_url_999', status=500)) == 'MassiveRestError'


def test_probe_websocket_ignores_unsubscribed_symbols(monkeypatch):
    import asyncio
    import json
    from gabfin.providers.massive.config import MassiveConfig
    from gabfin.providers.massive.ws import MassiveWebSocket
    import probe_g2_live_stream

    class MockWire:
        def __init__(self):
            self.frames = asyncio.Queue()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send(self, message):
            ts_ms = int((datetime.now(timezone.utc) - timedelta(milliseconds=100)).timestamp() * 1000)
            await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscribed'}))
            await self.frames.put(json.dumps([
                {'ev': 'Q', 'sym': 'UNSOLICITED', 'bp': 10.0, 'ap': 10.1, 't': ts_ms},
                {'ev': 'Q', 'sym': 'O:UNSOLICITED261209C00100000', 'bp': 1.0, 'ap': 1.1, 't': ts_ms},
                {'ev': 'Q', 'sym': 'SPY', 'bp': 610.0, 'ap': 610.1, 't': ts_ms},
            ]))

        async def recv(self):
            return await self.frames.get()

    monkeypatch.setattr(probe_g2_live_stream, 'MassiveWebSocket', lambda cfg: MassiveWebSocket(cfg, connect=lambda u, k: MockWire()))
    cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture')
    result = asyncio.run(probe_g2_live_stream._probe_websocket(cfg, ['Q.SPY'], seconds=1))
    assert result['ws_closed'] is True
    assert result['error'] is None
    assert result['stock_frames_total'] == 1
    assert result['option_frames_total'] == 0
    assert result['stock_frames_by_symbol'] == {'SPY': 1}
    assert result['unsubscribed_frames_ignored'] == 2

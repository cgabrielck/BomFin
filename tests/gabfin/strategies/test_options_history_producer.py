"""RED tests for resumable historical options producer & zero-look-ahead checkpoint."""
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_history_producer import (
    HISTORICAL_OI_STATUS,
    HistoricalLiquidityRule,
    HistoricalOptionQuote,
    OptionsHistoryCheckpoint,
    OptionsHistoryProducer,
    parse_occ_contract_row,
)

NY = ZoneInfo('America/New_York')


def _xnys_calendar() -> CalendarSnapshot:
    # Include 2025-11-26, 2025-11-28 (half-day 13:00 close!) to verify half-day handling,
    # plus 2025-10-01 and 2025-10-02 for T-1 lagged volume tests.
    sessions = [
        (date(2025, 10, 1), 16),
        (date(2025, 10, 2), 16),
        (date(2025, 11, 26), 16),
        (date(2025, 11, 28), 13),  # Black Friday half-day early close
    ]
    windows = tuple(
        SessionWindow(
            schema_version='1.0',
            session='regular',
            start=datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(timezone.utc),
            end=datetime(d.year, d.month, d.day, close_hr, 0, tzinfo=NY).astimezone(timezone.utc),
        )
        for d, close_hr in sessions
    )
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='test-xnys',
        coverage_start=datetime(2025, 10, 1, 0, 0, tzinfo=timezone.utc),
        coverage_end=datetime(2025, 11, 30, 0, 0, tzinfo=timezone.utc),
        windows=windows,
    )


class FakeMassiveClient:
    def __init__(self, responses):
        self._responses = responses
        self.calls = []
        self._requests = 0

    @property
    def stats(self):
        return {'requests': self._requests, 'rate_limited': 0}

    def get(self, path: str, *, products=None):
        self.calls.append(path)
        self._requests += 1
        key = path
        if key not in self._responses:
            # prefix match fallback for tests
            for cand, val in self._responses.items():
                if path.startswith(cand):
                    return val
            raise AssertionError(f'Unexpected GET {path}')
        val = self._responses[key]
        if isinstance(val, Exception):
            raise val
        return val

    def results(self, path: str, *, max_pages: int = 1000):
        cur = path
        for _ in range(max_pages):
            payload = self.get(cur)
            for row in payload.get('results', []):
                yield row
            nxt = payload.get('next_url')
            if not nxt:
                return
            cur = nxt


def test_parse_occ_contract_row_filters_non_spy_and_extracts_atm():
    row = {
        'ticker': 'O:SPY251017C00660000',
        'contract_type': 'call',
        'strike_price': 660.0,
        'expiration_date': '2025-10-17',
        'underlying_ticker': 'SPY',
    }
    parsed = parse_occ_contract_row(row)
    assert parsed is not None
    assert parsed.symbol == 'O:SPY251017C00660000'
    assert parsed.strike == Decimal('660')
    assert parsed.side == 'call'
    assert parsed.expiry == date(2025, 10, 17)

    # Non-SPY or mismatched strike rejected; omitted expiration_date parses from OCC symbol
    assert parse_occ_contract_row({**row, 'underlying_ticker': 'QQQ', 'ticker': 'O:QQQ251017C00660000'}) is None
    assert parse_occ_contract_row({**row, 'strike_price': 665.0}) is None
    no_exp = {k: v for k, v in row.items() if k != 'expiration_date'}
    parsed_fallback = parse_occ_contract_row(no_exp)
    assert parsed_fallback is not None and parsed_fallback.expiry == date(2025, 10, 17)


def test_t1_lagged_volume_rejects_same_day_eod_bar(tmp_path):
    db_path = tmp_path / 'cp.sqlite'
    cal = _xnys_calendar()
    session_day = date(2025, 10, 2)
    prev_day = date(2025, 10, 1)
    sym = 'O:SPY251017C00660000'

    # Malicious/buggy response returning day T (2025-10-02) timestamp instead of T-1 (2025-10-01)
    same_day_ts_ms = int(datetime(2025, 10, 2, 20, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 10, 2, 9, 31, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 10, 2, 15, 58, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [{
                'ticker': sym,
                'contract_type': 'call',
                'strike_price': 660.0,
                'expiration_date': '2025-10-17',
                'underlying_ticker': 'SPY',
            }],
        },
        f'/v2/aggs/ticker/{quote(sym, safe="")}/range/1/day/{prev_day}/{prev_day}': {
            'results': [{'t': same_day_ts_ms, 'v': 9999}],
        },
        f'/v3/quotes/{quote(sym, safe="")}': {
            'results': [
                {'bid_price': 6.0, 'ask_price': 6.2, 'bid_size': 10, 'ask_size': 12, 'sip_timestamp': open_ns},
                {'bid_price': 6.1, 'ask_price': 6.3, 'bid_size': 10, 'ask_size': 12, 'sip_timestamp': close_ns},
            ],
        },
    })
    checkpoint = OptionsHistoryCheckpoint(db_path)
    producer = OptionsHistoryProducer(client=client, checkpoint=checkpoint, calendar=cal)
    out = producer.collect_session(session_day=session_day, spy_open=Decimal('660'), max_requests=20)
    # T-1 bar timestamp belonged to session_day (look-ahead), so lagged volume must remain None / ineligible!
    assert len(out.contracts) == 1
    assert out.contracts[0].lagged_t1_volume is None
    assert out.contracts[0].historical_oi_status == HISTORICAL_OI_STATUS
    assert out.contracts[0].eligible_opening(HistoricalLiquidityRule()) is False


def test_producer_resumes_from_checkpoint_and_handles_halfday_and_two_sided_sizes(tmp_path):
    db_path = tmp_path / 'cp.sqlite'
    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)  # Half day: closes 13:00 ET!
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'

    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    # 12:57 ET is inside half-day closing window [12:55, 13:00]!
    close_half_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    def _quote_resp(open_bs, open_as):
        return {
            'results': [{
                'bid_price': 6.40,
                'ask_price': 6.60,
                'bid_size': open_bs,
                'ask_size': open_as,
                'sip_timestamp': open_ns,
            }]
        }

    q_call = quote(call_sym, safe='')
    q_put = quote(put_sym, safe='')
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0,
                 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0,
                 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_call}/range/1/day/{prev_day}/{prev_day}': {
            'results': [{'t': prev_ts_ms, 'v': 150}],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {
            'results': [{'t': prev_ts_ms, 'v': 220}],
        },
        f'/v3/quotes/{q_call}?timestamp.gte={open_gte}': _quote_resp(15, 20),
        f'/v3/quotes/{q_call}?timestamp.gte={close_gte}': {
            'results': [{'bid_price': 6.80, 'ask_price': 7.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_half_ns}],
        },
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': _quote_resp(0, 15),  # one-sided size -> ineligible!
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {
            'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_half_ns}],
        },
    })
    checkpoint = OptionsHistoryCheckpoint(db_path)
    producer = OptionsHistoryProducer(client=client, checkpoint=checkpoint, calendar=cal)
    first = producer.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=50)
    assert first.completed is False
    assert first.reason == 'missing_session_quotes'
    by_sym = {c.symbol: c for c in first.contracts}
    assert by_sym[call_sym].eligible_opening(HistoricalLiquidityRule()) is True
    assert by_sym[call_sym].closing_bid == Decimal('6.80')
    assert by_sym[put_sym].eligible_opening(HistoricalLiquidityRule()) is False  # bid_size=0

    # Complete contract (call_sym) stays cached while incomplete put_sym (bid_size=0 -> opening_bid=None) re-checks;
    # once all contracts are complete, subsequent run returns cached_checkpoint with zero HTTP calls!
    calls_before = len(client.calls)
    client._responses[f'/v3/quotes/{q_put}?timestamp.gte={open_gte}'] = _quote_resp(15, 15)
    healed = producer.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=50)
    assert healed.completed is True
    call_symbol_fetches = [c for c in client.calls[calls_before:] if q_call in c]
    assert call_symbol_fetches == []  # complete call_sym was skipped cleanly!
    assert any(q_put in c for c in client.calls[calls_before:])  # incomplete put_sym healed!
    calls_after_heal = len(client.calls)
    second = producer.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=50)
    assert len(client.calls) == calls_after_heal
    assert second.completed is True
    assert second.reason == 'cached_checkpoint'
    summary = checkpoint.read_summary()
    assert summary['session_count'] == 1
    assert summary['contract_session_pairs'] == 2


def test_budget_exhaustion_marks_incomplete_and_missing_checkpoint_stays_read_only(tmp_path):
    db_path = tmp_path / 'nonexistent.sqlite'
    cp_missing = OptionsHistoryCheckpoint(db_path)
    assert cp_missing.read_summary()['status'] == 'not_initialized'
    assert not db_path.exists()

    cal = _xnys_calendar()
    sym = 'O:SPY251212C00670000'
    client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [{'ticker': sym, 'contract_type': 'call', 'strike_price': 670.0,
                         'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'}],
        },
    })
    cp = OptionsHistoryCheckpoint(tmp_path / 'partial.sqlite')
    producer = OptionsHistoryProducer(client=client, checkpoint=cp, calendar=cal)
    # 2 requests only covers the two catalog calls (expired=true/false), leaving <3 for contract quotes
    res = producer.collect_session(session_day=date(2025, 11, 28), spy_open=Decimal('670'), max_requests=2)
    assert res.completed is False
    assert res.reason == 'request_budget_exhausted'
    assert not cp.is_session_completed(date(2025, 11, 28))


def test_checkpoint_refuses_symlinks_even_when_target_missing(tmp_path, monkeypatch):
    import sqlite3
    sym_path = tmp_path / 'sym.sqlite'
    cp = OptionsHistoryCheckpoint(sym_path)
    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == sym_path)
    with pytest.raises(sqlite3.OperationalError, match='options_checkpoint_unavailable'):
        cp.read_summary()
    with pytest.raises(sqlite3.OperationalError, match='options_checkpoint_unavailable'):
        cp.is_session_completed(date(2025, 11, 28))


def test_producer_sends_as_of_tracks_active_contracts_rejects_zero_size_close_and_cycles(tmp_path):
    from gabfin.strategies.options_history_producer import HistoricalOptionQuote
    sessions = [(date(2025, 10, 1), 16), (date(2025, 10, 2), 16)]
    windows = tuple(
        SessionWindow(
            schema_version='1.0',
            session='regular',
            start=datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(timezone.utc),
            end=datetime(d.year, d.month, d.day, hr, 0, tzinfo=NY).astimezone(timezone.utc),
        )
        for d, hr in sessions
    )
    cal = CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='test-xnys',
        coverage_start=datetime(2025, 9, 30, 0, 0, tzinfo=timezone.utc),
        coverage_end=datetime(2025, 10, 5, 0, 0, tzinfo=timezone.utc),
        windows=windows,
    )
    # 1. Pagination cycle must fail closed (completed=False)
    loop_url = '/v3/reference/options/contracts?underlying_ticker=SPY&as_of=2025-10-01&expired=true&expiration_date.gte=2025-10-08&expiration_date.lte=2025-11-15&strike_price.gte=667&strike_price.lte=674&limit=250&sort=expiration_date&order=asc'
    loop_client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [],
            'next_url': f'https://api.massive.com{loop_url}',
        },
    })
    cp_loop = OptionsHistoryCheckpoint(tmp_path / 'loop.sqlite')
    prod_loop = OptionsHistoryProducer(client=loop_client, checkpoint=cp_loop, calendar=cal)
    res_loop = prod_loop.collect_session(session_day=date(2025, 10, 1), spy_open=Decimal('670'), max_requests=20)
    assert res_loop.completed is False
    assert any('as_of=2025-10-01' in c for c in loop_client.calls)

    # 2. Seed Day 1 active contract O:SPY251003C00670000; on Day 2 (DTE=1 < 7 and SPY jumped +$30),
    # collect_session still carries it forward for exit valuation alongside Day 2 ATM O:SPY251017C00700000,
    # while zero-size close quotes are rejected.
    cp = OptionsHistoryCheckpoint(tmp_path / 'life.sqlite')
    held_sym = 'O:SPY251003C00670000'
    atm_d2_sym = 'O:SPY251017C00700000'
    cp.save_quote(HistoricalOptionQuote(
        symbol=held_sym, session_day=date(2025, 10, 1), expiry=date(2025, 10, 3),
        side='call', strike=Decimal('670'), lagged_t1_volume=300,
        opening_bid=Decimal('5.00'), opening_ask=Decimal('5.10'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=1, closing_bid=Decimal('5.20'), closing_ask=Decimal('5.30'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=2,
    ))
    cp.mark_session(session_day=date(2025, 10, 1), prev_session_day=None,
                    spy_open=Decimal('670'), completed=True, contract_count=1)
    q_held = quote(held_sym, safe='')
    q_atm_d2 = quote(atm_d2_sym, safe='')
    d2_open_ns = int(datetime(2025, 10, 2, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    d2_close_ns = int(datetime(2025, 10, 2, 15, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    d1_ts_ms = int(datetime(2025, 10, 1, 16, 0, tzinfo=NY).astimezone(timezone.utc).timestamp() * 1000)
    life_client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [{
                'ticker': atm_d2_sym,
                'contract_type': 'call',
                'strike_price': 700.0,
                'expiration_date': '2025-10-17',
                'underlying_ticker': 'SPY',
            }],
        },
        f'/v2/aggs/ticker/{q_held}/range/1/day/2025-10-01/2025-10-01': {'results': [{'t': d1_ts_ms, 'v': 250}]},
        f'/v3/quotes/{q_held}?timestamp.gte={d2_open_ns}': {
            'results': [{'bid_price': 29.90, 'ask_price': 30.10, 'bid_size': 12, 'ask_size': 12, 'sip_timestamp': d2_open_ns + 1_000_000_000}],
        },
        f'/v3/quotes/{q_held}?timestamp.gte={d2_close_ns}': {
            'results': [{'bid_price': 28.00, 'ask_price': 28.20, 'bid_size': 0, 'ask_size': 10, 'sip_timestamp': d2_close_ns + 1_000_000_000}],
        },
        f'/v2/aggs/ticker/{q_atm_d2}/range/1/day/2025-10-01/2025-10-01': {'results': [{'t': d1_ts_ms, 'v': 400}]},
        f'/v3/quotes/{q_atm_d2}?timestamp.gte={d2_open_ns}': {
            'results': [{'bid_price': 6.00, 'ask_price': 6.20, 'bid_size': 15, 'ask_size': 15, 'sip_timestamp': d2_open_ns + 1_000_000_000}],
        },
        f'/v3/quotes/{q_atm_d2}?timestamp.gte={d2_close_ns}': {
            'results': [{'bid_price': 6.30, 'ask_price': 6.50, 'bid_size': 15, 'ask_size': 15, 'sip_timestamp': d2_close_ns + 1_000_000_000}],
        },
    })
    prod_life = OptionsHistoryProducer(client=life_client, checkpoint=cp, calendar=cal)
    res_d2 = prod_life.collect_session(session_day=date(2025, 10, 2), spy_open=Decimal('700'), max_requests=20)
    assert res_d2.completed is False
    assert res_d2.reason == 'missing_session_quotes'
    assert any('as_of=2025-10-02' in c for c in life_client.calls)
    by_sym = {c.symbol: c for c in res_d2.contracts}
    assert held_sym in by_sym and atm_d2_sym in by_sym
    assert by_sym[held_sym].opening_bid == Decimal('29.90')
    assert by_sym[held_sym].closing_bid is None  # zero-size quote rejected!
    assert by_sym[held_sym].closing_ask is None

    # 3. Empty ATM catalog on a regular session MUST NOT mark completed=True!
    empty_client = FakeMassiveClient({'/v3/reference/options/contracts': {'results': []}})
    cp_empty = OptionsHistoryCheckpoint(tmp_path / 'empty_atm.sqlite')
    prod_empty = OptionsHistoryProducer(client=empty_client, checkpoint=cp_empty, calendar=cal)
    res_empty = prod_empty.collect_session(session_day=date(2025, 10, 1), spy_open=Decimal('670'), max_requests=20)
    assert res_empty.completed is False
    assert res_empty.reason == 'empty_atm_catalog'
    assert not cp_empty.is_session_completed(date(2025, 10, 1))

    # CLI _to_research_chain and _load_completed_chains verification (seed valid DTE-16 ATM quote on Day 1)
    from gabfin.strategies.options_replay import Bar
    from scripts.run_options_coverage_v2 import _load_completed_chains, _to_research_chain
    cp.save_quote(HistoricalOptionQuote(
        symbol='O:SPY251017C00670000', session_day=date(2025, 10, 1), expiry=date(2025, 10, 17),
        side='call', strike=Decimal('670'), lagged_t1_volume=350,
        opening_bid=Decimal('6.00'), opening_ask=Decimal('6.20'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=1, closing_bid=Decimal('6.20'), closing_ask=Decimal('6.40'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=2,
    ))
    cp.mark_session(session_day=date(2025, 10, 1), prev_session_day=None,
                    spy_open=Decimal('670'), completed=True, contract_count=2)
    cp.mark_session(session_day=date(2025, 10, 2), prev_session_day=date(2025, 10, 1),
                    spy_open=Decimal('700'), completed=False, contract_count=1)
    chains_loaded = _load_completed_chains(
        cp, [Bar(date(2025, 10, 1), Decimal('670'), Decimal('671')), Bar(date(2025, 10, 2), Decimal('700'), Decimal('701'))],
        {d: w for (d, _), w in zip(sessions, windows)},
    )
    assert date(2025, 10, 1) in chains_loaded
    assert date(2025, 10, 2) not in chains_loaded  # incomplete session excluded!

    # Closing snapshot uses closing sizes (not opening sizes)
    q_diff_sizes = HistoricalOptionQuote(
        symbol=held_sym, session_day=date(2025, 10, 1), expiry=date(2025, 10, 3),
        side='call', strike=Decimal('670'), lagged_t1_volume=300,
        opening_bid=Decimal('5.00'), opening_ask=Decimal('5.10'), opening_bid_size=11, opening_ask_size=12,
        opening_ts_ns=1, closing_bid=Decimal('5.20'), closing_ask=Decimal('5.30'),
        closing_bid_size=7, closing_ask_size=8, closing_ts_ns=2,
    )
    hc = _to_research_chain((q_diff_sizes,), windows[0])
    assert hc.opening[0].opening_bid_size == 11 and hc.opening[0].opening_ask_size == 12
    assert hc.closing[0].opening_bid_size == 7 and hc.closing[0].opening_ask_size == 8


def test_producer_rejects_legacy_empty_completed_cache_and_recovers_missing_closing_quote(tmp_path):
    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    sym = 'O:SPY251212C00670000'
    q_sym = quote(sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    # 1. Legacy empty session marked completed=True MUST NOT return cached_checkpoint
    cp_legacy = OptionsHistoryCheckpoint(tmp_path / 'legacy_empty.sqlite')
    cp_legacy.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=0,
    )
    empty_client = FakeMassiveClient({'/v3/reference/options/contracts': {'results': []}})
    res_legacy = OptionsHistoryProducer(
        client=empty_client, checkpoint=cp_legacy, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=20)
    assert res_legacy.completed is False
    assert res_legacy.reason != 'cached_checkpoint'

    # 2. Missing closing quote on run 1 marks missing_session_quotes; run 2 heals the missing closing quote
    close_available = [False]
    class _RecoveringClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, path: str):
            self.calls.append(path)
            if path.startswith('/v3/reference/options/contracts') and 'expired=false' in path:
                return {'results': [{'ticker': sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'}]}
            if path.startswith('/v3/reference/options/contracts'):
                return {'results': []}
            if path.startswith(f'/v2/aggs/ticker/{q_sym}'):
                return {'results': [{'t': prev_ts_ms, 'v': 250}]}
            if path.startswith(f'/v3/quotes/{q_sym}?timestamp.gte={open_gte}'):
                return {'results': [{'bid_price': 6.40, 'ask_price': 6.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]}
            if path.startswith(f'/v3/quotes/{q_sym}?timestamp.gte={close_gte}'):
                if close_available[0]:
                    return {'results': [{'bid_price': 6.80, 'ask_price': 7.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]}
                return {'results': []}
            return {'results': []}

    cp_heal = OptionsHistoryCheckpoint(tmp_path / 'heal.sqlite')
    rec_client = _RecoveringClient()
    prod_heal = OptionsHistoryProducer(client=rec_client, checkpoint=cp_heal, calendar=cal)
    r1 = prod_heal.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert r1.completed is False
    assert r1.reason == 'missing_session_quotes'
    close_available[0] = True
    r2 = prod_heal.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert r2.completed is True
    assert r2.reason == 'ok'
    assert r2.contracts[0].closing_bid == Decimal('6.80')


def test_producer_heals_partial_put_missing_close_and_zero_size_close_on_resume(tmp_path):
    from gabfin.strategies.options_history_producer import HistoricalOptionQuote

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'
    q_call = quote(call_sym, safe='')
    q_put = quote(put_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    # Case A: Legacy completed=True checkpoint has complete Call + Put missing closing quote -> MUST heal Put!
    cp_a = OptionsHistoryCheckpoint(tmp_path / 'case_a.sqlite')
    cp_a.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=200,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_a.save_quote(HistoricalOptionQuote(
        symbol=put_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='put', strike=Decimal('670'), lagged_t1_volume=200,
        opening_bid=Decimal('5.40'), opening_ask=Decimal('5.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=None, closing_ask=None,
        closing_bid_size=None, closing_ask_size=None, closing_ts_ns=None,
    ))
    cp_a.mark_session(session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2)

    client_a = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    prod_a = OptionsHistoryProducer(client=client_a, checkpoint=cp_a, calendar=cal)
    res_a = prod_a.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_a.reason == 'ok'
    assert res_a.completed is True
    assert res_a.requests_used > 0
    assert all(q_call not in c for c in client_a.calls)  # Complete Call skipped!
    by_sym_a = {q.symbol: q for q in res_a.contracts}
    assert by_sym_a[put_sym].closing_bid == Decimal('5.80')

    # Case B: Zero closing_bid_size=0 in DB row must be re-fetched on resume rather than skipped!
    cp_b = OptionsHistoryCheckpoint(tmp_path / 'case_b.sqlite')
    cp_b.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=200,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=0, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_b.mark_session(session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=False, contract_count=1)
    client_b = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_call}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 250}]},
        f'/v3/quotes/{q_call}?timestamp.gte={open_gte}': {'results': [{'bid_price': 6.40, 'ask_price': 6.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_call}?timestamp.gte={close_gte}': {'results': [{'bid_price': 6.80, 'ask_price': 7.00, 'bid_size': 12, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    prod_b = OptionsHistoryProducer(client=client_b, checkpoint=cp_b, calendar=cal)
    res_b = prod_b.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_b.completed is True
    assert res_b.reason == 'ok'
    assert res_b.contracts[0].closing_bid_size == 12


def test_incomplete_put_close_blocks_completed_flag_and_replay_loader(tmp_path):
    from scripts.run_options_coverage_v2 import _load_completed_chains
    from gabfin.strategies.options_replay import Bar

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'
    q_call = quote(call_sym, safe='')
    q_put = quote(put_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    # Complete Call + Put with closing_bid_size=0 MUST NOT mark completed=True on run 1 or run 2!
    client = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_call}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 250}]},
        f'/v3/quotes/{q_call}?timestamp.gte={open_gte}': {'results': [{'bid_price': 6.40, 'ask_price': 6.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_call}?timestamp.gte={close_gte}': {'results': [{'bid_price': 6.80, 'ask_price': 7.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 0, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    cp = OptionsHistoryCheckpoint(tmp_path / 'strict_complete.sqlite')
    prod = OptionsHistoryProducer(client=client, checkpoint=cp, calendar=cal)
    r1 = prod.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert r1.completed is False
    assert r1.reason == 'missing_session_quotes'
    assert not cp.is_session_completed(session_day)
    r2 = prod.collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert r2.completed is False
    assert r2.reason == 'missing_session_quotes'

    # Even if a legacy checkpoint manually forced completed=True on that incomplete session, replay loader refuses it!
    cp.mark_session(session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2)
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
    loaded = _load_completed_chains(cp, [Bar(session_day, Decimal('670'), Decimal('671'))], win_map)
    assert session_day not in loaded


def test_legacy_checkpoint_missing_contract_row_and_float_size_rejected_by_resume_and_replay(tmp_path):
    import sqlite3
    from gabfin.strategies.options_replay import Bar
    from scripts.run_options_coverage_v2 import _load_completed_chains

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'
    q_call = quote(call_sym, safe='')
    q_put = quote(put_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
    bars = [Bar(session_day, Decimal('670'), Decimal('671'))]

    # Case A: completed=True with contract_count=2, but Put row is missing -> resume heals and replay refuses until complete!
    cp_missing_row = OptionsHistoryCheckpoint(tmp_path / 'missing_put.sqlite')
    cp_missing_row.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=250,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_missing_row.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2,
    )
    assert session_day not in _load_completed_chains(cp_missing_row, bars, win_map)

    client_heal = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    res_a = OptionsHistoryProducer(
        client=client_heal, checkpoint=cp_missing_row, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_a.reason == 'ok'
    assert res_a.completed is True
    assert res_a.requests_used > 0
    assert len(res_a.contracts) == 2
    assert all(q_call not in c for c in client_heal.calls)
    loaded_a = _load_completed_chains(cp_missing_row, bars, win_map)
    assert session_day in loaded_a
    assert len(loaded_a[session_day].opening) == 2
    assert len(loaded_a[session_day].closing) == 2

    # Case B: SQLite REAL 1.5 in closing_bid_size must fail closed in replay AND trigger healing on resume!
    cp_float = OptionsHistoryCheckpoint(tmp_path / 'float_size.sqlite')
    for sym, side, ob, oa, cb, ca in (
        (call_sym, 'call', Decimal('6.40'), Decimal('6.60'), Decimal('6.80'), Decimal('7.00')),
        (put_sym, 'put', Decimal('5.40'), Decimal('5.60'), Decimal('5.80'), Decimal('6.00')),
    ):
        cp_float.save_quote(HistoricalOptionQuote(
            symbol=sym, session_day=session_day, expiry=date(2025, 12, 12),
            side=side, strike=Decimal('670'), lagged_t1_volume=250,
            opening_bid=ob, opening_ask=oa, opening_bid_size=10, opening_ask_size=10,
            opening_ts_ns=open_ns, closing_bid=cb, closing_ask=ca,
            closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
        ))
    cp_float.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2,
    )
    conn = sqlite3.connect(cp_float.path)
    conn.execute(
        'UPDATE options_quotes SET closing_bid_size = 1.5 WHERE session_day = ? AND symbol = ?',
        (session_day.isoformat(), put_sym),
    )
    conn.commit()
    conn.close()

    # Replay MUST reject session rather than loading 2 opening + 1 closing!
    assert session_day not in _load_completed_chains(cp_float, bars, win_map)

    client_float_heal = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 14, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    res_b = OptionsHistoryProducer(
        client=client_float_heal, checkpoint=cp_float, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_b.reason == 'ok'
    assert res_b.completed is True
    assert res_b.requests_used > 0
    by_sym_b = {q.symbol: q for q in res_b.contracts}
    assert type(by_sym_b[put_sym].closing_bid_size) is int and by_sym_b[put_sym].closing_bid_size == 14
    loaded_b = _load_completed_chains(cp_float, bars, win_map)
    assert session_day in loaded_b
    assert len(loaded_b[session_day].opening) == 2
    assert len(loaded_b[session_day].closing) == 2

    bad_open_quote = HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=250,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'),
        opening_bid_size=1.5, opening_ask_size=10, opening_ts_ns=open_ns,  # type: ignore[arg-type]
        closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    )
    assert bad_open_quote.eligible_opening() is False


def test_max_requests_hard_cap_includes_http_503_retries(tmp_path):
    from gabfin.providers.massive.config import MassiveConfig
    from gabfin.providers.massive.rest import MassiveRestClient, Response

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    sym = 'O:SPY251212C00670000'
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000

    # Case A: alternating 503 -> 200 with max_requests=2 MUST execute at most 2 HTTP transport attempts!
    calls_a: list[str] = []

    def transport_a(req):
        calls_a.append(req.url)
        if len(calls_a) % 2 == 1:
            return Response(503, {})
        return Response(200, {
            'results': [{'ticker': sym, 'contract_type': 'call', 'strike_price': 670.0,
                         'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'}],
        })

    cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture-client-secret')
    client_a = MassiveRestClient(cfg, transport=transport_a, sleeper=lambda _: None)
    cp_a = OptionsHistoryCheckpoint(tmp_path / 'cap_2.sqlite')
    res_a = OptionsHistoryProducer(
        client=client_a, checkpoint=cp_a, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=2)
    assert len(calls_a) == 2
    assert client_a.stats['requests'] == 2
    assert res_a.requests_used == 2
    assert res_a.completed is False
    assert res_a.reason == 'request_budget_exhausted'

    # Case B: continuous 503 with max_requests=1 MUST stop after 1 HTTP transport attempt!
    calls_b: list[str] = []

    def transport_b(req):
        calls_b.append(req.url)
        return Response(503, {})

    client_b = MassiveRestClient(cfg, transport=transport_b, sleeper=lambda _: None)
    cp_b = OptionsHistoryCheckpoint(tmp_path / 'cap_1.sqlite')
    res_b = OptionsHistoryProducer(
        client=client_b, checkpoint=cp_b, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=1)
    assert len(calls_b) == 1
    assert client_b.stats['requests'] == 1
    assert res_b.requests_used == 1
    assert res_b.completed is False
    assert res_b.reason == 'request_budget_exhausted'

    # Case C: mid-contract 503->200 retry consumes real attempts toward max_requests=5!
    calls_c: list[str] = []

    def transport_c(req):
        calls_c.append(req.url)
        n = len(calls_c)
        if n == 1:
            return Response(200, {
                'results': [{'ticker': sym, 'contract_type': 'call', 'strike_price': 670.0,
                             'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'}],
            })
        if n == 2:
            return Response(200, {'results': []})
        if n == 3:
            return Response(503, {})
        if n == 4:
            return Response(200, {'results': [{'t': prev_ts_ms, 'v': 250}]})
        return Response(200, {'results': [{'bid_price': 6.40, 'ask_price': 6.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]})

    client_c = MassiveRestClient(cfg, transport=transport_c, sleeper=lambda _: None)
    cp_c = OptionsHistoryCheckpoint(tmp_path / 'cap_5.sqlite')
    res_c = OptionsHistoryProducer(
        client=client_c, checkpoint=cp_c, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=5)
    assert len(calls_c) <= 5 and len(calls_c) == 5
    assert client_c.stats['requests'] == 5
    assert res_c.requests_used == 5
    assert res_c.completed is False
    assert res_c.reason == 'request_budget_exhausted'


def test_checkpoint_completion_consistency_and_nan_strike_self_healing(tmp_path):
    import sqlite3
    from gabfin.strategies.options_replay import Bar
    from scripts.run_options_coverage_v2 import _load_completed_chains

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'
    q_put = quote(put_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
    bars = [Bar(session_day, Decimal('670'), Decimal('671'))]

    # Subcase A: completed=True with contract_count=2 but only 1 quote row saved -> is_session_completed & read_summary MUST reject!
    cp_partial = OptionsHistoryCheckpoint(tmp_path / 'cp_partial_meta.sqlite')
    cp_partial.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=250,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_partial.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2,
    )
    assert cp_partial.is_session_completed(session_day) is False
    assert cp_partial.read_summary()['completed_sessions'] == 0
    assert session_day not in _load_completed_chains(cp_partial, bars, win_map)

    # Subcase B: Legacy row with strike='NaN' MUST fail closed safely without throwing ValueError and self-heal on resume!
    cp_nan = OptionsHistoryCheckpoint(tmp_path / 'cp_nan_strike.sqlite')
    for sym, side, ob, oa, cb, ca in (
        (call_sym, 'call', Decimal('6.40'), Decimal('6.60'), Decimal('6.80'), Decimal('7.00')),
        (put_sym, 'put', Decimal('5.40'), Decimal('5.60'), Decimal('5.80'), Decimal('6.00')),
    ):
        cp_nan.save_quote(HistoricalOptionQuote(
            symbol=sym, session_day=session_day, expiry=date(2025, 12, 12),
            side=side, strike=Decimal('670'), lagged_t1_volume=250,
            opening_bid=ob, opening_ask=oa, opening_bid_size=10, opening_ask_size=10,
            opening_ts_ns=open_ns, closing_bid=cb, closing_ask=ca,
            closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
        ))
    cp_nan.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2,
    )
    conn = sqlite3.connect(cp_nan.path)
    conn.execute(
        "UPDATE options_quotes SET strike = 'NaN' WHERE session_day = ? AND symbol = ?",
        (session_day.isoformat(), put_sym),
    )
    conn.commit()
    conn.close()

    assert cp_nan.is_session_completed(session_day) is False
    assert cp_nan.read_summary()['completed_sessions'] == 0
    assert session_day not in _load_completed_chains(cp_nan, bars, win_map)
    active = cp_nan.read_active_contracts_before(date(2025, 11, 29))
    assert [c.symbol for c in active] == [call_sym]

    client_heal = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    res_heal = OptionsHistoryProducer(
        client=client_heal, checkpoint=cp_nan, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_heal.completed is True
    assert res_heal.reason == 'ok'
    by_sym = {q.symbol: q for q in res_heal.contracts}
    assert by_sym[put_sym].strike == Decimal('670')
    assert cp_nan.is_session_completed(session_day) is True
    assert cp_nan.read_summary()['completed_sessions'] == 1
    assert session_day in _load_completed_chains(cp_nan, bars, win_map)


def test_checkpoint_rejects_out_of_band_strike_and_recovers_corrupt_expiry_without_raising(tmp_path):
    import sqlite3
    from gabfin.strategies.options_replay import Bar
    from scripts.run_options_coverage_v2 import _load_completed_chains

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    put_sym = 'O:SPY251212P00670000'
    oob_sym = 'O:SPY251212C00800000'
    q_put = quote(put_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
    bars = [Bar(session_day, Decimal('670'), Decimal('671'))]

    # Subcase A: Out-of-band $800 strike with spy_open=$670 -> ALL layers (checkpoint, summary, replay, resume) reject!
    cp_oob = OptionsHistoryCheckpoint(tmp_path / 'cp_oob.sqlite')
    cp_oob.save_quote(HistoricalOptionQuote(
        symbol=oob_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('800'), lagged_t1_volume=300,
        opening_bid=Decimal('1.00'), opening_ask=Decimal('1.05'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('1.10'), closing_ask=Decimal('1.15'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_oob.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=1,
    )
    assert cp_oob.is_session_completed(session_day) is False
    assert cp_oob.read_summary()['completed_sessions'] == 0
    assert session_day not in _load_completed_chains(cp_oob, bars, win_map)
    client_oob = FakeMassiveClient({'/v3/reference/options/contracts': {'results': []}})
    res_oob = OptionsHistoryProducer(
        client=client_oob, checkpoint=cp_oob, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=10)
    assert res_oob.completed is False
    assert res_oob.reason != 'cached_checkpoint'

    # Subcase B: Corrupt expiry='not-a-date' fails closed safely without raising ValueError and heals on resume!
    cp_exp = OptionsHistoryCheckpoint(tmp_path / 'cp_corrupt_expiry.sqlite')
    for sym, side, ob, oa, cb, ca in (
        (call_sym, 'call', Decimal('6.40'), Decimal('6.60'), Decimal('6.80'), Decimal('7.00')),
        (put_sym, 'put', Decimal('5.40'), Decimal('5.60'), Decimal('5.80'), Decimal('6.00')),
    ):
        cp_exp.save_quote(HistoricalOptionQuote(
            symbol=sym, session_day=session_day, expiry=date(2025, 12, 12),
            side=side, strike=Decimal('670'), lagged_t1_volume=250,
            opening_bid=ob, opening_ask=oa, opening_bid_size=10, opening_ask_size=10,
            opening_ts_ns=open_ns, closing_bid=cb, closing_ask=ca,
            closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
        ))
    cp_exp.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=2,
    )
    conn = sqlite3.connect(cp_exp.path)
    conn.execute(
        "UPDATE options_quotes SET expiry = 'not-a-date' WHERE session_day = ? AND symbol = ?",
        (session_day.isoformat(), put_sym),
    )
    conn.commit()
    conn.close()

    assert cp_exp.is_session_completed(session_day) is False
    assert cp_exp.read_summary()['completed_sessions'] == 0
    assert session_day not in _load_completed_chains(cp_exp, bars, win_map)

    client_exp_heal = FakeMassiveClient({
        '/v3/reference/options/contracts': {
            'results': [
                {'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
                {'ticker': put_sym, 'contract_type': 'put', 'strike_price': 670.0, 'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'},
            ],
        },
        f'/v2/aggs/ticker/{q_put}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 220}]},
        f'/v3/quotes/{q_put}?timestamp.gte={open_gte}': {'results': [{'bid_price': 5.40, 'ask_price': 5.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
        f'/v3/quotes/{q_put}?timestamp.gte={close_gte}': {'results': [{'bid_price': 5.80, 'ask_price': 6.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
    })
    res_exp = OptionsHistoryProducer(
        client=client_exp_heal, checkpoint=cp_exp, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=30)
    assert res_exp.completed is True
    assert res_exp.reason == 'ok'
    by_sym_exp = {q.symbol: q for q in res_exp.contracts}
    assert by_sym_exp[put_sym].expiry == date(2025, 12, 12)
    assert cp_exp.is_session_completed(session_day) is True
    assert cp_exp.read_summary()['completed_sessions'] == 1
    assert session_day in _load_completed_chains(cp_exp, bars, win_map)


def test_corrupt_stored_spy_open_empty_session_day_and_non_decimal_bar_open_rejected(tmp_path):
    import sqlite3
    from gabfin.strategies.options_replay import Bar
    from scripts.run_options_coverage_v2 import _load_completed_chains

    cal = _xnys_calendar()
    session_day = date(2025, 11, 28)
    prev_day = date(2025, 11, 26)
    call_sym = 'O:SPY251212C00670000'
    q_call = quote(call_sym, safe='')
    prev_ts_ms = int(datetime(2025, 11, 26, 21, 0, tzinfo=timezone.utc).timestamp() * 1000)
    open_ns = int(datetime(2025, 11, 28, 9, 32, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_ns = int(datetime(2025, 11, 28, 12, 57, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    open_gte = int(datetime(2025, 11, 28, 9, 30, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    close_gte = int(datetime(2025, 11, 28, 12, 55, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
    valid_bar = Bar(session_day, Decimal('670'), Decimal('671'))

    # Subcase A: Stored options_sessions.spy_open corrupted ('NaN', 'invalid', '800') MUST NOT return cached_checkpoint
    for idx, bad_open in enumerate(('NaN', 'invalid', '800')):
        cp = OptionsHistoryCheckpoint(tmp_path / f'corrupt_open_{idx}.sqlite')
        cp.save_quote(HistoricalOptionQuote(
            symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
            side='call', strike=Decimal('670'), lagged_t1_volume=250,
            opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
            opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
            closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
        ))
        cp.mark_session(
            session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=1,
        )
        conn = sqlite3.connect(cp.path)
        conn.execute('UPDATE options_sessions SET spy_open = ? WHERE session_day = ?', (bad_open, session_day.isoformat()))
        conn.commit()
        conn.close()

        assert cp.is_session_completed(session_day) is False
        assert cp.read_summary()['completed_sessions'] == 0
        assert session_day not in _load_completed_chains(cp, [valid_bar], win_map)

        client_heal = FakeMassiveClient({
            '/v3/reference/options/contracts': {
                'results': [{'ticker': call_sym, 'contract_type': 'call', 'strike_price': 670.0,
                             'expiration_date': '2025-12-12', 'underlying_ticker': 'SPY'}],
            },
            f'/v2/aggs/ticker/{q_call}/range/1/day/{prev_day}/{prev_day}': {'results': [{'t': prev_ts_ms, 'v': 250}]},
            f'/v3/quotes/{q_call}?timestamp.gte={open_gte}': {'results': [{'bid_price': 6.40, 'ask_price': 6.60, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': open_ns}]},
            f'/v3/quotes/{q_call}?timestamp.gte={close_gte}': {'results': [{'bid_price': 6.80, 'ask_price': 7.00, 'bid_size': 10, 'ask_size': 10, 'sip_timestamp': close_ns}]},
        })
        res = OptionsHistoryProducer(
            client=client_heal, checkpoint=cp, calendar=cal,
        ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=20)
        assert res.reason == 'ok'
        assert res.completed is True
        assert res.requests_used > 0
        assert cp.is_session_completed(session_day) is True
        rec = cp.read_session_record(session_day)
        assert rec is not None and rec[2] == Decimal('670')

    # Subcase B: Corrupt empty session_day='' row in options_quotes MUST NOT pollute carry-forward contracts
    cp_empty_sd = OptionsHistoryCheckpoint(tmp_path / 'empty_sd.sqlite')
    cp_empty_sd.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=250,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_empty_sd.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('670'), completed=True, contract_count=1,
    )
    conn2 = sqlite3.connect(cp_empty_sd.path)
    conn2.execute(
        '''INSERT INTO options_quotes (
            session_day, symbol, expiry, side, strike, historical_oi_status
        ) VALUES ('', 'O:SPY251212P00670000', '2025-12-12', 'put', '670', 'unavailable_from_massive_historical_rest')''',
    )
    conn2.commit()
    conn2.close()
    assert cp_empty_sd.read_active_contracts_before(session_day) == ()
    res_cached = OptionsHistoryProducer(
        client=FakeMassiveClient({}), checkpoint=cp_empty_sd, calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=2)
    assert res_cached.completed is True
    assert res_cached.reason == 'cached_checkpoint'
    assert res_cached.requests_used == 0

    # Subcase C: Non-Decimal or missing Bar.open MUST be rejected by _load_completed_chains
    for bad_bar in (
        type('B', (), {'day': session_day, 'open': None})(),
        type('B', (), {'day': session_day, 'open': '800'})(),
        type('B', (), {'day': session_day, 'open': 800})(),
        type('B', (), {'day': session_day})(),
    ):
        assert session_day not in _load_completed_chains(cp_empty_sd, [bad_bar], win_map)  # type: ignore[list-item]
    assert session_day in _load_completed_chains(cp_empty_sd, [valid_bar], win_map)

    # Subcase D: Checkpoint spy_open != Bar.open ($671 vs $670, or $800 w/ carried $800+$670 vs $670) MUST reject replay!
    cp_mismatch_671 = OptionsHistoryCheckpoint(tmp_path / 'cp_mismatch_671.sqlite')
    cp_mismatch_671.save_quote(HistoricalOptionQuote(
        symbol=call_sym, session_day=session_day, expiry=date(2025, 12, 12),
        side='call', strike=Decimal('670'), lagged_t1_volume=250,
        opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
        opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
        closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
    ))
    cp_mismatch_671.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('671'), completed=True, contract_count=1,
    )
    assert session_day not in _load_completed_chains(cp_mismatch_671, [valid_bar], win_map)

    cp_mismatch_800 = OptionsHistoryCheckpoint(tmp_path / 'cp_mismatch_800.sqlite')
    for sym_m, strike_m in ((call_sym, Decimal('670')), ('O:SPY251212C00800000', Decimal('800'))):
        cp_mismatch_800.save_quote(HistoricalOptionQuote(
            symbol=sym_m, session_day=session_day, expiry=date(2025, 12, 12),
            side='call', strike=strike_m, lagged_t1_volume=250,
            opening_bid=Decimal('6.40'), opening_ask=Decimal('6.60'), opening_bid_size=10, opening_ask_size=10,
            opening_ts_ns=open_ns, closing_bid=Decimal('6.80'), closing_ask=Decimal('7.00'),
            closing_bid_size=10, closing_ask_size=10, closing_ts_ns=close_ns,
        ))
    cp_mismatch_800.mark_session(
        session_day=session_day, prev_session_day=prev_day, spy_open=Decimal('800'), completed=True, contract_count=2,
    )
    assert session_day not in _load_completed_chains(cp_mismatch_800, [valid_bar], win_map)
    res_mismatch_800 = OptionsHistoryProducer(
        client=FakeMassiveClient({'/v3/reference/options/contracts': {'results': []}}),
        checkpoint=cp_mismatch_800,
        calendar=cal,
    ).collect_session(session_day=session_day, spy_open=Decimal('670'), max_requests=10)
    assert res_mismatch_800.reason != 'cached_checkpoint'

"""RED tests for Task 7 isolated single-leg SPY paper options OMS."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.oms.alpaca import HttpResponse, PaperConfig
from gabfin.oms.options_order import (
    AlpacaOptionsPaperAdapter,
    OptionOrderRequest,
    OptionsLevel2Unverified,
    OptionsOMSEngine,
    OptionsOMSStore,
    OptionsOrderRejected,
    from_alpaca_occ,
    parse_occ_symbol,
    to_alpaca_occ,
    validate_opening_spread_and_price,
)
from gabfin.strategies.options_events import EventCalendar

NY = ZoneInfo('America/New_York')


def _paper_config() -> PaperConfig:
    return PaperConfig(
        environment='paper',
        base_url='https://paper-api.alpaca.markets',
        api_key=SecretStr('test-key'),
        api_secret=SecretStr('test-secret'),
    )


def _xnys_cal() -> CalendarSnapshot:
    days = [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)]
    windows = tuple(
        SessionWindow(
            schema_version='1.0',
            session='regular',
            start=datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(timezone.utc),
            end=datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY).astimezone(timezone.utc),
        )
        for d in days
    )
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='test',
        coverage_start=windows[0].start - timedelta(days=1),
        coverage_end=windows[-1].end + timedelta(days=1),
        windows=windows,
    )


def test_occ_conversion_and_option_order_validation():
    parsed = parse_occ_symbol('O:SPY261218C00675000')
    assert parsed.expiry == date(2026, 12, 18)
    assert parsed.side == 'call'
    assert parsed.strike == Decimal('675')
    assert to_alpaca_occ('O:SPY261218C00675000') == 'SPY261218C00675000'
    assert from_alpaca_occ('SPY261218C00675000') == 'O:SPY261218C00675000'

    with pytest.raises(ValueError):
        parse_occ_symbol('O:AAPL261218C00200000')

    # Sell-to-open forbidden under Level 2 long-only
    with pytest.raises(ValueError):
        OptionOrderRequest(
            client_order_id=uuid4(),
            occ_symbol='O:SPY261218C00675000',
            side='sell',
            position_effect='open',
            quantity=1,
            limit_price=Decimal('6.25'),
            order_type='limit',
            time_in_force='day',
        )

    # Market or GTC forbidden
    with pytest.raises(ValueError):
        OptionOrderRequest(
            client_order_id=uuid4(),
            occ_symbol='O:SPY261218C00675000',
            side='buy',
            position_effect='open',
            quantity=1,
            limit_price=Decimal('6.25'),
            order_type='market',
            time_in_force='day',
        )

    req = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    validate_opening_spread_and_price(req, bid=Decimal('6.10'), ask=Decimal('6.30'))  # mid 6.20, 25% spread = 6.25

    # Reject wrong limit price or wide spread (>10%)
    with pytest.raises(OptionsOrderRejected):
        validate_opening_spread_and_price(req, bid=Decimal('5.00'), ask=Decimal('7.00'))


def test_adapter_blocks_unverified_level2_and_engine_preserves_unknown_and_t1_expiry(tmp_path):
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    clock = lambda: now
    cal = _xnys_cal()
    quiet_events = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())

    def fail_transport(req):
        raise TimeoutError('network_timeout')

    unverified_adapter = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=False, transport=fail_transport,
    )
    store = OptionsOMSStore(tmp_path / 'options_oms.sqlite')
    engine = OptionsOMSEngine(store=store, clock=clock)

    req = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261210C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    with pytest.raises(OptionsLevel2Unverified):
        engine.reserve_and_dispatch(
            req, unverified_adapter,
            today=date(2026, 12, 8), calendar=cal, events=quiet_events,
            bid=Decimal('6.10'), ask=Decimal('6.30'),
        )

    # Event window block refuses opening order even with Level 2 verified
    blocked_events = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), (date(2026, 12, 9),))
    verified_timeout_adapter = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=fail_transport,
    )
    with pytest.raises(OptionsOrderRejected, match='blocked_by_event'):
        engine.reserve_and_dispatch(
            req, verified_timeout_adapter,
            today=date(2026, 12, 8), calendar=cal, events=blocked_events,
            bid=Decimal('6.10'), ask=Decimal('6.30'),
        )

    # Transport timeout -> UNKNOWN preserved without duplicate retry!
    rec = engine.reserve_and_dispatch(
        req, verified_timeout_adapter,
        today=date(2026, 12, 8), calendar=cal, events=quiet_events,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    assert rec.status == 'unknown'

    # Now mock filled entry + OPEXP/T-1 expiry check + NTA idempotent ingestion
    req2 = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261210C00675000',
        side='buy',
        position_effect='open',
        quantity=2,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    def ok_transport(http_req):
        if http_req.method == 'POST' and http_req.url.endswith('/v2/orders'):
            body = json.loads(http_req.body.decode())
            assert body['symbol'] == 'SPY261210C00675000'
            assert body['type'] == 'limit'
            assert body['time_in_force'] == 'day'
            return HttpResponse(200, json.dumps({
                'id': 'opt-brk-1',
                'client_order_id': body['client_order_id'],
                'symbol': body['symbol'],
                'side': 'buy',
                'qty': '2',
                'filled_qty': '2',
                'filled_avg_price': '6.25',
                'status': 'filled',
                'updated_at': now.isoformat(),
            }).encode())
        if '/v2/account/activities' in http_req.url:
            return HttpResponse(200, json.dumps([
                {
                    'id': 'nta-1',
                    'activity_type': 'OPEXP',
                    'symbol': 'SPY261210C00675000',
                    'qty': '-2',
                    'transaction_time': now.isoformat(),
                    'net_amount': '0',
                }
            ]).encode())
        raise AssertionError(f'Unexpected request {http_req.method} {http_req.url}')

    adapter2 = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=ok_transport,
    )
    # Must resolve existing UNKNOWN before opening a new order on same account -> verify block!
    with pytest.raises(OptionsOrderRejected, match='unknown_orders_pending_reconciliation'):
        engine.reserve_and_dispatch(
            req2, adapter2,
            today=date(2026, 12, 8), calendar=cal, events=quiet_events,
            bid=Decimal('6.10'), ask=Decimal('6.30'),
        )

    # Clear the test's first store into a fresh store for filled -> T-1 expiry + NTA test
    engine2 = OptionsOMSEngine(store=OptionsOMSStore(tmp_path / 'options_oms_2.sqlite'), clock=clock)
    filled = engine2.reserve_and_dispatch(
        req2, adapter2,
        today=date(2026, 12, 8), calendar=cal, events=quiet_events,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    assert filled.status == 'filled'
    # On 2026-12-09 (1 trading session before 2026-12-10 expiry), expiry protection triggers sell-to-close!
    due = engine2.check_expiry_protection(today=date(2026, 12, 9), calendar=cal)
    assert len(due) == 1
    assert due[0].side == 'sell' and due[0].position_effect == 'close'
    assert due[0].quantity == 2

    ingested = engine2.reconcile_activities(adapter2)
    assert len(ingested) == 1
    assert engine2.reconcile_activities(adapter2) == ()  # idempotent!


def test_timeout_cancel_and_position_drift_detection(tmp_path):
    t0 = [datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)]
    clock = lambda: t0[0]
    cal = _xnys_cal()
    quiet = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())
    deleted = []
    cid = uuid4()

    def transport(http_req):
        if http_req.method == 'POST' and http_req.url.endswith('/v2/orders'):
            return HttpResponse(200, json.dumps({
                'id': 'opt-brk-timeout',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'accepted',
                'updated_at': t0[0].isoformat(),
            }).encode())
        if http_req.method == 'DELETE':
            deleted.append(http_req.url)
            return HttpResponse(204, b'')
        if 'orders:by_client_order_id' in http_req.url:
            return HttpResponse(200, json.dumps({
                'id': 'opt-brk-timeout',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'canceled',
                'updated_at': t0[0].isoformat(),
            }).encode())
        if http_req.url.endswith('/v2/positions'):
            return HttpResponse(200, json.dumps([
                {'symbol': 'SPY261218C00675000', 'qty': '1'},
            ]).encode())
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=transport)
    engine = OptionsOMSEngine(store=OptionsOMSStore(tmp_path / 'opt_timeout.sqlite'), clock=clock)
    req = OptionOrderRequest(
        client_order_id=cid,
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    rec = engine.reserve_and_dispatch(
        req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    assert rec.status == 'acknowledged'
    # Before 60s timeout -> no cancel
    assert engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60).status == 'acknowledged'
    assert deleted == []
    # Advance clock 61s -> DELETE + lookup -> canceled
    t0[0] = t0[0] + timedelta(seconds=61)
    after = engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60)
    assert len(deleted) == 1
    assert after.status == 'canceled'
    # Position drift if broker reports unrecorded contract
    assert engine.check_position_drift(adapter) == ('options_position_mismatch:O:SPY261218C00675000',)


def test_close_quantity_guard_expired_open_and_broker_mismatch(tmp_path):
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    clock = lambda: now
    cal = _xnys_cal()
    quiet = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())

    def mismatch_transport(http_req):
        body = json.loads(http_req.body.decode())
        return HttpResponse(200, json.dumps({
            'id': 'opt-bad',
            'client_order_id': body['client_order_id'],
            'symbol': 'SPY261218P00675000',  # mismatched symbol!
            'side': 'buy',
            'qty': '1',
            'filled_qty': '1',
            'filled_avg_price': '6.25',
            'status': 'filled',
            'updated_at': now.isoformat(),
        }).encode())

    adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=mismatch_transport)
    store = OptionsOMSStore(tmp_path / 'opt_guard.sqlite')
    engine = OptionsOMSEngine(store=store, clock=clock)

    # 1. Expired contract open rejected
    expired_req = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261204C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    with pytest.raises(OptionsOrderRejected, match='contract_expired'):
        engine.reserve_and_dispatch(
            expired_req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
            bid=Decimal('6.10'), ask=Decimal('6.30'),
        )

    # 2. Close exceeding open position (0 open) rejected BEFORE broker call
    close_req = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261218C00675000',
        side='sell',
        position_effect='close',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    with pytest.raises(OptionsOrderRejected, match='close_quantity_exceeds_open_position'):
        engine.reserve_and_dispatch(close_req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet)

    # 3. Broker response mismatch transitions send_pending -> unknown
    open_req = OptionOrderRequest(
        client_order_id=uuid4(),
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    rec = engine.reserve_and_dispatch(
        open_req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    assert rec.status == 'unknown'


def test_late_dispatch_reply_and_timeout_cancel_never_overwrite_terminal_fill(tmp_path):
    t0 = [datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)]
    clock = lambda: t0[0]
    cal = _xnys_cal()
    quiet = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())
    store = OptionsOMSStore(tmp_path / 'opt_race.sqlite')
    engine = OptionsOMSEngine(store=store, clock=clock)
    cid = uuid4()

    def concurrent_lookup_transport(http_req):
        if 'orders:by_client_order_id' in http_req.url:
            return HttpResponse(200, json.dumps({
                'id': 'opt-race-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '1',
                'filled_avg_price': '6.25',
                'status': 'filled',
                'updated_at': t0[0].isoformat(),
            }).encode())
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    lookup_adapter = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=concurrent_lookup_transport,
    )

    def racing_submit_transport(http_req):
        if http_req.method == 'POST' and http_req.url.endswith('/v2/orders'):
            # While POST is in flight, concurrent reconciler marks the order filled!
            with store.connect_readonly() as conn:
                oid = conn.execute('SELECT order_id FROM oms_options_orders WHERE client_order_id=?', (str(cid),)).fetchone()[0]
            engine.lookup_and_update(oid, lookup_adapter)
            return HttpResponse(200, json.dumps({
                'id': 'opt-race-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'accepted',
                'updated_at': t0[0].isoformat(),
            }).encode())
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    race_adapter = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=racing_submit_transport,
    )
    req = OptionOrderRequest(
        client_order_id=cid,
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    final_rec = engine.reserve_and_dispatch(
        req, race_adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    assert final_rec.status == 'filled'
    assert final_rec.cum_fill_qty == 1

    # Also test cancel_if_timed_out when concurrent lookup fills the order during DELETE
    cid2 = uuid4()
    store2 = OptionsOMSStore(tmp_path / 'opt_cancel_race.sqlite')
    engine2 = OptionsOMSEngine(store=store2, clock=clock)

    def fill_during_delete_transport(http_req):
        if http_req.method == 'POST':
            return HttpResponse(200, json.dumps({
                'id': 'opt-cancel-race',
                'client_order_id': str(cid2),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'accepted',
                'updated_at': t0[0].isoformat(),
            }).encode())
        if http_req.method == 'DELETE':
            # Concurrent fill lands before cancel post-TX write!
            with store2.connect_readonly() as conn:
                oid2 = conn.execute('SELECT order_id FROM oms_options_orders WHERE client_order_id=?', (str(cid2),)).fetchone()[0]
            with store2.transaction() as db:
                db.execute("UPDATE oms_options_orders SET status='filled', cum_fill_qty=1, fill_price='6.20' WHERE order_id=?", (oid2,))
                db.execute("INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,'filled','concurrent_fill',?)", (oid2, t0[0].isoformat()))
            return HttpResponse(204, b'')
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    adapter_c = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=fill_during_delete_transport,
    )
    req2 = OptionOrderRequest(
        client_order_id=cid2,
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    rec2 = engine2.reserve_and_dispatch(
        req2, adapter_c, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    t0[0] = t0[0] + timedelta(seconds=90)
    res_cancel = engine2.cancel_if_timed_out(rec2.order_id, adapter_c, timeout_seconds=60)
    assert res_cancel.status == 'filled'
    with store2.connect_readonly() as conn:
        rows_hist = conn.execute('SELECT status, reason FROM oms_options_history WHERE order_id=? ORDER BY seq ASC', (rec2.order_id,)).fetchall()
    assert rows_hist[-1][0] == 'filled' and rows_hist[-1][1] == 'concurrent_fill'
    assert all(r[0] != 'canceled' for r in rows_hist)


def test_alpaca_nta_supports_official_date_field_and_pagination(tmp_path):
    now = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)
    clock = lambda: now
    seen_urls = []

    def paged_transport(http_req):
        seen_urls.append(http_req.url)
        if 'page_token=' not in http_req.url:
            page1 = [
                {
                    'id': f'nta-{i:03d}',
                    'activity_type': 'OPEXP',
                    'symbol': 'SPY261218C00675000',
                    'qty': '-1',
                    'date': '2026-12-18',
                    'net_amount': '0',
                }
                for i in range(100)
            ]
            return HttpResponse(200, json.dumps(page1).encode())
        assert 'page_token=nta-099' in http_req.url
        return HttpResponse(200, json.dumps([
            {
                'id': 'nta-100',
                'activity_type': 'OPEXC',
                'symbol': 'SPY261218C00675000',
                'qty': '-2',
                'date': '2026-12-18',
                'net_amount': '0',
            },
            {
                'id': 'nta-101',
                'activity_type': 'OPASN',
                'symbol': 'SPY261218P00675000',
                'qty': '1',
                'date': '2026-12-18',
                'net_amount': '0',
            },
        ]).encode())

    adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=paged_transport)
    engine = OptionsOMSEngine(store=OptionsOMSStore(tmp_path / 'opt_nta_paged.sqlite'), clock=clock)
    ingested = engine.reconcile_activities(adapter)
    assert len(ingested) == 102
    assert len(seen_urls) == 2

    # Repeating page_token cycle fails closed
    from gabfin.oms.alpaca import BrokerUnavailable
    def cycle_transport(http_req):
        return HttpResponse(200, json.dumps([
            {
                'id': 'same-id',
                'activity_type': 'OPEXP',
                'symbol': 'SPY261218C00675000',
                'qty': '-1',
                'date': '2026-12-18',
            }
            for _ in range(100)
        ]).encode())
    bad_adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=cycle_transport)
    with pytest.raises(BrokerUnavailable):
        bad_adapter.fetch_non_trade_activities()

    # Conflicting duplicate NTA activity ID across pages fails closed
    def conflict_transport(http_req):
        if 'page_token=' not in http_req.url:
            page1 = [
                {
                    'id': f'nta-{i:03d}',
                    'activity_type': 'OPEXP',
                    'symbol': 'SPY261218C00675000',
                    'qty': '-1',
                    'date': '2026-12-18',
                    'net_amount': '0',
                }
                for i in range(100)
            ]
            return HttpResponse(200, json.dumps(page1).encode())
        return HttpResponse(200, json.dumps([
            {
                'id': 'nta-050',  # same id, conflicting qty!
                'activity_type': 'OPEXP',
                'symbol': 'SPY261218C00675000',
                'qty': '-2',
                'date': '2026-12-18',
                'net_amount': '0',
            }
        ]).encode())

    conflict_adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=conflict_transport)
    with pytest.raises(BrokerUnavailable):
        conflict_adapter.fetch_non_trade_activities()


def test_overlapping_cancel_if_timed_out_sends_single_broker_delete(tmp_path):
    t0 = [datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)]
    clock = lambda: t0[0]
    cal = _xnys_cal()
    quiet = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())
    store = OptionsOMSStore(tmp_path / 'opt_overlap_cancel.sqlite')
    engine = OptionsOMSEngine(store=store, clock=clock)
    cid = uuid4()
    deletes: list[str] = []
    broker_status = ['accepted']

    def overlap_transport(http_req):
        if http_req.method == 'POST' and http_req.url.endswith('/v2/orders'):
            return HttpResponse(200, json.dumps({
                'id': 'opt-ov-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'accepted',
                'updated_at': t0[0].isoformat(),
            }).encode())
        if http_req.method == 'DELETE':
            deletes.append(http_req.url)
            if len(deletes) == 1:
                # Overlapping/re-entrant call before first DELETE completes must NOT dispatch a second DELETE!
                engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60)
            broker_status[0] = 'canceled'
            return HttpResponse(204, b'')
        if 'orders:by_client_order_id' in http_req.url:
            return HttpResponse(200, json.dumps({
                'id': 'opt-ov-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': broker_status[0],
                'updated_at': t0[0].isoformat(),
            }).encode())
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=overlap_transport)
    req = OptionOrderRequest(
        client_order_id=cid,
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    rec = engine.reserve_and_dispatch(
        req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    t0[0] = t0[0] + timedelta(seconds=61)
    final_rec = engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60)
    assert len(deletes) == 1
    assert final_rec.status == 'canceled'


def test_lookup_during_cancel_pending_never_downgrades_and_ignored_nta_conflicts_fail(tmp_path):
    t0 = [datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)]
    clock = lambda: t0[0]
    cal = _xnys_cal()
    quiet = EventCalendar(date(2026, 12, 1), date(2026, 12, 31), ())
    store = OptionsOMSStore(tmp_path / 'opt_cancel_lookup.sqlite')
    engine = OptionsOMSEngine(store=store, clock=clock)
    cid = uuid4()
    deletes: list[str] = []
    remote_state = ['accepted']

    def cancel_race_transport(http_req):
        if http_req.method == 'POST' and http_req.url.endswith('/v2/orders'):
            return HttpResponse(200, json.dumps({
                'id': 'opt-cl-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': 'accepted',
                'updated_at': t0[0].isoformat(),
            }).encode())
        if http_req.method == 'DELETE':
            deletes.append(http_req.url)
            # While DELETE is in flight, a reconciler poll observes broker still 'accepted',
            # then another timeout cancel check fires — cancel_pending MUST stay sticky!
            polled = engine.lookup_and_update(rec.order_id, adapter)
            assert polled.status == 'cancel_pending'
            engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60)
            remote_state[0] = 'canceled'
            return HttpResponse(204, b'')
        if 'orders:by_client_order_id' in http_req.url:
            return HttpResponse(200, json.dumps({
                'id': 'opt-cl-1',
                'client_order_id': str(cid),
                'symbol': 'SPY261218C00675000',
                'side': 'buy',
                'qty': '1',
                'filled_qty': '0',
                'status': remote_state[0],
                'updated_at': t0[0].isoformat(),
            }).encode())
        raise AssertionError(f'Unexpected {http_req.method} {http_req.url}')

    adapter = AlpacaOptionsPaperAdapter(_paper_config(), clock=clock, level2_verified=True, transport=cancel_race_transport)
    req = OptionOrderRequest(
        client_order_id=cid,
        occ_symbol='O:SPY261218C00675000',
        side='buy',
        position_effect='open',
        quantity=1,
        limit_price=Decimal('6.25'),
        order_type='limit',
        time_in_force='day',
    )
    rec = engine.reserve_and_dispatch(
        req, adapter, today=date(2026, 12, 8), calendar=cal, events=quiet,
        bid=Decimal('6.10'), ask=Decimal('6.30'),
    )
    t0[0] = t0[0] + timedelta(seconds=61)
    done = engine.cancel_if_timed_out(rec.order_id, adapter, timeout_seconds=60)
    assert len(deletes) == 1
    assert done.status == 'canceled'

    # Conflicting ignored non-option activities across pages MUST fail closed
    from gabfin.oms.alpaca import BrokerUnavailable
    def conflicting_ignored_transport(http_req):
        if 'page_token=' not in http_req.url:
            rows = [{'id': 'ign-conflict', 'activity_type': 'DIV', 'qty': '1', 'date': '2026-12-18'}]
            rows.extend({
                'id': f'ign-fill-{i}',
                'activity_type': 'FILL',
                'symbol': 'SPY',
                'qty': '1',
                'date': '2026-12-18',
            } for i in range(99))
            return HttpResponse(200, json.dumps(rows).encode())
        return HttpResponse(200, json.dumps([
            {'id': 'ign-conflict', 'activity_type': 'FILL', 'qty': '5', 'date': '2026-12-18'}
        ]).encode())

    ign_adapter = AlpacaOptionsPaperAdapter(
        _paper_config(), clock=clock, level2_verified=True, transport=conflicting_ignored_transport,
    )
    with pytest.raises(BrokerUnavailable):
        ign_adapter.fetch_non_trade_activities()

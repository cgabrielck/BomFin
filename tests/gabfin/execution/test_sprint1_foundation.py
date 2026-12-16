"""Sprint 1 TDD: Alpaca live MTM capture, two-tier reconciliation, and 24/7 risk basis rollover."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import json
from uuid import uuid4

import pytest

from gabfin.contracts.support import Position
from gabfin.oms.account import AccountReconciler
from gabfin.oms.alpaca import BrokerUnavailable, HttpResponse
from gabfin.oms.paper import PaperBroker
from gabfin.risk.basis import RiskBasisStore
from test_account import adapter
from test_oms import INSTRUMENT, NOW
from test_recovery import event, reserved


def test_alpaca_capture_accepts_live_mtm_tick_when_holding_positions_but_rejects_cash_change():
    pos = [dict(symbol='AAPL', side='long', qty='10', market_value='1500')]
    acct = dict(
        id='account-1', status='ACTIVE', currency='USD', equity='10000.00',
        cash='8500.00', buying_power='20000.00', trading_blocked=False,
        account_blocked=False, shorting_enabled=True,
    )
    a = adapter(account=acct, positions=pos)
    original = a.transport
    count = [0]

    def mtm_transport(request):
        resp = original(request)
        if request.url.endswith('/v2/account'):
            count[0] += 1
            if count[0] == 2:
                data = json.loads(resp.body)
                data['equity'] = '10002.35'
                data['buying_power'] = '20004.70'
                return HttpResponse(200, json.dumps(data).encode())
        return resp

    a.transport = mtm_transport
    snap = a.capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)
    assert snap.account.equity.amount == D('10002.35')
    assert snap.account.buying_power.amount == D('20004.70')
    assert snap.cash == D('8500.00')

    # Cash changing mid-capture must still fail closed even with open positions
    count[0] = 0

    def cash_shift_transport(request):
        resp = original(request)
        if request.url.endswith('/v2/account'):
            count[0] += 1
            if count[0] == 2:
                data = json.loads(resp.body)
                data['cash'] = '8400.00'
                return HttpResponse(200, json.dumps(data).encode())
        return resp

    a.transport = cash_shift_transport
    with pytest.raises(BrokerUnavailable):
        a.capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)


def test_alpaca_broker_supports_configurable_default_capture_seconds():
    a = adapter()
    a.default_capture_seconds = 15
    ticks = iter([NOW, NOW + timedelta(seconds=9)])
    a.clock = lambda: next(ticks)
    snap = a.capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)
    assert snap.account_id == 'account-1'


def test_reconciler_two_tier_allows_external_holdings_but_blocks_managed_mismatch(tmp_path):
    _, _, _, _, e, clock, order = reserved(tmp_path)
    e.dispatch(order.id, PaperBroker(tmp_path / 'paper.sqlite', clock=lambda: clock[0]))
    e.record_event(event(order, 'filled', '20', '100'))
    external_id = uuid4()

    def make_snap(positions, gross):
        fresh = adapter().capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)
        return replace(fresh, positions=positions, gross_exposure=gross)

    # Strict default still blocks
    strict_res = AccountReconciler(e, expected_broker_account_id='account-1').record(
        make_snap((Position(instrument_id=INSTRUMENT, quantity='20'), Position(instrument_id=external_id, quantity='8')), D('3000'))
    )
    assert not strict_res.entry_allowed and 'position_mismatch' in strict_res.mismatches

    # Two-tier mode allows external non-managed holdings while surfacing them
    two_tier = AccountReconciler(
        e, expected_broker_account_id='account-1', allow_external_positions=True,
    )
    res_ok = two_tier.record(
        make_snap((Position(instrument_id=INSTRUMENT, quantity='20'), Position(instrument_id=external_id, quantity='8')), D('3000'))
    )
    assert res_ok.matched and res_ok.entry_allowed
    assert two_tier.last_external_positions == ((external_id, D('8')),)

    # Mismatch on managed INSTRUMENT MUST still fail closed even in two-tier mode!
    res_bad = two_tier.record(
        make_snap((Position(instrument_id=INSTRUMENT, quantity='15'), Position(instrument_id=external_id, quantity='8')), D('2500'))
    )
    assert not res_bad.entry_allowed and 'position_mismatch' in res_bad.mismatches


def test_risk_basis_rollover_day_start_sets_new_day_preserves_hwm_and_never_unhalts(tmp_path):
    store = RiskBasisStore(
        tmp_path / 'basis.sqlite', owner_id='owner', daily_loss=D('.03'), drawdown=D('.10'),
    )
    day1 = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    store.establish(
        'swing-paper', day=day1.date(), day_start=D('100000'), high_water=D('102000'),
        at=day1, owner_id='owner',
    )

    # Next trading day rollover establishes day_start and preserves higher HWM
    day2 = datetime(2026, 12, 9, 14, 20, tzinfo=timezone.utc)
    rolled = store.rollover_day_start(
        'swing-paper', equity=D('101000'), at=day2, owner_id='owner',
    )
    assert rolled.day == day2.date()
    assert rolled.day_start == D('101000')
    assert rolled.high_water == D('102000')
    assert rolled.entry_allowed is True

    # Same-day rollover MUST NOT reset mid-day day_start
    day2_later = day2 + timedelta(hours=2)
    mid = store.rollover_day_start(
        'swing-paper', equity=D('99500'), at=day2_later, owner_id='owner',
    )
    assert mid.day_start == D('101000')
    assert mid.equity == D('99500')

    # Trigger daily loss halt (-3.5%), then rollover to day 3: halt MUST stay latched!
    day2_drop = day2_later + timedelta(hours=1)
    halted = store.observe('swing-paper', equity=D('97400'), at=day2_drop)
    assert halted.halted is True

    day3 = datetime(2026, 12, 10, 14, 20, tzinfo=timezone.utc)
    day3_state = store.rollover_day_start(
        'swing-paper', equity=D('99000'), at=day3, owner_id='owner',
    )
    assert day3_state.day_start == D('99000')
    assert day3_state.high_water == D('102000')
    assert day3_state.halted is True
    assert day3_state.entry_allowed is False

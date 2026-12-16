"""Durable observations have their own generation and never publish execution state."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from gabfin.ops.account_publisher import AccountPublisher, AccountObservationStore

NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)


def setup(tmp_path, reader=None):
    clock = [NOW]
    store = AccountObservationStore(tmp_path/'desk.sqlite3', owner_id='owner', clock=lambda: clock[0])
    publisher = AccountPublisher(store, reader=reader or Reader(), expected_account_id='paper-1')
    return clock, store, publisher


class Reader:
    def capture_account(self, *, expected_account_id):
        return dict(account_id='paper-1', capture_id='capture-1', source='alpaca_paper_readonly',
                    as_of=NOW.isoformat(), received_at=NOW.isoformat(),
                    account=dict(equity='1000', buying_power='500', currency='USD', status='ACTIVE',
                                 trading_blocked=False, account_blocked=False),
                    positions=[dict(symbol='EXTERNAL', quantity='10', market_value='250.5', mapping='unmapped')],
                    orders=[], complete=True, atomic=False, reasons=[], max_weight='0.2505')


def test_capture_only_reader_publishes_durable_view_without_execution_flags(tmp_path):
    clock, store, publisher = setup(tmp_path)
    assert publisher.publish() is True
    view = store.snapshot('owner')
    assert view['quality'] == 'fresh'
    assert view['observation']['positions'][0]['symbol'] == 'EXTERNAL'
    assert not {'entry_ready', 'paused', 'protection_authorized'} & view.keys()
    restarted = AccountObservationStore(store.path, owner_id='owner', clock=lambda: clock[0])
    assert restarted.snapshot('owner') == view
    with pytest.raises(PermissionError):
        store.snapshot('other')


def test_failures_replace_fresh_status_without_leaking_error(tmp_path):
    class Failing(Reader):
        failed = False
        def capture_account(self, **kwargs):
            if self.failed:
                raise RuntimeError('private-credential')
            return super().capture_account(**kwargs)
    reader = Failing()
    _, store, publisher = setup(tmp_path, reader)
    assert publisher.publish()
    reader.failed = True
    assert publisher.publish() is False
    view = store.snapshot('owner')
    assert view['quality'] == 'unavailable'
    assert view['reason'] == 'account_read_failed'
    assert 'private-credential' not in str(view)
    assert view['observation']['capture_id'] == 'capture-1'


def test_account_mismatch_and_time_rollback_do_not_restore_freshness(tmp_path):
    clock, store, publisher = setup(tmp_path)
    assert publisher.publish()
    clock[0] -= timedelta(seconds=1)
    assert publisher.publish() is False
    assert store.snapshot('owner')['quality'] != 'fresh'
    clock[0] = NOW
    publisher.expected_account_id = 'other'
    assert publisher.publish() is False
    assert store.snapshot('owner')['reason'] == 'account_mismatch'


def test_freshness_uses_received_time_while_preserving_capture_start(tmp_path):
    class Slow(Reader):
        def capture_account(self, **kwargs):
            result = super().capture_account(**kwargs)
            result['as_of'] = (NOW-timedelta(seconds=4)).isoformat()
            return result
    clock, store, publisher = setup(tmp_path, Slow())
    assert publisher.publish()
    clock[0] += timedelta(seconds=2)
    assert store.snapshot('owner')['quality'] == 'fresh'
    assert store.snapshot('owner')['observation']['as_of'] != store.snapshot('owner')['observation']['received_at']


def test_stale_account_does_not_depend_on_executor(tmp_path):
    clock, store, publisher = setup(tmp_path)
    publisher.publish()
    clock[0] += timedelta(seconds=6)
    assert store.snapshot('owner')['quality'] == 'stale'


def test_replacement_generation_fences_old_publisher(tmp_path):
    _, store, first = setup(tmp_path)
    assert first.publish()
    second = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert second.publish()
    assert first.publish() is False
    assert store.snapshot('owner')['quality'] == 'fresh'
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='desktop_view'").fetchone() is None


def test_observation_history_cannot_be_overwritten_or_deleted(tmp_path):
    _, store, publisher = setup(tmp_path)
    assert publisher.publish()
    with sqlite3.connect(store.path) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE account_observations SET payload='{}'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('DELETE FROM account_observations')


def test_account_loop_stops_cooperatively_without_order_authority(tmp_path):
    from threading import Event
    from gabfin.ops.account_publisher import run_account_publisher
    stop = Event()
    class Once(Reader):
        def capture_account(self, **kwargs):
            stop.set()
            return super().capture_account(**kwargs)
    _, store, publisher = setup(tmp_path, Once())
    run_account_publisher(publisher, stop=stop, interval=.01)
    assert store.snapshot('owner')['quality'] == 'unavailable'
    assert store.snapshot('owner')['reason'] == 'account_reader_stopped'
    assert store.snapshot('owner')['observation']['capture_id'] == 'capture-1'


def test_account_process_builds_reader_in_child_and_uses_runtime_owner(tmp_path):
    from threading import Event
    from uuid import uuid4
    from gabfin.ops.account_publisher import account_process
    owner = str(uuid4())
    (tmp_path/'owner-id').write_text(owner, encoding='ascii')
    stop = Event()
    class Once(Reader):
        def capture_account(self, **kwargs):
            stop.set()
            return super().capture_account(**kwargs)
    calls = []
    def factory():
        calls.append('child')
        return Once()
    account_process(tmp_path, 'paper-1', stop, reader_factory=factory, clock=lambda:NOW)
    assert calls == ['child']
    store = AccountObservationStore(tmp_path/'desktop.sqlite', owner_id=owner, clock=lambda:NOW)
    assert store.snapshot(owner)['observation']['account_id'] == 'paper-1'
    assert store.snapshot(owner)['reason'] == 'account_reader_stopped'


def test_reader_cannot_smuggle_execution_readiness(tmp_path):
    class Invalid(Reader):
        def capture_account(self, **kwargs):
            return super().capture_account(**kwargs) | {'entry_ready': True}
    _, store, publisher = setup(tmp_path, Invalid())
    assert publisher.publish() is False
    assert store.snapshot('owner')['quality'] == 'unavailable'


# --- account identity pinning -------------------------------------------------

def test_new_generation_for_another_account_fails_closed_and_keeps_old_state(tmp_path):
    clock = [NOW]
    store = AccountObservationStore(tmp_path/'desk.sqlite3', owner_id='owner', clock=lambda: clock[0])
    first = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert first.publish() is True
    before = store.snapshot('owner')
    assert before['quality'] == 'fresh'
    assert before['observation']['account_id'] == 'paper-1'

    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(store, reader=Reader(), expected_account_id='paper-2')

    after = store.snapshot('owner')
    assert after == before
    # The previous generation is still authoritative; the rejected publisher never wrote.
    assert first.publish() is True


def test_pinned_account_is_persisted_across_store_restart(tmp_path):
    clock = [NOW]
    path = tmp_path/'desk.sqlite3'
    store = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    AccountPublisher(store, reader=Reader(), expected_account_id='paper-1').publish()
    restarted = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(restarted, reader=Reader(), expected_account_id='paper-2')


def test_same_account_generation_replacement_is_allowed(tmp_path):
    _, store, first = setup(tmp_path)
    assert first.publish()
    second = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert second.generation != first.generation
    assert second.publish() is True
    assert first.publish() is False


def test_unpinned_state_allows_the_first_account_pin(tmp_path):
    """A state row without a pin (never published, or migrated) may pin once."""
    path = tmp_path/'desk.sqlite3'
    clock = [NOW]
    store = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    # A bare claim without a pin leaves the account unpinned.
    store.claim()
    publisher = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert publisher.publish() is True
    assert store.snapshot('owner')['observation']['account_id'] == 'paper-1'
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(store, reader=Reader(), expected_account_id='paper-2')


def test_migrated_legacy_payload_pins_the_legacy_account(tmp_path):
    """A legacy row's stored payload names its account, so the pin is derived."""
    path = tmp_path/'desk.sqlite3'
    clock = [NOW]
    store = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    store.claim()
    publisher = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert publisher.publish() is True
    # Simulate a legacy row: the pin column does not exist yet.
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE account_reader_state DROP COLUMN account_id')
    migrated = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(migrated, reader=Reader(), expected_account_id='paper-2')
    assert AccountPublisher(migrated, reader=Reader(), expected_account_id='paper-1')


def test_migrated_legacy_row_without_payload_allows_the_first_pin(tmp_path):
    """A legacy row with no stored payload names no account; the first pin wins."""
    path = tmp_path/'desk.sqlite3'
    clock = [NOW]
    store = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    store.claim()
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE account_reader_state DROP COLUMN account_id')
    migrated = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    publisher = AccountPublisher(migrated, reader=Reader(), expected_account_id='paper-1')
    assert publisher.publish() is True
    assert migrated.snapshot('owner')['observation']['account_id'] == 'paper-1'
    # Once pinned, a different account is refused.
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(migrated, reader=Reader(), expected_account_id='paper-2')


def test_publishing_persists_the_pin_for_a_bare_claim(tmp_path):
    """A claim without an explicit pin still records the observed account."""
    path = tmp_path/'desk.sqlite3'
    clock = [NOW]
    store = AccountObservationStore(path, owner_id='owner', clock=lambda: clock[0])
    store.claim()
    publisher = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    assert publisher.publish() is True
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        AccountPublisher(store, reader=Reader(), expected_account_id='paper-2')


# --- nested observation validation --------------------------------------------

def base_observation(**overrides):
    observation = dict(account_id='paper-1', capture_id='capture-1', source='alpaca_paper_readonly',
        as_of=NOW.isoformat(), received_at=NOW.isoformat(),
        account=dict(equity='1000', buying_power='500', currency='USD', status='ACTIVE',
                     trading_blocked=False, account_blocked=False),
        positions=[dict(symbol='EXTERNAL', quantity='10', market_value='250.5', mapping='unmapped')],
        orders=[], complete=True, atomic=False, reasons=[], max_weight='0.2505')
    observation.update(overrides)
    return observation


def publish_observation(tmp_path, observation):
    class Fixed:
        def capture_account(self, **kwargs):
            return dict(observation)
    clock = [NOW]
    tmp_path = Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = AccountObservationStore(tmp_path/'desk.sqlite3', owner_id='owner', clock=lambda: clock[0])
    publisher = AccountPublisher(store, reader=Fixed(), expected_account_id='paper-1')
    return publisher.publish(), store


@pytest.mark.parametrize('mutate', [
    pytest.param(lambda o: o.pop('complete'), id='complete_missing'),
    pytest.param(lambda o: o.update(complete='yes'), id='complete_not_bool'),
    pytest.param(lambda o: o.update(complete=1), id='complete_not_bool_exact'),
    pytest.param(lambda o: o.pop('max_weight'), id='max_weight_missing'),
    pytest.param(lambda o: o.update(max_weight='abc'), id='max_weight_not_decimal'),
    pytest.param(lambda o: o.update(max_weight='NaN'), id='max_weight_not_finite'),
    pytest.param(lambda o: o.update(max_weight='Infinity'), id='max_weight_infinite'),
    pytest.param(lambda o: o.update(max_weight=0.25), id='max_weight_not_string'),
    pytest.param(lambda o: o.pop('account'), id='account_missing'),
    pytest.param(lambda o: o.update(account='not-a-mapping'), id='account_not_mapping'),
    pytest.param(lambda o: o['account'].pop('equity'), id='equity_missing'),
    pytest.param(lambda o: o['account'].update(equity='abc'), id='equity_not_decimal'),
    pytest.param(lambda o: o['account'].update(equity='NaN'), id='equity_not_finite'),
    pytest.param(lambda o: o['account'].update(buying_power='x'), id='buying_power_not_decimal'),
    pytest.param(lambda o: o['account'].update(currency='EUR'), id='currency_not_usd'),
    pytest.param(lambda o: o['account'].update(status='UNKNOWN'), id='status_unknown'),
    pytest.param(lambda o: o['account'].update(trading_blocked='no'), id='trading_blocked_not_bool'),
    pytest.param(lambda o: o['account'].update(account_blocked=0), id='account_blocked_not_bool'),
    pytest.param(lambda o: o.update(positions='not-a-list'), id='positions_not_list'),
    pytest.param(lambda o: o.update(positions=[{'symbol':'X'}]), id='position_missing_fields'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='X', quantity='1', market_value='1', mapping='unmapped', extra='x')]), id='position_extra_field'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='', quantity='1', market_value='1', mapping='unmapped')]), id='position_symbol_empty'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='X', quantity='abc', market_value='1', mapping='unmapped')]), id='position_quantity_not_decimal'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='X', quantity='0', market_value='1', mapping='unmapped')]), id='position_quantity_zero'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='X', quantity='1', market_value='abc', mapping='unmapped')]), id='position_market_value_not_decimal'),
    pytest.param(lambda o: o.update(positions=[dict(symbol='X', quantity='1', market_value='1', mapping='mapped')]), id='position_mapping_not_unmapped'),
    pytest.param(lambda o: o.update(orders='not-a-list'), id='orders_not_list'),
    pytest.param(lambda o: o.update(orders=[{'broker_id':'o1'}]), id='order_missing_fields'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price=None, status='new', mapping='unmapped', extra='x')]), id='order_extra_field'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='hold',
        remaining_quantity='1', limit_price=None, status='new', mapping='unmapped')]), id='order_side_unknown'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='abc', limit_price=None, status='new', mapping='unmapped')]), id='order_remaining_not_decimal'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='-1', limit_price=None, status='new', mapping='unmapped')]), id='order_remaining_negative'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price='-2', status='new', mapping='unmapped')]), id='order_limit_price_negative'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price='abc', status='new', mapping='unmapped')]), id='order_limit_price_not_decimal'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='', symbol='X', side='buy',
        remaining_quantity='1', limit_price=None, status='new', mapping='unmapped')]), id='order_broker_id_empty'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='', side='buy',
        remaining_quantity='1', limit_price=None, status='new', mapping='unmapped')]), id='order_symbol_empty'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price=None, status='', mapping='unmapped')]), id='order_status_empty'),
    pytest.param(lambda o: o.update(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price=None, status='new', mapping='mapped')]), id='order_mapping_not_unmapped'),
    pytest.param(lambda o: o.update(reasons='not-a-list'), id='reasons_not_list'),
    pytest.param(lambda o: o.update(atomic='no'), id='atomic_not_bool'),
    pytest.param(lambda o: o.update(capture_id=''), id='capture_id_empty'),
])
def test_invalid_nested_observation_is_rejected_without_persisting(tmp_path, mutate):
    observation = base_observation()
    mutate(observation)
    published, store = publish_observation(tmp_path, observation)
    assert published is False
    view = store.snapshot('owner')
    assert view['quality'] == 'unavailable'
    assert view['reason'] == 'account_read_failed'
    assert view['observation'] is None


@pytest.mark.parametrize('observation', [
    pytest.param(base_observation(positions=[]), id='no_positions'),
    pytest.param(base_observation(positions=[dict(symbol='A', quantity='1', market_value='1', mapping='unmapped'),
                                             dict(symbol='B', quantity='-2', market_value='3', mapping='unmapped')]),
                 id='long_and_short'),
    pytest.param(base_observation(orders=[dict(broker_id='o1', symbol='X', side='buy',
        remaining_quantity='1', limit_price='2.5', status='new', mapping='unmapped')]), id='one_order'),
    pytest.param(base_observation(max_weight='0'), id='max_weight_zero'),
    pytest.param(base_observation(max_weight=None), id='max_weight_none'),
    pytest.param(base_observation(max_weight=None, account=dict(equity='0', buying_power='0',
        currency='USD', status='ACTIVE', trading_blocked=False, account_blocked=False)), id='zero_equity'),
    pytest.param(base_observation(account=dict(equity='0.5', buying_power='0', currency='USD',
        status='CLOSED', trading_blocked=True, account_blocked=True)), id='closed_blocked'),
    pytest.param(base_observation(complete=False, reasons=['open_orders_truncated']), id='incomplete'),
    pytest.param(base_observation(account=dict(equity='1000', buying_power='500', currency='USD',
        status='ACTIVE', trading_blocked=False, account_blocked=False, cash='10.5', last_equity='900')), id='optional_account_fields'),
])
def test_valid_observations_are_accepted(tmp_path, observation):
    published, store = publish_observation(tmp_path, observation)
    assert published is True
    assert store.snapshot('owner')['quality'] == 'fresh'


def test_rejection_reason_does_not_leak_observation_payload(tmp_path):
    observation = base_observation()
    observation['account']['equity'] = 'NaN'
    published, store = publish_observation(tmp_path, observation)
    assert published is False
    view = store.snapshot('owner')
    assert 'NaN' not in str(view)
    assert 'private' not in str(view)
    assert view['reason'] == 'account_read_failed'


def test_duplicate_positions_and_orders_are_rejected(tmp_path):
    duplicated_position = base_observation(positions=[
        dict(symbol='A', quantity='1', market_value='1', mapping='unmapped'),
        dict(symbol='A', quantity='2', market_value='2', mapping='unmapped')])
    published, _ = publish_observation(tmp_path/'positions', duplicated_position)
    assert published is False
    duplicated_order = base_observation(orders=[
        dict(broker_id='o1', symbol='X', side='buy', remaining_quantity='1', limit_price=None, status='new', mapping='unmapped'),
        dict(broker_id='o1', symbol='Y', side='sell', remaining_quantity='1', limit_price=None, status='new', mapping='unmapped')])
    published, _ = publish_observation(tmp_path/'orders', duplicated_order)
    assert published is False


def test_real_reader_output_is_accepted_by_the_publisher(tmp_path):
    """The production AlpacaAccountReader shape must pass the publisher checks."""
    from gabfin.oms.account_reader import AlpacaAccountReader
    from gabfin.oms.alpaca import HttpResponse, load_paper_config
    import json
    account = dict(id='paper-1', status='ACTIVE', currency='USD', equity='100',
                   cash='50', buying_power='200', trading_blocked=False, account_blocked=False)
    positions = [dict(symbol='EXTERNAL', side='short', qty='2', market_value='-150',
                      avg_entry_price='80', current_price='75', unrealized_pl='10')]
    orders = [dict(id='external-order', symbol='UNKNOWN', side='buy', qty='3',
                   filled_qty='1', status='new', limit_price='5')]
    def transport(request):
        if request.url.endswith('/account'):
            data = account
        elif request.url.endswith('/positions'):
            data = positions
        else:
            data = orders
        return HttpResponse(200, json.dumps(data).encode())
    config = load_paper_config(dict(APP_ENV='paper', APCA_PAPER='true',
                                    APCA_API_KEY_ID='fixture', APCA_API_SECRET_KEY='fixture'))
    reader = AlpacaAccountReader(config, clock=lambda: NOW, transport=transport)
    clock = [NOW]
    store = AccountObservationStore(tmp_path/'desk.sqlite3', owner_id='owner', clock=lambda: clock[0])
    publisher = AccountPublisher(store, reader=reader, expected_account_id='paper-1')
    assert publisher.publish() is True
    view = store.snapshot('owner')
    assert view['quality'] == 'fresh'
    assert view['observation']['positions'][0]['symbol'] == 'EXTERNAL'
    assert view['observation']['positions'][0]['avg_entry_price'] == '80'
    assert view['observation']['positions'][0]['current_price'] == '75'
    assert view['observation']['positions'][0]['unrealized_pl'] == '10'
    assert view['observation']['orders'][0]['broker_id'] == 'external-order'
    assert view['observation']['max_weight'] == '1.5'

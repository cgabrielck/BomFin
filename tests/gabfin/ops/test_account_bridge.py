"""Broker observations and execution readiness remain separate in the API view."""
from datetime import datetime, timezone

from gabfin.oms.bridge import DeskBridge
from gabfin.ops.account_publisher import AccountObservationStore, AccountPublisher


def test_broker_observation_never_promotes_executor_readiness(tmp_path):
    now = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)
    class Reader:
        def capture_account(self, **kwargs):
            return dict(account_id='paper-1', capture_id='capture', source='alpaca_paper_readonly',
                        as_of=now.isoformat(), received_at=now.isoformat(), atomic=False, complete=True,
                        reasons=[], max_weight=None,
                        account={'equity':'100', 'buying_power':'100', 'currency':'USD', 'status':'ACTIVE',
                                 'trading_blocked':False, 'account_blocked':False},
                        positions=[], orders=[])
    path = tmp_path/'desk.sqlite'
    store = AccountObservationStore(path, owner_id='owner', clock=lambda:now)
    publisher = AccountPublisher(store, reader=Reader(), expected_account_id='paper-1')
    publisher.publish()
    bridge = DeskBridge(path, owner_id='owner', clock=lambda:now)
    view = bridge.snapshot('owner')
    assert view['broker_observation']['quality'] == 'fresh'
    assert view['broker_observation']['observation']['account']['equity'] == '100'
    assert view['quality'] == 'unavailable'
    assert view['entry_ready'] is False and view['protection_authorized'] is False
    assert view['account'] is None

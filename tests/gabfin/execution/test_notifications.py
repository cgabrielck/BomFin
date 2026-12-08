from datetime import timedelta
from test_oms import NOW
from gabfin.ops.notifications import Alert,Notifier


def test_alert_requires_source_time_and_delivery_deduplicates(tmp_path):
    delivered=[]
    n=Notifier(tmp_path/'alerts.sqlite',send=lambda text:delivered.append(text),clock=lambda:NOW)
    a=Alert('stop-1','protection_quote_unavailable','market-tape',NOW-timedelta(seconds=7))
    assert n.deliver(a) is True
    assert n.deliver(a) is False
    assert len(delivered)==1 and 'market-tape' in delivered[0] and 'age=7s' in delivered[0]


def test_executor_enqueue_does_not_call_network_and_worker_drains_once(tmp_path):
    delivered=[]
    n=Notifier(tmp_path/'alerts.sqlite',send=delivered.append,clock=lambda:NOW)
    a=Alert('queued-1','protection_quote_unavailable','protection_quote_source',NOW)
    n.enqueue(a);n.enqueue(a)
    assert delivered==[]
    n.drain();n.drain()
    assert len(delivered)==1


def test_uncertain_delivery_is_never_blindly_replayed(tmp_path):
    def fail(_):raise RuntimeError('bot-secret')
    n=Notifier(tmp_path/'alerts.sqlite',send=fail,clock=lambda:NOW)
    a=Alert('stop-1','protection_quote_unavailable','market-tape',NOW)
    assert n.deliver(a) is False
    n.send=lambda _:(_ for _ in ()).throw(AssertionError('replayed'))
    assert n.deliver(a) is False

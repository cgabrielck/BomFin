"""Entry reconciliation gates must not disable protection of known local lots."""
from dataclasses import replace

from test_runtime import runtime


def test_transient_capture_failure_does_not_disable_known_position_protection(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    saved=dict(quotes);quotes.clear();rt.tick();assert rt.ready
    def down(**kwargs):raise TimeoutError()
    broker.capture_account=down
    rt.tick();assert not rt.ready
    quotes.update(saved)
    rt.tick()
    assert len(s.list_orders('paper-test'))==2


def test_explicit_wrong_account_revokes_protection_authority(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    saved=dict(quotes);quotes.clear();rt.tick();assert rt.ready
    original=broker.capture_account
    broker.capture_account=lambda **kwargs:replace(original(**kwargs),account_id='other')
    rt.tick();quotes.update(saved);rt.tick()
    assert len(s.list_orders('paper-test'))==1

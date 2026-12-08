"""ORB target/time exits use the same reduce-only OMS path as stop protection."""
from decimal import Decimal as D
from test_runtime import runtime


def test_strategy_exit_is_reserved_once_and_attributed(tmp_path):
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    rt.reconcile()
    # Quote fixture already triggers its stop. An extra strategy trigger must
    # still use one reduce-only order tied to the original entry.
    rt.exit_signal=lambda lot,quote,now:'target'
    rt.protect();rt.protect()
    assert len(store.list_orders('paper-test'))==2
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM oms_exits').fetchone()[0]==1


def test_non_stop_strategy_exit_flows_through_existing_reduce_only_path(tmp_path):
    from dataclasses import replace
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    rt.reconcile()
    instrument=next(iter(quotes));quotes[instrument]=replace(quotes[instrument],bid=D('110'),ask=D('110.01'))
    rt.exit_signal=lambda lot,quote,now:'target'
    rt.protect()
    assert len(store.list_orders('paper-test'))==2
    exit_order=store.list_orders('paper-test')[-1]
    assert exit_order.quantity==20


def test_stale_quote_cannot_authorize_strategy_exit(tmp_path):
    from dataclasses import replace
    from datetime import timedelta
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    rt.reconcile();instrument=next(iter(quotes))
    quotes[instrument]=replace(quotes[instrument],bid=D('110'),ask=D('110.01'),
        event_at=engine._now()-timedelta(seconds=20))
    rt.exit_signal=lambda *_: (_ for _ in ()).throw(AssertionError('Stale quote'))
    rt.protect()
    assert len(store.list_orders('paper-test'))==1


def test_missing_quote_cannot_authorize_strategy_exit(tmp_path):
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    rt.reconcile();quotes.clear()
    rt.exit_signal=lambda *_: (_ for _ in ()).throw(AssertionError('No valid quote'))
    rt.protect()
    assert len(store.list_orders('paper-test'))==1

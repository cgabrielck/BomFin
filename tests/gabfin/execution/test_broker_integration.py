"""OMS and paper REST adapter together, with only HTTP replaced."""
import json
from datetime import timedelta
from decimal import Decimal as D

from gabfin.oms.alpaca import HttpResponse
from test_alpaca import broker, payload
from test_recovery import reserved


def test_http_502_after_acceptance_recovers_then_cancels_without_duplicate(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    calls=[]; accepted={}
    def transport(request):
        calls.append(request.method)
        if request.method=='POST':
            from gabfin.contracts.order import OrderCommand
            cmd=OrderCommand.model_validate_json(order.command)
            accepted.update(payload(cmd))
            return HttpResponse(502,b'')
        if request.method=='DELETE':
            accepted['status']='canceled'
            return HttpResponse(204,b'')
        return HttpResponse(200,json.dumps(accepted).encode())
    adapter=broker(transport)
    assert e.dispatch(order.id,adapter).status=='unknown'
    assert e.dispatch(order.id,adapter).status=='unknown'
    assert e.reconcile(order.id,adapter).status=='acknowledged'
    assert e.cancel(order.id,adapter).status=='unknown'
    assert s.totals('paper-test')==(D('2000'),D('100'))
    assert e.reconcile(order.id,adapter).status=='canceled'
    assert s.totals('paper-test')==(D('0'),D('0'))
    assert calls.count('POST')==1 and calls.count('DELETE')==1


def test_rest_observation_records_real_local_receipt_time():
    from test_alpaca import command
    from test_oms import NOW
    cmd=command()
    adapter=broker(lambda _:HttpResponse(200,json.dumps(payload(cmd)).encode()))
    adapter.clock=lambda:NOW+timedelta(seconds=1)
    first=adapter.lookup(cmd.client_order_id)
    assert first.event_at==NOW
    assert first.received_at==NOW+timedelta(seconds=1)
    assert first.available_at==first.received_at


def test_repeat_lookup_at_new_receipt_time_is_semantically_idempotent(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    from gabfin.contracts.order import OrderCommand
    cmd=OrderCommand.model_validate_json(order.command)
    adapter=broker(lambda _:HttpResponse(200,json.dumps(payload(cmd)).encode()))
    adapter.clock=lambda:clock[0]
    e.dispatch(order.id,adapter)
    count=len(s.history(order.id))
    clock[0]+=timedelta(seconds=1)
    assert e.reconcile(order.id,adapter).status=='acknowledged'
    assert len(s.history(order.id))==count

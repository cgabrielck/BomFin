"""Explicit dotenv parsing keeps secrets local and never overrides process settings."""
import pytest


def test_load_only_supported_names_and_preserve_process_environment(tmp_path):
    from gabfin.ops.paper_preflight import load_environment
    p=tmp_path/'.env';p.write_text('APCA_API_KEY_ID=fixture-id\nAPCA_API_SECRET_KEY="fixture-secret"\nAPP_ENV=paper\nAPCA_PAPER=true\nUNRELATED=ignored\n',encoding='utf-8')
    env={'APCA_API_KEY_ID':'existing'}
    result=load_environment(p,environ=env)
    assert env['APCA_API_KEY_ID']=='existing' and env['APCA_API_SECRET_KEY']=='fixture-secret'
    assert 'UNRELATED' not in env
    assert 'fixture-secret' not in repr(result) and result['status']=='loaded'


def test_invalid_or_duplicate_environment_is_atomic_and_redacted(tmp_path):
    from gabfin.ops.paper_preflight import load_environment
    p=tmp_path/'.env';p.write_text('APCA_API_KEY_ID=secret-first\nAPCA_API_KEY_ID=secret-second\n',encoding='utf-8')
    env={}
    with pytest.raises(ValueError,match='paper_environment_invalid') as error:load_environment(p,environ=env)
    assert env=={} and 'secret' not in str(error.value)


def test_read_only_preflight_checks_paper_identity_without_order_calls():
    from gabfin.ops.paper_preflight import preflight
    from gabfin.oms.alpaca import load_paper_config
    from gabfin.oms.account import AccountCapture
    from test_oms import inputs,NOW
    _,ctx=inputs()
    class Broker:
        config=load_paper_config({'APP_ENV':'paper','APCA_PAPER':'true','APCA_API_KEY_ID':'fixture','APCA_API_SECRET_KEY':'fixture'})
        def capture_account(self,**kwargs):return AccountCapture('expected',ctx.account,(),(),ctx.reserved_risk.amount,False,NOW)
        def submit(self,*_):raise AssertionError('No trade allowed')
    result=preflight(broker=Broker(),expected_account_id='expected',instrument_lookup=lambda _:None,
        clock=lambda:NOW,market_probe=lambda:False)
    assert result=={'status':'blocked','checks':{'paper_config':True,'account':True,'flat_account':True,'market':False}}
    assert 'expected' not in str(result)


def test_preflight_failure_never_serializes_provider_exception():
    from gabfin.ops.paper_preflight import preflight
    class Broker:
        config=None
        def capture_account(self,**kwargs):raise RuntimeError('secret')
    result=preflight(broker=Broker(),expected_account_id='expected',instrument_lookup=lambda _:None,
        clock=lambda:None,market_probe=lambda:False)
    assert result['status']=='blocked' and 'secret' not in str(result)

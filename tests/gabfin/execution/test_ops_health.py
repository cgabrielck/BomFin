"""Operational health must fail closed and doctor must never create state."""
from datetime import datetime,timedelta,timezone
import json
import subprocess
import sys


def test_health_requires_fresh_evidence_for_every_component():
    from gabfin.ops.health import assess
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    names=('database','market','api','reconciliation','executor','research')
    records={name:dict(schema_version='1.0',component=name,heartbeat_at=now.isoformat(),state='healthy',last_error_code=None,lag_ms=0,dependency_health={}) for name in names}
    assert assess(records,now=now)['entry_allowed']
    records['market']['heartbeat_at']=(now-timedelta(seconds=30)).isoformat()
    result=assess(records,now=now)
    assert not result['entry_allowed'] and result['components']['market']['reason']=='stale_heartbeat'
    del records['executor']
    assert assess(records,now=now)['components']['executor']['state']=='unavailable'


def test_research_outage_degrades_health_without_blocking_protection_or_entries():
    from gabfin.ops.health import assess,COMPONENTS
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    records={name:dict(schema_version='1.0',component=name,heartbeat_at=now,state='healthy',last_error_code=None,lag_ms=0,dependency_health={}) for name in COMPONENTS if name!='research'}
    result=assess(records,now=now)
    assert result['state']=='degraded' and result['entry_allowed'] is True


def test_future_or_misidentified_health_is_untrusted():
    from gabfin.ops.health import assess
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    record=dict(schema_version='1.0',component='market',heartbeat_at=(now+timedelta(seconds=1)).isoformat(),state='healthy',last_error_code=None,lag_ms=0,dependency_health={})
    assert assess({'market':record},now=now)['components']['market']['reason']=='future_heartbeat'
    record['component']='api'
    assert assess({'market':record},now=now)['components']['market']['reason']=='invalid_report'


def test_market_readiness_checks_actual_quote_freshness_and_missing_authorities():
    from types import SimpleNamespace
    from gabfin.ops.health import dependency_probes
    from test_freshness import NOW,quote,policy,health,calendar
    state=SimpleNamespace(quotes=(SimpleNamespace(payload=quote()),),health=health(),gap=None)
    market=SimpleNamespace(snapshot=lambda:state)
    settings=SimpleNamespace(policy=policy(),calendar=calendar())
    probes=dependency_probes(market,None,settings,clock=lambda:NOW)
    assert probes['market']() is True
    state.health=health(connected=False)
    assert probes['market']() is False
    state.health=health()
    state.quotes=(SimpleNamespace(payload=quote().model_copy(update={'bid':None})),)
    assert probes['market']() is False
    assert dependency_probes(market,None,None,clock=lambda:NOW)['market']() is None


def test_research_readiness_requires_budget_and_checks_live_job_deadlines():
    from types import SimpleNamespace
    from gabfin.ops.health import dependency_probes
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    rows=[{'status':'running','updated_at':(now-timedelta(seconds=2)).isoformat()}]
    jobs=SimpleNamespace(configured=True,deadline_seconds=10,health_records=lambda:rows)
    settings=SimpleNamespace(budget=lambda:True)
    probe=dependency_probes(None,jobs,settings,clock=lambda:now)['research']
    assert probe() is True
    rows[0]['updated_at']=(now-timedelta(seconds=11)).isoformat()
    assert probe() is False
    rows.clear();settings.budget=lambda:False
    assert probe() is False
    settings.budget=None
    assert probe() is None
    jobs.configured=False
    assert probe() is False


def test_research_readiness_observes_real_persisted_jobs(tmp_path):
    from types import SimpleNamespace
    from uuid import uuid4
    from gabfin.ops.health import dependency_probes
    from gabfin.research.jobs import ResearchJobs
    from gabfin.research.store import ResearchStore
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    instrument=uuid4();clock=[now]
    jobs=ResearchJobs(store=ResearchStore(tmp_path/'research.sqlite'),service=object(),
        capture=lambda _:None,instrument_ids=[instrument],clock=lambda:clock[0],deadline_seconds=10)
    probe=dependency_probes(None,jobs,SimpleNamespace(budget=lambda:True),clock=lambda:clock[0])['research']
    assert probe() is True
    jobs.enqueue(owner='fixture',instrument_id=instrument,role='technical')
    assert probe() is True
    clock[0]=now+timedelta(seconds=11)
    assert probe() is False


def test_doctor_reads_published_versioned_reports(tmp_path):
    from gabfin.ops.health import doctor,publish,COMPONENTS
    from gabfin.contracts.support import HealthReport
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    for name in COMPONENTS:
        publish(tmp_path,HealthReport(schema_version='1.0',component=name,heartbeat_at=now,state='healthy',last_error_code=None,lag_ms=0,dependency_health={}))
    assert doctor(tmp_path,now=now)['state']=='healthy'


def test_backup_uses_sqlite_snapshot_and_never_overwrites(tmp_path):
    import sqlite3
    source=tmp_path/'ledger.sqlite';output=tmp_path/'backup.sqlite'
    with sqlite3.connect(source) as db:
        db.execute('CREATE TABLE evidence(value TEXT)')
        db.execute("INSERT INTO evidence VALUES('preserved')")
    cmd=[sys.executable,'-m','gabfin','backup','--database',str(source),'--output',str(output)]
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=10)
    assert result.returncode==0
    with sqlite3.connect(output) as db:assert db.execute('SELECT value FROM evidence').fetchone()[0]=='preserved'
    original=output.read_bytes()
    assert subprocess.run(cmd,capture_output=True,text=True,timeout=10).returncode==2
    assert output.read_bytes()==original


def test_doctor_missing_directory_is_read_only_and_no_secrets(tmp_path):
    target=tmp_path/'absent'
    result=subprocess.run([sys.executable,'-m','gabfin','doctor','--runtime',str(target)],capture_output=True,text=True,timeout=10)
    assert result.returncode==2
    assert not target.exists()
    data=json.loads(result.stdout)
    assert data['state']=='unavailable' and data['entry_allowed'] is False
    assert 'Traceback' not in result.stderr


def test_budget_authority_read_only_probe_reflects_funded_and_exhausted_caps(tmp_path):
    from types import SimpleNamespace
    from gabfin.ops.health import dependency_probes

    now = datetime(2026, 12, 9, 3, 15, tzinfo=timezone.utc)
    jobs = SimpleNamespace(configured=True, deadline_seconds=60, health_records=lambda: [])
    funded = SimpleNamespace(policy=None, calendar=None, budget=lambda: True)
    exhausted = SimpleNamespace(policy=None, calendar=None, budget=lambda: False)
    unconfigured = SimpleNamespace(policy=None, calendar=None, budget=lambda: None)

    assert dependency_probes(None, jobs, funded, clock=lambda: now)['research']() is True
    assert dependency_probes(None, jobs, funded, clock=lambda: now)['market']() is None
    assert dependency_probes(None, jobs, exhausted, clock=lambda: now)['research']() is False
    assert dependency_probes(None, jobs, unconfigured, clock=lambda: now)['research']() is None

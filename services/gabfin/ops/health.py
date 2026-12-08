"""Read-only health evidence aggregation; HTTP availability is insufficient."""
from datetime import datetime,timezone
import json
from pathlib import Path
from gabfin.contracts.support import HealthReport

COMPONENTS=('database','market','api','reconciliation','executor','research')


def assess(records,*,now,max_age_seconds=5):
    if now.tzinfo is None or max_age_seconds<=0:
        raise ValueError('Invalid health clock or age limit')
    components={}
    for name in COMPONENTS:
        state='unavailable';reason='missing_report'
        if name in records:
            try:
                report=HealthReport.model_validate(records[name])
                if report.component!=name:raise ValueError('identity mismatch')
                age=(now-report.heartbeat_at).total_seconds()
                if age<0:reason='future_heartbeat'
                elif age>=max_age_seconds:reason='stale_heartbeat'
                elif report.state!='healthy':state=report.state;reason='component_not_healthy'
                elif any(s!='healthy' for s in report.dependency_health.values()):
                    state='degraded';reason='dependency_not_healthy'
                else:state='healthy';reason='fresh_report'
            except (ValueError,TypeError):reason='invalid_report'
        components[name]=dict(state=state,reason=reason)
    healthy=all(row['state']=='healthy' for row in components.values())
    ready=all(components[name]['state']=='healthy' for name in ('database','market','reconciliation','executor'))
    return dict(state='healthy' if healthy else ('unavailable' if all(row['state']=='unavailable' for row in components.values()) else 'degraded'),
                entry_allowed=ready,components=components,source='local_health_reports',as_of=now.isoformat())


def dependency_probes(market,jobs,authorities=None,*,clock=lambda:datetime.now(timezone.utc)):
    """Bind observed state to trusted policy/calendar/budget authorities.

    Missing authorities remain unknown. These callbacks diagnose readiness;
    they neither approve policy nor grant execution permission.
    """
    def market_ready():
        from gabfin.market.freshness import entry_eligible
        policy=getattr(authorities,'policy',None)
        calendar=getattr(authorities,'calendar',None)
        if policy is None or calendar is None:return None
        state=market.snapshot()
        if state.gap is not None or not state.quotes:return False
        now=clock()
        return all(entry_eligible(event.payload,policy,now,health=state.health,
            calendar=calendar).eligible for event in state.quotes)
    def research_ready():
        import math
        if jobs is None or not jobs.configured:return False
        deadline=jobs.deadline_seconds
        if not math.isfinite(deadline) or deadline<=0:return False
        now=clock()
        for row in jobs.health_records():
            age=(now-datetime.fromisoformat(row['updated_at'])).total_seconds()
            if age<0 or age>=deadline:return False
        budget=getattr(authorities,'budget',None)
        if budget is None:return None
        value=budget()
        return value if type(value) is bool else None
    return {'market':market_ready,'research':research_ready}


def publish(runtime,report):
    """A trusted component atomically publishes its own versioned report."""
    import os
    from tempfile import NamedTemporaryFile
    report=HealthReport.model_validate(report)
    if report.component not in COMPONENTS:raise ValueError('Unknown health component')
    root=Path(runtime)
    directory=root/'health'
    if root.is_symlink() or directory.is_symlink():raise ValueError('Invalid health directory')
    directory.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with NamedTemporaryFile(mode='w',encoding='utf-8',dir=directory,delete=False) as stream:
            temp=Path(stream.name)
            stream.write(report.model_dump_json())
            stream.flush();os.fsync(stream.fileno())
        os.replace(temp,directory/f'{report.component}.json')
    finally:
        if temp is not None:temp.unlink(missing_ok=True)


def doctor(runtime,*,now=None):
    """Only read fixed report names. Never initialize DBs or follow symlinks."""
    root=Path(runtime);records={}
    if root.is_dir() and not root.is_symlink():
        for name in COMPONENTS:
            path=root/'health'/f'{name}.json'
            try:
                if path.parent.is_symlink() or path.is_symlink() or path.stat().st_size>65536:continue
                records[name]=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):continue
    return assess(records,now=now or datetime.now(timezone.utc))

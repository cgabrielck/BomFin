"""Bounded declarative experiments under Linux seccomp and resource limits.

Windows uses WSL2; a missing isolation backend rejects execution. Only fixed
arithmetic and the trusted daily kernel run; code proposals remain inert.
"""
from decimal import Decimal
import json
from pathlib import Path

from gabfin.experiments.isolation import run_isolated


class SandboxRejected(ValueError):
    pass


def _decimal(value):
    if not isinstance(value,str) or len(value)>64:
        raise ValueError('Bounded decimal string required')
    number=Decimal(value)
    if not number.is_finite() or abs(number)>Decimal('1e20') or number.as_tuple().exponent < -20:
        raise ValueError('Value outside compute budget')
    return number


def _validate_backtest(spec):
    from datetime import date
    if set(spec)!={'operation','bars','signals','config'} or not 2<=len(spec['bars'])<=2000 or len(spec['signals'])>2000:
        raise ValueError('Invalid experiment shape')
    last=None
    for bar in spec['bars']:
        if not {'day','open','close'}<=set(bar) or set(bar)-{'day','open','close','high','low'}:
            raise ValueError('Invalid bar')
        day=date.fromisoformat(bar['day'])
        if last is not None and day<=last:raise ValueError('Unordered bars')
        last=day
        for key in ('open','close','high','low'):
            if bar.get(key) is not None and _decimal(bar[key])<=0:raise ValueError('Invalid price')
    for signal in spec['signals']:
        if set(signal)!={'day','side'} or signal['side'] not in ('long','short','flat'):
            raise ValueError('Invalid signal')
        date.fromisoformat(signal['day'])
    if set(spec['config'])!={'capital','commission_per_share','spread_bps','slippage_bps'}:
        raise ValueError('Invalid cost configuration')
    for key,value in spec['config'].items():
        if _decimal(value)<0 or (key=='capital' and _decimal(value)==0):raise ValueError('Invalid cost')


def run_experiment(spec,*,artifact_dir,artifact_root=None,timeout_seconds=3):
    try:
        if not isinstance(spec,dict) or not 0<timeout_seconds<=10:
            raise ValueError('Invalid bounded experiment')
        backtest=spec.get('operation')=='backtest'
        if backtest:
            _validate_backtest(spec)
        else:
            if (set(spec)!={'operation','values'} or spec['operation'] not in ('sum','mean')
                    or not isinstance(spec['values'],list) or not 1<=len(spec['values'])<=10000):
                raise ValueError('Invalid bounded experiment')
            for value in spec['values']:_decimal(value)
        data=json.dumps(spec,allow_nan=False).encode()
        if len(data)>262144:raise ValueError('Input too large')
        import tempfile
        root=Path(artifact_dir).resolve()
        allowed=Path(artifact_root).resolve() if artifact_root is not None else Path(tempfile.gettempdir()).resolve()
        repository=Path(__file__).resolve().parents[3]
        # Resolve junctions/symlinks before checking. Repository artifacts are
        # forbidden even when a caller supplies an overly broad trusted root.
        if root==allowed or not root.is_relative_to(allowed) or root.is_relative_to(repository):
            raise ValueError('artifact_path_outside_experiment_root')
        root.mkdir(parents=False,exist_ok=False)
        if backtest:
            # Trusted kernel is loaded by the parent, never by experiment path.
            # Dependencies are preloaded by the isolated bootstrap before seccomp.
            kernel=Path(__file__).with_name('kernel.py').read_text(encoding='utf-8')
            source=kernel+'''
spec=data
bars=[Bar(date.fromisoformat(b['day']),Decimal(b['open']),Decimal(b['close']),
    Decimal(b['high']) if b.get('high') is not None else None,
    Decimal(b['low']) if b.get('low') is not None else None) for b in spec['bars']]
signals=[Signal(date.fromisoformat(s['day']),s['side']) for s in spec['signals']]
cfg=BacktestConfig(**{key:Decimal(value) for key,value in spec['config'].items()})
r=run_backtest(bars,signals,cfg)
result=dict(trades=len(r.trades),final_equity=str(r.equity_curve[-1]),total_commission=str(r.total_commission))
'''
        else:
            source='''
with localcontext() as ctx:
    ctx.prec=50
    values=[Decimal(v) for v in data['values']]
    total=sum(values,Decimal(0))
    if data['operation']=='mean':total=total/len(values)
    result={'result':str(total)}
'''
        result=run_isolated(source,spec,timeout_seconds=timeout_seconds)
        (root/'result.json').write_text(json.dumps(result,sort_keys=True),encoding='utf-8')
        return result
    except Exception:
        raise SandboxRejected('experiment_rejected') from None

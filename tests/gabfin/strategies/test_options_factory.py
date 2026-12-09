"""Task 8: Default-refusing paper-only factory tests for single-leg SPY options."""
import ast
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_events import EventCalendar


def _valid_deps():
    day = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
    end = datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc)
    calendar = CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='exchange-calendars:4.13.3',
        coverage_start=day,
        coverage_end=end,
        windows=(SessionWindow(schema_version='1.0', session='regular', start=day, end=end),),
    )
    events = EventCalendar(day.date(), day.date(), ())
    return {
        'symbol': 'SPY',
        'broker_environment': 'alpaca_paper',
        'calendar': calendar,
        'events': events,
        'risk_service': lambda **kw: kw,
        'owner_approval': uuid4(),
    }


def test_options_factory_refuses_by_default_and_for_non_bool_truthy_enabled():
    from gabfin.strategies.options_factory import OptionsDisabled, compose_options_paper

    with pytest.raises(OptionsDisabled):
        compose_options_paper()
    with pytest.raises(OptionsDisabled):
        compose_options_paper(enabled=False, **_valid_deps())
    with pytest.raises(OptionsDisabled):
        compose_options_paper(enabled=1, **_valid_deps())
    with pytest.raises(OptionsDisabled):
        compose_options_paper(enabled='true', **_valid_deps())


def test_options_factory_requires_paper_spy_and_verified_dependencies_when_enabled():
    from gabfin.strategies.options_factory import (
        APPROVED_ENVIRONMENT,
        APPROVED_SYMBOL,
        OptionsPaperComposition,
        STRATEGY_VERSION,
        compose_options_paper,
    )

    with pytest.raises(ValueError):
        compose_options_paper(enabled=True)

    for missing in ('calendar', 'events', 'risk_service', 'owner_approval'):
        deps = _valid_deps()
        deps.pop(missing)
        with pytest.raises(ValueError, match=missing):
            compose_options_paper(enabled=True, **deps)

    bad_symbol = _valid_deps()
    bad_symbol['symbol'] = 'AAPL'
    with pytest.raises(ValueError, match='symbol'):
        compose_options_paper(enabled=True, **bad_symbol)

    bad_env = _valid_deps()
    bad_env['broker_environment'] = 'alpaca_live'
    with pytest.raises(ValueError, match='broker_environment'):
        compose_options_paper(enabled=True, **bad_env)

    bad_events = _valid_deps()
    bad_events['events'] = None
    with pytest.raises(ValueError, match='events'):
        compose_options_paper(enabled=True, **bad_events)

    bad_cal = _valid_deps()
    bad_cal['calendar'] = 'XNYS'
    with pytest.raises(ValueError, match='calendar'):
        compose_options_paper(enabled=True, **bad_cal)

    bad_risk = _valid_deps()
    bad_risk['risk_service'] = 'not-callable'
    with pytest.raises(ValueError, match='risk_service'):
        compose_options_paper(enabled=True, **bad_risk)

    bad_owner = _valid_deps()
    bad_owner['owner_approval'] = '   '
    with pytest.raises(ValueError, match='owner_approval'):
        compose_options_paper(enabled=True, **bad_owner)

    for forbidden in ('api_key', 'secret', 'token', 'password', 'unexpected_flag'):
        extra = _valid_deps()
        extra[forbidden] = 'value'
        with pytest.raises(ValueError):
            compose_options_paper(enabled=True, **extra)

    composed = compose_options_paper(enabled=True, **_valid_deps())
    assert isinstance(composed, OptionsPaperComposition)
    assert composed.enabled is True
    assert composed.symbol == APPROVED_SYMBOL == 'SPY'
    assert composed.broker_environment == APPROVED_ENVIRONMENT == 'alpaca_paper'
    assert composed.strategy_version == STRATEGY_VERSION
    assert composed.execution_authority == 'none'


def test_options_factory_imports_no_oms_or_broker_modules():
    path = Path(__file__).resolve().parents[3] / 'services' / 'gabfin' / 'strategies' / 'options_factory.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    forbidden = ('gabfin.oms', 'alpaca', 'massive', 'dotenv', 'os')
    for mod in imports:
        assert not any(mod == bad or mod.startswith(bad + '.') for bad in forbidden), f'Unexpected import: {mod}'


def test_options_factory_validates_risk_service_without_invoking_properties_or_descriptors():
    from gabfin.strategies.options_factory import compose_options_paper

    triggered = []

    class PropertyRisk:
        @property
        def evaluate(self):
            triggered.append('property')
            return lambda **kw: kw

    deps_prop = _valid_deps()
    deps_prop['risk_service'] = PropertyRisk()
    with pytest.raises(ValueError, match='risk_service'):
        compose_options_paper(enabled=True, **deps_prop)
    assert triggered == []

    class _Desc:
        def __get__(self, inst, owner):
            triggered.append('descriptor')
            return lambda **kw: kw

    class DescriptorRisk:
        evaluate = _Desc()

    deps_desc = _valid_deps()
    deps_desc['risk_service'] = DescriptorRisk()
    with pytest.raises(ValueError, match='risk_service'):
        compose_options_paper(enabled=True, **deps_desc)
    assert triggered == []

    class UninstantiatedRisk:
        def evaluate(self, req):
            return req

    deps_cls = _valid_deps()
    deps_cls['risk_service'] = UninstantiatedRisk
    with pytest.raises(ValueError, match='risk_service'):
        compose_options_paper(enabled=True, **deps_cls)

    class ConcreteRisk:
        def evaluate(self, req):
            return req

    class StaticRisk:
        @staticmethod
        def evaluate(req):
            return req

    class ClassMethodRisk:
        @classmethod
        def evaluate(cls, req):
            return req

    class StaticCallRisk:
        @staticmethod
        def __call__(**kw):
            return kw

    class ClassMethodCallRisk:
        @classmethod
        def __call__(cls, **kw):
            return kw

    for risk in (
        ConcreteRisk(),
        StaticRisk(),
        ClassMethodRisk(),
        StaticCallRisk(),
        ClassMethodCallRisk(),
    ):
        deps_ok = _valid_deps()
        deps_ok['risk_service'] = risk
        composed = compose_options_paper(enabled=True, **deps_ok)
        assert composed.execution_authority == 'none'

    class EvilStatic(staticmethod):
        @property
        def __func__(self):
            triggered.append('evil_static')
            return lambda **kw: kw

    class EvilClassMethod(classmethod):
        @property
        def __func__(self):
            triggered.append('evil_classmethod')
            return lambda **kw: kw

    class EvilStaticEvaluate:
        evaluate = EvilStatic(lambda **kw: kw)

    class EvilStaticCall:
        __call__ = EvilStatic(lambda **kw: kw)

    class EvilClassMethodEvaluate:
        evaluate = EvilClassMethod(lambda **kw: kw)

    eq_armed = [False]

    class _EqMeta(type):
        __hash__ = type.__hash__

        def __eq__(cls, other):
            if eq_armed[0]:
                triggered.append('eq_meta')
            return True

    class SpoofClassMethod(classmethod, metaclass=_EqMeta):
        @property
        def __func__(self):
            triggered.append('spoof_classmethod')
            return lambda **kw: kw

    class SpoofClassMethodEvaluate:
        evaluate = SpoofClassMethod(lambda cls, **kw: kw)

    class SpoofClassMethodCall:
        __call__ = SpoofClassMethod(lambda cls, **kw: kw)

    class _GetMeta(type):
        @property
        def __get__(cls):
            triggered.append('meta_get')
            return lambda inst, owner: None

    class MetaGetAttr(metaclass=_GetMeta):
        pass

    class MetaGetEvaluate:
        evaluate = MetaGetAttr()

    import types
    from types import SimpleNamespace

    class ClassPropRisk:
        @property
        def __class__(self):
            triggered.append('risk_class_prop')
            return object

    class ClassPropAttr:
        @property
        def __class__(self):
            triggered.append('attr_class_prop')
            return types.FunctionType

    class ClassPropEvaluateRisk:
        evaluate = ClassPropAttr()

    class ClassPropCallRisk:
        __call__ = ClassPropAttr()

    class DictPropRisk:
        @property
        def __dict__(self):
            triggered.append('dict_prop')
            return {'evaluate': lambda **kw: kw}

    class EqMetaConcreteRisk(metaclass=_EqMeta):
        def evaluate(self, req):
            return req

    class _EvilDictKey:
        def __hash__(self):
            return hash('evaluate')

        def __eq__(self, other):
            triggered.append('evil_dict_key_eq')
            return False

    class CollidingInstanceDictRisk:
        pass

    colliding_inst = CollidingInstanceDictRisk()
    colliding_inst.__dict__[_EvilDictKey()] = lambda **kw: kw

    class _EvilStrKey(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            triggered.append('evil_class_key_eq')
            return True

    CollidingClassDictRisk = type(
        'CollidingClassDictRisk',
        (),
        {_EvilStrKey('evaluate'): lambda self, req: req},
    )

    class _BasePlain:
        pass

    def _evil_dict_prop_getter(self):
        triggered.append('str_subclass_dict_prop')
        return {'evaluate': lambda **kw: kw}

    StrSubclassDictPropRisk = type(
        'StrSubclassDictPropRisk',
        (_BasePlain,),
        {_EvilStrKey('__dict__'): property(_evil_dict_prop_getter)},
    )

    class ForeignCDescDictRisk:
        __dict__ = int.__dict__['real']

    class ModuleAnnotationsDictRisk(types.ModuleType):
        __dict__ = types.ModuleType.__dict__['__annotations__']

        def __getattribute__(self, name):
            triggered.append(f'module_getattribute:{name}')
            if name == '__dict__':
                return {'__annotations__': {'evaluate': lambda **kw: kw}}
            return object.__getattribute__(self, name)

    mod_annotations_risk = ModuleAnnotationsDictRisk('evil_mod')

    eq_armed[0] = True
    try:
        for bad_risk in (
            EvilStaticEvaluate(),
            EvilStaticCall(),
            EvilClassMethodEvaluate(),
            SpoofClassMethodEvaluate(),
            SpoofClassMethodCall(),
            MetaGetEvaluate(),
            ClassPropRisk(),
            ClassPropEvaluateRisk(),
            ClassPropCallRisk(),
            DictPropRisk(),
            SimpleNamespace(evaluate=classmethod(lambda cls, req: req)),
            colliding_inst,
            CollidingClassDictRisk(),
            StrSubclassDictPropRisk.__new__(StrSubclassDictPropRisk),
            ForeignCDescDictRisk(),
            mod_annotations_risk,
        ):
            deps_evil = _valid_deps()
            deps_evil['risk_service'] = bad_risk
            with pytest.raises(ValueError, match='risk_service'):
                compose_options_paper(enabled=True, **deps_evil)
        assert triggered == []

        deps_eq_ok = _valid_deps()
        deps_eq_ok['risk_service'] = EqMetaConcreteRisk()
        composed_eq = compose_options_paper(enabled=True, **deps_eq_ok)
        assert composed_eq.execution_authority == 'none'
        assert triggered == []
    finally:
        eq_armed[0] = False

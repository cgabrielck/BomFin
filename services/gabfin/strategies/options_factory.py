"""Default-refusing paper-only factory scaffold for single-leg SPY options.

Paper options order submission stays out of scope until OMS options support
(Task 7) and owner Level 2 verification. This factory remains strictly pure
with zero OMS, broker, network, or environment side effects.
"""
from __future__ import annotations

from dataclasses import dataclass
import types
from typing import Any
from uuid import UUID

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.strategies.options_events import EventCalendar

STRATEGY_VERSION = 'spy-options-long-premium-v1'
APPROVED_SYMBOL = 'SPY'
APPROVED_ENVIRONMENT = 'alpaca_paper'

_ALLOWED_DEP_KEYS = frozenset({
    'symbol',
    'broker_environment',
    'calendar',
    'events',
    'risk_service',
    'owner_approval',
})
_FORBIDDEN_KEY_SUBSTRINGS = ('api_key', 'secret', 'token', 'password')


class OptionsDisabled(RuntimeError):
    """Raised when paper options composition is invoked without explicit activation."""


@dataclass(frozen=True)
class OptionsPaperComposition:
    """Validated non-executing scaffold for single-leg SPY paper options."""

    strategy_version: str
    symbol: str
    broker_environment: str
    enabled: bool
    execution_authority: str
    calendar: CalendarSnapshot
    events: EventCalendar
    risk_service: Any
    owner_approval: str


_MISSING = object()
_TYPE_MRO_GET = type.__dict__['__mro__'].__get__
_TYPE_DICT_GET = type.__dict__['__dict__'].__get__
_MAPPINGPROXY_ITEMS = types.MappingProxyType.items
_GETSET_GET = types.GetSetDescriptorType.__get__
_GETSET_NAME = types.GetSetDescriptorType.__dict__['__name__'].__get__
_GETSET_OBJCLASS = types.GetSetDescriptorType.__dict__['__objclass__'].__get__
_MEMBER_GET = types.MemberDescriptorType.__get__
_MEMBER_NAME = types.MemberDescriptorType.__dict__['__name__'].__get__
_MEMBER_OBJCLASS = types.MemberDescriptorType.__dict__['__objclass__'].__get__


def _is_subclass_of(cls: type, target: type) -> bool:
    return any(base is target for base in _TYPE_MRO_GET(cls))


def _lookup_class_attr_with_owner(cls: type, name: str) -> tuple[Any, type | None]:
    for base in _TYPE_MRO_GET(cls):
        ns = _TYPE_DICT_GET(base)
        for key, val in _MAPPINGPROXY_ITEMS(ns):
            if type(key) is str and str.__eq__(key, name):
                return val, base
    return _MISSING, None


def _lookup_class_attr(cls: type, name: str) -> Any:
    return _lookup_class_attr_with_owner(cls, name)[0]


def _has_descriptor_attr(cls: type, name: str) -> bool:
    return _lookup_class_attr(cls, name) is not _MISSING


def _lookup_instance_attr(obj: Any, name: str) -> tuple[Any, bool]:
    """Return (attr, from_class) without triggering descriptors, __class__, or __dict__ properties."""
    cls = type(obj)
    cls_attr = _lookup_class_attr(cls, name)
    if cls_attr is not _MISSING:
        attr_type = type(cls_attr)
        if _has_descriptor_attr(attr_type, '__get__') and (
            _has_descriptor_attr(attr_type, '__set__')
            or _has_descriptor_attr(attr_type, '__delete__')
        ):
            return cls_attr, True

    dict_desc, dict_owner = _lookup_class_attr_with_owner(cls, '__dict__')
    dict_desc_type = type(dict_desc)
    inst_dict = None
    c_descriptor_ops = None
    if dict_desc_type is types.GetSetDescriptorType:
        c_descriptor_ops = (_GETSET_GET, _GETSET_NAME, _GETSET_OBJCLASS)
    elif dict_desc_type is types.MemberDescriptorType:
        c_descriptor_ops = (_MEMBER_GET, _MEMBER_NAME, _MEMBER_OBJCLASS)
    if c_descriptor_ops is not None:
        desc_get, desc_name_get, desc_objclass_get = c_descriptor_ops
        desc_name = desc_name_get(dict_desc)
        if (
            desc_objclass_get(dict_desc) is dict_owner
            and type(desc_name) is str
            and str.__eq__(desc_name, '__dict__')
        ):
            try:
                inst_dict = desc_get(dict_desc, obj, cls)
            except (AttributeError, TypeError):
                inst_dict = None
    if type(inst_dict) is dict:
        for key, val in dict.items(inst_dict):
            if type(key) is str and str.__eq__(key, name):
                return val, False

    return cls_attr, True


def _is_builtin_callable_type(cls: type) -> bool:
    return (
        cls is types.FunctionType
        or cls is types.MethodType
        or cls is types.BuiltinFunctionType
        or cls is types.MethodDescriptorType
        or cls is types.WrapperDescriptorType
        or cls is types.ClassMethodDescriptorType
    )


def _is_safe_callable_attr(attr: Any, seen: set[int], *, from_class: bool) -> bool:
    attr_type = type(attr)
    if attr_type is staticmethod or (from_class and attr_type is classmethod):
        attr = attr.__func__
        attr_type = type(attr)
    if _is_subclass_of(attr_type, property) or _is_subclass_of(attr_type, type):
        return False
    if _is_builtin_callable_type(attr_type):
        return True
    if _has_descriptor_attr(attr_type, '__get__'):
        return False
    return _is_plain_callable(attr, seen)


def _is_plain_callable(value: Any, seen: set[int]) -> bool:
    val_type = type(value)
    if _is_subclass_of(val_type, type) or not callable(value):
        return False
    if val_type is staticmethod:
        return _is_safe_callable_attr(value, seen, from_class=False)
    obj_id = id(value)
    if obj_id in seen:
        return False
    seen.add(obj_id)
    call_attr = _lookup_class_attr(val_type, '__call__')
    if call_attr is _MISSING:
        return True
    return _is_safe_callable_attr(call_attr, seen, from_class=True)


def _is_valid_risk_service(value: Any) -> bool:
    """Validate risk evaluator without triggering properties, __class__, or descriptors."""
    if _is_subclass_of(type(value), type):
        return False
    seen: set[int] = set()
    if callable(value):
        return _is_plain_callable(value, seen)
    evaluate_attr, from_class = _lookup_instance_attr(value, 'evaluate')
    if evaluate_attr is _MISSING:
        return False
    return _is_safe_callable_attr(evaluate_attr, seen, from_class=from_class)


def compose_options_paper(*, enabled: bool = False, **deps: Any) -> OptionsPaperComposition:
    """Validate explicit activation and pinned dependencies; never submits orders."""
    if enabled is not True:
        raise OptionsDisabled('options_paper_disabled')

    for key in deps:
        lowered = key.lower()
        if any(bad in lowered for bad in _FORBIDDEN_KEY_SUBSTRINGS):
            raise ValueError(f'forbidden credential parameter: {key}')
        if key not in _ALLOWED_DEP_KEYS:
            raise ValueError(f'unexpected parameter: {key}')

    for required in ('calendar', 'events', 'risk_service', 'owner_approval'):
        if required not in deps or deps[required] is None:
            raise ValueError(f'missing required dependency: {required}')

    symbol = deps.get('symbol', APPROVED_SYMBOL)
    if not isinstance(symbol, str) or symbol != APPROVED_SYMBOL:
        raise ValueError('invalid symbol: only SPY is approved')

    broker_env = deps.get('broker_environment', APPROVED_ENVIRONMENT)
    if not isinstance(broker_env, str) or broker_env != APPROVED_ENVIRONMENT:
        raise ValueError('invalid broker_environment: only alpaca_paper is permitted')

    calendar = deps['calendar']
    if not isinstance(calendar, CalendarSnapshot):
        raise ValueError('invalid calendar: CalendarSnapshot required')

    events = deps['events']
    if not isinstance(events, EventCalendar):
        raise ValueError('invalid events: EventCalendar required')

    risk_service = deps['risk_service']
    if not _is_valid_risk_service(risk_service):
        raise ValueError('invalid risk_service: callable risk evaluator required')

    owner_approval = deps['owner_approval']
    if isinstance(owner_approval, UUID):
        normalized_owner = str(owner_approval)
    elif isinstance(owner_approval, str) and owner_approval.strip():
        normalized_owner = owner_approval.strip()
    else:
        raise ValueError('invalid owner_approval: owner approval identifier required')

    return OptionsPaperComposition(
        strategy_version=STRATEGY_VERSION,
        symbol=APPROVED_SYMBOL,
        broker_environment=APPROVED_ENVIRONMENT,
        enabled=True,
        execution_authority='none',
        calendar=calendar,
        events=events,
        risk_service=risk_service,
        owner_approval=normalized_owner,
    )

"""LangGraph orchestration with application-owned tools and validation.

The model adapter receives only rendered prompts and a guarded tool callback.
It must honour max_output_tokens; provider credentials stay in the adapter.

Architecture (aligned with TauricResearch/TradingAgents & S06 D2 fan-out):
- Superstep 1 (Native LangGraph Fan-Out): `discovery`, `technical`, and
  `portfolio` run in parallel over the same immutable frozen snapshot with
  typed state reducers.
- Fan-In Gate (`gate_analysts`): enforces fail-closed semantics if any active
  analyst failed and preserves explicit role gaps.
- Superstep 2 (`decision_desk` / Chief Trader `synthesizer`): resolves
  cross-role conflicts and produces a concise dual-use verdict + canonical
  machine-readable `decision_packet` (`execution_authority='none'`).
"""
import asyncio
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
import operator
from pathlib import Path
import re
from time import monotonic
from typing import Annotated, Any, TypedDict
from uuid import UUID

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from langgraph.graph import END, START, StateGraph
from referencing import Registry, Resource

from gabfin.research.capture import ROLE_REQUIREMENTS
from gabfin.research.harness import ExecutionResult, Harness
from gabfin.research.roles import load_all_role_cards, render_prompt


@dataclass(frozen=True)
class ModelRequest:
    role: str
    system: str
    user: str
    max_output_tokens: int
    max_input_tokens: int = 20000
    images: tuple[str, ...] = ()
    model: str | None = None
    reasoning_effort: str | None = None


@dataclass(frozen=True)
class ModelReply:
    output: dict
    input_tokens: int
    output_tokens: int
    model_version: str


class ToolDenied(PermissionError):
    pass


_LONG_DECIMAL_RE = re.compile(r'^-?[0-9]+\.[0-9]{5,}(?:[eE][+-]?[0-9]+)?$')


def _format_compact_decimal(text: str) -> str:
    if not _LONG_DECIMAL_RE.fullmatch(text):
        return text
    try:
        num = Decimal(text)
    except InvalidOperation:
        return text
    if not num.is_finite():
        return text
    if num == 0:
        return '0'
    if abs(num) < Decimal('0.01'):
        rendered = format(num, '.4g')
        if 'e' not in rendered and 'E' not in rendered and '.' in rendered:
            rendered = rendered.rstrip('0').rstrip('.')
        return rendered
    try:
        quantized = num.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return text
    return format(quantized, 'f').rstrip('0').rstrip('.')


def _compact_prompt_numbers(value: Any) -> Any:
    if isinstance(value, str):
        return _format_compact_decimal(value)
    if isinstance(value, (list, tuple)):
        return [_compact_prompt_numbers(item) for item in value]
    if isinstance(value, Mapping):
        return {key: _compact_prompt_numbers(item) for key, item in value.items()}
    return value


def _position_sort_key(position: Any) -> tuple[int, Decimal]:
    if isinstance(position, Mapping):
        raw = position.get('market_value')
        if raw is not None:
            try:
                val = Decimal(str(raw))
                if val.is_finite():
                    return (0, -abs(val))
            except InvalidOperation:
                pass
    return (1, Decimal(0))


def _sort_positions_by_value(account: Mapping[str, Any]) -> dict[str, Any]:
    copied = dict(account)
    positions = copied.get('positions')
    if isinstance(positions, list) and positions:
        copied['positions'] = sorted(positions, key=_position_sort_key)
    return copied


def _compute_structure_summary(bars: Any) -> dict[str, Any] | None:
    """Deterministic multi-month structure summary computed solely from frozen bars."""
    if not isinstance(bars, list) or not bars:
        return None
    highs: list[tuple[Decimal, str]] = []
    lows: list[tuple[Decimal, str]] = []
    volumes: list[Decimal] = []
    closes: list[Decimal] = []
    for bar in bars:
        if not isinstance(bar, Mapping):
            continue
        day = str(bar.get('event_at') or '')[:10]
        for key, bucket in (('high', highs), ('low', lows)):
            raw = bar.get(key)
            if raw is not None:
                try:
                    val = Decimal(str(raw))
                    if val.is_finite():
                        bucket.append((val, day))
                except InvalidOperation:
                    pass
        for key, bucket in (('close', closes), ('volume', volumes)):
            raw = bar.get(key)
            if raw is not None:
                try:
                    val = Decimal(str(raw))
                    if val.is_finite():
                        bucket.append(val)
                except InvalidOperation:
                    pass
    if not closes or not highs or not lows:
        return None
    hi_val, hi_day = max(highs, key=lambda item: item[0])
    lo_val, lo_day = min(lows, key=lambda item: item[0])
    last_close = closes[-1]
    pct_from_high = (
        ((last_close - hi_val) / hi_val * Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if hi_val > 0 else None
    )
    pct_from_low = (
        ((last_close - lo_val) / lo_val * Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if lo_val > 0 else None
    )
    avg_vol_20 = (
        (sum(volumes[-20:]) / Decimal(len(volumes[-20:]))).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        if volumes else None
    )
    avg_vol_50 = (
        (sum(volumes[-50:]) / Decimal(len(volumes[-50:]))).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        if volumes else None
    )
    vol_ratio_20 = (
        (volumes[-1] / avg_vol_20).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if avg_vol_20 and avg_vol_20 > 0 and volumes else None
    )
    return {
        'bars_in_window': len(bars),
        'window_high': str(hi_val),
        'window_high_date': hi_day,
        'window_low': str(lo_val),
        'window_low_date': lo_day,
        'last_close': str(last_close),
        'pct_from_window_high': str(pct_from_high) if pct_from_high is not None else None,
        'pct_from_window_low': str(pct_from_low) if pct_from_low is not None else None,
        'avg_volume_20d': str(avg_vol_20) if avg_vol_20 is not None else None,
        'avg_volume_50d': str(avg_vol_50) if avg_vol_50 is not None else None,
        'last_volume_ratio_20d': str(vol_ratio_20) if vol_ratio_20 is not None else None,
    }


def _merge_dicts(left: dict | None, right: dict | None) -> dict:
    merged = dict(left or {})
    if right:
        merged.update(right)
    return merged


def research_cache_key(*, role: str, card_dump: dict, system: str, user: str,
                       evidence: list[str], model_version: str, schema_version: str,
                       tool_version: str) -> str:
    """Stable key for one role execution. Any version change must change the key."""
    material = {
        'role': role, 'card': card_dump, 'system': system, 'user': user,
        'evidence': evidence, 'model_version': model_version,
        'schema_version': schema_version, 'tool_version': tool_version,
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def build_decision_packet(*, symbol: str | None, snapshot_id: str, as_of: str,
                          reports: Mapping[str, Any], gaps: Mapping[str, Any],
                          synthesis: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Build the canonical dual-use machine-readable decision packet (`execution_authority='none'`)."""
    tech = reports.get('technical') if isinstance(reports.get('technical'), Mapping) else {}
    disc = reports.get('discovery') if isinstance(reports.get('discovery'), Mapping) else {}
    port = reports.get('portfolio') if isinstance(reports.get('portfolio'), Mapping) else {}
    synth = synthesis if isinstance(synthesis, Mapping) and synthesis else None

    veto_flags: list[str] = []
    for source in (synth, disc, tech, port):
        if isinstance(source, Mapping):
            for flag in source.get('veto_flags') or ():
                if isinstance(flag, str) and flag and flag not in veto_flags:
                    veto_flags.append(flag)

    if synth is not None:
        return {
            'schema_version': '1.0',
            'symbol': symbol,
            'snapshot_id': snapshot_id,
            'as_of': as_of,
            'execution_authority': 'none',
            'synthesis_mode': 'chief_trader_decision_desk',
            'one_line_verdict': synth.get('one_line_verdict') or synth.get('verdict_summary'),
            'bias': synth.get('bias') or tech.get('bias') or disc.get('bias') or 'neutral',
            'raw_technical_grade': synth.get('raw_technical_grade') or tech.get('setup_grade'),
            'final_setup_grade': synth.get('final_setup_grade') or tech.get('setup_grade') or 'insufficient_data',
            'action_stance': synth.get('action_stance') or tech.get('action_stance') or 'wait',
            'confidence': synth.get('confidence'),
            'regime': synth.get('regime') or disc.get('regime') or 'unknown',
            'event_risk': synth.get('event_risk') or disc.get('event_risk') or 'unknown',
            'downgrade_reasons': list(synth.get('downgrade_reasons') or []),
            'veto_flags': veto_flags,
            'chase_forbidden_above': synth.get('chase_forbidden_above'),
            'hold_through_earnings_allowed': synth.get('hold_through_earnings_allowed'),
            'risk_reward': synth.get('risk_reward'),
            'key_levels': list(synth.get('key_levels') or tech.get('key_levels') or []),
            'sizing': synth['sizing'] if 'sizing' in synth else port.get('sizing_guidance'),
            'invalidation': synth.get('invalidation') or tech.get('invalidation'),
            'valid_until_sessions': synth.get('valid_until_sessions') or tech.get('valid_until_sessions'),
            'gaps': {str(k): list(v) for k, v in gaps.items()} if gaps else {},
        }

    return {
        'schema_version': '1.0',
        'symbol': symbol,
        'snapshot_id': snapshot_id,
        'as_of': as_of,
        'execution_authority': 'none',
        'synthesis_mode': 'deterministic_fallback',
        'one_line_verdict': tech.get('verdict_summary') or disc.get('verdict_summary'),
        'bias': tech.get('bias') or disc.get('bias') or 'neutral',
        'raw_technical_grade': tech.get('setup_grade'),
        'final_setup_grade': tech.get('setup_grade') or disc.get('setup_grade') or 'insufficient_data',
        'action_stance': tech.get('action_stance') or disc.get('action_stance') or 'wait',
        'confidence': None,
        'regime': disc.get('regime') or tech.get('regime') or 'unknown',
        'event_risk': disc.get('event_risk') or tech.get('event_risk') or 'unknown',
        'downgrade_reasons': [],
        'veto_flags': veto_flags,
        'chase_forbidden_above': None,
        'hold_through_earnings_allowed': None,
        'risk_reward': None,
        'key_levels': list(tech.get('key_levels') or []),
        'sizing': port.get('sizing_guidance'),
        'invalidation': tech.get('invalidation') or disc.get('invalidation'),
        'valid_until_sessions': tech.get('valid_until_sessions') or disc.get('valid_until_sessions'),
        'gaps': {str(k): list(v) for k, v in gaps.items()} if gaps else {},
    }


class GraphState(TypedDict, total=False):
    payload: dict
    reports: Annotated[dict, _merge_dicts]
    gaps: Annotated[dict, _merge_dicts]
    audit: Annotated[list, operator.add]
    node_statuses: Annotated[dict, _merge_dicts]
    synthesis: dict | None
    decision_packet: dict | None
    status: str


class ResearchRuntime:
    def __init__(self, roles_dir: Path, schema_dir: Path, *, model: Callable,
                 tools: Mapping[str, Callable[[dict], Awaitable[Any]]],
                 snapshot_evidence: Mapping[UUID, frozenset[str]],
                 audit_sink: Callable | None = None,
                 model_version: str = 'unset',
                 schema_version: str | None = None,
                 tool_version: str = '1',
                 output_language: str | None = None,
                 selected_model: str | None = None):
        self.cards = load_all_role_cards(roles_dir)
        self.model = model
        self.model_version = model_version
        self.tool_version = tool_version
        self.output_language = output_language
        self.selected_model = selected_model
        self.tools = dict(tools)
        self.harness = Harness(snapshot_evidence)
        self.audit_sink = audit_sink
        self.snapshots = dict(snapshot_evidence)
        documents = {p.name: json.loads(p.read_text(encoding='utf-8'))
                     for p in schema_dir.glob('*.json')}
        self.schema_version = hashlib.sha256(json.dumps(
            {'version': schema_version, 'documents': documents}, sort_keys=True).encode()).hexdigest()
        registry = Registry().with_resources(
            (name, Resource.from_contents(doc)) for name, doc in documents.items())
        self.validators = {}
        self.output_schemas = {}
        common_defs = documents.get('common.json', {}).get('$defs', {})
        shared_defs = {
            k: deepcopy(v) for k, v in common_defs.items()
            if k in ('grade', 'stance', 'key_level', 'scenario', 'sizing_guidance')
        }
        for name, card in self.cards.items():
            for kind, ref in [('input', card.inputs), ('output', card.outputs)]:
                doc = documents[Path(ref).name]
                Draft202012Validator.check_schema(doc)
                self.validators[name, kind] = Draft202012Validator(
                    doc, registry=registry, format_checker=FormatChecker())
            # Inline the shared definitions so the model sees the full schema.
            if name == 'postmortem':
                schema = deepcopy(documents['postmortem_output.json'])
            elif name == 'synthesizer':
                schema = deepcopy(documents['synthesizer_output.json'])
                if shared_defs:
                    schema['$defs'] = deepcopy(shared_defs)
            else:
                schema = deepcopy(documents['common.json']['$defs']['output'])
                schema['properties']['role'] = {'const': name}
                # Prune irrelevant optional fields from each role's advertised
                # schema so models stay concise and never invent cross-role fields.
                role_excluded = {
                    'discovery': ('key_levels', 'scenarios', 'sizing_guidance'),
                    'technical': ('sizing_guidance',),
                    'portfolio': ('key_levels', 'scenarios', 'setup_grade', 'action_stance', 'bias'),
                }.get(name, ())
                for field_name in role_excluded:
                    schema['properties'].pop(field_name, None)
                needed_defs = {
                    'discovery': ('grade', 'stance'),
                    'technical': ('grade', 'stance', 'key_level', 'scenario'),
                    'portfolio': ('sizing_guidance',),
                }.get(name, tuple(shared_defs.keys()))
                role_defs = {k: deepcopy(shared_defs[k]) for k in needed_defs if k in shared_defs}
                if role_defs:
                    schema['$defs'] = role_defs
            self.output_schemas[name] = schema

    async def run(self, role: str, payload: dict, *,
                  analyst_reports: Mapping[str, Any] | None = None,
                  analyst_gaps: Mapping[str, Any] | None = None) -> dict:
        card = self.cards[role]
        payload = deepcopy(payload)
        # A role that cannot read the evidence it needs is not run. The
        # gap is reported instead of a report, and the roles that do
        # have their evidence are unaffected.
        gap = self._gap_for(role, payload)
        if gap:
            return {'status': 'gap', 'report': None, 'audit': [],
                    'cache_key': '', 'gaps': {role: gap}}
        try:
            self.validators[role, 'input'].validate(payload)
        except ValidationError as exc:
            raise ValueError(f'Invalid research input: {exc.message}') from exc
        snapshot = UUID(payload['snapshot_id'])
        if snapshot not in self.snapshots:
            raise ValueError('Snapshot is not registered')
        # Separate role-local context for analysts; synthesizer receives validated
        # analyst outputs plus compact factual snapshot anchors.
        keys = {
            'discovery': ('observations',),
            'technical': ('bars', 'indicators'),
            'portfolio': ('account', 'limits'),
            'postmortem': ('outcomes', 'wiki'),
            'synthesizer': (),
        }[role]
        optional_defaults = {
            'discovery': {
                'market_breadth': None, 'news_digest': [], 'earnings_alert': None,
                'instrument_metadata': None, 'quote': None, 'swing_analysis': None,
                'playbook_cards': [],
            },
            'technical': {
                'swing_analysis': None, 'volume_profile': None, 'quote': None,
                'news_digest': [], 'earnings_alert': None,
                'playbook_cards': [], 'instrument_metadata': None, 'market_breadth': None,
            },
            'portfolio': {
                'market_breadth': None, 'earnings_alert': None, 'playbook_cards': [],
                'instrument_metadata': None, 'quote': None, 'swing_analysis': None, 'bars': [],
            },
            'postmortem': {},
            'synthesizer': {
                'quote': None, 'market_breadth': None, 'earnings_alert': None,
                'instrument_metadata': None, 'symbols': [],
            },
        }[role]
        from gabfin.research.tools import model_context
        raw_role_context = {key: payload['context'][key] for key in (*keys, *optional_defaults)
                            if key in payload['context']}
        context = model_context(raw_role_context)
        quality = list(payload['data_quality'])
        if role == 'technical' and context != raw_role_context:
            quality.append('model_history_windowed: latest 120 bars; latest 40 indicator points; indicator values computed from full frozen history')
        if role == 'discovery' and context != raw_role_context:
            quality.append('model_history_windowed: latest 60 published macro observations')
        enriched = {
            key: (context[key] if context.get(key) is not None else deepcopy(default))
            for key, default in optional_defaults.items()
        }
        prompt_context = {**context, **enriched, 'snapshot_id': str(snapshot), 'as_of': payload['as_of'],
                          'data_quality': quality}
        if role == 'technical':
            prompt_context['structure_summary'] = _compute_structure_summary(prompt_context.get('bars'))
        if role == 'portfolio' and isinstance(prompt_context.get('bars'), list):
            prompt_context['bars'] = prompt_context['bars'][-5:]
        if role == 'synthesizer':
            prompt_context['analyst_reports'] = deepcopy(dict(analyst_reports or {}))
            prompt_context['analyst_gaps'] = deepcopy(dict(analyst_gaps or {}))
        for compact_key in ('bars', 'indicators', 'swing_analysis', 'volume_profile', 'quote', 'structure_summary'):
            if compact_key in prompt_context and prompt_context[compact_key] is not None:
                prompt_context[compact_key] = _compact_prompt_numbers(prompt_context[compact_key])
        if role == 'portfolio' and isinstance(prompt_context.get('account'), Mapping):
            prompt_context['account'] = _sort_positions_by_value(prompt_context['account'])
        system = render_prompt(card, 'system', {
            'tools': card.tools, 'output_schema': json.dumps(self.output_schemas[role])})
        if self.output_language == 'en':
            system += (
                '\n\nOutput language rule: Write all natural-language prose fields '
                '(one_line_verdict, verdict_summary, horizon, invalidation, bull_case, bear_case, '
                'conflict_resolution, findings[].text, findings[].evidence_label, '
                'counter_evidence[].text, counter_evidence[].evidence_label, missing_data[], '
                'gap_disclosures[], downgrade_reasons[], key_levels[].rationale, '
                'scenarios[].trigger, scenarios[].outcome, sizing_guidance.rationale, '
                'sizing.rationale, and playbook_refs[].note) exclusively in clear, natural English. '
                'Do not output Chinese characters. '
                'Preserve JSON keys, stock tickers, numbers, dates, UUIDs, card_id, content_hash, and enum values verbatim.'
            )
        elif self.output_language == 'zh-TW':
            system += (
                '\n\n輸出語言規範：請全程使用精煉直接的繁體中文（台灣財經用語）撰寫所有自然語言敘述欄位'
                '（one_line_verdict、verdict_summary、horizon、invalidation、bull_case、bear_case、'
                'conflict_resolution、findings[].text、findings[].evidence_label、'
                'counter_evidence[].text、counter_evidence[].evidence_label、missing_data[]、'
                'gap_disclosures[]、downgrade_reasons[]、key_levels[].rationale、'
                'scenarios[].trigger、scenarios[].outcome、sizing_guidance.rationale、'
                'sizing.rationale 與 playbook_refs[].note），並原樣保留 JSON 鍵名、股票代號、數值、日期、UUID、card_id、content_hash 與列舉值。'
            )
        user = render_prompt(card, 'user', prompt_context)
        def execution_key(resolved_model: str) -> str:
            return research_cache_key(
                role=role, card_dump=card.model_dump(mode='json'), system=system, user=user,
                evidence=sorted(self.snapshots[snapshot]),
                model_version=json.dumps([self.model_version, resolved_model]),
                schema_version=self.schema_version, tool_version=self.tool_version)

        cache_key = execution_key('unavailable')
        records = []
        total_input = total_output = 0
        started = monotonic()
        retry_hint = ''
        for attempt in range(1, card.budget.max_attempts_per_node + 1):
            called = []
            denied = False
            tool_count = 0

            async def dispatch(name: str, arguments: dict):
                nonlocal denied, tool_count
                called.append(name)
                # Check before looking up or invoking the actual function.
                if name not in card.tools or name not in self.tools:
                    denied = True
                    raise ToolDenied(f'Tool unavailable for {role}: {name}')
                tool_count += 1
                if tool_count > 100:
                    denied = True
                    raise ToolDenied('Tool-call limit exceeded')
                remaining = card.budget.deadline_seconds - (monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError('Research deadline exceeded')
                return await asyncio.wait_for(self.tools[name](deepcopy(arguments)), remaining)

            error = None
            try:
                remaining = card.budget.deadline_seconds - (monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError('Research deadline exceeded')
                effort = 'medium' if role in ('technical', 'synthesizer') else (
                    'low' if role in ('discovery', 'portfolio') else None
                )
                turn_user = f'{user}\n\n{retry_hint}' if retry_hint else user
                reply = await asyncio.wait_for(self.model(
                    ModelRequest(role, system, turn_user, card.budget.max_output_tokens - total_output,
                                 card.budget.max_input_tokens - total_input,
                                 model=self.selected_model,
                                 reasoning_effort=effort),
                    dispatch), remaining)
                if (type(reply.input_tokens) is not int or type(reply.output_tokens) is not int
                        or reply.input_tokens < 0 or reply.output_tokens < 0):
                    raise ValueError('Model adapter must report nonnegative token counts')
                total_input += reply.input_tokens
                total_output += reply.output_tokens
            except ToolDenied as exc:
                error = str(exc)
                reply = ModelReply({}, 0, 0, 'unavailable')
            except TimeoutError:
                error = 'Research deadline exceeded'
                reply = ModelReply({}, 0, 0, 'unavailable')
            except Exception as exc:
                # Persist only the type (and fixed secret-free reason token for
                # ModelProviderError), never a provider message containing secrets.
                from gabfin.research.model import ModelProviderError
                if isinstance(exc, ModelProviderError):
                    detail = f'{exc.reason}:{exc.status}' if exc.status else exc.reason
                    error = f'Model/tool failure: ModelProviderError({detail})'
                else:
                    error = f'Model/tool failure: {type(exc).__name__}'
                reply = ModelReply({}, 0, 0, 'unavailable')

            cache_key = execution_key(reply.model_version)
            self.last_cache_key = cache_key

            def validate_output(data):
                if error:
                    return error
                errors = sorted(self.validators[role, 'output'].iter_errors(data), key=lambda e: str(e.path))
                if errors:
                    return errors[0].message
                if data['snapshot_id'] != str(snapshot):
                    return 'Output snapshot differs from input snapshot'
                if denied:
                    return 'Forbidden tool attempt'
                if role == 'postmortem':
                    from gabfin.research.wiki import validate_postmortem
                    return validate_postmortem(data, payload['context'])
                return None

            record = self.harness.validate(
                card, snapshot_id=snapshot, tools_called=tuple(called), output=reply.output,
                input_payload=payload, input_tokens=total_input, output_tokens=total_output,
                elapsed_seconds=monotonic() - started, attempts=attempt,
                model_version=reply.model_version, output_validator=validate_output)
            if self.audit_sink is not None:
                # Durable evidence must exist before any successful report escapes.
                await asyncio.to_thread(self.audit_sink, record)
            records.append(record)
            if record.execution_result is ExecutionResult.success:
                return {'status': 'success', 'report': deepcopy(reply.output),
                        'audit': records, 'cache_key': cache_key, 'gaps': {}}
            if error is not None:
                # A failed provider/tool turn may have spent unreported tokens.
                # Retrying it as zero usage could exceed the configured budget.
                break
            if denied or record.execution_result in {ExecutionResult.tool_forbidden, ExecutionResult.budget_exceeded}:
                break
            if total_input >= card.budget.max_input_tokens or total_output >= card.budget.max_output_tokens:
                break
            if record.reasons:
                retry_hint = (
                    '[前次輸出未通過驗證，請修正以下問題並逐字複製快照中真實存在的 36 字元 UUID：'
                    + '; '.join(record.reasons[:3])
                    + ']'
                )
        return {'status': 'invalid', 'report': None, 'audit': records, 'cache_key': cache_key,
                'gaps': {}}

    @staticmethod
    def _gap_for(role: str, payload: Mapping[str, Any]) -> list[str]:
        """Why this role cannot read its evidence, or an empty list."""
        requirements = ROLE_REQUIREMENTS.get(role)
        if not requirements:
            return []
        context = payload.get('context')
        if not isinstance(context, Mapping):
            return []
        named = context.get('gaps')
        if isinstance(named, Mapping) and role in named:
            gaps = named[role]
            if isinstance(gaps, (list, tuple)):
                return [str(item) for item in gaps]
            return [str(gaps)]
        missing = [marker for field, marker in requirements.items()
                   if context.get(field) is None]
        return sorted(set(missing))


def build_postmortem_graph(runtime: ResearchRuntime):
    graph = StateGraph(GraphState)
    async def postmortem(state):
        result = await runtime.run('postmortem', state['payload'])
        return {'reports': {'postmortem': result['report']} if result['report'] else {},
                'status': result['status'], 'audit': result['audit']}
    graph.add_node('postmortem', postmortem)
    graph.add_edge(START, 'postmortem')
    graph.add_edge('postmortem', END)
    return graph.compile()


def build_research_graph(runtime: ResearchRuntime):
    """Native LangGraph Fan-Out / Fan-In research orchestration (Plan B).

    Superstep 1 (Parallel Fan-Out, concurrency cap = 3):
        START -> discovery, technical, portfolio (run concurrently)
    Fan-In Gate (`gate_analysts`):
        Merges analyst outputs/gaps/audit via state reducers and enforces
        fail-closed status when any active analyst is invalid.
    Superstep 2 (`decision_desk` / Chief Trader `synthesizer`):
        Conditionally runs when analysts succeeded and `synthesizer` card is
        configured; produces the single final verdict and machine-readable
        `decision_packet` (`execution_authority='none'`).
    """
    analyst_roles = ('discovery', 'technical', 'portfolio')
    semaphore = asyncio.Semaphore(3)
    graph = StateGraph(GraphState)

    for role in analyst_roles:
        def make_analyst(name: str):
            async def node(state: GraphState):
                async with semaphore:
                    result = await runtime.run(name, state['payload'])
                update: dict[str, Any] = {
                    'audit': list(result.get('audit') or []),
                    'node_statuses': {name: result['status']},
                }
                if result.get('report') is not None:
                    update['reports'] = {name: result['report']}
                if result.get('gaps'):
                    update['gaps'] = dict(result['gaps'])
                return update
            return node
        graph.add_node(role, make_analyst(role))
        graph.add_edge(START, role)

    async def gate_analysts(state: GraphState):
        statuses = state.get('node_statuses') or {}
        reports = state.get('reports') or {}
        if any(statuses.get(r) == 'invalid' for r in analyst_roles):
            return {'status': 'invalid'}
        if reports:
            return {'status': 'success'}
        return {'status': 'gap'}

    def route_after_gate(state: GraphState) -> str:
        if state.get('status') == 'success' and 'synthesizer' in runtime.cards:
            return 'decision_desk'
        return END

    async def decision_desk(state: GraphState):
        payload = state['payload']
        reports = state.get('reports') or {}
        gaps = state.get('gaps') or {}
        ctx = payload.get('context') if isinstance(payload.get('context'), Mapping) else {}
        symbols = ctx.get('symbols') if isinstance(ctx, Mapping) else None
        symbol = symbols[0] if isinstance(symbols, list) and symbols else None

        result = await runtime.run(
            'synthesizer',
            payload,
            analyst_reports=reports,
            analyst_gaps=gaps,
        )
        synthesis_report = result.get('report') if result.get('status') == 'success' else None
        packet = build_decision_packet(
            symbol=symbol,
            snapshot_id=str(payload['snapshot_id']),
            as_of=str(payload['as_of']),
            reports=reports,
            gaps=gaps,
            synthesis=synthesis_report,
        )
        return {
            'audit': list(result.get('audit') or []),
            'synthesis': synthesis_report,
            'decision_packet': packet,
            'status': 'success',
        }

    graph.add_node('gate_analysts', gate_analysts)
    for role in analyst_roles:
        graph.add_edge(role, 'gate_analysts')

    if 'synthesizer' in runtime.cards:
        graph.add_node('decision_desk', decision_desk)
        graph.add_conditional_edges(
            'gate_analysts',
            route_after_gate,
            {'decision_desk': 'decision_desk', END: END},
        )
        graph.add_edge('decision_desk', END)
    else:
        graph.add_edge('gate_analysts', END)

    return graph.compile()

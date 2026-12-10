"""LangGraph orchestration with application-owned tools and validation.

The model adapter receives only rendered prompts and a guarded tool callback.
It must honour max_output_tokens; provider credentials stay in the adapter.

A role that cannot read the evidence it needs is not run. The snapshot
records the gap, and the graph records it too, so the reader sees which
role was skipped and why. The roles that do have their evidence still
run, and their reports are still delivered.
"""
import asyncio
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
from time import monotonic
from typing import Any, TypedDict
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


class GraphState(TypedDict, total=False):
    payload: dict
    reports: dict
    gaps: dict
    audit: list
    status: str


class ResearchRuntime:
    def __init__(self, roles_dir: Path, schema_dir: Path, *, model: Callable,
                 tools: Mapping[str, Callable[[dict], Awaitable[Any]]],
                 snapshot_evidence: Mapping[UUID, frozenset[str]],
                 audit_sink: Callable | None = None,
                 model_version: str = 'unset',
                 schema_version: str | None = None,
                 tool_version: str = '1',
                 output_language: str | None = None):
        self.cards = load_all_role_cards(roles_dir)
        self.model = model
        self.model_version = model_version
        self.tool_version = tool_version
        self.output_language = output_language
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
        for name, card in self.cards.items():
            for kind, ref in [('input', card.inputs), ('output', card.outputs)]:
                doc = documents[Path(ref).name]
                Draft202012Validator.check_schema(doc)
                self.validators[name, kind] = Draft202012Validator(
                    doc, registry=registry, format_checker=FormatChecker())
            # Inline the shared definition so the model sees the full schema.
            schema = deepcopy(documents['postmortem_output.json'] if name == 'postmortem'
                              else documents['common.json']['$defs']['output'])
            schema['properties']['role'] = {'const': name}
            self.output_schemas[name] = schema

    async def run(self, role: str, payload: dict) -> dict:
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
        # Separate role-local context: never pass another model's messages.
        keys = {'discovery': ('observations',), 'technical': ('bars', 'indicators'),
                'portfolio': ('account', 'limits'), 'postmortem': ('outcomes', 'wiki')}[role]
        optional_defaults = {
            'discovery': {'market_breadth': None, 'news_digest': [], 'earnings_alert': None, 'instrument_metadata': None},
            'technical': {'swing_analysis': None, 'volume_profile': None, 'quote': None,
                          'news_digest': [], 'earnings_alert': None,
                          'playbook_cards': [], 'instrument_metadata': None},
            'portfolio': {'market_breadth': None, 'earnings_alert': None, 'playbook_cards': [], 'instrument_metadata': None},
            'postmortem': {},
        }[role]
        from gabfin.research.tools import model_context
        raw_role_context = {key: payload['context'][key] for key in (*keys, *optional_defaults)
                            if key in payload['context']}
        context = model_context(raw_role_context)
        quality = list(payload['data_quality'])
        if role == 'technical' and context != raw_role_context:
            quality.append('model_history_windowed: latest 60 bars; latest 20 indicator points; indicator values computed from full frozen history')
        if role == 'discovery' and context != raw_role_context:
            quality.append('model_history_windowed: latest 40 published macro observations')
        enriched = {
            key: (context[key] if context.get(key) is not None else deepcopy(default))
            for key, default in optional_defaults.items()
        }
        prompt_context = {**context, **enriched, 'snapshot_id': str(snapshot), 'as_of': payload['as_of'],
                          'data_quality': quality}
        for compact_key in ('bars', 'indicators', 'swing_analysis', 'volume_profile', 'quote'):
            if compact_key in prompt_context and prompt_context[compact_key] is not None:
                prompt_context[compact_key] = _compact_prompt_numbers(prompt_context[compact_key])
        if role == 'portfolio' and isinstance(prompt_context.get('account'), Mapping):
            prompt_context['account'] = _sort_positions_by_value(prompt_context['account'])
        system = render_prompt(card, 'system', {
            'tools': card.tools, 'output_schema': json.dumps(self.output_schemas[role])})
        if self.output_language == 'en':
            system += (
                '\n\nOutput language rule: Write all natural-language prose fields '
                '(verdict_summary, horizon, invalidation, findings[].text, findings[].evidence_label, '
                'counter_evidence[].text, counter_evidence[].evidence_label, missing_data[], '
                'gap_disclosures[], and playbook_refs[].note) exclusively in clear, natural English. '
                'Do not output Chinese characters. '
                'Preserve JSON keys, stock tickers, numbers, dates, UUIDs, card_id, content_hash, and enum values verbatim.'
            )
        elif self.output_language == 'zh-TW':
            system += (
                '\n\n輸出語言規範：請全程使用繁體中文（台灣財經用語）撰寫所有自然語言敘述欄位'
                '（verdict_summary、horizon、invalidation、findings[].text、findings[].evidence_label、'
                'counter_evidence[].text、counter_evidence[].evidence_label、missing_data[]、'
                'gap_disclosures[] 與 playbook_refs[].note），並原樣保留 JSON 鍵名、股票代號、數值、日期、UUID、card_id、content_hash 與列舉值。'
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
                reply = await asyncio.wait_for(self.model(
                    ModelRequest(role, system, user, card.budget.max_output_tokens - total_output,
                                 card.budget.max_input_tokens - total_input),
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
                # Persist only the type, never a provider error containing secrets.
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
        return {'status': 'invalid', 'report': None, 'audit': records, 'cache_key': cache_key,
                'gaps': {}}

    @staticmethod
    def _gap_for(role: str, payload: Mapping[str, Any]) -> list[str]:
        """Why this role cannot read its evidence, or an empty list.

        The snapshot names its own gaps, and the snapshot is the
        authority: it was built from the sources that were actually
        available. When the snapshot does not name a gap, the context
        itself is checked, so a snapshot built before this field
        existed is still handled honestly.
        """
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
    """The three research roles, in order, with gaps carried through.

    A role that cannot read its evidence is skipped and the gap is
    recorded. A skipped role does not stop the roles after it, and the
    graph finishes as `success` when at least one role produced a
    report. Only a role that ran and produced nothing usable makes the
    whole run `invalid`.
    """
    graph = StateGraph(GraphState)
    for role in ('discovery', 'technical', 'portfolio'):
        def make_node(name):
            async def node(state):
                result = await runtime.run(name, state['payload'])
                reports = dict(state.get('reports', {}))
                if result['report'] is not None:
                    reports[name] = result['report']
                gaps = dict(state.get('gaps', {}))
                gaps.update(result.get('gaps') or {})
                status = result['status']
                if status == 'gap':
                    # A skipped role leaves the run unfinished, not failed.
                    status = 'success' if reports else 'gap'
                return {'reports': reports, 'gaps': gaps, 'status': status,
                        'audit': [*state.get('audit', []), *result['audit']]}
            return node
        graph.add_node(role, make_node(role))
    graph.add_edge(START, 'discovery')
    for role, next_role in [('discovery', 'technical'), ('technical', 'portfolio')]:
        graph.add_conditional_edges(role, lambda state: state['status'],
                                    {'success': next_role, 'gap': next_role, 'invalid': END})
    graph.add_edge('portfolio', END)
    return graph.compile()

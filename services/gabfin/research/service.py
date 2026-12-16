"""Research entry point: registered snapshots, guarded tools and durable audit.

The service is where a model call actually happens, so it is also where
the budget is enforced. When a budget authority is supplied, every model
turn is paid for out of that budget: the money is held before the
provider is called and settled with the provider's own usage afterwards.
Without an authority the service still runs; it then simply reports no
cost, and says so.
"""
import json
from pathlib import Path
from uuid import UUID

from gabfin.research.nodes import ResearchRuntime, build_research_graph
from gabfin.research.tools import SnapshotTools


class ResearchService:
    def __init__(self, store, *, model, roles_dir: Path, schema_dir: Path,
                 budget=None, budget_model: str | None = None):
        self.store = store
        self.model = model
        self.roles_dir = roles_dir
        self.schema_dir = schema_dir
        self.budget = budget
        # The name the budget prices this model under. A provider
        # adapter knows its own; an injected adapter must be told, or the
        # budget cannot price it and the run is refused.
        self.budget_model = budget_model

    @property
    def default_model(self) -> str | None:
        """The default served model name for this research service."""
        if self.budget_model:
            return self.budget_model
        config = getattr(self.model, 'config', None)
        candidate = getattr(config, 'model', None)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        priced = tuple(getattr(self.budget, 'priced_models', ()) or ())
        return priced[0] if priced else None

    @property
    def available_models(self) -> tuple[str, ...]:
        """Allowlisted selectable models, with the default model first when priced."""
        priced = tuple(getattr(self.budget, 'priced_models', ()) or ())
        default = self.default_model
        if priced:
            if default and default in priced:
                return (default, *(m for m in priced if m != default))
            return priced
        return (default,) if default else ()

    def _reserve_bounds(self, role: str | None) -> tuple[int, int]:
        """Derive per-turn reservation token bounds from the role card budgets."""
        try:
            from gabfin.research.roles import load_all_role_cards
            cards = load_all_role_cards(self.roles_dir)
        except Exception:
            return 20_000, 4_000
        if role is not None and role in cards:
            budget = cards[role].budget
            return budget.max_input_tokens, budget.max_output_tokens
        selected = [cards[name].budget for name in ('discovery', 'technical', 'portfolio')
                    if name in cards]
        if not selected:
            return 20_000, 4_000
        return (max(b.max_input_tokens for b in selected),
                max(b.max_output_tokens for b in selected))

    async def run(self, snapshot_id: UUID, *, role: str | None = None,
                  language: str | None = None, model: str | None = None):
        if model is not None:
            allowed = self.available_models
            if not allowed or model not in allowed:
                raise ValueError('Unknown research model')
        payload = self.store.get_snapshot(snapshot_id)
        payload['snapshot_id'] = str(payload['snapshot_id'])
        payload['as_of'] = payload['as_of'].isoformat()
        from gabfin.research.model import OpenAICompatibleModel
        model_version = 'injected-model'
        if isinstance(self.model, OpenAICompatibleModel):
            # Provider identity matters; credentials must never enter the key.
            model_version = json.dumps([self.model.config.base_url, model or self.model.config.model])
        billing = self._billing_model(snapshot_id, model_name=model, role=role)
        refusal = self._preflight(billing)
        if refusal is not None:
            return self._with_budget(refusal)
        runtime = ResearchRuntime(self.roles_dir, self.schema_dir, model=billing,
            model_version=model_version, tool_version=SnapshotTools.VERSION,
            tools=SnapshotTools(payload['context']).mapping(),
            snapshot_evidence={snapshot_id: self.store.evidence_ids(snapshot_id)},
            audit_sink=self.store.append_check,
            output_language=language,
            selected_model=model)
        try:
            if role == 'postmortem':
                from gabfin.research.nodes import build_postmortem_graph
                result = await build_postmortem_graph(runtime).ainvoke({'payload': payload})
                return self._with_budget({'status':result['status'],'report':result['reports'].get('postmortem'),
                        'audit':result['audit'], 'cache_key':runtime.last_cache_key})
            if role is not None:
                return self._with_budget(await runtime.run(role, payload))
            return self._with_budget(await build_research_graph(runtime).ainvoke({'payload': payload}))
        except Exception as error:
            # A budget refusal is a refusal, not a crash: it is reported
            # with its stable reason so a caller may show it.
            from gabfin.research.budget import ReservationRejected
            if isinstance(error, ReservationRejected):
                return self._with_budget(self._refusal(error))
            raise

    def _preflight(self, billing):
        """Whether a model turn of this size could be paid for.

        The check runs before any work that costs money, so a run that
        cannot be paid for never reaches the provider. It reserves
        nothing: the reservation inside the turn is what makes two
        concurrent callers exclusive.
        """
        if self.budget is None:
            return None
        from gabfin.research.budget import BudgetedModel, ReservationRejected
        if not isinstance(billing, BudgetedModel):
            return None
        try:
            self.budget.check(model=billing.model_name,
                              input_tokens=billing.reserve_input_tokens,
                              output_tokens=billing.reserve_output_tokens)
        except ReservationRejected as error:
            return self._refusal(error)
        return None

    @staticmethod
    def _refusal(error) -> dict:
        """A refused run, in the shape a caller already knows."""
        return {'status': 'invalid', 'report': None, 'audit': [], 'cache_key': '',
                'gaps': {}, 'error': ';'.join(error.reasons),
                'reasons': list(error.reasons)}

    def _billing_model(self, snapshot_id: UUID, *, model_name: str | None = None,
                       role: str | None = None):
        """The model callable, wrapped so every turn is paid for.

        With no budget authority the model is used as it is. With one,
        the call is reserved before the provider is contacted and
        settled with the provider's own usage afterwards.
        """
        if self.budget is None:
            return self.model
        from gabfin.research.budget import BudgetedModel
        name = model_name or self.budget_model
        if name is None:
            config = getattr(self.model, 'config', None)
            candidate = getattr(config, 'model', None)
            if isinstance(candidate, str) and candidate:
                name = candidate
        reserve_in, reserve_out = self._reserve_bounds(role)
        return BudgetedModel(self.model, self.budget, job_id=snapshot_id,
                              model_name=name,
                              reserve_input_tokens=reserve_in,
                              reserve_output_tokens=reserve_out)

    def _with_budget(self, result: dict) -> dict:
        """Attach the budget's own report to a run's result.

        The report says what was spent, what is still held and whether
        the cost is known. It never claims a controlled cost when an
        outstanding hold means the real cost is not yet known.
        """
        if self.budget is None:
            result.setdefault('budget', None)
            return result
        result['budget'] = self.budget.report()
        return result


def configured_service(store, *, roles_dir: Path, schema_dir: Path, budget=None):
    """Explicit provider selection; an absent configuration never yields a fake report."""
    from gabfin.research.model import OpenAICompatibleModel, load_model_config
    return ResearchService(store, model=OpenAICompatibleModel(load_model_config()),
                           roles_dir=roles_dir, schema_dir=schema_dir, budget=budget)

"""Read-only tools bound to one frozen research snapshot."""
from copy import deepcopy


MAX_MODEL_OBSERVATIONS = 60
MAX_MODEL_BARS = 120
MAX_MODEL_INDICATOR_POINTS = 40
MAX_MODEL_NEWS = 15
MAX_MODEL_PLAYBOOKS = 12

MAX_TOOL_BARS = 10
MAX_TOOL_INDICATOR_POINTS = 1
_REDUNDANT_TOOL_INDICATOR_KEYS = frozenset({'timeframe', 'source_coverage', 'indicator'})


def model_context(context: dict) -> dict:
    """A bounded read view; full source history stays in the frozen snapshot.

    Indicator values have already been computed over that full history.
    Prompts use this view directly while SnapshotTools applies a tighter
    per-tool slice so multi-round tool calls stay within token budgets.
    """
    view = deepcopy(context)
    if isinstance(view.get('observations'), list):
        view['observations'] = view['observations'][-MAX_MODEL_OBSERVATIONS:]
    if isinstance(view.get('bars'), list):
        view['bars'] = view['bars'][-MAX_MODEL_BARS:]
    for indicator in view.get('indicators', ()):
        if isinstance(indicator.get('points'), list):
            indicator['points'] = indicator['points'][-MAX_MODEL_INDICATOR_POINTS:]
    if isinstance(view.get('news_digest'), list):
        view['news_digest'] = view['news_digest'][-MAX_MODEL_NEWS:]
    news_context = view.get('news_context')
    if isinstance(news_context, dict) and isinstance(news_context.get('articles'), list):
        news_context['articles'] = news_context['articles'][-MAX_MODEL_NEWS:]
    if isinstance(view.get('playbook_cards'), list):
        view['playbook_cards'] = view['playbook_cards'][:MAX_MODEL_PLAYBOOKS]
    return view


def tool_context(context: dict) -> dict:
    """Tighter bounded view for tool responses so tool rounds fit token budgets."""
    view = model_context(context)
    if isinstance(view.get('bars'), list):
        view['bars'] = view['bars'][-MAX_TOOL_BARS:]
    for indicator in view.get('indicators', ()):
        if not isinstance(indicator, dict):
            continue
        for key in _REDUNDANT_TOOL_INDICATOR_KEYS:
            indicator.pop(key, None)
        if isinstance(indicator.get('points'), list):
            points = indicator['points'][-MAX_TOOL_INDICATOR_POINTS:]
            for point in points:
                if isinstance(point, dict):
                    point.pop('computed_at', None)
            indicator['points'] = points
    return view


class SnapshotTools:
    """No model arguments can select another account, path, symbol or snapshot."""

    # Bump when tool argument or result semantics change.
    VERSION = 'snapshot-tools-v6'

    FIELDS = {
        'resolve_symbols': 'symbols', 'read_observations': 'observations',
        'read_massive_snapshot': 'massive_snapshot', 'read_bars': 'bars',
        'compute_indicators': 'indicators', 'read_quote_snapshot': 'quote',
        'read_account': 'account', 'read_risk_limits': 'limits',
        'read_outcomes': 'outcomes', 'read_wiki': 'wiki',
        'read_gaps': 'gaps',
        'read_swing_analysis': 'swing_analysis', 'read_news_context': 'news_context',
        'read_market_breadth': 'market_breadth', 'read_playbooks': 'playbook_cards',
    }

    def __init__(self, context: dict):
        self._context = tool_context(context)

    def mapping(self):
        def bind(field):
            async def read(arguments):
                if not isinstance(arguments, dict) or arguments:
                    raise ValueError('Snapshot tools accept only an empty argument object')
                if field not in self._context:
                    raise ValueError('Snapshot data unavailable')
                return deepcopy(self._context[field])
            return read
        return {name: bind(field) for name, field in self.FIELDS.items()}

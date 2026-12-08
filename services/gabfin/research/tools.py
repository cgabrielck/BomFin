"""Read-only tools bound to one frozen research snapshot."""
from copy import deepcopy


def model_context(context: dict) -> dict:
    """A bounded read view; full source history stays in the frozen snapshot.

    Indicator values have already been computed over that full history.
    Prompts and tool responses must use this same view to avoid resending
    hundreds of bars and thousands of indicator points on every tool turn.
    """
    view = deepcopy(context)
    if isinstance(view.get('observations'), list):
        view['observations'] = view['observations'][-12:]
    if isinstance(view.get('bars'), list):
        view['bars'] = view['bars'][-10:]
    for indicator in view.get('indicators', ()):
        if isinstance(indicator.get('points'), list):
            indicator['points'] = indicator['points'][-1:]
    return view


class SnapshotTools:
    """No model arguments can select another account, path, symbol or snapshot."""

    # Bump when tool argument or result semantics change.
    VERSION = 'snapshot-tools-v3'

    FIELDS = {
        'resolve_symbols': 'symbols', 'read_observations': 'observations',
        'read_massive_snapshot': 'massive_snapshot', 'read_bars': 'bars',
        'compute_indicators': 'indicators', 'read_quote_snapshot': 'quote',
        'read_account': 'account', 'read_risk_limits': 'limits',
        'read_outcomes': 'outcomes', 'read_wiki': 'wiki',
        'read_gaps': 'gaps',
    }

    def __init__(self, context: dict):
        self._context = model_context(context)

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

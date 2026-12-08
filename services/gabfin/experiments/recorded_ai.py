"""A recorded AI decision source: replay a past model's answers offline.

The comparison must be reproducible from what was actually observed, and it
must never spend money while it is being reproduced. This module turns a
recorded decision log into an :class:`~gabfin.experiments.comparison.AiSignalModel`
that replays those answers.

A recording is a list of ``{"day": "<iso date>", "side": "long"|"short"|"flat"}``
entries, one per decision bar. The replay is causal by construction: a
recording may only contain a decision for a bar it was shown, and the
comparator only ever hands the model a prefix of the frozen dataset.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path

from gabfin.experiments.comparison import AiContext, AiDecision

#: The sides the daily kernel understands. A recording may not contain others.
SIDES = frozenset({'long', 'short', 'flat'})


@dataclass(frozen=True)
class RecordedDecision:
    """One recorded answer, keyed by the bar it was made from."""

    day: date
    side: str
    reason: str = ''


class RecordedAiModel:
    """Replay recorded AI decisions. It never calls a provider.

    `version` is part of the comparison's identity: two recordings of the same
    answers under different names are different evidence.
    """

    def __init__(self, decisions, *, version: str):
        if not isinstance(version, str) or not version.strip():
            raise ValueError('A recorded AI model needs a version')
        self.version = version.strip()
        self._decisions = {}
        for decision in decisions:
            if not isinstance(decision, RecordedDecision):
                raise ValueError('A recorded decision must be a RecordedDecision')
            if decision.side not in SIDES:
                raise ValueError('A recorded decision has an unknown side')
            if decision.day in self._decisions:
                raise ValueError('A recording may hold one decision per bar')
            self._decisions[decision.day] = decision

    def decide(self, context: AiContext) -> AiDecision:
        recorded = self._decisions.get(context.decision_day)
        if recorded is None:
            # No answer was recorded for this bar. The arm holds flat rather
            # than inventing a decision.
            return AiDecision(side='flat', reason='not_recorded')
        return AiDecision(side=recorded.side, reason=recorded.reason,
                          available_at=context.decision_day)


def load_recorded_ai_model(path: Path | str, *, version: str | None = None) -> RecordedAiModel:
    """Read a recorded decision log and return the model that replays it.

    The file is the only source of a recorded answer. A file that cannot be
    read, or that holds an unusable entry, is refused: a comparison may not
    run on a half-read recording.
    """
    target = Path(path)
    try:
        document = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('The recorded AI log could not be read') from error
    if not isinstance(document, dict):
        raise ValueError('The recorded AI log must be a JSON object')
    allowed = {'version', 'decisions'}
    if set(document) - allowed:
        raise ValueError('The recorded AI log has unknown fields')
    entries = document.get('decisions')
    if not isinstance(entries, list) or not entries:
        raise ValueError('The recorded AI log holds no decisions')
    decisions = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {'day', 'side', 'reason'}:
            raise ValueError('A recorded decision entry is malformed')
        day = entry.get('day')
        if not isinstance(day, str):
            raise ValueError('A recorded decision needs an ISO day')
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            raise ValueError('A recorded decision needs an ISO day') from None
        side = entry.get('side')
        if not isinstance(side, str) or side not in SIDES:
            raise ValueError('A recorded decision has an unknown side')
        reason = entry.get('reason', '')
        if not isinstance(reason, str) or len(reason) > 512:
            raise ValueError('A recorded decision reason is not usable')
        decisions.append(RecordedDecision(parsed, side, reason))
    resolved = version or document.get('version')
    if not isinstance(resolved, str) or not resolved.strip():
        raise ValueError('The recorded AI log needs a version')
    return RecordedAiModel(decisions, version=resolved)

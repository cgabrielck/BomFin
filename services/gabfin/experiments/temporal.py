"""Immutable point-in-time observations, including late receipts and revisions.

This selector does not invent historical coverage or attach unarchived news to
price-only baseline strategies. Both effective and available times must qualify.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence


@dataclass(frozen=True)
class Observation:
    key: str
    revision: str
    event_at: datetime
    available_at: datetime
    value: str

    def __post_init__(self):
        if any(t.tzinfo is None or t.utcoffset() is None for t in (self.event_at, self.available_at)):
            raise ValueError('Observation timestamps must be aware')
        if not self.key or not self.revision:
            raise ValueError('Observation identity is required')


def as_of(observations: Sequence[Observation], cutoff: datetime) -> tuple[Observation, ...]:
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError('Cutoff must be aware')
    selected = {}
    for item in observations:
        if item.available_at > cutoff or item.event_at > cutoff:
            continue
        previous = selected.get(item.key)
        if previous and previous.available_at == item.available_at and previous != item:
            raise ValueError('Observation revisions are ambiguous at the same availability time')
        if previous is None or item.available_at > previous.available_at:
            selected[item.key] = item
    return tuple(selected[key] for key in sorted(selected))

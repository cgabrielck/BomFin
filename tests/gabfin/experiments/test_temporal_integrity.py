"""News, filing revisions and universe membership must respect availability time."""
from datetime import UTC, datetime, timedelta

import pytest

from gabfin.experiments.temporal import Observation, as_of


def test_future_news_filings_and_membership_never_change_past_view():
    cutoff = datetime(2026, 1, 5, 21, tzinfo=UTC)
    initial = Observation('filing:revenue', 'r1', cutoff-timedelta(days=2),
                          cutoff-timedelta(days=1), '100')
    news = Observation('news:1', 'r1', cutoff-timedelta(hours=1), cutoff+timedelta(days=1), 'news')
    restated = Observation('filing:revenue', 'r2', cutoff-timedelta(days=2),
                           cutoff+timedelta(days=10), '90')
    universe = Observation('universe:AAPL', 'r1', cutoff+timedelta(days=1),
                           cutoff+timedelta(days=1), 'excluded')
    assert as_of([initial, news, restated, universe], cutoff) == (initial,)
    assert as_of([initial, restated], cutoff+timedelta(days=11)) == (restated,)
    assert initial.value == '100'


def test_all_times_are_aware_and_revision_identity_is_unambiguous():
    cutoff = datetime(2026, 1, 5, tzinfo=UTC)
    with pytest.raises(ValueError, match='aware'):
        Observation('news', '1', cutoff.replace(tzinfo=None), cutoff, 'x')
    a = Observation('filing', '1', cutoff, cutoff, '100')
    b = Observation('filing', '2', cutoff, cutoff, '90')
    with pytest.raises(ValueError, match='ambiguous'):
        as_of([a, b], cutoff)


def test_event_effective_date_and_late_receipt_both_apply():
    cutoff = datetime(2026, 1, 5, tzinfo=UTC)
    future_effective = Observation('universe:AAPL', '1', cutoff+timedelta(days=1), cutoff, 'removed')
    assert as_of([future_effective], cutoff) == ()

from datetime import date
from decimal import Decimal

import pytest

from gabfin.strategies.options_coverage import CoverageContract, coverage


def test_contract_session_coverage_counts_missing_pairs_and_expiry():
    days = (date(2026, 11, 25), date(2026, 11, 27), date(2026, 11, 30))
    contracts = (CoverageContract('A', days[0], days[-1]),
                 CoverageContract('B', days[0], days[1]))
    report = coverage(contracts, {'A': set(days), 'B': {days[0]}},
                      start=days[0], end=days[-1], sessions=days)
    assert report.total_days == 5
    assert report.days_with_quote == 4
    assert report.missing_ratio == Decimal('.2')


def test_empty_denominator_is_unknown_not_perfect_coverage():
    report = coverage([], {}, start=date(2026, 1, 1), end=date(2026, 1, 2), sessions=())
    assert report.total_days == 0
    assert report.missing_ratio is None


def test_duplicate_contracts_do_not_inflate_coverage():
    day = date(2026, 11, 25)
    with pytest.raises(ValueError):
        coverage([CoverageContract('A', day, day)] * 2, {}, start=day, end=day, sessions=(day,))

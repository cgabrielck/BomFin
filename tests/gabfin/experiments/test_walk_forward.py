"""S07 walk-forward splits: purge removes label-overlap, embargo separates tests."""
import pytest

from gabfin.experiments.splits import walk_forward_splits


def test_train_ends_before_test_minus_label_horizon():
    splits = list(walk_forward_splits(n=20, train_len=5, test_len=3, horizon=2, embargo=1))
    assert splits, "expected at least one window"
    for train, test in splits:
        assert max(train) < min(test) - 2
        assert set(train).isdisjoint(test)


def test_embargo_separates_consecutive_test_windows():
    splits = list(walk_forward_splits(n=20, train_len=5, test_len=3, horizon=2, embargo=1))
    tests = [list(test) for _, test in splits]
    for prev, nxt in zip(tests, tests[1:]):
        assert min(nxt) - max(prev) - 1 == 1  # exactly one embargo bar between windows


def test_no_window_extends_past_data():
    for train, test in walk_forward_splits(n=20, train_len=5, test_len=3, horizon=2, embargo=1):
        assert max(test) < 20 and min(train) >= 0


def test_rejects_negative_parameters():
    with pytest.raises(ValueError):
        list(walk_forward_splits(n=10, train_len=-1, test_len=2, horizon=0, embargo=0))

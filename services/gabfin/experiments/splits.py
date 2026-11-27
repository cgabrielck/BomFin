"""Walk-forward splits with purge and embargo.

- purge: drop train bars whose label horizon reaches into the test window.
- embargo: leave `embargo` bars between one test window and the next train window.
"""
from __future__ import annotations

from typing import Iterator


def walk_forward_splits(*, n: int, train_len: int, test_len: int,
                        horizon: int, embargo: int) -> Iterator[tuple[range, range]]:
    if min(n, train_len, test_len) < 0 or horizon < 0 or embargo < 0:
        raise ValueError("split parameters must be non-negative")
    if test_len == 0:
        raise ValueError("test_len must be positive")
    start = 0
    while True:
        train_end = start + train_len          # exclusive
        test_start = train_end + horizon        # purge: label horizon gap
        test_end = test_start + test_len        # exclusive
        if test_end > n:
            return
        yield range(start, train_end), range(test_start, test_end)
        start = test_end + embargo              # next window begins after embargo

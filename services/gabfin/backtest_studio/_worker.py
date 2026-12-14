"""Execute a backtest job already claimed by the queue supervisor."""
from __future__ import annotations

import argparse
from pathlib import Path

from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--pit-root', required=True, type=Path)
    parser.add_argument('--ledger', required=True, type=Path)
    parser.add_argument('--job-id', required=True)
    args = parser.parse_args()

    job = read_job_readonly(args.db, args.job_id)
    if job is None or job['status'] != 'running':
        return 1
    queue = BacktestJobQueue(
        args.db, background=False, pit_root=args.pit_root, ledger_path=args.ledger, isolate_worker=False,
    )
    queue._execute(job)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

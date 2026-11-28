"""Archived tape -> trials -> persistent freeze -> holdout -> JSON report."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
import json
import os
import subprocess
import sys

from gabfin.storage.tape import new_series, write_partitions, build_manifest
from gabfin.storage.manifest import write_manifest


def test_offline_cli_produces_report_and_rejects_second_holdout(tmp_path):
    series = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='synthetic',
                        venue_coverage='US', adjustment='raw', retention='full_history')
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [dict(event_at=start+timedelta(days=i), open=D(100+i), close=D(100+i),
                 high=D(101+i), low=D(99+i)) for i in range(60)]
    written = write_partitions(tmp_path, series, rows, now=start+timedelta(days=70))
    manifest = tmp_path / 'manifest.json'
    write_manifest(manifest, build_manifest(written.series, list(written.partitions),
                                           written_at=start+timedelta(days=70)))
    output = tmp_path / 'report.json'
    command = [sys.executable, '-m', 'gabfin.experiments', '--root', str(tmp_path),
               '--manifest', str(manifest), '--database', str(tmp_path/'audit.sqlite'),
               '--output', str(output), '--train-end', '20', '--validation-end', '40',
               '--horizon', '2', '--embargo', '2', '--window', '3', '--holding-bars', '2',
               '--session', 'REGULAR', '--final']
    first = subprocess.run(command, capture_output=True, text=True, env=os.environ.copy())
    assert first.returncode == 0, first.stderr
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['final']['label'] == 'backtest'
    assert report['final']['engine_version'] == 'daily-kernel-v1'
    assert report['final']['benchmark']['status'] == 'unavailable_no_archived_SPY'
    assert report['final']['ledger_reconciliation_error'] == '0.00' or D(report['final']['ledger_reconciliation_error']) == 0
    second = subprocess.run(command, capture_output=True, text=True, env=os.environ.copy())
    assert second.returncode != 0
    assert json.loads(output.read_text(encoding='utf-8')) == report

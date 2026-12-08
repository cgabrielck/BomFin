"""The explicit acquisition tool stays bounded and never overwrites evidence."""
from datetime import datetime, timezone
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / 'scripts' / 'archive-s07-live.py'


def test_archive_uses_single_client_and_two_fixed_symbols(tmp_path, monkeypatch, capsys):
    module = runpy.run_path(str(SCRIPT))
    main = module['main']
    env = main.__globals__
    stamp = datetime(2025, 1, 2, tzinfo=timezone.utc)
    stored = []
    client = SimpleNamespace(stats={'requests': 2, 'rate_limited': 0})
    monkeypatch.setitem(env, 'load_config', lambda: object())
    monkeypatch.setitem(env, 'MassiveRestClient', lambda config: client)
    class History:
        def __init__(self, received):
            assert received is client
        def store(self, root, symbol, **kwargs):
            stored.append((symbol, kwargs))
            return SimpleNamespace(series=SimpleNamespace(row_count=100, coverage_start=stamp,
                coverage_end=stamp, source='massive', adjustment='adjusted', venue_coverage='unknown'))
    monkeypatch.setitem(env, 'MassiveHistory', History)
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), '--root', str(tmp_path),
                                    '--start', '2025-01-02', '--end', '2025-11-25'])
    assert main() == 0
    assert [item[0] for item in stored] == ['AAPL', 'SPY']
    output = capsys.readouterr().out
    assert 'api_key' not in output.lower()
    assert 'unknown' in output


@pytest.mark.parametrize('start,end', [('2020-01-01', '2025-01-01'),
                                       ('2025-01-02', '2025-01-01'),
                                       ('2099-01-01', '2099-01-02')])
def test_invalid_window_never_calls_provider(tmp_path, monkeypatch, start, end):
    main = runpy.run_path(str(SCRIPT))['main']
    def unexpected():
        pytest.fail('Provider configuration must not be loaded')
    monkeypatch.setitem(main.__globals__, 'load_config', unexpected)
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), '--root', str(tmp_path),
                                    '--start', start, '--end', end])
    with pytest.raises(ValueError):
        main()


def test_existing_archive_is_not_overwritten(tmp_path, monkeypatch):
    main = runpy.run_path(str(SCRIPT))['main']
    manifest = tmp_path/'equity'/'SPY'/'1day'/'manifest.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text('original evidence', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), '--root', str(tmp_path),
                                    '--start', '2025-01-02', '--end', '2025-11-25'])
    with pytest.raises(ValueError, match='already exists'):
        main()
    assert manifest.read_text(encoding='utf-8') == 'original evidence'

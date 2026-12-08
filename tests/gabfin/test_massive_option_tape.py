from datetime import date, datetime, timezone
from gabfin.contracts.market import Timeframe
from gabfin.providers.massive.history import MassiveHistory
from gabfin.storage.tape import read_rows, series_directory


def test_option_history_roundtrips_with_windows_safe_contract_identity(tmp_path):
    class Client:
        def results(self, path):
            assert 'O%3ASPY261218C00650000' in path
            return iter([{'o':2,'h':3,'l':1,'c':2.5,'v':4,'t':1796083200000}])
    manifest = MassiveHistory(Client()).store(tmp_path, 'O:SPY261218C00650000',
        timeframe=Timeframe(count=1,unit='trading_day'),start=date(2026,12,1),end=date(2026,12,1),
        now=datetime(2026,12,2,tzinfo=timezone.utc))
    assert manifest.series.asset_class == 'option'
    assert manifest.series.symbol == 'O:SPY261218C00650000'
    assert ':' not in str(series_directory(tmp_path,manifest.series).relative_to(tmp_path))
    assert len(read_rows(tmp_path,manifest.series,manifest=manifest)) == 1

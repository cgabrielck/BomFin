"""Legacy snapshots are quarantined evidence, never executable OMS fills."""
import json
import sqlite3
import pytest


def snapshot(tmp_path,**changes):
    data={'schema_version':'1.0','source':'legacy-paper-export','records':[
        {'source_id':'old-1','kind':'order','provenance':'broker_paper','status':'UNKNOWN',
         'occurred_at':'2026-11-20T09:30:00-05:00','currency':'HKD','quantity':'2.50'}]}
    data.update(changes)
    path=tmp_path/'export.json';path.write_text(json.dumps(data),encoding='utf-8')
    return path


def test_default_dry_run_preserves_source_and_creates_no_database(tmp_path):
    from gabfin.storage.import_legacy import import_legacy
    path=snapshot(tmp_path);before=path.read_bytes();target=tmp_path/'archive.sqlite'
    report=import_legacy(path,database=target)
    assert report.dry_run and report.row_count==1 and report.quantities=={'order:HKD':'2.50'}
    assert len(report.sha256)==64 and not target.exists() and path.read_bytes()==before


def test_repeat_import_is_idempotent_and_preserves_unknown_time_currency(tmp_path):
    from gabfin.storage.import_legacy import import_legacy
    path=snapshot(tmp_path);target=tmp_path/'archive.sqlite'
    assert import_legacy(path,database=target,dry_run=False).inserted==1
    assert import_legacy(path,database=target,dry_run=False).inserted==0
    with sqlite3.connect(target) as db:
        row=json.loads(db.execute('SELECT payload FROM legacy_evidence').fetchone()[0])
        assert row['status']=='UNKNOWN' and row['currency']=='HKD'
        assert row['occurred_at']=='2026-11-20T09:30:00-05:00'
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE name='oms_orders'").fetchone()[0]==0


@pytest.mark.parametrize('provenance',['seed','shadow','synthetic','unknown'])
def test_non_broker_records_are_retained_without_becoming_paper_fills(tmp_path,provenance):
    from gabfin.storage.import_legacy import import_legacy
    path=snapshot(tmp_path);data=json.loads(path.read_text());data['records'][0].update(kind='fill',provenance=provenance)
    path.write_text(json.dumps(data))
    report=import_legacy(path)
    assert report.paper_fill_count==0 and report.row_count==1


def test_changed_source_identity_aborts_whole_import(tmp_path):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    path=snapshot(tmp_path);target=tmp_path/'archive.sqlite'
    import_legacy(path,database=target,dry_run=False)
    data=json.loads(path.read_text());data['records'][0]['quantity']='3'
    path.write_text(json.dumps(data))
    with pytest.raises(ImportRejected,match='source_identity_conflict'):
        import_legacy(path,database=target,dry_run=False)
    with sqlite3.connect(target) as db:
        assert json.loads(db.execute('SELECT payload FROM legacy_evidence').fetchone()[0])['quantity']=='2.50'


def test_conflict_rolls_back_preceding_new_rows(tmp_path):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    path=snapshot(tmp_path);target=tmp_path/'archive.sqlite'
    import_legacy(path,database=target,dry_run=False)
    data=json.loads(path.read_text());original=data['records'][0]
    data['records']=[dict(original,source_id='new-2'),dict(original,quantity='99')]
    path.write_text(json.dumps(data))
    with pytest.raises(ImportRejected,match='source_identity_conflict'):
        import_legacy(path,database=target,dry_run=False)
    with sqlite3.connect(target) as db:
        assert db.execute('SELECT count(*) FROM legacy_evidence').fetchone()[0]==1


def test_import_refuses_existing_operational_database(tmp_path):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    target=tmp_path/'ledger.sqlite'
    with sqlite3.connect(target) as db:db.execute('CREATE TABLE oms_orders(id TEXT)')
    with pytest.raises(ImportRejected,match='dedicated_archive_required'):
        import_legacy(snapshot(tmp_path),database=target,dry_run=False)
    with sqlite3.connect(target) as db:
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='legacy_evidence'").fetchall()


@pytest.mark.parametrize('field,value',[
    ('quantity','NaN'),('quantity','-1'),('quantity','1e999999'),
    ('occurred_at','2026-11-20T09:30:00'),('currency','usd'),('provenance','live'),
])
def test_invalid_record_reports_index_and_never_writes(tmp_path,field,value):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    path=snapshot(tmp_path);data=json.loads(path.read_text());data['records'][0][field]=value
    path.write_text(json.dumps(data));target=tmp_path/'archive.sqlite'
    with pytest.raises(ImportRejected,match='invalid_record index 0'):
        import_legacy(path,database=target,dry_run=False)
    assert not target.exists()


def test_quantity_totals_do_not_round_long_decimal_source_values(tmp_path):
    from gabfin.storage.import_legacy import import_legacy
    path=snapshot(tmp_path);data=json.loads(path.read_text())
    data['records'][0]['quantity']='123456789012345678901234567890.12345'
    path.write_text(json.dumps(data))
    assert import_legacy(path).quantities=={'order:HKD':'123456789012345678901234567890.12345'}


def test_duplicate_json_keys_are_rejected(tmp_path):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    path=tmp_path/'duplicate.json';path.write_text('{"source":"a","source":"b"}')
    with pytest.raises(ImportRejected,match='duplicate_json_key'):import_legacy(path)


def test_corrupt_json_reports_location_without_creating_target(tmp_path):
    from gabfin.storage.import_legacy import import_legacy,ImportRejected
    path=tmp_path/'broken.json';path.write_text('{\n invalid')
    with pytest.raises(ImportRejected,match='line 2 column 2'):
        import_legacy(path,database=tmp_path/'archive.sqlite',dry_run=False)
    assert not (tmp_path/'archive.sqlite').exists()

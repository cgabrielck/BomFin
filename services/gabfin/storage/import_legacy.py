"""Import explicit operator-normalized snapshots into an evidence-only archive.

No discovery, broker access, execution authorization or OMS writes. The source
label is an operator assertion, not independently verified broker evidence.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal,InvalidOperation,localcontext
import hashlib
import json
from pathlib import Path
import sqlite3


class ImportRejected(ValueError):
    pass


@dataclass(frozen=True)
class ImportReport:
    dry_run: bool
    sha256: str
    row_count: int
    quantities: dict[str,str]
    paper_fill_count: int
    inserted: int


def _object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ImportRejected('duplicate_json_key')
        result[key]=value
    return result


def import_legacy(snapshot, dry_run=True, *, database=None) -> ImportReport:
    """Validate a normalized JSON export; apply only to an empty/evidence archive."""
    if type(dry_run) is not bool:raise ImportRejected('invalid_dry_run')
    path=Path(snapshot)
    if path.stat().st_size>32*1024*1024:raise ImportRejected('snapshot_too_large')
    raw=path.read_bytes()
    try:
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=_object,
            parse_constant=lambda _:(_ for _ in ()).throw(ImportRejected('invalid_number')))
    except json.JSONDecodeError as error:
        raise ImportRejected(f'invalid_json line {error.lineno} column {error.colno}') from None
    except UnicodeDecodeError:
        raise ImportRejected('invalid_utf8') from None
    if (not isinstance(data,dict) or set(data)!={'schema_version','source','records'}
            or data['schema_version']!='1.0' or not isinstance(data['source'],str)
            or not data['source'].strip() or len(data['source'])>200
            or not isinstance(data['records'],list)):
        raise ImportRejected('invalid_snapshot')
    rows=[];seen=set();totals={};fills=0
    fields={'source_id','kind','provenance','status','occurred_at','currency','quantity'}
    for index,row in enumerate(data['records']):
        try:
            if not isinstance(row,dict) or set(row)!=fields:raise ValueError()
            if any(not isinstance(v,str) or not v or len(v)>500 for v in row.values()):raise ValueError()
            if row['kind'] not in ('order','fill'):raise ValueError()
            if row['provenance'] not in ('broker_paper','seed','shadow','synthetic','unknown'):raise ValueError()
            if len(row['currency'])!=3 or not row['currency'].isascii() or not row['currency'].isupper() or not row['currency'].isalpha():raise ValueError()
            moment=datetime.fromisoformat(row['occurred_at'].replace('Z','+00:00'))
            quantity=Decimal(row['quantity'])
            if moment.utcoffset() is None or not quantity.is_finite() or quantity<0 or abs(quantity.adjusted())>100:raise ValueError()
            if row['source_id'] in seen:raise ValueError()
        except (ValueError,TypeError,InvalidOperation):
            raise ImportRejected(f'invalid_record index {index}') from None
        seen.add(row['source_id'])
        key=f"{row['kind']}:{row['currency']}"
        # Inputs are bounded to 500 characters and 32 MiB total; this precision
        # covers their aligned coefficients plus the maximum row-count carry.
        with localcontext() as arithmetic:
            arithmetic.prec=1200
            totals[key]=totals.get(key,Decimal(0))+quantity
        fills+=int(row['kind']=='fill' and row['provenance']=='broker_paper')
        rows.append((data['source'],row['source_id'],json.dumps(row,sort_keys=True,separators=(',',':'))))
    inserted=0
    if not dry_run:
        if database is None:raise ImportRejected('archive_required')
        target=Path(database)
        if target.resolve()==path.resolve():raise ImportRejected('source_is_target')
        with sqlite3.connect(target,timeout=5) as db:
            db.execute('BEGIN IMMEDIATE')
            names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if names-{'legacy_evidence'}:raise ImportRejected('dedicated_archive_required')
            db.execute('CREATE TABLE IF NOT EXISTS legacy_evidence(source TEXT NOT NULL, source_id TEXT NOT NULL, payload TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL, PRIMARY KEY(source,source_id))')
            digest=hashlib.sha256(raw).hexdigest()
            for source,identifier,payload in rows:
                prior=db.execute('SELECT payload FROM legacy_evidence WHERE source=? AND source_id=?',(source,identifier)).fetchone()
                if prior:
                    if prior[0]!=payload:raise ImportRejected('source_identity_conflict')
                    continue
                db.execute('INSERT INTO legacy_evidence VALUES(?,?,?,?)',(source,identifier,payload,digest))
                inserted+=1
    return ImportReport(dry_run,hashlib.sha256(raw).hexdigest(),len(rows),
        {key:str(value) for key,value in totals.items()},fills,inserted)

"""Append-only, owner-scoped learning projections; no execution authority."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid5, NAMESPACE_URL

from gabfin.contracts.research import EvidenceItem


def _text(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _moment(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('Aware Wiki cutoff required')
    return value.astimezone(timezone.utc).isoformat()


class WikiStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS wiki_versions(
                    version_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account TEXT NOT NULL,
                    topic TEXT NOT NULL, available_at TEXT NOT NULL, document TEXT NOT NULL,
                    digest TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                    UNIQUE(owner,account,idempotency_key));
                CREATE INDEX IF NOT EXISTS wiki_scope ON wiki_versions(owner,account,available_at);
                CREATE TRIGGER IF NOT EXISTS wiki_no_update BEFORE UPDATE ON wiki_versions
                    BEGIN SELECT RAISE(ABORT,'immutable wiki version'); END;
                CREATE TRIGGER IF NOT EXISTS wiki_no_delete BEFORE DELETE ON wiki_versions
                    BEGIN SELECT RAISE(ABORT,'immutable wiki version'); END;
            ''')

    def append(self, *, owner, account, page, available_at, idempotency_key):
        owner = str(UUID(str(owner)))
        if not account or not idempotency_key or len(idempotency_key) > 256:
            raise ValueError('Wiki scope and idempotency required')
        if set(page) != {'topic','claim','supporting','counter','versions'}:
            raise ValueError('Invalid Wiki page fields')
        if not isinstance(page['topic'], str) or not 1 <= len(page['topic']) <= 100:
            raise ValueError('Bounded Wiki topic required')
        if not isinstance(page['claim'], str) or not 1 <= len(page['claim']) <= 16000:
            raise ValueError('Bounded Wiki claim required')
        for field in ('supporting','counter'):
            if not isinstance(page[field], list) or len(page[field]) > 100:
                raise ValueError('Bounded evidence references required')
            for identifier in page[field]:
                UUID(identifier)
        if not page['supporting'] or not isinstance(page['versions'], dict):
            raise ValueError('Provenance required')
        document = _text(page)
        if len(document.encode()) > 32768:
            raise ValueError('Wiki page too large')
        digest = sha256(document.encode()).hexdigest()
        at = _moment(available_at)
        version = str(uuid5(NAMESPACE_URL, _text([owner,account,idempotency_key])))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT digest FROM wiki_versions WHERE version_id=?',(version,)).fetchone()
            if existing:
                if existing[0] != digest:
                    raise ValueError('Wiki idempotency conflict')
                return version
            db.execute('INSERT INTO wiki_versions VALUES(?,?,?,?,?,?,?,?)',
                (version,owner,account,page['topic'],at,document,digest,idempotency_key))
        return version

    def retrieve(self, *, owner, account, as_of, limit=20, topic=None):
        owner = str(UUID(str(owner)))
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Bounded Wiki retrieval required')
        query = 'SELECT version_id,available_at,document,digest FROM wiki_versions WHERE owner=? AND account=? AND available_at<=?'
        params = [owner,account,_moment(as_of)]
        if topic is not None:
            query += ' AND topic=?'
            params.append(topic)
        query += ' ORDER BY available_at DESC,version_id LIMIT ?'
        params.append(limit)
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(query,params).fetchall()
        result = []
        size = 0
        for version,at,document,digest in rows:
            if sha256(document.encode()).hexdigest() != digest:
                raise ValueError('Wiki content hash mismatch')
            size += len(document.encode())
            if size > 65536:
                break
            result.append({'version_id':version,'available_at':at,'content_hash':digest,
                           'page':json.loads(document)})
        return tuple(result)


def capture_postmortem(research, wiki, *, owner, account, as_of, outcomes):
    """Register deterministic outcomes and Wiki retrieval before model execution."""
    owner = str(UUID(str(owner)))
    _moment(as_of)
    if len(outcomes) > 100:
        raise ValueError('Postmortem outcome limit exceeded')
    rows, evidence = [], []
    for outcome in outcomes:
        if outcome.available_at > as_of:
            raise ValueError('Future outcome evidence')
        identifier = uuid5(NAMESPACE_URL, _text([owner,account,outcome.entry_id,outcome.source_digest]))
        item = EvidenceItem(schema_version='1.0',evidence_id=identifier,url=None,
            artifact_id=uuid5(identifier,outcome.source_digest),publisher='gabfin-oms-projection',
            original_firm=None,published_at=None,first_seen_at=outcome.available_at,
            available_at=outcome.available_at,content_hash=outcome.source_digest,license_tag='private-owner')
        row = asdict(outcome)
        row['available_at'] = _moment(outcome.available_at)
        for name in ('open_quantity','gross_realized_pnl','net_realized_pnl'):
            row[name] = str(row[name]) if row[name] is not None else None
        row['evidence_refs'] = list(row['evidence_refs'])
        row['limitations'] = list(row['limitations'])
        rows.append({**row,'evidence_id':str(identifier)})
        evidence.append(item.model_dump(mode='json'))
    knowledge = []
    for version in wiki.retrieve(owner=owner,account=account,as_of=as_of,limit=10):
        identifier = uuid5(NAMESPACE_URL, 'wiki:'+version['version_id'])
        at = datetime.fromisoformat(version['available_at'])
        evidence.append(EvidenceItem(schema_version='1.0',evidence_id=identifier,url=None,
            artifact_id=UUID(version['version_id']),publisher='gabfin-wiki',original_firm=None,
            published_at=None,first_seen_at=at,available_at=at,content_hash=version['content_hash'],
            license_tag='private-owner').model_dump(mode='json'))
        # Original support IDs remain provenance inside the page, not new snapshot references.
        knowledge.append({**version,'evidence_id':str(identifier)})
    context = {'owner':owner,'account_id':account,'outcomes':rows,'wiki':knowledge,'evidence':evidence}
    return research.create_snapshot(as_of=as_of,context=context,
        data_quality=['fees_and_market_path_may_be_unavailable','hypotheses_are_not_causal_proof'],
        evidence_ids=[e['evidence_id'] for e in evidence])


def validate_postmortem(output, context):
    """Only structured metrics can claim numbers; free text must stay qualitative."""
    import re
    values = {row['evidence_id']:row for row in context.get('outcomes',[])}
    for item in output.get('metrics',[]):
        row = values.get(item['evidence_id'])
        if row is None:
            return 'Metric must cite an outcome'
        for field in ('gross_realized_pnl','net_realized_pnl','open_quantity'):
            if field in item and item[field] != row[field]:
                return 'Metric differs from deterministic outcome'
    for item in (*output.get('findings',[]), *output.get('counter_evidence',[])):
        if re.search(r'\d',item['text']):
            return 'Numeric claims require structured verified metrics'
    return None


def submit_hypothesis(*, wiki, version_id, owner, account, governance, proposal,
                      artifact, evidence, policy_version):
    """Explicit owner submission only; validation never grants deployment approval.

    Evidence is supplied by the trusted experiment runner, never a model tool.
    The existing daily kernel cannot validate option or intraday hypotheses.
    """
    from gabfin.experiments.governance import GovernanceRejected
    if str(owner) != str(governance.owner_id):
        raise PermissionError('Owner required')
    pages = wiki.retrieve(owner=owner,account=account,as_of=governance._now(),limit=100)
    page = next((p for p in pages if p['version_id'] == str(version_id)), None)
    if page is None or not evidence or len(evidence) > 100:
        raise GovernanceRejected('hypothesis_evidence_missing')
    identifiers = set()
    for result in evidence:
        if (result.get('timeframe') != 'trading_day' or result.get('asset_class') != 'equity'
                or result.get('baseline') != proposal.base_version
                or result.get('walk_forward') is not True
                or not {'commission','spread','slippage'} <= set(result.get('cost_assumptions',()))):
            raise GovernanceRejected('hypothesis_validation_unsupported')
        path = Path(result['path'])
        with path.open('rb') as handle:
            data = handle.read(262145)
        if len(data) > 262144 or sha256(data).hexdigest() != result.get('sha256'):
            raise GovernanceRejected('experiment_artifact_changed')
        identifiers.add(UUID(result['experiment_id']))
    if identifiers != set(proposal.experiment_ids):
        raise GovernanceRejected('experiment_reference_mismatch')
    return governance.propose(proposal,artifact,kind='config',
        failures=[f'wiki-version:{version_id}', f'wiki-hash:{page["content_hash"]}'],
        policy_version=policy_version)


class LearningBinding:
    """Trusted launcher binds one OMS path/account; browser supplies neither."""
    def __init__(self, service, research, wiki, *, owner, account, oms_path):
        self.owner, self.account = str(UUID(str(owner))), account
        self.oms_path, self.research, self.wiki = Path(oms_path), research, wiki
        self.learning = PostmortemService(service, wiki) if service is not None else None

    def capture(self, instrument_id, *, owner, as_of):
        from gabfin.research.outcomes import extract_outcomes
        if str(owner) != self.owner:
            raise PermissionError('Postmortem owner required')
        outcomes = extract_outcomes(self.oms_path, account_id=self.account, as_of=as_of)
        selected = tuple(o for o in outcomes if o.instrument_id == str(instrument_id))
        return capture_postmortem(self.research,self.wiki,owner=self.owner,
            account=self.account,as_of=as_of,outcomes=selected)

    async def run(self, snapshot_id, *, owner):
        if str(owner) != self.owner or self.learning is None:
            raise PermissionError('Postmortem unavailable')
        return await self.learning.run(snapshot_id,owner=self.owner,account=self.account)


class PostmortemService:
    def __init__(self, research_service, wiki):
        self.service, self.wiki = research_service, wiki

    async def run(self, snapshot_id, *, owner, account):
        payload = self.service.store.get_snapshot(snapshot_id)
        context = payload['context']
        if context.get('owner') != str(owner) or context.get('account_id') != account:
            raise PermissionError('Postmortem owner mismatch')
        result = await self.service.run(snapshot_id,role='postmortem')
        if result['status'] != 'success':
            return result
        report = result['report']
        card = self.service.roles_dir / 'postmortem.yaml'
        page = {'topic':'postmortem','claim':_text(report),
                'supporting':sorted({i['evidence_id'] for i in report['findings']}),
                'counter':sorted({i['evidence_id'] for i in report.get('counter_evidence',[])}),
                'versions':{'model':result['audit'][-1].model_version,
                            'prompt':sha256(card.read_bytes()).hexdigest(),
                            'schema_tool_execution':result['cache_key']}}
        if not page['supporting']:
            return result
        # Audit is already durable. A crash here can safely retry the same snapshot/report.
        self.wiki.append(owner=owner,account=account,page=page,available_at=datetime.now(timezone.utc),
                         idempotency_key=f'{snapshot_id}:{result["audit"][-1].output_hash}')
        return result

"""Chat-started research: the origin is recorded, and the draft is grounded.

Two gaps are closed here, and both are about the same thing: a reader
must be able to tell *where* a research job came from, and a trade
plan draft must be built from evidence that was actually read.

What is pinned:

* **The origin is the server's.** A job started by the chat assistant
  is recorded as such; a job started by the research centre is
  recorded as manual. The origin is never taken from the model, the
  tool arguments or the request body.
* **The record survives an upgrade.** A job table written before the
  origin column existed still opens, and its rows read as manual.
* **The started job is visible.** A chat turn that starts research
  returns the job it started, so the browser can say "由聊天發起"
  instead of leaving the reader to guess.
* **The draft is grounded.** A plan cites only the owner's reports the
  planner really opened. With no evidence the draft says the evidence
  is missing, and it carries no price anybody invented.
* **A draft is still not an intent.** No draft reaches an executor.
"""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

import pytest

#: The instrument the fixture's jobs are about.
INSTRUMENT = '11111111-1111-4111-8111-111111111111'


# --------------------------------------------------------------- fixtures

class _Budget:
    """A budget authority that allows every reservation."""

    def resolve_price_key(self, model):
        return model

    def reserve(self, *, job_id, model, input_tokens, output_tokens):
        from datetime import datetime, timezone
        from decimal import Decimal

        from gabfin.research.budget import Reservation
        moment = datetime.now(timezone.utc)
        return Reservation(reservation_id=uuid4(), budget_id=uuid4(), job_id=uuid4(),
                           model=model, amount=Decimal('1'), currency='HKD',
                           status='reserved', actual_amount=None, price_version='v1',
                           created_at=moment, updated_at=moment, usage=None, reason=None)

    def settle(self, reservation_id, *, input_tokens, output_tokens):
        return None

    def mark_unknown(self, reservation_id, *, reason='unknown_usage'):
        return None

    def release(self, reservation_id, *, reason='released'):
        return None


def _jobs(tmp_path: Path, *, instrument_ids=(INSTRUMENT,)):
    """A real job queue over an empty store.

    The queue is configured but has no model and no capture source of
    its own: the test only exercises the record the queue writes, not
    the run behind it.
    """
    from gabfin.research.jobs import ResearchJobs
    from gabfin.research.store import ResearchStore

    store = ResearchStore(tmp_path / 'research.sqlite')
    return ResearchJobs(
        store=store,
        service=_Service(),
        capture=lambda instrument_id, as_of: uuid4(),
        instrument_ids=tuple(UUID(str(item)) for item in instrument_ids),
        roles_dir=Path('config/agents'),
        schema_dir=Path('schemas/research'),
        db_path=tmp_path / 'research-jobs.sqlite',
    )


class _Service:
    """A research service that never runs anything."""

    async def run(self, snapshot_id, *, role=None):
        return {'status': 'success', 'report': None, 'reports': {}}


# -------------------------------------------------- the recorded origin

def test_a_job_records_the_origin_it_was_started_from(tmp_path):
    """The origin is stored on the record, not inferred later."""
    from gabfin.research.jobs import JOB_ORIGINS

    jobs = _jobs(tmp_path)
    job_id = jobs.enqueue(owner='owner-1', instrument_id=UUID(INSTRUMENT), role=None,
                          origin='chat', triggered_by='owner-1')
    record = jobs.get(job_id)
    assert record['origin'] == 'chat'
    assert record['triggered_by'] == 'owner-1'


def test_a_job_started_by_hand_is_manual(tmp_path):
    """The default is manual: a browser asking the research centre."""
    jobs = _jobs(tmp_path)
    job_id = jobs.enqueue(owner='owner-1', instrument_id=UUID(INSTRUMENT), role=None)
    record = jobs.get(job_id)
    assert record['origin'] == 'manual'


def test_only_the_known_origins_are_accepted(tmp_path):
    """An origin outside the known set is refused, not stored."""
    from gabfin.research.jobs import JobError

    jobs = _jobs(tmp_path)
    with pytest.raises(JobError):
        jobs.enqueue(owner='owner-1', instrument_id=UUID(INSTRUMENT), role=None,
                     origin='model-invented')


def test_a_job_table_written_before_the_origin_column_still_opens(tmp_path):
    """The migration is backward compatible: old rows read as manual.

    A deployment that upgraded keeps its job history. The old table
    has no origin column, so the migration adds one and the rows that
    predate it read as manual rather than as something invented.
    """
    from gabfin.research.jobs import ResearchJobs

    database = tmp_path / 'research-jobs.sqlite'
    legacy = sqlite3.connect(database)
    legacy.execute(
        "CREATE TABLE research_jobs("
        " job_id TEXT PRIMARY KEY, owner TEXT NOT NULL,"
        " instrument_id TEXT NOT NULL, role TEXT, status TEXT NOT NULL,"
        " snapshot_id TEXT, result TEXT, error TEXT,"
        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    legacy.execute(
        "INSERT INTO research_jobs VALUES('old-job','owner-1',?,NULL,'completed',"
        "NULL,NULL,NULL,'2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')",
        (INSTRUMENT,))
    legacy.commit()
    legacy.close()

    from gabfin.research.store import ResearchStore
    store = ResearchStore(tmp_path / 'research.sqlite')
    jobs = ResearchJobs(store=store, service=None,
                        capture=lambda instrument_id, as_of: uuid4(),
                        instrument_ids=(UUID(INSTRUMENT),),
                        roles_dir=Path('config/agents'),
                        schema_dir=Path('schemas/research'),
                        db_path=database)
    record = jobs.get('old-job')
    assert record['origin'] == 'manual'
    assert record['triggered_by'] is None


def test_the_job_list_carries_the_origin(tmp_path):
    """The list the browser reads says where each job came from."""
    jobs = _jobs(tmp_path)
    jobs.enqueue(owner='owner-1', instrument_id=UUID(INSTRUMENT), role=None,
                 origin='chat', triggered_by='owner-1')
    jobs.enqueue(owner='owner-1', instrument_id=UUID(INSTRUMENT), role=None)
    records = jobs.list_for('owner-1', limit=10)
    origins = {record['origin'] for record in records}
    assert origins == {'chat', 'manual'}


# ---------------------------------------------- the trusted chat origin

def test_the_chat_tool_starts_a_job_that_is_recorded_as_chat(tmp_path):
    """The tool surface decides the origin, not the model.

    The model may name a role and an instrument. It may not name an
    origin: the tool arguments do not carry one, and the tool surface
    stamps the chat origin itself.
    """
    from gabfin.research.chat import build_chat, chat_principal

    jobs = _jobs(tmp_path)
    owner = uuid4()
    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    result = tools.dispatch('start_research',
                            {'instrument_id': INSTRUMENT, 'role': 'technical',
                             'origin': 'manual'},
                            principal=chat_principal(owner))
    assert result['status'] == 'queued'
    record = jobs.get(result['job_id'])
    assert record['origin'] == 'chat'
    # The triggerer is the trusted owner, never the model's idea.
    assert record['triggered_by'] == str(owner)


def test_a_turn_that_starts_research_returns_the_started_job(tmp_path):
    """The browser is told which job the chat started.

    Without this the reader sees a chat answer that mentions a job id
    nowhere, and a research centre that shows the job without saying
    it came from the chat.
    """
    from gabfin.research.chat import build_chat, chat_principal

    jobs = _jobs(tmp_path)

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        await dispatch('start_research', {'instrument_id': INSTRUMENT})
        return ModelReply({'answer': '已啟動研究。', 'cited_report_ids': []},
                          1, 1, 'fixture-v1')

    service = build_chat(budget=_Budget(), jobs=jobs, model=model)
    owner = uuid4()
    result = asyncio.run(service.respond('啟動 AAPL 研究', principal=chat_principal(owner)))
    assert result['ok'] is True
    started = result['data']['started_jobs']
    assert len(started) == 1
    assert started[0]['origin'] == 'chat'
    assert started[0]['instrument_id'] == INSTRUMENT
    assert jobs.get(started[0]['job_id'])['origin'] == 'chat'


def test_a_turn_that_starts_no_research_returns_no_started_job(tmp_path):
    """The structured payload is empty, not invented."""
    from gabfin.research.chat import build_chat, chat_principal

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': '好的。', 'cited_report_ids': []}, 1, 1, 'fixture-v1')

    service = build_chat(budget=_Budget(), jobs=_jobs(tmp_path), model=model)
    result = asyncio.run(service.respond('你好', principal=chat_principal(uuid4())))
    assert result['data']['started_jobs'] == []


def test_the_chat_origin_still_spends_out_of_the_shared_budget(tmp_path):
    """A chat-started research job is bounded like every other one.

    The queue bound and the shared budget are the two ceilings. A chat
    turn may not exceed either, so the number of chat-started jobs is
    bounded by the same queue the browser uses.
    """
    from gabfin.research.chat import build_chat, chat_principal
    from gabfin.research.jobs import JobQueueFull

    jobs = _jobs(tmp_path)
    owner = uuid4()
    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    for _ in range(jobs.max_queue):
        tools.dispatch('start_research', {'instrument_id': INSTRUMENT},
                       principal=chat_principal(owner))
    with pytest.raises(JobQueueFull):
        jobs.enqueue(owner=str(owner), instrument_id=UUID(INSTRUMENT), role=None,
                     origin='chat')


# ------------------------------------------------------- the grounded draft

class _JobsWithReports:
    """A job queue that knows the owner's own reports."""

    def __init__(self, *, owner, reports):
        self.owner = owner
        self.reports = reports
        self.read = []

    configured = True

    def list_for(self, owner, *, limit=50):
        return [dict(record) for record in self.reports
                if record.get('owner') in (None, str(owner))][:limit]

    def get(self, job_id):
        from gabfin.research.jobs import JobNotFound
        for record in self.reports:
            if record.get('job_id') == job_id:
                return dict(record)
        raise JobNotFound('no such job')


def _report(job_id, *, role='technical', findings=(), missing=()):
    """One finished report, in the shape the job store keeps."""
    return {
        'job_id': job_id,
        'owner': None,
        'instrument_id': INSTRUMENT,
        'role': role,
        'status': 'completed',
        'result': {
            'role': role,
            'snapshot_id': str(uuid4()),
            'findings': [{'text': text, 'evidence_id': str(uuid4())}
                         for text in findings],
            'missing_data': list(missing),
        },
    }


def test_a_draft_cites_the_reports_the_planner_actually_read(tmp_path):
    """The basis names the reports it opened, not the ones it could open."""
    from gabfin.research.chat import build_chat, chat_principal

    owner = uuid4()
    first = _report('job-1', findings=['技術面偏多。'])
    second = _report('job-2', role='discovery', findings=['需求面待確認。'])
    jobs = _JobsWithReports(owner=owner, reports=[first, second])

    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': INSTRUMENT},
                           principal=chat_principal(owner))
    cited = {item['job_id'] for item in draft['basis']}
    assert cited == {'job-1', 'job-2'}
    assert draft['status'] == 'draft'
    assert draft['complete'] is True
    # Each cited report names the findings it carries.
    entry = next(item for item in draft['basis'] if item['job_id'] == 'job-1')
    assert entry['findings'] == ['技術面偏多。']


def test_a_draft_with_no_evidence_says_the_evidence_is_missing(tmp_path):
    """No evidence means an incomplete draft, and no invented numbers."""
    from gabfin.research.chat import build_chat, chat_principal

    owner = uuid4()
    jobs = _JobsWithReports(owner=owner, reports=[])
    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': INSTRUMENT},
                           principal=chat_principal(owner))
    assert draft['status'] == 'draft'
    assert draft['complete'] is False
    assert draft['missing_evidence']
    assert draft['basis'] == []
    # Nothing that could be read as a price.
    text = str(draft)
    for forbidden in ('entry_price', 'stop_loss', 'take_profit', 'target_price'):
        assert forbidden not in text


def test_a_draft_never_reads_another_owners_report(tmp_path):
    """Only the owner's own reports may be cited."""
    from gabfin.research.chat import build_chat, chat_principal

    owner = uuid4()
    other = str(uuid4())
    mine = _report('job-mine', findings=['我的報告。'])
    mine['owner'] = str(owner)
    theirs = _report('job-theirs', findings=['別人的報告。'])
    theirs['owner'] = other
    jobs = _JobsWithReports(owner=owner, reports=[mine, theirs])

    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': INSTRUMENT},
                           principal=chat_principal(owner))
    cited = {item['job_id'] for item in draft['basis']}
    assert cited == {'job-mine'}


def test_a_draft_does_not_cite_another_instruments_report(tmp_path):
    """A draft is about one instrument, and its basis is too."""
    from gabfin.research.chat import build_chat, chat_principal

    owner = uuid4()
    mine = _report('job-mine', findings=['這檔的技術面偏多。'])
    other = _report('job-other', findings=['另一檔的技術面偏空。'])
    other['instrument_id'] = '22222222-2222-4222-8222-222222222222'
    jobs = _JobsWithReports(owner=owner, reports=[mine, other])

    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': INSTRUMENT},
                           principal=chat_principal(owner))
    cited = {item['job_id'] for item in draft['basis']}
    assert cited == {'job-mine'}


def test_a_draft_carries_no_execution_identity(tmp_path):
    """A draft is not a StrategyIntent and reaches no executor."""
    from gabfin.research.chat import build_chat, chat_principal

    owner = uuid4()
    jobs = _JobsWithReports(owner=owner,
                            reports=[_report('job-1', findings=['技術面偏多。'])])
    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': INSTRUMENT},
                           principal=chat_principal(owner))
    assert draft['status'] == 'draft'
    assert 'intent_id' not in draft
    assert not any(word in str(draft).lower()
                   for word in ('submit_order', 'emit_strategy_intent', 'executor'))


# ----------------------------------------------------- the research route

def _app(tmp_path, *, jobs, owner=None):
    """The desk app with the research routes mounted."""
    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway
    from gabfin.api.sessions import SessionStore
    from gabfin.contracts.subscriptions import SubscriptionKey

    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=owner or uuid4(),
                         session_seconds=60, pairing_seconds=30, max_failures=5)
    gateway = MarketGateway(lambda ids: None, registered_keys=[
        SubscriptionKey(instrument_id=UUID(INSTRUMENT), channel='quote', timeframe=None)],
        source='fixture')
    app = create_market_app(store, allowed_origin='https://desk.test', gateway=gateway,
                            research={'jobs': jobs})
    return app, store


def _pair(client, store):
    client.post('/pair', json={'code': store.create_pairing()},
                headers={'Origin': 'https://desk.test'})


def test_a_job_started_in_the_research_centre_is_recorded_as_manual(tmp_path):
    """The browser's own research request carries the manual origin."""
    from fastapi.testclient import TestClient

    jobs = _jobs(tmp_path)
    app, store = _app(tmp_path, jobs=jobs)
    with TestClient(app, base_url='https://desk.test') as client:
        _pair(client, store)
        response = client.post('/v1/research/jobs',
                                json={'instrument_id': INSTRUMENT, 'role': 'technical'},
                                headers={'Origin': 'https://desk.test',
                                         'x-csrf-token': client.cookies.get('__Host-gabfin_csrf')})
        assert response.status_code == 202
        body = response.json()
        assert body['origin'] == 'manual'
        assert jobs.get(body['job_id'])['origin'] == 'manual'


def test_the_job_list_carries_the_origin_the_browser_reads(tmp_path):
    """The list route says where each job came from."""
    from fastapi.testclient import TestClient

    jobs = _jobs(tmp_path)
    app, store = _app(tmp_path, jobs=jobs)
    with TestClient(app, base_url='https://desk.test') as client:
        _pair(client, store)
        csrf = client.cookies.get('__Host-gabfin_csrf')
        client.post('/v1/research/jobs',
                    json={'instrument_id': INSTRUMENT, 'role': 'technical'},
                    headers={'Origin': 'https://desk.test', 'x-csrf-token': csrf})
        body = client.get('/v1/research/jobs').json()
        assert body['jobs']
        assert body['jobs'][0]['origin'] == 'manual'


def test_a_chat_started_job_is_listed_as_a_chat_job(tmp_path):
    """A job the assistant started reads as a chat job in the list.

    This is the whole point of the origin: a reader of the research
    centre can tell which jobs came from a conversation.
    """
    from fastapi.testclient import TestClient

    from gabfin.research.chat import build_chat, chat_principal

    jobs = _jobs(tmp_path)
    owner = uuid4()
    service = build_chat(budget=_Budget(), jobs=jobs)
    tools = service.tool_factory(chat_principal(owner))
    started = tools.dispatch('start_research', {'instrument_id': INSTRUMENT},
                             principal=chat_principal(owner))

    app, store = _app(tmp_path, jobs=jobs, owner=owner)
    with TestClient(app, base_url='https://desk.test') as client:
        _pair(client, store)
        body = client.get('/v1/research/jobs').json()
        origins = {job['origin'] for job in body['jobs']}
        assert origins == {'chat'}
        assert body['jobs'][0]['job_id'] == started['job_id']

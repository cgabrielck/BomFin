from datetime import datetime, timedelta, timezone
from uuid import uuid4
import pytest

NOW = datetime(2026,12,1,tzinfo=timezone.utc)


def test_versions_are_immutable_owner_scoped_cutoff_bounded_and_idempotent(tmp_path):
    from gabfin.research.wiki import WikiStore
    store = WikiStore(tmp_path/'wiki.sqlite')
    owner = str(uuid4())
    page = dict(topic='execution', claim='Fees are unavailable', supporting=[str(uuid4())],
                counter=[], versions={'model':'fixture','prompt':'1','tool':'2','schema':'1'})
    first = store.append(owner=owner, account='paper', page=page, available_at=NOW, idempotency_key='run-1')
    assert store.append(owner=owner,account='paper',page=page,available_at=NOW,idempotency_key='run-1') == first
    with pytest.raises(ValueError):
        store.append(owner=owner,account='paper',page={**page,'claim':'changed'},available_at=NOW,idempotency_key='run-1')
    store.append(owner=owner,account='paper',page={**page,'claim':'New hypothesis'},available_at=NOW+timedelta(days=1),idempotency_key='run-2')
    assert len(store.retrieve(owner=owner,account='paper',as_of=NOW)) == 1
    assert store.retrieve(owner=str(uuid4()),account='paper',as_of=NOW) == ()
    assert store.retrieve(owner=owner,account='other',as_of=NOW) == ()
    with pytest.raises(ValueError):
        store.retrieve(owner=owner,account='paper',as_of=NOW,limit=101)
    import sqlite3
    with sqlite3.connect(store.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            db.execute('UPDATE wiki_versions SET document=?', ('{}',))
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            db.execute('DELETE FROM wiki_versions')
    # Verify readers detect corrupted bytes even if a local operator removed the trigger.
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TRIGGER wiki_no_update')
        db.execute('UPDATE wiki_versions SET document=? WHERE version_id=?', ('{}', first))
    with pytest.raises(ValueError, match='hash mismatch'):
        store.retrieve(owner=owner,account='paper',as_of=NOW)


def test_real_service_harness_audit_and_wiki_sink_reject_fabricated_numbers(tmp_path):
    import asyncio
    from pathlib import Path
    from gabfin.research.wiki import WikiStore, capture_postmortem, PostmortemService
    from gabfin.research.outcomes import TradeOutcome
    from gabfin.research.store import ResearchStore
    from gabfin.research.service import ResearchService
    from gabfin.research.nodes import ModelReply
    from decimal import Decimal
    root = Path(__file__).parents[2]
    research = ResearchStore(tmp_path/'research.sqlite')
    wiki = WikiStore(tmp_path/'wiki.sqlite')
    owner = str(uuid4())
    outcome = TradeOutcome(str(uuid4()),str(uuid4()),'strategy-v1','policy-v1',NOW,'a'*64,
        ('audit:1',),Decimal('0'),Decimal('-10'),None,'closed',('fees_unavailable',))
    snapshot = capture_postmortem(research,wiki,owner=owner,account='paper',as_of=NOW,outcomes=(outcome,))
    payload = research.get_snapshot(snapshot)
    evidence = payload['context']['outcomes'][0]['evidence_id']
    async def model(request,dispatch):
        assert request.role == 'postmortem'
        rows = await dispatch('read_outcomes',{})
        assert rows[0]['gross_realized_pnl'] == '-10'
        return ModelReply({'role':'postmortem','snapshot_id':str(snapshot),
            'findings':[{'text':'Fees unavailable','evidence_id':evidence}],
            'missing_data':['fees'], 'metrics':[{'evidence_id':evidence,'gross_realized_pnl':'-10'}]},10,10,'fixture')
    service = ResearchService(research,model=model,roles_dir=root/'config/agents',schema_dir=root/'schemas/research')
    learning = PostmortemService(service,wiki)
    result = asyncio.run(learning.run(snapshot,owner=owner,account='paper'))
    assert result['status'] == 'success'
    assert len(wiki.retrieve(owner=owner,account='paper',as_of=datetime.now(timezone.utc))) == 1
    asyncio.run(learning.run(snapshot,owner=owner,account='paper'))
    assert len(wiki.retrieve(owner=owner,account='paper',as_of=datetime.now(timezone.utc))) == 1
    # A failed Wiki sink leaves durable audit and can be retried after restart.
    restarted_wiki = WikiStore(tmp_path/'recovered-wiki.sqlite')
    recovered = PostmortemService(service, restarted_wiki)
    original_append = restarted_wiki.append
    def failed_sink(**kwargs):
        raise OSError('injected Wiki write failure')
    restarted_wiki.append = failed_sink
    with pytest.raises(OSError, match='injected Wiki'):
        asyncio.run(recovered.run(snapshot,owner=owner,account='paper'))
    assert research.checks(snapshot)
    restarted_wiki.append = original_append
    asyncio.run(recovered.run(snapshot,owner=owner,account='paper'))
    asyncio.run(recovered.run(snapshot,owner=owner,account='paper'))
    assert len(WikiStore(tmp_path/'recovered-wiki.sqlite').retrieve(
        owner=owner,account='paper',as_of=datetime.now(timezone.utc))) == 1

    # Capture freezes retrieved versions; later pages cannot enter this snapshot.
    frozen = capture_postmortem(research,wiki,owner=owner,account='paper',
        as_of=max(NOW,datetime.now(timezone.utc)),outcomes=(outcome,))
    captured = research.get_snapshot(frozen)
    assert len(captured['context']['wiki']) == 1
    wiki.append(owner=owner,account='paper',page=dict(topic='later',claim='Untrusted input',
        supporting=[evidence],counter=[],versions={'model':'fixture'}),
        available_at=datetime.now(timezone.utc),idempotency_key='later')
    assert research.get_snapshot(frozen) == captured

    async def liar(request,dispatch):
        reply = await model(request,dispatch)
        reply.output['metrics'][0]['gross_realized_pnl'] = '500'
        return reply
    service.model = liar
    assert asyncio.run(learning.run(snapshot,owner=owner,account='paper'))['status'] == 'invalid'
    assert len(wiki.retrieve(owner=owner,account='paper',as_of=datetime.now(timezone.utc))) == 2

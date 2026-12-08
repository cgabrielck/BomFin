"""Read-only OMS -> frozen snapshot -> LangGraph/Harness -> persistent Wiki."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from gabfin.research.nodes import ModelReply
from gabfin.research.service import ResearchService
from gabfin.research.store import ResearchStore
from gabfin.research.wiki import LearningBinding, WikiStore
from test_trade_outcomes import fixture_db, NOW


def test_real_oms_learning_binding_survives_restart_without_mutating_execution(tmp_path):
    oms_path = tmp_path / 'oms.sqlite'
    fixture_db(oms_path)
    original = oms_path.read_bytes()
    owner = str(uuid4())
    store = ResearchStore(tmp_path / 'research.sqlite')
    wiki = WikiStore(tmp_path / 'wiki.sqlite')
    root = Path(__file__).resolve().parents[3]

    async def model(request, dispatch):
        outcomes = await dispatch('read_outcomes', {})
        assert len(outcomes) == 1
        row = outcomes[0]
        assert row['gross_realized_pnl'] == '40'
        assert row['net_realized_pnl'] is None
        assert 'orb_basis_not_attached' in row['limitations']
        return ModelReply({
            'role': 'postmortem', 'snapshot_id': str(snapshot),
            'findings': [{'text': 'Partial exits leave residual exposure',
                          'evidence_id': row['evidence_id']}],
            'missing_data': ['fees', 'historical market path', 'ORB risk basis'],
            'metrics': [{'evidence_id': row['evidence_id'],
                         'gross_realized_pnl': '40', 'open_quantity': '6'}],
        }, 10, 10, 'fixture-model')

    service = ResearchService(store, model=model, roles_dir=root / 'config/agents',
                              schema_dir=root / 'schemas/research')
    binding = LearningBinding(service, store, wiki, owner=owner,
                              account='account', oms_path=oms_path)
    # Fixture IDs are intentionally opaque; the capture seam matches exact identity.
    snapshot = binding.capture('instrument', owner=owner, as_of=NOW)
    result = asyncio.run(binding.run(snapshot, owner=owner))
    assert result['status'] == 'success'
    assert store.checks(snapshot)[-1].execution_result == 'success'
    restarted = LearningBinding(service, store, WikiStore(tmp_path / 'wiki.sqlite'),
                                owner=owner, account='account', oms_path=oms_path)
    assert asyncio.run(restarted.run(snapshot, owner=owner))['status'] == 'success'
    pages = restarted.wiki.retrieve(owner=owner, account='account',
                                    as_of=datetime.now(timezone.utc))
    assert len(pages) == 1
    assert oms_path.read_bytes() == original

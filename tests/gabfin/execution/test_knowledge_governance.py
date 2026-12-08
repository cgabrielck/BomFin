from hashlib import sha256
from uuid import uuid4
import pytest
from gabfin.experiments.governance import GovernanceRejected
from gabfin.research.wiki import WikiStore, submit_hypothesis
from test_governance import setup, Runtime


def test_wiki_hypothesis_requires_owner_and_daily_evidence_and_still_needs_approval(tmp_path):
    g,owner,clock,proposal,artifact=setup(tmp_path)
    wiki=WikiStore(tmp_path/'wiki.sqlite')
    version=wiki.append(owner=str(owner),account='paper',page={
        'topic':'hypothesis','claim':'Test costs','supporting':[str(uuid4())],
        'counter':[],'versions':{'model':'fixture'}},available_at=clock[0],idempotency_key='hypothesis')
    result_path=tmp_path/'experiment.json'
    result_path.write_bytes(b'{"cost_adjusted_return":"-0.01"}')
    evidence={'path':result_path,'sha256':sha256(result_path.read_bytes()).hexdigest(),
              'experiment_id':str(proposal.experiment_ids[0]),'timeframe':'trading_day',
              'asset_class':'equity','baseline':'initial','walk_forward':True,
              'cost_assumptions':['commission','spread','slippage']}
    kwargs=dict(wiki=wiki,version_id=version,account='paper',governance=g,proposal=proposal,
                artifact=artifact,evidence=[evidence],policy_version='policy-v1')
    with pytest.raises(PermissionError):submit_hypothesis(owner=str(uuid4()),**kwargs)
    with pytest.raises(GovernanceRejected):
        submit_hypothesis(owner=str(owner),**{**kwargs,'evidence':[{**evidence,'timeframe':'minute'}]})
    assert submit_hypothesis(owner=str(owner),**kwargs)==proposal.proposal_id
    with pytest.raises(GovernanceRejected):g.activate(proposal.proposal_id,runtime=Runtime())
    result_path.write_bytes(b'changed')
    with pytest.raises(GovernanceRejected):submit_hypothesis(owner=str(owner),**kwargs)

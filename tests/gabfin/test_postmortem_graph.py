import asyncio
from gabfin.research.nodes import build_postmortem_graph


def test_optional_postmortem_graph_runs_only_postmortem():
    class Runtime:
        async def run(self,role,payload):
            assert role=='postmortem'
            return {'status':'success','report':{'role':role},'audit':[]}
    result=asyncio.run(build_postmortem_graph(Runtime()).ainvoke({'payload':{}}))
    assert result['reports']=={'postmortem':{'role':'postmortem'}}

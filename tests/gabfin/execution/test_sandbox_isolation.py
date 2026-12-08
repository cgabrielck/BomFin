"""Real kernel-enforced isolation, including attempted escapes."""
import pytest
from gabfin.experiments.isolation import run_isolated, IsolationRejected


def test_isolated_python_computes_without_inherited_secrets(monkeypatch):
    monkeypatch.setenv('APCA_API_SECRET_KEY','sandbox-test-secret')
    assert run_isolated("result={'value':sum(data),'secret':os.environ.get('APCA_API_SECRET_KEY')}",[1,2])=={'value':3,'secret':None}


@pytest.mark.parametrize('source',[
    "result=open('/etc/passwd').read()",
    "result=open('/tmp/gabfin-sandbox-escape','w').write('escape')",
    "result=socket.socket().connect(('127.0.0.1',9))",
    "result=os.fork()",
    "result=os.listdir('/')",
])
def test_kernel_refuses_files_network_and_process_creation(source):
    with pytest.raises(IsolationRejected):run_isolated(source,None)


def test_shell_creation_returns_failure():
    assert run_isolated("result=os.system('true')",None)!=0


def test_cpu_budget_terminates_busy_program():
    with pytest.raises(IsolationRejected):run_isolated('while True: pass',None,timeout_seconds=1)


def test_memory_budget_refuses_large_allocation():
    with pytest.raises(IsolationRejected):run_isolated("result='x'*(512*1024*1024)",None)


def test_missing_backend_fails_closed(monkeypatch):
    import gabfin.experiments.isolation as isolation
    def unavailable(*args,**kwargs):raise FileNotFoundError('backend unavailable')
    monkeypatch.setattr(isolation.subprocess,'run',unavailable)
    with pytest.raises(IsolationRejected):run_isolated('result=1',None)


def test_excess_output_is_rejected():
    with pytest.raises(IsolationRejected):run_isolated("result='x'*100000",None)

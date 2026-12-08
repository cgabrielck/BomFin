"""Untrusted experiments get a bounded declarative language, never Python/shell."""
import pytest
from gabfin.experiments.sandbox import run_experiment, SandboxRejected


def test_bounded_child_computation_and_artifact(tmp_path,monkeypatch):
    monkeypatch.setenv('APCA_API_SECRET_KEY','must-not-reach-child')
    result=run_experiment({'operation':'sum','values':['1.1','2.2']},artifact_dir=tmp_path/'sandbox')
    assert result=={'result':'3.3'}
    assert (tmp_path/'sandbox'/'result.json').is_file()
    assert 'must-not-reach-child' not in (tmp_path/'sandbox'/'result.json').read_text()


@pytest.mark.parametrize('spec',[{'operation':'shell','command':'whoami'},
    {'operation':'sum','values':['NaN']},{'operation':'sum','values':['1'],'path':'../main.py'},
    {'operation':'sum','values':['1']*10001}])
def test_arbitrary_code_paths_network_and_unbounded_inputs_rejected(tmp_path,spec):
    with pytest.raises(SandboxRejected):run_experiment(spec,artifact_dir=tmp_path/'sandbox')


def test_existing_artifact_directory_cannot_be_overwritten(tmp_path):
    root=tmp_path/'sandbox';root.mkdir();(root/'main.py').write_text('existing')
    with pytest.raises(SandboxRejected):run_experiment({'operation':'sum','values':['1']},artifact_dir=root)
    assert (root/'main.py').read_text()=='existing'

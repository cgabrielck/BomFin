from datetime import datetime, timezone
from uuid import uuid4
import pytest


def test_learning_capture_requires_explicit_owner_account_and_existing_oms(tmp_path):
    from gabfin.research.wiki import LearningBinding, WikiStore
    from gabfin.research.store import ResearchStore
    owner = str(uuid4())
    binding = LearningBinding(None, ResearchStore(tmp_path/'research.sqlite'),
        WikiStore(tmp_path/'wiki.sqlite'),owner=owner,account='paper',oms_path=tmp_path/'missing.sqlite')
    with pytest.raises(PermissionError):
        binding.capture(uuid4(),owner=str(uuid4()),as_of=datetime.now(timezone.utc))
    with pytest.raises(FileNotFoundError):
        binding.capture(uuid4(),owner=owner,as_of=datetime.now(timezone.utc))
    assert not (tmp_path/'missing.sqlite').exists()

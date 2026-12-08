"""Cache key must change when model, prompt, schema or tool version changes."""
from gabfin.research.nodes import research_cache_key

BASE = dict(
    role="technical",
    card_dump={"role": "technical", "version": 1},
    system="sys",
    user="usr",
    evidence=["e1", "e2"],
    model_version="model-a",
    schema_version="schema-1",
    tool_version="tools-1",
)


def _key(**overrides):
    return research_cache_key(**{**BASE, **overrides})


def test_same_inputs_produce_same_key():
    assert _key() == _key()


def test_model_version_change_changes_key():
    assert _key() != _key(model_version="model-b")


def test_schema_version_change_changes_key():
    assert _key() != _key(schema_version="schema-2")


def test_tool_version_change_changes_key():
    assert _key() != _key(tool_version="tools-2")


def test_prompt_change_changes_key():
    assert _key() != _key(user="usr2")

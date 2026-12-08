"""The recorded AI arm replays answers offline and never calls a provider."""
from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path

import pytest

from gabfin.experiments.comparison import AiContext, AiDecision
from gabfin.experiments.recorded_ai import (
    RecordedAiModel, RecordedDecision, load_recorded_ai_model,
)


def write_log(path, decisions, version='recorded-v1'):
    path.write_text(json.dumps(dict(version=version, decisions=decisions)),
                    encoding='utf-8')
    return path


def test_recorded_model_replays_answers_and_holds_flat_elsewhere(tmp_path):
    log = write_log(tmp_path / 'log.json', [
        {'day': '2026-01-03', 'side': 'long', 'reason': 'breakout'},
        {'day': '2026-01-05', 'side': 'flat'},
    ])
    model = load_recorded_ai_model(log)
    assert model.version == 'recorded-v1'

    config = None
    from gabfin.experiments.kernel import BacktestConfig
    config = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    from gabfin.experiments.kernel import Bar
    bars = (Bar(date(2026, 1, 3), D('10'), D('10'), D('11'), D('9')),)
    context = AiContext(bars=bars, as_of=date(2026, 1, 3), decision_day=date(2026, 1, 3),
                        execution_config=config, max_holding_bars=2, model_version='recorded-v1')
    decision = model.decide(context)
    assert isinstance(decision, AiDecision)
    assert decision.side == 'long'
    assert decision.reason == 'breakout'
    assert decision.available_at == context.decision_day

    other_bars = (Bar(date(2026, 1, 3), D('10'), D('10'), D('11'), D('9')),
                  Bar(date(2026, 1, 4), D('10'), D('10'), D('11'), D('9')))
    other = AiContext(bars=other_bars, as_of=date(2026, 1, 4), decision_day=date(2026, 1, 4),
                      execution_config=config, max_holding_bars=2, model_version='recorded-v1')
    assert model.decide(other).side == 'flat'


def test_recorded_log_refuses_unusable_content(tmp_path):
    log = tmp_path / 'log.json'
    log.write_text(json.dumps(dict(version='v1', decisions=[{'day': 'not-a-day', 'side': 'long'}])),
                   encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)

    log.write_text(json.dumps(dict(version='v1', decisions=[{'day': '2026-01-03', 'side': 'moon'}])),
                   encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)

    log.write_text(json.dumps(dict(version='v1', decisions=[])), encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)

    log.write_text(json.dumps(dict(version='v1', decisions=[{'day': '2026-01-03', 'side': 'long'}],
                                   extra=True)), encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)

    log.write_text('{not json', encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)


def test_recorded_model_needs_a_version(tmp_path):
    log = tmp_path / 'log.json'
    log.write_text(json.dumps(dict(decisions=[{'day': '2026-01-03', 'side': 'long'}])),
                   encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)


def test_one_decision_per_bar(tmp_path):
    log = tmp_path / 'log.json'
    log.write_text(json.dumps(dict(version='v1', decisions=[
        {'day': '2026-01-03', 'side': 'long'},
        {'day': '2026-01-03', 'side': 'short'}])), encoding='utf-8')
    with pytest.raises(ValueError):
        load_recorded_ai_model(log)


def test_recorded_model_constructor_validates_its_input():
    with pytest.raises(ValueError):
        RecordedAiModel([RecordedDecision(date(2026, 1, 3), 'moon')], version='v1')
    with pytest.raises(ValueError):
        RecordedAiModel([], version='')

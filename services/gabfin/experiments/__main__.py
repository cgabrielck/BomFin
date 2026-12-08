"""Offline daily research CLI. No provider, LLM or broker connections."""
import argparse
from decimal import Decimal
import json
from pathlib import Path

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.comparison import AIComparator
from gabfin.experiments.datasets import load_dataset
from gabfin.experiments.kernel import BacktestConfig
from gabfin.experiments.recorded_ai import load_recorded_ai_model
from gabfin.experiments.runner import ResearchRunner, TemporalPlan
from gabfin.strategies.baselines import StrategySpec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'manifest', 'database', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--spy-manifest', type=Path)
    parser.add_argument('--session', choices=['REGULAR'], required=True)
    for name in ('train-end', 'validation-end', 'horizon', 'embargo', 'window', 'holding-bars'):
        parser.add_argument('--'+name, type=int, required=True)
    parser.add_argument('--strategy', choices=['trend', 'mean_reversion', 'long_short'], default='trend')
    parser.add_argument('--capital', type=Decimal, default=Decimal('100000'))
    parser.add_argument('--commission', type=Decimal, default=Decimal('0.005'))
    parser.add_argument('--spread-bps', type=Decimal, default=Decimal('10'))
    parser.add_argument('--slippage-bps', type=Decimal, default=Decimal('5'))
    parser.add_argument('--borrow-rate', type=Decimal, default=Decimal('0.03'))
    parser.add_argument('--final', action='store_true', help='Consume final holdout, including on failure')
    parser.add_argument('--compare', action='store_true',
                        help='Compare an AI arm against the rules baseline')
    parser.add_argument('--ai-log', type=Path,
                        help='A recorded AI decision log. The CLI never calls a provider.')
    parser.add_argument('--ai-version', help='The version name of the recorded AI arm')
    parser.add_argument('--comparison-holdout', action='store_true',
                        help='Compare on the final holdout instead of the validation window')
    args = parser.parse_args()
    dataset = load_dataset(args.root, args.manifest, session=args.session)
    spy = load_dataset(args.root, args.spy_manifest, session=args.session) if args.spy_manifest else None
    audit = ExperimentAudit(args.database)
    config = BacktestConfig(args.capital, args.commission, args.spread_bps,
                            args.slippage_bps, True, args.borrow_rate)
    runner = ResearchRunner(audit, dataset, TemporalPlan(args.train_end, args.validation_end,
                            args.horizon, args.embargo), config, benchmark=spy)
    spec = StrategySpec(args.strategy, args.window, args.holding_bars)
    if args.compare:
        # The AI arm replays a recorded log. The CLI never calls a provider,
        # so running it never spends money.
        if args.ai_log is None:
            parser.error('--compare requires --ai-log')
        model = load_recorded_ai_model(args.ai_log, version=args.ai_version)
        comparator = AIComparator(audit, dataset, runner.plan, config, rules_spec=spec,
                                   model=model, benchmark=spy)
        if args.comparison_holdout:
            # The rules baseline must be frozen before the holdout is consumed.
            runner.freeze(spec)
            report = comparator.compare_holdout()
        else:
            report = comparator.compare()
    else:
        report = dict(trial=runner.trial(spec))
        if args.final:
            report['final'] = runner.final(runner.freeze(spec))
    encoded = json.dumps(report, indent=2, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name+'.tmp')
    temporary.write_text(encoded, encoding='utf-8')
    temporary.replace(args.output)
    if args.compare:
        print(json.dumps(dict(label=report['label'], output=str(args.output),
                              comparison_id=report['comparison_id'],
                              split=report['conditions']['split'])))
    else:
        print(json.dumps(dict(label='backtest', output=str(args.output), final_consumed=args.final)))


if __name__ == '__main__':
    main()

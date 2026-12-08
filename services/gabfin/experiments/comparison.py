"""Research-only comparison of an AI arm against the approved rules baseline.

The comparison answers one question: on the *same* frozen dataset, the *same*
chronological split, the *same* execution costs and the *same* benchmark, does
the AI arm add anything over the rules baseline?

Rules that this module holds to:

* **Research only.** Nothing here deploys, orders, or grants authority. There
  is no OMS, broker or executor import, and every scorecard keeps the existing
  ``deployment_gate = G7_not_passed`` label.
* **Causal AI input.** The AI model is shown a strict prefix of the frozen
  dataset: the bars up to and including the decision bar, and nothing after it.
  The context object carries no future price, and the comparator refuses a
  context whose window is not a prefix of the dataset.
* **No implicit model calls.** The AI arm needs an injected
  :class:`AiSignalModel`. Without one the comparison is refused; the module
  never reaches a provider, never spends money, and never falls back to a
  secret default.
* **Persistent evidence.** Both arms are recorded in the append-only
  :class:`~gabfin.experiments.audit.ExperimentAudit`, and the comparison itself
  is stored as one immutable record keyed by the dataset and the comparison
  conditions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from contextlib import contextmanager
from typing import Protocol, Sequence

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.datasets import FrozenDataset
from gabfin.experiments.engine_protocol import DailyKernelAdapter, ExperimentSpec
from gabfin.experiments.kernel import Bar, BacktestConfig, Signal
from gabfin.experiments.metrics import compare_benchmark
from gabfin.experiments.runner import ResearchRunner, TemporalPlan, canonical, digest
from gabfin.experiments.scorecard import build_scorecard, holdout_content_key
from gabfin.strategies.baselines import VERSION as RULES_VERSION
from gabfin.strategies.baselines import StrategySpec

COMPARISON_LABEL = 'research_comparison'
RULES_ARM = f'rules:{RULES_VERSION}'

#: Origin of a signal the model produced itself.
ORIGIN_AI_DECISION = 'ai_decision'

#: Origin of a signal the comparator scheduled because the declared holding
#: horizon was reached. The horizon is the owner's limit, so a forced exit is
#: never recorded as the model's own answer.
ORIGIN_HORIZON_EXIT = 'horizon_exit'


def _json(value: dict) -> str:
    """Encode evidence for the ledger. Stable order, no NaN."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class ComparisonArm:
    """The two arms of a comparison. Both are scored on identical inputs."""

    RULES = 'rules'
    AI = 'ai'

    ALL = (RULES, AI)

#: Every reason a comparison may be refused. Stable tokens: a caller may
#: branch on them and an operator may show them.
COMPARISON_REASONS = frozenset({
    'model_required',
    'invalid_ai_decision',
    'ai_model_failed',
    'comparison_already_recorded',
    'rules_baseline_not_frozen',
    'rules_spec_mismatch',
    'holdout_already_consumed',
})


class ComparisonRejected(RuntimeError):
    """A comparison was refused. `reasons` holds stable reason tokens."""

    def __init__(self, reasons: Sequence[str], message: str = ''):
        self.reasons = tuple(reasons)
        super().__init__(message or ';'.join(self.reasons) or 'comparison_rejected')


@dataclass(frozen=True)
class AiDecision:
    """One AI decision for one decision bar.

    `side` is the same vocabulary the daily kernel understands: ``long``,
    ``short`` or ``flat``. `reason` is evidence for a human, never an
    instruction to an execution path.
    """

    side: str
    reason: str = ''
    available_at: date | None = None


@dataclass(frozen=True)
class AiContext:
    """Everything the AI arm is allowed to see.

    The window is a strict prefix of the frozen dataset. `as_of` is the close
    of the decision bar, so a decision may only become actionable after that
    bar has closed, exactly like a daily rule signal.
    """

    bars: tuple[Bar, ...]
    as_of: date
    decision_day: date
    execution_config: BacktestConfig
    max_holding_bars: int
    model_version: str

    def __post_init__(self):
        if not self.bars:
            raise ValueError('AI context needs at least one bar')
        if self.bars[-1].day != self.decision_day:
            raise ValueError('AI context must end on the decision day')
        if self.as_of != self.decision_day:
            raise ValueError('AI context as_of must be the decision day')
        if self.max_holding_bars < 1:
            raise ValueError('AI context needs a positive holding horizon')


class AiSignalModel(Protocol):
    """The seam an AI arm plugs into.

    A production implementation may call a provider; a test uses a scripted
    stand-in. The comparator never constructs one itself.
    """

    version: str

    def decide(self, context: AiContext) -> AiDecision: ...


class ComparisonLedger:
    """The append-only record of what was compared, and on what.

    The ledger lives in the audit's own store, so the comparison evidence
    sits beside the trial evidence and the holdout reservation rather than
    in a second database that could drift from the first.

    The ledger owns three questions the comparator must answer before it
    scores anything:

    * was a baseline frozen for this dataset, and which one,
    * was the final holdout already consumed,
    * has a comparison already been recorded for this dataset.

    The comparison record itself is immutable once written: a dataset may
    carry one comparison, and a second attempt is refused.
    """

    def __init__(self, audit: ExperimentAudit):
        self.audit = audit
        with self._connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS experiment_comparisons (
                    dataset TEXT PRIMARY KEY, metrics TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS comparisons_no_delete BEFORE DELETE ON experiment_comparisons
                    BEGIN SELECT RAISE(ABORT, 'immutable comparison'); END;
                CREATE TRIGGER IF NOT EXISTS comparisons_no_update BEFORE UPDATE ON experiment_comparisons
                    BEGIN SELECT RAISE(ABORT, 'immutable comparison'); END;
            ''')

    @contextmanager
    def _connect(self):
        with self.audit._connect() as conn:
            yield conn

    def frozen_spec(self, dataset: str) -> dict | None:
        """The frozen baseline parameters for a dataset, or None."""
        with self._connect() as conn:
            row = conn.execute('SELECT parameters FROM experiment_freezes WHERE dataset=?',
                               (dataset,)).fetchone()
        return json.loads(row[0]) if row else None

    def holdout_consumed(self, dataset: str) -> bool:
        """Whether a holdout was already reserved for a dataset."""
        with self._connect() as conn:
            return bool(conn.execute('SELECT 1 FROM experiment_holdouts WHERE dataset=?',
                                     (dataset,)).fetchone())

    def comparison(self, dataset: str) -> dict | None:
        """The recorded comparison for a dataset, or None."""
        with self._connect() as conn:
            row = conn.execute('SELECT metrics FROM experiment_comparisons WHERE dataset=?',
                               (dataset,)).fetchone()
        return json.loads(row[0]) if row else None

    def record(self, dataset: str, report: dict) -> None:
        """Record the comparison for a dataset. A dataset carries one only."""
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM experiment_comparisons WHERE dataset=?',
                            (dataset,)).fetchone():
                raise ComparisonRejected(('comparison_already_recorded',),
                                         'This dataset already carries a comparison')
            conn.execute('INSERT INTO experiment_comparisons(dataset,metrics) VALUES(?,?)',
                         (dataset, _json(report)))


def _ai_version(model: AiSignalModel) -> str:
    version = getattr(model, 'version', None)
    if not isinstance(version, str) or not version.strip():
        raise ComparisonRejected(('invalid_ai_decision',), 'The AI model has no version')
    return version.strip()


def _validate_decision(decision: AiDecision, decision_day: date) -> AiDecision:
    if not isinstance(decision, AiDecision):
        raise ComparisonRejected(('invalid_ai_decision',), 'The AI model returned no decision')
    if decision.side not in {'long', 'short', 'flat'}:
        raise ComparisonRejected(('invalid_ai_decision',), 'The AI decision side is unknown')
    available = decision.available_at or decision_day
    # A decision may never be dated before the bar it was made from.
    if available < decision_day:
        raise ComparisonRejected(('invalid_ai_decision',), 'The AI decision predates its bar')
    if available != decision_day:
        raise ComparisonRejected(('invalid_ai_decision',), 'The AI decision must use its own bar')
    return replace(decision, available_at=available)


def causal_window(bars: Sequence[Bar], index: int) -> tuple[Bar, ...]:
    """The only window an AI arm may see for a decision on `index`.

    The result is a strict prefix of `bars`: every bar up to and including the
    decision bar, and nothing after it. The function checks the prefix
    property rather than assuming it, so a caller that assembles the window
    some other way still cannot smuggle a future price into the model.
    """
    if index < 0 or index >= len(bars):
        raise ValueError('Decision bar is out of range')
    window = tuple(bars[:index + 1])
    if not window:
        raise ValueError('An AI context needs at least one bar')
    if window[-1] is not bars[index]:
        raise ValueError('The AI window must end on the decision bar')
    if tuple(window) != tuple(bars[:index + 1]):
        raise ValueError('The AI window must be a prefix of the dataset')
    if any(bar.day > window[-1].day for bar in window):
        raise ValueError('The AI window must not contain a future bar')
    return window


def _trade_holding_periods(result, bars: Sequence[Bar]) -> list[dict]:
    """The holding period of every closed trade, in bars.

    The holding period is counted in trading bars between the entry and the
    exit, so a reader can check a declared horizon against the evidence
    without re-running the kernel.
    """
    index_by_day = {bar.day: index for index, bar in enumerate(bars)}
    periods = []
    for trade in result.trades:
        entry = index_by_day.get(trade.entry_day)
        exit_ = index_by_day.get(trade.exit_day)
        held = None if entry is None or exit_ is None else exit_ - entry
        periods.append(dict(entry_day=trade.entry_day.isoformat(),
                            exit_day=trade.exit_day.isoformat(),
                            side=trade.side, holding_bars=held))
    return periods


class AIComparator:
    """Compare an AI arm with the approved rules baseline on frozen data.

    The comparator owns no data of its own: it uses the dataset, the temporal
    plan, the execution costs and the benchmark it is given, and it scores
    both arms with the same authoritative daily adapter.
    """

    def __init__(self, audit: ExperimentAudit, dataset: FrozenDataset, plan: TemporalPlan,
                 config: BacktestConfig, *, rules_spec: StrategySpec,
                 model: AiSignalModel | None = None, benchmark: FrozenDataset | None = None,
                 max_holding_bars: int | None = None):
        self.audit = audit
        self.dataset = dataset
        self.plan = plan
        self.config = config
        self.rules_spec = rules_spec
        self.model = model
        self.benchmark = benchmark
        self.max_holding_bars = max_holding_bars or rules_spec.max_holding_bars
        if self.max_holding_bars < 1:
            raise ValueError('The AI holding horizon must be positive')
        if self.max_holding_bars > plan.horizon:
            # A label that reaches past the purge horizon would look into the
            # test window. The comparison refuses rather than blur it.
            raise ValueError('The purge horizon must cover the AI holding horizon')
        if benchmark is not None:
            if benchmark.provenance.get('symbol') != 'SPY':
                raise ValueError('Benchmark must identify SPY')
            if tuple(b.day for b in benchmark.bars) != tuple(b.day for b in dataset.bars):
                raise ValueError('Benchmark dates must be aligned')
        self.ranges = plan.ranges(len(dataset.bars))
        self.audit.assert_unseen(dataset.family, dataset.bars[0].day, dataset.bars[-1].day)
        # The ledger lives in the audit's own store, so the comparison
        # evidence sits beside the trial evidence.
        self.ledger = ComparisonLedger(audit)
        # The runner is built once, before any holdout is reserved. Building
        # it later would trip the runner's own "unseen data" guard against the
        # very holdout this comparison is about to reserve.
        self._research_runner = ResearchRunner(self.audit, self.dataset, self.plan, self.config,
                                               benchmark=self.benchmark)

    # ------------------------------------------------------------- helpers

    def _runner(self) -> ResearchRunner:
        """The rules arm is scored by the existing research runner."""
        return self._research_runner

    def _rules_score(self, indices) -> dict:
        runner = self._runner()
        card = runner._score(self.rules_spec, indices)
        card['dataset_hash'] = self.dataset.dataset_hash
        card['arm'] = ComparisonArm.RULES
        return card

    def _ai_signals(self, indices) -> tuple[Signal, ...]:
        """Ask the AI model for a decision on every bar it may act on.

        The model is shown a strict prefix of the dataset: the bars up to and
        including the decision bar. It cannot see a future price, because a
        future price is not in the window it is handed.

        The arm is a complete strategy, not a one-way entry signal:

        * An answer of ``flat`` is an exit. It is passed to the kernel like
          any other decision, so a position the model no longer wants is
          closed instead of being stranded until the end of the window.
        * While a position is open the model may only close it early. It may
          not open a second position, so the arm never pyramids.
        * The declared holding horizon is a hard cap. When it is reached the
          comparator schedules the exit itself, because the horizon is the
          owner's declared limit and not a request the model may decline.

        Every signal carries its origin so the evidence never attributes a
        forced exit to the model.
        """
        if self.model is None:
            raise ComparisonRejected(('model_required',),
                                     'An AI arm needs an injected model')
        version = _ai_version(self.model)
        signals: list[tuple[Signal, str]] = []
        # The bar at which the open position must be closed, or None while flat.
        open_until: int | None = None
        for index in indices:
            window = causal_window(self.dataset.bars, index)
            context = AiContext(
                bars=window,
                as_of=window[-1].day,
                decision_day=window[-1].day,
                execution_config=self.config,
                max_holding_bars=self.max_holding_bars,
                model_version=version,
            )
            if open_until is not None and index >= open_until:
                # The declared horizon is reached. The exit is the owner's
                # limit, not the model's answer, and it is labelled as such.
                signals.append((Signal(context.decision_day, 'flat',
                                       available_at=context.decision_day),
                                ORIGIN_HORIZON_EXIT))
                open_until = None
                continue
            try:
                decision = self.model.decide(context)
            except ComparisonRejected:
                raise
            except Exception:
                raise ComparisonRejected(('ai_model_failed',),
                                         'The AI model did not return a decision') from None
            decision = _validate_decision(decision, context.decision_day)
            if decision.side == 'flat':
                signals.append((Signal(context.decision_day, 'flat',
                                       available_at=context.decision_day),
                                ORIGIN_AI_DECISION))
                open_until = None
                continue
            if open_until is not None:
                # A position is already open inside its horizon. The model
                # may only close it; a second entry is not pyramiding.
                continue
            signals.append((Signal(context.decision_day, decision.side,
                                   available_at=context.decision_day),
                            ORIGIN_AI_DECISION))
            open_until = index + self.max_holding_bars
        return tuple(signals)

    def _ai_score(self, indices, signals) -> dict:
        bars = tuple(self.dataset.bars[i] for i in indices)
        experiment = DailyKernelAdapter().run_experiment(
            ExperimentSpec(bars, tuple(signal for signal, _ in signals), self.config,
                           holdout_content_key(bars)))
        card = build_scorecard(experiment.result, bars, self.config)
        card['engine_version'] = experiment.engine_version
        card['dataset_hash'] = self.dataset.dataset_hash
        card['arm'] = ComparisonArm.AI
        card['benchmark'] = (compare_benchmark(experiment.result, bars,
            tuple(self.benchmark.bars[i] for i in indices), self.config, symbol='SPY')
            if self.benchmark else {'status': 'unavailable_no_archived_SPY'})
        card['ai_signals'] = [dict(day=signal.day.isoformat(), side=signal.side,
                                   available_at=(signal.available_at or signal.day).isoformat(),
                                   origin=origin)
                              for signal, origin in signals]
        card['ai_trades'] = _trade_holding_periods(experiment.result, bars)
        return card

    # -------------------------------------------------------------- public

    def compare(self, *, ai_max_holding_bars: int | None = None) -> dict:
        """Score both arms on the validation window and persist the evidence.

        The validation window is the tuning window of the existing runner, so
        comparing here does not consume the final holdout.

        `ai_max_holding_bars` overrides the AI arm's declared holding
        horizon. The horizon may never exceed the purge horizon, because a
        label that reaches past it would look into the test window.
        """
        horizon = self.max_holding_bars if ai_max_holding_bars is None else ai_max_holding_bars
        if horizon < 1:
            raise ValueError('The AI holding horizon must be positive')
        if horizon > self.plan.horizon:
            raise ValueError('The purge horizon must cover the AI holding horizon')
        if self.model is None:
            raise ComparisonRejected(('model_required',), 'An AI arm needs an injected model')
        if self.ledger.comparison(self.dataset.dataset_hash) is not None:
            raise ComparisonRejected(('comparison_already_recorded',),
                                     'This dataset already carries a comparison')
        previous_horizon = self.max_holding_bars
        self.max_holding_bars = horizon
        try:
            _, validation, _ = self.ranges
            rules_card = self._rules_score(validation)
            signals = self._ai_signals(validation)
            ai_card = self._ai_score(validation, signals)
            report = self._report(rules_card, ai_card, split='validation')
            # The trials are written while the override is still in force, so
            # the ledger records the horizon that actually scored the arm.
            self._record_arm_trials(rules_card, ai_card, split='validation')
        finally:
            self.max_holding_bars = previous_horizon
        self.ledger.record(self.dataset.dataset_hash, report)
        return report

    def compare_holdout(self) -> dict:
        """Consume the final holdout once and persist the comparison.

        The holdout is reserved *before* it is scored, so a crash or a refusal
        leaves it consumed. The reservation is what makes the comparison
        out-of-sample evidence rather than another look at tuning data.
        """
        if self.model is None:
            raise ComparisonRejected(('model_required',), 'An AI arm needs an injected model')
        if self.ledger.frozen_spec(self.dataset.dataset_hash) is None:
            raise ComparisonRejected(('rules_baseline_not_frozen',),
                                     'The rules baseline must be frozen first')
        self._assert_frozen_rules_spec()
        if self.ledger.comparison(self.dataset.dataset_hash) is not None:
            raise ComparisonRejected(('comparison_already_recorded',),
                                     'This dataset already carries a comparison')
        _, _, holdout = self.ranges
        key = self._holdout_key()
        if self.ledger.holdout_consumed(key):
            raise ComparisonRejected(('holdout_already_consumed',),
                                     'The final holdout was already consumed')
        bars = self.dataset.bars
        self.audit.reserve_interval(self.dataset.family, bars[holdout.start].day,
                                    bars[holdout.stop - 1].day, key, RULES_ARM,
                                    asdict(self.rules_spec), research_start=bars[0].day)
        try:
            rules_card = self._rules_score(holdout)
            signals = self._ai_signals(holdout)
            ai_card = self._ai_score(holdout, signals)
            report = self._report(rules_card, ai_card, split='holdout')
        except BaseException:
            # The holdout stays consumed even when the comparison fails.
            raise
        report['holdout_range'] = [bars[holdout.start].day.isoformat(),
                                   bars[holdout.stop - 1].day.isoformat()]
        report['dataset_key'] = key
        self.audit.persist_reserved_result(key, report)
        self.ledger.record(self.dataset.dataset_hash, report)
        return report

    # ------------------------------------------------------------ internals

    def _assert_frozen_rules_spec(self) -> None:
        """Refuse a rules spec that is not the one that was frozen.

        A freeze binds the dataset to one approved baseline identity. The
        holdout may only score that baseline, so a comparator holding a
        different spec is refused rather than allowed to produce
        out-of-sample evidence for an unapproved strategy.

        Re-freezing is the check: the ledger refuses a second freeze whose
        binding differs from the one already recorded.
        """
        try:
            self._runner().freeze(self.rules_spec)
        except PermissionError:
            raise ComparisonRejected(('rules_spec_mismatch',),
                                     'The rules spec is not the frozen baseline') from None

    def _record_arm_trials(self, rules_card: dict, ai_card: dict, *, split: str) -> None:
        """Record both arms as ordinary trials in the append-only ledger.

        Each arm keeps its own identity, so a later reader can tell which
        scorecard came from the rules baseline and which from the AI arm.
        """
        parameters = dict(split=split, temporal_plan=asdict(self.plan),
                          execution_config=canonical(asdict(self.config)))
        self.audit.record_trial(self.dataset.dataset_hash, RULES_ARM,
                                dict(parameters, strategy=asdict(self.rules_spec)),
                                canonical(rules_card))
        self.audit.record_trial(self.dataset.dataset_hash, f'ai:{_ai_version(self.model)}',
                                dict(parameters, ai_max_holding_bars=self.max_holding_bars),
                                canonical(ai_card))

    def _holdout_key(self) -> str:
        holdout = self.ranges[2]
        return 'comparison:' + digest(dict(dataset=self.dataset.dataset_hash,
                                           holdout=[holdout.start, holdout.stop]))

    def _report(self, rules_card: dict, ai_card: dict, *, split: str) -> dict:
        rules_card = canonical(rules_card)
        ai_card = canonical(ai_card)
        rules_return = Decimal(str(rules_card['total_return']))
        ai_return = Decimal(str(ai_card['total_return']))
        conditions = dict(
            dataset_hash=self.dataset.dataset_hash,
            dataset_family=self.dataset.family,
            provenance=dict(self.dataset.provenance),
            execution_config=canonical(asdict(self.config)),
            temporal_plan=asdict(self.plan),
            split=split,
            benchmark_dataset_hash=self.benchmark.dataset_hash if self.benchmark else None,
            ai_model_version=getattr(self.model, 'version', None),
            ai_max_holding_bars=self.max_holding_bars,
            rules_spec=asdict(self.rules_spec),
        )
        comparison_id = 'comparison-v1:' + sha256(json.dumps(
            dict(conditions=conditions, rules=rules_card, ai=ai_card),
            sort_keys=True, allow_nan=False, default=str).encode()).hexdigest()
        limitations = [
            'daily_regular_session_only',
            'no_margin_locate_or_dividends',
            'ai_arm_is_a_research_signal_source_not_an_approved_strategy',
            'comparison_is_backtest_only_and_does_not_establish_deployment_readiness',
            'ai_training_memory_may_contaminate_out_of_sample_evidence',
        ]
        if min(int(rules_card.get('bar_count', 0) or 0), int(ai_card.get('bar_count', 0) or 0)) < 60:
            limitations.append('sample_size_warning')
        report = dict(
            label=COMPARISON_LABEL,
            comparison_id=comparison_id,
            live_performance=False,
            deployment_gate='G7_not_passed',
            execution_authority='none',
            conditions=conditions,
            arms={'rules': rules_card, 'ai': ai_card},
            delta=dict(
                total_return=str(ai_return - rules_return),
                ai_beats_rules=ai_return > rules_return,
                max_drawdown_difference=str(Decimal(str(ai_card['max_drawdown']))
                                            - Decimal(str(rules_card['max_drawdown']))),
                trade_count_difference=int(ai_card['trade_count']) - int(rules_card['trade_count']),
            ),
            limitations=limitations,
        )
        return canonical(report)

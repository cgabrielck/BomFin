"""Deterministic protection decisions over a borrowed local market feed."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_CEILING
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from gabfin.ops.notifications import Alert

NY = ZoneInfo('America/New_York')
BENCHMARKS = frozenset({'SPY', 'QQQ'})
NEGATIVE_EVENTS = frozenset({
    'bankruptcy', 'delisting', 'auditor_resignation', 'dilutive_offering', 'accounting_restatement',
})


@dataclass(frozen=True)
class SentinelConfig:
    spy_drop: Decimal = Decimal('0.025')
    qqq_drop: Decimal = Decimal('0.03')
    stock_drop: Decimal = Decimal('0.05')
    volume_ratio: Decimal = Decimal('3')
    limit_offset: Decimal = Decimal('0.0175')
    macro_mode: Literal['half_unprotected', 'flatten_unprotected'] = 'half_unprotected'
    quote_age: timedelta = timedelta(seconds=5)
    opening_window: timedelta = timedelta(minutes=3)
    opening_noise: timedelta = timedelta(seconds=5)
    opening_gap: Decimal = Decimal('0.005')

    def __post_init__(self):
        fractions = (self.spy_drop, self.qqq_drop, self.stock_drop, self.opening_gap)
        if (any(not value.is_finite() or not 0 < value < 1 for value in fractions)
                or not self.limit_offset.is_finite()
                or not Decimal('0.015') <= self.limit_offset <= Decimal('0.020')
                or not self.volume_ratio.is_finite() or self.volume_ratio <= 1
                or self.macro_mode not in ('half_unprotected', 'flatten_unprotected')
                or self.quote_age <= timedelta(0)
                or not timedelta(seconds=1) <= self.opening_noise < self.opening_window
                or not timedelta(minutes=1) <= self.opening_window <= timedelta(minutes=3)):
            raise ValueError('invalid_sentinel_config')


@dataclass(frozen=True)
class Holding:
    entry_id: UUID
    symbol: str
    quantity: Decimal
    stop: Decimal
    principal_risk: Decimal


@dataclass(frozen=True)
class MarketMark:
    bid: Decimal
    at: datetime
    previous_close: Decimal | None = None
    regular_open: Decimal | None = None
    volume_ratio: Decimal | None = None


@dataclass(frozen=True)
class NewsEvidence:
    symbol: str
    category: str
    story_id: str
    source: str
    kind: Literal['sec_8k', 'wire']
    at: datetime
    verified: bool


@dataclass(frozen=True)
class TradingStatus:
    symbol: str
    code: Literal['T1', 'resumed']
    at: datetime


@dataclass(frozen=True)
class MarketFrame:
    marks: Mapping[str, MarketMark]
    news: Sequence[NewsEvidence] = ()
    statuses: Sequence[TradingStatus] = ()


@dataclass(frozen=True)
class ProtectiveExit:
    reason: str
    quantity: Decimal
    limit_price: Decimal


@dataclass
class SentinelResult:
    cancel_buys: bool = False
    cancel_symbols: frozenset[str] = frozenset()
    manual_symbols: frozenset[str] = frozenset()
    exits: dict[UUID, ProtectiveExit] = field(default_factory=dict)
    pending: set[UUID] = field(default_factory=set)
    alerts: list[Alert] = field(default_factory=list)
    marks: dict[str, MarketMark] = field(default_factory=dict)


def _positive(value: Decimal | None) -> bool:
    return value is not None and value.is_finite() and value > 0


def _fresh(at: datetime, now: datetime, age: timedelta) -> bool:
    return at.tzinfo is not None and now - age <= at <= now


def _fell(mark: MarketMark, limit: Decimal) -> bool:
    return any(_positive(reference) and mark.bid <= reference * (1 - limit)
               for reference in (mark.previous_close, mark.regular_open))


class BlackSwanSentinel:
    """The feed supplies authenticated status and verified story provenance.

    A call only reads the symbols requested by the executor. The sentinel owns
    no transport and never transforms an unverified headline into evidence.
    """

    def __init__(
        self, feed: Callable[[frozenset[str]], MarketFrame], *,
        config: SentinelConfig | None = None, state: Mapping | None = None,
        save_state: Callable[[dict], None] | None = None,
    ):
        self.feed = feed
        self.config = config or SentinelConfig()
        self._macro_day = None
        self._statuses: dict[str, TradingStatus] = {}
        self._news: dict[tuple[str, str, str, str], NewsEvidence] = {}
        self._opening_samples: dict[UUID, datetime] = {}
        self._targets: dict[UUID, tuple[str, Decimal]] = {}
        self._reported_halts: dict[str, datetime] = {}
        self._benchmark_times: dict[str, datetime] = {}
        self._save_state = save_state
        if state:
            self._macro_day = date.fromisoformat(state['macro_day']) if state.get('macro_day') else None
            for symbol, (code, raw_at) in state['statuses'].items():
                at = datetime.fromisoformat(raw_at)
                if code not in ('T1', 'resumed') or at.tzinfo is None:
                    raise ValueError('invalid_sentinel_state')
                self._statuses[symbol] = TradingStatus(symbol, code, at)
            for entry, (reason, raw_qty) in state['targets'].items():
                qty = Decimal(raw_qty)
                if reason not in ('macro_crash', 'hard_negative', 'opening_gap') or not qty.is_finite() or qty < 0:
                    raise ValueError('invalid_sentinel_state')
                self._targets[UUID(entry)] = (reason, qty)
        self._saved_state = self._state()

    def _state(self):
        return {
            'macro_day': self._macro_day.isoformat() if self._macro_day is not None else None,
            'statuses': {symbol: (status.code, status.at.isoformat()) for symbol, status in self._statuses.items()},
            'targets': {str(entry): (reason, str(qty)) for entry, (reason, qty) in self._targets.items()},
        }

    def _persist(self):
        state = self._state()
        if self._save_state is not None and state != self._saved_state:
            self._save_state(state)
            self._saved_state = state

    def block_entries(self, symbol: str, now: datetime) -> bool:
        return self._macro_day == now.astimezone(NY).date() or self._restricted(symbol, now)

    def benchmark_coverage(self, now: datetime) -> bool:
        return all(symbol in self._benchmark_times and _fresh(self._benchmark_times[symbol], now, self.config.quote_age)
                   for symbol in BENCHMARKS)

    def _restricted(self, symbol: str, now: datetime) -> bool:
        status = self._statuses.get(symbol)
        return status is not None and (
            status.code == 'T1' or now < status.at + timedelta(minutes=1)
        )

    def opening_window(self, now: datetime) -> bool:
        local = now.astimezone(NY)
        opened = local.replace(hour=9, minute=30, second=0, microsecond=0)
        return timedelta(0) <= local - opened < self.config.opening_window

    def limit_price(self, mark: MarketMark) -> Decimal | None:
        raw = mark.bid * (1 - self.config.limit_offset)
        tick = Decimal('0.01') if raw >= 1 else Decimal('0.0001')
        price = raw.quantize(tick, rounding=ROUND_CEILING)
        ceiling = mark.bid * Decimal('0.985')
        if price > ceiling:
            price -= tick
        return price if mark.bid * Decimal('0.980') <= price <= ceiling else None

    def _gap(self, holding: Holding, mark: MarketMark, now: datetime) -> bool:
        opened = now.astimezone(NY).replace(hour=9, minute=30, second=0, microsecond=0)
        if (not self.opening_window(now) or mark.at < opened + self.config.opening_noise
                or not _positive(mark.regular_open)
                or mark.regular_open > holding.stop * (1 - self.config.opening_gap)
                or mark.bid > holding.stop):
            self._opening_samples.pop(holding.entry_id, None)
            return False
        prior = self._opening_samples.get(holding.entry_id)
        self._opening_samples[holding.entry_id] = max(prior or mark.at, mark.at)
        return prior is not None and timedelta(0) < mark.at - prior <= self.config.quote_age

    def _verified_symbols(self, events, held, now):
        retention = timedelta(hours=24)
        self._news = {key: event for key, event in self._news.items()
                      if event.symbol in held and _fresh(event.at, now, retention)}
        for event in events:
            if (event.symbol in held and event.verified and event.story_id and event.source
                    and event.category in NEGATIVE_EVENTS and _fresh(event.at, now, retention)):
                source = event.source.strip().casefold()
                if source and (event.kind == 'wire' or (event.kind == 'sec_8k' and source == 'sec')):
                    key = (event.symbol, event.category, event.story_id, source)
                    previous = self._news.get(key)
                    if previous is None or event.at >= previous.at:
                        self._news[key] = event
        counts: dict[tuple[str, str, str], int] = {}
        verified = set()
        for key, event in self._news.items():
            story = key[:3]
            counts[story] = counts.get(story, 0) + 1
            if event.kind == 'sec_8k' or counts[story] >= 2:
                verified.add(event.symbol)
        return verified

    def poll(self, positions: Sequence[Holding], now: datetime, *, regular: bool = True) -> SentinelResult:
        day = now.astimezone(NY).date()
        holdings = tuple(holding for holding in positions if holding.quantity > 0)
        held = {holding.symbol for holding in holdings}
        ids = {holding.entry_id for holding in holdings}
        self._targets = {key: target for key, target in self._targets.items()
                         if key in ids and (target[0] != 'macro_crash' or self._macro_day == day)}
        self._opening_samples = {key: at for key, at in self._opening_samples.items()
                                 if key in ids and _fresh(at, now, self.config.quote_age)}
        scope = held | BENCHMARKS
        frame = self.feed(scope)
        result = SentinelResult()
        self._benchmark_times = {}
        halts = [status for status in self._statuses.values()
                 if status.code == 'T1' and self._reported_halts.get(status.symbol) != status.at]
        valid_statuses = (event for event in frame.statuses if event.at.tzinfo is not None)
        for status in sorted(valid_statuses, key=lambda event: event.at):
            if (status.symbol not in scope and status.symbol not in self._statuses
                    or status.code not in ('T1', 'resumed') or status.at > now):
                continue
            prior = self._statuses.get(status.symbol)
            if prior is not None and status.at <= prior.at:
                continue
            if status.code == 'resumed' and (prior is None or prior.code != 'T1'):
                continue
            self._statuses[status.symbol] = status
            if status.code == 'T1':
                halts.append(status)
        result.cancel_symbols = frozenset(symbol for symbol, state in self._statuses.items() if state.code == 'T1')
        for status in halts:
            result.alerts.append(Alert(
                f'sentinel-halt:{status.symbol}:{status.at.isoformat()}', 'swing_t1_halt',
                'swing_sentinel', status.at, detail=f'{status.symbol} 收到停牌通報，已啟動持倉保護程序。',
            ))
        result.manual_symbols = frozenset(symbol for symbol in self._statuses
                                          if self._restricted(symbol, now)) - result.cancel_symbols
        verified = self._verified_symbols(frame.news, held, now)
        if not regular:
            self._persist()
            self._reported_halts = {symbol: self._statuses[symbol].at for symbol in result.cancel_symbols}
            return result

        marks = {symbol: mark for symbol, mark in frame.marks.items()
                 if symbol in scope and _positive(mark.bid) and _fresh(mark.at, now, self.config.quote_age)}
        result.marks = marks
        self._benchmark_times = {
            symbol: mark.at for symbol, mark in marks.items()
            if symbol in BENCHMARKS and symbol not in result.cancel_symbols | result.manual_symbols
            and (_positive(mark.previous_close) or _positive(mark.regular_open))
        }
        limits = {'SPY': self.config.spy_drop, 'QQQ': self.config.qqq_drop}
        if self._macro_day != day:
            benchmark = next((symbol for symbol, limit in limits.items()
                              if symbol in marks and symbol not in result.cancel_symbols
                              and _fell(marks[symbol], limit)), None)
            if benchmark:
                self._macro_day = day
                result.alerts.append(Alert(
                    f'sentinel-macro:{day}', 'swing_macro_crash', 'swing_sentinel', now,
                    detail=f'{benchmark} 急跌，暫停新買單並依設定處理未保本持倉。',
                ))
        result.cancel_buys = self._macro_day == day

        for holding in holdings:
            key, symbol = holding.entry_id, holding.symbol
            if symbol in result.cancel_symbols or symbol in result.manual_symbols:
                continue
            mark = marks.get(symbol)
            if mark and symbol in verified and (
                _fell(mark, self.config.stock_drop) or
                (_positive(mark.volume_ratio) and mark.volume_ratio >= self.config.volume_ratio)
            ):
                self._targets[key] = ('hard_negative', Decimal(0))
            elif mark and self._gap(holding, mark, now) and self._targets.get(key, (None,))[0] != 'hard_negative':
                self._targets[key] = ('opening_gap', Decimal(0))
            elif key not in self._targets and result.cancel_buys and holding.principal_risk > 0:
                reduction = holding.quantity if self.config.macro_mode == 'flatten_unprotected' else (
                    min(holding.quantity, (holding.quantity / 2).to_integral_value(rounding=ROUND_CEILING))
                )
                self._targets[key] = ('macro_crash', holding.quantity - reduction)

            reason, target = self._targets.get(key, ('', holding.quantity))
            quantity = holding.quantity - target
            if quantity <= 0:
                continue
            result.pending.add(key)
            if mark and (price := self.limit_price(mark)) is not None:
                result.exits[key] = ProtectiveExit(reason, quantity, price)
        self._persist()
        # Re-enqueue active halts after restart. The durable alert queue deduplicates by key.
        self._reported_halts = {symbol: self._statuses[symbol].at for symbol in result.cancel_symbols}
        return result

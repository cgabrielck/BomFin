"""Persistent shared model budget and reservation authority.

This module is the single place that decides whether a model call may
happen, and what it costs. It exists because the design says so:

* Section 8.1 requires every model/tool call to record usage, elapsed
  time, price version and error, and requires this month's spend plus
  the reserved cost of pending work to stay under an approved cap. It
  also says that without pricing information only an explicitly approved
  trial allowance may be used, and that no claim of controlled cost may
  be made.
* Section 12 and U17 set HK$400 per month in total, of which the
  research-model share is a *proposal*, not a supplier quote and not an
  approved purchase.

Nothing here invents a price or a cap. Both arrive as configuration, and
an absent or unusable one stops the run rather than silently allowing
unbounded spend.

The ledger is durable and shared: research and a future chat path open
the same database and see the same holds. A reservation is taken before
the call and settled after it, so two concurrent callers cannot both pass
the cap. A call that crashes, times out or otherwise fails to report
usage leaves its hold in place as *unknown*; it is never counted as zero
spend, because a timed-out provider call may still have been billed.

Amounts are exact `Decimal` throughout. Nothing is rounded into a
different number than the caller asked for.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Every reason a reservation may be refused. These are stable tokens:
#: a caller may branch on them and a UI may show them. They never carry
#: a price, a currency amount from a provider, a URL or a credential.
BUDGET_REASONS = frozenset({
    'budget_exhausted',
    'cap_not_configured',
    'price_unknown',
    'diagnostic_exhausted',
    'reservation_not_found',
    'reservation_not_reserved',
    'usage_invalid',
})

#: The version label of a model reply that carries no provider usage.
UNAVAILABLE_MODEL_VERSION = 'unavailable'

_TOKENS_PER_MILLION = Decimal(1_000_000)


class BudgetConfigError(ValueError):
    """The budget configuration itself is unusable.

    Raised while the authority is built, so a bad cap or a malformed
    price table never becomes a runtime surprise. The message names the
    problem and carries no value.
    """

    def __init__(self, reasons: tuple[str, ...] = (), message: str = ''):
        self.reasons = tuple(reasons)
        super().__init__(message or 'budget_configuration_invalid')


class ReservationRejected(RuntimeError):
    """A reservation could not be taken or could not be settled.

    `reasons` holds stable tokens from `BUDGET_REASONS`. `remaining` is
    what was still available at the moment of refusal, so a caller can
    tell "the cap is gone" from "this model has no price".
    """

    def __init__(self, reasons: tuple[str, ...], *, remaining: Decimal | None = None):
        self.reasons = tuple(reasons)
        self.remaining = remaining
        super().__init__(';'.join(self.reasons) or 'budget_rejected')


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, validate_default=True)


def _decimal_text(value: Decimal) -> str:
    return format(value, 'f')


class ModelPrice(_Strict):
    """The price of one model, per million tokens, in one currency."""

    input_per_million: Decimal = Field(gt=Decimal('0'))
    output_per_million: Decimal = Field(gt=Decimal('0'))

    @field_validator('input_per_million', 'output_per_million', mode='before')
    @classmethod
    def _exact_decimal(cls, value: Any) -> Any:
        # A float would make the cost inexact; refuse it rather than
        # quietly rounding money.
        if isinstance(value, float):
            raise ValueError('Prices must be exact decimal strings')
        return value

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (Decimal(input_tokens) * self.input_per_million
                + Decimal(output_tokens) * self.output_per_million) / _TOKENS_PER_MILLION


class PriceTable(_Strict):
    """Versioned prices for the models this deployment may call.

    The version is part of the identity of every cost computed here, so
    a cost can always be traced to the prices that produced it, and a
    price change cannot rewrite a settled record.
    """

    schema_version: str = '1.0'
    price_version: str = Field(min_length=1)
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    models: Mapping[str, ModelPrice]

    @field_validator('models')
    @classmethod
    def _non_empty(cls, value: Mapping[str, ModelPrice]) -> Mapping[str, ModelPrice]:
        if not value:
            raise ValueError('A price table must name at least one model')
        return value

    def has(self, model: str) -> bool:
        return model in self.models

    def resolve(self, model: str | None) -> str | None:
        """The price key for a requested model.

        A named model must be priced. When the caller names no model and
        this table prices exactly one, that one is the model: a
        deployment with a single priced model does not have to repeat
        its name to be paid for. Anything else stays unknown, because
        guessing a price is how a budget stops meaning anything.
        """
        if model is not None and model in self.models:
            return model
        if model is None and len(self.models) == 1:
            return next(iter(self.models))
        return None

    def cost(self, model: str, *, input_tokens: int, output_tokens: int) -> Decimal:
        """The cost of one call, or `price_unknown` when the model has no price."""
        price = self.models.get(model)
        if price is None:
            raise BudgetConfigError(('price_unknown',),
                                    'The model has no price in this price version')
        return price.cost(input_tokens, output_tokens)


@dataclass(frozen=True)
class UsageRecord:
    """What one provider call actually cost, and which prices costed it."""

    input_tokens: int
    output_tokens: int
    amount: Decimal
    currency: str
    price_version: str
    model: str
    recorded_at: datetime

    def to_json(self) -> str:
        return json.dumps({
            'input_tokens': self.input_tokens,
            'output_tokens': self.output_tokens,
            'amount': _decimal_text(self.amount),
            'currency': self.currency,
            'price_version': self.price_version,
            'model': self.model,
            'recorded_at': self.recorded_at.isoformat(),
        }, sort_keys=True)


@dataclass(frozen=True)
class Reservation:
    """One hold on the budget, and what became of it.

    `status` mirrors the existing `ReservationStatus` vocabulary in
    `gabfin.contracts.jobs`: reserved, settled, released, unknown. The
    hold is only released by an explicit release; an unknown call keeps
    its hold so the money stays accounted for.
    """

    reservation_id: UUID
    budget_id: UUID
    job_id: UUID
    model: str
    amount: Decimal
    currency: str
    status: str
    actual_amount: Decimal | None
    price_version: str
    created_at: datetime
    updated_at: datetime
    usage: UsageRecord | None = None
    reason: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status in ('reserved', 'unknown')


def usage_is_billable(input_tokens: int, output_tokens: int,
                      model_version: str) -> bool:
    """Whether a reply carries provider usage that may be billed.

    A reply that reports no tokens *and* no served model is the runtime's
    placeholder for a failed turn. Treating it as billable at zero would
    let a crash look like a free call, so it is not billable: the caller
    must hold the money as unknown instead.
    """
    if model_version == UNAVAILABLE_MODEL_VERSION:
        return False
    return True


def _usage_from_json(raw: str) -> UsageRecord:
    document = json.loads(raw)
    return UsageRecord(
        input_tokens=int(document['input_tokens']),
        output_tokens=int(document['output_tokens']),
        amount=Decimal(document['amount']),
        currency=document['currency'],
        price_version=document['price_version'],
        model=document['model'],
        recorded_at=datetime.fromisoformat(document['recorded_at']))


def _row_to_reservation(row: sqlite3.Row) -> Reservation:
    usage = _usage_from_json(row['usage']) if row['usage'] else None
    return Reservation(
        reservation_id=UUID(row['reservation_id']),
        budget_id=UUID(row['budget_id']),
        job_id=UUID(row['job_id']),
        model=row['model'],
        amount=Decimal(row['amount']),
        currency=row['currency'],
        status=row['status'],
        actual_amount=None if row['actual_amount'] is None else Decimal(row['actual_amount']),
        price_version=row['price_version'],
        created_at=datetime.fromisoformat(row['created_at']),
        updated_at=datetime.fromisoformat(row['updated_at']),
        usage=usage,
        reason=row['reason'])


class ModelBudget:
    """The shared, durable budget for model calls.

    `path` is the ledger. Two `ModelBudget` objects over one path are one
    budget: research and a future chat path both open it and both see
    the same holds. `config` carries the approved cap, the currency and
    the price table; `clock` supplies the current moment.

    The cap is spent in a calendar month. The period is derived from the
    clock, so a new month starts a new allowance and an old month costs
    nothing against it.
    """

    _SCHEMA = (
        """CREATE TABLE IF NOT EXISTS model_budget_reservations(
             reservation_id TEXT PRIMARY KEY,
             budget_id TEXT NOT NULL,
             job_id TEXT NOT NULL,
             model TEXT NOT NULL,
             amount TEXT NOT NULL,
             currency TEXT NOT NULL,
             status TEXT NOT NULL,
             actual_amount TEXT,
             price_version TEXT NOT NULL,
             created_at TEXT NOT NULL,
             updated_at TEXT NOT NULL,
             period TEXT NOT NULL,
             usage TEXT,
             reason TEXT)""",
        """CREATE TABLE IF NOT EXISTS model_budget_periods(
             period TEXT PRIMARY KEY,
             budget_id TEXT NOT NULL,
             cap TEXT,
             currency TEXT NOT NULL,
             diagnostic_used TEXT NOT NULL DEFAULT '0')""",
    )
    _REQUIRED_TABLES = frozenset({'model_budget_reservations', 'model_budget_periods'})

    def __init__(self, path: Path | str, *, config: Mapping[str, Any] | None = None,
                 prices: PriceTable | None = None, clock: Callable[[], datetime] | None = None,
                 budget_id: UUID | None = None):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._budget_id = budget_id or uuid4()
        self._cap: Decimal | None = None
        self._currency = 'HKD'
        self._diagnostic_allowance = Decimal('0')
        self._prices: PriceTable | None = prices
        self._parse_config(config, prices)
        self._ensure_schema()

    # ------------------------------------------------------------- config

    def _parse_config(self, config: Mapping[str, Any] | None,
                      prices: PriceTable | None) -> None:
        document = dict(config or {})
        if prices is not None:
            document['prices'] = prices.model_dump(mode='json')
        raw_prices = document.get('prices')
        if raw_prices is not None:
            try:
                self._prices = PriceTable.model_validate(raw_prices)
            except ValueError as exc:
                raise BudgetConfigError(('price_table_invalid',),
                                        'The price table is not usable') from exc
        currency = document.get('currency')
        if isinstance(currency, str) and currency:
            self._currency = currency
        cap = document.get('monthly_cap')
        if cap is None:
            # No approved cap: the authority exists but refuses to spend.
            self._cap = None
        else:
            try:
                value = Decimal(str(cap))
            except Exception as exc:
                raise BudgetConfigError(('cap_invalid',),
                                        'The monthly cap is not a number') from exc
            if value <= 0:
                raise BudgetConfigError(('cap_invalid',),
                                        'The monthly cap must be positive')
            self._cap = value
        allowance = document.get('diagnostic_allowance')
        if allowance is None:
            self._diagnostic_allowance = Decimal('0')
        else:
            try:
                value = Decimal(str(allowance))
            except Exception as exc:
                raise BudgetConfigError(('diagnostic_allowance_invalid',),
                                        'The diagnostic allowance is not a number') from exc
            if value < 0:
                raise BudgetConfigError(('diagnostic_allowance_invalid',),
                                        'The diagnostic allowance cannot be negative')
            self._diagnostic_allowance = value

    # ------------------------------------------------------------ plumbing

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=5)
        connection.execute('pragma journal_mode=WAL')
        connection.execute('pragma busy_timeout=5000')
        return connection

    def _connect_readonly(self) -> sqlite3.Connection:
        """Open the budget ledger strictly read-only without PRAGMA journal_mode or DDL writes."""
        if self._path.is_symlink() or not self._path.is_file():
            raise sqlite3.OperationalError('budget_ledger_unavailable')
        resolved = self._path.resolve()
        connection = sqlite3.connect(resolved.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            connection.execute('pragma busy_timeout=5000')
            connection.execute('pragma query_only=ON')
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name IN ('model_budget_reservations', 'model_budget_periods')"
                ).fetchall()
            }
            if tables != self._REQUIRED_TABLES:
                raise sqlite3.OperationalError('budget_ledger_schema_incomplete')
        except BaseException:
            connection.close()
            raise
        return connection

    def _ensure_schema(self) -> None:
        connection = self._connect()
        try:
            with connection:
                for statement in self._SCHEMA:
                    connection.execute(statement)
        finally:
            connection.close()

    def _now(self) -> datetime:
        moment = self._clock()
        if not isinstance(moment, datetime):
            raise ValueError('The budget clock must return a datetime')
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError('The budget clock must return an aware datetime')
        return moment.astimezone(timezone.utc)

    def _period(self, moment: datetime) -> str:
        return f'{moment.year:04d}-{moment.month:02d}'

    # -------------------------------------------------------------- status

    @property
    def budget_id(self) -> UUID:
        return self._budget_id

    @property
    def currency(self) -> str:
        return self._currency

    @property
    def cap(self) -> Decimal | None:
        """The approved cap for the current period, or None when unset."""
        return self._cap

    @property
    def price_version(self) -> str | None:
        return self._prices.price_version if self._prices is not None else None

    @property
    def priced_models(self) -> tuple[str, ...]:
        """The models this budget's price table prices, in config order."""
        if self._prices is None:
            return ()
        return tuple(self._prices.models.keys())

    def resolve_price_key(self, model: str | None) -> str | None:
        """The price key to charge a request against, or None when unknown."""
        if self._prices is None:
            return None
        return self._prices.resolve(model)

    def _rows(self, period: str) -> list[sqlite3.Row]:
        connection = self._connect_readonly()
        try:
            connection.row_factory = sqlite3.Row
            return connection.execute(
                'SELECT * FROM model_budget_reservations WHERE period=?',
                (period,)).fetchall()
        finally:
            connection.close()

    def _totals(self, period: str) -> tuple[Decimal, Decimal, int]:
        spent = Decimal('0')
        reserved = Decimal('0')
        unknown = 0
        for row in self._rows(period):
            status = row['status']
            actual = row['actual_amount']
            if status == 'settled' and actual is not None:
                spent += Decimal(actual)
            elif status in ('reserved', 'unknown'):
                reserved += Decimal(row['amount'])
            if status == 'unknown':
                unknown += 1
        return spent, reserved, unknown

    def spent(self) -> Decimal:
        """What has actually been billed and settled in the current period."""
        return self._totals(self._period(self._now()))[0]

    def reserved(self) -> Decimal:
        """What is currently held by open reservations in the current period."""
        return self._totals(self._period(self._now()))[1]

    def remaining(self) -> Decimal:
        """What may still be spent in the current period.

        Without an approved cap there is no remaining amount: the
        authority cannot say a number that nobody approved.
        """
        if self._cap is None:
            return Decimal('0')
        spent, reserved, _ = self._totals(self._period(self._now()))
        return self._cap - spent - reserved

    def diagnostic_used(self) -> Decimal:
        """How much of the bounded diagnostic allowance has been used."""
        period = self._period(self._now())
        connection = self._connect_readonly()
        try:
            row = connection.execute(
                'SELECT diagnostic_used FROM model_budget_periods WHERE period=?',
                (period,)).fetchone()
        finally:
            connection.close()
        return Decimal(row[0]) if row is not None else Decimal('0')

    def report(self) -> dict[str, Any]:
        """A stable, displayable summary of the current period.

        `cost_state` is 'known' only when nothing is outstanding and
        nothing is unknown, because an unknown hold means the real cost
        is not known yet.
        """
        period = self._period(self._now())
        spent, reserved, unknown = self._totals(period)
        remaining = None if self._cap is None else self._cap - spent - reserved
        return {
            'period': period,
            'currency': self._currency,
            'cap': None if self._cap is None else _decimal_text(self._cap),
            'spent': _decimal_text(spent),
            'reserved': _decimal_text(reserved),
            'remaining': None if remaining is None else _decimal_text(remaining),
            'unknown_count': unknown,
            'price_version': self.price_version,
            'diagnostic_used': _decimal_text(self.diagnostic_used()),
            'diagnostic_allowance': _decimal_text(self._diagnostic_allowance),
            'cost_state': 'known' if unknown == 0 and reserved == 0 else 'unknown',
        }

    # --------------------------------------------------------- reservations

    def _insert(self, record: Reservation, period: str) -> Reservation:
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute(
                'INSERT INTO model_budget_reservations'
                '(reservation_id, budget_id, job_id, model, amount, currency, status,'
                ' actual_amount, price_version, created_at, updated_at, period, usage, reason)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (str(record.reservation_id), str(record.budget_id), str(record.job_id),
                 record.model, _decimal_text(record.amount), record.currency, record.status,
                 None if record.actual_amount is None else _decimal_text(record.actual_amount),
                 record.price_version, record.created_at.isoformat(),
                 record.updated_at.isoformat(), period,
                 None if record.usage is None else record.usage.to_json(), record.reason))
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return record

    def _update(self, reservation_id: UUID, *,
                expected_statuses: tuple[str, ...] | None = None,
                **fields: Any) -> Reservation:
        connection = self._connect()
        rejected_status = False
        not_found = False
        updated_row: sqlite3.Row | None = None
        try:
            connection.row_factory = sqlite3.Row
            connection.execute('BEGIN IMMEDIATE')
            existing = connection.execute(
                'SELECT * FROM model_budget_reservations WHERE reservation_id=?',
                (str(reservation_id),)).fetchone()
            if existing is None:
                connection.rollback()
                raise ReservationRejected(('reservation_not_found',))
            if expected_statuses is not None and existing['status'] not in expected_statuses:
                connection.rollback()
                rejected_status = True
            else:
                allowed = {'status', 'actual_amount', 'price_version', 'updated_at',
                           'usage', 'reason'}
                unknown = set(fields) - allowed
                if unknown:
                    connection.rollback()
                    raise ValueError('Unknown reservation field')
                sets = []
                values: list[Any] = []
                for name, value in fields.items():
                    sets.append(f'{name}=?')
                    if name == 'actual_amount':
                        values.append(None if value is None else _decimal_text(value))
                    elif name == 'usage':
                        values.append(None if value is None else value.to_json())
                    elif name == 'updated_at':
                        values.append(value.isoformat())
                    else:
                        values.append(value)
                values.extend((str(reservation_id), existing['status']))
                cursor = connection.execute(
                    'UPDATE model_budget_reservations SET ' + ','.join(sets) +
                    ' WHERE reservation_id=? AND status=?', values)
                if cursor.rowcount != 1:
                    connection.rollback()
                    rejected_status = True
                else:
                    updated_row = connection.execute(
                        'SELECT * FROM model_budget_reservations WHERE reservation_id=?',
                        (str(reservation_id),)).fetchone()
                    if updated_row is None:
                        connection.rollback()
                        not_found = True
                    else:
                        connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        if rejected_status:
            raise ReservationRejected(('reservation_not_reserved',),
                                      remaining=self.remaining())
        if not_found or updated_row is None:
            raise ReservationRejected(('reservation_not_found',))
        return _row_to_reservation(updated_row)

    def _load(self, reservation_id: UUID) -> Reservation:
        connection = self._connect_readonly()
        try:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                'SELECT * FROM model_budget_reservations WHERE reservation_id=?',
                (str(reservation_id),)).fetchone()
        finally:
            connection.close()
        if row is None:
            raise ReservationRejected(('reservation_not_found',))
        return _row_to_reservation(row)

    def check(self, *, model: str, input_tokens: int, output_tokens: int) -> Decimal:
        """Whether a call of this size could be paid for, without holding it.

        This is the pre-flight check a caller runs before it does work
        that would cost money. It reserves nothing, so two callers may
        both pass it; the reservation is what makes them exclusive.
        """
        if self._cap is None:
            raise ReservationRejected(('cap_not_configured',), remaining=Decimal('0'))
        if self._prices is None or not self._prices.has(model):
            raise ReservationRejected(('price_unknown',), remaining=self.remaining())
        if type(input_tokens) is not int or type(output_tokens) is not int \
                or input_tokens < 0 or output_tokens < 0:
            raise ReservationRejected(('usage_invalid',), remaining=self.remaining())
        amount = self._prices.cost(model, input_tokens=input_tokens,
                                   output_tokens=output_tokens)
        if amount <= 0:
            raise ReservationRejected(('usage_invalid',), remaining=self.remaining())
        remaining = self.remaining()
        if amount > remaining:
            raise ReservationRejected(('budget_exhausted',), remaining=remaining)
        return amount

    def reserve(self, *, job_id: UUID | str, model: str,
                input_tokens: int, output_tokens: int) -> Reservation:
        """Hold the estimated cost of one model call.

        The hold is taken before the call, so a second caller sees it and
        cannot pass the cap on the strength of money that is already
        spoken for. A model with no price, or a budget with no approved
        cap, is refused: the run stops instead of spending without a
        price or a limit.
        """
        moment = self._now()
        period = self._period(moment)
        if self._cap is None:
            raise ReservationRejected(('cap_not_configured',), remaining=Decimal('0'))
        if self._prices is None or not self._prices.has(model):
            raise ReservationRejected(('price_unknown',), remaining=self.remaining())
        if type(input_tokens) is not int or type(output_tokens) is not int \
                or input_tokens < 0 or output_tokens < 0:
            raise ReservationRejected(('usage_invalid',), remaining=self.remaining())
        amount = self._prices.cost(model, input_tokens=input_tokens,
                                   output_tokens=output_tokens)
        if amount <= 0:
            raise ReservationRejected(('usage_invalid',), remaining=self.remaining())

        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE')
            connection.row_factory = sqlite3.Row
            spent = Decimal('0')
            reserved = Decimal('0')
            for row in connection.execute(
                    'SELECT status, amount, actual_amount FROM model_budget_reservations'
                    ' WHERE period=?', (period,)).fetchall():
                if row['status'] == 'settled' and row['actual_amount'] is not None:
                    spent += Decimal(row['actual_amount'])
                elif row['status'] in ('reserved', 'unknown'):
                    reserved += Decimal(row['amount'])
            remaining = self._cap - spent - reserved
            if amount > remaining:
                connection.rollback()
                raise ReservationRejected(('budget_exhausted',), remaining=remaining)
            identifier = uuid4()
            record = Reservation(
                reservation_id=identifier, budget_id=self._budget_id,
                job_id=UUID(str(job_id)), model=model, amount=amount,
                currency=self._currency, status='reserved', actual_amount=None,
                price_version=self._prices.price_version, created_at=moment,
                updated_at=moment)
            connection.execute(
                'INSERT INTO model_budget_reservations'
                '(reservation_id, budget_id, job_id, model, amount, currency, status,'
                ' actual_amount, price_version, created_at, updated_at, period, usage, reason)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (str(record.reservation_id), str(record.budget_id), str(record.job_id),
                 record.model, _decimal_text(record.amount), record.currency,
                 record.status, None, record.price_version,
                 record.created_at.isoformat(), record.updated_at.isoformat(),
                 period, None, None))
            connection.execute(
                'INSERT OR IGNORE INTO model_budget_periods'
                '(period, budget_id, cap, currency, diagnostic_used) VALUES(?,?,?,?,?)',
                (period, str(self._budget_id), _decimal_text(self._cap),
                 self._currency, '0'))
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return record

    def settle(self, reservation_id: UUID, *, input_tokens: int,
               output_tokens: int) -> Reservation:
        """Replace a hold with the cost the provider actually charged.

        The settled cost is recorded with the price version that costed
        it, so a later price change cannot rewrite history.
        """
        record = self._load(reservation_id)
        if record.status != 'reserved':
            raise ReservationRejected(('reservation_not_reserved',),
                                      remaining=self.remaining())
        if type(input_tokens) is not int or type(output_tokens) is not int \
                or input_tokens < 0 or output_tokens < 0:
            raise ReservationRejected(('usage_invalid',), remaining=self.remaining())
        moment = self._now()
        if self._prices is None or not self._prices.has(record.model):
            raise ReservationRejected(('price_unknown',), remaining=self.remaining())
        amount = self._prices.cost(record.model, input_tokens=input_tokens,
                                   output_tokens=output_tokens)
        usage = UsageRecord(
            input_tokens=input_tokens, output_tokens=output_tokens, amount=amount,
            currency=self._currency, price_version=self._prices.price_version,
            model=record.model, recorded_at=moment)
        return self._update(reservation_id, expected_statuses=('reserved',),
                            status='settled', actual_amount=amount,
                            price_version=self._prices.price_version, updated_at=moment,
                            usage=usage, reason=None)

    def mark_unknown(self, reservation_id: UUID, *, reason: str = 'unknown_usage') -> Reservation:
        """Record that the cost of a call is not known.

        The hold stays in place. A timed-out or crashed call may still
        have been billed, so the money stays accounted for until somebody
        reconciles it; it is never quietly written back as zero.
        """
        record = self._load(reservation_id)
        if record.status not in ('reserved', 'unknown'):
            raise ReservationRejected(('reservation_not_reserved',),
                                      remaining=self.remaining())
        moment = self._now()
        return self._update(reservation_id, expected_statuses=('reserved', 'unknown'),
                            status='unknown', actual_amount=None,
                            updated_at=moment, usage=None, reason=reason)

    def release(self, reservation_id: UUID, *, reason: str = 'released') -> Reservation:
        """Give a hold back because the call will not happen.

        Only a hold that was never used may be released this way. A call
        that ran and did not report its usage is unknown, not free.
        """
        record = self._load(reservation_id)
        if record.status != 'reserved':
            raise ReservationRejected(('reservation_not_reserved',),
                                      remaining=self.remaining())
        moment = self._now()
        return self._update(reservation_id, expected_statuses=('reserved',),
                            status='released', actual_amount=None,
                            updated_at=moment, usage=None, reason=reason)

    def allow_diagnostic(self, *, job_id: UUID | str, model: str) -> Reservation:
        """Take a hold from the bounded diagnostic allowance.

        This is the only way a model with no price may be called, and the
        allowance is explicitly bounded. When it is used up the call is
        refused; it is never topped up silently.
        """
        moment = self._now()
        period = self._period(moment)
        if self._diagnostic_allowance <= 0:
            raise ReservationRejected(('diagnostic_exhausted',), remaining=Decimal('0'))
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute(
                'SELECT diagnostic_used FROM model_budget_periods WHERE period=?',
                (period,)).fetchone()
            used = Decimal(row[0]) if row is not None else Decimal('0')
            remaining = self._diagnostic_allowance - used
            if remaining <= 0:
                connection.rollback()
                raise ReservationRejected(('diagnostic_exhausted',), remaining=Decimal('0'))
            identifier = uuid4()
            record = Reservation(
                reservation_id=identifier, budget_id=self._budget_id,
                job_id=UUID(str(job_id)), model=model, amount=remaining,
                currency=self._currency, status='reserved', actual_amount=None,
                price_version='diagnostic', created_at=moment, updated_at=moment)
            connection.execute(
                'INSERT INTO model_budget_reservations'
                '(reservation_id, budget_id, job_id, model, amount, currency, status,'
                ' actual_amount, price_version, created_at, updated_at, period, usage, reason)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (str(record.reservation_id), str(record.budget_id), str(record.job_id),
                 record.model, _decimal_text(record.amount), record.currency,
                 record.status, None, 'diagnostic',
                 record.created_at.isoformat(), record.updated_at.isoformat(),
                 period, None, 'diagnostic'))
            connection.execute(
                'INSERT OR IGNORE INTO model_budget_periods'
                '(period, budget_id, cap, currency, diagnostic_used) VALUES(?,?,?,?,?)',
                (period, str(self._budget_id),
                 None if self._cap is None else _decimal_text(self._cap),
                 self._currency, '0'))
            connection.execute(
                'UPDATE model_budget_periods SET diagnostic_used=? WHERE period=?',
                (_decimal_text(self._diagnostic_allowance), period))
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return record

    # ---------------------------------------------------------------- usage

    def usage_records(self, *, period: str | None = None) -> tuple[UsageRecord, ...]:
        """Every settled usage record in a period, oldest first."""
        target = period or self._period(self._now())
        connection = self._connect_readonly()
        try:
            rows = connection.execute(
                'SELECT usage FROM model_budget_reservations'
                ' WHERE period=? AND usage IS NOT NULL ORDER BY created_at, rowid',
                (target,)).fetchall()
        finally:
            connection.close()
        return tuple(_usage_from_json(row[0]) for row in rows)

    def reservations(self) -> tuple[Reservation, ...]:
        """Every reservation in the current period, oldest first."""
        period = self._period(self._now())
        connection = self._connect_readonly()
        try:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                'SELECT * FROM model_budget_reservations'
                ' WHERE period=? ORDER BY created_at, rowid', (period,)).fetchall()
        finally:
            connection.close()
        return tuple(_row_to_reservation(row) for row in rows)


def load_budget_config(document: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a budget configuration document and return it.

    The document must name a currency and a price table. The monthly cap
    may be absent, and then the authority refuses to spend; it may not
    be invented here.
    """
    if not isinstance(document, Mapping):
        raise BudgetConfigError(('configuration_invalid',),
                                'The budget configuration must be a mapping')
    allowed = {'schema_version', 'currency', 'monthly_cap', 'diagnostic_allowance',
               'prices'}
    unknown = set(document) - allowed
    if unknown:
        raise BudgetConfigError(('configuration_invalid',),
                                'The budget configuration has unknown fields')
    result = dict(document)
    result.setdefault('currency', 'HKD')
    if 'prices' in result:
        try:
            PriceTable.model_validate(result['prices'])
        except ValueError as exc:
            raise BudgetConfigError(('price_table_invalid',),
                                    'The price table is not usable') from exc
    return result


def load_budget_document(path: Path | str) -> dict[str, Any]:
    """Read a budget configuration file and return its validated form.

    The file is the only place a cap or a price may come from. A file
    that cannot be read, cannot be parsed or does not describe a usable
    price table is refused: the budget then spends nothing rather than
    spending whatever happened to be there.
    """
    import json
    try:
        text = Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeError) as exc:
        raise BudgetConfigError(('configuration_unreadable',),
                                'The budget configuration could not be read') from exc
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BudgetConfigError(('configuration_invalid',),
                                'The budget configuration is not valid JSON') from exc
    if not isinstance(document, dict):
        raise BudgetConfigError(('configuration_invalid',),
                                'The budget configuration must be a JSON object')
    status = document.get('status', 'approved')
    if status != 'approved':
        raise BudgetConfigError(('configuration_unapproved',),
                                'The budget configuration is not approved')
    allowed = {'schema_version', 'status', 'currency', 'monthly_cap',
               'diagnostic_allowance', 'prices', 'notes'}
    unknown = set(document) - allowed
    if unknown:
        raise BudgetConfigError(('configuration_invalid',),
                                'The budget configuration has unknown fields')
    if document.get('monthly_cap') is None:
        raise BudgetConfigError(('cap_not_configured',),
                                'The budget configuration names no approved cap')
    prices = document.get('prices')
    if not isinstance(prices, Mapping):
        raise BudgetConfigError(('price_table_invalid',),
                                'The budget configuration names no price table')
    try:
        PriceTable.model_validate(prices)
    except ValueError as exc:
        raise BudgetConfigError(('price_table_invalid',),
                                'The price table is not usable') from exc
    return {
        'schema_version': document.get('schema_version', '1.0'),
        'currency': document.get('currency', 'HKD'),
        'monthly_cap': document['monthly_cap'],
        'diagnostic_allowance': document.get('diagnostic_allowance'),
        'prices': dict(prices),
    }


def budget_from_environment(path: Path | str | None = None, *,
                            environ: Mapping[str, str] | None = None,
                            clock: Callable[[], datetime] | None = None,
                            ) -> ModelBudget:
    """Build the budget authority from a configuration file.

    The file location comes from `LLM_BUDGET_CONFIG` when it is not
    given. There is no fallback price and no fallback cap: if the file
    is missing or unapproved, this raises rather than returning an
    authority that would spend without a limit.
    """
    import os
    process = os.environ if environ is None else environ
    target = path if path is not None else process.get('LLM_BUDGET_CONFIG')
    if not target:
        raise BudgetConfigError(('configuration_missing',),
                                'No budget configuration was named')
    document = load_budget_document(target)
    return ModelBudget(_budget_ledger_path(process), config=document, clock=clock)


def _budget_ledger_path(environ: Mapping[str, str]) -> Path:
    """Where the durable budget ledger lives.

    The ledger sits beside the research database by default, so the
    budget and the snapshots it paid for live in one place.
    """
    named = environ.get('LLM_BUDGET_LEDGER')
    if named:
        return Path(named)
    return Path('runtime/research-budget.sqlite')


class BudgetedModel:
    """A model callable that spends through a budget.

    This is the seam every caller uses: the research runtime today, and
    a future chat path later. The wrapper reserves before the provider
    is called, settles with the provider's own usage afterwards, and
    holds the money as unknown when the turn fails.

    The wrapper never decides what the model may do. It only decides
    whether the call may be paid for, and what it cost.
    """

    def __init__(self, model: Callable[..., Any], authority: ModelBudget, *,
                 job_id: UUID | str | None = None,
                 model_name: str | None = None,
                 reserve_input_tokens: int = 20_000,
                 reserve_output_tokens: int = 4_000):
        self._model = model
        self._authority = authority
        self._job_id = job_id
        # None means "the price table decides": a deployment that prices
        # exactly one model does not have to name it twice.
        self._model_name = model_name
        self._reserve_input_tokens = reserve_input_tokens
        self._reserve_output_tokens = reserve_output_tokens

    @property
    def model(self) -> Callable[..., Any]:
        return self._model

    @property
    def reserve_input_tokens(self) -> int:
        """The input tokens this wrapper holds for each turn."""
        return self._reserve_input_tokens

    @property
    def reserve_output_tokens(self) -> int:
        """The output tokens this wrapper holds for each turn."""
        return self._reserve_output_tokens

    @property
    def authority(self) -> ModelBudget:
        return self._authority

    @property
    def model_name(self) -> str:
        """The price key this wrapper charges against.

        A named model that has no price is not silently replaced by
        another one: the call is refused instead.
        """
        resolved = self._authority.resolve_price_key(self._model_name)
        if resolved is not None:
            return resolved
        if self._model_name is not None:
            return self._model_name
        return _served_model_name(self._model)

    async def __call__(self, request: Any, dispatch: Callable[..., Any]) -> Any:
        """Run one model turn, paid for out of the budget.

        A refusal is raised before the provider is contacted, so a run
        that cannot be paid for never reaches the network.
        """
        job_id = self._job_id
        if job_id is None:
            job_id = getattr(request, 'job_id', None) or uuid4()
        reservation = self._authority.reserve(
            job_id=job_id, model=self.model_name,
            input_tokens=self._reserve_input_tokens,
            output_tokens=self._reserve_output_tokens)
        try:
            reply = await self._model(request, dispatch)
        except BaseException:
            # The call may still have been billed. The hold stays and the
            # cost is unknown; it is never written back as zero.
            self._authority.mark_unknown(reservation.reservation_id,
                                         reason='call_failed')
            raise
        input_tokens, output_tokens, served = _reply_usage(reply)
        if not usage_is_billable(input_tokens, output_tokens, served):
            self._authority.mark_unknown(reservation.reservation_id,
                                         reason='usage_unreported')
            return reply
        self._authority.settle(reservation.reservation_id,
                               input_tokens=input_tokens, output_tokens=output_tokens)
        return reply


def _served_model_name(model: Any) -> str:
    """The model a provider adapter was configured with, if it says."""
    config = getattr(model, 'config', None)
    name = getattr(config, 'model', None)
    if isinstance(name, str) and name:
        return name
    return 'unknown-model'


def _reply_usage(reply: Any) -> tuple[int, int, str]:
    """The provider's own token counts and served model for one reply."""
    input_tokens = getattr(reply, 'input_tokens', 0)
    output_tokens = getattr(reply, 'output_tokens', 0)
    served = getattr(reply, 'model_version', UNAVAILABLE_MODEL_VERSION)
    if not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        return 0, 0, UNAVAILABLE_MODEL_VERSION
    return input_tokens, output_tokens, served if isinstance(served, str) else UNAVAILABLE_MODEL_VERSION


__all__ = [
    'BUDGET_REASONS',
    'BudgetConfigError',
    'BudgetedModel',
    'ModelBudget',
    'ModelPrice',
    'PriceTable',
    'Reservation',
    'ReservationRejected',
    'UsageRecord',
    'load_budget_config',
    'usage_is_billable',
]

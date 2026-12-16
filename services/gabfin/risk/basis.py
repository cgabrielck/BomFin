"""Durable risk basis for trusted account observations, never inferred at startup.

The caller authenticates owner actions and supplies authoritative USD equity.
This store grants no broker authority. Missing daily evidence denies entries.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import sqlite3
from zoneinfo import ZoneInfo

from gabfin.storage.database import open_database

NY=ZoneInfo('America/New_York')


def positive(value):
    return isinstance(value,Decimal) and value.is_finite() and value>0


def timestamp(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware_observation_required')
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class RiskBasis:
    day: date
    day_start: Decimal | None
    high_water: Decimal
    equity: Decimal
    at: datetime
    halted: bool

    @property
    def entry_allowed(self):
        return self.day_start is not None and not self.halted


class RiskBasisStore:
    def __init__(self,path,*,owner_id,daily_loss,drawdown):
        if (not owner_id or not positive(daily_loss) or not positive(drawdown)
                or daily_loss>1 or drawdown>1):raise ValueError('invalid_risk_basis_configuration')
        self.path,self.owner_id=path,str(owner_id)
        self.daily_loss,self.drawdown=daily_loss,drawdown
        with self.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS risk_basis_identity(
                id INTEGER PRIMARY KEY CHECK(id=1),owner TEXT,daily_loss TEXT,drawdown TEXT)''')
            config=(self.owner_id,str(daily_loss),str(drawdown))
            old=db.execute('SELECT owner,daily_loss,drawdown FROM risk_basis_identity WHERE id=1').fetchone()
            if old is not None and tuple(old)!=config:raise ValueError('risk_basis_configuration_mismatch')
            db.execute('INSERT OR IGNORE INTO risk_basis_identity VALUES(1,?,?,?)',config)
            db.execute('''CREATE TABLE IF NOT EXISTS account_risk_basis(
                account TEXT PRIMARY KEY,day TEXT NOT NULL,day_start TEXT,high_water TEXT NOT NULL,
                equity TEXT NOT NULL,at TEXT NOT NULL,halted INTEGER NOT NULL)''')

    @contextmanager
    def db(self):
        db=open_database(self.path);db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:
            db.rollback();raise
        finally:db.close()

    def _owner(self,owner):
        if str(owner)!=self.owner_id:raise PermissionError('owner_required')

    def _read(self,db,account):
        if not isinstance(account,str) or not account.strip():raise ValueError('account_required')
        row=db.execute('SELECT * FROM account_risk_basis WHERE account=?',(account,)).fetchone()
        if row is None:return None
        return RiskBasis(date.fromisoformat(row['day']),Decimal(row['day_start']) if row['day_start'] else None,
            Decimal(row['high_water']),Decimal(row['equity']),datetime.fromisoformat(row['at']),bool(row['halted']))

    def _save(self,db,account,state):
        db.execute('INSERT OR REPLACE INTO account_risk_basis VALUES(?,?,?,?,?,?,?)',
            (account,state.day.isoformat(),str(state.day_start) if state.day_start is not None else None,
             str(state.high_water),str(state.equity),state.at.isoformat(),int(state.halted)))
        return state

    def _limited(self,state):
        if state.day_start is None:return False
        eq,start,high=map(Fraction,(state.equity,state.day_start,state.high_water))
        return (max(Fraction(0),start-eq)>=start*Fraction(self.daily_loss)
                or high-eq>=high*Fraction(self.drawdown))

    def read(self,account):
        with self.db() as db:return self._read(db,account)

    def establish(self,account,*,day,day_start,high_water,at,owner_id):
        self._owner(owner_id);at=timestamp(at)
        if (type(day) is not date or day!=at.astimezone(NY).date()
                or not positive(day_start) or not positive(high_water) or high_water<day_start):
            raise ValueError('invalid_initial_basis')
        with self.db() as db:
            if self._read(db,account) is not None:raise ValueError('basis_already_exists')
            state=RiskBasis(day,day_start,high_water,day_start,at,False)
            return self._save(db,account,RiskBasis(day,day_start,high_water,day_start,at,self._limited(state)))

    def observe(self,account,*,equity,at):
        at=timestamp(at)
        if not positive(equity):raise ValueError('invalid_equity')
        with self.db() as db:
            old=self._read(db,account)
            if old is None:raise ValueError('basis_missing')
            if at<=old.at:raise ValueError('observation_not_newer')
            day=at.astimezone(NY).date()
            state=RiskBasis(day,old.day_start if day==old.day else None,
                max(old.high_water,equity),equity,at,old.halted)
            # Drawdown still latches when day-start evidence is missing.
            drawdown=(Fraction(state.high_water)-Fraction(equity)>=Fraction(state.high_water)*Fraction(self.drawdown))
            return self._save(db,account,RiskBasis(state.day,state.day_start,state.high_water,
                equity,at,old.halted or drawdown or self._limited(state)))

    def set_day_start(self,account,*,day,equity,owner_id):
        """Trusted explicit daily evidence; never an automatic mid-day reset."""
        self._owner(owner_id)
        with self.db() as db:
            old=self._read(db,account)
            if (old is None or type(day) is not date or old.day!=day
                    or old.day_start is not None or not positive(equity)):
                raise ValueError('invalid_daily_basis')
            state=RiskBasis(day,equity,max(old.high_water,equity),old.equity,old.at,old.halted)
            return self._save(db,account,RiskBasis(day,equity,state.high_water,old.equity,old.at,
                old.halted or self._limited(state)))

    def rollover_day_start(self,account,*,equity,at,owner_id):
        """24/7 safe daily rollover: establishes new NY day_start while preserving HWM and halts.

        - Same day with an existing day_start: behaves strictly like observe() (never resets mid-day).
        - New NY trading day or missing day_start: establishes day_start=equity, keeps max(HWM, equity),
          and NEVER clears an already latched halt.
        """
        self._owner(owner_id);at=timestamp(at)
        if not positive(equity):raise ValueError('invalid_equity')
        with self.db() as db:
            old=self._read(db,account)
            if old is None:raise ValueError('basis_missing')
            if at<=old.at:raise ValueError('observation_not_newer')
            day=at.astimezone(NY).date()
            new_high=max(old.high_water,equity)
            drawdown=(Fraction(new_high)-Fraction(equity)>=Fraction(new_high)*Fraction(self.drawdown))
            if day==old.day and old.day_start is not None:
                state=RiskBasis(day,old.day_start,new_high,equity,at,old.halted)
                return self._save(db,account,RiskBasis(day,old.day_start,new_high,equity,at,
                    old.halted or drawdown or self._limited(state)))
            if day<old.day:
                raise ValueError('observation_day_regressed')
            state=RiskBasis(day,equity,new_high,equity,at,old.halted)
            return self._save(db,account,RiskBasis(day,equity,new_high,equity,at,
                old.halted or drawdown or self._limited(state)))

    def bind_context(self,account,context):
        """Bind only the exact observed account snapshot; RiskService checks freshness."""
        from gabfin.contracts.common import Money
        state=self.read(account)
        if (state is None or not state.entry_allowed or context.account.equity.currency!='USD'
                or state.at!=context.account.as_of or state.equity!=context.account.equity.amount
                or state.day!=context.as_of.astimezone(NY).date()):
            return None
        return context.model_copy(update={
            'day_start_equity':Money(amount=state.day_start,currency='USD'),
            'high_water_equity':Money(amount=state.high_water,currency='USD')})

    def resume(self,account,*,owner_id):
        self._owner(owner_id)
        with self.db() as db:
            old=self._read(db,account)
            if old is None or old.day_start is None or self._limited(old):
                raise ValueError('risk_limit_active')
            return self._save(db,account,RiskBasis(old.day,old.day_start,old.high_water,old.equity,old.at,False))

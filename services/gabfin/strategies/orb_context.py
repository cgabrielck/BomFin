"""Construct a flat-account ORB entry from an exact persisted reconciliation.

The first ORB deployment requires an empty account before entry. Filled lots and
pending orders remain in OMS for protection; they cannot seed a second entry.
OMS independently rechecks capacity in its reservation transaction.
"""
from datetime import timedelta
from decimal import Decimal
import json
from uuid import UUID, uuid4

from gabfin.contracts.common import Money
from gabfin.contracts.market import QuoteSnapshot
from gabfin.contracts.policy import PolicyVersion
from gabfin.risk.context import RiskContext
from gabfin.risk.policy import validate_policy
from gabfin.strategies.orb import VERSION, aware, positive


class ORBContextBuilder:
    def __init__(self,*,engine,basis,broker_account_id,policy,instrument,approval_lookup,strategy_check):
        self.engine,self.basis=engine,basis
        self.broker_account_id=broker_account_id
        self.policy=PolicyVersion.model_validate_json(policy.model_dump_json())
        self.instrument=UUID(str(instrument))
        self.approval_lookup,self.strategy_check=approval_lookup,strategy_check

    def build(self,capture,quote,decision,*,now):
        if (not aware(now) or not aware(capture.as_of) or capture.account_id!=self.broker_account_id
                or not timedelta(0)<=now-capture.as_of<timedelta(seconds=5)
                or capture.account.as_of!=capture.as_of or capture.positions or capture.pending_orders
                or capture.gross_exposure!=Decimal(0) or decision.reason!='entry'
                or not positive(decision.entry) or not positive(decision.stop)):
            return None
        if (not validate_policy(self.policy,now=now,trusted_approval_hash=self.approval_lookup(self.policy.version)).valid
                or self.strategy_check(VERSION,self.policy.version) is not True):return None
        quote=QuoteSnapshot.model_validate_json(quote.model_dump_json())
        if (quote.instrument_id!=self.instrument or quote.session!='regular' or quote.quality
                or quote.ask is None or quote.ask.price!=decision.entry):return None
        with self.engine.store.transaction() as db:
            self.engine._lease(db)
            row=db.execute('''SELECT * FROM oms_account_captures WHERE snapshot_id=? AND account_id=?
                AND broker_account_id=? AND matched=1''',
                (str(capture.account.snapshot_id),self.engine.account_id,self.broker_account_id)).fetchone()
            if row is None or row['as_of']!=capture.as_of.isoformat():return None
            payload=json.loads(row['payload'])
            if (payload['account']!=capture.account.model_dump(mode='json') or payload['positions']
                    or payload['pending_orders'] or Decimal(payload['gross_exposure'])!=capture.gross_exposure):return None
            # Terminal unfilled rejects/cancels are harmless; any acquired or
            # uncertain exposure requires reconciliation and protection instead.
            if db.execute('''SELECT 1 FROM oms_orders WHERE account_id=? AND
                status NOT IN ('filled','canceled','rejected') LIMIT 1''',
                (self.engine.account_id,)).fetchone():return None
            from gabfin.oms.book import positions_in
            if positions_in(db,self.engine.account_id):return None
            gross,risk=self.engine.store.totals_in(db,self.engine.account_id)
            if gross!=0 or risk!=0:return None
        zero=Money(amount='0',currency='USD')
        context=RiskContext(schema_version='1.0',account=capture.account,reserved_risk=zero,
            pending_orders=(),borrow_available=None,quotes=(quote,),session='regular',
            policy_version=self.policy.version,snapshot_id=uuid4(),as_of=now,policy=self.policy,
            instrument=self.instrument,asset_class='equity',strategy_version=VERSION,
            entry_price=decision.entry,stop_price=decision.stop,gross_exposure=zero,
            reserved_buying_power=zero,reserved_gross_exposure=zero,positions=(),
            reconciliation_complete=True,reservations_complete=True,session_eligible=True,
            market_constraints_verified=True,capability_verified=True,strategy_verified=True)
        # Market booleans attest only the already validated adapter output;
        # factory must supply that quote and decision from the same evidence.
        return self.basis.bind_context(self.engine.account_id,context)

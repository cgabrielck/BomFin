"""Explicit local paper setup and read-only diagnostics; no trading methods."""
from datetime import timedelta

from gabfin.oms.alpaca import PaperConfig
from gabfin.strategies.orb import aware
from gabfin.ops.configuration import SUPPORTED, load_environment


def preflight(*,broker,expected_account_id,instrument_lookup,clock,market_probe):
    """Inspect existing paper account and market gate; no reset or diagnostic trade."""
    checks=dict(paper_config=False,account=False,flat_account=False,market=False)
    try:
        if not isinstance(broker.config,PaperConfig):raise ValueError()
        PaperConfig.model_validate(broker.config.model_dump());checks['paper_config']=True
        capture=broker.capture_account(expected_account_id=expected_account_id,instrument_lookup=instrument_lookup)
        now=clock()
        checks['account']=(capture.account_id==expected_account_id and aware(now) and aware(capture.as_of)
            and timedelta(0)<=now-capture.as_of<timedelta(seconds=5)
            and capture.account.as_of==capture.as_of and capture.account.equity.currency=='USD'
            and capture.account.buying_power.currency=='USD' and capture.account.equity.amount>0
            and capture.account.buying_power.amount>=0)
        checks['flat_account']=bool(checks['account'] and not capture.positions and not capture.pending_orders
            and capture.gross_exposure==0)
        checks['market']=market_probe() is True
    except Exception:
        pass  # Stable booleans only; never log credentials or provider exceptions.
    return dict(status='ready' if all(checks.values()) else 'blocked',checks=checks)

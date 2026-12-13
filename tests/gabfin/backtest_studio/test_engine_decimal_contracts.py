"""Hand-calculated Decimal contract tests for Backtest Studio Engine v2 (Phase 1 TDD).

Every numeric expectation below is independently hand-derived in pure Decimal so
that accounting regressions (splits, dividends, delisting, ADV caps, liquidity
slippage, T+1 settlement, T-bill interest, same-bar stop-first, 5m tie-breaker,
holdout locking, lookahead leakage, and OMS import isolation) fail loudly.
"""
from __future__ import annotations

import ast
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, localcontext
from pathlib import Path

import pytest

from gabfin.backtest_studio.engine import (
    DualTrackBacktestEngine,
    verify_prefix_invariance,
)
from gabfin.backtest_studio.models import (
    BacktestConfigV2,
    CorporateAction,
    CostProfile,
    IntradayBar5m,
    OrderRequest,
    RawBar,
    SecurityRecord,
    StopUpdate,
)


def _bar(
    symbol: str,
    day: date,
    o: str,
    h: str,
    l: str,
    c: str,
    v: str = '1000000',
    perm_id: str | None = None,
) -> RawBar:
    return RawBar(
        perm_id=perm_id or f'PERM:{symbol}',
        symbol=symbol,
        day=day,
        open=D(o),
        high=D(h),
        low=D(l),
        close=D(c),
        volume=D(v),
    )


def _sec(
    symbol: str,
    *,
    first_trade_date: date = date(2024, 1, 2),
    delist_date: date | None = None,
    delist_reason: str = 'unknown',
    active: bool = True,
) -> SecurityRecord:
    return SecurityRecord(
        perm_id=f'PERM:{symbol}',
        symbol=symbol,
        name=f'{symbol} Corp',
        sec_type='CS',
        primary_exchange='XNAS',
        active=active,
        first_trade_date=first_trade_date,
        delist_date=delist_date,
        delist_reason=delist_reason,
    )


def _zero_cost(**overrides) -> CostProfile:
    base = CostProfile(
        name='zero_test',
        commission_per_share=D('0'),
        base_half_spread_bps=D('0'),
        impact_k=D('0'),
        max_adv_participation=D('1.00'),
        short_borrow_annual_bps=D('0'),
        cash_interest_spread_bps=D('0'),
        t_plus_days=1,
        margin_enabled=False,
        delisting_haircut=D('0.30'),
    )
    if not overrides:
        return base
    from dataclasses import replace
    return replace(base, **overrides)


# ---------------------------------------------------------------------------
# 1. Forward Split (e.g., 10-for-1): raw unadjusted fills + share/stop scaling
# ---------------------------------------------------------------------------
def test_contract_01_forward_split_scales_shares_stop_and_preserves_commission():
    """Buy 10 shares at raw $1000 ($0.005/sh = $0.05 commission, NOT $0.50).
    Next day 10-for-1 split -> 100 shares, stop $900 -> $90, exit at raw $110.
    Expected gross PnL: 100*$110 - 10*$1000 = $1,000.
    Expected commission: 10*$0.005 + 100*$0.005 = $0.55.
    Expected net PnL: $999.45.
    """
    days = [date(2024, 6, 3), date(2024, 6, 4), date(2024, 6, 5), date(2024, 6, 6)]
    bars = [
        _bar('NVDA', days[0], '990', '1005', '985', '1000'),
        _bar('NVDA', days[1], '1000', '1010', '995', '1005'),   # MOO buy 10 @ $1000
        _bar('NVDA', days[2], '100.5', '106', '99', '105'),    # 10-for-1 split ex_date
        _bar('NVDA', days[3], '110', '112', '109', '111'),     # MOO sell 100 @ $110
    ]
    actions = [
        CorporateAction(
            perm_id='PERM:NVDA', symbol='NVDA', ex_date=days[2],
            action_type='split', split_from=D('1'), split_to=D('10'),
        )
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(
                perm_id='PERM:NVDA', symbol='NVDA', side='buy', order_type='MOO',
                shares=10, initial_stop=D('900'), reason='pre_split_entry',
            )]
        if ctx.day == days[2]:
            # Verify stop scaled from 900 -> 90 and shares scaled from 10 -> 100
            pos = ctx.positions['PERM:NVDA']
            assert pos.shares == 100
            assert pos.stop == D('90')
            return [OrderRequest(
                perm_id='PERM:NVDA', symbol='NVDA', side='sell', order_type='MOO',
                shares=100, reason='post_split_exit',
            )]
        return []

    cfg = BacktestConfigV2(
        initial_capital=D('20000'),
        cost_profile=_zero_cost(commission_per_share=D('0.005')),
    )
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:NVDA': _sec('NVDA')},
        corporate_actions=actions,
        strategy_fn=strategy,
    )
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.commission == D('0.55')
    assert t.net_pnl == D('999.45')
    assert res.equity_curve[-1].equity == D('20999.45')
    assert res.execution_authority == 'none'


# ---------------------------------------------------------------------------
# 2. Reverse Split (1-for-3) with fractional share cash-in-lieu
# ---------------------------------------------------------------------------
def test_contract_02_reverse_split_handles_integer_shares_and_cash_in_lieu():
    """Buy 10 shares at $10 ($100). Next day 1-for-3 reverse split:
    10 / 3 = 3 whole shares + 1/3 fractional share paid cash-in-lieu at open $30 -> $10 cash.
    Exit 3 shares at $36 -> $108 proceeds. Total value out = $108 + $10 = $118 -> net PnL +$18.
    """
    days = [date(2024, 7, 1), date(2024, 7, 2), date(2024, 7, 3), date(2024, 7, 5)]
    bars = [
        _bar('REV', days[0], '10', '10.5', '9.5', '10'),
        _bar('REV', days[1], '10', '10.2', '9.8', '10'),
        _bar('REV', days[2], '30', '32', '29', '31'),  # 1-for-3 reverse split; open=$30
        _bar('REV', days[3], '36', '37', '35', '36'),
    ]
    actions = [
        CorporateAction(
            perm_id='PERM:REV', symbol='REV', ex_date=days[2],
            action_type='split', split_from=D('3'), split_to=D('1'),
        )
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(
                perm_id='PERM:REV', symbol='REV', side='buy', order_type='MOO',
                shares=10, initial_stop=D('8'), reason='entry',
            )]
        if ctx.day == days[2]:
            pos = ctx.positions['PERM:REV']
            assert pos.shares == 3
            assert pos.stop == D('24')  # 8 * 3 = 24
            return [OrderRequest(
                perm_id='PERM:REV', symbol='REV', side='sell', order_type='MOO',
                shares=3, reason='exit',
            )]
        return []

    cfg = BacktestConfigV2(initial_capital=D('1000'), cost_profile=_zero_cost())
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:REV': _sec('REV')},
        corporate_actions=actions,
        strategy_fn=strategy,
    )
    assert res.equity_curve[-1].equity == D('1018')
    cil = [e for e in res.cash_events if e.kind == 'split_cash_in_lieu']
    assert len(cil) == 1
    assert cil[0].amount == D('10')


# ---------------------------------------------------------------------------
# 3. Long Cash Dividend Credit on ex_date
# ---------------------------------------------------------------------------
def test_contract_03_long_dividend_credits_cash_on_ex_date():
    """Hold 100 shares bought at $100 ($10,000). On ex_date, $2.50/sh dividend -> +$250 cash.
    Stock drops to $98 on ex_date, sold next day at $98 -> price PnL -$200, dividend +$250 -> total +$50.
    """
    days = [date(2024, 8, 1), date(2024, 8, 2), date(2024, 8, 5), date(2024, 8, 6)]
    bars = [
        _bar('JPM', days[0], '100', '101', '99', '100'),
        _bar('JPM', days[1], '100', '101', '99', '100'),
        _bar('JPM', days[2], '97.5', '98.5', '97', '98'),
        _bar('JPM', days[3], '98', '99', '97.5', '98'),
    ]
    actions = [
        CorporateAction(
            perm_id='PERM:JPM', symbol='JPM', ex_date=days[2],
            action_type='dividend', cash_dividend=D('2.50'),
        )
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(perm_id='PERM:JPM', symbol='JPM', side='buy', order_type='MOO', shares=100, reason='buy')]
        if ctx.day == days[2]:
            return [OrderRequest(perm_id='PERM:JPM', symbol='JPM', side='sell', order_type='MOO', shares=100, reason='sell')]
        return []

    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost())
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:JPM': _sec('JPM')}, corporate_actions=actions, strategy_fn=strategy,
    )
    divs = [e for e in res.cash_events if e.kind == 'dividend_credit']
    assert len(divs) == 1 and divs[0].amount == D('250')
    assert res.equity_curve[-1].equity == D('10050')


# ---------------------------------------------------------------------------
# 4. Short Cash Dividend Debit on ex_date
# ---------------------------------------------------------------------------
def test_contract_04_short_dividend_debits_cash_on_ex_date():
    """Short 100 shares at $100. On ex_date, $2.50/sh dividend -> -$250 cash debit.
    Stock drops to $97.50, cover next day at $97.50 -> price PnL +$250, div debit -$250 -> net $0.
    """
    days = [date(2024, 8, 1), date(2024, 8, 2), date(2024, 8, 5), date(2024, 8, 6)]
    bars = [
        _bar('XOM', days[0], '100', '101', '99', '100'),
        _bar('XOM', days[1], '100', '101', '99', '100'),
        _bar('XOM', days[2], '97.5', '98', '97', '97.5'),
        _bar('XOM', days[3], '97.5', '98', '97', '97.5'),
    ]
    actions = [
        CorporateAction(
            perm_id='PERM:XOM', symbol='XOM', ex_date=days[2],
            action_type='dividend', cash_dividend=D('2.50'),
        )
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(perm_id='PERM:XOM', symbol='XOM', side='short', order_type='MOO', shares=100, reason='short')]
        if ctx.day == days[2]:
            return [OrderRequest(perm_id='PERM:XOM', symbol='XOM', side='cover', order_type='MOO', shares=100, reason='cover')]
        return []

    cfg = BacktestConfigV2(initial_capital=D('20000'), cost_profile=_zero_cost(margin_enabled=True))
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:XOM': _sec('XOM')}, corporate_actions=actions, strategy_fn=strategy,
    )
    debits = [e for e in res.cash_events if e.kind == 'dividend_debit']
    assert len(debits) == 1 and debits[0].amount == D('-250')
    assert res.equity_curve[-1].equity == D('20000')


# ---------------------------------------------------------------------------
# 5. Delisting Conservative Haircut (-30%) and Bankruptcy Zero (-100%)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('haircut,expected_exit,expected_equity', [
    (D('0.30'), D('7.00'), D('9700.00')),   # 100 sh bought @ $10 -> delisted @ $10*(1-0.30)=$7 -> -$300
    (D('1.00'), D('0.00'), D('9000.00')),   # 100% bankruptcy wipeout -> -$1,000
])
def test_contract_05_delisting_haircut_and_bankruptcy_liquidation(haircut, expected_exit, expected_equity):
    days = [date(2023, 3, 8), date(2023, 3, 9), date(2023, 3, 10), date(2023, 3, 13)]
    bars = [
        _bar('SIVB', days[0], '10', '11', '9.5', '10'),
        _bar('SIVB', days[1], '10', '10.5', '9.5', '10'),
        _bar('SIVB', days[2], '10', '10.2', '9.8', '10'),  # final trading day before delist
        _bar('SPY', days[0], '400', '401', '399', '400'),
        _bar('SPY', days[1], '400', '401', '399', '400'),
        _bar('SPY', days[2], '400', '401', '399', '400'),
        _bar('SPY', days[3], '400', '401', '399', '400'),
    ]
    secs = {
        'PERM:SIVB': _sec('SIVB', delist_date=days[2], delist_reason='delisted', active=False),
        'PERM:SPY': _sec('SPY'),
    }

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(perm_id='PERM:SIVB', symbol='SIVB', side='buy', order_type='MOO', shares=100, reason='buy_sivb')]
        return []

    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost(delisting_haircut=haircut))
    res = DualTrackBacktestEngine(cfg).run(bars=bars, securities=secs, corporate_actions=[], strategy_fn=strategy)
    assert res.delisted_trades_count == 1
    assert len(res.trades) == 1
    assert res.trades[0].exit_price == expected_exit
    assert res.trades[0].reason == 'delisting_liquidation'
    assert res.equity_curve[-1].equity == expected_equity


# ---------------------------------------------------------------------------
# 6. ADV 2% Participation Cap Partial Fill
# ---------------------------------------------------------------------------
def test_contract_06_adv_2pct_participation_cap_partial_fill():
    """ADV_20 = 10,000 shares -> 2% cap = 200 shares max.
    Strategy requests 500 shares -> engine fills exactly 200 shares and records partial cap.
    """
    days = [date(2024, 1, 2 + i) for i in range(22)]
    bars = [_bar('THIN', d, '10', '10.5', '9.5', '10', v='10000') for d in days]

    def strategy(ctx):
        if ctx.day == days[20]:
            return [OrderRequest(perm_id='PERM:THIN', symbol='THIN', side='buy', order_type='MOO', shares=500, reason='oversized')]
        return []

    cfg = BacktestConfigV2(
        initial_capital=D('50000'),
        cost_profile=_zero_cost(max_adv_participation=D('0.02')),
    )
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:THIN': _sec('THIN')}, corporate_actions=[], strategy_fn=strategy,
    )
    assert len(res.fills) == 1
    assert res.fills[0].shares == 200
    assert res.fills[0].capped_by_adv is True


# ---------------------------------------------------------------------------
# 7. Dynamic Liquidity Slippage Formula: base_half_spread + k * sigma_20 * sqrt(Q / ADV_20)
# ---------------------------------------------------------------------------
def test_contract_07_dynamic_liquidity_slippage_exact_decimal_formula():
    """Verify exact formula:
    base_half_spread_bps = 10 (0.0010)
    impact_k = 0.5
    sigma_20 = known exact value (alternating +1% / -1% returns -> exact Decimal std)
    Q = 1000, ADV_20 = 100000 -> Q/ADV = 0.01 -> sqrt = 0.10
    Check fill price matches raw_open * (1 + base_half_spread + impact_k * sigma_20 * 0.10).
    """
    # Construct 21 days with known closes so 20 daily returns are +0.02, -0.02 alternating?
    # Even simpler: 20 constant-magnitude returns: let closes alternate 100, 102, 100, 102...
    # Or exact returns: 10 days of +0.01 and 10 days of -0.01? Use exact recursive closes from returns.
    returns = [D('0.02') if i % 2 == 0 else D('-0.02') for i in range(20)]
    closes = [D('100')]
    for r in returns:
        closes.append(closes[-1] * (D('1') + r))
    # Mean of 10*(+0.02) and 10*(-0.02) is 0 -> exact population std sigma_20 = 0.02!
    days = [date(2024, 3, 1 + i) for i in range(22)]
    bars = []
    for i in range(21):
        c = closes[i]
        bars.append(_bar('LIQ', days[i], str(c), str(c), str(c), str(c), v='100000'))
    bars.append(_bar('LIQ', days[21], '100', '100', '100', '100', v='100000'))

    def strategy(ctx):
        if ctx.day == days[20]:
            return [OrderRequest(perm_id='PERM:LIQ', symbol='LIQ', side='buy', order_type='MOO', shares=1000, reason='liq_test')]
        return []

    cfg = BacktestConfigV2(
        initial_capital=D('500000'),
        cost_profile=_zero_cost(
            base_half_spread_bps=D('10'),      # 0.0010
            impact_k=D('0.5'),                 # 0.5 * 0.02 * sqrt(1000/100000=0.01 -> 0.1) = 0.0010
            max_adv_participation=D('0.05'),
        ),
    )
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:LIQ': _sec('LIQ')}, corporate_actions=[], strategy_fn=strategy,
    )
    assert len(res.fills) == 1
    # Total slippage rate = 0.0010 + 0.0010 = 0.0020 -> fill_price = 100 * 1.0020 = 100.20
    assert res.fills[0].fill_price.quantize(D('0.0001')) == D('100.2000')


# ---------------------------------------------------------------------------
# 8. T+1 Cash Settlement Blocks Same-Day Free-Riding in Cash Account
# ---------------------------------------------------------------------------
def test_contract_08_t_plus_1_cash_settlement_blocks_unsettled_rebuy():
    """Start $10,000. Day 1 buy 100 AAA @ $100 (settled_cash = $0).
    Day 2 sell 100 AAA @ $100 (proceeds $10,000 settle on Day 3 T+1!).
    Simultaneous Day 2 buy of BBB must be rejected (insufficient settled_cash),
    whereas Day 3 buy of BBB succeeds once Day 2 proceeds settle!
    """
    days = [date(2024, 9, 2), date(2024, 9, 3), date(2024, 9, 4), date(2024, 9, 5), date(2024, 9, 6)]
    bars = [
        *(_bar('AAA', d, '100', '101', '99', '100') for d in days),
        *(_bar('BBB', d, '50', '51', '49', '50') for d in days),
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(perm_id='PERM:AAA', symbol='AAA', side='buy', order_type='MOO', shares=100, reason='buy_aaa')]
        if ctx.day == days[1]:
            return [
                OrderRequest(perm_id='PERM:AAA', symbol='AAA', side='sell', order_type='MOO', shares=100, reason='sell_aaa'),
                OrderRequest(perm_id='PERM:BBB', symbol='BBB', side='buy', order_type='MOO', shares=100, reason='freeride_attempt'),
            ]
        if ctx.day == days[2]:
            return [OrderRequest(perm_id='PERM:BBB', symbol='BBB', side='buy', order_type='MOO', shares=100, reason='settled_buy')]
        return []

    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost(t_plus_days=1, margin_enabled=False))
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:AAA': _sec('AAA'), 'PERM:BBB': _sec('BBB')},
        corporate_actions=[],
        strategy_fn=strategy,
    )
    buy_bbb_fills = [f for f in res.fills if f.symbol == 'BBB' and f.side == 'buy']
    assert len(buy_bbb_fills) == 1
    assert buy_bbb_fills[0].day == days[3]  # Blocked on days[2], succeeded on days[3] after T+1 settlement!


# ---------------------------------------------------------------------------
# 9. Idle Cash Daily T-Bill Interest (FRED DTB3 - 50bps) / 252
# ---------------------------------------------------------------------------
def test_contract_09_idle_cash_earns_fred_tbill_minus_50bps():
    """$100,000 idle cash for 2 trading days at DTB3 = 5.54% -> net annual rate 5.04%.
    Daily rate = 0.0504 / 252 = 0.0002 (exact!).
    Day 1 interest = $20.00 -> $100,020.00
    Day 2 interest = $100,020 * 0.0002 = $20.004 -> $100,040.004.
    """
    days = [date(2024, 5, 1), date(2024, 5, 2)]
    bars = [_bar('SPY', d, '500', '501', '499', '500') for d in days]
    rf_rates = {days[0]: D('5.54'), days[1]: D('5.54')}

    cfg = BacktestConfigV2(
        initial_capital=D('100000'),
        cost_profile=_zero_cost(cash_interest_spread_bps=D('50')),
    )
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:SPY': _sec('SPY')},
        corporate_actions=[],
        strategy_fn=lambda ctx: [],
        risk_free_rates=rf_rates,
    )
    assert res.equity_curve[0].equity == D('100020')
    assert res.equity_curve[1].equity == D('100040.004')


# ---------------------------------------------------------------------------
# 10. Same-Bar Dual-Trigger Bracket: Conservative Stop-First vs 5m Intraday Tie-Breaker
# ---------------------------------------------------------------------------
def test_contract_10_same_bar_stop_target_conservative_stop_first_and_5m_tiebreaker():
    """Buy 10 shares @ $100 with initial_stop=$95 and take_profit=$110.
    Next bar has open=$101, low=$94, high=$112 (touches BOTH stop and target!).
    (a) Default daily mode -> MUST trigger STOP FIRST @ $95 (loss -$50).
    (b) With 5m intraday provider showing 09:35 hits $111 BEFORE 10:00 hits $94 ->
        MUST trigger TAKE PROFIT @ $110 (+$100, reason='take_profit_5m_verified')!
    """
    days = [date(2024, 10, 1), date(2024, 10, 2), date(2024, 10, 3)]
    bars = [
        _bar('BRK', days[0], '100', '101', '99', '100'),
        _bar('BRK', days[1], '100', '102', '99', '101'),
        _bar('BRK', days[2], '101', '112', '94', '105'),  # Ambiguous dual-trigger day!
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(
                perm_id='PERM:BRK', symbol='BRK', side='buy', order_type='MOO',
                shares=10, initial_stop=D('95'), take_profit=D('110'), reason='bracket_entry',
            )]
        return []

    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost())

    # (a) Default conservative daily stop-first
    res_daily = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:BRK': _sec('BRK')}, corporate_actions=[], strategy_fn=strategy,
    )
    assert len(res_daily.trades) == 1
    assert res_daily.trades[0].exit_price == D('95')
    assert res_daily.trades[0].net_pnl == D('-50')
    assert res_daily.trades[0].reason == 'stop_loss_same_bar_conservative'

    # (b) With 5m intraday tie-breaker where target is hit at 09:35 ET before stop at 10:00 ET
    def provider_5m(symbol: str, day: date):
        if symbol == 'BRK' and day == days[2]:
            return (
                IntradayBar5m('BRK', day, datetime(2024, 10, 3, 13, 30, tzinfo=timezone.utc), D('101'), D('111'), D('100'), D('110.5'), D('5000')),
                IntradayBar5m('BRK', day, datetime(2024, 10, 3, 14, 0, tzinfo=timezone.utc), D('110.5'), D('111'), D('94'), D('96'), D('5000')),
            )
        return ()

    res_5m = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:BRK': _sec('BRK')},
        corporate_actions=[],
        strategy_fn=strategy,
        intraday_5m_provider=provider_5m,
    )
    assert len(res_5m.trades) == 1
    assert res_5m.trades[0].exit_price == D('110')
    assert res_5m.trades[0].net_pnl == D('100')
    assert res_5m.trades[0].reason == 'take_profit_5m_verified'


# ---------------------------------------------------------------------------
# 11. Stop-Entry Breakout Order (Gap-Through Fills at Open, Intraday Fills at Stop)
# ---------------------------------------------------------------------------
def test_contract_11_stop_entry_fills_at_open_on_gap_or_trigger_intraday():
    days = [date(2024, 11, 1), date(2024, 11, 4), date(2024, 11, 5)]
    bars = [
        _bar('GAP', days[0], '98', '100', '97', '99'),
        _bar('GAP', days[1], '105', '108', '104', '107'),  # Gaps ABOVE stop_trigger=102 -> fills @ open 105!
        _bar('GAP', days[2], '107', '108', '106', '107'),
        _bar('INTRA', days[0], '98', '100', '97', '99'),
        _bar('INTRA', days[1], '100', '104', '99', '103'),  # Opens below 102, breaks above -> fills @ 102!
        _bar('INTRA', days[2], '103', '104', '102', '103'),
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [
                OrderRequest(perm_id='PERM:GAP', symbol='GAP', side='buy', order_type='STOP_ENTRY', shares=10, stop_trigger=D('102'), reason='brk'),
                OrderRequest(perm_id='PERM:INTRA', symbol='INTRA', side='buy', order_type='STOP_ENTRY', shares=10, stop_trigger=D('102'), reason='brk'),
            ]
        return []

    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost())
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities={'PERM:GAP': _sec('GAP'), 'PERM:INTRA': _sec('INTRA')},
        corporate_actions=[],
        strategy_fn=strategy,
    )
    fills = {f.symbol: f.fill_price for f in res.fills}
    assert fills['GAP'] == D('105')
    assert fills['INTRA'] == D('102')


# ---------------------------------------------------------------------------
# 12. Holdout Hard Lock (cutoff <= 2025-11-18 enforced by default)
# ---------------------------------------------------------------------------
def test_contract_12_holdout_lock_rejects_bars_past_cutoff():
    bars = [
        _bar('SPY', date(2025, 11, 18), '600', '601', '599', '600'),
        _bar('SPY', date(2025, 12, 4), '605', '606', '604', '605'),  # Inside Holdout!
    ]
    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost())
    with pytest.raises(ValueError, match='holdout|cutoff'):
        DualTrackBacktestEngine(cfg).run(
            bars=bars,
            securities={'PERM:SPY': _sec('SPY')},
            corporate_actions=[],
            strategy_fn=lambda ctx: [],
        )


# ---------------------------------------------------------------------------
# 13. Automated 20-Cutpoint Prefix-Invariance Verifier (Catches Lookahead!)
# ---------------------------------------------------------------------------
def test_contract_13_prefix_invariance_passes_causal_and_catches_lookahead():
    days = [date(2024, 1, 2) + __import__('datetime').timedelta(days=i) for i in range(60)]
    # Keep weekdays only (~42 sessions)
    days = [d for d in days if d.weekday() < 5][:30]
    bars = [
        _bar('SPY', d, str(100 + i), str(101 + i), str(99 + i), str(100 + i))
        for i, d in enumerate(days)
    ]
    secs = {'PERM:SPY': _sec('SPY')}
    cfg = BacktestConfigV2(initial_capital=D('10000'), cost_profile=_zero_cost())

    # Causal strategy: buy if close > 105
    def causal_strategy(ctx):
        b = ctx.adjusted_bars.get('PERM:SPY')
        if b is not None and b.close > D('105') and 'PERM:SPY' not in ctx.positions:
            return [OrderRequest(perm_id='PERM:SPY', symbol='SPY', side='buy', order_type='MOO', shares=10, reason='causal')]
        return []

    audit_ok = verify_prefix_invariance(
        cfg=cfg, bars=bars, securities=secs, corporate_actions=[], strategy_fn=causal_strategy, cutpoints=20,
    )
    assert audit_ok.passed is True
    assert audit_ok.checked_cutpoints == 20
    assert audit_ok.mismatches == ()

    # Cheating lookahead strategy: inspects external full-sample max!
    def make_cheating_strategy(external_bars):
        def cheat(ctx):
            # Peeks at the last day in external_bars passed into closure (simulating full-sample leak)
            if ctx.day == days[5] and external_bars[-1].close > D('120'):
                return [OrderRequest(perm_id='PERM:SPY', symbol='SPY', side='buy', order_type='MOO', shares=10, reason='cheat')]
            return []
        return cheat

    # Pass a strategy builder that receives the truncated bars directly (as a buggy user strategy would)
    audit_fail = verify_prefix_invariance(
        cfg=cfg,
        bars=bars,
        securities=secs,
        corporate_actions=[],
        strategy_factory=lambda run_bars: make_cheating_strategy(run_bars),
        cutpoints=20,
    )
    assert audit_fail.passed is False
    assert audit_fail.code == 'LOOKAHEAD_LEAKAGE'
    assert len(audit_fail.mismatches) >= 1


def test_inactive_security_without_dated_event_has_zero_leaks_at_22_cutpoints():
    days = [date(2024, 1, 2) + timedelta(days=i) for i in range(24)]
    last_quote = days[10]
    pid = 'PERM:GONE'
    bars = [
        *[_bar('SPY', day, '100', '100', '100', '100') for day in days],
        *[_bar('GONE', day, '10', '10', '10', '10') for day in days if day <= last_quote],
    ]
    securities = {pid: _sec('GONE', active=False, delist_reason='delisted')}
    cfg = BacktestConfigV2(cost_profile=_zero_cost())

    def strategy(ctx):
        if pid in ctx.universe and pid not in ctx.positions:
            return [OrderRequest(pid, 'GONE', 'buy', shares=1)]
        return []

    audit = verify_prefix_invariance(
        cfg=cfg, bars=bars, securities=securities, corporate_actions=[], strategy_fn=strategy, cutpoints=22,
    )
    assert (audit.code, audit.checked_cutpoints, audit.mismatches) == ('PASS', 22, ())

    result = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities=securities, corporate_actions=[], strategy_fn=strategy,
    )
    assert result.delisted_trades_count == 0
    assert [position.perm_id for position in result.final_positions] == [pid]


def test_delisting_event_after_last_quote_liquidates_on_event_day_at_last_known_close():
    days = [date(2024, 1, 2) + timedelta(days=i) for i in range(5)]
    pid = 'PERM:GONE'
    bars = [
        *[_bar('SPY', day, '100', '100', '100', '100') for day in days],
        _bar('GONE', days[0], '10', '10', '10', '10'),
        _bar('GONE', days[1], '10', '20', '10', '20'),
    ]
    securities = {pid: _sec('GONE', active=False, delist_date=days[3], delist_reason='delisted')}
    result = DualTrackBacktestEngine(BacktestConfigV2(cost_profile=_zero_cost())).run(
        bars=bars, securities=securities, corporate_actions=[],
        strategy_fn=lambda ctx: [OrderRequest(pid, 'GONE', 'buy', shares=1)] if ctx.day == days[0] else [],
    )
    assert [(trade.exit_day, trade.exit_price) for trade in result.trades] == [(days[3], D('14'))]


def test_prefix_checks_earlier_fills_even_when_cutpoint_orders_match():
    days = [date(2024, 1, 2) + timedelta(days=i) for i in range(8)]
    bars = [_bar('AAA', day, str(10 + i), str(10 + i), str(10 + i), str(10 + i))
            for i, day in enumerate(days)]

    def factory(visible):
        def strategy(ctx):
            if ctx.day == days[0] and visible[-1].close > D('15'):
                return [OrderRequest('PERM:AAA', 'AAA', 'buy', shares=1)]
            return []
        return strategy

    result = verify_prefix_invariance(
        cfg=BacktestConfigV2(), bars=bars, securities={}, corporate_actions=[],
        strategy_factory=factory, cutpoints=1,
    )
    assert result.code == 'LOOKAHEAD_LEAKAGE'
    assert 'fills' in result.mismatches[0]['differing_ledgers']


# ---------------------------------------------------------------------------
# 14. Physical Isolation Guardrail: Zero OMS / Broker Imports in backtest_studio
# ---------------------------------------------------------------------------
def test_contract_14_zero_oms_or_broker_imports_in_backtest_studio():
    pkg_dir = Path(__file__).resolve().parents[3] / 'services' / 'gabfin' / 'backtest_studio'
    assert pkg_dir.is_dir(), 'backtest_studio package must exist'
    forbidden_prefixes = ('gabfin.oms', 'gabfin.providers.alpaca', 'gabfin.providers.futu')
    for py_file in sorted(pkg_dir.rglob('*.py')):
        tree = ast.parse(py_file.read_text(encoding='utf-8'), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), f'{py_file}: forbidden import {alias.name}'
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), f'{py_file}: forbidden import {node.module}'


# ---------------------------------------------------------------------------
# 15. Pending Order Split Scaling + Trailing StopUpdate Contract
# ---------------------------------------------------------------------------
def test_contract_15_pending_order_scales_on_split_ex_date_and_trailing_stop_updates():
    """Order emitted at t-1 close for 10 shares with stop $900 before a 10-for-1 split on day t:
    engine MUST scale pending order to 100 shares with stop $90 at day t open,
    and subsequent StopUpdate($105) must trigger exit on day t+2 drop to $104.
    """
    days = [date(2024, 6, 6), date(2024, 6, 7), date(2024, 6, 10), date(2024, 6, 11)]
    bars = [
        _bar('NVDA', days[0], '1000', '1010', '990', '1000'),
        _bar('NVDA', days[1], '100', '115', '99', '112'),   # 10-for-1 split ex_date!
        _bar('NVDA', days[2], '112', '114', '104', '106'), # hits ratcheted stop $105!
        _bar('NVDA', days[3], '106', '108', '105', '107'),
    ]
    actions = [
        CorporateAction(
            perm_id='PERM:NVDA', symbol='NVDA', ex_date=days[1],
            action_type='split', split_from=D('1'), split_to=D('10'),
        )
    ]

    def strategy(ctx):
        if ctx.day == days[0]:
            return [OrderRequest(
                perm_id='PERM:NVDA', symbol='NVDA', side='buy', order_type='MOO',
                shares=10, initial_stop=D('900'), reason='pre_split_pending',
            )]
        if ctx.day == days[1]:
            pos = ctx.positions['PERM:NVDA']
            assert pos.shares == 100
            assert pos.stop == D('90')
            return [StopUpdate(perm_id='PERM:NVDA', new_stop=D('105'))]
        return []

    cfg = BacktestConfigV2(initial_capital=D('20000'), cost_profile=_zero_cost())
    res = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={'PERM:NVDA': _sec('NVDA')}, corporate_actions=actions, strategy_fn=strategy,
    )
    assert len(res.trades) == 1
    assert res.trades[0].shares == 100
    assert res.trades[0].entry_price == D('100')
    assert res.trades[0].exit_price == D('105')
    assert res.trades[0].net_pnl == D('500')


def test_eval_start_warms_callback_and_splits_without_carrying_orders_or_interest():
    days = [date(2024, 6, 3) + timedelta(days=i) for i in range(5)]
    pid = 'PERM:AAA'
    bars = [
        _bar('AAA', day, price, price, price, price)
        for day, price in zip(days, ('100', '50', '51', '52', '53'))
    ]
    split = CorporateAction(pid, 'AAA', days[1], 'split', D('1'), D('2'))
    calls = []

    def strategy(ctx):
        calls.append((ctx.day, ctx.is_warmup, tuple(b.close for b in ctx.adjusted_history[pid])))
        if ctx.day <= days[2]:
            return [OrderRequest(pid, 'AAA', 'buy', shares=2)]
        if ctx.day == days[3]:
            return [OrderRequest(pid, 'AAA', 'sell')]
        return []

    cfg = BacktestConfigV2(initial_capital=D('1000'), cost_profile=_zero_cost(commission_per_share=D('1')), eval_start=days[2])
    result = DualTrackBacktestEngine(cfg).run(
        bars=bars, securities={}, corporate_actions=[split], strategy_fn=strategy,
        risk_free_rates={days[0]: D('5.04')},
    )
    assert calls[:3] == [
        (days[0], True, (D('100'),)),
        (days[1], True, (D('50'), D('50'))),
        (days[2], False, (D('50'), D('50'), D('51'))),
    ]
    assert [(f.day, f.side, f.commission) for f in result.fills] == [
        (days[3], 'buy', D('2')), (days[4], 'sell', D('2')),
    ]
    assert [s.day for s in result.equity_curve] == days[2:]
    assert result.equity_curve[0].equity == D('1000.2')
    assert result.cash_events[0].day == days[2]
    assert len(result.trades) == 1
    assert result.metrics['starting_equity'] == '1000'
    assert result.holdout_consumed is False
    assert result.execution_authority == 'none'


def test_eval_start_after_last_session_has_empty_ledger_and_blocks_holdout_even_during_warmup():
    day = date(2024, 1, 2)
    cfg = BacktestConfigV2(eval_start=day + timedelta(days=1))
    args = dict(securities={}, corporate_actions=[], strategy_fn=lambda ctx: [])
    result = DualTrackBacktestEngine(cfg).run(bars=[_bar('AAA', day, '1', '1', '1', '1')], **args)
    assert result.equity_curve == result.cash_events == result.fills == result.trades == ()
    assert result.metrics['ending_equity'] == '100000'
    cfg = BacktestConfigV2(eval_start=date(2026, 12, 5))
    with pytest.raises(ValueError, match='cutoff'):
        DualTrackBacktestEngine(cfg).run(bars=[_bar('AAA', date(2025, 12, 4), '1', '1', '1', '1')], **args)


def test_research_cutoff_cannot_be_extended_by_raising_the_configured_date():
    cfg = BacktestConfigV2(holdout_cutoff=date(2026, 12, 4))
    with pytest.raises(ValueError, match='2025-11-18'):
        DualTrackBacktestEngine(cfg).run(
            bars=[_bar('AAA', date(2025, 12, 4), '1', '1', '1', '1')],
            securities={}, corporate_actions=[], strategy_fn=lambda ctx: [],
        )


def test_prefix_audit_seals_holdout_before_calling_strategy_factory():
    def factory(_bars):
        pytest.fail('The strategy factory must not see a sealed session')

    with pytest.raises(ValueError, match='holdout cutoff'):
        verify_prefix_invariance(
            cfg=BacktestConfigV2(), securities={}, corporate_actions=[], strategy_factory=factory,
            bars=[_bar('AAA', day, '1', '1', '1', '1') for day in (date(2025, 11, 18), date(2025, 12, 4))],
        )

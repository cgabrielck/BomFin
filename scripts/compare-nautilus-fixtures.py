"""Offline native Nautilus comparison; differences are evidence, never patched away.

Run in runtime/engine-spike-venv. Signals arrive on completed daily bars;
orders use the native matching engine and native O/H/L/C path. No broker.
"""
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services'))
from gabfin.experiments.fixtures import hand_fixtures
from nautilus_trader import __version__
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.backtest.models import FeeModel
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy


class PerShareFee(FeeModel):
    def __init__(self, rate):
        self.rate = rate

    def get_commission(self, order, fill_qty, fill_px, instrument):
        return Money(self.rate * fill_qty.as_decimal(), USD)


class NativeStrategy(Strategy):
    def __init__(self, instrument, bar_type, fixture):
        super().__init__()
        self.instrument, self.bar_type, self.fixture = instrument, bar_type, fixture
        self.index = -1
        self.fills = []
        self.active = None
        self.position_qty = 0
        self.brackets = False

    def on_start(self):
        self.subscribe_bars(self.bar_type)

    def on_bar(self, bar):
        self.index += 1
        source = self.fixture.spec.bars[self.index]
        for signal in self.fixture.spec.signals:
            if signal.day != source.day:
                continue
            if signal.side == 'flat':
                self.cancel_all_orders(self.instrument.id)
                self.close_all_positions(self.instrument.id)
            elif not self.position_qty:
                # Native close-event sizing. Deliberately do not feed it tomorrow's open.
                self.active = signal
                price = bar.close.as_decimal()
                qty = int(self.fixture.spec.config.capital /
                          (price + self.fixture.spec.config.commission_per_share))
                self.submit_order(self.order_factory.market(instrument_id=self.instrument.id,
                    order_side=OrderSide.BUY if signal.side == 'long' else OrderSide.SELL,
                    quantity=Quantity.from_int(qty)))
        if self.index == len(self.fixture.spec.bars)-1 and self.fixture.spec.config.liquidate_at_end:
            self.cancel_all_orders(self.instrument.id)
            self.close_all_positions(self.instrument.id)

    def on_order_filled(self, event):
        buying = event.order_side == OrderSide.BUY
        self.position_qty += int(event.last_qty.as_decimal()) * (1 if buying else -1)
        self.fills.append(dict(side='buy' if buying else 'sell', price=str(event.last_px),
            quantity=str(event.last_qty), commission=str(event.commission.as_decimal()),
            timestamp=event.ts_event))
        if self.position_qty and not self.brackets and self.active:
            self.brackets = True
            side = OrderSide.SELL if self.position_qty > 0 else OrderSide.BUY
            common = dict(instrument_id=self.instrument.id, order_side=side,
                          quantity=Quantity.from_int(abs(self.position_qty)), reduce_only=True)
            if self.active.stop_price is not None:
                self.submit_order(self.order_factory.stop_market(**common,
                    trigger_price=Price.from_str(f'{self.active.stop_price:.2f}')))
            if self.active.target_price is not None:
                self.submit_order(self.order_factory.limit(**common,
                    price=Price.from_str(f'{self.active.target_price:.2f}')))
        elif not self.position_qty:
            self.cancel_all_orders(self.instrument.id)


def run(fixture):
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    started = time.perf_counter()
    try:
        instrument = TestInstrumentProvider.equity(symbol='AAPL', venue='SIM')
        engine.add_venue(venue=Venue('SIM'), oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN, base_currency=USD,
            starting_balances=[Money(fixture.spec.config.capital, USD)],
            fee_model=PerShareFee(fixture.spec.config.commission_per_share))
        engine.add_instrument(instrument)
        bar_type = BarType.from_str('AAPL.SIM-1-DAY-LAST-EXTERNAL')
        bars = []
        for source in fixture.spec.bars:
            stamp = int(datetime.combine(source.day, datetime.min.time(), tzinfo=timezone.utc).timestamp())*10**9
            high = source.high or max(source.open, source.close)
            low = source.low or min(source.open, source.close)
            bars.append(Bar(bar_type, *[Price.from_str(f'{p:.2f}') for p in
                (source.open, high, low, source.close)], Quantity.from_int(10000), stamp, stamp))
        strategy = NativeStrategy(instrument, bar_type, fixture)
        engine.add_strategy(strategy)
        engine.add_data(bars)
        engine.run()
        fills = strategy.fills
        cash = fixture.spec.config.capital
        qty = 0
        for fill in fills:
            signed = D(fill['quantity']) * (1 if fill['side'] == 'buy' else -1)
            cash -= signed*D(fill['price']) + D(fill['commission'])
            qty += signed
        equity = cash + qty*fixture.spec.bars[-1].close
        expected = dict(equity=str(fixture.expected_equity), shares=fixture.expected_shares,
                        entry=str(fixture.expected_entry), exit=str(fixture.expected_exit))
        parity = (len(fills) == 2 and qty == 0 and equity == fixture.expected_equity
                  and D(fills[0]['quantity']) == fixture.expected_shares
                  and D(fills[0]['price']) == fixture.expected_entry
                  and D(fills[1]['price']) == fixture.expected_exit)
        return dict(case=fixture.name, expected=expected, fills=fills,
            observed_equity=str(equity), remaining_quantity=str(qty), parity=parity,
            elapsed_seconds=time.perf_counter()-started)
    finally:
        engine.dispose()


if __name__ == '__main__':
    cases = [run(fixture) for fixture in hand_fixtures()]
    print(json.dumps(dict(engine='nautilus_trader', version=__version__, mode='native_daily_bar',
        limitations=['no_spread_slippage_adapter', 'no_borrow_adapter',
                     'native_bar_callback_timing', 'fixed_OHLC_path'],
        all_parity=all(case['parity'] for case in cases), cases=cases), indent=2))

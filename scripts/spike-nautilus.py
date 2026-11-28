"""Isolated offline engine probe. Run using runtime/engine-spike-venv's Python.

Synthetic prices only. This does not enable any trading connection.
"""
from decimal import Decimal
import json

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy


class FixtureStrategy(Strategy):
    def __init__(self, instrument, bar_type):
        super().__init__()
        self.instrument = instrument
        self.bar_type = bar_type
        self.seen = 0
        self.fills = []

    def on_start(self):
        self.subscribe_bars(self.bar_type)

    def on_bar(self, bar):
        self.seen += 1
        if self.seen in (1, 2):
            order = self.order_factory.market(
                instrument_id=self.instrument.id,
                order_side=OrderSide.BUY if self.seen == 1 else OrderSide.SELL,
                quantity=Quantity.from_int(9),
            )
            self.submit_order(order)

    def on_order_filled(self, event):
        self.fills.append({'side': str(event.order_side), 'price': str(event.last_px),
                           'quantity': str(event.last_qty), 'commission': str(event.commission),
                           'ts_event': event.ts_event})


def main():
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    try:
        instrument = TestInstrumentProvider.equity(symbol='AAPL', venue='SIM')
        engine.add_venue(venue=Venue('SIM'), oms_type=OmsType.NETTING,
                         account_type=AccountType.CASH, base_currency=USD,
                         starting_balances=[Money(1000, USD)])
        engine.add_instrument(instrument)
        bar_type = BarType.from_str('AAPL.SIM-1-DAY-LAST-EXTERNAL')
        prices = [('100', '100'), ('101', '110'), ('120', '120')]
        bars = []
        for i, (opening, closing) in enumerate(prices):
            timestamp = 1767657600000000000 + i * 86400000000000
            bars.append(Bar(bar_type, Price.from_str(opening + '.00'),
                            Price.from_str(str(max(Decimal(opening), Decimal(closing))) + '.00'),
                            Price.from_str(str(min(Decimal(opening), Decimal(closing))) + '.00'),
                            Price.from_str(closing + '.00'), Quantity.from_int(10000), timestamp, timestamp))
        strategy = FixtureStrategy(instrument, bar_type)
        engine.add_strategy(strategy)
        engine.add_data(bars)
        engine.run()
        expected = ['101.00', '120.00']
        observed = [fill['price'] for fill in strategy.fills]
        print(json.dumps({'engine': 'nautilus_trader', 'version': '1.231.0',
                          'next_open_parity': observed == expected,
                          'default_bar_path': 'open_high_low_close',
                          'scenario': 'market_orders_submitted_on_bar_close',
                          'expected_next_open_prices': ['101.00', '120.00'],
                          'fills': strategy.fills}, indent=2))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()

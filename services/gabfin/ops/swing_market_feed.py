"""Borrow a narrow snapshot from the desk's existing market coordinator."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

from gabfin.contracts.market import EntitlementStatus, MarketSession, QuoteQuality
from gabfin.contracts.subscriptions import SubscriptionKey
from gabfin.market.dynamic import SubscriptionRefused
from gabfin.oms.book import positions_in
from gabfin.swing.black_swan_sentinel import MarketFrame, MarketMark, NY

FEED_FILE = 'swing-market-marks.json'


async def extend_sentinel_coverage(subscriptions, catalog, gateway, instruments, owner, demands):
    """Add missing keys on the desk's live feed, with isolated demand ownership."""
    for identity in tuple(demands):
        if identity[0] not in instruments:
            subscriptions.release(demands.pop(identity).demand_id, owner=owner)
    if not subscriptions.is_live:
        return
    # Keep quote coverage ahead of optional opening-bar coverage when quota is tight.
    for channel in ('quote', 'trade'):
        for instrument in instruments:
            if catalog.get(instrument) is None:
                continue
            key = SubscriptionKey(instrument_id=instrument, channel=channel, timeframe=None)
            if key.identity in demands or key in subscriptions.owned_keys:
                continue
            try:
                demand = await subscriptions.extend_live_key(key, owner=owner)
            except (SubscriptionRefused, ValueError):
                continue
            if demand is not None:
                demands[key.identity] = demand
                subscriptions.publish(gateway)


def write_local_json(path: Path, payload: dict) -> None:
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            json.dump(payload, file, default=str, separators=(',', ':'))
            file.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def read_local_marks(path: Path, symbols: frozenset[str]) -> MarketFrame:
    try:
        if path.is_symlink() or path.stat().st_size > 64 * 1024:
            return MarketFrame({})
        rows = json.loads(path.read_text(encoding='utf-8'))
        marks = {
            symbol: MarketMark(
                Decimal(row['bid']), datetime.fromisoformat(row['at']),
                Decimal(row['previous_close']) if row['previous_close'] is not None else None,
                Decimal(row['regular_open']) if row['regular_open'] is not None else None,
                Decimal(row['volume_ratio']) if row.get('volume_ratio') is not None else None,
            )
            for symbol, row in rows.items() if symbol in symbols
        }
    except (ArithmeticError, AttributeError, KeyError, OSError, TypeError, ValueError):
        marks = {}
    return MarketFrame(marks)


def held_instruments(path: Path):
    if path.is_symlink() or not path.is_file():
        return ()
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            db.row_factory = sqlite3.Row
            accounts = db.execute('SELECT account_id FROM oms_leases').fetchall()
            return tuple({lot.instrument for row in accounts for lot in positions_in(db, row['account_id'])
                          if lot.quantity > 0})
    except sqlite3.Error:
        return ()


class SwingMarketPublisher:
    """The desk copies only entitled regular-session bids and local references."""

    def __init__(self, path, market, daily_data):
        self.path = path
        self.market = market
        self.daily_data = daily_data
        self.reference_day = None
        self.references = {}
        self.opening_day = None
        self.opening_prices = {}

    def quotes(self, instruments, now, *, session_verified: bool = False):
        marks = {}
        opened = now.astimezone(NY).replace(hour=9, minute=30, second=0, microsecond=0)
        if self.opening_day != opened.date():
            self.opening_day = opened.date()
            self.opening_prices.clear()
        allowed_sessions = (
            (MarketSession.REGULAR, MarketSession.UNKNOWN)
            if session_verified
            else (MarketSession.REGULAR,)
        )
        for instrument, symbol in instruments.items():
            try:
                snapshot = self.market.snapshot((instrument,))
            except ValueError:
                continue
            if (not snapshot.health.connected
                    or (not session_verified and snapshot.health.gap_pending)
                    or not snapshot.quotes):
                continue
            quote = snapshot.quotes[0].payload
            bid = quote.bid
            if (quote.session not in allowed_sessions or quote.entitlements.status != EntitlementStatus.REALTIME
                    or set(quote.quality) - {QuoteQuality.INCOMPLETE}
                    or bid is None or quote.ask is None or bid.event_at is None or bid.price > quote.ask.price
                    or not opened <= bid.event_at <= bid.received_at + timedelta(seconds=1)
                    or not bid.received_at <= bid.available_at <= now
                    or now - bid.event_at > timedelta(seconds=5)):
                continue
            effective_at = min(bid.event_at, bid.received_at)
            opening_price = next((
                event.payload.open for event in snapshot.bars
                if event.payload.session == MarketSession.REGULAR and event.payload.start == opened
                and event.payload.end == opened + timedelta(minutes=1)
                and event.payload.status in ('final', 'corrected') and event.available_at <= now
            ), None)
            if opening_price is not None:
                self.opening_prices[instrument] = opening_price
            marks[symbol] = MarketMark(bid.price, effective_at, regular_open=self.opening_prices.get(instrument))
        return marks

    def publish(self, marks, now):
        opened = now.astimezone(NY).replace(hour=9, minute=30, second=0, microsecond=0)
        if self.reference_day != opened.date():
            self.reference_day = opened.date()
            self.references.clear()
        rows = {}
        for symbol, mark in marks.items():
            if symbol not in self.references:
                try:
                    bars, sessions = self.daily_data.daily_bars(symbol, opened - timedelta(seconds=1), history_days=10)
                    previous_sessions = [day for day in sessions if day < opened.date()]
                    self.references[symbol] = (
                        bars[-1].close if bars and previous_sessions and bars[-1].day == previous_sessions[-1] else None
                    )
                except (OSError, ValueError):
                    self.references[symbol] = None
            rows[symbol] = asdict(MarketMark(mark.bid, mark.at, self.references[symbol], mark.regular_open,
                                             mark.volume_ratio))
        write_local_json(self.path, rows)


def sentinel_instruments(path: Path, directory, benchmarks: dict):
    instruments = dict(benchmarks)
    for instrument_id in held_instruments(path):
        try:
            symbol = str(directory.by_id(instrument_id)['symbol']).upper()
        except (KeyError, ValueError):
            continue
        # Prefer the actual held instrument over a benchmark alias.
        instruments = {key: item for key, item in instruments.items() if item != symbol}
        instruments[instrument_id] = symbol
    return instruments

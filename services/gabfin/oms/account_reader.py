"""Paper account observations only; no order submission or execution mapping."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from uuid import uuid4

from gabfin.oms.alpaca import (
    BrokerUnavailable, HttpRequest, MAX_BODY, ORIGIN, PaperConfig, http_transport,
)


def _number(value):
    if not isinstance(value, str):
        raise ValueError('decimal_string_required')
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError('finite_decimal_required')
    return result


class AlpacaAccountReader:
    """Only GET requests; external symbols remain visible and explicitly unmapped."""
    def __init__(self, config, *, clock, transport=None):
        self.config = PaperConfig.model_validate(config.model_dump())
        self.clock = clock
        self.transport = transport or http_transport

    def _read(self, path, *, array=False):
        response = self.transport(HttpRequest('GET', ORIGIN + path, {
            'APCA-API-KEY-ID': self.config.api_key.get_secret_value(),
            'APCA-API-SECRET-KEY': self.config.api_secret.get_secret_value(),
        }))
        if response.status != 200 or len(response.body) > MAX_BODY:
            raise ValueError('response_unavailable')
        value = json.loads(response.body)
        if not isinstance(value, list if array else dict):
            raise ValueError('response_shape_invalid')
        return value

    def capture_account(self, *, expected_account_id, max_capture_seconds=15):
        try:
            started = self.clock()
            before = self._read('/v2/account')
            positions = self._read('/v2/positions', array=True)
            orders = self._read('/v2/orders?status=open&limit=500&direction=asc', array=True)
            after = self._read('/v2/account')
            received = self.clock()
            # During regular market hours, mark-to-market equity and buying_power tick
            # continuously on open positions. Keep structural/cash invariants strict
            # (id, currency, status, cash) without rejecting normal live price ticks.
            if (not expected_account_id or after['id'] != expected_account_id
                    or any(before.get(k) != after.get(k) for k in ('id', 'currency', 'status', 'cash'))
                    or after['currency'] != 'USD'
                    or not isinstance(started, datetime) or started.utcoffset() is None
                    or received.utcoffset() is None
                    or not 0 <= (received-started).total_seconds() < max_capture_seconds):
                raise ValueError('account_observation_invalid')
            equity, buying_power = _number(after['equity']), _number(after['buying_power'])
            observed = []
            for row in positions:
                symbol = row['symbol']
                quantity, value = _number(row['qty']), _number(row['market_value'])
                if not isinstance(symbol, str) or not symbol or row['side'] not in ('long', 'short') or quantity == 0:
                    raise ValueError('position_invalid')
                quantity = abs(quantity) * (-1 if row['side'] == 'short' else 1)
                position = dict(symbol=symbol, quantity=str(quantity), market_value=str(value), mapping='unmapped')
                for key in ('avg_entry_price', 'current_price', 'unrealized_pl'):
                    try:
                        amount = _number(row.get(key))
                    except (ValueError, InvalidOperation):
                        continue
                    if key == 'unrealized_pl' or amount > 0:
                        position[key] = str(amount)
                observed.append(position)
            if len({row['symbol'] for row in observed}) != len(observed):
                raise ValueError('duplicate_position')
            pending = []
            for row in orders:
                qty, filled = _number(row['qty']), _number(row['filled_qty'])
                if qty <= 0 or not 0 <= filled < qty or row['side'] not in ('buy', 'sell'):
                    raise ValueError('order_invalid')
                if not all(isinstance(row[k], str) and row[k] for k in ('id', 'symbol', 'status')):
                    raise ValueError('order_identity_invalid')
                price = _number(row['limit_price']) if row.get('limit_price') is not None else None
                if price is not None and price <= 0:
                    raise ValueError('order_price_invalid')
                pending.append(dict(broker_id=row['id'], symbol=row['symbol'], side=row['side'],
                    remaining_quantity=str(qty-filled), limit_price=str(price) if price is not None else None,
                    status=row['status'], mapping='unmapped'))
            if len({row['broker_id'] for row in pending}) != len(pending):
                raise ValueError('duplicate_order')
            account = dict(equity=str(equity), buying_power=str(buying_power), currency='USD', status=after['status'])
            for flag in ('trading_blocked', 'account_blocked'):
                if type(after[flag]) is not bool:
                    raise ValueError('account_flag_invalid')
                account[flag] = after[flag]
            for name in ('cash', 'last_equity'):
                if after.get(name) is not None:
                    account[name] = str(_number(after[name]))
            return dict(account_id=expected_account_id, capture_id=str(uuid4()), source='alpaca_paper_readonly',
                as_of=started.isoformat(), received_at=received.isoformat(), atomic=False,
                complete=len(orders) < 500, reasons=['open_orders_truncated'] if len(orders) >= 500 else [],
                account=account, positions=observed, orders=pending,
                max_weight=str(max((abs(Decimal(r['market_value'])) for r in observed), default=Decimal(0))/equity)
                    if equity > 0 else None)
        except Exception:
            raise BrokerUnavailable() from None

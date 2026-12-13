"""Explicit Alpaca paper REST boundary. No retries, redirects or live origin."""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID, uuid5, NAMESPACE_URL

from pydantic import BaseModel, ConfigDict, SecretStr, model_validator

from gabfin.contracts.order import OrderCommand, OrderEvent

ORIGIN = 'https://paper-api.alpaca.markets'
MAX_BODY = 1024*1024


class BrokerUnavailable(RuntimeError):
    def __init__(self):
        super().__init__('broker_unavailable')


class PaperConfig(BaseModel):
    model_config = ConfigDict(frozen=True,extra='forbid')
    environment: str
    base_url: str
    api_key: SecretStr
    api_secret: SecretStr

    @model_validator(mode='after')
    def paper_only(self):
        if self.environment != 'paper' or self.base_url != ORIGIN:
            raise ValueError('Exact paper environment and origin required')
        if not self.api_key.get_secret_value().strip() or not self.api_secret.get_secret_value().strip():
            raise ValueError('Paper credentials required')
        return self


def load_paper_config(environ=None):
    """Read existing credential names; explicit paper flags are both mandatory."""
    import os
    env=os.environ if environ is None else environ
    if env.get('APP_ENV')!='paper' or env.get('APCA_PAPER')!='true':
        raise ValueError('Explicit APP_ENV=paper and APCA_PAPER=true required')
    return PaperConfig(environment='paper',base_url=ORIGIN,
        api_key=SecretStr(env.get('APCA_API_KEY_ID','')),
        api_secret=SecretStr(env.get('APCA_API_SECRET_KEY','')))


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict = field(repr=False)
    body: bytes | None = field(default=None,repr=False)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes = field(repr=False)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def http_transport(request):
    opener = build_opener(NoRedirect())
    req = Request(request.url,data=request.body,headers=request.headers,method=request.method)
    try:
        with opener.open(req,timeout=10) as response:
            body = response.read(MAX_BODY+1)
            if len(body)>MAX_BODY:
                raise BrokerUnavailable()
            return HttpResponse(response.status,body)
    except HTTPError as error:
        error.close()
        return HttpResponse(error.code,b'')


class AlpacaPaperBroker:
    def __init__(self,config,*,clock,symbol_lookup,transport=None,default_capture_seconds=5):
        self.config = PaperConfig.model_validate(config.model_dump())
        self.clock,self.symbol_lookup = clock,symbol_lookup
        self.transport = transport or http_transport
        self.default_capture_seconds = default_capture_seconds

    def _request(self,method,path,body=None,*,missing=False,array=False):
        request = HttpRequest(method,ORIGIN+path,{'APCA-API-KEY-ID':self.config.api_key.get_secret_value(),
            'APCA-API-SECRET-KEY':self.config.api_secret.get_secret_value(),'Content-Type':'application/json'},
            json.dumps(body,allow_nan=False).encode() if body is not None else None)
        try:
            response = self.transport(request)
            if missing and response.status==404:
                return None
            if response.status not in (200,201,204) or len(response.body)>MAX_BODY:
                raise ValueError('Unavailable response')
            if response.status==204:
                return None
            value = json.loads(response.body)
            if not isinstance(value,list if array else dict):
                raise ValueError('Unexpected response shape')
            return value
        except Exception:
            raise BrokerUnavailable() from None

    def _event(self,data,key,command=None):
        try:
            if UUID(data['client_order_id']) != key:
                raise ValueError('Identity mismatch')
            broker_id = data['id']
            if not isinstance(broker_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',broker_id):
                raise ValueError('Invalid broker identity')
            for name in ('qty','filled_qty'):
                if not isinstance(data[name],str):
                    raise ValueError('Decimal wire must be string')
            qty,filled = Decimal(data['qty']),Decimal(data['filled_qty'])
            if not qty.is_finite() or not filled.is_finite() or qty<=0 or filled<0 or filled>qty:
                raise ValueError('Invalid quantity')
            if command is not None:
                if (qty != command.qty or data['side'] != command.side
                        or data['symbol'] != self.symbol_lookup(command.instrument)):
                    raise ValueError('Command mismatch')
            statuses = {'new':'acknowledged','accepted':'acknowledged','pending_new':'unknown',
                'accepted_for_bidding':'acknowledged','partially_filled':'partial','filled':'filled',
                'canceled':'canceled','expired':'canceled','rejected':'rejected',
                'pending_cancel':'unknown','pending_replace':'unknown','done_for_day':'unknown',
                'stopped':'unknown','suspended':'unknown','calculated':'unknown','replaced':'unknown'}
            status = statuses[data['status']]
            if status=='filled' and filled!=qty:
                raise ValueError('Incomplete fill')
            if status=='rejected' and filled>0:
                raise ValueError('Rejected fill')
            raw_price = data.get('filled_avg_price')
            if raw_price is not None and not isinstance(raw_price,str):
                raise ValueError('Price must be string')
            price = Decimal(raw_price) if raw_price is not None and filled>0 else None
            at = datetime.fromisoformat(data['updated_at'].replace('Z','+00:00'))
            now = self.clock()
            if at.tzinfo is None or now.tzinfo is None or at>now:
                raise ValueError('Invalid event time')
            identity = json.dumps(dict(id=broker_id,client=str(key),status=status,qty=str(qty),
                filled=str(filled),price=raw_price,at=at.isoformat()),sort_keys=True)
            digest = sha256(identity.encode()).hexdigest()
            event_id = uuid5(NAMESPACE_URL,'alpaca-paper:'+digest)
            return OrderEvent(schema_version='1.0',event_id=event_id,broker_id=broker_id,client_order_id=key,
                status=status,cum_fill_qty=filled,fill_price=price,
                fill_evidence='broker_reported' if price is not None else 'unavailable',
                evidence_id=event_id if price is not None else None,event_at=at,received_at=now,available_at=now,
                dedup_key='alpaca-paper:'+digest)
        except Exception:
            raise BrokerUnavailable() from None

    def capture_account(self,*,expected_account_id,instrument_lookup,max_capture_seconds=None,allow_live_mtm=True,
                        allow_unknown_external_symbols=False):
        from uuid import uuid4
        from gabfin.contracts.common import Money
        from gabfin.contracts.support import AccountSnapshot, Position
        from gabfin.oms.account import AccountCapture, PendingOrder
        from gabfin.oms.position_value import PositionValue
        try:
            capture_budget = self.default_capture_seconds if max_capture_seconds is None else max_capture_seconds
            if capture_budget<=0:
                raise ValueError('Invalid capture budget')
            started=self.clock()
            before=self._request('GET','/v2/account')
            positions=self._request('GET','/v2/positions',array=True)
            orders=self._request('GET','/v2/orders?status=open&limit=500&direction=asc',array=True)
            after=self._request('GET','/v2/account')
            now=self.clock()
            structural=('id','status','currency','trading_blocked','account_blocked','shorting_enabled')
            if any(before[key]!=after[key] for key in structural):
                raise ValueError('Account changed during capture')
            if ('cash' in before or 'cash' in after) and before.get('cash')!=after.get('cash'):
                raise ValueError('Account cash changed during capture')
            # When flat (no open positions) or strict mode, equity and buying_power must also stay invariant.
            # When open positions exist, mark-to-market equity/buying_power tick continuously during live RTH.
            if (not positions or not allow_live_mtm) and any(before[key]!=after[key] for key in ('equity','buying_power')):
                raise ValueError('Account changed during capture')
            if (not expected_account_id or after['id']!=expected_account_id or after['status']!='ACTIVE'
                    or after['currency']!='USD' or after['trading_blocked'] is not False
                    or after['account_blocked'] is not False or type(after['shorting_enabled']) is not bool):
                raise ValueError('Unusable account')
            if started.tzinfo is None or now.tzinfo is None or not 0<=(now-started).total_seconds()<capture_budget:
                raise ValueError('Capture stale')
            def number(value):
                if not isinstance(value,str):
                    raise ValueError('Decimal string required')
                result=Decimal(value)
                if not result.is_finite():
                    raise ValueError('Nonfinite value')
                return result
            def _resolve_inst(sym_text):
                resolved = instrument_lookup(sym_text)
                if isinstance(resolved, UUID):
                    return resolved
                if allow_unknown_external_symbols and isinstance(sym_text, str) and re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}', sym_text):
                    return uuid5(NAMESPACE_URL, 'gabfin:external:us:equity:' + sym_text)
                return None
            equity,buying_power=number(after['equity']),number(after['buying_power'])
            if equity<=0 or buying_power<0:
                raise ValueError('Invalid account balances')
            captured=[]; gross=Decimal(0); instruments=set()
            capture_id=uuid4(); valuations=[]
            for row in positions:
                instrument=_resolve_inst(row['symbol'])
                if not isinstance(instrument,UUID) or instrument in instruments:
                    raise ValueError('Unknown or duplicate position')
                instruments.add(instrument)
                qty=number(row['qty'])
                if row['side'] not in ('long','short') or qty==0:
                    raise ValueError('Invalid position')
                qty=abs(qty)*(1 if row['side']=='long' else -1)
                captured.append(Position(instrument_id=instrument,quantity=qty))
                market_value=number(row['market_value'])
                gross+=abs(market_value)
                valuations.append(PositionValue(expected_account_id,capture_id,row['symbol'],qty,
                    market_value,started,uuid4()))
            if len(orders)>=500:
                raise ValueError('Open order page may be incomplete')
            pending=[]; keys=set()
            for row in orders:
                instrument=_resolve_inst(row['symbol'])
                if not isinstance(instrument,UUID) or row['id'] in keys or row['side'] not in ('buy','sell'):
                    raise ValueError('Invalid open order')
                keys.add(row['id'])
                qty,filled=number(row['qty']),number(row['filled_qty'])
                if qty<=0 or not 0<=filled<qty or row['status'] in ('filled','canceled','expired','rejected'):
                    raise ValueError('Invalid pending quantity')
                price=number(row['limit_price']) if row.get('limit_price') is not None else None
                if price is not None and price<=0:
                    raise ValueError('Invalid pending price')
                pending.append(PendingOrder(row['id'],row['client_order_id'],instrument,row['side'],qty-filled,price))
            account=AccountSnapshot(schema_version='1.0',snapshot_id=capture_id,
                equity=Money(amount=equity,currency='USD'),buying_power=Money(amount=buying_power,currency='USD'),
                as_of=started)
            return AccountCapture(expected_account_id,account,tuple(captured),tuple(pending),gross,
                                  after['shorting_enabled'],started,
                                  cash=number(after['cash']) if after.get('cash') is not None else None,
                                  day_pnl=equity-number(after['last_equity']) if after.get('last_equity') is not None else None,
                                  position_values=tuple(valuations))
        except Exception:
            raise BrokerUnavailable() from None

    def submit(self,command):
        command = OrderCommand.model_validate_json(command.model_dump_json())
        try:
            symbol = self.symbol_lookup(command.instrument)
            if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',symbol):
                raise ValueError('Unregistered symbol')
            body = dict(symbol=symbol,side=command.side,qty=str(command.qty),type=command.type,
                time_in_force=command.tif,extended_hours=command.session!='regular',
                client_order_id=str(command.client_order_id))
            if command.limit_price is not None:
                body['limit_price']=str(command.limit_price)
            data = self._request('POST','/v2/orders',body)
            return self._event(data,command.client_order_id,command)
        except Exception:
            raise BrokerUnavailable() from None

    def lookup(self,client_order_id):
        key = UUID(str(client_order_id))
        data = self._request('GET','/v2/orders:by_client_order_id?client_order_id='+str(key),missing=True)
        return self._event(data,key) if data is not None else None

    def cancel(self,command):
        command = OrderCommand.model_validate_json(command.model_dump_json())
        # Stable client key lookup resolves broker ID; never interpolate caller text.
        data = self._request('GET','/v2/orders:by_client_order_id?client_order_id='+str(command.client_order_id),missing=True)
        if data is None:
            return None
        event = self._event(data,command.client_order_id,command)
        if event.status in ('filled','canceled','rejected'):
            return event
        self._request('DELETE','/v2/orders/'+event.broker_id)
        return None  # HTTP 204 acknowledges request, not terminal order state.

    def submit_protective_stop(self,*,symbol,side,qty,stop_price,client_order_id,limit_price=None):
        """Place a broker-side GTC protective stop (or stop_limit) order on Alpaca Paper."""
        try:
            sym = str(symbol).strip().upper()
            if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}', sym):
                raise ValueError('Invalid symbol')
            if side not in ('buy', 'sell'):
                raise ValueError('Invalid side')
            q = Decimal(qty)
            stp = Decimal(stop_price)
            if not q.is_finite() or q <= 0 or q != q.to_integral_value():
                raise ValueError('Positive whole-share qty required')
            if not stp.is_finite() or stp <= 0:
                raise ValueError('Positive stop_price required')
            cid = str(UUID(str(client_order_id)))
            body = {
                'symbol': sym,
                'side': side,
                'qty': str(q),
                'type': 'stop_limit' if limit_price is not None else 'stop',
                'time_in_force': 'gtc',
                'stop_price': str(stp),
                'client_order_id': cid,
            }
            if limit_price is not None:
                lp = Decimal(limit_price)
                if not lp.is_finite() or lp <= 0:
                    raise ValueError('Positive limit_price required')
                body['limit_price'] = str(lp)
            data = self._request('POST', '/v2/orders', body)
            broker_id = data.get('id')
            if not isinstance(broker_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', broker_id):
                raise ValueError('Invalid broker id')
            return {
                'broker_id': broker_id,
                'client_order_id': str(data.get('client_order_id') or cid),
                'symbol': str(data.get('symbol') or sym),
                'side': str(data.get('side') or side),
                'qty': str(data.get('qty') or q),
                'stop_price': str(data.get('stop_price') or stp),
                'status': str(data.get('status') or 'accepted'),
            }
        except Exception:
            raise BrokerUnavailable() from None

    def replace_order(self,broker_id,*,qty=None,stop_price=None,limit_price=None,client_order_id=None):
        """Atomically ratchet a broker-side protective order via PATCH /v2/orders/{id}."""
        try:
            bid = str(broker_id)
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', bid):
                raise ValueError('Invalid broker id')
            body = {}
            if qty is not None:
                q = Decimal(qty)
                if not q.is_finite() or q <= 0 or q != q.to_integral_value():
                    raise ValueError('Invalid qty')
                body['qty'] = str(q)
            if stop_price is not None:
                stp = Decimal(stop_price)
                if not stp.is_finite() or stp <= 0:
                    raise ValueError('Invalid stop_price')
                body['stop_price'] = str(stp)
            if limit_price is not None:
                lp = Decimal(limit_price)
                if not lp.is_finite() or lp <= 0:
                    raise ValueError('Invalid limit_price')
                body['limit_price'] = str(lp)
            if client_order_id is not None:
                body['client_order_id'] = str(UUID(str(client_order_id)))
            if not body:
                raise ValueError('Empty replace payload')
            data = self._request('PATCH', '/v2/orders/' + bid, body)
            return {
                'broker_id': str(data.get('id') or bid),
                'client_order_id': str(data.get('client_order_id') or ''),
                'stop_price': str(data.get('stop_price') or (stop_price if stop_price is not None else '')),
                'status': str(data.get('status') or 'replaced'),
            }
        except Exception:
            raise BrokerUnavailable() from None

    def cancel_by_broker_id(self,broker_id):
        """Cancel an open order directly by validated Alpaca broker order ID."""
        try:
            bid = str(broker_id)
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', bid):
                raise ValueError('Invalid broker id')
            self._request('DELETE', '/v2/orders/' + bid, missing=True)
            return True
        except Exception:
            raise BrokerUnavailable() from None


TRADE_UPDATES_WS_URL = 'wss://paper-api.alpaca.markets/stream'


class AlpacaTradeUpdatesStream:
    """Event-driven Alpaca Paper `trade_updates` WebSocket consumer (0 REST quota).

    Consumes live fill/cancel/reject push notifications so the swing executor does not
    poll REST every second (keeping REST usage well below Alpaca's 200 req/min limit).
    """

    def __init__(self, config: PaperConfig, *, on_update, url: str = TRADE_UPDATES_WS_URL):
        self.config = PaperConfig.model_validate(config.model_dump())
        self.on_update = on_update
        self.url = url
        self.connected = False
        self.events_received = 0
        self.last_event_at: datetime | None = None

    def parse_message(self, raw: str | bytes) -> dict | None:
        text = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
        payload = json.loads(text)
        if not isinstance(payload, dict):
            return None
        if payload.get('stream') != 'trade_updates':
            return None
        data = payload.get('data')
        if not isinstance(data, dict):
            return None
        order = data.get('order')
        if not isinstance(order, dict):
            return None
        return {
            'event': str(data.get('event') or ''),
            'broker_id': str(order.get('id') or ''),
            'client_order_id': str(order.get('client_order_id') or ''),
            'symbol': str(order.get('symbol') or ''),
            'side': str(order.get('side') or ''),
            'status': str(order.get('status') or ''),
            'qty': str(order.get('qty') or '0'),
            'filled_qty': str(order.get('filled_qty') or '0'),
            'filled_avg_price': order.get('filled_avg_price'),
            'updated_at': order.get('updated_at'),
            'raw': data,
        }

    async def run(self, stop_event, *, ws_connect=None) -> None:
        import asyncio
        if ws_connect is None:
            import websockets
            ws_connect = websockets.connect
        backoff = 1.0
        while not stop_event.is_set():
            try:
                async with ws_connect(self.url, ping_interval=30, ping_timeout=60) as ws:
                    await ws.send(json.dumps({
                        'action': 'auth',
                        'key': self.config.api_key.get_secret_value(),
                        'secret': self.config.api_secret.get_secret_value(),
                    }))
                    await ws.send(json.dumps({
                        'action': 'listen',
                        'data': {'streams': ['trade_updates']},
                    }))
                    self.connected = True
                    backoff = 1.0
                    while not stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except TimeoutError:
                            continue
                        parsed = self.parse_message(raw)
                        if parsed is not None:
                            self.events_received += 1
                            from datetime import timezone as _tz
                            self.last_event_at = datetime.now(_tz.utc)
                            result = self.on_update(parsed)
                            if asyncio.iscoroutine(result):
                                await result
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Exception:
                self.connected = False
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except TimeoutError:
                    pass
                backoff = min(30.0, backoff * 2.0)
        self.connected = False

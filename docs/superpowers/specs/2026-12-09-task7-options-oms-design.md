# Task 7: Single-Leg SPY Paper Options OMS Architecture & Safety Spec

- **Date**: 2026-12-09
- **Status**: Design + isolated implementation scaffold (`services/gabfin/oms/options_order.py`); runtime execution remains **disabled** until owner verifies Alpaca Paper **Level 2** permissions and passes Gate 7/8 sign-off.
- **Scope**: Single-leg `SPY` long `call`/`put` only on `https://paper-api.alpaca.markets` (`APP_ENV=paper` + `APCA_PAPER=true`). Equity OMS (`oms/engine.py`, `oms/alpaca.py`) stays strictly untouched.

## 1. Security & Permission Gates
1. **Explicit Level 2 Gate**: `AlpacaOptionsPaperAdapter(..., level2_verified=False)` refuses all order submissions with `OptionsLevel2Unverified`.
2. **Long-Only Enforcement**: `OptionOrderRequest` strictly rejects `side='sell'` with `position_effect='open'` (no uncovered short calls/puts, no spreads until Level 3).
3. **Order Shape Lock**: Only `order_type='limit'` and `time_in_force='day'` are permitted. Market orders and GTC orders are structurally rejected.
4. **Opening Liquidity & Price Pinning**: Opening buy orders require two-sided `bid/ask` spread `<= 10%` of mid and `limit_price == fill_price(bid, ask, 'buy')`.
5. **Macro Event Shield**: Opening orders invoke `blocked_by_event(today, events, calendar=calendar, window_trading_days=2)` and fail closed if an event is due or the calendar is `unverified`.

## 2. OCC Symbol Canonicalization
- Internal GabFin symbol: `O:SPY{YYMMDD}{C|P}{strike_x1000:08d}` (matches Massive & `options_contract.py`).
- Alpaca Orders API symbol: `SPY{YYMMDD}{C|P}{strike_x1000:08d}` (no `O:` prefix).
- Any underlying other than `SPY` or non-matching date/strike is rejected fail-closed.

## 3. Atomic Ledger, `UNKNOWN` Handling & Timeout Cancel
- Isolated SQLite tables (`oms_options_orders`, immutable `oms_options_history`, `oms_options_nta`) keep options state physically decoupled from `oms_orders` equity state during parallel paper development.
- Dispatch transitions `reserved -> send_pending` inside `BEGIN IMMEDIATE` before network call; transport timeout/exception transitions to `unknown` and preserves reservation without blind retry.
- Timeout cancel uses broker `DELETE /v2/orders/{broker_id}` after `limit_timeout_seconds` without chasing price.

## 4. Expiration Protection & Non-Trade Activity (NTA) Reconciliation
- ITM options auto-exercise on expiration if `$0.01+` ITM; Alpaca does not emit assignment/exercise alerts over quote WebSocket.
- `check_expiry_protection(today, calendar)` identifies open option positions at `T-1 regular session` (`exit_reason='expiry_day'`) and emits mandatory reduce-only closing orders (`side='sell', position_effect='close'`).
- `reconcile_activities(adapter)` polls `GET /v2/account/activities?activity_types=OPEXP,OPASN,OPEXC` alongside `GET /v2/positions` idempotently so exercises/assignments/expirations cannot drift silently.

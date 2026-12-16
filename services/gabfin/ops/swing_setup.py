"""Zero-argument trusted Swing Paper Executor setup (`gabfin.ops.swing_setup:swing_executor_factory`).

Loads `config/swing-paper-policy.json` (hard policy ceilings), wires `AlpacaPaperBroker`,
`AlpacaTradeUpdatesStream`, `OutboxStore`, `RiskService`, `RiskBasisStore`, `SwingConfigStore`,
`TradeJournalStore`, `DeskService`, `DeskBridge`, verified XNYS session resolver, read-only
`swing-proposals.sqlite` armed plans reader, and `SwingPaperRuntime` without ever writing
secrets to disk.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, time as dt_time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from gabfin.contracts.policy import PolicyVersion
from gabfin.oms.alpaca import AlpacaPaperBroker, AlpacaTradeUpdatesStream, load_paper_config
from gabfin.oms.bridge import DeskBridge
from gabfin.oms.desk import DeskService
from gabfin.oms.engine import OMSEngine
from gabfin.oms.store import OutboxStore
from gabfin.ops.notifications import Notifier
from gabfin.ops.swing_config import SwingConfigStore
from gabfin.ops.swing_market_feed import FEED_FILE, read_local_marks, write_local_json
from gabfin.ops.trade_journal import TradeJournalStore
from gabfin.risk.basis import RiskBasisStore
from gabfin.risk.policy import approval_digest
from gabfin.risk.service import RiskService
from gabfin.strategies.options_events import load_xnys_calendar_snapshot
from gabfin.swing.black_swan_sentinel import BlackSwanSentinel, SentinelConfig
from gabfin.swing.proposal_store import read_proposals_readonly
from gabfin.swing.swing_executor import ArmedTradePlan, SwingPaperRuntime
from gabfin.universe.directory import InstrumentDirectory

NY = ZoneInfo('America/New_York')
DEFAULT_POLICY_PATH = Path('config') / 'swing-paper-policy.json'


def load_swing_policy(repo_root: Path | None = None, *, approved_at: datetime | None = None) -> tuple[PolicyVersion, str]:
    """Load hard-ceiling swing policy and compute its canonical approval digest."""
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
    raw = json.loads((root / DEFAULT_POLICY_PATH).read_text(encoding='utf-8'))
    ts = approved_at or datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)
    policy_payload = {
        'schema_version': raw['schema_version'],
        'version': raw['version'],
        'allowed_strategies': raw['allowed_strategies'],
        'allowed_sessions': raw['allowed_sessions'],
        'allowed_assets': raw['allowed_assets'],
        'risk_bounds': raw['risk_bounds'],
        'approval_hash': None,
        'approved_at': ts.isoformat(),
        'status': 'approved',
    }
    draft = PolicyVersion.model_validate({**policy_payload, 'status': 'draft', 'approved_at': None})
    digest = approval_digest(draft)
    active = PolicyVersion.model_validate({**policy_payload, 'approval_hash': digest})
    return active, digest


def _build_session_resolver(repo_root: Path, now_fn):
    """Resolve current US equity session (`regular`/`pre_market`/`post_market`/`closed`) from verified XNYS snapshot."""
    snap = load_xnys_calendar_snapshot(repo_root)
    regular_by_day: dict = {}
    if snap is not None:
        for w in snap.windows:
            if w.session == 'regular':
                regular_by_day[w.start.astimezone(NY).date()] = (w.start, w.end)

    def _current_session() -> str:
        now_utc = now_fn().astimezone(timezone.utc)
        now_ny = now_utc.astimezone(NY)
        day = now_ny.date()
        bounds = regular_by_day.get(day)
        if bounds is None:
            # Outside cached snapshot range: fall back to weekday RTH bounds
            if day.weekday() >= 5:
                return 'closed'
            opens = datetime.combine(day, dt_time(9, 30), tzinfo=NY)
            closes = datetime.combine(day, dt_time(16, 0), tzinfo=NY)
        else:
            opens, closes = bounds
        if opens <= now_ny < closes:
            return 'regular'
        pre_open = datetime.combine(day, dt_time(4, 0), tzinfo=NY)
        post_close = datetime.combine(day, dt_time(20, 0), tzinfo=NY)
        if pre_open <= now_ny < opens:
            return 'pre_market'
        if closes <= now_ny < post_close:
            return 'post_market'
        return 'closed'

    return _current_session


def _read_owner_uuid(rt_dir: Path) -> UUID:
    owner_file = rt_dir / 'owner-id'
    if owner_file.is_file() and not owner_file.is_symlink():
        raw = owner_file.read_text(encoding='utf-8').strip()
        if raw:
            return UUID(raw)
    env_owner = os.environ.get('GABFIN_OWNER_ID', '').strip()
    if env_owner:
        try:
            return UUID(env_owner)
        except ValueError:
            pass
    return uuid5(NAMESPACE_URL, 'gabfin:local-owner')


def _read_account_id(rt_dir: Path, broker) -> str:
    env_acct = os.environ.get('APCA_ACCOUNT_ID', '').strip()
    if env_acct:
        return env_acct
    acct_file = rt_dir / 'paper-account-id'
    if acct_file.is_file() and not acct_file.is_symlink():
        val = acct_file.read_text(encoding='ascii').strip()
        if val:
            return val
    if broker is not None and hasattr(broker, '_request'):
        acct = broker._request('GET', '/v2/account')
        return str(acct['id'])
    raise RuntimeError('swing_paper_account_id_unavailable')


def _safe_dec(raw, default: Decimal = Decimal('0')) -> Decimal:
    try:
        d = Decimal(str(raw))
        return d if d.is_finite() else default
    except (InvalidOperation, ValueError, TypeError):
        return default


def swing_executor_factory(
    *,
    runtime_dir: Path | str | None = None,
    repo_root: Path | None = None,
    quote_source=None,
    session_source=None,
    armed_plans_source=None,
    broker=None,
    enable_desk_bridge: bool = True,
    enable_trade_stream: bool = True,
    sentinel_market_source=None,
    sentinel_config: SentinelConfig | None = None,
) -> tuple[SwingPaperRuntime, callable]:
    """Zero-argument factory compatible with `gabfin.ops.launcher:executor_process`."""
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
    rt_dir = Path(runtime_dir) if runtime_dir is not None else (root / 'runtime')
    rt_dir.mkdir(parents=True, exist_ok=True)

    now_fn = lambda: datetime.now(timezone.utc)
    policy, digest = load_swing_policy(root)
    directory = InstrumentDirectory(rt_dir / 'instruments.sqlite')

    def _inst_lookup(symbol: str) -> UUID | None:
        sym = symbol.strip().upper()
        info = directory.resolve(sym)
        if info and info.get('instrument_id'):
            return UUID(str(info['instrument_id']))
        return uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:' + sym)

    def _sym_lookup(inst_id: UUID) -> str | None:
        try:
            info = directory.by_id(inst_id)
            return str(info['symbol']).upper()
        except KeyError:
            return None

    paper_cfg = None
    if broker is None:
        paper_cfg = load_paper_config(os.environ)
        broker = AlpacaPaperBroker(
            paper_cfg,
            clock=now_fn,
            symbol_lookup=_sym_lookup,
            default_capture_seconds=15,
        )

    expected_account_id = _read_account_id(rt_dir, broker)
    owner_uuid = _read_owner_uuid(rt_dir)
    owner_str = str(owner_uuid)

    store = OutboxStore(rt_dir / 'swing-oms.sqlite')
    risk = RiskService(
        clock=now_fn,
        approval_lookup=lambda v: digest if v == policy.version else None,
        max_context_age=timedelta(seconds=30),
        max_quote_age=timedelta(seconds=5),
        decision_ttl=timedelta(seconds=15),
    )
    engine = OMSEngine(
        store=store,
        risk=risk,
        clock=now_fn,
        strategy_approval=lambda s, p: p == policy.version and (s == 'swing-multi-v1' or s in policy.allowed_strategies),
    )
    engine.start(
        account_id=expected_account_id,
        session_id=f'swing-{sha256(now_fn().isoformat().encode()).hexdigest()[:12]}',
        owner=owner_str,
    )

    risk_basis = RiskBasisStore(
        rt_dir / 'swing-risk-basis.sqlite',
        owner_id=owner_str,
        daily_loss=policy.risk_bounds.daily_loss,
        drawdown=policy.risk_bounds.runtime_drawdown,
    )
    config_store = SwingConfigStore(rt_dir / 'swing-runtime-config.json', clock=now_fn)
    journal_store = TradeJournalStore(rt_dir / 'trade-journal.sqlite', clock=now_fn)
    notifier = Notifier(rt_dir / 'alerts.sqlite', send=lambda _: None, clock=now_fn)
    sentinel_path = rt_dir / 'swing-sentinel-state.json'
    if sentinel_path.is_symlink() or (sentinel_path.is_file() and sentinel_path.stat().st_size > 64 * 1024):
        raise ValueError('invalid_sentinel_state_file')
    sentinel_state = json.loads(sentinel_path.read_text(encoding='utf-8')) if sentinel_path.is_file() else None
    proposals_db = rt_dir / 'swing-proposals.sqlite'

    resolved_session_source = session_source or _build_session_resolver(root, now_fn)

    def _default_armed_plans() -> list[ArmedTradePlan]:
        ny_today = now_fn().astimezone(NY).date().isoformat()
        data = read_proposals_readonly(
            proposals_db,
            trading_day=ny_today,
            current_trading_day=ny_today,
            include_history=False,
            limit=50,
        )
        plans: list[ArmedTradePlan] = []
        for row in data.get('proposals') or ():
            if row.get('execution_status') != 'waiting_trigger':
                continue
            if row.get('verdict_code') not in ('APPROVE', 'REDUCE'):
                continue
            if int(row.get('suggested_shares') or 0) <= 0:
                continue
            sym = str(row.get('symbol') or '').upper()
            inst_id = _inst_lookup(sym)
            if inst_id is None:
                continue
            entry_px = _safe_dec(row.get('entry_price'))
            chase_px = _safe_dec(row.get('max_chase_price'), entry_px * Decimal('1.015'))
            stop_px = _safe_dec(row.get('stop_price'))
            target_px = _safe_dec(row.get('target_2r_price'), entry_px + Decimal('2') * max(Decimal('0.01'), entry_px - stop_px))
            if entry_px <= 0 or stop_px <= 0 or stop_px >= entry_px:
                continue
            plans.append(
                ArmedTradePlan(
                    proposal_id=str(row['proposal_id']),
                    symbol=sym,
                    instrument_id=inst_id,
                    strategy=str(row.get('strategy') or 'swing-multi-v1'),
                    side=str(row.get('side') or 'long'),
                    verdict=str(row['verdict_code']),
                    score_10=_safe_dec(row.get('total_score_10'), Decimal('7.5')),
                    entry_trigger_price=entry_px,
                    max_chase_price=chase_px,
                    stop_price=stop_px,
                    target_2r_price=target_px,
                    size_multiplier=_safe_dec(row.get('size_multiplier'), Decimal('1.0')),
                    sector=str(row.get('sector') or 'Other'),
                    sic_code=row.get('sic_code'),
                    ai_reason=str(row.get('status_detail_zh') or ''),
                    manual_approved=bool(row.get('manual_approved', False)),
                    trading_day=str(row.get('trading_day') or ny_today),
                    execution_status=str(row.get('execution_status') or 'waiting_trigger'),
                )
            )
        return plans

    active_plans_fn = armed_plans_source or _default_armed_plans

    # Bounded live quote source via Massive Snapshot REST (0 calls when idle / off-hours)
    snapshot_client = None
    if quote_source is None and os.environ.get('MASSIVE_API_KEY'):
        try:
            from gabfin.providers.massive.config import load_config as load_massive_config
            from gabfin.providers.massive.rest import MassiveRestClient
            from gabfin.providers.massive.snapshot import MassiveSnapshotClient

            snapshot_client = MassiveSnapshotClient(
                MassiveRestClient(load_massive_config()),
                ttl_seconds=3.0,
            )
        except Exception:
            snapshot_client = None

    def _default_quote_source() -> dict[UUID, Any]:
        if snapshot_client is None:
            return {}
        sess = resolved_session_source()
        if sess not in ('pre_market', 'regular', 'post_market'):
            return {}
        needed: dict[UUID, str] = {}
        for lot in engine.positions():
            sym = _sym_lookup(lot.instrument)
            if sym:
                needed[lot.instrument] = sym
        if sess == 'regular':
            for plan in active_plans_fn():
                needed[plan.instrument_id] = plan.symbol
        if not needed:
            return {}
        out: dict[UUID, Any] = {}
        for inst_id, sym in list(needed.items())[:16]:
            try:
                snap = snapshot_client.latest_quote(sym)
            except Exception:
                continue
            if not snap:
                continue
            fetched_at = now_fn().astimezone(timezone.utc)
            last_px = _safe_dec(snap.get('price'))
            bid_px = _safe_dec(snap.get('bid'), last_px)
            ask_px = _safe_dec(snap.get('ask'), last_px)
            if bid_px <= 0 or ask_px <= 0:
                continue
            if bid_px > ask_px:
                bid_px, ask_px = ask_px, bid_px
            ev_at = fetched_at
            raw_as_of = snap.get('as_of')
            if isinstance(raw_as_of, str) and raw_as_of:
                try:
                    ev_at = datetime.fromisoformat(raw_as_of).astimezone(timezone.utc)
                    if 0 < (ev_at - fetched_at).total_seconds() <= 1.0:
                        ev_at = fetched_at
                except ValueError:
                    ev_at = fetched_at
            out[inst_id] = SimpleNamespace(
                instrument=inst_id,
                bid=bid_px,
                ask=ask_px,
                last=last_px if last_px > 0 else ask_px,
                event_at=ev_at,
                available_at=fetched_at,
                verified=True,
            )
        return out

    runtime = SwingPaperRuntime(
        engine=engine,
        broker=broker,
        policy=policy,
        expected_account_id=expected_account_id,
        owner_id=owner_str,
        instrument_lookup=_inst_lookup,
        symbol_lookup=_sym_lookup,
        quote_source=quote_source or _default_quote_source,
        session_source=resolved_session_source,
        config_store=config_store,
        journal_store=journal_store,
        risk_basis=risk_basis,
        armed_plans_source=active_plans_fn,
        panic_lock_path=rt_dir / 'swing-panic-lock.json',
        sentinel=BlackSwanSentinel(
            sentinel_market_source if sentinel_market_source is not None else
            lambda symbols: read_local_marks(rt_dir / FEED_FILE, symbols),
            config=sentinel_config or config_store.load().sentinel,
            state=sentinel_state,
            save_state=lambda document: write_local_json(sentinel_path, document),
        ),
        sentinel_alert=notifier.enqueue,
    )

    if enable_desk_bridge:
        runtime.desk_service = DeskService(runtime, owner_id=owner_uuid, capture_max_age_seconds=90.0)
        runtime.desk_bridge = DeskBridge(rt_dir / 'desktop.sqlite', owner_id=owner_uuid, clock=now_fn)

    # Optional Alpaca `trade_updates` WebSocket listener thread for near-instant fill notifications
    stream_stop_flag = threading.Event()
    stream_thread: threading.Thread | None = None
    if enable_trade_stream and paper_cfg is not None:
        ws_stream = AlpacaTradeUpdatesStream(paper_cfg, on_update=runtime.handle_trade_update)

        def _stream_runner() -> None:
            async def _run() -> None:
                async def _watch() -> None:
                    while not stream_stop_flag.is_set():
                        await asyncio.sleep(0.5)
                    ws_stream.stop()

                watcher = asyncio.create_task(_watch())
                try:
                    await ws_stream.run_forever()
                except Exception:
                    pass
                finally:
                    watcher.cancel()

            try:
                asyncio.run(_run())
            except Exception:
                pass

        stream_thread = threading.Thread(target=_stream_runner, name='alpaca-trade-updates', daemon=True)
        stream_thread.start()

    def _flush() -> None:
        stream_stop_flag.set()
        if stream_thread is not None and stream_thread.is_alive():
            stream_thread.join(timeout=3.0)
        engine.close()

    return runtime, _flush

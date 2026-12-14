"""Durable daily & per-trade journal for 24/7 AI Swing Paper Trading.

Replaces rigid multi-week observation gates with transparent, per-trade and daily
performance attribution, AI verdict logging (including VETO tracking), and D016/D018
read-only query helpers for Telegram and Web UI.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from gabfin.storage.database import open_database

NY = ZoneInfo('America/New_York')
_REQUIRED_TABLES = frozenset({'journal_trades', 'journal_daily'})


def _dec_str(value: Decimal | str | int | float | None) -> str | None:
    if value is None:
        return None
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError('finite_decimal_required')
    return str(d)


def _round2(value: Decimal) -> str:
    return str(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


class TradeJournalStore:
    """SQLite WAL writer for structured trade lifecycle & daily summary records."""

    def __init__(self, path: Path | str, *, clock=None):
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS journal_trades (
                    trade_id TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    execution_mode TEXT NOT NULL,
                    ai_profile TEXT NOT NULL,
                    ai_verdict TEXT NOT NULL,
                    ai_score INTEGER,
                    ai_reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    qty TEXT NOT NULL,
                    entry_price TEXT,
                    stop_price TEXT,
                    exit_price TEXT,
                    exit_reason TEXT,
                    realized_pnl TEXT,
                    r_multiple TEXT,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT,
                    closed_trading_day TEXT,
                    mae_r TEXT,
                    mfe_r TEXT,
                    postmortem TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_journal_trades_day ON journal_trades(trading_day);
                CREATE INDEX IF NOT EXISTS idx_journal_trades_status ON journal_trades(status);
                CREATE TABLE IF NOT EXISTS journal_daily (
                    trading_day TEXT PRIMARY KEY,
                    equity_start TEXT NOT NULL,
                    equity_end TEXT NOT NULL,
                    day_pnl TEXT NOT NULL,
                    day_return_pct TEXT NOT NULL,
                    spy_return_pct TEXT,
                    drawdown_pct TEXT NOT NULL,
                    trades_opened INTEGER NOT NULL,
                    trades_closed INTEGER NOT NULL,
                    ai_approved INTEGER NOT NULL,
                    ai_vetoed INTEGER NOT NULL,
                    notes TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS journal_counterfactuals (
                    trade_id TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    ref_price TEXT,
                    stop_price TEXT,
                    reason TEXT NOT NULL,
                    price_5d TEXT,
                    return_5d_pct TEXT,
                    r_5d TEXT,
                    price_10d TEXT,
                    return_10d_pct TEXT,
                    r_10d TEXT,
                    price_20d TEXT,
                    return_20d_pct TEXT,
                    r_20d TEXT,
                    avoided_loss INTEGER,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_journal_cf_day ON journal_counterfactuals(trading_day);
                CREATE TABLE IF NOT EXISTS journal_discipline (
                    event_key TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    code TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_journal_discipline_day ON journal_discipline(trading_day);
            ''')
            existing_cols = {
                row[1] for row in db.execute('PRAGMA table_info(journal_trades)').fetchall()
            }
            for col_name, col_type in (
                ('closed_trading_day', 'TEXT'),
                ('mae_r', 'TEXT'),
                ('mfe_r', 'TEXT'),
            ):
                if col_name not in existing_cols:
                    db.execute(f'ALTER TABLE journal_trades ADD COLUMN {col_name} {col_type}')
            db.execute(
                'CREATE INDEX IF NOT EXISTS idx_journal_trades_closed_day ON journal_trades(closed_trading_day)'
            )

    @contextmanager
    def db(self):
        conn = open_database(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def record_open(
        self,
        *,
        trade_id: str,
        trading_day: date | str,
        symbol: str,
        side: str,
        strategy: str,
        execution_mode: str,
        ai_profile: str,
        ai_verdict: str,
        ai_score: int | None,
        ai_reason: str,
        qty: Decimal | str,
        entry_price: Decimal | str,
        stop_price: Decimal | str,
        opened_at: datetime | None = None,
    ) -> dict[str, Any]:
        day_s = trading_day.isoformat() if isinstance(trading_day, date) else str(trading_day)
        at_s = (opened_at or self.clock()).astimezone(timezone.utc).isoformat()
        with self.db() as db:
            db.execute(
                '''INSERT OR REPLACE INTO journal_trades(
                    trade_id, trading_day, symbol, side, strategy, execution_mode, ai_profile,
                    ai_verdict, ai_score, ai_reason, status, qty, entry_price, stop_price,
                    exit_price, exit_reason, realized_pnl, r_multiple, opened_at, closed_at,
                    closed_trading_day, mae_r, mfe_r, postmortem
                ) VALUES(?,?,?,?,?,?,?,?,?,?,'open',?,?,?,NULL,NULL,NULL,NULL,?,NULL,NULL,NULL,NULL,NULL)''',
                (
                    str(trade_id), day_s, symbol.upper(), side, strategy, execution_mode,
                    ai_profile, ai_verdict, ai_score, ai_reason[:500],
                    _dec_str(qty), _dec_str(entry_price), _dec_str(stop_price), at_s,
                ),
            )
            row = db.execute('SELECT * FROM journal_trades WHERE trade_id=?', (str(trade_id),)).fetchone()
            return dict(row)

    def record_close(
        self,
        *,
        trade_id: str,
        exit_price: Decimal | str,
        exit_reason: str,
        realized_pnl: Decimal | str,
        r_multiple: Decimal | str | None = None,
        closed_at: datetime | None = None,
        closed_trading_day: date | str | None = None,
        mae_r: Decimal | str | None = None,
        mfe_r: Decimal | str | None = None,
        postmortem: str | None = None,
    ) -> dict[str, Any]:
        ts = (closed_at or self.clock()).astimezone(timezone.utc)
        at_s = ts.isoformat()
        if closed_trading_day is None:
            closed_day_s = ts.astimezone(NY).date().isoformat()
        elif isinstance(closed_trading_day, date):
            closed_day_s = closed_trading_day.isoformat()
        else:
            closed_day_s = str(closed_trading_day)
        with self.db() as db:
            existing = db.execute('SELECT * FROM journal_trades WHERE trade_id=?', (str(trade_id),)).fetchone()
            if existing is None:
                raise KeyError(f'trade_not_found:{trade_id}')
            db.execute(
                '''UPDATE journal_trades
                   SET status='closed', exit_price=?, exit_reason=?, realized_pnl=?,
                       r_multiple=?, closed_at=?, closed_trading_day=?, mae_r=?, mfe_r=?, postmortem=?
                   WHERE trade_id=?''',
                (
                    _dec_str(exit_price), exit_reason, _dec_str(realized_pnl),
                    _dec_str(r_multiple), at_s, closed_day_s,
                    _dec_str(mae_r), _dec_str(mfe_r),
                    (postmortem[:1000] if postmortem else None),
                    str(trade_id),
                ),
            )
            row = db.execute('SELECT * FROM journal_trades WHERE trade_id=?', (str(trade_id),)).fetchone()
            return dict(row)

    def record_discipline(self, *, event_key: str, code: str, at: datetime) -> None:
        with self.db() as db:
            db.execute(
                'INSERT OR IGNORE INTO journal_discipline(event_key, trading_day, code) VALUES(?,?,?)',
                (event_key, at.astimezone(NY).date().isoformat(), code),
            )

    def record_veto(
        self,
        *,
        trade_id: str,
        trading_day: date | str,
        symbol: str,
        side: str,
        strategy: str,
        execution_mode: str,
        ai_profile: str,
        ai_score: int | None,
        ai_reason: str,
        ref_price: Decimal | str | None = None,
        stop_price: Decimal | str | None = None,
        at: datetime | None = None,
    ) -> dict[str, Any]:
        day_s = trading_day.isoformat() if isinstance(trading_day, date) else str(trading_day)
        at_s = (at or self.clock()).astimezone(timezone.utc).isoformat()
        with self.db() as db:
            db.execute(
                '''INSERT OR IGNORE INTO journal_trades(
                    trade_id, trading_day, symbol, side, strategy, execution_mode, ai_profile,
                    ai_verdict, ai_score, ai_reason, status, qty, entry_price, stop_price,
                    exit_price, exit_reason, realized_pnl, r_multiple, opened_at, closed_at,
                    closed_trading_day, mae_r, mfe_r, postmortem
                ) VALUES(?,?,?,?,?,?,?,'VETO',?,?,'vetoed','0',?,?,NULL,'ai_veto',NULL,NULL,?,NULL,NULL,NULL,NULL,NULL)''',
                (
                    str(trade_id), day_s, symbol.upper(), side, strategy, execution_mode,
                    ai_profile, ai_score, ai_reason[:500],
                    _dec_str(ref_price), _dec_str(stop_price), at_s,
                ),
            )
            db.execute(
                '''INSERT OR IGNORE INTO journal_counterfactuals(
                    trade_id, trading_day, symbol, strategy, verdict, ref_price, stop_price,
                    reason, price_5d, return_5d_pct, r_5d, price_10d, return_10d_pct, r_10d,
                    price_20d, return_20d_pct, r_20d, avoided_loss, updated_at
                ) VALUES(?,?,?,?,'VETO',?,?,?,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,?)''',
                (
                    str(trade_id), day_s, symbol.upper(), strategy,
                    _dec_str(ref_price), _dec_str(stop_price), ai_reason[:500], at_s,
                ),
            )
            row = db.execute('SELECT * FROM journal_trades WHERE trade_id=?', (str(trade_id),)).fetchone()
            return dict(row)

    def update_counterfactual(
        self,
        *,
        trade_id: str,
        price_5d: Decimal | str | None = None,
        price_10d: Decimal | str | None = None,
        price_20d: Decimal | str | None = None,
        at: datetime | None = None,
    ) -> dict[str, Any]:
        """Fill +5D/+10D/+20D forward prices for a VETO/REDUCE counterfactual row."""
        at_s = (at or self.clock()).astimezone(timezone.utc).isoformat()
        with self.db() as db:
            existing = db.execute(
                'SELECT * FROM journal_counterfactuals WHERE trade_id=?',
                (str(trade_id),),
            ).fetchone()
            if existing is None:
                raise KeyError(f'counterfactual_not_found:{trade_id}')
            ref = Decimal(existing['ref_price']) if existing['ref_price'] else None
            stop = Decimal(existing['stop_price']) if existing['stop_price'] else None
            risk = (ref - stop) if (ref is not None and stop is not None and ref > stop) else None

            def _calc(px_in: Decimal | str | None, old_px: str | None, old_ret: str | None, old_r: str | None):
                if px_in is None:
                    return old_px, old_ret, old_r
                px = px_in if isinstance(px_in, Decimal) else Decimal(str(px_in))
                if not px.is_finite() or px <= 0:
                    raise ValueError('positive_finite_price_required')
                ret_s = _round2(((px - ref) / ref) * Decimal('100')) if (ref and ref > 0) else None
                r_s = _round2((px - ref) / risk) if (risk and risk > 0) else None
                return str(px), ret_s, r_s

            p5, ret5, r5 = _calc(price_5d, existing['price_5d'], existing['return_5d_pct'], existing['r_5d'])
            p10, ret10, r10 = _calc(price_10d, existing['price_10d'], existing['return_10d_pct'], existing['r_10d'])
            p20, ret20, r20 = _calc(price_20d, existing['price_20d'], existing['return_20d_pct'], existing['r_20d'])
            primary_ret = ret5 if ret5 is not None else (ret10 if ret10 is not None else ret20)
            avoided = (1 if Decimal(primary_ret) < 0 else 0) if primary_ret is not None else existing['avoided_loss']
            db.execute(
                '''UPDATE journal_counterfactuals
                   SET price_5d=?, return_5d_pct=?, r_5d=?,
                       price_10d=?, return_10d_pct=?, r_10d=?,
                       price_20d=?, return_20d_pct=?, r_20d=?,
                       avoided_loss=?, updated_at=?
                   WHERE trade_id=?''',
                (p5, ret5, r5, p10, ret10, r10, p20, ret20, r20, avoided, at_s, str(trade_id)),
            )
            row = db.execute(
                'SELECT * FROM journal_counterfactuals WHERE trade_id=?',
                (str(trade_id),),
            ).fetchone()
            return dict(row)

    def record_daily(
        self,
        *,
        trading_day: date | str,
        equity_start: Decimal | str,
        equity_end: Decimal | str,
        drawdown_pct: Decimal | str,
        spy_return_pct: Decimal | str | None = None,
        notes: str = '',
        recorded_at: datetime | None = None,
    ) -> dict[str, Any]:
        day_s = trading_day.isoformat() if isinstance(trading_day, date) else str(trading_day)
        eq_start = Decimal(str(equity_start))
        eq_end = Decimal(str(equity_end))
        if not eq_start.is_finite() or eq_start <= 0 or not eq_end.is_finite() or eq_end <= 0:
            raise ValueError('positive_equity_required')
        day_pnl = eq_end - eq_start
        day_ret = (day_pnl / eq_start) * Decimal('100')
        at_s = (recorded_at or self.clock()).astimezone(timezone.utc).isoformat()
        with self.db() as db:
            opened = db.execute(
                "SELECT count(*) FROM journal_trades WHERE trading_day=? AND status IN ('open','closed')",
                (day_s,),
            ).fetchone()[0]
            # Count closes strictly by America/New_York trading day (not raw UTC ISO prefix).
            closed_rows = db.execute(
                "SELECT closed_trading_day, closed_at FROM journal_trades WHERE status='closed'"
            ).fetchall()
            closed = 0
            for cr in closed_rows:
                cday = cr['closed_trading_day']
                if not cday and cr['closed_at']:
                    try:
                        cday = datetime.fromisoformat(cr['closed_at']).astimezone(NY).date().isoformat()
                    except ValueError:
                        cday = cr['closed_at'][:10]
                if cday == day_s:
                    closed += 1
            approved = db.execute(
                "SELECT count(*) FROM journal_trades WHERE trading_day=? AND ai_verdict IN ('APPROVE','REDUCE')",
                (day_s,),
            ).fetchone()[0]
            vetoed = db.execute(
                "SELECT count(*) FROM journal_trades WHERE trading_day=? AND status='vetoed'",
                (day_s,),
            ).fetchone()[0]
            db.execute(
                '''INSERT OR REPLACE INTO journal_daily(
                    trading_day, equity_start, equity_end, day_pnl, day_return_pct,
                    spy_return_pct, drawdown_pct, trades_opened, trades_closed,
                    ai_approved, ai_vetoed, notes, recorded_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    day_s, str(eq_start), str(eq_end), _round2(day_pnl), _round2(day_ret),
                    _dec_str(spy_return_pct), _dec_str(drawdown_pct),
                    int(opened), int(closed), int(approved), int(vetoed), notes[:500], at_s,
                ),
            )
            row = db.execute('SELECT * FROM journal_daily WHERE trading_day=?', (day_s,)).fetchone()
            return dict(row)


def read_journal_summary(db_path: Path | str, *, days: int = 7, trade_limit: int = 20) -> dict[str, Any]:
    """D016/D018 strictly read-only journal aggregation (never creates or locks DB)."""
    empty: dict[str, Any] = {
        'status': 'empty',
        'open_count': 0,
        'closed_count': 0,
        'wins': 0,
        'losses': 0,
        'win_rate_pct': None,
        'total_pnl': '0.00',
        'avg_r': None,
        'profit_factor': None,
        'ai_vetoed_count': 0,
        'veto_tracked_count': 0,
        'veto_avoided_count': 0,
        'veto_avoidance_rate_pct': None,
        'ai_net_r_saved': '0.00',
        'recent_trades': [],
        'daily_rows': [],
        'counterfactuals': [],
    }
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        return empty
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        tables = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('journal_trades','journal_daily')"
            ).fetchall()
        }
        if not _REQUIRED_TABLES.issubset(tables):
            return empty
        conn.row_factory = sqlite3.Row
        closed_rows = conn.execute(
            "SELECT realized_pnl, r_multiple FROM journal_trades WHERE status='closed'"
        ).fetchall()
        open_count = conn.execute("SELECT count(*) FROM journal_trades WHERE status='open'").fetchone()[0]
        vetoed_count = conn.execute("SELECT count(*) FROM journal_trades WHERE status='vetoed'").fetchone()[0]

        gross_win = Decimal('0')
        gross_loss = Decimal('0')
        total_pnl = Decimal('0')
        wins = 0
        losses = 0
        r_vals: list[Decimal] = []
        for row in closed_rows:
            try:
                pnl = Decimal(row['realized_pnl']) if row['realized_pnl'] is not None else Decimal('0')
            except InvalidOperation:
                pnl = Decimal('0')
            total_pnl += pnl
            if pnl > 0:
                wins += 1
                gross_win += pnl
            elif pnl < 0:
                losses += 1
                gross_loss += abs(pnl)
            if row['r_multiple'] is not None:
                try:
                    r_vals.append(Decimal(row['r_multiple']))
                except InvalidOperation:
                    pass

        closed_count = len(closed_rows)
        win_rate = _round2((Decimal(wins) / Decimal(closed_count)) * Decimal('100')) if closed_count > 0 else None
        avg_r = _round2(sum(r_vals, Decimal('0')) / Decimal(len(r_vals))) if r_vals else None
        profit_factor = _round2(gross_win / gross_loss) if gross_loss > 0 else (None if gross_win == 0 else 'INF')

        recent_trades = [
            dict(r) for r in conn.execute(
                'SELECT * FROM journal_trades ORDER BY opened_at DESC LIMIT ?',
                (max(1, min(trade_limit, 100)),),
            ).fetchall()
        ]
        daily_rows = [
            dict(r) for r in conn.execute(
                'SELECT * FROM journal_daily ORDER BY trading_day DESC LIMIT ?',
                (max(1, min(days, 90)),),
            ).fetchall()
        ]
        cf_rows: list[dict[str, Any]] = []
        veto_tracked = 0
        veto_avoided = 0
        ai_net_r_saved = Decimal('0')
        has_cf = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='journal_counterfactuals'"
        ).fetchone() is not None
        if has_cf:
            cf_rows = [
                dict(r) for r in conn.execute(
                    'SELECT * FROM journal_counterfactuals ORDER BY trading_day DESC, updated_at DESC LIMIT ?',
                    (max(1, min(trade_limit, 100)),),
                ).fetchall()
            ]
            all_cf = conn.execute(
                'SELECT avoided_loss, r_5d, r_10d, r_20d FROM journal_counterfactuals'
            ).fetchall()
            for r in all_cf:
                if r['avoided_loss'] is not None:
                    veto_tracked += 1
                    if int(r['avoided_loss']) == 1:
                        veto_avoided += 1
                r_raw = r['r_5d'] if r['r_5d'] is not None else (r['r_10d'] if r['r_10d'] is not None else r['r_20d'])
                if r_raw is not None:
                    try:
                        # A VETO on a signal that subsequently dropped (-1.5R) saved +1.5R;
                        # a VETO on a winner (+1.0R) cost -1.0R.
                        ai_net_r_saved -= Decimal(r_raw)
                    except InvalidOperation:
                        pass
        veto_avoid_rate = (
            _round2((Decimal(veto_avoided) / Decimal(veto_tracked)) * Decimal('100'))
            if veto_tracked > 0
            else None
        )
        return {
            'status': 'ok',
            'open_count': int(open_count),
            'closed_count': closed_count,
            'wins': wins,
            'losses': losses,
            'win_rate_pct': win_rate,
            'total_pnl': _round2(total_pnl),
            'avg_r': avg_r,
            'profit_factor': profit_factor,
            'ai_vetoed_count': int(vetoed_count),
            'veto_tracked_count': veto_tracked,
            'veto_avoided_count': veto_avoided,
            'veto_avoidance_rate_pct': veto_avoid_rate,
            'ai_net_r_saved': _round2(ai_net_r_saved),
            'recent_trades': recent_trades,
            'daily_rows': daily_rows,
            'counterfactuals': cf_rows,
        }
    except sqlite3.Error:
        return empty | {'status': 'unavailable'}
    finally:
        conn.close()

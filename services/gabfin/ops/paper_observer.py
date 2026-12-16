"""Session 8: 20-trading-day local paper observation ledger & audit aggregator.

Strict provenance separation:
- Only `provenance == 'broker_paper'` with `reconciliation_clean == True` and
  `unknown_count == 0` counts toward the 20-day engineering observation gate.
- `simulated_drill` records are preserved separately and never advance `20/20`.
- Read paths obey D016/D018 (`?mode=ro`, `busy_timeout=5000`, `query_only=ON`,
  non-symlink + required-table checks) and never mutate or initialize DBs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Literal

from gabfin.ops.health import doctor
from gabfin.storage.database import open_database
from gabfin.strategies.options_events import NY, load_xnys_calendar_snapshot_with_digest

TARGET_BROKER_PAPER_DAYS = 20
_REQUIRED_TABLES = frozenset({'paper_observation_days'})
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOWED_SESSIONS = frozenset({'pre_market', 'regular', 'post_market'})
_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_XNYS_DAYS_CACHE: dict[str, tuple[dict[date, tuple[datetime, datetime]], date, date]] = {}


def _valid_xnys_days(repo_root: Path) -> tuple[dict[date, tuple[datetime, datetime]], date, date] | None:
    loaded = load_xnys_calendar_snapshot_with_digest(repo_root)
    if loaded is None:
        return None
    cal, digest = loaded
    cached = _XNYS_DAYS_CACHE.get(digest)
    if cached is not None:
        return cached
    days = {
        w.start.astimezone(NY).date(): (w.start.astimezone(timezone.utc), w.end.astimezone(timezone.utc))
        for w in cal.windows
        if w.session == 'regular'
    }
    val = (days, cal.coverage_start.astimezone(NY).date(), cal.coverage_end.astimezone(NY).date())
    if len(_XNYS_DAYS_CACHE) >= 4:
        _XNYS_DAYS_CACHE.clear()
    _XNYS_DAYS_CACHE[digest] = val
    return val


def _xnys_session_window(day: date) -> tuple[datetime, datetime] | None:
    if type(day) is not date or day.weekday() >= 5:
        return None
    cov = _valid_xnys_days(_REPO_ROOT)
    if cov is None:
        return None
    days, start_day, end_day = cov
    if not (start_day <= day <= end_day):
        return None
    return days.get(day)


def _is_valid_trading_day(day: date) -> bool:
    return _xnys_session_window(day) is not None


def _is_full_session_interval(day: date, utc_start: datetime, utc_end: datetime) -> bool:
    win = _xnys_session_window(day)
    if win is None:
        return False
    win_start, win_end = win
    s = utc_start.astimezone(timezone.utc)
    e = utc_end.astimezone(timezone.utc)
    return (
        win_start - timedelta(hours=6) <= s <= win_start
        and win_end <= e <= win_end + timedelta(hours=12)
    )


@dataclass(frozen=True)
class ObservationDayRecord:
    trading_day: date
    strategy_version: str
    policy_version: str
    utc_start: datetime
    utc_end: datetime
    sessions_covered: tuple[str, ...]
    provenance: Literal['broker_paper', 'simulated_drill']
    doctor_state: str
    reconciliation_clean: bool
    orders_count: int
    fills_count: int
    unknown_count: int
    protection_alerts: int
    quote_p95_ms: int | None
    daily_return_pct: Decimal
    spy_return_pct: Decimal
    drawdown_pct: Decimal
    notes: str = ''
    broker_evidence_sha256: str | None = None

    def __post_init__(self) -> None:
        if not _is_valid_trading_day(self.trading_day):
            raise ValueError('Valid XNYS regular trading_day required')
        if self.provenance not in ('broker_paper', 'simulated_drill'):
            raise ValueError('Invalid provenance')
        if (not isinstance(self.utc_start, datetime) or not isinstance(self.utc_end, datetime)
                or self.utc_start.tzinfo is None or self.utc_start.utcoffset() is None
                or self.utc_end.tzinfo is None or self.utc_end.utcoffset() is None
                or self.utc_end <= self.utc_start):
            raise ValueError('Positive timezone-aware UTC interval required')
        if (not isinstance(self.sessions_covered, tuple) or not self.sessions_covered
                or any(type(s) is not str or s not in _ALLOWED_SESSIONS for s in self.sessions_covered)
                or len(set(self.sessions_covered)) != len(self.sessions_covered)):
            raise ValueError('Non-empty unique sessions_covered required')
        if type(self.reconciliation_clean) is not bool:
            raise ValueError('Boolean reconciliation_clean required')
        if any(not isinstance(v, Decimal) or not v.is_finite() for v in (self.daily_return_pct, self.spy_return_pct, self.drawdown_pct)):
            raise ValueError('Finite Decimal percentages required')
        if any(type(v) is not int or v < 0 for v in (self.orders_count, self.fills_count, self.unknown_count, self.protection_alerts)):
            raise ValueError('Non-negative integer counts required')
        if self.quote_p95_ms is not None and (type(self.quote_p95_ms) is not int or self.quote_p95_ms < 0):
            raise ValueError('Non-negative integer quote_p95_ms required')
        if self.broker_evidence_sha256 is not None and (
            type(self.broker_evidence_sha256) is not str
            or _SHA256_RE.fullmatch(self.broker_evidence_sha256) is None
        ):
            raise ValueError('Valid 64-char hex broker_evidence_sha256 or None required')


def compute_evidence_sha256(record: ObservationDayRecord) -> str:
    payload: dict[str, Any] = {
        'trading_day': record.trading_day.isoformat(),
        'strategy_version': record.strategy_version,
        'policy_version': record.policy_version,
        'utc_start': record.utc_start.astimezone(timezone.utc).isoformat(),
        'utc_end': record.utc_end.astimezone(timezone.utc).isoformat(),
        'sessions_covered': list(record.sessions_covered),
        'provenance': record.provenance,
        'doctor_state': record.doctor_state,
        'reconciliation_clean': bool(record.reconciliation_clean),
        'orders_count': record.orders_count,
        'fills_count': record.fills_count,
        'unknown_count': record.unknown_count,
        'protection_alerts': record.protection_alerts,
        'quote_p95_ms': record.quote_p95_ms,
        'daily_return_pct': str(record.daily_return_pct),
        'spy_return_pct': str(record.spy_return_pct),
        'drawdown_pct': str(record.drawdown_pct),
        'notes': record.notes,
    }
    if record.broker_evidence_sha256 is not None:
        payload['broker_evidence_sha256'] = record.broker_evidence_sha256
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    return sha256(encoded).hexdigest()


def _ensure_schema(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = open_database(path)
    try:
        with db:
            db.execute('''
                CREATE TABLE IF NOT EXISTS paper_observation_days (
                    trading_day TEXT PRIMARY KEY,
                    strategy_version TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    utc_start TEXT NOT NULL,
                    utc_end TEXT NOT NULL,
                    sessions_covered TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    doctor_state TEXT NOT NULL,
                    reconciliation_clean INTEGER NOT NULL,
                    orders_count INTEGER NOT NULL,
                    fills_count INTEGER NOT NULL,
                    unknown_count INTEGER NOT NULL,
                    protection_alerts INTEGER NOT NULL,
                    quote_p95_ms INTEGER,
                    daily_return_pct TEXT NOT NULL,
                    spy_return_pct TEXT NOT NULL,
                    drawdown_pct TEXT NOT NULL,
                    evidence_sha256 TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    broker_evidence_sha256 TEXT
                )
            ''')
            cols = {r[1] for r in db.execute('PRAGMA table_info(paper_observation_days)').fetchall()}
            if 'broker_evidence_sha256' not in cols:
                db.execute('ALTER TABLE paper_observation_days ADD COLUMN broker_evidence_sha256 TEXT')
    finally:
        db.close()


def _connect_readonly(path: Path, *, required_tables: frozenset[str]) -> sqlite3.Connection:
    if path.is_symlink() or not path.is_file():
        raise sqlite3.OperationalError('ledger_unavailable')
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        found = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if not required_tables.issubset(found):
            raise sqlite3.OperationalError('ledger_schema_incomplete')
    except BaseException:
        conn.close()
        raise
    conn.row_factory = sqlite3.Row
    return conn


def _is_provisional_intraday(existing: sqlite3.Row, trading_day: date, incoming: ObservationDayRecord) -> bool:
    if incoming.provenance != 'broker_paper':
        return False
    win = _xnys_session_window(trading_day)
    if win is None:
        return False
    _, win_end = win
    raw_end = existing['utc_end']
    if type(raw_end) is not str:
        return False
    try:
        prev_end = datetime.fromisoformat(raw_end)
    except ValueError:
        return False
    if prev_end.tzinfo is None or prev_end.utcoffset() is None:
        return False
    prev_end_utc = prev_end.astimezone(timezone.utc)
    return (
        prev_end_utc < win_end
        and incoming.utc_end.astimezone(timezone.utc) > prev_end_utc
        and existing['reconciliation_clean'] == 0
        and existing['unknown_count'] == 0
        and existing['protection_alerts'] == 0
        and existing['broker_evidence_sha256'] is None
    )


def append_observation_day(db_path: Path, record: ObservationDayRecord) -> str:
    path = Path(db_path)
    _ensure_schema(path)
    digest = compute_evidence_sha256(record)
    db = open_database(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute(
            '''SELECT provenance, evidence_sha256, utc_end, reconciliation_clean,
                      unknown_count, protection_alerts, broker_evidence_sha256
               FROM paper_observation_days WHERE trading_day=?''',
            (record.trading_day.isoformat(),),
        ).fetchone()
        if existing is not None:
            if existing['evidence_sha256'] == digest:
                db.commit()
                return digest
            if existing['provenance'] == 'broker_paper' and not _is_provisional_intraday(existing, record.trading_day, record):
                raise ValueError('finalized_observation_conflict')
        db.execute(
            '''INSERT OR REPLACE INTO paper_observation_days (
                trading_day, strategy_version, policy_version, utc_start, utc_end,
                sessions_covered, provenance, doctor_state, reconciliation_clean,
                orders_count, fills_count, unknown_count, protection_alerts,
                quote_p95_ms, daily_return_pct, spy_return_pct, drawdown_pct,
                evidence_sha256, notes, recorded_at, broker_evidence_sha256
            ) VALUES (
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
            )''',
            (
                record.trading_day.isoformat(),
                record.strategy_version,
                record.policy_version,
                record.utc_start.astimezone(timezone.utc).isoformat(),
                record.utc_end.astimezone(timezone.utc).isoformat(),
                json.dumps(list(record.sessions_covered)),
                record.provenance,
                record.doctor_state,
                int(record.reconciliation_clean),
                record.orders_count,
                record.fills_count,
                record.unknown_count,
                record.protection_alerts,
                record.quote_p95_ms,
                str(record.daily_return_pct),
                str(record.spy_return_pct),
                str(record.drawdown_pct),
                digest,
                record.notes,
                datetime.now(timezone.utc).isoformat(),
                record.broker_evidence_sha256,
            ),
        )
        db.commit()
        return digest
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def _load_oms_captures_readonly(oms_path: Path) -> tuple[list[sqlite3.Row], list[sqlite3.Row]] | None:
    if oms_path.is_symlink() or not oms_path.is_file():
        return None
    try:
        conn = _connect_readonly(oms_path, required_tables=frozenset({'oms_orders'}))
    except sqlite3.Error:
        return None
    try:
        orders = conn.execute('SELECT status, cum_fill_qty FROM oms_orders').fetchall()
        has_captures = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='oms_account_captures'",
        ).fetchone() is not None
        if not has_captures:
            return None
        cap_rows = conn.execute(
            'SELECT snapshot_id, account_id, broker_account_id, as_of, matched, mismatches '
            'FROM oms_account_captures ORDER BY as_of ASC, rowid ASC',
        ).fetchall()
        return orders, cap_rows
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _compute_day_broker_evidence(
    cap_rows: list[sqlite3.Row],
    *,
    trading_day: date,
    win_start: datetime,
    win_end: datetime,
    moment: datetime,
) -> str | None:
    if moment < win_end:
        return None
    day_captures: list[tuple[str, str, str, datetime]] = []
    for cap in cap_rows:
        raw_as_of = cap['as_of']
        if type(raw_as_of) is not str:
            return None
        try:
            dt = datetime.fromisoformat(raw_as_of)
        except ValueError:
            return None
        if dt.tzinfo is None or dt.utcoffset() is None:
            return None
        dt_utc = dt.astimezone(timezone.utc)
        if dt_utc.astimezone(NY).date() != trading_day or dt_utc > moment or dt_utc < win_start:
            continue
        raw_snap = cap['snapshot_id']
        raw_acct = cap['account_id']
        raw_broker_acct = cap['broker_account_id']
        raw_matched = cap['matched']
        raw_mismatches = cap['mismatches']
        if (type(raw_snap) is not str or not raw_snap.strip()
                or type(raw_acct) is not str or not raw_acct.strip()
                or type(raw_broker_acct) is not str or not raw_broker_acct.strip()
                or type(raw_matched) is not int or raw_matched != 1
                or type(raw_mismatches) is not str):
            return None
        try:
            decoded_mismatches = json.loads(raw_mismatches)
        except json.JSONDecodeError:
            return None
        if decoded_mismatches != []:
            return None
        day_captures.append((raw_snap, raw_acct, raw_broker_acct, dt_utc))

    if not day_captures:
        return None
    identities = {(acct, b_acct) for _, acct, b_acct, _ in day_captures}
    if len(identities) != 1:
        return None
    max_capture_dt = max(dt_utc for _, _, _, dt_utc in day_captures)
    if max_capture_dt < win_end - timedelta(minutes=5):
        return None

    acct, b_acct = next(iter(identities))
    ev_payload = {
        'trading_day': trading_day.isoformat(),
        'account_id_sha256': sha256(acct.encode('utf-8')).hexdigest(),
        'broker_account_sha256': sha256(b_acct.encode('utf-8')).hexdigest(),
        'captures': sorted([snap, dt_utc.isoformat()] for snap, _, _, dt_utc in day_captures),
    }
    return sha256(
        json.dumps(ev_payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8'),
    ).hexdigest()


def _readonly_oms_evidence(
    runtime: Path,
    *,
    trading_day: date,
    win_start: datetime,
    win_end: datetime,
    moment: datetime,
) -> tuple[int, int, int, str | None, bool]:
    oms_path = runtime / 'oms.sqlite'
    if oms_path.is_symlink():
        raise sqlite3.OperationalError('ledger_unavailable')
    if not oms_path.is_file():
        return 0, 0, 0, None, False
    conn = _connect_readonly(oms_path, required_tables=frozenset({'oms_orders'}))
    try:
        rows = conn.execute('SELECT status, cum_fill_qty FROM oms_orders').fetchall()
        has_captures = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='oms_account_captures'",
        ).fetchone() is not None
        cap_rows = (
            conn.execute(
                'SELECT snapshot_id, account_id, broker_account_id, as_of, matched, mismatches '
                'FROM oms_account_captures ORDER BY as_of ASC, rowid ASC',
            ).fetchall()
            if has_captures
            else []
        )
    finally:
        conn.close()
    orders_count = len(rows)
    fills_count = sum(1 for r in rows if r['status'] in ('partial', 'filled') or Decimal(str(r['cum_fill_qty'])) > 0)
    unknown_count = sum(1 for r in rows if r['status'] in ('unknown', 'send_pending'))
    if unknown_count > 0 or not has_captures:
        return orders_count, fills_count, unknown_count, None, False
    ev_digest = _compute_day_broker_evidence(
        cap_rows,
        trading_day=trading_day,
        win_start=win_start,
        win_end=win_end,
        moment=moment,
    )
    return orders_count, fills_count, unknown_count, ev_digest, (ev_digest is not None)


def capture_observation_day(
    runtime: Path,
    *,
    db_path: Path | None = None,
    trading_day: date,
    strategy_version: str = 'spy-orb-paper-v1',
    policy_version: str = 'paper-risk-2026-11-30-v1',
    provenance: Literal['broker_paper', 'simulated_drill'] = 'broker_paper',
    now: datetime | None = None,
    quote_p95_ms: int | None = None,
    daily_return_pct: Decimal = Decimal('0'),
    spy_return_pct: Decimal = Decimal('0'),
    drawdown_pct: Decimal = Decimal('0'),
    reconciliation_ok: bool | None = None,
    protection_alerts: int = 0,
    notes: str = '',
) -> dict[str, Any]:
    rt = Path(runtime)
    win = _xnys_session_window(trading_day)
    if win is None:
        raise ValueError('Valid XNYS regular trading_day required')
    win_start, win_end = win
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    doc = doctor(rt, now=moment)
    orders_count, fills_count, unknown_count, broker_ev_sha, oms_ev_clean = _readonly_oms_evidence(
        rt, trading_day=trading_day, win_start=win_start, win_end=win_end, moment=moment,
    )
    recon_health = doc['components']['reconciliation']['state'] == 'healthy'
    full_session = (moment >= win_end)
    if provenance == 'broker_paper':
        recon_clean = bool(
            (reconciliation_ok if reconciliation_ok is not None else recon_health)
            and recon_health
            and unknown_count == 0
            and full_session
            and oms_ev_clean
            and broker_ev_sha is not None
        )
        ev_digest = broker_ev_sha
    else:
        recon_clean = bool(
            (reconciliation_ok if reconciliation_ok is not None else recon_health)
            and unknown_count == 0
        )
        ev_digest = None
    record = ObservationDayRecord(
        trading_day=trading_day,
        strategy_version=strategy_version,
        policy_version=policy_version,
        utc_start=win_start,
        utc_end=moment,
        sessions_covered=('regular',),
        provenance=provenance,
        doctor_state=str(doc['state']),
        reconciliation_clean=recon_clean,
        orders_count=orders_count,
        fills_count=fills_count,
        unknown_count=unknown_count,
        protection_alerts=protection_alerts,
        quote_p95_ms=quote_p95_ms,
        daily_return_pct=daily_return_pct,
        spy_return_pct=spy_return_pct,
        drawdown_pct=drawdown_pct,
        notes=notes,
        broker_evidence_sha256=ev_digest,
    )
    target = Path(db_path) if db_path is not None else rt / 'paper-observation.sqlite'
    sha = append_observation_day(target, record)
    return {
        'trading_day': trading_day.isoformat(),
        'provenance': provenance,
        'doctor_state': record.doctor_state,
        'reconciliation_clean': recon_clean,
        'full_session_covered': full_session,
        'broker_evidence_sha256': ev_digest,
        'orders_count': orders_count,
        'fills_count': fills_count,
        'unknown_count': unknown_count,
        'evidence_sha256': sha,
    }


def observation_summary(db_path: Path, *, oms_path: Path | None = None) -> dict[str, Any]:
    path = Path(db_path)
    if path.is_symlink():
        raise sqlite3.OperationalError('ledger_unavailable')
    resolved_oms = Path(oms_path) if oms_path is not None else path.parent / 'oms.sqlite'
    if resolved_oms.is_symlink():
        raise sqlite3.OperationalError('ledger_unavailable')
    if not path.is_file():
        return {
            'status': 'not_started',
            'execution_authority': 'none',
            'broker_paper_days': 0,
            'clean_broker_days': 0,
            'simulated_drill_days': 0,
            'target_days': TARGET_BROKER_PAPER_DAYS,
            'remaining_days': TARGET_BROKER_PAPER_DAYS,
            'unknown_total': 0,
            'reconciliation_failures': 0,
            'tampered_days': 0,
            'unhealthy_doctor_days': 0,
            'protection_alert_days': 0,
            'incomplete_session_days': 0,
            'missing_broker_evidence_days': 0,
            'acceptance_ready': False,
            'promotion_requires_owner_signoff': True,
            'days': [],
        }
    oms_loaded = _load_oms_captures_readonly(resolved_oms)
    oms_unknowns = (
        sum(1 for o in oms_loaded[0] if o['status'] in ('unknown', 'send_pending'))
        if oms_loaded is not None
        else None
    )
    oms_caps = oms_loaded[1] if oms_loaded is not None else None
    conn = _connect_readonly(path, required_tables=_REQUIRED_TABLES)
    try:
        rows = conn.execute(
            'SELECT * FROM paper_observation_days ORDER BY trading_day ASC',
        ).fetchall()
    finally:
        conn.close()

    days_out: list[dict[str, Any]] = []
    broker_days = clean_broker_days = sim_days = unknown_total = recon_failures = 0
    tampered_days = unhealthy_doctor_days = protection_alert_days = 0
    incomplete_session_days = missing_broker_evidence_days = 0
    for r in rows:
        raw_prov = r['provenance']
        raw_doc = r['doctor_state']
        raw_recon = r['reconciliation_clean']
        raw_unk = r['unknown_count']
        raw_alerts = r['protection_alerts']
        raw_broker_ev = r['broker_evidence_sha256'] if 'broker_evidence_sha256' in r.keys() else None
        prov = raw_prov if type(raw_prov) is str else 'invalid'
        doc_state = raw_doc if type(raw_doc) is str else 'invalid'
        recon = (type(raw_recon) is int and raw_recon == 1)
        unk = raw_unk if (type(raw_unk) is int and raw_unk >= 0) else 1
        alerts_cnt = raw_alerts if (type(raw_alerts) is int and raw_alerts >= 0) else 1
        reconstructed: ObservationDayRecord | None = None
        integrity_ok = False
        try:
            text_cols = (
                'trading_day', 'strategy_version', 'policy_version', 'utc_start', 'utc_end',
                'sessions_covered', 'provenance', 'doctor_state', 'daily_return_pct',
                'spy_return_pct', 'drawdown_pct', 'evidence_sha256', 'notes',
            )
            if any(type(r[col]) is not str for col in text_cols):
                raise ValueError('Non-string text column')
            if raw_broker_ev is not None and (
                type(raw_broker_ev) is not str or _SHA256_RE.fullmatch(raw_broker_ev) is None
            ):
                raise ValueError('Invalid broker_evidence_sha256 column')
            if type(raw_recon) is not int or raw_recon not in (0, 1):
                raise ValueError('Invalid boolean column')
            for col in ('orders_count', 'fills_count', 'unknown_count', 'protection_alerts'):
                val = r[col]
                if type(val) is not int or val < 0:
                    raise ValueError(f'Invalid integer column: {col}')
            if r['quote_p95_ms'] is not None and (type(r['quote_p95_ms']) is not int or r['quote_p95_ms'] < 0):
                raise ValueError('Invalid quote_p95_ms')
            if prov not in ('broker_paper', 'simulated_drill'):
                raise ValueError('Invalid provenance')
            parsed_day = date.fromisoformat(r['trading_day'])
            if parsed_day.isoformat() != r['trading_day']:
                raise ValueError('Non-canonical trading_day')
            sess_raw = json.loads(r['sessions_covered'])
            if not isinstance(sess_raw, list) or not all(type(s) is str for s in sess_raw):
                raise ValueError('Invalid sessions_covered')
            daily_ret = Decimal(r['daily_return_pct'])
            spy_ret = Decimal(r['spy_return_pct'])
            dd_pct = Decimal(r['drawdown_pct'])
            if (str(daily_ret) != r['daily_return_pct']
                    or str(spy_ret) != r['spy_return_pct']
                    or str(dd_pct) != r['drawdown_pct']):
                raise ValueError('Non-canonical Decimal text')
            reconstructed = ObservationDayRecord(
                trading_day=parsed_day,
                strategy_version=r['strategy_version'],
                policy_version=r['policy_version'],
                utc_start=datetime.fromisoformat(r['utc_start']),
                utc_end=datetime.fromisoformat(r['utc_end']),
                sessions_covered=tuple(sess_raw),
                provenance=prov,  # type: ignore[arg-type]
                doctor_state=doc_state,
                reconciliation_clean=recon,
                orders_count=r['orders_count'],
                fills_count=r['fills_count'],
                unknown_count=unk,
                protection_alerts=alerts_cnt,
                quote_p95_ms=r['quote_p95_ms'],
                daily_return_pct=daily_ret,
                spy_return_pct=spy_ret,
                drawdown_pct=dd_pct,
                notes=r['notes'],
                broker_evidence_sha256=raw_broker_ev,
            )
            integrity_ok = (compute_evidence_sha256(reconstructed) == r['evidence_sha256'])
        except (ValueError, TypeError, KeyError, json.JSONDecodeError, InvalidOperation):
            integrity_ok = False

        if not integrity_ok:
            tampered_days += 1

        full_session_ok = (
            reconstructed is not None
            and 'regular' in reconstructed.sessions_covered
            and _is_full_session_interval(reconstructed.trading_day, reconstructed.utc_start, reconstructed.utc_end)
        )
        broker_evidence_ok = False
        if (reconstructed is not None
                and reconstructed.broker_evidence_sha256 is not None
                and oms_caps is not None):
            win = _xnys_session_window(reconstructed.trading_day)
            if win is not None:
                expected_ev = _compute_day_broker_evidence(
                    oms_caps,
                    trading_day=reconstructed.trading_day,
                    win_start=win[0],
                    win_end=win[1],
                    moment=reconstructed.utc_end.astimezone(timezone.utc),
                )
                broker_evidence_ok = (
                    expected_ev is not None
                    and expected_ev == reconstructed.broker_evidence_sha256
                )

        if prov == 'broker_paper':
            broker_days += 1
            unknown_total += unk
            if not recon:
                recon_failures += 1
            if doc_state != 'healthy':
                unhealthy_doctor_days += 1
            if alerts_cnt > 0:
                protection_alert_days += 1
            if not full_session_ok:
                incomplete_session_days += 1
            if not broker_evidence_ok:
                missing_broker_evidence_days += 1
            if (integrity_ok and recon and unk == 0 and doc_state == 'healthy'
                    and alerts_cnt == 0 and full_session_ok and broker_evidence_ok):
                clean_broker_days += 1
        elif prov == 'simulated_drill':
            sim_days += 1
        days_out.append({
            'trading_day': r['trading_day'],
            'strategy_version': r['strategy_version'],
            'policy_version': r['policy_version'],
            'provenance': prov,
            'doctor_state': doc_state,
            'reconciliation_clean': recon,
            'integrity_ok': integrity_ok,
            'full_session_ok': full_session_ok,
            'broker_evidence_ok': broker_evidence_ok,
            'orders_count': r['orders_count'],
            'fills_count': r['fills_count'],
            'unknown_count': unk,
            'protection_alerts': alerts_cnt,
            'quote_p95_ms': r['quote_p95_ms'],
            'daily_return_pct': r['daily_return_pct'],
            'spy_return_pct': r['spy_return_pct'],
            'drawdown_pct': r['drawdown_pct'],
            'evidence_sha256': r['evidence_sha256'],
            'notes': r['notes'],
        })

    remaining = max(0, TARGET_BROKER_PAPER_DAYS - clean_broker_days)
    ready = (
        clean_broker_days >= TARGET_BROKER_PAPER_DAYS
        and unknown_total == 0
        and recon_failures == 0
        and tampered_days == 0
        and unhealthy_doctor_days == 0
        and protection_alert_days == 0
        and incomplete_session_days == 0
        and missing_broker_evidence_days == 0
        and oms_unknowns == 0
    )
    status = 'tampered' if tampered_days > 0 else ('ready' if ready else ('in_progress' if broker_days > 0 else 'drills_only'))
    return {
        'status': status,
        'execution_authority': 'none',
        'broker_paper_days': broker_days,
        'clean_broker_days': clean_broker_days,
        'simulated_drill_days': sim_days,
        'target_days': TARGET_BROKER_PAPER_DAYS,
        'remaining_days': remaining,
        'unknown_total': unknown_total,
        'reconciliation_failures': recon_failures,
        'tampered_days': tampered_days,
        'unhealthy_doctor_days': unhealthy_doctor_days,
        'protection_alert_days': protection_alert_days,
        'incomplete_session_days': incomplete_session_days,
        'missing_broker_evidence_days': missing_broker_evidence_days,
        'acceptance_ready': ready,
        'promotion_requires_owner_signoff': True,
        'days': days_out,
    }

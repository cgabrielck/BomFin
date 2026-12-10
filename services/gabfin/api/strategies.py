"""Authenticated research views over local swing data and playbook artifacts."""
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import unicodedata
from tempfile import NamedTemporaryFile
from threading import Lock, RLock

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, TypeAdapter, field_validator
from starlette.concurrency import run_in_threadpool

from gabfin.api.analysis import _guarded_query
from gabfin.api.auth import read_origin, validate_request
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability, Role
from gabfin.contracts.market import AssetClass, TimeUnit
from gabfin.indicators.swing import SWING_CONTEXT, SwingBar, SwingIndicatorEngine
from gabfin.market.session import NEW_YORK
from gabfin.research.playbooks import EpisodeNote, PlaybookIndex, RuleCard
from gabfin.storage.manifest import read_manifest
from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS, SECTOR_ETF_SYMBOLS, compute_market_breadth
from gabfin.strategies.chart_annotations import (
    LENS_STRATEGIES, PINE_CAVEAT, SWING_TIMEFRAMES, TIMEFRAMES, build_chart_annotations, export_pinescript,
)
from gabfin.strategies.options_events import (
    load_verified_event_calendar,
    load_xnys_calendar_snapshot,
)
from gabfin.strategies.premarket_radar import build_premarket_radar
from gabfin.strategies.swing_replay import ReplayConfig, size_shares
from gabfin.strategies.swing_strategies import AVWAP_TRAP, SWING_STRATEGY_CATALOG, evaluate_swing_checklist

PREFIX = '/v1/strategies'
MODE = 'semi_auto_copilot'
MAX_TRIAGE_ITEMS = 500
NO_AUTHORITY = 'none'
G7_PENDING = 'G7_not_passed'
G7_REJECTED = 'G7_rejected_research_only'
FOLDS = ('fold_1', 'fold_2', 'fold_3')
PERIODS = (*FOLDS, 'main', 'continuous', 'fold_summary')
SUMMARY_KEYS = ('net_return', 'cagr', 'max_drawdown', 'win_rate', 'profit_factor', 'trade_count',
                'excess_vs_spy', 'compounded_net_return', 'worst_fold_drawdown', 'positive_folds')
DATASET_SYMBOLS = tuple('AAPL AMD AMZN AVGO CAT COST IWM JPM LLY META MSFT NFLX NVDA QQQ SPY TSLA UNH XOM'.split())
SYMBOL = re.compile(r'(?=.{1,15}\Z)[A-Z][A-Z0-9]*(?:[.\-][A-Z0-9]+)*\Z', re.ASCII)
CATEGORY_DIRECTORY = re.compile(r'\d{2}-[a-z0-9-]+')
SERIES_FIELDS = {'ema10': 'ema_10', 'ema21': 'ema_21', 'sma50': 'sma_50', 'sma150': 'sma_150',
                 'sma200': 'sma_200', 'rs_vs_spy': 'relative_strength_spy',
                 'volume_ratio_50': 'volume_ratio_50'}
STRATEGY_DETAILS = {
    'stage2_vcp_breakout': ('第二階段與 VCP 突破', 'JLaw／Minervini', '多頭領漲股收縮後放量突破',
                            'jlaw_vcp', 'jlaw_vcp', ('01-stock-selection', '02-chart-patterns-vcp')),
    'qullamaggie_flag_breakout': ('旗形動能突破', 'Qullamaggie', '強勢股上漲後縮量整理的多頭盤',
                                  'qullamaggie', 'qullamaggie', ('02-chart-patterns-vcp', '03-entry-exit-execution')),
    'donchian_trend_atr': ('唐奇安通道與 ATR 趨勢', '經典趨勢追蹤', '大盤偏多且價格走出明確趨勢',
                           'classic_trend', 'standard', ('03-entry-exit-execution', '05-market-regime-breadth')),
    'rsi2_trend_pullback': ('RSI(2) 趨勢回檔', '短期均值回歸', '長期升勢中的短期拉回',
                            'mean_reversion', 'defensive', ('03-entry-exit-execution', '04-risk-position-sizing')),
    'dual_momentum_rotation': ('雙動能 ETF 輪動', '相對與絕對動能', '中長期趨勢分化或大盤普遍轉弱',
                               'classic_trend', 'defensive', ('04-risk-position-sizing', '05-market-regime-breadth')),
    AVWAP_TRAP: ('錨定 VWAP 假跌破收復', '價量與支撐收復', '長期升勢中假跌破後收復支撐',
                 'classic_trend', 'standard', ('02-chart-patterns-vcp', '03-entry-exit-execution')),
}
LIMITATIONS = (
    '固定觀察名單並未按歷史當時成分重建，存在選樣與存活偏差。',
    '價格已按拆股調整，績效不含股息。',
    '主驗證、三段折疊和連續期間有重疊，應分開解讀。',
    '最終保留區間未納入此記分板，歷史數據只供研究。',
)


class StrategyPreferences(BaseModel):
    model_config = ConfigDict(extra='forbid')

    enabled_strategy_ids: list[StrictStr] = Field(max_length=len(SWING_STRATEGY_CATALOG))
    chart_preset: StrictStr = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
    playbook_lens: StrictStr = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
    risk_per_trade_pct: Decimal = Field(ge=Decimal('0.25'), le=Decimal('2.0'), allow_inf_nan=False)

    @field_validator('enabled_strategy_ids')
    @classmethod
    def known_strategies(cls, ids: list[str]) -> list[str]:
        if any(strategy_id not in SWING_STRATEGY_CATALOG for strategy_id in ids) or len(set(ids)) != len(ids):
            raise ValueError('Unknown or duplicate strategy ID')
        return ids

    def view(self) -> dict:
        return self.model_dump(mode='json') | {'execution_authority': NO_AUTHORITY, 'mode': MODE}


class StrategyTriage(BaseModel):
    model_config = ConfigDict(extra='forbid')

    symbol: StrictStr
    grade: StrictInt | None = Field(ge=1, le=3)
    note: StrictStr | None = Field(default=None, max_length=200)

    @field_validator('symbol')
    @classmethod
    def valid_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)

    @field_validator('note')
    @classmethod
    def sanitize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = re.sub(r'<[^<>]*>', '', value).replace('<', '').replace('>', '')
        text = ''.join(c if unicodedata.category(c) not in ('Cc', 'Cf') else ' ' for c in text)
        return ' '.join(text.split()) or None


_TRIAGE_ROWS = TypeAdapter(dict[str, StrategyTriage])


class TriageLimitError(ValueError):
    """Raised when stored triage symbols exceed MAX_TRIAGE_ITEMS."""


def _playbook_summary(document: EpisodeNote | RuleCard) -> dict:
    if isinstance(document, EpisodeNote):
        key, doc_id, metadata = 'doc_id', document.doc_id, document.meta
        sources = [str(document.meta.url)]
    else:
        key, doc_id, metadata = 'card_id', document.card_id, document
        sources = list(document.source_urls)
    return {key: doc_id, 'title': metadata.title, 'youtuber': metadata.youtuber,
            'category': metadata.category, 'summary': document.summary[:220],
            'evidence_id': str(document.evidence_id), 'content_hash': document.content_hash,
            'source_urls': sources, 'verification_status': metadata.verification_status}


@dataclass(frozen=True)
class StrategyPlaybooks:
    index: PlaybookIndex
    episode_ids: tuple[str, ...]

    @classmethod
    def from_directory(cls, notes: Path, cards: Path | None = None):
        with_index = PlaybookIndex()
        try:
            with_index.sync_directory(notes, cards)
            # PlaybookIndex searches literal phrases. Keep IDs for browsing without a query.
            episode_ids = {EpisodeNote.from_markdown(path.read_text(encoding='utf-8-sig')).doc_id
                           for path in notes.rglob('*.md') if CATEGORY_DIRECTORY.fullmatch(path.parent.name)}
            return cls(with_index, tuple(sorted(episode_ids)))
        except BaseException:
            with_index.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.index.close()

    def browse(self, query: str, *, youtuber: str | None, category: str | None, limit: int) -> list[dict]:
        if query:
            matches = self.index.search(query, youtuber=youtuber, category=category, limit=limit)
            return [_playbook_summary(self.index.read(match.get('doc_id') or match['card_id']))
                    for match in matches]
        ids = sorted((*self.episode_ids, *(card.card_id for card in self.index.cards())))
        results = []
        for doc_id in ids:
            row = _playbook_summary(self.index.read(doc_id))
            if (youtuber is None or youtuber == row['youtuber']) and (category is None or category == row['category']):
                results.append(row)
                if len(results) == limit:
                    break
        return results


def _valid_periods(periods: object) -> bool:
    if not isinstance(periods, dict) or not all(isinstance(periods.get(key), dict) for key in PERIODS):
        return False
    yearly = periods['continuous'].get('yearly')
    if not isinstance(yearly, dict):
        return False
    if any(not isinstance(yearly.get(year), dict) or yearly[year].get('regime') != regime
           for year, regime in (('2022', 'bear'), ('2023', 'bull'), ('2024', 'bull'), ('2025', 'chop'))):
        return False
    for row in (*(periods[key] for key in PERIODS[:-1]), *(yearly[year] for year in ('2022', '2023', '2024', '2025'))):
        if type(row.get('trade_count')) is not int or row['trade_count'] < 0:
            return False
        for key in ('net_return', 'cagr', 'max_drawdown'):
            value = row.get(key)
            if not isinstance(value, str) or not Decimal(value).is_finite():
                return False
    return True


def _invalid_json_constant(value):
    raise ValueError(f'Invalid JSON constant: {value}')


def _display_number(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _strategy_row(strategy_id: str, preferences: StrategyPreferences, scoreboard: dict | None) -> dict:
    source = SWING_STRATEGY_CATALOG[strategy_id]
    name, style, regime, preset, lens, topics = STRATEGY_DETAILS[strategy_id]
    gate = scoreboard['g7'][strategy_id] if scoreboard and strategy_id in scoreboard['strategies'] else None
    return {'strategy_id': strategy_id, **source, 'name': name, 'style': style, 'regime': regime,
            'risk_tier': 'defensive' if source['risk_tier'] == 'defensive' else 'growth_swing',
            'required_indicator_preset': preset, 'recommended_playbook_lens': lens,
            'playbook_topics': [{'lens': lens, 'category': category,
                                 'href': f'{PREFIX}/playbooks?category={category}'} for category in topics],
            'g7_status': gate['status'] if gate else G7_PENDING, 'execution_authority': NO_AUTHORITY,
            'enabled_for_scan': strategy_id in preferences.enabled_strategy_ids,
            'default_preset': preferences.chart_preset, 'default_playbook_lens': preferences.playbook_lens}


def _summary(periods: dict | None) -> dict | None:
    if periods is None:
        return None
    return {period: {key: value for key, value in periods[period].items() if key in SUMMARY_KEYS}
            for period in PERIODS}


@lru_cache(maxsize=8)
def _calendar(first_year: int, last_year: int):
    # Optional dependency is loaded only for configured local tape reads.
    from exchange_calendars import get_calendar

    return get_calendar('XNYS', start=f'{first_year - 1}-12-15', end=f'{last_year + 1}-01-15')


@dataclass(frozen=True)
class _DailyTape:
    bars: tuple[SwingBar, ...] = ()
    sessions: tuple[date, ...] = ()


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # On Windows the temporary file must be closed before replacement.
    with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            pending.replace(path)
        finally:
            tmp.close()
            pending.unlink(missing_ok=True)


class StrategyLab:
    def __init__(self, dataset_root: Path, preferences_path: Path, *,
                 playbooks: StrategyPlaybooks | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 market_data=None, news_service=None,
                 event_calendar_root: Path | None = None):
        self.tape_root = dataset_root / 'tape'
        self.scoreboard_path = dataset_root / 'scoreboard-v1/scoreboard.json'
        self.preferences_path = preferences_path
        self.playbooks = playbooks
        self.clock = clock
        self.market_data = market_data
        self.news_service = news_service
        self.event_calendar_root = Path(event_calendar_root) if event_calendar_root is not None else Path(__file__).resolve().parents[3]
        self._preferences_lock = RLock()
        self._triage_lock = RLock()

    def preferences(self) -> StrategyPreferences:
        with self._preferences_lock:
            try:
                return StrategyPreferences.model_validate_json(self.preferences_path.read_bytes())
            except FileNotFoundError:
                default_ids = [
                    strategy_id for strategy_id, meta in SWING_STRATEGY_CATALOG.items()
                    if meta.get('standalone_entry', True)
                ]
                return StrategyPreferences(enabled_strategy_ids=default_ids,
                                           chart_preset='jlaw_vcp', playbook_lens='standard',
                                           risk_per_trade_pct=Decimal('1.0'))

    def save(self, preferences: StrategyPreferences) -> None:
        with self._preferences_lock:
            _atomic_write(self.preferences_path, preferences.model_dump_json(indent=2).encode('utf-8'))

    @property
    def triage_path(self) -> Path:
        return self.preferences_path.with_name('strategy-triage.json')

    def _triage_rows(self) -> dict[str, StrategyTriage]:
        try:
            rows = _TRIAGE_ROWS.validate_json(self.triage_path.read_bytes())
        except FileNotFoundError:
            return {}
        if any(symbol != item.symbol or item.grade is None for symbol, item in rows.items()):
            raise ValueError('Invalid stored triage flags')
        return rows

    def triage(self) -> list[dict]:
        with self._triage_lock:
            return [item.model_dump() for _, item in sorted(self._triage_rows().items())]

    def save_triage(self, item: StrategyTriage) -> dict | None:
        with self._triage_lock:
            rows = self._triage_rows()
            if item.grade is None:
                if rows.pop(item.symbol, None) is None:
                    return None
            else:
                if item.symbol not in rows and len(rows) >= MAX_TRIAGE_ITEMS:
                    raise TriageLimitError('Strategy triage limit reached')
                previous = rows.get(item.symbol)
                if previous is not None and 'note' not in item.model_fields_set:
                    item = item.model_copy(update={'note': previous.note})
                rows[item.symbol] = item
            _atomic_write(self.triage_path, _TRIAGE_ROWS.dump_json(dict(sorted(rows.items())), indent=2))
            return item.model_dump() if item.grade is not None else None

    def holdout_reserved_from(self) -> date | None:
        raw = self.scoreboard()
        if not raw or raw.get('final_consumed') is not False:
            return None
        dataset = raw.get('dataset')
        if not isinstance(dataset, dict):
            return None
        reserved = dataset.get('holdout_reserved_from')
        if not isinstance(reserved, str):
            return None
        try:
            return date.fromisoformat(reserved)
        except ValueError:
            return None

    def scoreboard(self) -> dict | None:
        try:
            raw = json.loads(self.scoreboard_path.read_text(encoding='utf-8-sig'),
                             parse_constant=_invalid_json_constant)
            if (not isinstance(raw, dict) or raw.get('schema_version') != 'swing-scoreboard-v1'
                    or raw.get('engine') != 'swing-replay-v1' or raw.get('deployment_gate') != G7_PENDING
                    or raw.get('execution_authority') != NO_AUTHORITY or raw.get('final_consumed') is not False):
                return None
            if not _valid_periods(raw['benchmarks']['spy_buy_and_hold']):
                return None
            strategies, gates = raw['strategies'], raw['g7']
            if not isinstance(strategies, dict) or not strategies or not isinstance(gates, dict):
                return None
            for strategy_id, periods in strategies.items():
                gate = gates.get(strategy_id)
                if (not _valid_periods(periods) or not isinstance(gate, dict)
                        or gate.get('status') not in (G7_PENDING, G7_REJECTED)):
                    return None
        except (OSError, ValueError, InvalidOperation, KeyError, TypeError):
            return None
        return raw

    def bars(self, symbol: str, cutoff: datetime) -> _DailyTape:
        directory = self.tape_root / 'equity' / symbol / '1day'
        try:
            manifest = read_manifest(directory / 'manifest.json')
        except FileNotFoundError:
            return _DailyTape()
        series = manifest.series
        if (not manifest.complete or not series.complete or series.asset_class != AssetClass.EQUITY
                or series.symbol != symbol
                or series.timeframe.unit != TimeUnit.TRADING_DAY or series.timeframe.count != 1
                or series.adjustment not in ('adjusted', 'raw', 'unadjusted')):
            raise ValueError('Invalid daily series')
        if series.coverage_start is None or series.coverage_start > cutoff:
            return _DailyTape()
        first = series.coverage_start.astimezone(NEW_YORK).date()
        last = cutoff.astimezone(NEW_YORK).date()
        snap = load_xnys_calendar_snapshot(self.event_calendar_root)
        if (snap is not None
                and snap.coverage_start <= datetime.combine(first, time.min, tzinfo=NEW_YORK)
                and snap.coverage_end >= datetime.combine(last + timedelta(days=1), time.min, tzinfo=NEW_YORK)):
            raw_wins = [
                w for w in snap.windows
                if w.session == 'regular' and first <= w.start.astimezone(NEW_YORK).date() <= last
            ]
            if raw_wins and raw_wins[-1].end > cutoff:
                raw_wins = raw_wins[:-1]
            sessions = tuple(w.start.astimezone(NEW_YORK).date() for w in raw_wins)
        else:
            calendar = _calendar(first.year, last.year)
            labels = calendar.sessions_in_range(first.isoformat(), last.isoformat())
            sessions = tuple(label.date() for label in labels)
            if len(labels) and calendar.session_close(labels[-1]) > cutoff:
                sessions = sessions[:-1]
        if not sessions:
            return _DailyTape()
        last_day_end = datetime.combine(sessions[-1] + timedelta(days=1), time.min, tzinfo=NEW_YORK)
        effective_end = min(cutoff, last_day_end - timedelta(microseconds=1))
        allowed = set(sessions)
        partitions = [part for part in manifest.partitions
                      if part.min_event_at is not None and part.min_event_at <= effective_end]
        # A manifest is local metadata; it must only name shards in this series.
        series_root = directory.resolve()
        if (not series_root.is_relative_to(self.tape_root.resolve())
                or any((self.tape_root / part.path).resolve().parent != series_root
                       for part in partitions)):
            raise ValueError('Invalid daily partition')
        from gabfin.storage.tape import read_rows

        scale = 'split_adjusted' if series.adjustment == 'adjusted' else 'raw'
        bars = []
        prefix = manifest.model_copy(update={'partitions': partitions})
        for row in read_rows(self.tape_root, series, end=effective_end, manifest=prefix):
            day = row['event_at'].astimezone(NEW_YORK).date()
            if day in allowed:
                bars.append(SwingBar(day, row['open'], row['high'], row['low'], row['close'], row['volume'], scale))
        return _DailyTape(tuple(bars), sessions)

    def chart_daily_bars(self, symbol: str, cutoff: datetime) -> _DailyTape:
        if self.market_data is not None:
            bars, sessions = self.market_data.daily_bars(symbol, cutoff)
            if bars:
                return _DailyTape(tuple(bars), tuple(sessions))
        return self.bars(symbol, cutoff)

    def symbols(self) -> list[str]:
        directory = self.tape_root / 'equity'
        if not directory.is_dir():
            return []
        available = {item.name for item in directory.iterdir() if SYMBOL.fullmatch(item.name)
                     and (item / '1day/manifest.json').is_file()}
        return list(DATASET_SYMBOLS) if available.issuperset(DATASET_SYMBOLS) else sorted(available)


def _spy_bars(stock: _DailyTape, spy: _DailyTape) -> tuple[SwingBar, ...]:
    return spy.bars if spy.bars and stock.bars[-1].price_scale == spy.bars[-1].price_scale else ()


def _scan_card(symbol: str, stock: _DailyTape, spy: _DailyTape, enabled: list[str], equity: Decimal) -> dict:
    checklist = evaluate_swing_checklist(symbol, stock.bars, _spy_bars(stock, spy), sessions=stock.sessions)
    close = stock.bars[-1].close
    stage2, vcp = checklist['stage2'], checklist['vcp']
    matches = [key for key in enabled if checklist['setups'].get(key, {}).get('qualifies')]
    stop = next((checklist['setups'][key]['suggested_stop'] for key in matches
                 if checklist['setups'][key]['suggested_stop'] is not None), None)
    shares = None
    red_flags = []
    with localcontext(SWING_CONTEXT):
        if stop is not None:
            config = ReplayConfig(capital=equity)
            shares = size_shares(equity, equity, config.fill_price(close, buy=True), config, stop=Decimal(stop))
        pivot = checklist['donchian_upper_20']
        if pivot is not None and close > Decimal(pivot) * Decimal('1.03'):
            red_flags.append('extended_from_pivot')
        sma200 = checklist['sma_200']
        if sma200 is not None and close < Decimal(sma200):
            red_flags.append('below_sma200')
    return {'symbol': symbol, 'as_of': checklist['as_of'], 'close': str(close), 'price_scale': checklist['price_scale'],
            'stage2_score': f"{stage2['points']}/{len(stage2['checks'])}", 'stage2_passed': stage2['pass'],
            'vcp_tight': vcp['prior_confirmed_legs_pass'] or vcp['prior_tight_dry_pass'], 'vcp_legs': vcp['legs'],
            'volume_ratio_50': checklist['volume_ratio_50'], 'rs_vs_spy': checklist['relative_strength_spy'],
            'matched_strategies': matches, 'suggested_stop': stop, 'suggested_shares_1pct': shares,
            'red_flags': red_flags}


def _indicator_series(stock: _DailyTape, spy_bars: tuple[SwingBar, ...], limit: int) -> dict:
    points = SwingIndicatorEngine(sessions=stock.sessions).seed(stock.bars, spy_bars)[-limit:]
    series = {name: [] for name in (*SERIES_FIELDS, 'vcp_tightness')}
    for point in points:
        day = point.day.isoformat()
        for name, attribute in SERIES_FIELDS.items():
            series[name].append({'time': day, 'value': _display_number(getattr(point, attribute))})
        series['vcp_tightness'].append({'time': day, 'value': _display_number(point.vcp_tightness.range_ratio)})
    return series


def _normalized_symbol(text: str) -> str:
    normalized = text.strip().upper()
    if not text.isascii() or not SYMBOL.fullmatch(normalized):
        raise ValueError('Invalid symbol')
    return normalized


def _symbol(text: str) -> str:
    try:
        return _normalized_symbol(text)
    except ValueError:
        raise HTTPException(400, 'Invalid symbol') from None


def _chart_lens(lens: str) -> str:
    if lens not in LENS_STRATEGIES:
        raise HTTPException(400, 'Invalid chart lens')
    return lens


def _chart_cutoff(text: str | None, now: datetime) -> tuple[date | None, datetime]:
    if text is None:
        return None, now
    try:
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', text):
            raise ValueError
        day = date.fromisoformat(text)
        if day > now.astimezone(NEW_YORK).date():
            raise ValueError
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=NEW_YORK)
    except (ValueError, OverflowError):
        raise HTTPException(400, 'Invalid chart cutoff') from None
    return day, min(now, end - timedelta(microseconds=1))


def _limit(text: str, *, ceiling: int, floor: int = 1) -> int:
    if not re.fullmatch(r'[0-9]{1,4}', text) or not floor <= int(text) <= ceiling:
        raise HTTPException(400, 'Invalid limit')
    return int(text)


def _account_equity(text: str) -> Decimal:
    if len(text) <= 32 and re.fullmatch(r'[0-9]+(?:\.[0-9]{1,2})?', text):
        equity = Decimal(text)
        if equity > 0:
            return equity
    raise HTTPException(400, 'Invalid account equity')


def strategies_router(store, *, allowed_origin: str, strategies: StrategyLab) -> APIRouter:
    def guard(request: Request, *, write: bool = False):
        origin = request.headers.get('origin')
        token = request.cookies.get('gabfin_session')
        try:
            principal = validate_request(store, token, origin=origin if write else read_origin(origin, allowed_origin),
                                         allowed_origin=allowed_origin, write=False,
                                         query=_guarded_query(request.query_params), csrf=None)
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        try:
            require_scope(principal, Capability.READ_MARKET)
            if principal.role is not Role.OWNER or principal.actor_id != store.owner_id:
                raise PermissionError
            if write:
                store.check_csrf(token, request.headers.get('x-csrf-token'))
        except PermissionError:
            raise HTTPException(403, 'Forbidden') from None

    def read_guard(request: Request):
        guard(request)

    def write_guard(request: Request):
        guard(request, write=True)

    router = APIRouter(prefix=PREFIX)

    def preferences():
        try:
            return strategies.preferences()
        except (OSError, ValueError):
            raise HTTPException(503, 'Strategy preferences unavailable') from None

    def daily(symbol: str, cutoff: datetime):
        try:
            return strategies.bars(symbol, cutoff)
        except (OSError, ValueError, ImportError):
            raise HTTPException(503, 'Local daily tape unavailable') from None

    @router.get('/catalog', dependencies=[Depends(read_guard)])
    def catalog():
        scoreboard, current = strategies.scoreboard(), preferences()
        benchmark = _summary(scoreboard['benchmarks']['spy_buy_and_hold']) if scoreboard else None
        rows = [_strategy_row(key, current, scoreboard) | {'benchmark': benchmark,
                'metrics': _summary(scoreboard['strategies'].get(key)) if scoreboard else None}
                for key in SWING_STRATEGY_CATALOG]
        return {'strategies': rows, 'scoreboard_available': scoreboard is not None,
                'preferences': current.view(), 'execution_authority': NO_AUTHORITY}

    @router.get('/{strategy_id}/report', dependencies=[Depends(read_guard)])
    def report(strategy_id: str):
        if strategy_id not in SWING_STRATEGY_CATALOG:
            raise HTTPException(404, 'Unknown strategy')
        scoreboard = strategies.scoreboard()
        metrics = scoreboard['strategies'].get(strategy_id) if scoreboard else None
        return _strategy_row(strategy_id, preferences(), scoreboard) | {
            'scoreboard_available': scoreboard is not None, 'metrics': metrics,
            'benchmark': scoreboard['benchmarks']['spy_buy_and_hold'] if metrics else None,
            'geometry': scoreboard.get('geometry') if metrics else None,
            'dataset': scoreboard.get('dataset') if metrics else None,
            'metric_conventions': scoreboard.get('metric_conventions') if metrics else None,
            'execution_config': scoreboard.get('execution_config') if metrics else None,
            'g7_checks': scoreboard['g7'][strategy_id].get('checks') if metrics else None,
            'limitations': LIMITATIONS,
        }

    @router.get('/preferences', dependencies=[Depends(read_guard)])
    def get_preferences():
        return preferences().view()

    @router.post('/preferences', dependencies=[Depends(write_guard)])
    async def set_preferences(request: Request):
        try:
            current = StrategyPreferences.model_validate(await request.json())
        except ValueError:
            raise HTTPException(422, 'Invalid strategy preferences') from None
        try:
            await run_in_threadpool(strategies.save, current)
        except OSError:
            raise HTTPException(503, 'Strategy preferences unavailable') from None
        return current.view()

    @router.get('/scan', dependencies=[Depends(read_guard)])
    def scan(symbols: str | None = None, account_equity: str = '100000'):
        equity = _account_equity(account_equity)
        if symbols is None:
            requested = strategies.symbols()
        else:
            tokens = symbols.split(',')
            if len(tokens) > 50:
                raise HTTPException(400, 'Too many symbols')
            requested = list(dict.fromkeys(_symbol(token) for token in tokens))
        now, current = strategies.clock(), preferences()
        spy = daily('SPY', now) if requested else _DailyTape()
        cards, missing = [], []
        for symbol in requested:
            stock = spy if symbol == 'SPY' else daily(symbol, now)
            if not stock.bars:
                missing.append(symbol)
                continue
            cards.append(_scan_card(symbol, stock, spy, current.enabled_strategy_ids, equity))
        cards.sort(key=lambda card: (-len(card['matched_strategies']), -int(card['stage2_score'].split('/')[0]),
                                     not card['vcp_tight'], card['symbol']))
        return {'as_of': max((card['as_of'] for card in cards), default=None), 'cards': cards,
                'missing_symbols': missing, 'account_equity': str(equity), 'risk_per_trade_pct': '1.0',
                'mode': MODE, 'execution_authority': NO_AUTHORITY}

    @router.get('/swing-indicators', dependencies=[Depends(read_guard)])
    def swing_indicators(symbol: str = '', limit: str = '260'):
        key, count, now = _symbol(symbol), _limit(limit, ceiling=1000), strategies.clock()
        stock = daily(key, now)
        if not stock.bars:
            raise HTTPException(404, 'No finalized daily bars')
        spy = stock if key == 'SPY' else daily('SPY', now)
        spy_bars = _spy_bars(stock, spy)
        checklist = evaluate_swing_checklist(key, stock.bars, spy_bars, sessions=stock.sessions)
        return {'symbol': key, 'as_of': checklist['as_of'], 'timeframe': '1day',
                'price_scale': checklist['price_scale'], 'series': _indicator_series(stock, spy_bars, count),
                'checklist': checklist, 'execution_authority': NO_AUTHORITY}

    _annotations_lock = Lock()
    _annotations_cache: OrderedDict[tuple, tuple[datetime, dict]] = OrderedDict()

    @router.get('/chart-annotations', dependencies=[Depends(read_guard)])
    def chart_annotations(symbol: str = '', lens: str = 'jlaw_vcp', timeframe: str = '1day',
                          limit: str = '180', cutoff: str | None = None,
                          session_mode: str = '23h', vp_window: str = '60'):
        key, count = _symbol(symbol), _limit(limit, floor=60, ceiling=365)
        _chart_lens(lens)
        if timeframe not in TIMEFRAMES:
            raise HTTPException(400, 'Invalid chart timeframe')
        if session_mode not in ('23h', 'rth'):
            raise HTTPException(400, 'Invalid chart session')
        if vp_window not in ('60', '120'):
            raise HTTPException(400, 'Invalid volume profile window')
        day, end = _chart_cutoff(cutoff, strategies.clock())
        ann_key = (key, lens, timeframe, count, session_mode, vp_window)
        if day is None:
            with _annotations_lock:
                hit = _annotations_cache.get(ann_key)
                if hit is not None and timedelta(0) <= end - hit[0] < timedelta(seconds=30):
                    _annotations_cache.move_to_end(ann_key)
                    return hit[1]

        def chart_earnings(ticker: str) -> tuple[str | None, dict | None]:
            if strategies.news_service is None:
                return None, None
            try:
                info = strategies.news_service.earnings(ticker)
            except Exception:
                return None, None
            if not isinstance(info, dict) or not info.get('configured'):
                return None, None
            next_date = info.get('next_date')
            days = info.get('days_to_earnings')
            if isinstance(info.get('notice'), str) and info['notice']:
                notice = info['notice']
            elif isinstance(next_date, str) and next_date:
                notice = (
                    f'{ticker} 下次財報日 {next_date}（距今 {days} 交易日）'
                    if days is not None else f'{ticker} 下次財報日 {next_date}'
                )
            else:
                notice = f'{ticker} 未來 90 日無已公布財報日（Finnhub）'
            return notice, info

        if timeframe not in SWING_TIMEFRAMES:
            if day is not None:
                stock = daily(key, end)
                if not stock.bars or stock.bars[-1].day != day:
                    raise HTTPException(400, 'Cutoff must name a local finalized session')
                return build_chart_annotations(key, (), lens=lens, timeframe=timeframe, limit=count, cutoff_day=day)
            _, earnings_event = chart_earnings(key)
            if strategies.market_data is not None:
                try:
                    intraday = strategies.market_data.intraday_bars(
                        key, timeframe, session=session_mode, limit=count, now=strategies.clock())
                except (OSError, ValueError):
                    raise HTTPException(503, 'Chart intraday data unavailable') from None
                return build_chart_annotations(
                    key, (), lens=lens, timeframe=timeframe, limit=count,
                    intraday_candles=intraday.get('candles', []), session_mode=session_mode,
                    earnings_event=earnings_event)
            return build_chart_annotations(key, (), lens=lens, timeframe=timeframe, limit=count,
                                           earnings_event=earnings_event)

        def chart_daily(ticker: str, until: datetime) -> _DailyTape:
            try:
                return strategies.chart_daily_bars(ticker, until)
            except (OSError, ValueError, ImportError):
                raise HTTPException(503, 'Local daily tape unavailable') from None

        stock = chart_daily(key, end) if day is None else daily(key, end)
        if day is not None and (not stock.bars or stock.bars[-1].day != day):
            raise HTTPException(400, 'Cutoff must name a local finalized session')
        if not stock.bars:
            raise HTTPException(404, 'No finalized daily bars')
        benchmark = ()
        if lens != 'none':
            spy = stock if key == 'SPY' else (chart_daily('SPY', end) if day is None else daily('SPY', end))
            benchmark = _spy_bars(stock, spy)
        # Finnhub does not serve point-in-time historical earnings; suppress live earnings when cutoff is pinned.
        earnings_notice, earnings_event = (None, None) if day is not None else chart_earnings(key)
        try:
            calendar = _calendar(stock.bars[0].day.year, stock.bars[-1].day.year)
            built = build_chart_annotations(key, stock.bars, benchmark, lens=lens, timeframe=timeframe,
                                            limit=count, cutoff_day=day,
                                            replay_end_before=strategies.holdout_reserved_from(),
                                            calendar=calendar, vp_window=int(vp_window),
                                            earnings_notice=earnings_notice, earnings_event=earnings_event)
            if day is None:
                with _annotations_lock:
                    _annotations_cache[ann_key] = (end, built)
                    _annotations_cache.move_to_end(ann_key)
                    while len(_annotations_cache) > 64:
                        _annotations_cache.popitem(last=False)
            return built
        except (ImportError, ValueError):
            raise HTTPException(503, 'Local chart annotations unavailable') from None

    from concurrent.futures import ThreadPoolExecutor as _Pool
    import threading as _threading
    _universe_lock = _threading.Lock()
    _universe_cache: dict[tuple, tuple[datetime, dict]] = {}
    _breadth_lock = _threading.Lock()
    _breadth_cache: dict[tuple, tuple[datetime, dict]] = {}
    _radar_lock = _threading.Lock()
    _radar_cache: dict[tuple, tuple[datetime, dict]] = {}

    def _load_universe_bars(universe: tuple[str, ...], end: datetime, *, live: bool) -> dict:
        if live:
            with _universe_lock:
                cached = _universe_cache.get(universe)
                if cached is not None and timedelta(0) <= end - cached[0] < timedelta(seconds=300):
                    return dict(cached[1])
                def _one(sym: str):
                    try:
                        tape = strategies.chart_daily_bars(sym, end)
                        return sym, (tape.bars if tape.bars else None)
                    except (OSError, ValueError, ImportError):
                        return sym, None
                with _Pool(max_workers=6) as pool:
                    pairs = list(pool.map(_one, universe))
                loaded = {sym: bars for sym, bars in pairs if bars}
                _universe_cache.clear()
                _universe_cache[universe] = (end, loaded)
                return dict(loaded)
        def _hist_one(sym: str):
            try:
                tape = strategies.chart_daily_bars(sym, end)
                return sym, (tape.bars if tape.bars else None)
            except (OSError, ValueError, ImportError):
                return sym, None
        with _Pool(max_workers=6) as pool:
            pairs = list(pool.map(_hist_one, universe))
        return {sym: bars for sym, bars in pairs if bars}

    @router.get('/breadth', dependencies=[Depends(read_guard)])
    def breadth(cutoff: str | None = None):
        day, end = _chart_cutoff(cutoff, strategies.clock())
        universe = tuple(dict.fromkeys(
            (*BROAD_INDEX_SYMBOLS, *SECTOR_ETF_SYMBOLS, *(strategies.symbols() or DATASET_SYMBOLS))
        ))
        if day is None:
            cache_key = universe
            with _breadth_lock:
                cached = _breadth_cache.get(cache_key)
                if cached is not None and timedelta(0) <= end - cached[0] < timedelta(seconds=300):
                    return cached[1]
            loaded = _load_universe_bars(universe, end, live=True)
            with _breadth_lock:
                cached = _breadth_cache.get(cache_key)
                if cached is not None and timedelta(0) <= end - cached[0] < timedelta(seconds=300):
                    return cached[1]
                cutoff_day = max(
                    (bars[-1].day for bars in loaded.values()), default=end.astimezone(NEW_YORK).date()
                )
                result = compute_market_breadth(loaded, cutoff_day=cutoff_day)
                _breadth_cache.clear()
                _breadth_cache[cache_key] = (end, result)
                return result
        loaded = _load_universe_bars(universe, end, live=False)
        return compute_market_breadth(loaded, cutoff_day=day)

    @router.get('/radar', dependencies=[Depends(read_guard)])
    def radar(account_equity: str = '100000', cutoff: str | None = None):
        from starlette.responses import JSONResponse
        equity = _account_equity(account_equity)
        day, end = _chart_cutoff(cutoff, strategies.clock())
        current = preferences()
        universe = tuple(dict.fromkeys(
            (*BROAD_INDEX_SYMBOLS, *SECTOR_ETF_SYMBOLS, *(strategies.symbols() or DATASET_SYMBOLS))
        ))
        if day is None:
            radar_key = (
                str(equity),
                tuple(current.enabled_strategy_ids),
                str(current.risk_per_trade_pct),
                universe,
            )
            with _radar_lock:
                cached = _radar_cache.get(radar_key)
                if cached is not None and timedelta(0) <= end - cached[0] < timedelta(seconds=300):
                    return JSONResponse(cached[1], headers={'cache-control': 'no-store'})
            loaded = _load_universe_bars(universe, end, live=True)
            with _radar_lock:
                cached = _radar_cache.get(radar_key)
                if cached is not None and timedelta(0) <= end - cached[0] < timedelta(seconds=300):
                    return JSONResponse(cached[1], headers={'cache-control': 'no-store'})
                cutoff_day = max(
                    (bars[-1].day for bars in loaded.values()), default=end.astimezone(NEW_YORK).date()
                )
                cal_snap = load_xnys_calendar_snapshot(strategies.event_calendar_root)
                earnings_map: dict[str, dict] = {}
                if strategies.news_service is not None:
                    earn_syms = [
                        sym for sym in loaded
                        if sym not in BROAD_INDEX_SYMBOLS and sym not in SECTOR_ETF_SYMBOLS
                    ]
                    if earn_syms:
                        def _earn_one(sym: str):
                            try:
                                info = strategies.news_service.earnings(sym)
                                return sym, (info if isinstance(info, dict) else None)
                            except Exception:
                                return sym, None
                        with _Pool(max_workers=6) as pool:
                            for sym, info in pool.map(_earn_one, earn_syms):
                                if info is not None:
                                    earnings_map[sym] = info
                event_feed = load_verified_event_calendar(strategies.event_calendar_root)
                event_day = end.astimezone(NEW_YORK).date()
                payload = build_premarket_radar(
                    cutoff_day=cutoff_day,
                    series_by_symbol=loaded,
                    calendar=cal_snap,
                    event_feed=event_feed,
                    account_equity=equity,
                    risk_per_trade_pct=current.risk_per_trade_pct,
                    playbooks=strategies.playbooks.index if strategies.playbooks else None,
                    earnings_by_symbol=earnings_map,
                    enabled_strategy_ids=current.enabled_strategy_ids,
                    event_day=event_day,
                )
                _radar_cache.clear()
                _radar_cache[radar_key] = (end, payload)
                return JSONResponse(payload, headers={'cache-control': 'no-store'})
        loaded = _load_universe_bars(universe, end, live=False)
        cal_snap = load_xnys_calendar_snapshot(strategies.event_calendar_root)
        event_feed = load_verified_event_calendar(strategies.event_calendar_root)
        payload = build_premarket_radar(
            cutoff_day=day,
            series_by_symbol=loaded,
            calendar=cal_snap,
            event_feed=event_feed,
            account_equity=equity,
            risk_per_trade_pct=current.risk_per_trade_pct,
            playbooks=strategies.playbooks.index if strategies.playbooks else None,
            earnings_by_symbol={},
            enabled_strategy_ids=current.enabled_strategy_ids,
            event_day=day,
        )
        return JSONResponse(payload, headers={'cache-control': 'no-store'})

    @router.get('/triage', dependencies=[Depends(read_guard)])
    def get_triage():
        try:
            return {'items': strategies.triage(), 'execution_authority': NO_AUTHORITY}
        except (OSError, ValueError):
            raise HTTPException(503, 'Strategy triage unavailable') from None

    @router.post('/triage', dependencies=[Depends(write_guard)])
    async def set_triage(request: Request):
        try:
            item = StrategyTriage.model_validate(await request.json())
        except ValueError:
            raise HTTPException(422, 'Invalid strategy triage') from None
        try:
            written = await run_in_threadpool(strategies.save_triage, item)
        except TriageLimitError:
            raise HTTPException(400, 'Strategy triage limit reached') from None
        except (OSError, ValueError):
            raise HTTPException(503, 'Strategy triage unavailable') from None
        return {'item': written, 'execution_authority': NO_AUTHORITY}

    @router.get('/pinescript', dependencies=[Depends(read_guard)])
    def pinescript(lens: str = 'jlaw_vcp'):
        return {'lens': _chart_lens(lens), 'version': 5, 'script': export_pinescript(lens),
                'caveat': PINE_CAVEAT, 'execution_authority': NO_AUTHORITY}

    @router.get('/playbooks', dependencies=[Depends(read_guard)])
    def playbooks(query: str = '', youtuber: str | None = None, category: str | None = None, limit: str = '20'):
        if len(query) > 256 or any(len(text or '') > 100 for text in (youtuber, category)):
            raise HTTPException(400, 'Invalid playbook filters')
        count = _limit(limit, ceiling=50)
        index = strategies.playbooks
        results = index.browse(query.strip(), youtuber=youtuber.casefold() if youtuber else None,
                               category=category.casefold() if category else None, limit=count) if index else []
        return {'playbooks_available': index is not None, 'results': results, 'execution_authority': NO_AUTHORITY}

    return router

"""Interactive Telegram Bot + Sentinel worker for GabFin (zero broker credentials).

Runs as an isolated process via `bootstrap.py` (`spawn_service('telegram', ...)`), using
Outbound Long Polling (no public webhook or open port required). Strictly scoped to the
single configured personal `TELEGRAM_CHAT_ID`.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import time
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx

from gabfin.ops.health import doctor
from gabfin.ops.notifications import Alert, Notifier
from gabfin.ops.sentinel import enqueue_alerts, evaluate_operational_alerts
from gabfin.ops.swing_config import (
    AI_PROFILE_PRESETS,
    KNOWN_SWING_STRATEGIES,
    STRATEGY_LABELS_ZH,
    SwingConfigStore,
    SwingRuntimeConfig,
)
from gabfin.ops.telegram_ui import (
    BOT_COMMANDS,
    BTN_ACCOUNT,
    BTN_AI_CONTROL,
    BTN_JOURNAL,
    BTN_PAUSE_RESUME,
    BTN_RADAR,
    BTN_STOCK,
    account_card_keyboard,
    ai_control_keyboard,
    chunk_message,
    confirm_keyboard,
    format_account_card,
    format_ai_control_card,
    format_budget_card,
    format_health_card,
    format_journal_card,
    format_radar_card,
    format_research_brief,
    format_stock_card,
    format_welcome,
    format_why_card,
    journal_keyboard,
    main_menu_keyboard,
    pause_resume_keyboard,
    radar_keyboard,
    stock_card_keyboard,
    stock_picker_keyboard,
    strategy_toggle_keyboard,
)
from gabfin.ops.trade_journal import read_journal_summary

NY = ZoneInfo('America/New_York')
_TICKER_RE = re.compile(r'^[A-Z]{1,5}(?:\.[A-Z])?$')
_TOKEN_RE = re.compile(r'^[0-9]+:[A-Za-z0-9_-]+$')
_CHAT_ID_RE = re.compile(r'^-?[0-9]+$')


class TelegramApiError(RuntimeError):
    """Sanitized Telegram transport error; never contains bot tokens."""


class TelegramApiClient:
    """Async Telegram Bot API client over HTTPS Long Polling (trust_env=False)."""

    def __init__(self, *, token: str, chat_id: str, client: httpx.AsyncClient | None = None):
        if not _TOKEN_RE.fullmatch(token or '') or not _CHAT_ID_RE.fullmatch(str(chat_id or '')):
            raise ValueError('invalid_telegram_credentials')
        self._token = token
        self.chat_id = str(chat_id)
        self._base = f'https://api.telegram.org/bot{token}'
        self._external_client = client
        self._client: httpx.AsyncClient | None = client

    async def __aenter__(self) -> 'TelegramApiClient':
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=35.0, follow_redirects=False, trust_env=False)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None and self._external_client is None:
            await self._client.aclose()
            self._client = None

    async def _call(self, method: str, payload: Mapping[str, Any] | None = None, *, timeout: float = 15.0) -> Any:
        if self._client is None:
            raise TelegramApiError('telegram_client_closed')
        try:
            resp = await self._client.post(f'{self._base}/{method}', json=dict(payload or {}), timeout=timeout)
            data = resp.json()
            if resp.status_code != 200 or data.get('ok') is not True:
                raise TelegramApiError(f'telegram_api_error:{method}:{resp.status_code}')
            return data.get('result')
        except TelegramApiError:
            raise
        except Exception:
            raise TelegramApiError(f'telegram_transport_error:{method}') from None

    async def get_me(self) -> dict[str, Any]:
        res = await self._call('getMe', timeout=10.0)
        return dict(res) if isinstance(res, Mapping) else {}

    async def set_my_commands(self, commands: Sequence[Mapping[str, str]]) -> bool:
        return bool(await self._call('setMyCommands', {'commands': list(commands)}, timeout=10.0))

    async def get_updates(self, *, offset: int | None = None, timeout: int = 25) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            'timeout': max(0, min(timeout, 30)),
            'allowed_updates': ['message', 'callback_query'],
        }
        if offset is not None:
            payload['offset'] = int(offset)
        res = await self._call('getUpdates', payload, timeout=float(timeout) + 10.0)
        return list(res) if isinstance(res, list) else []

    async def send_message(
        self,
        text: str,
        *,
        chat_id: str | None = None,
        reply_markup: Mapping[str, Any] | None = None,
        disable_notification: bool = False,
    ) -> dict[str, Any]:
        target = str(chat_id or self.chat_id)
        chunks = chunk_message(text)
        last: dict[str, Any] = {}
        for idx, part in enumerate(chunks):
            payload: dict[str, Any] = {
                'chat_id': target,
                'text': part,
                'disable_notification': bool(disable_notification),
            }
            if reply_markup is not None and idx == len(chunks) - 1:
                payload['reply_markup'] = dict(reply_markup)
            res = await self._call('sendMessage', payload, timeout=15.0)
            if isinstance(res, Mapping):
                last = dict(res)
        return last

    async def edit_message_text(
        self,
        *,
        chat_id: str,
        message_id: int,
        text: str,
        reply_markup: Mapping[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            'chat_id': str(chat_id),
            'message_id': int(message_id),
            'text': text[:4000],
        }
        if reply_markup is not None:
            payload['reply_markup'] = dict(reply_markup)
        try:
            await self._call('editMessageText', payload, timeout=10.0)
        except TelegramApiError:
            # Message unchanged or too old; safe to ignore on UI refresh
            pass

    async def answer_callback(self, callback_id: str, text: str = '') -> None:
        payload: dict[str, Any] = {'callback_query_id': str(callback_id)}
        if text:
            payload['text'] = text[:180]
        try:
            await self._call('answerCallbackQuery', payload, timeout=8.0)
        except TelegramApiError:
            pass


class TelegramDeskAdapter:
    """Adapter bridging TelegramBotService to local GabFin read-only stores & controls.

    Never imports broker credentials or submits orders directly.
    """

    def __init__(
        self,
        *,
        runtime_dir: Path,
        owner_id: UUID,
        config_store: SwingConfigStore,
        desk_bridge: Any = None,
        stock_reader: Callable[..., dict[str, Any]] | None = None,
        radar_reader: Callable[[], dict[str, Any]] | None = None,
        chat_service: Any = None,
        research_jobs: Any = None,
        directory: Any = None,
        candidate_store: Any = None,
        budget: Any = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.runtime_dir = Path(runtime_dir)
        self.owner_id = owner_id
        self.config_store = config_store
        self.desk_bridge = desk_bridge
        self.stock_reader = stock_reader
        self.radar_reader = radar_reader
        self.chat_service = chat_service
        self.research_jobs = research_jobs
        self.directory = directory
        self.candidate_store = candidate_store
        self.budget = budget
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def load_config(self) -> SwingRuntimeConfig:
        return self.config_store.load()

    def update_config(self, **kwargs) -> SwingRuntimeConfig:
        return self.config_store.update(updated_by='telegram', **kwargs)

    def account_snapshot(self) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if self.desk_bridge is None:
            view = {
                'mode': 'paper', 'quality': 'unavailable', 'controls_connected': False,
                'paused': True, 'positions': [], 'orders': [], 'lots': [],
                'broker_observation': {'quality': 'unavailable', 'observation': None},
            }
        else:
            try:
                view = self.desk_bridge.snapshot(self.owner_id)
            except Exception:
                view = {
                    'mode': 'paper', 'quality': 'unavailable', 'controls_connected': False,
                    'paused': True, 'positions': [], 'orders': [], 'lots': [],
                    'broker_observation': {'quality': 'unavailable', 'observation': None},
                }
        risk_basis = None
        try:
            from gabfin.api.desk import _read_risk_basis_readonly, _resolve_expected_basis_account
            now_day = self.clock().astimezone(NY).date()
            acct_id, _ = _resolve_expected_basis_account(self.runtime_dir, str(self.owner_id), view)
            risk_basis = _read_risk_basis_readonly(
                self.runtime_dir, str(self.owner_id), expected_day=now_day, account_id=acct_id,
            )
        except Exception:
            risk_basis = None
        return view, risk_basis

    def send_control(self, action: str, *, order_id: str | None = None) -> dict[str, Any]:
        if self.desk_bridge is None:
            return {'status': 'rejected', 'reason': 'executor_not_connected'}
        try:
            req_id = uuid4()
            receipt = self.desk_bridge.command(
                action, req_id, self.owner_id,
                order_id=UUID(order_id) if order_id else None,
            )
            return dict(receipt)
        except Exception as exc:
            return {'status': 'rejected', 'reason': str(exc) or 'control_rejected'}

    def quick_symbols(self) -> list[str]:
        seen: list[str] = []
        view, _ = self.account_snapshot()
        obs = (view.get('broker_observation') or {}).get('observation') or {}
        for pos in (view.get('positions') or obs.get('positions') or []):
            sym = str(pos.get('symbol') or '').upper()
            if sym and _TICKER_RE.fullmatch(sym) and sym not in seen:
                seen.append(sym)
        if self.directory is not None:
            try:
                for inst_id in self.directory.instrument_ids[:12]:
                    row = self.directory.by_id(inst_id)
                    sym = str(row.get('symbol') or '').upper()
                    if sym and sym not in seen:
                        seen.append(sym)
            except Exception:
                pass
        for fallback in ('NVDA', 'AAPL', 'MSFT', 'TSLA', 'SPY', 'MU'):
            if len(seen) >= 9:
                break
            if fallback not in seen:
                seen.append(fallback)
        return seen[:9]

    def read_stock(self, symbol: str, *, lens: str = 'jlaw_vcp') -> dict[str, Any]:
        if self.stock_reader is None:
            return {'symbol': symbol.upper(), 'lens': lens, 'missing_sources': ['stock_reader_unavailable']}
        return self.stock_reader(symbol=symbol.upper(), lens=lens)

    def read_radar(self, *, force_refresh: bool = False) -> dict[str, Any] | None:
        if self.radar_reader is None:
            return None
        try:
            return self.radar_reader(force_refresh=force_refresh)
        except TypeError:
            return self.radar_reader()

    def draft_position_plan(self, symbol: str) -> str:
        snap = self.read_stock(symbol)
        cfg = self.load_config()
        view, _ = self.account_snapshot()
        obs = (view.get('broker_observation') or {}).get('observation') or {}
        acct = view.get('account') or obs.get('account') or {}
        raw_eq = acct.get('equity')
        if isinstance(raw_eq, Mapping):
            raw_eq = raw_eq.get('amount')
        equity = Decimal(str(raw_eq)) if raw_eq is not None else Decimal('100000')
        quote = snap.get('quote') or {}
        ps = snap.get('price_summary') or {}
        latest_bar = ps.get('latest_bar') or {}
        raw_px = quote.get('last') or quote.get('ask') or latest_bar.get('close')
        if raw_px is None:
            return f'【倉位試算：{symbol.upper()}】\n無法取得最新價格，暫無法試算。'
        price = Decimal(str(raw_px))
        ind = ((snap.get('chart_analysis') or {}).get('latest_indicators') or {})
        raw_atr = ind.get('atr_14') or ind.get('atr14')
        stop_dist = (Decimal(str(raw_atr)) * Decimal('2')) if raw_atr else (price * Decimal('0.05'))
        stop_dist = max(price * Decimal('0.01'), min(price * Decimal('0.08'), stop_dist))
        stop_px = (price - stop_dist).quantize(Decimal('0.01'))
        target_2r = (price + stop_dist * Decimal('2')).quantize(Decimal('0.01'))
        risk_usd = (equity * cfg.preset.per_trade_risk).quantize(Decimal('0.01'))
        max_pos_usd = (equity * cfg.preset.max_single_position).quantize(Decimal('0.01'))
        shares_by_risk = int(risk_usd // stop_dist) if stop_dist > 0 else 0
        shares_by_cap = int(max_pos_usd // price) if price > 0 else 0
        shares = max(0, min(shares_by_risk, shares_by_cap))
        notional = (Decimal(shares) * price).quantize(Decimal('0.01'))
        pct_eq = ((notional / equity) * Decimal('100')).quantize(Decimal('0.1')) if equity > 0 else Decimal('0')
        return (
            f'【唯讀倉位試算：{symbol.upper()}】\n'
            f'AI 風格：{cfg.preset.label_zh}（單筆風險 {cfg.preset.per_trade_risk * 100:.2f}% / 單股上限 {cfg.preset.max_single_position * 100:.0f}%）\n'
            f'參考價：${price:.2f} | 估算停損：${stop_px:.2f}（1R = ${stop_dist:.2f}）\n'
            f'保本線（+1.5R）：${(price + stop_dist * Decimal("1.5")):.2f} | 移動停利啟動（+2R）：${target_2r:.2f}\n'
            f'建議整股：{shares} 股 | 預估倉位：${notional:,.2f}（佔權益 {pct_eq}%）\n'
            f'計劃最大停損額：${(Decimal(shares) * stop_dist):,.2f}（預算上限 ${risk_usd:,.2f}）\n'
            '註：本草稿為唯讀試算，不具自動下單權限。'
        )

    def add_watch(self, symbol: str) -> str:
        sym = symbol.strip().upper()
        if not _TICKER_RE.fullmatch(sym):
            return f'無效的美股代號：{sym}'
        if self.directory is None:
            return f'目錄服務未連線，無法驗證 {sym}。'
        resolved = self.directory.resolve(sym)
        if not resolved:
            return f'找不到有效美股標的：{sym}'
        if self.candidate_store is not None:
            try:
                from gabfin.contracts.research import CandidateObservation
                now = self.clock()
                obs = CandidateObservation(
                    schema_version='1.0',
                    observation_id=uuid4(),
                    instrument=UUID(str(resolved['instrument_id'])),
                    source='telegram_owner_watch',
                    reason=f'{sym} added via Telegram',
                    event_at=now,
                    received_at=now,
                    available_at=now,
                    expires_at=now + timedelta(days=30),
                )
                self.candidate_store.record(obs)
            except Exception:
                pass
        return f'已驗證並加入觀察清單：{sym}（{resolved.get("name") or sym}）'

    async def start_research(self, symbol: str) -> tuple[bool, str, str | None]:
        sym = symbol.strip().upper()
        if self.research_jobs is None or self.directory is None:
            return False, '研究佇列尚未配置，請檢查 LLM 與預算設定。', None
        resolved = await asyncio.to_thread(self.directory.resolve, sym)
        if not resolved:
            return False, f'無法解析美股代號：{sym}', None
        try:
            job_id = await asyncio.to_thread(
                self.research_jobs.create,
                owner=str(self.owner_id),
                instrument_id=UUID(str(resolved['instrument_id'])),
                language='zh-TW',
            )
            await self.research_jobs.start(job_id)
            return True, f'已排入 {sym} 4 角色深度 AI 研究（任務 {job_id[:8]}），完成後會自動推播簡報。', job_id
        except Exception as exc:
            return False, f'無法啟動 {sym} 研究：{exc}', None

    def get_research_job(self, job_id: str) -> dict[str, Any] | None:
        if self.research_jobs is None:
            return None
        try:
            return dict(self.research_jobs.get(job_id))
        except Exception:
            return None

    async def ask_chat(self, message: str) -> str:
        if self.chat_service is None or not getattr(self.chat_service, 'configured', False):
            return '唯讀 AI 助手目前未啟用模型或預算，請使用按鈕查詢即時資料。'
        from gabfin.research.chat import chat_principal
        res = await self.chat_service.respond(
            message[:1800],
            principal=chat_principal(self.owner_id),
            language='zh-TW',
        )
        ans = str(res.get('answer') or '').strip()
        if not ans:
            return f'AI 助手暫無回應（reason={res.get("reason") or "empty"}）'
        return ans

    def health_report(self) -> dict[str, Any]:
        return doctor(self.runtime_dir, now=self.clock())

    def latest_proposal_for_symbol(self, symbol: str) -> dict[str, Any] | None:
        from gabfin.swing.proposal_store import read_proposals_readonly
        sym = symbol.strip().upper()
        data = read_proposals_readonly(self.runtime_dir / 'swing-proposals.sqlite', limit=200)
        for prop in data.get('proposals') or ():
            if str(prop.get('symbol') or '').upper() == sym:
                return dict(prop)
        return None

    def portfolio_risk_for_view(self, view: Mapping[str, Any], cfg: SwingRuntimeConfig) -> dict[str, Any] | None:
        from gabfin.swing.portfolio_guard import OpenPositionRisk, compute_portfolio_risk_summary
        obs = (view.get('broker_observation') or {}).get('observation') or {}
        acct = view.get('account') or obs.get('account') or {}
        raw_eq = acct.get('equity')
        if isinstance(raw_eq, Mapping):
            raw_eq = raw_eq.get('amount')
        try:
            equity = Decimal(str(raw_eq)) if raw_eq is not None else Decimal('100000')
            if not equity.is_finite() or equity <= 0:
                equity = Decimal('100000')
        except Exception:
            equity = Decimal('100000')

        raw_pos = view.get('positions') if view.get('account') is not None else (obs.get('positions') or [])
        if not raw_pos:
            return None
        items: list[OpenPositionRisk] = []
        for pos in raw_pos:
            if not isinstance(pos, Mapping):
                continue
            sym = str(pos.get('symbol') or pos.get('instrument_id') or '').upper()
            if not sym:
                continue
            try:
                qty = Decimal(str(pos.get('quantity') or pos.get('qty') or '0'))
                mv = abs(Decimal(str(pos.get('market_value') or '0')))
                if qty == 0 and mv == 0:
                    continue
                px = (mv / abs(qty)) if qty != 0 else Decimal('1')
                stop_px = Decimal(str(pos.get('stop_price') or (px * Decimal('0.95'))))
            except Exception:
                continue
            meta: dict[str, Any] = {}
            if self.directory is not None:
                for mname in ('by_symbol', 'lookup'):
                    fn = getattr(self.directory, mname, None)
                    if callable(fn):
                        try:
                            res = fn(sym)
                            if isinstance(res, Mapping):
                                meta = dict(res)
                                break
                        except Exception:
                            pass
            items.append(
                OpenPositionRisk.from_lot(
                    symbol=sym,
                    strategy=str(pos.get('strategy') or 'swing'),
                    qty=qty,
                    entry_price=px,
                    current_price=px,
                    stop_price=stop_px,
                    sic_code=meta.get('sic_code'),
                    sic_description=meta.get('sic_description'),
                    sector=meta.get('sector'),
                )
            )
        if not items:
            return None
        return compute_portfolio_risk_summary(
            items,
            equity_usd=equity,
            max_positions=cfg.preset.max_positions,
            max_total_open_risk_ratio=cfg.preset.max_total_open_risk,
        ).to_dict()

    def budget_report(self) -> dict[str, Any]:
        if self.budget is None:
            return {'configured': False, 'reason': 'budget_not_configured'}
        try:
            rep = self.budget.report()
            return {
                'configured': True,
                'period': rep.get('period'),
                'currency': rep.get('currency'),
                'cap': rep.get('cap'),
                'settled': rep.get('spent'),
                'reserved': rep.get('reserved'),
                'remaining': rep.get('remaining'),
            }
        except Exception:
            return {'configured': False, 'reason': 'budget_unreadable'}

    def journal_summary(self, *, days: int = 7) -> dict[str, Any]:
        return read_journal_summary(self.runtime_dir / 'trade-journal.sqlite', days=days)

    @classmethod
    def from_runtime(cls, runtime_dir: Path, resources: AsyncExitStack) -> 'TelegramDeskAdapter':
        from gabfin.analysis.chart_market_data import ChartMarketDataService
        from gabfin.api.strategies import StrategyLab, StrategyPlaybooks
        from gabfin.oms.bridge import DeskBridge
        from gabfin.providers.finnhub.cache import NewsCacheStore
        from gabfin.providers.finnhub.service import NewsService
        from gabfin.providers.massive.config import load_config as load_massive_config
        from gabfin.providers.massive.reference import MassiveReference
        from gabfin.providers.massive.rest import MassiveRestClient
        from gabfin.providers.massive.snapshot import MassiveSnapshotClient
        from gabfin.research.budget import BudgetConfigError, budget_from_environment
        from gabfin.research.chat import build_chat as build_chat_service
        from gabfin.research.chat_stock import build_stock_snapshot_reader
        from gabfin.research.model import load_model_config
        from gabfin.strategies.options_events import (
            load_verified_event_calendar,
            load_xnys_calendar_snapshot,
        )
        from gabfin.strategies.premarket_radar import build_premarket_radar
        from gabfin.universe.directory import InstrumentDirectory
        from gabfin.universe.store import CandidateStore

        rt = Path(runtime_dir).resolve()
        repo = Path(__file__).resolve().parents[3]
        owner_file = rt / 'owner-id'
        owner_id = UUID(owner_file.read_text(encoding='utf-8').strip()) if owner_file.is_file() else uuid4()
        clock = lambda: datetime.now(timezone.utc)

        config_store = SwingConfigStore(rt / 'swing-runtime-config.json', clock=clock)
        desk_bridge = DeskBridge(rt / 'desktop.sqlite', owner_id=owner_id, clock=clock)

        massive_client = None
        snapshot_client = None
        ref_lookup = None
        try:
            massive_client = MassiveRestClient(load_massive_config())
            snapshot_client = MassiveSnapshotClient(massive_client)
            ref_lookup = MassiveReference(massive_client).lookup
        except Exception:
            massive_client = None

        directory = InstrumentDirectory(rt / 'instruments.sqlite', lookup=ref_lookup)
        candidate_store = CandidateStore(rt / 'candidates.sqlite')

        shared_budget = None
        try:
            shared_budget = budget_from_environment()
        except BudgetConfigError:
            shared_budget = None

        news_service = None
        try:
            news_service = NewsService(
                NewsCacheStore(rt / 'news-cache.sqlite'),
                budget=shared_budget,
                config_path=repo / 'config/news.json',
            )
        except Exception:
            news_service = None

        swing_tape_root = rt / 'swing-dataset-v1' / 'tape'
        tape_root = rt / 'research-tape'
        market_data = ChartMarketDataService(
            tape_roots=(swing_tape_root, tape_root),
            massive_client=massive_client,
        )
        notes = repo / 'docs/knowledge/traders'
        cards = notes / 'rule-cards'
        playbooks = None
        if notes.is_dir():
            try:
                playbooks = resources.enter_context(
                    StrategyPlaybooks.from_directory(notes, cards if cards.is_dir() else None)
                )
            except Exception:
                playbooks = None
        strategies = StrategyLab(
            rt / 'swing-dataset-v1',
            rt / 'strategy-preferences.json',
            playbooks=playbooks,
            market_data=market_data,
            news_service=news_service,
        )
        stock_reader = build_stock_snapshot_reader(
            strategies=strategies,
            snapshot_client=snapshot_client,
            directory=directory,
            news_service=news_service,
            clock=clock,
        )

        def radar_reader(*, force_refresh: bool = False) -> dict[str, Any]:
            now = clock()
            view = desk_bridge.snapshot(owner_id)
            obs = (view.get('broker_observation') or {}).get('observation') or {}
            acct = view.get('account') or obs.get('account') or {}
            raw_eq = acct.get('equity')
            if isinstance(raw_eq, Mapping):
                raw_eq = raw_eq.get('amount')
            eq = Decimal(str(raw_eq)) if raw_eq is not None else Decimal('100000')
            if eq >= Decimal('100'):
                eq = (eq / Decimal('100')).to_integral_value() * Decimal('100')
            cfg = config_store.load()
            return strategies.compute_live_radar(
                account_equity=eq,
                enabled_strategy_ids=cfg.active_strategy_ids() or None,
                risk_per_trade_pct=cfg.preset.per_trade_risk * Decimal('100'),
                end=now,
                ttl_seconds=600,
                force_refresh=force_refresh,
            )

        chat_service = None
        try:
            model_cfg = load_model_config()
            if shared_budget is not None and model_cfg is not None:
                chat_service = build_chat_service(
                    budget=shared_budget,
                    directory=directory,
                    desk=desk_bridge,
                    model_config=model_cfg,
                    playbooks=playbooks.index if playbooks else None,
                    stock_reader=stock_reader,
                )
        except Exception:
            chat_service = None

        research_jobs = None
        try:
            from gabfin.providers.massive.history import MassiveHistory
            from gabfin.research.directory_capture import DirectoryCapture
            from gabfin.research.jobs import ResearchJobs
            from gabfin.research.service import configured_service
            from gabfin.research.store import ResearchStore

            tg_research_db = rt / 'telegram-research.sqlite'
            r_store = ResearchStore(tg_research_db)
            r_service = (
                configured_service(
                    r_store, roles_dir=repo / 'config/agents',
                    schema_dir=repo / 'schemas/research', budget=shared_budget,
                )
                if shared_budget is not None
                else None
            )
            history_client = MassiveHistory(massive_client) if massive_client is not None else None
            def _tg_quote(identity):
                if snapshot_client is None:
                    return None
                try:
                    entry = directory.by_id(identity)
                    sym = entry.get('symbol') if isinstance(entry, dict) else None
                    return snapshot_client.latest_quote(sym) if sym else None
                except Exception:
                    return None
            r_capture = DirectoryCapture(
                directory, r_store, tape_root,
                history=history_client,
                quote=_tg_quote,
                spy_tape_root=swing_tape_root,
                news=news_service,
                earnings=getattr(news_service, 'earnings', None) if news_service is not None else None,
                playbooks=playbooks.index if playbooks else None,
                live_clock=clock,
            )
            if r_service is not None:
                research_jobs = ResearchJobs(
                    store=r_store, service=r_service, capture=r_capture,
                    instrument_directory=directory, db_path=tg_research_db,
                )
        except Exception:
            research_jobs = None

        return cls(
            runtime_dir=rt,
            owner_id=owner_id,
            config_store=config_store,
            desk_bridge=desk_bridge,
            stock_reader=stock_reader,
            radar_reader=radar_reader,
            chat_service=chat_service,
            research_jobs=research_jobs,
            directory=directory,
            candidate_store=candidate_store,
            budget=shared_budget,
            clock=clock,
        )


class TelegramBotService:
    """Single-owner interactive Telegram Bot + Alert Drainer + Sentinel scheduler."""

    def __init__(
        self,
        *,
        api: TelegramApiClient,
        adapter: TelegramDeskAdapter,
        alerts_db: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.api = api
        self.adapter = adapter
        self.chat_id = str(api.chat_id)
        self.alerts_db = Path(alerts_db) if alerts_db is not None else (adapter.runtime_dir / 'alerts.sqlite')
        self.clock = clock or adapter.clock
        self._offset: int | None = None
        self._sent_briefings: set[str] = set()
        self._watched_jobs: dict[str, str] = {}

    def _is_owner(self, chat_id: Any) -> bool:
        return str(chat_id) == self.chat_id

    async def handle_update(self, update: Mapping[str, Any]) -> None:
        if 'callback_query' in update and isinstance(update['callback_query'], Mapping):
            await self._handle_callback(update['callback_query'])
            return
        msg = update.get('message')
        if not isinstance(msg, Mapping):
            return
        chat = msg.get('chat') if isinstance(msg.get('chat'), Mapping) else {}
        if not self._is_owner(chat.get('id')):
            return
        text = str(msg.get('text') or '').strip()
        if not text:
            return
        await self._handle_text(text)

    async def _handle_text(self, text: str) -> None:
        # 1. Permanent bottom menu buttons
        if text == BTN_ACCOUNT:
            await self._send_account()
            return
        if text == BTN_STOCK:
            syms = await asyncio.to_thread(self.adapter.quick_symbols)
            await self.api.send_message(
                '請點選下方快捷代號，或直接輸入任意美股代號（例：NVDA）：',
                reply_markup=stock_picker_keyboard(syms),
            )
            return
        if text == BTN_RADAR:
            await self._send_radar()
            return
        if text == BTN_AI_CONTROL:
            cfg = self.adapter.load_config()
            await self.api.send_message(format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg))
            return
        if text == BTN_JOURNAL:
            summary = await asyncio.to_thread(self.adapter.journal_summary, days=7)
            await self.api.send_message(format_journal_card(summary, days=7), reply_markup=journal_keyboard())
            return
        if text == BTN_PAUSE_RESUME:
            view, _ = await asyncio.to_thread(self.adapter.account_snapshot)
            connected = bool(view.get('controls_connected'))
            paused = bool(view.get('paused', True))
            status_txt = (
                '執行器目前尚未連線（將於 Sprint 2 啟動波段執行器後接通控制）。'
                if not connected
                else ('目前狀態：已暫停新單（保護與對帳持續運行）。' if paused else '目前狀態：自動交易運行中。')
            )
            await self.api.send_message(
                f'【緊急暫停 / 恢復控制】\n{status_txt}',
                reply_markup=pause_resume_keyboard(controls_connected=connected, paused=paused),
            )
            return

        # 2. Slash commands
        if text.startswith('/'):
            parts = text.split(maxsplit=2)
            cmd = parts[0].split('@', 1)[0].lower()
            arg1 = parts[1] if len(parts) >= 2 else ''
            arg_rest = text[len(parts[0]):].strip()
            await self._handle_command(cmd, arg1, arg_rest)
            return

        # 3. Bare US equity ticker (e.g. "NVDA", "BRK.B") -> instant stock card
        upper = text.upper()
        if _TICKER_RE.fullmatch(upper):
            await self._send_stock(upper)
            return

        # 4. Natural language -> U13 read-only ChatService
        answer = await self.adapter.ask_chat(text)
        await self.api.send_message(answer, reply_markup=main_menu_keyboard())

    async def _handle_command(self, cmd: str, arg1: str, arg_rest: str) -> None:
        if cmd in ('/start', '/help', '/menu'):
            cfg = self.adapter.load_config()
            await self.api.send_message(format_welcome(cfg), reply_markup=main_menu_keyboard())
            return
        if cmd in ('/account', '/positions', '/orders'):
            await self._send_account()
            return
        if cmd == '/stock':
            if not arg1:
                syms = await asyncio.to_thread(self.adapter.quick_symbols)
                await self.api.send_message('請選擇或輸入美股代號（例：/stock NVDA）：', reply_markup=stock_picker_keyboard(syms))
                return
            await self._send_stock(arg1.upper())
            return
        if cmd == '/radar':
            await self._send_radar()
            return
        if cmd == '/ai':
            cfg = self.adapter.load_config()
            await self.api.send_message(format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg))
            return
        if cmd == '/why':
            if not arg1:
                await self.api.send_message('請輸入標的代號查詢盤前評分卡（例：/why NVDA）')
                return
            prop = await asyncio.to_thread(self.adapter.latest_proposal_for_symbol, arg1.upper())
            await self.api.send_message(format_why_card(arg1.upper(), prop))
            return
        if cmd == '/journal':
            days = 30 if arg1 == '30' else 7
            summary = await asyncio.to_thread(self.adapter.journal_summary, days=days)
            await self.api.send_message(format_journal_card(summary, days=days), reply_markup=journal_keyboard())
            return
        if cmd == '/health':
            doc = await asyncio.to_thread(self.adapter.health_report)
            await self.api.send_message(format_health_card(doc))
            return
        if cmd == '/budget':
            rep = await asyncio.to_thread(self.adapter.budget_report)
            await self.api.send_message(format_budget_card(rep))
            return
        if cmd == '/draft':
            if not arg1:
                await self.api.send_message('請輸入標的代號（例：/draft NVDA）')
                return
            plan = await asyncio.to_thread(self.adapter.draft_position_plan, arg1.upper())
            await self.api.send_message(plan)
            return
        if cmd == '/watch':
            sub = arg_rest.split()
            if len(sub) >= 2 and sub[0].lower() == 'add':
                msg = await asyncio.to_thread(self.adapter.add_watch, sub[1])
                await self.api.send_message(msg)
                return
            syms = await asyncio.to_thread(self.adapter.quick_symbols)
            await self.api.send_message(
                '目前快捷觀察清單（新增請用 /watch add NVDA）：',
                reply_markup=stock_picker_keyboard(syms),
            )
            return
        if cmd == '/research':
            if not arg1:
                await self.api.send_message('請指定研究標的（例：/research AAPL）')
                return
            ok, msg, job_id = await self.adapter.start_research(arg1.upper())
            if ok and job_id:
                self._watched_jobs[job_id] = arg1.upper()
            await self.api.send_message(msg)
            return
        if cmd == '/ask':
            if not arg_rest:
                await self.api.send_message('請輸入要詢問唯讀 AI 助手的問題（例：/ask 目前帳戶風險最大的是哪一檔？）')
                return
            answer = await self.adapter.ask_chat(arg_rest)
            await self.api.send_message(answer)
            return
        if cmd == '/pause':
            res = await asyncio.to_thread(self.adapter.send_control, 'pause')
            await self.api.send_message(f'暫停指令已送出：status={res.get("status")} ({res.get("reason") or "ok"})')
            return
        if cmd == '/resume':
            await self.api.send_message(
                '確認恢復 24/7 自動新進場？伺服器將重新核對帳戶對帳與風控基準。',
                reply_markup=confirm_keyboard('ctrl_confirm:resume', confirm_label='確認恢復進場'),
            )
            return
        await self.api.send_message('未知指令，請點選下方選單或輸入 /help 查看支援指令。', reply_markup=main_menu_keyboard())

    async def _handle_callback(self, cb: Mapping[str, Any]) -> None:
        cb_id = str(cb.get('id') or '')
        msg = cb.get('message') if isinstance(cb.get('message'), Mapping) else {}
        chat = msg.get('chat') if isinstance(msg.get('chat'), Mapping) else {}
        if not self._is_owner(chat.get('id')):
            return
        data = str(cb.get('data') or '')
        msg_id = msg.get('message_id')

        if data == 'cancel:noop':
            await self.api.answer_callback(cb_id, '已取消')
            if msg_id is not None:
                await self.api.edit_message_text(chat_id=self.chat_id, message_id=int(msg_id), text='已取消操作。')
            return
        if data == 'account:refresh':
            await self.api.answer_callback(cb_id, '更新中')
            await self._send_account()
            return
        if data == 'health:now':
            await self.api.answer_callback(cb_id, '巡檢中')
            doc = await asyncio.to_thread(self.adapter.health_report)
            await self.api.send_message(format_health_card(doc))
            return
        if data == 'budget:now':
            await self.api.answer_callback(cb_id, '讀取預算')
            rep = await asyncio.to_thread(self.adapter.budget_report)
            await self.api.send_message(format_budget_card(rep))
            return
        if data == 'radar:now':
            await self.api.answer_callback(cb_id, '正在刷新雷達...')
            await self._send_radar(force_refresh=True)
            return
        if data == 'ai:menu':
            await self.api.answer_callback(cb_id)
            cfg = self.adapter.load_config()
            if msg_id is not None:
                await self.api.edit_message_text(
                    chat_id=self.chat_id, message_id=int(msg_id),
                    text=format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg),
                )
            else:
                await self.api.send_message(format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg))
            return
        if data == 'strat:menu':
            await self.api.answer_callback(cb_id)
            cfg = self.adapter.load_config()
            if msg_id is not None:
                await self.api.edit_message_text(
                    chat_id=self.chat_id, message_id=int(msg_id),
                    text='【策略開關設定】\n點擊即可切換各策略是否參與自動交易（關閉不影響既有持倉保護）：',
                    reply_markup=strategy_toggle_keyboard(cfg),
                )
            return
        if data.startswith('strat_toggle:'):
            strat_id = data.split(':', 1)[1]
            if strat_id in KNOWN_SWING_STRATEGIES:
                cfg = self.adapter.update_config(toggle_strategy=strat_id)
                label = STRATEGY_LABELS_ZH.get(strat_id, strat_id)
                state = '已開啟' if cfg.enabled_strategies[strat_id] else '已關閉'
                await self.api.answer_callback(cb_id, f'{label}：{state}')
                if msg_id is not None:
                    await self.api.edit_message_text(
                        chat_id=self.chat_id, message_id=int(msg_id),
                        text='【策略開關設定】\n點擊即可切換各策略是否參與自動交易（關閉不影響既有持倉保護）：',
                        reply_markup=strategy_toggle_keyboard(cfg),
                    )
            return
        if data.startswith('profile:'):
            profile_key = data.split(':', 1)[1]
            if profile_key in AI_PROFILE_PRESETS:
                cfg = self.adapter.update_config(ai_profile=profile_key)
                await self.api.answer_callback(cb_id, f'已切換為：{cfg.preset.label_zh}')
                if msg_id is not None:
                    await self.api.edit_message_text(
                        chat_id=self.chat_id, message_id=int(msg_id),
                        text=format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg),
                    )
            return
        if data.startswith('mode_ask:'):
            target = data.split(':', 1)[1]
            if target in ('full_auto', 'semi_auto'):
                label = '全自動交易' if target == 'full_auto' else '半人工操作'
                await self.api.answer_callback(cb_id)
                await self.api.send_message(
                    f'確認將執行模式切換為「{label}」？',
                    reply_markup=confirm_keyboard(f'mode_confirm:{target}', confirm_label=f'確認切換為 {label}'),
                )
            return
        if data.startswith('mode_confirm:'):
            target = data.split(':', 1)[1]
            if target in ('full_auto', 'semi_auto'):
                cfg = self.adapter.update_config(execution_mode=target)
                await self.api.answer_callback(cb_id, '模式已切換')
                if msg_id is not None:
                    await self.api.edit_message_text(
                        chat_id=self.chat_id, message_id=int(msg_id),
                        text=format_ai_control_card(cfg), reply_markup=ai_control_keyboard(cfg),
                    )
            return
        if data.startswith('stock:'):
            parts = data.split(':')
            sym = parts[1] if len(parts) >= 2 else ''
            lens = parts[2] if len(parts) >= 3 else 'jlaw_vcp'
            await self.api.answer_callback(cb_id, f'讀取 {sym}')
            await self._send_stock(sym, lens=lens)
            return
        if data.startswith('draft:'):
            sym = data.split(':', 1)[1]
            await self.api.answer_callback(cb_id, f'試算 {sym}')
            plan = await asyncio.to_thread(self.adapter.draft_position_plan, sym)
            await self.api.send_message(plan)
            return
        if data.startswith('watch_add:'):
            sym = data.split(':', 1)[1]
            msg_out = await asyncio.to_thread(self.adapter.add_watch, sym)
            await self.api.answer_callback(cb_id, '完成')
            await self.api.send_message(msg_out)
            return
        if data.startswith('research:'):
            sym = data.split(':', 1)[1]
            ok, msg_out, job_id = await self.adapter.start_research(sym)
            if ok and job_id:
                self._watched_jobs[job_id] = sym
            await self.api.answer_callback(cb_id, '已提交' if ok else '無法啟動')
            await self.api.send_message(msg_out)
            return
        if data.startswith('journal:'):
            days = 30 if data.endswith(':30') else 7
            await self.api.answer_callback(cb_id)
            summary = await asyncio.to_thread(self.adapter.journal_summary, days=days)
            await self.api.send_message(format_journal_card(summary, days=days), reply_markup=journal_keyboard())
            return
        if data == 'ctrl:pause':
            res = await asyncio.to_thread(self.adapter.send_control, 'pause')
            await self.api.answer_callback(cb_id, f'暫停：{res.get("status")}')
            await self.api.send_message(f'緊急暫停已送出：status={res.get("status")} ({res.get("reason") or "ok"})')
            return
        if data == 'ctrl_ask:resume':
            await self.api.answer_callback(cb_id)
            await self.api.send_message(
                '確認恢復 24/7 自動新進場？',
                reply_markup=confirm_keyboard('ctrl_confirm:resume', confirm_label='確認恢復進場'),
            )
            return
        if data == 'ctrl_confirm:resume':
            res = await asyncio.to_thread(self.adapter.send_control, 'resume')
            await self.api.answer_callback(cb_id, f'恢復：{res.get("status")}')
            if msg_id is not None:
                await self.api.edit_message_text(
                    chat_id=self.chat_id, message_id=int(msg_id),
                    text=f'恢復進場指令結果：status={res.get("status")} ({res.get("reason") or "ok"})',
                )
            return
        if data.startswith('lot_ask:'):
            _, act, eid = data.split(':', 2)
            act_zh = '減倉 50%' if act == 'reduce' else '全平倉'
            await self.api.answer_callback(cb_id)
            await self.api.send_message(
                f'確認對批次 {eid[:8]} 執行「{act_zh}」？',
                reply_markup=confirm_keyboard(f'lot_confirm:{act}:{eid}', confirm_label=f'確認{act_zh}'),
            )
            return
        if data.startswith('lot_confirm:'):
            _, act, eid = data.split(':', 2)
            res = await asyncio.to_thread(self.adapter.send_control, act, order_id=eid)
            await self.api.answer_callback(cb_id, f'{act}: {res.get("status")}')
            if msg_id is not None:
                await self.api.edit_message_text(
                    chat_id=self.chat_id, message_id=int(msg_id),
                    text=f'平倉控制結果（{act}）：status={res.get("status")} ({res.get("reason") or "ok"})',
                )
            return
        await self.api.answer_callback(cb_id)

    async def _send_account(self) -> None:
        view, risk_basis = await asyncio.to_thread(self.adapter.account_snapshot)
        cfg = self.adapter.load_config()
        portfolio_risk = await asyncio.to_thread(self.adapter.portfolio_risk_for_view, view, cfg)
        await self.api.send_message(
            format_account_card(view, cfg, risk_basis, portfolio_risk=portfolio_risk),
            reply_markup=account_card_keyboard(
                controls_connected=bool(view.get('controls_connected')),
                paused=bool(view.get('paused', True)),
                lots=view.get('lots') or (),
            ),
        )

    async def _send_stock(self, symbol: str, *, lens: str = 'jlaw_vcp') -> None:
        snap = await asyncio.to_thread(self.adapter.read_stock, symbol, lens=lens)
        await self.api.send_message(
            format_stock_card(snap),
            reply_markup=stock_card_keyboard(symbol, lens=lens),
        )

    async def _send_radar(self, *, force_refresh: bool = False) -> None:
        progress_id: int | None = None
        if force_refresh or not getattr(self, '_radar_warmed', False):
            pending = await self.api.send_message('正在更新今日雷達資料，請稍候...')
            mid = pending.get('message_id') if isinstance(pending, Mapping) else None
            progress_id = int(mid) if mid is not None else None
        radar = await asyncio.to_thread(self.adapter.read_radar, force_refresh=force_refresh)
        if not radar:
            msg = '盤前雷達服務暫時不可用，請稍後再試。'
            if progress_id is not None:
                await self.api.edit_message_text(chat_id=self.chat_id, message_id=progress_id, text=msg)
            else:
                await self.api.send_message(msg)
            return
        self._radar_warmed = True
        top_syms = [p.get('symbol', '') for p in (radar.get('top_battle_plans') or [])]
        text = format_radar_card(radar)
        markup = radar_keyboard(top_syms)
        if progress_id is not None:
            await self.api.edit_message_text(
                chat_id=self.chat_id, message_id=progress_id, text=text, reply_markup=markup,
            )
        else:
            await self.api.send_message(text, reply_markup=markup)

    async def drain_alerts_once(self) -> int:
        import sqlite3
        if self.alerts_db.is_symlink() or not self.alerts_db.is_file():
            return 0
        notifier = Notifier(self.alerts_db, send=lambda _t: None, clock=self.clock)

        def _claim_batch() -> list[tuple[str, str]]:
            with sqlite3.connect(self.alerts_db, timeout=5) as db:
                db.execute('PRAGMA busy_timeout=5000')
                rows = db.execute(
                    "SELECT key, code, source, as_of, severity, detail FROM alerts WHERE status='queued' LIMIT 20"
                ).fetchall()
                claimed_items: list[tuple[str, str]] = []
                for key, code, source, at, severity, detail in rows:
                    rc = db.execute(
                        "UPDATE alerts SET status='unknown' WHERE key=? AND status='queued'",
                        (key,),
                    ).rowcount
                    if rc:
                        alert = Alert(key, code, source, datetime.fromisoformat(at), severity or 'P1', detail)
                        claimed_items.append((key, notifier._text(alert)))
                return claimed_items

        def _mark_delivered(key: str) -> None:
            with sqlite3.connect(self.alerts_db, timeout=5) as db:
                db.execute('PRAGMA busy_timeout=5000')
                db.execute("UPDATE alerts SET status='delivered' WHERE key=?", (key,))

        items = await asyncio.to_thread(_claim_batch)
        delivered = 0
        for key, text in items:
            try:
                await self.api.send_message(text)
            except TelegramApiError:
                continue
            await asyncio.to_thread(_mark_delivered, key)
            delivered += 1
        return delivered

    async def run_sentinel_once(self) -> int:
        now = self.clock()
        alerts = await asyncio.to_thread(
            evaluate_operational_alerts,
            self.adapter.runtime_dir,
            now=now,
        )
        return await asyncio.to_thread(enqueue_alerts, self.alerts_db, alerts, clock=self.clock)

    async def _check_watched_jobs(self) -> None:
        done_ids: list[str] = []
        for job_id, sym in list(self._watched_jobs.items()):
            rec = await asyncio.to_thread(self.adapter.get_research_job, job_id)
            if rec is None:
                done_ids.append(job_id)
                continue
            if rec.get('status') in ('completed', 'failed', 'cancelled'):
                await self.api.send_message(format_research_brief(sym, job_id, rec))
                done_ids.append(job_id)
        for jid in done_ids:
            self._watched_jobs.pop(jid, None)

    async def _check_scheduled_briefings(self) -> None:
        now_ny = self.clock().astimezone(NY)
        if now_ny.weekday() >= 5:
            return
        day_s = now_ny.date().isoformat()
        hhmm = (now_ny.hour, now_ny.minute)
        pre_key = f'premarket:{day_s}'
        if (8, 30) <= hhmm <= (8, 35) and pre_key not in self._sent_briefings:
            self._sent_briefings.add(pre_key)
            doc = await asyncio.to_thread(self.adapter.health_report)
            await self.api.send_message(format_health_card(doc), disable_notification=True)
            await self._send_radar()
        post_key = f'postmarket:{day_s}'
        if (16, 15) <= hhmm <= (16, 20) and post_key not in self._sent_briefings:
            self._sent_briefings.add(post_key)
            summary = await asyncio.to_thread(self.adapter.journal_summary, days=7)
            await self.api.send_message(format_journal_card(summary, days=7), disable_notification=True)

    async def run(self, *, stop_check: Callable[[], bool]) -> None:
        try:
            await self.api.set_my_commands(BOT_COMMANDS)
        except TelegramApiError:
            pass

        async def poll_loop() -> None:
            backoff = 1.0
            while not stop_check():
                try:
                    updates = await self.api.get_updates(offset=self._offset, timeout=20)
                    backoff = 1.0
                    for upd in updates:
                        uid = upd.get('update_id')
                        if isinstance(uid, int):
                            self._offset = uid + 1
                        try:
                            await self.handle_update(upd)
                        except Exception:
                            pass
                except TelegramApiError:
                    await asyncio.sleep(backoff)
                    backoff = min(30.0, backoff * 2.0)
                except asyncio.CancelledError:
                    return
                except Exception:
                    await asyncio.sleep(2.0)

        async def background_loop() -> None:
            last_sentinel = 0.0
            while not stop_check():
                try:
                    await self.drain_alerts_once()
                    await self._check_watched_jobs()
                    await self._check_scheduled_briefings()
                    now_m = time.monotonic()
                    if now_m - last_sentinel >= 60.0:
                        await self.run_sentinel_once()
                        last_sentinel = now_m
                except asyncio.CancelledError:
                    return
                except Exception:
                    pass
                await asyncio.sleep(2.0)

        async def warm_radar_loop() -> None:
            # Pre-warm radar immediately on boot and refresh silently every 4 minutes
            # (within 10-minute TTL) so user taps on 「今日雷達」 always hit warm cache in <0.1s.
            first_pass = True
            while not stop_check():
                try:
                    res = await asyncio.to_thread(
                        self.adapter.read_radar, force_refresh=not first_pass,
                    )
                    if res is not None:
                        self._radar_warmed = True
                        first_pass = False
                except asyncio.CancelledError:
                    return
                except Exception:
                    pass
                for _ in range(120):
                    if stop_check():
                        return
                    await asyncio.sleep(2.0)

        tasks = [
            asyncio.create_task(poll_loop()),
            asyncio.create_task(background_loop()),
            asyncio.create_task(warm_radar_loop()),
        ]
        try:
            while not stop_check():
                await asyncio.sleep(0.25)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def telegram_process(runtime_dir, stop_event) -> int:
    """Bootstrap spawn entry point for the isolated Telegram Bot + Sentinel service."""
    import signal

    for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
        kind = getattr(signal, name, None)
        if kind is not None:
            signal.signal(kind, lambda *_: stop_event.set())

    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    chat_id = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    if not token or not chat_id:
        print(json.dumps({'service': 'telegram', 'status': 'skipped', 'reason': 'telegram_not_configured'}), flush=True)
        return 0

    async def _run() -> int:
        async with AsyncExitStack() as stack:
            adapter = TelegramDeskAdapter.from_runtime(Path(runtime_dir), stack)
            async with TelegramApiClient(token=token, chat_id=chat_id) as api:
                bot = TelegramBotService(api=api, adapter=adapter)
                print(json.dumps({'service': 'telegram', 'status': 'ready'}), flush=True)
                await bot.run(stop_check=stop_event.is_set)
        return 0

    try:
        return asyncio.run(_run())
    except KeyboardInterrupt:
        return 0
    except Exception:
        print(json.dumps({'service': 'telegram', 'status': 'failed', 'reason': 'telegram_service_error'}), flush=True)
        return 2

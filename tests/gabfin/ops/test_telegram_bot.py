"""TDD tests for GabFin Telegram Bot (zero-emoji buttons, controls, AI profile switching, alerts, isolation)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal as D
import re
from uuid import uuid4

import pytest

from gabfin.ops.configuration import collect_environment
from gabfin.ops.notifications import Alert, Notifier
from gabfin.ops.swing_config import SwingConfigStore
from gabfin.ops.telegram_bot import TelegramApiError, TelegramBotService, TelegramDeskAdapter
from gabfin.ops.telegram_ui import (
    BTN_ACCOUNT,
    BTN_AI_CONTROL,
    BTN_JOURNAL,
    BTN_PAUSE_RESUME,
    BTN_RADAR,
    BTN_STOCK,
    account_card_keyboard,
    ai_control_keyboard,
    confirm_keyboard,
    journal_keyboard,
    main_menu_keyboard,
    pause_resume_keyboard,
    radar_keyboard,
    stock_card_keyboard,
    stock_picker_keyboard,
    strategy_toggle_keyboard,
)
from gabfin.ops.trade_journal import TradeJournalStore

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
_EMOJI_RE = re.compile(
    '[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE0F]'
)


class FakeTelegramApi:
    def __init__(self, chat_id: str = '123456789', *, fail_send: bool = False):
        self.chat_id = chat_id
        self.fail_send = fail_send
        self.sent: list[dict] = []
        self.edited: list[dict] = []
        self.callbacks: list[tuple[str, str]] = []
        self.commands_set: list[dict] = []

    async def set_my_commands(self, commands):
        self.commands_set = list(commands)
        return True

    async def send_message(self, text, *, chat_id=None, reply_markup=None, disable_notification=False):
        if self.fail_send:
            raise TelegramApiError('simulated_network_timeout')
        item = {
            'chat_id': str(chat_id or self.chat_id),
            'text': text,
            'reply_markup': reply_markup,
            'disable_notification': disable_notification,
        }
        self.sent.append(item)
        return {'message_id': len(self.sent)}

    async def edit_message_text(self, *, chat_id, message_id, text, reply_markup=None):
        self.edited.append({
            'chat_id': str(chat_id), 'message_id': message_id, 'text': text, 'reply_markup': reply_markup,
        })

    async def answer_callback(self, callback_id, text=''):
        self.callbacks.append((callback_id, text))


class FakeDeskBridge:
    def __init__(self, owner_id, *, connected: bool = True, paused: bool = False):
        self.owner_id = owner_id
        self.connected = connected
        self.paused = paused
        self.commands: list[tuple[str, object]] = []

    def snapshot(self, actor):
        assert actor == self.owner_id
        return {
            'mode': 'paper',
            'quality': 'available' if self.connected else 'unavailable',
            'controls_connected': self.connected,
            'paused': self.paused,
            'account': {'equity': '100500.00', 'cash': '80000.00', 'buying_power': '320000.00'},
            'positions': [{'symbol': 'NVDA', 'quantity': '50', 'market_value': '7000.00'}],
            'orders': [],
            'lots': [{'entry_id': str(uuid4()), 'symbol': 'NVDA', 'quantity': '50'}],
            'broker_observation': {'quality': 'fresh', 'observation': None},
        }

    def command(self, action, key, actor, *, order_id=None):
        assert actor == self.owner_id
        self.commands.append((action, order_id))
        if action == 'pause':
            self.paused = True
        elif action == 'resume':
            self.paused = False
        return {'request_id': str(key), 'action': action, 'status': 'queued'}


class FakeChatService:
    configured = True

    def __init__(self):
        self.prompts: list[str] = []

    async def respond(self, message, *, principal, language='zh-TW', **_):
        self.prompts.append(message)
        return {'ok': True, 'answer': f'唯讀AI回覆：{message}'}


def _all_button_texts(markup: dict) -> list[str]:
    texts: list[str] = []
    for key in ('keyboard', 'inline_keyboard'):
        for row in markup.get(key, ()):
            for btn in row:
                texts.append(btn['text'])
    return texts


def test_every_telegram_button_is_strictly_plain_text_zero_emoji(tmp_path):
    cfg = SwingConfigStore(tmp_path / 'cfg.json', clock=lambda: NOW).load()
    markups = [
        main_menu_keyboard(),
        stock_picker_keyboard(['NVDA', 'AAPL', 'SPY']),
        stock_card_keyboard('NVDA'),
        account_card_keyboard(controls_connected=True, paused=False, lots=[{'entry_id': str(uuid4()), 'symbol': 'NVDA'}]),
        account_card_keyboard(controls_connected=True, paused=True),
        ai_control_keyboard(cfg),
        strategy_toggle_keyboard(cfg),
        pause_resume_keyboard(controls_connected=True, paused=False),
        pause_resume_keyboard(controls_connected=True, paused=True),
        confirm_keyboard('mode_confirm:semi_auto'),
        journal_keyboard(),
        radar_keyboard(['NVDA', 'MU', 'AAPL']),
    ]
    all_labels = [label for m in markups for label in _all_button_texts(m)]
    assert len(all_labels) >= 25
    for label in all_labels:
        assert not _EMOJI_RE.search(label), f'Emoji found in button label: {label!r}'


def test_telegram_bot_owner_only_buttons_ai_switch_and_controls(tmp_path):
    owner = uuid4()
    cfg_store = SwingConfigStore(tmp_path / 'swing-runtime-config.json', clock=lambda: NOW)
    desk = FakeDeskBridge(owner, connected=True, paused=False)
    chat = FakeChatService()

    def stock_reader(*, symbol, lens='jlaw_vcp'):
        return {
            'symbol': symbol,
            'lens': lens,
            'as_of': NOW.isoformat(),
            'quote': {'last': '138.50', 'bid': '138.48', 'ask': '138.52', 'source': 'massive',
                      'entitlements': {'status': 'realtime'}, 'event_at': NOW.isoformat()},
            'price_summary': {'cutoff_day': '2026-12-11', 'daily_change_pct': '2.15',
                              'high_52w': '150.00', 'pct_from_52w_high': '-7.67',
                              'latest_bar': {'close': '138.50'}},
            'chart_analysis': {'active_structure': {'stage2_score': '7/8'},
                               'latest_indicators': {'ema21': '132.10', 'sma50': '128.40', 'atr_14': '3.50'}},
            'earnings': {'notice': '下次財報距今 25 交易日'},
            'recent_news': [{'publisher': 'Reuters', 'title': 'NVDA demand stays strong'}],
            'missing_sources': [],
        }

    radar_calls: list[bool] = []

    def radar_reader(*, force_refresh: bool = False):
        radar_calls.append(force_refresh)
        return {
            'as_of': '2026-12-11',
            'market_regime': {'regime': 'aggressive_bull', 'exposure_cap_pct': 100},
            'event_shield': {'status': 'clear', 'reason': 'no_upcoming_event'},
            'top_battle_plans': [
                {'rank': 1, 'symbol': 'NVDA', 'composite_score': 88, 'setup_style': 'stage2_vcp_breakout',
                 'close': '138.50', 'structural_stop': '131.50', 'target_2r': '152.50', 'suggested_shares': 107},
            ],
        }

    adapter = TelegramDeskAdapter(
        runtime_dir=tmp_path,
        owner_id=owner,
        config_store=cfg_store,
        desk_bridge=desk,
        stock_reader=stock_reader,
        radar_reader=radar_reader,
        chat_service=chat,
        clock=lambda: NOW,
    )
    api = FakeTelegramApi(chat_id='999000111')
    bot = TelegramBotService(api=api, adapter=adapter, alerts_db=tmp_path / 'alerts.sqlite', clock=lambda: NOW)

    async def scenario():
        # Non-owner is ignored completely
        await bot.handle_update({'message': {'chat': {'id': 111222333}, 'text': '/account'}})
        assert api.sent == []

        # Permanent menu buttons
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_ACCOUNT}})
        assert '100,500.00' in api.sent[-1]['text'] and 'NVDA' in api.sent[-1]['text']

        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_STOCK}})
        assert 'NVDA' in _all_button_texts(api.sent[-1]['reply_markup'])

        # Bare ticker -> instant stock card
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': 'nvda'}})
        assert '個股快照：NVDA' in api.sent[-1]['text'] and '$138.50' in api.sent[-1]['text']

        # Radar button: first cold click sends progress notice then edits it in-place
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_RADAR}})
        assert '正在更新今日雷達資料' in api.sent[-1]['text']
        assert 'aggressive_bull' in api.edited[-1]['text'] and 'NVDA' in api.edited[-1]['text']
        assert radar_calls == [False]

        # Second click is warm -> sends radar card directly with no progress ack
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_RADAR}})
        assert 'aggressive_bull' in api.sent[-1]['text'] and 'NVDA' in api.sent[-1]['text']
        assert radar_calls == [False, False]

        # Force refresh callback passes force_refresh=True and shows progress + edit
        await bot.handle_update({
            'callback_query': {
                'id': 'cb_radar_refresh', 'data': 'radar:now',
                'message': {'message_id': 4, 'chat': {'id': 999000111}},
            }
        })
        assert radar_calls == [False, False, True]
        assert '正在更新今日雷達資料' in api.sent[-1]['text']
        assert 'aggressive_bull' in api.edited[-1]['text']

        # AI Control button + profile switch + strategy toggle + mode switch confirmation
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_AI_CONTROL}})
        assert '均衡成長' in api.sent[-1]['text']

        await bot.handle_update({
            'callback_query': {
                'id': 'cb1', 'data': 'profile:aggressive',
                'message': {'message_id': 5, 'chat': {'id': 999000111}},
            }
        })
        assert cfg_store.load().ai_profile == 'aggressive'
        assert '積極動能' in api.edited[-1]['text']

        await bot.handle_update({
            'callback_query': {
                'id': 'cb2', 'data': 'strat_toggle:stage2_vcp_breakout',
                'message': {'message_id': 5, 'chat': {'id': 999000111}},
            }
        })
        assert cfg_store.load().enabled_strategies['stage2_vcp_breakout'] is True

        await bot.handle_update({
            'callback_query': {
                'id': 'cb3', 'data': 'mode_confirm:semi_auto',
                'message': {'message_id': 5, 'chat': {'id': 999000111}},
            }
        })
        assert cfg_store.load().execution_mode == 'semi_auto'

        # Pause & Resume via controls
        await bot.handle_update({
            'callback_query': {
                'id': 'cb4', 'data': 'ctrl:pause',
                'message': {'message_id': 6, 'chat': {'id': 999000111}},
            }
        })
        assert desk.paused is True and desk.commands[-1] == ('pause', None)

        await bot.handle_update({
            'callback_query': {
                'id': 'cb5', 'data': 'ctrl_confirm:resume',
                'message': {'message_id': 7, 'chat': {'id': 999000111}},
            }
        })
        assert desk.paused is False and desk.commands[-1] == ('resume', None)

        # Journal button
        TradeJournalStore(tmp_path / 'trade-journal.sqlite', clock=lambda: NOW).record_veto(
            trade_id='v1', trading_day='2026-12-11', symbol='TSLA', side='long',
            strategy='stage2_vcp_breakout', execution_mode='full_auto', ai_profile='balanced',
            ai_score=40, ai_reason='Earnings tomorrow',
        )
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': BTN_JOURNAL}})
        assert 'AI 委員會攔截（VETO）：1 筆' in api.sent[-1]['text']

        # Natural language -> ChatService (read-only)
        await bot.handle_update({'message': {'chat': {'id': 999000111}, 'text': '目前哪一檔風險最高？'}})
        assert chat.prompts == ['目前哪一檔風險最高？']
        assert '唯讀AI回覆' in api.sent[-1]['text']

    asyncio.run(scenario())


def test_telegram_alert_drain_is_at_most_once_on_failure(tmp_path):
    owner = uuid4()
    alerts_db = tmp_path / 'alerts.sqlite'
    notifier = Notifier(alerts_db, send=lambda _: None, clock=lambda: NOW)
    notifier.enqueue(Alert('k1', 'daily_loss_halt', 'risk.basis', NOW, severity='P0', detail='-3.1%'))

    adapter = TelegramDeskAdapter(
        runtime_dir=tmp_path,
        owner_id=owner,
        config_store=SwingConfigStore(tmp_path / 'cfg.json', clock=lambda: NOW),
        clock=lambda: NOW,
    )

    # First drain fails network -> marked unknown, NOT delivered, NOT replayed
    failing_api = FakeTelegramApi(fail_send=True)
    bot_fail = TelegramBotService(api=failing_api, adapter=adapter, alerts_db=alerts_db, clock=lambda: NOW)
    assert asyncio.run(bot_fail.drain_alerts_once()) == 0

    ok_api = FakeTelegramApi(fail_send=False)
    bot_ok = TelegramBotService(api=ok_api, adapter=adapter, alerts_db=alerts_db, clock=lambda: NOW)
    assert asyncio.run(bot_ok.drain_alerts_once()) == 0
    assert ok_api.sent == []

    # Fresh alert succeeds and delivers once
    notifier.enqueue(Alert('k2', 'order_filled', 'oms.engine', NOW, severity='P1', detail='NVDA 50 @ 138.50'))
    assert asyncio.run(bot_ok.drain_alerts_once()) == 1
    assert 'NVDA 50 @ 138.50' in ok_api.sent[0]['text']
    assert asyncio.run(bot_ok.drain_alerts_once()) == 0


def test_configuration_isolates_telegram_from_broker_and_api(tmp_path):
    env_file = tmp_path / '.env'
    env_file.write_text(
        'APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=pk\nAPCA_API_SECRET_KEY=sk\n'
        'MASSIVE_API_KEY=mk\nLLM_API_KEY=lk\nTELEGRAM_BOT_TOKEN=12345:abcDEF\nTELEGRAM_CHAT_ID=987654321\n',
        encoding='utf-8',
    )
    settings = collect_environment(env_file, environ={})
    tg_env = settings.for_component('telegram')
    api_env = settings.for_component('api')
    exec_env = settings.for_component('executor')

    assert 'TELEGRAM_BOT_TOKEN' in tg_env and 'TELEGRAM_CHAT_ID' in tg_env
    assert not any(k.startswith('APCA_') or k == 'APP_ENV' for k in tg_env)
    assert 'TELEGRAM_BOT_TOKEN' not in api_env and 'TELEGRAM_CHAT_ID' not in api_env
    assert 'TELEGRAM_BOT_TOKEN' not in exec_env and 'TELEGRAM_CHAT_ID' not in exec_env


def test_format_stock_card_rounds_indicators_and_bid_ask_to_3_decimals():
    from gabfin.ops.telegram_ui import format_stock_card

    card = format_stock_card({
        'symbol': 'AAPL',
        'lens': 'jlaw_vcp',
        'as_of': NOW.isoformat(),
        'quote': {
            'last': '228.51234',
            'bid': '228.48191',
            'ask': '228.52951',
            'source': 'massive',
            'entitlements': {'status': 'realtime'},
            'event_at': NOW.isoformat(),
        },
        'price_summary': {
            'cutoff_day': '2026-12-10',
            'daily_change_pct': '1.2367',
            'high_52w': '240.129',
            'pct_from_52w_high': '-4.836',
            'latest_bar': {'close': '228.51234'},
        },
        'chart_analysis': {
            'active_structure': {'stage2_score': '7/8'},
            'latest_indicators': {
                'ema10': '227.12349',
                'ema21': '225.9996',
                'sma50': '220.456789123',
                'sma200': '201.00049',
            },
            'anchored_vwap': {'value': '218.7654321'},
            'volume_profile_poc_60d': {'price_low': '214.1116', 'price_high': '216.9995'},
        },
        'missing_sources': [],
    })

    assert 'Bid 228.482 / Ask 228.530' in card
    assert 'EMA10 227.123 | EMA21 226.000 | SMA50 220.457 | SMA200 201.000' in card
    assert 'Anchored VWAP：218.765' in card
    assert '60D 籌碼密集區 POC：214.112 - 217.000' in card
    assert '220.456789' not in card
    assert '218.7654' not in card


def test_strategy_lab_compute_live_radar_caches_and_force_refreshes(tmp_path):
    from datetime import date
    from gabfin.api.strategies import StrategyLab
    from gabfin.indicators.swing import SwingBar

    class FakeMarketData:
        def __init__(self):
            self.calls: dict[str, int] = {}

        def daily_bars(self, symbol, cutoff):
            self.calls[symbol] = self.calls.get(symbol, 0) + 1
            base_day = date(2026, 12, 10)
            bars = tuple(
                SwingBar(
                    date.fromordinal(base_day.toordinal() - (29 - i)),
                    D('100') + D(i),
                    D('102') + D(i),
                    D('99') + D(i),
                    D('101') + D(i),
                    D('1000000'),
                    'split_adjusted',
                )
                for i in range(30)
            )
            return bars, tuple(b.day for b in bars)

    now = [datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)]
    md = FakeMarketData()
    lab = StrategyLab(tmp_path, tmp_path / 'prefs.json', market_data=md, clock=lambda: now[0])

    first = lab.compute_live_radar(ttl_seconds=300)
    assert first['as_of'] == '2026-12-10'
    first_spy_calls = md.calls['SPY']
    assert first_spy_calls == 1

    # Warm hit within 300s TTL -> zero extra daily_bars calls
    now[0] = datetime(2026, 12, 11, 15, 2, tzinfo=timezone.utc)
    second = lab.compute_live_radar(ttl_seconds=300)
    assert second['as_of'] == '2026-12-10'
    assert md.calls['SPY'] == 1

    # force_refresh=True bypasses both radar and universe cache
    third = lab.compute_live_radar(ttl_seconds=300, force_refresh=True)
    assert third['as_of'] == '2026-12-10'
    assert md.calls['SPY'] == 2

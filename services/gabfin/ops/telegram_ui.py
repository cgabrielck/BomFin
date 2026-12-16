"""Plain-text (zero-emoji) Telegram keyboard layouts and message formatters for GabFin."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from gabfin.ops.swing_config import (
    AI_PROFILE_PRESETS,
    KNOWN_SWING_STRATEGIES,
    STRATEGY_LABELS_ZH,
    SwingRuntimeConfig,
)

# Permanent bottom menu buttons (strictly plain text, zero emoji)
BTN_ACCOUNT = '帳戶與持倉'
BTN_STOCK = '查詢個股'
BTN_RADAR = '今日雷達'
BTN_AI_CONTROL = 'AI 交易控制'
BTN_JOURNAL = '交易日誌'
BTN_PAUSE_RESUME = '暫停 / 恢復'

MAIN_MENU_BUTTONS: tuple[tuple[str, ...], ...] = (
    (BTN_ACCOUNT, BTN_STOCK),
    (BTN_RADAR, BTN_AI_CONTROL),
    (BTN_JOURNAL, BTN_PAUSE_RESUME),
)

BOT_COMMANDS: tuple[dict[str, str], ...] = (
    {'command': 'start', 'description': '顯示主選單與使用說明'},
    {'command': 'account', 'description': '查看 Alpaca Paper 帳戶與持倉'},
    {'command': 'stock', 'description': '查詢個股快照（例：/stock NVDA）'},
    {'command': 'radar', 'description': '今日盤前雷達與大盤環境'},
    {'command': 'ai', 'description': '開啟 AI 交易控制與策略開關'},
    {'command': 'why', 'description': '查看單檔 AI 0–10 評分卡與裁決（例：/why NVDA）'},
    {'command': 'journal', 'description': '查看每日與近期交易日誌'},
    {'command': 'research', 'description': '啟動 4 角色深度 AI 研究（例：/research AAPL）'},
    {'command': 'ask', 'description': '向唯讀 AI 助手提問'},
    {'command': 'watch', 'description': '管理觀察清單（add/rm/list）'},
    {'command': 'health', 'description': '檢查系統各元件健康狀態'},
    {'command': 'budget', 'description': '查詢本月 LLM 預算餘額'},
    {'command': 'pause', 'description': '緊急暫停新進場委託'},
    {'command': 'resume', 'description': '恢復自動進場（需確認）'},
)


def main_menu_keyboard() -> dict[str, Any]:
    return {
        'keyboard': [[{'text': label} for label in row] for row in MAIN_MENU_BUTTONS],
        'resize_keyboard': True,
        'is_persistent': True,
    }


def inline_keyboard(rows: Sequence[Sequence[tuple[str, str]]]) -> dict[str, Any]:
    return {
        'inline_keyboard': [
            [{'text': text, 'callback_data': data} for text, data in row]
            for row in rows
            if row
        ]
    }


def stock_picker_keyboard(symbols: Sequence[str]) -> dict[str, Any]:
    clean = [s.strip().upper() for s in symbols if isinstance(s, str) and s.strip()][:12]
    if not clean:
        clean = ['NVDA', 'AAPL', 'MSFT', 'TSLA', 'SPY', 'MU']
    rows: list[list[tuple[str, str]]] = []
    for i in range(0, len(clean), 3):
        rows.append([(sym, f'stock:{sym}:jlaw_vcp') for sym in clean[i:i + 3]])
    return inline_keyboard(rows)


def stock_card_keyboard(symbol: str, lens: str = 'jlaw_vcp') -> dict[str, Any]:
    sym = symbol.strip().upper()
    alt_lens = 'qullamaggie' if lens == 'jlaw_vcp' else 'jlaw_vcp'
    alt_label = '切換 Qullamaggie 視角' if alt_lens == 'qullamaggie' else '切換 JLaw VCP 視角'
    return inline_keyboard([
        [('深度 AI 研究', f'research:{sym}'), ('試算倉位', f'draft:{sym}')],
        [(alt_label, f'stock:{sym}:{alt_lens}'), ('加入觀察清單', f'watch_add:{sym}')],
        [('刷新報價', f'stock:{sym}:{lens}')],
    ])


def account_card_keyboard(*, controls_connected: bool, paused: bool, lots: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    rows: list[list[tuple[str, str]]] = [[('刷新帳戶', 'account:refresh'), ('系統健康', 'health:now')]]
    if controls_connected:
        if paused:
            rows.append([('恢復新進場', 'ctrl_ask:resume')])
        else:
            rows.append([('緊急暫停新單', 'ctrl:pause')])
        for lot in lots[:4]:
            eid = str(lot.get('entry_id') or '')
            sym = str(lot.get('symbol') or lot.get('instrument') or '')[:8]
            if eid:
                rows.append([
                    (f'減倉50% {sym}', f'lot_ask:reduce:{eid[:32]}'),
                    (f'全平 {sym}', f'lot_ask:close:{eid[:32]}'),
                ])
    return inline_keyboard(rows)


def ai_control_keyboard(cfg: SwingRuntimeConfig) -> dict[str, Any]:
    toggle_mode = 'semi_auto' if cfg.execution_mode == 'full_auto' else 'full_auto'
    toggle_label = '切換為半人工操作' if toggle_mode == 'semi_auto' else '切換為全自動交易'
    profile_row1: list[tuple[str, str]] = []
    profile_row2: list[tuple[str, str]] = []
    for idx, key in enumerate(('conservative', 'balanced', 'aggressive', 'rules_only')):
        preset = AI_PROFILE_PRESETS[key]
        mark = '[目前] ' if cfg.ai_profile == key else ''
        btn = (f'{mark}{preset.label_zh}', f'profile:{key}')
        if idx < 2:
            profile_row1.append(btn)
        else:
            profile_row2.append(btn)
    return inline_keyboard([
        [(toggle_label, f'mode_ask:{toggle_mode}')],
        profile_row1,
        profile_row2,
        [('策略開關設定', 'strat:menu'), ('LLM 預算', 'budget:now')],
        [('系統健康', 'health:now'), ('刷新設定', 'ai:menu')],
    ])


def strategy_toggle_keyboard(cfg: SwingRuntimeConfig) -> dict[str, Any]:
    rows: list[list[tuple[str, str]]] = []
    for strat_id in KNOWN_SWING_STRATEGIES:
        enabled = cfg.enabled_strategies.get(strat_id, False)
        status = '[開啟]' if enabled else '[關閉]'
        label = STRATEGY_LABELS_ZH.get(strat_id, strat_id)
        rows.append([(f'{status} {label}', f'strat_toggle:{strat_id}')])
    rows.append([('返回 AI 控制', 'ai:menu')])
    return inline_keyboard(rows)


def pause_resume_keyboard(*, controls_connected: bool, paused: bool) -> dict[str, Any]:
    if not controls_connected:
        return inline_keyboard([[('刷新連線狀態', 'account:refresh'), ('系統健康', 'health:now')]])
    if paused:
        return inline_keyboard([
            [('確認恢復自動進場', 'ctrl_confirm:resume'), ('維持暫停', 'cancel:noop')],
        ])
    return inline_keyboard([
        [('立即暫停新單', 'ctrl:pause'), ('取消', 'cancel:noop')],
    ])


def confirm_keyboard(confirm_data: str, *, confirm_label: str = '確認執行', cancel_label: str = '取消') -> dict[str, Any]:
    return inline_keyboard([[(confirm_label, confirm_data), (cancel_label, 'cancel:noop')]])


def journal_keyboard() -> dict[str, Any]:
    return inline_keyboard([
        [('近 7 日彙總', 'journal:7'), ('近 30 日彙總', 'journal:30')],
        [('刷新日誌', 'journal:7'), ('查看帳戶', 'account:refresh')],
    ])


def radar_keyboard(top_symbols: Sequence[str]) -> dict[str, Any]:
    rows: list[list[tuple[str, str]]] = []
    picks = [s.strip().upper() for s in top_symbols if isinstance(s, str) and s.strip()][:3]
    if picks:
        rows.append([(f'查看 {s}', f'stock:{s}:jlaw_vcp') for s in picks])
    rows.append([('刷新雷達', 'radar:now')])
    return inline_keyboard(rows)


def _money(val: Any) -> str:
    if val is None:
        return 'N/A'
    if isinstance(val, Mapping) and 'amount' in val:
        val = val['amount']
    try:
        d = Decimal(str(val))
        return f'${d:,.2f}'
    except (InvalidOperation, ValueError):
        return str(val)


def _round_num(val: Any, places: int = 3) -> str:
    if val is None:
        return 'N/A'
    if isinstance(val, Mapping) and 'amount' in val:
        val = val['amount']
    try:
        d = Decimal(str(val))
        if not d.is_finite():
            return 'N/A'
        quantum = Decimal('1').scaleb(-places)
        return str(d.quantize(quantum, rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return str(val)


def _pct_str(val: Any) -> str:
    if val is None:
        return 'N/A'
    try:
        d = Decimal(str(val))
        return f'{d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)}%'
    except (InvalidOperation, ValueError):
        return str(val)


def format_welcome(cfg: SwingRuntimeConfig) -> str:
    mode_label = '全自動交易' if cfg.execution_mode == 'full_auto' else '半人工操作'
    return (
        'GabFin AI 模擬交易主控台已連線\n'
        f'執行模式：{mode_label}\n'
        f'AI 風格：{cfg.preset.label_zh}（單筆風險 {cfg.preset.per_trade_risk * 100:.2f}% / 日虧熔斷 {cfg.preset.daily_loss * 100:.1f}%）\n\n'
        '可直接點選下方按鈕操作，或：\n'
        '- 直接輸入美股代號（例：NVDA）秒查即時快照\n'
        '- 輸入 /why NVDA 查看盤前 0–10 評分卡與裁決理由\n'
        '- 直接輸入中文問題呼叫唯讀 AI 助手\n'
        '- 使用 /help 查看完整指令清單'
    )


def format_account_card(
    view: Mapping[str, Any],
    cfg: SwingRuntimeConfig,
    risk_basis: Mapping[str, Any] | None = None,
    portfolio_risk: Mapping[str, Any] | None = None,
) -> str:
    broker_wrap = view.get('broker_observation') if isinstance(view.get('broker_observation'), Mapping) else {}
    broker_obs = broker_wrap.get('observation') if isinstance(broker_wrap.get('observation'), Mapping) else None
    exec_acct = view.get('account') if isinstance(view.get('account'), Mapping) else None
    acct = exec_acct or (broker_obs.get('account') if isinstance(broker_obs, Mapping) else None) or {}

    controls_connected = bool(view.get('controls_connected'))
    paused = bool(view.get('paused', True))
    quality = str(broker_wrap.get('quality') or view.get('quality') or 'unavailable')
    as_of = (broker_obs.get('as_of') if isinstance(broker_obs, Mapping) else None) or view.get('as_of') or '未知'
    positions = (
        view.get('positions') if exec_acct is not None
        else (broker_obs.get('positions') if isinstance(broker_obs, Mapping) else [])
    ) or []
    orders = (
        view.get('orders') if exec_acct is not None
        else (broker_obs.get('orders') if isinstance(broker_obs, Mapping) else [])
    ) or []

    mode_text = '全自動交易' if cfg.execution_mode == 'full_auto' else '半人工操作'
    exec_state = ('暫停新單' if paused else '自動運行中') if controls_connected else '執行器未連線（僅唯讀監看）'

    lines = [
        '【Alpaca Paper 帳戶與持倉】',
        f'執行器狀態：{exec_state} | 模式：{mode_text}',
        f'觀測品質：{quality} | 時間：{str(as_of)[:19]}Z',
        f'總權益：{_money(acct.get("equity"))}',
        f'現金：{_money(acct.get("cash"))} | 購買力：{_money(acct.get("buying_power"))}',
    ]
    if portfolio_risk:
        top_sec = portfolio_risk.get('top_sector')
        if isinstance(top_sec, Mapping):
            lines.append(
                f'最高板塊佔比：{top_sec.get("sector")} {top_sec.get("count")} 檔 · '
                f'{top_sec.get("weight_pct")}%（純風險顯示不擋單）'
            )
        lines.append(
            f'組合總止損風險：{portfolio_risk.get("total_open_risk_pct", "0.00")}% / '
            f'{portfolio_risk.get("max_total_open_risk_pct", "4.50")}%'
            f'（${portfolio_risk.get("total_open_risk_usd", "0.00")}）'
        )
    if risk_basis and risk_basis.get('status') in ('ok', 'stale_day'):
        hwm = risk_basis.get('high_water')
        ds = risk_basis.get('day_start')
        halted = risk_basis.get('halted')
        lines.append(
            f'風控基準（{risk_basis.get("day")}）：日初 {_money(ds)} | 高水位 {_money(hwm)}'
            + (' | [已熔斷]' if halted else '')
        )

    lines.append(f'\n持倉明細（共 {len(positions)} 檔）：')
    if not positions:
        lines.append('- 目前空倉（平盤）')
    else:
        for pos in positions[:12]:
            sym = pos.get('symbol') or pos.get('instrument_id') or 'UNKNOWN'
            qty = pos.get('quantity') or pos.get('qty') or '0'
            mv = _money(pos.get('market_value'))
            mapping = '（外部手動）' if pos.get('mapping') == 'unmapped' else ''
            lines.append(f'- {sym}: {qty} 股 | 市值 {mv}{mapping}')

    lines.append(f'\n活躍委託：{len(orders)} 筆')
    for o in orders[:5]:
        lines.append(f"- {o.get('symbol') or o.get('instrument')} {o.get('side')} 餘量 {o.get('remaining_quantity') or o.get('quantity')} ({o.get('status')})")

    mismatches = view.get('mismatches') or []
    if mismatches and controls_connected:
        lines.append(f'\n對帳警示：{", ".join(str(m) for m in mismatches)}')
    return '\n'.join(lines)


def format_stock_card(snap: Mapping[str, Any]) -> str:
    sym = str(snap.get('symbol') or 'UNKNOWN').upper()
    lens = str(snap.get('lens') or 'jlaw_vcp')
    quote = snap.get('quote') if isinstance(snap.get('quote'), Mapping) else None
    ps = snap.get('price_summary') if isinstance(snap.get('price_summary'), Mapping) else None
    ca = snap.get('chart_analysis') if isinstance(snap.get('chart_analysis'), Mapping) else None
    earnings = snap.get('earnings') if isinstance(snap.get('earnings'), Mapping) else None
    news = snap.get('recent_news') if isinstance(snap.get('recent_news'), Sequence) else []

    lines = [f'【個股快照：{sym}】（視角：{lens}）']
    if quote:
        last_px = quote.get('last') or quote.get('price') or quote.get('close')
        bid = quote.get('bid')
        ask = quote.get('ask')
        src = quote.get('source') or 'massive'
        ent = quote.get('entitlements') if isinstance(quote.get('entitlements'), Mapping) else {}
        ent_status = ent.get('status') or quote.get('quality') or 'unknown'
        q_line = f'最新報價：{_money(last_px)}'
        if bid is not None and ask is not None:
            q_line += f' (Bid {_round_num(bid, 3)} / Ask {_round_num(ask, 3)})'
        lines.append(q_line)
        lines.append(f'來源：{src} | 狀態：{ent_status} | 時間：{str(quote.get("event_at") or snap.get("as_of"))[:19]}Z')
    elif ps:
        latest = ps.get('latest_bar') or {}
        lines.append(f'最新收盤（{ps.get("cutoff_day")}）：{_money(latest.get("close"))}（無盤中即時報價）')
    else:
        lines.append('報價：暫無可用資料')

    if ps:
        lines.append(
            f'日漲跌：{_pct_str(ps.get("daily_change_pct"))} | '
            f'52週高：{_money(ps.get("high_52w"))}（距高 {_pct_str(ps.get("pct_from_52w_high"))}）'
        )

    if ca:
        active = ca.get('active_structure') if isinstance(ca.get('active_structure'), Mapping) else {}
        stage2 = active.get('stage2_score') or active.get('stage2_points')
        ind = ca.get('latest_indicators') if isinstance(ca.get('latest_indicators'), Mapping) else {}
        ma_parts = []
        for k, label in (('ema10', 'EMA10'), ('ema21', 'EMA21'), ('sma50', 'SMA50'), ('sma200', 'SMA200')):
            if ind.get(k) is not None:
                ma_parts.append(f'{label} {_round_num(ind[k], 3)}')
        if stage2 is not None:
            lines.append(f'趨勢結構：Stage-2 {stage2}')
        if ma_parts:
            lines.append('均線：' + ' | '.join(ma_parts))
        avwap = ca.get('anchored_vwap')
        if isinstance(avwap, Mapping) and avwap.get('value') is not None:
            lines.append(f'Anchored VWAP：{_round_num(avwap.get("value"), 3)}')
        poc = ca.get('volume_profile_poc_60d')
        if isinstance(poc, Mapping) and poc.get('price_low') is not None:
            lines.append(
                f'60D 籌碼密集區 POC：{_round_num(poc.get("price_low"), 3)} - {_round_num(poc.get("price_high"), 3)}'
            )

    if earnings:
        notice = earnings.get('notice') or f'下次財報日：{earnings.get("next_date") or "未知"}'
        lines.append(f'財報：{notice}')

    if news:
        lines.append('\n最新新聞：')
        for item in news[:3]:
            pub = item.get('publisher') or ''
            title = item.get('title') or ''
            lines.append(f'- [{pub}] {title[:90]}')

    missing = snap.get('missing_sources') or []
    if missing:
        lines.append(f'\n缺資料項目：{", ".join(str(m) for m in missing)}')
    return '\n'.join(lines)


def format_radar_card(radar: Mapping[str, Any]) -> str:
    regime = radar.get('market_regime') if isinstance(radar.get('market_regime'), Mapping) else {}
    shield = radar.get('event_shield') if isinstance(radar.get('event_shield'), Mapping) else {}
    plans = radar.get('top_battle_plans') if isinstance(radar.get('top_battle_plans'), Sequence) else []

    lines = [
        f'【今日盤前雷達】（資料截至 {radar.get("as_of")}）',
        f'大盤環境：{regime.get("regime", "unknown")} | 建議曝險上限：{regime.get("exposure_cap_pct", 0)}%',
        f'事件護盾：{shield.get("status", "unknown")} ({shield.get("reason", "")})',
    ]
    if shield.get('next_event_date'):
        lines.append(f'下個重大事件：{shield.get("next_event_kind")} 於 {shield.get("next_event_date")}（距 {shield.get("trading_days_away")} 交易日）')

    lines.append('\nTop 3 波段候選：')
    if not plans:
        lines.append('- 今日無符合條件的波段候選')
    else:
        for p in plans[:3]:
            hazards = ', '.join(p.get('hazards') or [])
            hazard_note = f' | 風險：{hazards}' if hazards else ''
            lines.append(
                f"{p.get('rank')}. {p.get('symbol')}（評分 {p.get('composite_score')}/100 | {p.get('setup_style')}）\n"
                f"   收盤 {_money(p.get('close'))} | 停損 {_money(p.get('structural_stop'))} | "
                f"2R {_money(p.get('target_2r'))} | 建議 {p.get('suggested_shares')} 股{hazard_note}"
            )
    return '\n'.join(lines)


def format_ai_control_card(cfg: SwingRuntimeConfig) -> str:
    p = cfg.preset
    mode_label = '全自動交易' if cfg.execution_mode == 'full_auto' else '半人工操作'
    weak_map = {'halt': '大盤偏弱暫停新單', 'half_size': '大盤偏弱縮減半倉', 'allow': '維持正常開倉'}
    active = [STRATEGY_LABELS_ZH.get(s, s) for s in cfg.active_strategy_ids()]
    score_desc = '停用 LLM（純客觀 7.0 折算）' if not p.use_ai_gate else f'>= {p.min_score_10}/10（半倉 >= {p.reduce_floor_10}/10）'
    return (
        '【AI 交易控制台】\n'
        f'執行模式：{mode_label}\n'
        f'AI 風格：{p.label_zh}（綜合評分門檻：{score_desc}）\n'
        f'風控參數：單筆風險 {p.per_trade_risk * 100:.2f}% | 組合總風險上限 {p.max_total_open_risk * 100:.1f}% | 日虧熔斷 {p.daily_loss * 100:.1f}%\n'
        f'倉位上限：單股 {p.max_single_position * 100:.0f}% | 最多 {p.max_positions} 檔 | 總槓桿 {p.gross_leverage}x（板塊佔比純顯示不擋單）\n'
        f'弱勢大盤規則：{weak_map.get(p.weak_market_action, p.weak_market_action)}\n'
        f'已啟用策略：{", ".join(active) if active else "無（暫不開新倉）"}\n'
        f'最後更新：{cfg.updated_at[:19]}Z（來源：{cfg.updated_by}）\n\n'
        '註：切換風格或開關策略只影響未來新進場，既有持倉保護不中斷。'
    )


def format_why_card(symbol: str, proposal: Mapping[str, Any] | None) -> str:
    sym = symbol.strip().upper()
    if not proposal:
        return (
            f'【盤前評分卡查詢：{sym}】\n'
            '目前沒有該標的的盤前審查紀錄。\n'
            '原因可能為：當日未進入流動性前 200 檔、未命中任何啟用策略，或尚未執行盤前掃描。'
        )
    sc = proposal.get('scorecard') if isinstance(proposal.get('scorecard'), Mapping) else {}
    total_s = proposal.get('total_score_10')
    score_line = f'{total_s} / 10.0' if total_s is not None else '規則直擋（無需 AI 打分）'
    lines = [
        f'【盤前評分卡：{sym}（{proposal.get("trading_day")}）】',
        f'命中策略：{proposal.get("strategy_label_zh") or proposal.get("strategy")} | 板塊：{proposal.get("sector")}',
        f'綜合評分：{score_line} | 裁決：{proposal.get("verdict_label_zh")}',
        f'執行狀態：{proposal.get("status_detail_zh")}',
        f'觸發買價：${proposal.get("entry_price")}（追價上限 ${proposal.get("max_chase_price")}） | 硬停損：${proposal.get("stop_price")}',
    ]
    shares = int(proposal.get('suggested_shares') or 0)
    if shares > 0:
        lines.append(
            f'預計買入：{_money(proposal.get("notional_usd"))}（{shares} 股） | 觸及止損最多虧 {_money(proposal.get("max_loss_usd"))}'
        )
    blocks = sc.get('blocks') if isinstance(sc.get('blocks'), Sequence) else []
    if blocks:
        lines.append('\n分項證據評分：')
        for b in blocks:
            if isinstance(b, Mapping):
                lines.append(f'- {b.get("label_zh")} [{b.get("score")}/{b.get("max_score")}]：{b.get("summary_zh")}')
    return '\n'.join(lines)


def format_journal_card(summary: Mapping[str, Any], *, days: int = 7) -> str:
    if summary.get('status') == 'empty':
        return (
            f'【交易日誌（近 {days} 日）】\n'
            '目前尚無自動交易紀錄。\n'
            '啟動波段執行器後，每筆進出場、AI 審核與攔截紀錄都會自動入帳並即時推播。'
        )
    lines = [
        f'【交易日誌（近 {days} 日彙總）】',
        f'持倉中：{summary.get("open_count", 0)} 筆 | 已平倉：{summary.get("closed_count", 0)} 筆（勝 {summary.get("wins", 0)} / 負 {summary.get("losses", 0)}）',
        f'勝率：{summary.get("win_rate_pct") or "N/A"}% | 累計淨損益：{_money(summary.get("total_pnl"))}',
        f'平均 R 倍數：{summary.get("avg_r") or "N/A"}R | Profit Factor：{summary.get("profit_factor") or "N/A"}',
        f'AI 委員會攔截（VETO）：{summary.get("ai_vetoed_count", 0)} 筆',
    ]
    daily = summary.get('daily_rows') or []
    if daily:
        lines.append('\n近期每日結算：')
        for row in daily[:5]:
            spy = f' (SPY {row["spy_return_pct"]}%)' if row.get('spy_return_pct') is not None else ''
            lines.append(
                f"- {row['trading_day']}: {row['day_pnl']} ({row['day_return_pct']}%){spy} | 開 {row['trades_opened']} / 平 {row['trades_closed']} / 攔 {row['ai_vetoed']}"
            )
    trades = summary.get('recent_trades') or []
    if trades:
        lines.append('\n最新 5 筆紀錄：')
        for t in trades[:5]:
            score = f'AI:{t["ai_score"]}' if t.get('ai_score') is not None else t.get('ai_verdict')
            if t.get('status') == 'closed':
                lines.append(
                    f"- {t['symbol']} [{t['strategy']}] {score} | 損益 {t.get('realized_pnl')} ({t.get('r_multiple')}R) | {t.get('exit_reason')}"
                )
            elif t.get('status') == 'vetoed':
                lines.append(f"- {t['symbol']} [{t['strategy']}] AI 攔截 ({score})：{str(t.get('ai_reason') or '')[:60]}")
            else:
                lines.append(f"- {t['symbol']} [{t['strategy']}] {score} | 持倉中 {t.get('qty')} 股 @ {t.get('entry_price')} (止損 {t.get('stop_price')})")
    return '\n'.join(lines)


def format_health_card(doc: Mapping[str, Any]) -> str:
    lines = [
        '【系統健康巡檢（gabfin doctor）】',
        f'整體狀態：{doc.get("state")} | 允許進場：{doc.get("entry_allowed")}',
        f'巡檢時間：{str(doc.get("as_of") or "")[:19]}Z',
    ]
    comps = doc.get('components') if isinstance(doc.get('components'), Mapping) else {}
    for name, info in comps.items():
        if isinstance(info, Mapping):
            lines.append(f'- {name}: {info.get("state")} ({info.get("reason")})')
    return '\n'.join(lines)


def format_budget_card(info: Mapping[str, Any]) -> str:
    if not info.get('configured'):
        return f'【LLM 月預算】\n尚未啟用預算設定（{info.get("reason", "not_configured")}）'
    return (
        '【LLM 月預算狀態】\n'
        f'計費週期：{info.get("period")}\n'
        f'月上限：{info.get("currency")} {info.get("cap")}\n'
        f'已結算花費：{info.get("currency")} {info.get("settled")}\n'
        f'進行中預留：{info.get("currency")} {info.get("reserved")}\n'
        f'剩餘可用：{info.get("currency")} {info.get("remaining")}'
    )


def format_research_brief(symbol: str, job_id: str, record: Mapping[str, Any]) -> str:
    status = record.get('status')
    if status != 'completed':
        return f'【深度 AI 研究：{symbol}】\n狀態：{status}\n任務編號：{job_id[:8]}\n原因：{record.get("error") or "未知"}'
    result = record.get('result') if isinstance(record.get('result'), Mapping) else {}
    reports = result.get('reports') if isinstance(result.get('reports'), Mapping) else {}
    synth = reports.get('synthesizer') if isinstance(reports.get('synthesizer'), Mapping) else None
    if synth:
        verdict = synth.get('verdict') or synth.get('action') or 'N/A'
        summary = synth.get('executive_summary') or synth.get('summary') or synth.get('thesis') or ''
        risks = synth.get('key_risks') or synth.get('counter_evidence') or []
        lines = [
            f'【深度 AI 研究簡報：{symbol}】',
            f'Chief Trader 結論：{verdict}',
            f'摘要：{str(summary)[:600]}',
        ]
        if isinstance(risks, Sequence) and not isinstance(risks, str) and risks:
            lines.append('主要風險：')
            for r in risks[:3]:
                lines.append(f'- {str(r)[:120]}')
        lines.append(f'\n任務編號：{job_id[:8]}（完整報告已同步至桌面研究中心）')
        return '\n'.join(lines)
    return f'【深度 AI 研究完成：{symbol}】\n任務編號：{job_id[:8]}（請至桌面研究中心查閱完整四角色報告）'


def chunk_message(text: str, *, limit: int = 3900) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind('\n', 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip('\n')
    if remaining:
        chunks.append(remaining)
    return chunks

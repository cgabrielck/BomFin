"""Build the offline cockpit demo from local, finalized market observations."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from http.client import HTTPException
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

# This standalone reader should not create bytecode in application directories.
sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'services'))

from exchange_calendars import get_calendar

from gabfin.api.strategies import StrategyLab
from gabfin.indicators.inputs import PriceBar
from gabfin.indicators.macd import MovingAverageConvergenceDivergence
from gabfin.indicators.momentum import RelativeStrengthIndex, StochasticOscillator
from gabfin.indicators.swing import SwingBar, SwingIndicatorEngine
from gabfin.indicators.volatility import BollingerBands
from gabfin.market.session import NEW_YORK
from gabfin.storage.manifest import read_manifest
from gabfin.storage.tape import read_rows
from gabfin.strategies.chart_annotations import build_chart_annotations
from gabfin.strategies.swing_strategies import decide_entry, seed_swing_strategy_points


D = Decimal
CUTOFF = datetime(2026, 12, 5, tzinfo=timezone.utc)
CUTOFF_DAY = CUTOFF.astimezone(NEW_YORK).date()
TICKERS = ('MU', 'LLY', 'NVDA')
WINDOW = 90
RULE_FILES = (
    'jlaw-vcp-cards.json', 'multi-trader-swing-cards.json',
    'us-price-action-trap-avwap-cards.json',
)
# Card ID, default selection, related chart bubbles, related indicators.
RULES = (
    ('jlaw.stage2.trend-template', True, ('vcp_rs', 'ma'), ('sma50', 'sma150', 'sma200', 'rs_line')),
    ('jlaw.vcp.contraction-pivot', True, ('vcp_rs', 'sr'), ('ema21',)),
    ('jlaw.entry.anti-chase-2pct', True, ('trade_plan', 'sr'), ()),
    ('jlaw.risk.8pct-hard-stop', True, ('trade_plan', 'sr'), ()),
    ('jlaw.risk.expectancy-2r', False, ('trade_plan', 'vpfr'), ()),
    ('jlaw.risk.progressive-exposure', True, ('trade_plan', 'ai'), ()),
    ('jlaw.regime.bear-sit-out', False, ('ai', 'ma'), ('sma200',)),
    ('jlaw.meta.ma-zone-layered-stop', False, ('ma', 'trade_plan'), ('ema10', 'ema21', 'sma50')),
    ('minervini.vcp.failure-reset-dryup', False, ('vcp_rs', 'sr'), ('ema21', 'sma50')),
    ('qullamaggie.flag.20ma-tight-breakout', False, ('vcp_rs', 'ma'), ('ema10', 'ema21', 'bollinger')),
    ('traderlion.leadership.rs-line-accumulation', False, ('vcp_rs',), ('rs_line', 'sma50')),
    ('uspa.avwap.institutional-cost', True, ('avwap_flow', 'sr'), ()),
    ('uspa.orderflow.daily-proxy', False, ('avwap_flow', 'vpfr'), ()),
    ('uspa.trap.failed-breakdown-bear-trap', False, ('sr', 'avwap_flow'), ('sma50',)),
)
AUTHOR_LABELS = {
    'jlaw': 'JLaw', 'mark-minervini': 'Mark Minervini', 'qullamaggie': 'Qullamaggie',
    'traderlion': 'TraderLion', 'alphatrends': 'Brian Shannon／AlphaTrends',
    'us-price-action': '美股價格行為',
}
SWING_FIELDS = {
    'ema10': 'ema_10', 'ema21': 'ema_21', 'sma50': 'sma_50', 'sma150': 'sma_150',
    'sma200': 'sma_200', 'avwap': 'anchored_vwap', 'avwap_anchor_day': 'avwap_anchor_day',
    'rs_line': 'rs_line', 'rs_blue_dot': 'rs_blue_dot', 'pocket_pivot': 'pocket_pivot',
    'undercut_and_rally': 'undercut_and_rally', 'undercut_reclaim_level': 'undercut_reclaim_level',
    'vol_ratio_50': 'volume_ratio_50', 'up_down_volume_ratio': 'up_down_volume_ratio',
    'close_location_value': 'close_location_value', 'rs_vs_spy': 'relative_strength_spy',
    'atr14': 'atr_14',
}
INDICATORS = (
    ('ema10', 'EMA 10', ('ema10',)), ('ema21', 'EMA 21', ('ema21',)),
    ('sma50', 'SMA 50', ('sma50',)), ('sma150', 'SMA 150', ('sma150',)),
    ('sma200', 'SMA 200', ('sma200',)),
    ('bollinger', '布林通道 20／2σ', ('bb_upper', 'bb_middle', 'bb_lower')),
    ('rs_line', '相對強度線（對 SPY）', ('rs_line',)),
    ('avwap', '錨定 VWAP（日線）', ('avwap',)),
    ('rsi14', 'RSI 14', ('rsi14',)),
    ('macd', 'MACD 12／26／9', ('macd', 'macd_signal', 'macd_histogram')),
    ('stochastic', '隨機指標 14／3', ('stochastic_k', 'stochastic_d')),
)
STATUS_LABELS = {'pass': '通過', 'fail': '未達標', 'warn': '警示'}


def read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def json_value(value):
    if isinstance(value, D):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f'Unsupported JSON value: {type(value).__name__}')


def fmt(value, suffix=''):
    return '無資料' if value is None else f'{D(str(value)):,.2f}{suffix}'


def percent(value):
    return fmt(value * 100 if value is not None else None, '%')


def pct_change(price, reference):
    return 100 * (price / reference - 1)


def sma(bars, count):
    if len(bars) < count:
        raise ValueError(f'需要 {count} 根日線')
    return sum(bar.close for bar in bars[-count:]) / count


def cutoff_bars(symbol, bars):
    if not bars or bars[-1].day != CUTOFF_DAY or any(bar.day > CUTOFF_DAY for bar in bars):
        raise ValueError(f'{symbol} 缺少截止日的已收盤日線')
    return bars


def read_mu(repo):
    root = repo / 'runtime/research-tape'
    directory = root / 'equity/MU/1day'
    manifest = read_manifest(directory / 'manifest.json')
    series = manifest.series
    if (series.symbol != 'MU' or not series.complete
            or series.adjustment not in ('adjusted', 'raw', 'unadjusted')
            or any((root / part.path).resolve().parent != directory.resolve()
                   for part in manifest.partitions)):
        raise ValueError('Invalid MU tape manifest')
    scale = 'split_adjusted' if series.adjustment == 'adjusted' else 'raw'
    rows = read_rows(root, series, end=CUTOFF - timedelta(microseconds=1),
                     manifest=manifest, apply_retention=False)
    return tuple(
        SwingBar(day, row['open'], row['high'], row['low'], row['close'], row['volume'], scale)
        for row in rows
        if (day := row['event_at'].astimezone(NEW_YORK).date()) <= CUTOFF_DAY
    )


def market_breadth(tapes):
    constituents = []
    for symbol, tape in tapes.items():
        bars = cutoff_bars(symbol, tape.bars)
        average = sma(bars, 50)
        constituents.append({
            'symbol': symbol, 'close': bars[-1].close, 'sma50': average,
            'above_sma50': bars[-1].close > average,
        })
    total = len(constituents)
    if total != 18:
        raise ValueError(f'應有 18 個廣度樣本，實際為 {total} 個')
    count = sum(row['above_sma50'] for row in constituents)
    breadth_pct = D(100) * count / total
    if breadth_pct > 70:
        tier, multiplier = 1, D('1')
    elif breadth_pct >= 45:
        tier, multiplier = 2, D('.5')
    elif breadth_pct >= 30:
        tier, multiplier = 3, D('.25')
    else:
        tier, multiplier = 4, D('0')
    result = {
        'day': CUTOFF_DAY, 'universe_size': total, 'above_sma50_count': count,
        'breadth_pct': breadth_pct, 'tier': tier, 'exposure_cap_pct': multiplier * 100,
        'risk_multiplier': multiplier, 'constituents': constituents,
    }
    for symbol, period in (('SPY', 200), ('IWM', 50)):
        bars = tapes[symbol].bars
        average = sma(bars, period)
        close = bars[-1].close
        result[symbol.lower()] = {
            'close': close, f'sma{period}': average, 'above_sma': close > average,
            'pct_from_sma': pct_change(close, average),
        }
    return result


def sqlite_readonly(path):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def read_account(repo):
    with sqlite_readonly(repo / 'runtime/desktop.sqlite') as db:
        row = db.execute(
            'SELECT payload, updated_at, quality FROM account_reader_state ORDER BY rowid DESC LIMIT 1'
        ).fetchone()
    if row is None:
        raise ValueError('本機沒有帳戶快照')
    snapshot = json.loads(row['payload'])
    account = snapshot['account']
    equity = D(account['equity'])
    positions = []
    for position in snapshot['positions']:
        market_value = D(position['market_value'])
        positions.append({
            'symbol': position['symbol'], 'quantity': D(position['quantity']),
            'market_value': market_value, 'weight_pct': 100 * market_value / equity if equity > 0 else None,
        })
    policy = read_json(repo / 'config/paper-policy.json')
    return {
        'source': snapshot['source'], 'as_of': snapshot['as_of'], 'updated_at': row['updated_at'],
        'after_market_cutoff': datetime.fromisoformat(snapshot['as_of']) >= CUTOFF,
        'quality': row['quality'], 'complete': snapshot['complete'], 'atomic': snapshot['atomic'],
        'currency': account['currency'], 'equity': equity, 'cash': D(account['cash']),
        'buying_power': D(account['buying_power']), 'positions': positions,
        'position_count': len(positions), 'max_weight_pct': D(snapshot['max_weight']) * 100,
        'gross_exposure_pct': (100 * sum(abs(p['market_value']) for p in positions) / equity
                               if equity > 0 and snapshot['complete'] else None),
        'risk_bounds': policy['risk_bounds'], 'policy_status': policy['status'],
        'policy_version': policy['version'], 'execution_authority': 'none',
    }


def read_names(repo):
    with sqlite_readonly(repo / 'runtime/instruments.sqlite') as db:
        return {
            row['symbol']: payload['name']
            for row in db.execute('SELECT symbol, payload FROM research_instruments')
            if (payload := json.loads(row['payload'])).get('name')
        }


def read_mu_research(repo):
    evidence = {}
    with sqlite_readonly(repo / 'runtime/research.sqlite') as db:
        rows = db.execute("""
            SELECT j.job_id, j.snapshot_id, j.result, s.as_of, s.evidence_ids
            FROM research_jobs AS j JOIN research_snapshots AS s USING (snapshot_id)
            WHERE j.job_id LIKE '9229ef90%' AND j.result IS NOT NULL
            ORDER BY j.updated_at DESC, j.job_id
        """)
        for row in rows:
            valid_ids = set(json.loads(row['evidence_ids']))
            reports = json.loads(row['result']).get('reports', {})
            for role, label in (('technical', '技術'), ('portfolio', '組合')):
                report = reports.get(role) or {}
                for item in (*report.get('findings', []), *report.get('counter_evidence', [])):
                    eid = item.get('evidence_id')
                    if eid not in valid_ids:
                        continue
                    key = f'mu_research_{eid}'
                    card = evidence.setdefault(key, {
                        'title': f'MU 本機研究／{label}', 'source': 'runtime/research.sqlite',
                        'as_of': row['as_of'], 'after_market_cutoff': datetime.fromisoformat(row['as_of']) >= CUTOFF,
                        'job_id': row['job_id'], 'snapshot_id': row['snapshot_id'],
                        'evidence_id': eid, 'role': role, 'excerpts': [],
                        'detail': f"獨立研究快照 {row['as_of']} 的原始{label}觀察。",
                    })
                    if item['text'] not in card['excerpts']:
                        card['excerpts'].append(item['text'])
    return evidence


def rule_catalog(repo):
    directory = repo / 'docs/knowledge/traders/rule-cards'
    cards = {
        card['card_id']: card
        for name in RULE_FILES if (directory / name).is_file()
        for card in read_json(directory / name)
    }
    catalog = []
    for card_id, default, bubbles, indicators in RULES:
        if card_id not in cards:
            continue
        card = cards[card_id]
        urls, videos = card.get('source_urls') or [], card.get('source_video_ids') or []
        catalog.append({
            **{key: card[key] for key in ('card_id', 'title', 'youtuber', 'category', 'summary', 'trigger_tags')},
            'youtuber_label': AUTHOR_LABELS.get(card['youtuber'], card['youtuber']),
            'source_url': urls[0] if urls else f'https://www.youtube.com/watch?v={videos[0]}' if videos else None,
            'default_selected': default, 'recommended_bubbles': bubbles,
            'recommended_indicators': indicators, 'verification_status': card.get('verification_status'),
        })
    return catalog


def chart_rows(bars, points):
    bollinger, rsi = BollingerBands(20, D(2)), RelativeStrengthIndex(14)
    macd, stochastic = MovingAverageConvergenceDivergence(), StochasticOscillator(14, 3)
    rows = []
    for bar, point in zip(bars, points, strict=True):
        price_bar = PriceBar(datetime.combine(bar.day, time(21), tzinfo=timezone.utc),
                             bar.open, bar.high, bar.low, bar.close, bar.volume)
        lower, middle, upper = bollinger.update(bar.close) or (None, None, None)
        rsi.update(price_bar)
        line, signal, histogram = macd.update(bar.close)
        stochastic.update(price_bar)
        rows.append({
            'day': bar.day, 'open': bar.open, 'high': bar.high, 'low': bar.low, 'close': bar.close,
            'volume': bar.volume, **{key: getattr(point, attr) for key, attr in SWING_FIELDS.items()},
            'bb_lower': lower, 'bb_middle': middle, 'bb_upper': upper,
            'bb_percent_b': bollinger.percent_b(bar.close), 'rsi14': rsi.value,
            'macd': line, 'macd_signal': signal, 'macd_histogram': histogram,
            'stochastic_k': stochastic.k, 'stochastic_d': stochastic.d,
        })
    return rows[-WINDOW:]


def rolling_volume_profile(bars, count=40):
    """Distribute each daily volume equally across intersected bins."""
    window = bars[-60:]
    if len(window) != 60 or any(bar.volume is None for bar in window):
        raise ValueError('成交量分布需要 60 根具成交量的日線')
    low, high = min(b.low for b in window), max(b.high for b in window)
    width = (high - low) / count
    edges = [low + width * index for index in range(count)] + [high]
    volumes = [D(0)] * count

    def bin_at(price):
        return min(count - 1, int((price - low) / width)) if width else 0

    for bar in window:
        if bar.high == bar.low:
            typical_price = (bar.high + bar.low + bar.close) / 3
            volumes[bin_at(typical_price)] += bar.volume
            continue
        active = [i for i in range(count) if bar.low < edges[i + 1] and bar.high > edges[i]]
        share = bar.volume / len(active)
        for i in active[:-1]:
            volumes[i] += share
        volumes[active[-1]] += bar.volume - share * (len(active) - 1)

    total = sum(bar.volume for bar in window)
    mean = total / count
    bins = [
        {
            'low': left, 'high': right, 'price': (left + right) / 2, 'volume': volume,
            'is_hvn': total > 0 and volume >= D('1.35') * mean,
            'is_lvn': total > 0 and volume < D('.65') * mean,
        }
        for left, right, volume in zip(edges[:-1], edges[1:], volumes, strict=True)
    ]
    close = bars[-1].close
    return {
        'start_day': window[0].day, 'end_day': window[-1].day, 'window_sessions': len(window),
        'bin_count': count, 'method': 'equal_volume_per_intersected_bin',
        'low': low, 'high': high, 'total_volume': total, 'mean_vol': mean, 'bins': bins,
        'poc_price': max(bins, key=lambda item: item['volume'])['price'] if total > 0 else None,
        'nearest_hvn_above': min((b['price'] for b in bins if b['is_hvn'] and b['price'] > close), default=None),
        'nearest_hvn_below': max((b['price'] for b in bins if b['is_hvn'] and b['price'] < close), default=None),
        'in_lvn_vacuum': bins[bin_at(close)]['is_lvn'],
    }


def prior_volume(bars, period):
    values = [bar.volume for bar in bars[-period - 1:-1]]
    return sum(values) / period if len(values) == period and None not in values else None


def close_volume_ratio(bar, baseline):
    return bar.volume / baseline if baseline and bar.volume is not None else None


def latest_failed_breakout(bars, points):
    """Find the latest 10-day pivot cross that closed back below within 3 bars."""
    for i in range(len(bars) - 2, max(21, len(bars) - 61), -1):
        channel = points[i].channel(10)
        if channel is None or not bars[i - 1].close <= channel.high < bars[i].close:
            continue
        failure = next((b for b in bars[i + 1:i + 4] if b.close < channel.high), None)
        if failure:
            floor = min(b.low for b in bars[i - 20:i])
            return {
                'breakout_day': bars[i].day, 'failure_day': failure.day, 'pivot': channel.high,
                'floor': floor, 'floor_intact': all(b.low >= floor for b in bars[i:]),
            }
    return None


def trade_levels(bars, points, prior_high):
    last, point = bars[-1], points[-1]
    pivot = point.channel(10).high
    entry = max(last.close, pivot)
    confirmed_lows = [
        p for p in point.vcp_tightness.pivots if p.kind == 'low' and p.price < last.close
    ]
    support = max(confirmed_lows, key=lambda p: (p.price_day, p.price), default=None)
    stop = support.price if support else None
    risk = entry - stop if stop is not None else None
    reward = (prior_high - entry) / risk if risk and prior_high > entry else None
    return {
        'pivot': pivot, 'entry_reference': entry, 'anti_chase_limit_2pct': pivot * D('1.02'),
        'extension_pct': pct_change(last.close, pivot), 'structural_stop': stop,
        'structural_stop_day': support.price_day if support else None,
        'risk_pct': 100 * risk / entry if risk is not None else None,
        'prior_252_session_high': prior_high, 'reward_to_risk': reward,
    }


def evaluate_rules(catalog, bars, points, latest, structure, levels, breadth, account, flag):
    last, point = bars[-1], points[-1]
    close = last.close
    stage = structure['stage2']
    vcp = structure['vcp']
    prior = point.previous_vcp
    depths = [leg.depth for leg in prior.legs[-3:]] if prior is not None else []
    stage_score = f"{stage['points']}/{len(stage['checks'])}"
    vol20 = close_volume_ratio(last, prior_volume(bars, 20))
    vol30 = close_volume_ratio(last, prior_volume(bars, 30))
    rs = point.relative_strength_spy
    floor = levels['structural_stop']
    risk_pct, reward = levels['risk_pct'], levels['reward_to_risk']
    pivot = levels['pivot']
    extension = levels['extension_pct']
    zone_low = min(point.ema_21, latest['bb_middle'])
    zone_high = max(point.ema_21, latest['bb_middle'])
    sma20_gap = pct_change(close, latest['bb_middle'])
    sma20_rising = latest['bb_middle'] > sma(bars[:-1], 20)
    ants = sum(a.close < b.close for a, b in zip(bars[-16:-1], bars[-15:], strict=True))
    high_distance = -pct_change(close, max(b.high for b in bars[-252:]))
    avwap = point.anchored_vwap
    avwap_gap = pct_change(close, avwap) if avwap is not None else None
    volume_ratio, clv = point.up_down_volume_ratio, point.close_location_value
    last_trap = next((p for p in reversed(points[-3:]) if p.undercut_and_rally), None)
    position = next((p for p in account['positions'] if p['symbol'] == structure['symbol']), None)
    gross = account['gross_exposure_pct']
    cap = breadth['exposure_cap_pct']
    failed_breakout = latest_failed_breakout(bars, points)
    tight_ratio = point.vcp_tightness.range_ratio
    current_vol = point.volume_ratio_50

    results = {}

    def add(card_id, status, metric, detail, evidence_key):
        results[card_id] = {
            'status': status, 'status_label': STATUS_LABELS[status], 'metric': metric,
            'detail': detail, 'evidence_key': evidence_key,
        }

    add('jlaw.stage2.trend-template', 'pass' if stage['pass'] else 'warn'
        if None in stage['checks'].values() else 'fail', stage_score,
        f"Stage 2 通過 {stage_score} 項，收盤 {fmt(close)}，SMA50 {fmt(point.sma_50)}，對 SPY 加權相對報酬 {percent(rs)}。",
        'swing_summary')

    shape = (len(depths) >= 2 and prior.contracting_legs >= 2 and D('.20') <= depths[0] <= D('.35')
             and depths[-1] <= D('.10'))
    breakout = close > pivot and vol20 is not None and vol20 >= D('1.4')
    add('jlaw.vcp.contraction-pivot', 'pass' if shape and breakout and stage['pass'] else 'warn'
        if shape or breakout else 'fail', f"{vcp['contracting_legs']} 段／{fmt(vol20, '×')}",
        f"前一日確認回檔深度為 {'、'.join(percent(v) for v in depths) or '無資料'}，今日收盤 {fmt(close)} 對樞軸 {fmt(pivot)}，成交量為前 20 日均量 {fmt(vol20, '×')}（示範門檻 1.40×）。",
        'vcp_structure')

    add('jlaw.entry.anti-chase-2pct', 'fail' if extension > 2 else 'pass' if extension >= 0 else 'warn',
        fmt(extension, '%'),
        f"收盤較前 10 日樞軸 {fmt(pivot)} 為 {fmt(extension, '%')}，採 2% 追價上限 {fmt(levels['anti_chase_limit_2pct'])}。"
        + (' 收盤仍低於樞軸。' if extension < 0 else ''), 'trade_levels')

    add('jlaw.risk.8pct-hard-stop', 'warn' if risk_pct is None else 'pass' if risk_pct <= 8 else 'fail',
        fmt(risk_pct, '%'),
        f"參考入場 {fmt(levels['entry_reference'])} 至確認波段低點 {fmt(floor)} 的距離為 {fmt(risk_pct, '%')}，個股門檻 8%，組合高水位回撤缺資料。",
        'trade_levels')

    add('jlaw.risk.expectancy-2r', 'warn' if reward is None or reward >= 2 else 'fail',
        fmt(reward, 'R'),
        f"以前 252 日高點 {fmt(levels['prior_252_session_high'])} 為上方目標時，結構報酬風險比為 {fmt(reward, 'R')}，實際淨期望值需成交勝率、損益與成本。",
        'trade_levels')

    add('jlaw.risk.progressive-exposure',
        'warn' if gross is None else 'fail' if gross > cap else 'warn',
        f"{fmt(gross, '%')}／{fmt(cap, '%')}",
        f"廣度 Tier {breadth['tier']} 對應曝險上限 {fmt(cap, '%')}，最新帳戶總曝險 {fmt(gross, '%')}，"
        f"{structure['symbol']} 權重 {fmt(position['weight_pct'], '%') if position else '未持有'}，試倉浮盈缺資料。",
        'account_risk')

    spy, iwm = breadth['spy'], breadth['iwm']
    add('jlaw.regime.bear-sit-out', 'fail' if not spy['above_sma'] else 'pass'
        if breadth['tier'] <= 2 and iwm['above_sma'] else 'warn', f"Tier {breadth['tier']}",
        f"SPY 較 SMA200 {fmt(spy['pct_from_sma'], '%')}，IWM 較 SMA50 {fmt(iwm['pct_from_sma'], '%')}，"
        f"{breadth['above_sma50_count']}/{breadth['universe_size']} 樣本站上 SMA50。",
        'market_breadth')

    add('jlaw.meta.ma-zone-layered-stop',
        'warn' if floor is None else 'pass' if close > zone_high and floor < zone_low
        else 'fail' if close < zone_low else 'warn', f'{fmt(zone_low)}–{fmt(zone_high)}',
        f"以 SMA20 與 EMA21 作支撐區代理 {fmt(zone_low)}–{fmt(zone_high)}，收盤 {fmt(close)}，結構止損參考 {fmt(floor)}。",
        'moving_averages')

    reset = (failed_breakout is not None and failed_breakout['floor_intact'] and tight_ratio is not None
             and tight_ratio <= D('.40') and current_vol is not None and current_vol <= D('.15'))
    failure_text = (f"{failed_breakout['failure_day']} 跌回樞軸 {fmt(failed_breakout['pivot'])}，"
                    f"前底 {fmt(failed_breakout['floor'])}{'仍守住' if failed_breakout['floor_intact'] else '已跌破'}"
                    if failed_breakout else '近 60 日未確認突破後 3 根內跌回樞軸的型態')
    add('minervini.vcp.failure-reset-dryup', 'pass' if reset else 'warn'
        if failed_breakout is None else 'fail', fmt(current_vol, '×'),
        f"{failure_text}，今日量為前 50 日均量 {fmt(current_vol, '×')}，量縮門檻為 ≤0.15×。",
        'vcp_structure')

    add('qullamaggie.flag.20ma-tight-breakout',
        'pass' if flag and sma20_rising and abs(sma20_gap) <= 3 else 'warn' if flag else 'fail',
        fmt(sma20_gap, '%'),
        f"收盤距 SMA20 {fmt(sma20_gap, '%')}，SMA20 {'上揚' if sma20_rising else '未上揚'}，"
        f"GabFin 旗形放量突破檢查{'達標' if flag else '未達標'}，成交量為前 50 日均量 {fmt(current_vol, '×')}。",
        'vcp_structure')

    rs_pass = high_distance <= 25 and point.rs_blue_dot and ants >= 12 and breakout and vol30 is not None and vol30 >= 2
    add('traderlion.leadership.rs-line-accumulation', 'pass' if rs_pass else 'warn'
        if point.rs_blue_dot or ants >= 12 or rs is None else 'fail', f'{ants}/15 日',
        f"近 15 日 {ants} 日收漲，距 52 週高點 {fmt(high_distance, '%')}，今日"
        f"{'出現' if point.rs_blue_dot else '未出現'} RS 藍點，成交量為前 30 日均量 {fmt(vol30, '×')}。",
        'swing_summary')

    add('uspa.avwap.institutional-cost', 'warn' if avwap_gap is None or avwap_gap == 0 else
        'pass' if avwap_gap > 0 else 'fail', fmt(avwap_gap, '%'),
        f"錨點 {point.avwap_anchor_day or '未確認'}，日線 AVWAP {fmt(avwap)}，收盤偏離 {fmt(avwap_gap, '%')}。",
        'order_flow')

    add('uspa.orderflow.daily-proxy', 'warn' if volume_ratio is None or clv is None else
        'pass' if point.pocket_pivot and volume_ratio > 1 and clv >= D('.60') else
        'fail' if not point.pocket_pivot and volume_ratio <= 1 and clv < D('.50') else 'warn',
        fmt(volume_ratio, '×'),
        f"近 20 日漲跌量比 {fmt(volume_ratio, '×')}，收盤位置 CLV {fmt(clv)}，今日"
        f"{'出現' if point.pocket_pivot else '未出現'} Pocket Pivot，均為日線代理。",
        'order_flow')

    reclaim = last_trap.undercut_reclaim_level if last_trap else None
    add('uspa.trap.failed-breakdown-bear-trap', 'fail' if last_trap is None or close <= reclaim
        else 'pass' if avwap_gap is not None and avwap_gap > 0 else 'warn', fmt(reclaim),
        (f"{last_trap.day} 收復支撐 {fmt(reclaim)}，今日收盤 {fmt(close)}，錨定 VWAP {fmt(avwap)}。"
         if last_trap else '近 3 根日線沒有可辨識的跌破後收復支撐事件。'),
        'order_flow')

    return [
        {'card_id': card['card_id'], **results[card['card_id']],
         'highlight_bubbles': card['recommended_bubbles']}
        for card in catalog
    ]


HTML_TAG_RE = re.compile(r'<[^>]+>')
WHITESPACE_RE = re.compile(r'\s+')
HEADLINE_NORM_RE = re.compile(r'[\W_]+', re.UNICODE)
NEWS_LIMIT = 10
FINNHUB_NEWS_HOSTS = frozenset({'finnhub.io', 'www.finnhub.io'})
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
RETRYABLE_NEWS_PROBE_CODES = frozenset({429, 500, 502, 503, 504})
MAX_NEWS_PROBES = 2
PUBLISHER_PREFIXES = frozenset({'www', 'm', 'amp'})
PUBLISHER_DOMAIN_RE = re.compile(
    r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]'
)
PUBLISHER_NAMES = {
    '247wallst.com': '24/7 Wall St.',
    'finance.yahoo.com': 'Yahoo Finance',
    'fool.com': 'Motley Fool',
    'barrons.com': "Barron's",
    'investors.com': 'IBD',
    'ibtimes.com': 'International Business Times',
    'clinicaltrialsarena.com': 'Clinical Trials Arena',
    'cnbc.com': 'CNBC',
    'wsj.com': 'WSJ',
    'reuters.com': 'Reuters',
    'bloomberg.com': 'Bloomberg',
    'marketwatch.com': 'MarketWatch',
    'seekingalpha.com': 'Seeking Alpha',
    'globenewswire.com': 'GlobeNewswire',
    'businesswire.com': 'Business Wire',
    'benzinga.com': 'Benzinga',
    'tikr.com': 'TIKR',
    'tipranks.com': 'TipRanks',
    'usatoday.com': 'USA TODAY',
    'zacks.com': 'Zacks',
}


def load_finnhub_key(repo: Path) -> tuple[str, bool]:
    """Load FINNHUB_API_KEY from environment or repo .env without ever logging it."""
    env_val = os.environ.get('FINNHUB_API_KEY', '').strip()
    if len(env_val) >= 2 and env_val[0] == env_val[-1] and env_val[0] in ('"', "'"):
        env_val = env_val[1:-1].strip()
    if env_val:
        return env_val, True

    env_path = repo / '.env'
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding='utf-8-sig').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('export '):
                line = line[7:].strip()
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            if k.strip() != 'FINNHUB_API_KEY':
                continue
            val = v.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1].strip()
            elif ' #' in val:
                val = val.split(' #', 1)[0].strip()
            if val:
                return val, True
    return '', False


def clean_news_text(raw: object, max_chars: int = 0) -> str:
    text = html.unescape(HTML_TAG_RE.sub(' ', str(raw or '')))
    text = WHITESPACE_RE.sub(' ', text).strip()
    if max_chars > 0 and len(text) > max_chars:
        cut = text[:max_chars].rsplit(' ', 1)[0]
        if len(cut) < int(max_chars * 0.65):
            cut = text[:max_chars]
        text = cut.rstrip(' ,;:-—') + '…'
    return text


class NewsRedirectHeaders(HTTPRedirectHandler):
    """Expose the redirect response so the resolver can inspect just its headers."""

    def http_error_302(self, req, fp, code, msg, headers):
        return fp

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def news_url_parts(url: str):
    if '\\' in url or any(ord(char) < 32 for char in url):
        return None
    try:
        parsed = urlparse(url)
        default_port = {'http': 80, 'https': 443}.get(parsed.scheme)
        hostname, port = parsed.hostname, parsed.port
        if default_port is None or not hostname or parsed.username is not None:
            return None
        if hostname in FINNHUB_NEWS_HOSTS and port not in (None, default_port):
            return None
    except ValueError:
        return None
    return parsed


def publisher_for_host(host: str) -> tuple[str, str] | None:
    try:
        host = host.encode('idna').decode('ascii').lower().removesuffix('.')
    except UnicodeError:
        return None
    if len(host) > 253 or not PUBLISHER_DOMAIN_RE.fullmatch(host):
        return None
    parts = host.split('.')
    while len(parts) > 2 and parts[0] in PUBLISHER_PREFIXES:
        parts.pop(0)
    domain = '.'.join(parts)
    for start in range(len(parts) - 1):
        brand = PUBLISHER_NAMES.get('.'.join(parts[start:]))
        if brand:
            return brand, domain
    name = parts[0].replace('-', ' ').title() if len(parts) == 2 and not parts[0].startswith('xn--') else domain
    return name, domain


def resolve_publisher_from_url(url: str, fallback_source: str) -> tuple[str, str | None]:
    """Return the publisher and its host without visiting any publisher page."""
    opener = None
    for attempt in range(MAX_NEWS_PROBES + 1):
        parsed = news_url_parts(url)
        if parsed is None:
            break
        if parsed.hostname not in FINNHUB_NEWS_HOSTS:
            return publisher_for_host(parsed.hostname) or (fallback_source, None)

        if attempt == MAX_NEWS_PROBES:
            break
        if opener is None:
            opener = build_opener(NewsRedirectHeaders())
        try:
            with opener.open(Request(url), timeout=5) as response:
                location = response.headers.get('Location') if response.status in REDIRECT_CODES else None
            if not location:
                break
            url = urljoin(url, location)
        except HTTPError as exc:
            exc.close()
            if exc.code not in RETRYABLE_NEWS_PROBE_CODES:
                break
        except (OSError, HTTPException):
            # A transient failure can use the same limited budget as a Finnhub redirect.
            continue
        except ValueError:
            break
    return fallback_source, None


def add_news_publisher(article: dict) -> dict:
    publisher, domain = resolve_publisher_from_url(article['url'], article['source'])
    return {**article, 'source': publisher, 'publisher': publisher,
            'publisher_domain': domain, 'feed_source': 'Finnhub'}


def fetch_finnhub_company_news(symbol: str, key: str, from_day: date, to_day: date) -> list[dict]:
    query = urlencode({
        'symbol': symbol,
        'from': from_day.isoformat(),
        'to': to_day.isoformat(),
        'token': key,
    })
    req = Request(
        f'https://finnhub.io/api/v1/company-news?{query}',
        headers={
            'Accept': 'application/json',
            'User-Agent': 'GabFin-ResearchCockpit/3.0',
        },
    )
    with urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8'))
    if not isinstance(payload, list):
        raise ValueError('unexpected Finnhub response payload')

    candidates = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        headline = clean_news_text(item.get('headline'))
        url = str(item.get('url') or '').strip()
        if not headline or not (url.startswith('http://') or url.startswith('https://')):
            continue
        if key and key in url:
            continue
        try:
            ts = int(item.get('datetime') or 0)
        except (TypeError, ValueError):
            continue
        if ts <= 0:
            continue
        candidates.append({
            'headline': headline,
            'source': clean_news_text(item.get('source')) or 'Finnhub',
            'datetime': ts,
            'published_at': datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'summary': clean_news_text(item.get('summary'), max_chars=185),
            'url': url,
            'category': clean_news_text(item.get('category')) or 'company',
        })

    candidates.sort(key=lambda row: row['datetime'], reverse=True)
    seen_headlines: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[dict] = []
    for row in candidates:
        norm_h = HEADLINE_NORM_RE.sub('', row['headline'].lower()) or row['headline'].lower()
        norm_u = row['url'].lower().rstrip('/')
        if norm_h in seen_headlines or norm_u in seen_urls:
            continue
        seen_headlines.add(norm_h)
        seen_urls.add(norm_u)
        unique.append(row)
    return unique


def news_status(symbol: str, finnhub_key: str, key_present: bool) -> dict:
    now_utc = datetime.now(timezone.utc)
    fetched_at = now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
    to_day = now_utc.date()
    default_from = to_day - timedelta(days=7)

    if not finnhub_key:
        return {
            'status': 'offline',
            'headline_count': 0,
            'headlines': [],
            'fetched_at': fetched_at,
            'window_from': default_from.isoformat(),
            'window_to': to_day.isoformat(),
            'phase_1': {
                'primary': 'Finnhub',
                'credential_variable': 'FINNHUB_API_KEY',
                'credential_in_process_environment': False,
                'fallback': 'Alpaca Benzinga',
                'earnings_calendar': 'Finnhub',
                'connectivity_verified': False,
            },
            'detail': '未偵測到 FINNHUB_API_KEY（環境變數或 .env），已退回離線模式（0 則新聞）。',
        }

    last_err = None
    articles: list[dict] = []
    used_from = default_from
    used_days = 7
    for lookback in (7, 14, 30):
        from_day = to_day - timedelta(days=lookback)
        try:
            fetched = fetch_finnhub_company_news(symbol, finnhub_key, from_day, to_day)
            articles = fetched
            used_from = from_day
            used_days = lookback
            last_err = None
            if len(articles) >= NEWS_LIMIT:
                break
        except HTTPError as exc:
            last_err = f'HTTP {exc.code}'
            break
        except URLError as exc:
            reason = str(getattr(exc, 'reason', '') or type(exc).__name__)
            if finnhub_key in reason:
                reason = 'network_error'
            last_err = f'連線失敗 ({reason[:60]})'
            break
        except Exception as exc:
            last_err = type(exc).__name__
            break

    if last_err is not None:
        return {
            'status': 'offline',
            'headline_count': 0,
            'headlines': [],
            'fetched_at': fetched_at,
            'window_from': used_from.isoformat(),
            'window_to': to_day.isoformat(),
            'phase_1': {
                'primary': 'Finnhub',
                'credential_variable': 'FINNHUB_API_KEY',
                'credential_in_process_environment': key_present,
                'fallback': 'Alpaca Benzinga',
                'earnings_calendar': 'Finnhub',
                'connectivity_verified': False,
            },
            'detail': f'Finnhub 個股新聞連線異常（{last_err}），已安全退回離線狀態（0 則新聞）。',
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        kept = list(pool.map(add_news_publisher, articles[:NEWS_LIMIT]))
    win_from = used_from.isoformat()
    win_to = to_day.isoformat()
    return {
        'status': 'live_snapshot',
        'headline_count': len(kept),
        'headlines': kept,
        'fetched_at': fetched_at,
        'window_from': win_from,
        'window_to': win_to,
        'phase_1': {
            'primary': 'Finnhub',
            'credential_variable': 'FINNHUB_API_KEY',
            'credential_in_process_environment': True,
            'fallback': 'Alpaca Benzinga',
            'earnings_calendar': 'Finnhub',
            'connectivity_verified': True,
        },
        'detail': (
            f'Finnhub 即時快照已載入 {symbol} 近 {used_days} 日（{win_from} ~ {win_to}）'
            f'共 {len(kept)} 則公司新聞；下單前仍請人工確認最新財報時程。'
        ),
    }


def card(title, detail, evidence_key, related=()):
    return {'title': title, 'detail': detail, 'evidence_key': evidence_key,
            'related_evidence_keys': list(related)}


def make_callouts(rows, latest, levels, profile):
    def pin(row, field, title, detail, evidence):
        return {
            **card(title, detail, evidence), 'day': row['day'],
            'price': row[field],
            'anchor_field': field,
        }

    high = max(rows, key=lambda row: (row['high'], row['day']))
    low = min(rows, key=lambda row: (row['low'], row['day']))
    peak_volume = max(rows, key=lambda row: (row['volume'], row['day']))
    pins = [
        pin(latest, 'close', '截止日收盤',
            f"收盤 {fmt(latest['close'])}，SMA50 {fmt(latest['sma50'])}。", 'swing_summary'),
        pin(high, 'high', '90 日視窗高點', f"日內高點 {fmt(high['high'])}。", 'vcp_structure'),
        pin(low, 'low', '90 日視窗低點', f"日內低點 {fmt(low['low'])}。", 'vcp_structure'),
        pin(peak_volume, 'close', '90 日視窗最大成交量',
            f"當日成交量 {fmt(peak_volume['volume'])} 股，60 日 POC {fmt(profile['poc_price'])}。", 'rolling_hvn'),
    ]
    stop_row = next((row for row in rows if row['day'] == levels['structural_stop_day']), None)
    anchor_row = next((row for row in rows if row['day'] == latest['avwap_anchor_day']), None)
    used_days = {item['day'] for item in pins}
    if stop_row and stop_row['day'] not in used_days:
        pins.append(pin(stop_row, 'low', '確認波段低點',
                        f"結構停損參考 {fmt(levels['structural_stop'])}。", 'trade_levels'))
    elif anchor_row and anchor_row['day'] not in used_days:
        pins.append(pin(anchor_row, 'close', 'AVWAP 錨點',
                        f"從該日價量累計至截止日，AVWAP 為 {fmt(latest['avwap'])}。", 'order_flow'))
    return pins


def narrative(symbol, rows, latest, structure, profile, levels, breadth, account, held, research, news):
    last = rows[-1]
    stage = structure['stage2']
    score = f"{stage['points']}/{len(stage['checks'])}"
    breadth_text = (
        f"{breadth['above_sma50_count']}/{breadth['universe_size']} 個樣本高於 SMA50"
        f"（{fmt(breadth['breadth_pct'], '%')}，Tier {breadth['tier']}），"
        f"SPY 較 SMA200 {fmt(breadth['spy']['pct_from_sma'], '%')}，"
        f"IWM 較 SMA50 {fmt(breadth['iwm']['pct_from_sma'], '%')}。"
    )
    base = structure['vcp']['base_depth']
    base_depth = D(base) if base is not None else None
    vcp_text = (
        f"基底深度 {percent(base_depth)}，確認收縮 {structure['vcp']['contracting_legs']} 段，"
        f"前 10 日樞軸 {fmt(levels['pivot'])}，收盤距樞軸 {fmt(levels['extension_pct'], '%')}。"
    )
    hvn_text = (
        f"60 日日線 POC {fmt(profile['poc_price'])}，上方最近 HVN {fmt(profile['nearest_hvn_above'])}，"
        f"下方最近 HVN {fmt(profile['nearest_hvn_below'])}，"
        f"收盤{'落在' if profile['in_lvn_vacuum'] else '未落在'}低量區。"
    )
    momentum = latest['macd_histogram']
    classic_text = (
        f"RSI(14) {fmt(latest['rsi14'])}，MACD 柱 {fmt(momentum)}，"
        f"Stochastic %K {fmt(latest['stochastic_k'])}。"
    )
    held_text = (f"持有 {fmt(held['quantity'])} 股，權重 {fmt(held['weight_pct'], '%')}" if held else
                 '未持有' if account['complete'] else '持倉未知')
    policy = account['risk_bounds']
    account_text = (
        f"帳戶快照 {account['as_of']} 顯示 {symbol} {held_text}，"
        f"總曝險 {fmt(account['gross_exposure_pct'], '%')}。"
        f"廣度示範上限 {fmt(breadth['exposure_cap_pct'], '%')}，"
        f"紙上政策單筆風險上限 {percent(D(policy['per_trade_risk']))}、"
        f"日虧損上限 {percent(D(policy['daily_loss']))}，政策狀態 {account['policy_status']}。"
    )
    historical_technical = [key for key, item in research.items() if item['role'] == 'technical']
    historical_portfolio = [key for key, item in research.items() if item['role'] == 'portfolio']
    technical_sources = ['vcp_structure', 'rolling_hvn', 'classic_indicators', *historical_technical]
    portfolio_sources = ['market_breadth', *historical_portfolio]
    evidence = {
        'swing_summary': {
            'title': '截止日日線與趨勢', 'source': (
                'runtime/research-tape/equity/MU/1day/manifest.json' if symbol == 'MU'
                else f'runtime/swing-dataset-v1/tape/equity/{symbol}/1day/manifest.json'
            ),
            'as_of': CUTOFF_DAY,
            'detail': f"收盤 {fmt(last['close'])}，Stage 2 {score}，RS 對 SPY {percent(latest['rs_vs_spy'])}。",
        },
        'market_breadth': {'title': '18 樣本市場廣度', 'detail': breadth_text,
                           'source': 'runtime/swing-dataset-v1/tape', 'as_of': CUTOFF_DAY},
        'vcp_structure': {'title': 'VCP 與價格結構', 'detail': vcp_text, 'as_of': CUTOFF_DAY,
                          'source': 'GabFin jlaw_vcp chart annotations'},
        'trade_levels': {
            'title': '結構風險與報酬參考', 'as_of': CUTOFF_DAY,
            'detail': (f"參考入場 {fmt(levels['entry_reference'])}，確認低點 {fmt(levels['structural_stop'])}，"
                       f"前 252 日高點 {fmt(levels['prior_252_session_high'])}，比率 "
                       f"{fmt(levels['reward_to_risk'], 'R')}。"),
        },
        'moving_averages': {'title': '均線支撐區', 'as_of': CUTOFF_DAY,
                            'detail': (f"EMA10 {fmt(latest['ema10'])}，EMA21 {fmt(latest['ema21'])}，"
                                       f"SMA20 {fmt(latest['bb_middle'])}，SMA50 {fmt(latest['sma50'])}。")},
        'order_flow': {
            'title': 'AVWAP 與日線量價代理', 'as_of': CUTOFF_DAY,
            'detail': (f"錨點 {latest['avwap_anchor_day'] or '未確認'}，AVWAP {fmt(latest['avwap'])}，"
                       f"漲跌量比 {fmt(latest['up_down_volume_ratio'], '×')}，"
                       f"CLV {fmt(latest['close_location_value'])}。"),
        },
        'classic_indicators': {'title': '日線動能', 'detail': classic_text, 'as_of': CUTOFF_DAY},
        'rolling_hvn': {'title': '60 日量價分布', 'detail': hvn_text, 'as_of': CUTOFF_DAY},
        'account_risk': {
            'title': '最新唯讀帳戶快照與紙上政策', 'detail': account_text,
            'source': 'runtime/desktop.sqlite + config/paper-policy.json', 'as_of': account['as_of'],
            'after_market_cutoff': account['after_market_cutoff'],
        },
        'news_status': {
            'title': '新聞與財報查核狀態',
            'detail': news['detail'],
            'source': 'Finnhub company-news' if news['status'] == 'live_snapshot' else 'offline',
        },
        **research,
    }
    news_note = (
        f" 已載入 Finnhub {news['headline_count']} 則個股新聞快照（{news.get('window_from', '')} ~ {news.get('window_to', '')}），財報催化仍待下單前查核。"
        if news['status'] == 'live_snapshot' and news['headline_count'] > 0
        else ' 個股新聞與財報催化仍待查核。'
    )
    findings = [
        card('背景與催化', breadth_text + news_note,
             'market_breadth', ('news_status',)),
        card('技術與籌碼結構', f'Stage 2 {score}。{vcp_text}{hvn_text}{classic_text}',
             'swing_summary', technical_sources),
        card('組合與風險配置', account_text, 'account_risk', portfolio_sources),
    ]
    regime_tight = breadth['tier'] >= 3
    if stage['pass']:
        verdict = f'Stage 2 {score} 達標。{vcp_text}'
        if regime_tight:
            verdict += f" 市場廣度 Tier {breadth['tier']}，個股趨勢得分與樣本整體強度有落差。"
    else:
        verdict = f'Stage 2 {score} 未達標。{vcp_text}'
        if momentum is not None and momentum > 0:
            verdict += f' MACD 柱為正（{fmt(momentum)}），可見短線動能修復。'
    counter_evidence = [
        card('短線動能與結構需併讀',
             f"{classic_text} 基底深度 {percent(base_depth)}，收盤距樞軸 {fmt(levels['extension_pct'], '%')}。",
             'classic_indicators', ['vcp_structure', *historical_technical]),
        card('指數與樣本廣度', breadth_text, 'market_breadth'),
        card('收盤與成交密集區', hvn_text, 'rolling_hvn'),
    ]
    return {
        'verdict': verdict, 'ai_callouts': make_callouts(rows, last, levels, profile),
        'findings': findings, 'counter_evidence': counter_evidence, 'evidence_index': evidence,
    }


def build_ticker(symbol, bars, spy_bars, sessions, holdout_start, name, catalog, breadth, account, research,
                 finnhub_key='', key_present=False):
    cutoff_bars(symbol, bars)
    annotations = build_chart_annotations(
        symbol, bars, spy_bars, lens='jlaw_vcp', timeframe='1day', limit=WINDOW,
        cutoff_day=CUTOFF_DAY, replay_end_before=holdout_start,
    )
    points = SwingIndicatorEngine(sessions=sessions).seed(bars, spy_bars)
    flag_point = seed_swing_strategy_points(bars, spy_bars, sessions=sessions)[-1]
    flag = decide_entry('qullamaggie_flag_breakout', bars[-1], flag_point)
    rows = chart_rows(bars, points)
    latest = {key: value for key, value in rows[-1].items()
              if key not in ('open', 'low', 'high', 'close', 'volume')}
    last, prev = bars[-1], bars[-2]
    highest, lowest = max(bar.high for bar in bars[-252:]), min(bar.low for bar in bars[-252:])
    profile = rolling_volume_profile(bars)
    levels = trade_levels(bars, points, max(bar.high for bar in bars[-253:-1]))
    active = annotations['active_structure']
    structure = {
        **active['jlaw'], 'symbol': symbol, 'signal': active['signal'], 'spy_regime': active['spy_regime'],
        'trade_levels': levels, 'historical_setups': annotations['historical_setups'],
        'replay_end_before': holdout_start, 'warnings': annotations['warnings'],
        'history_sessions': len(bars),
    }
    held = next((p for p in account['positions'] if p['symbol'] == symbol), None)
    news = news_status(symbol, finnhub_key, key_present)
    return {
        'symbol': symbol, 'name': name, 'held_position': held, 'cutoff_day': CUTOFF_DAY,
        'price_scale': last.price_scale, 'close': last.close, 'prev_close': prev.close,
        'change_pct': pct_change(last.close, prev.close), 'high_52w': highest, 'low_52w': lowest,
        'pct_from_52w_high': pct_change(last.close, highest), 'pct_above_52w_low': pct_change(last.close, lowest),
        'bars': rows, 'indicators_latest': latest, 'structure': structure, 'rolling_hvn': profile,
        'rule_evaluations': evaluate_rules(catalog, bars, points, latest, structure, levels, breadth, account, flag),
        **narrative(symbol, rows, latest, structure, profile, levels, breadth, account, held, research, news),
        'news_status': news,
    }


def build_demo(repo):
    lab = StrategyLab(repo / 'runtime/swing-dataset-v1', repo / 'runtime/strategy-preferences.json')
    holdout_start = lab.holdout_reserved_from()
    if holdout_start is None:
        raise ValueError('無法驗證未消耗的回放保留期')
    spy, iwm = lab.bars('SPY', CUTOFF), lab.bars('IWM', CUTOFF)
    benchmarks = {'SPY': spy, 'IWM': iwm}
    tapes = {symbol: benchmarks[symbol] if symbol in benchmarks else lab.bars(symbol, CUTOFF)
             for symbol in lab.symbols()}
    breadth = market_breadth(tapes)
    account, names, catalog = read_account(repo), read_names(repo), rule_catalog(repo)
    mu = cutoff_bars('MU', read_mu(repo))
    calendar = get_calendar('XNYS', start=mu[0].day - timedelta(days=7),
                            end=mu[-1].day + timedelta(days=7))
    mu_sessions = tuple(label.date() for label in calendar.sessions_in_range(mu[0].day, mu[-1].day))
    histories = {'MU': (mu, mu_sessions), **{s: (tapes[s].bars, tapes[s].sessions) for s in ('LLY', 'NVDA')}}
    mu_research = read_mu_research(repo)
    finnhub_key, key_present = load_finnhub_key(repo)
    return {
        'generated_at': datetime.now(timezone.utc), 'cutoff_day': CUTOFF_DAY, 'execution_authority': 'none',
        'market_breadth': breadth, 'account': account, 'rule_catalog': catalog,
        'indicator_catalog': [{'id': key, 'label': label, 'fields': fields} for key, label, fields in INDICATORS],
        'tickers': [
            build_ticker(symbol, histories[symbol][0], spy.bars, histories[symbol][1], holdout_start,
                         names.get(symbol, symbol), catalog, breadth, account,
                         mu_research if symbol == 'MU' else {},
                         finnhub_key=finnhub_key, key_present=key_present)
            for symbol in TICKERS
        ],
    }


def write_demo(path, data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2, default=json_value) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False) as temp:
        pending = Path(temp.name)
        try:
            temp.write(payload.encode('utf-8'))
            temp.close()
            pending.replace(path)
        finally:
            temp.close()
            pending.unlink(missing_ok=True)


def main():
    path = REPO / 'runtime/demos/cockpit-demo-data.json'
    data = build_demo(REPO)
    write_demo(path, data)
    breadth = data['market_breadth']
    print(f"As of {CUTOFF_DAY} | Breadth {breadth['above_sma50_count']}/{breadth['universe_size']} "
          f"({breadth['breadth_pct']:.2f}%) | Tier {breadth['tier']}")
    for ticker in data['tickers']:
        stage = ticker['structure']['stage2']
        profile = ticker['rolling_hvn']
        news = ticker['news_status']
        print(f"{ticker['symbol']} close {ticker['close']:.2f} | Stage 2 {stage['points']}/{len(stage['checks'])} "
              f"| POC {fmt(profile['poc_price'])} | News {news['status']} ({news['headline_count']})")
    print(f'{path} ({path.stat().st_size:,} bytes)')


if __name__ == '__main__':
    main()

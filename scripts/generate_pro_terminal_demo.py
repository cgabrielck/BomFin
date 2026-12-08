"""Generate the standalone, read-only GabFin terminal from local daily tape and replay records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from itertools import groupby
import json
from pathlib import Path

from exchange_calendars import get_calendar

from gabfin.api.strategies import StrategyLab
from gabfin.indicators.swing import Pivot, SwingBar, SwingIndicatorEngine
from gabfin.strategies.swing_strategies import evaluate_swing_checklist


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "runtime/swing-dataset-v1"
OUTPUT = ROOT / "runtime/demos/gabfin-pro-terminal-demo.html"
LIVE_DAY = date(2026, 12, 4)
LIVE_START = date(2026, 8, 3)
ZERO = D(0)
ONE = D(1)
BUCKETS = 24
WEEK_MAS = (10, 30, 40)


@dataclass(frozen=True)
class View:
    id: str
    symbol: str
    start: date
    cutoff: date
    end: date
    triage: int
    replay_entry: str | None = None


VIEWS = (
    *(View(symbol.lower(), symbol, LIVE_START, LIVE_DAY, LIVE_DAY, triage)
      for symbol, triage in (("LLY", 1), ("AAPL", 1), ("COST", 2), ("TSLA", 2), ("NVDA", 3), ("SPY", 2))),
    View("nvda-2023", "NVDA", date(2023, 3, 1), date(2023, 5, 18), date(2023, 7, 28), 1, "2023-05-19"),
    View("nvda-2025", "NVDA", date(2025, 8, 1), date(2025, 10, 28), date(2025, 11, 28), 2, "2025-10-29"),
)


def number(value: D | None) -> float | None:
    return float(value) if value is not None else None


def iso_week(day: date) -> tuple[int, int]:
    return day.isocalendar()[:2]


def candle(bar: SwingBar) -> dict:
    return dict(day=bar.day.isoformat(), open=number(bar.open), high=number(bar.high),
                low=number(bar.low), close=number(bar.close), volume=number(bar.volume))


def pivots_at_close(bars: tuple[SwingBar, ...], index: int) -> tuple[Pivot, ...]:
    """Confirm the center of a five-session swing only at the second right-hand close."""
    if index < 4:
        return ()
    left, middle_left, center, right, confirmation = bars[index - 4:index + 1]
    neighbors = (left, middle_left, right, confirmation)
    results = []
    if all(center.low < bar.low for bar in neighbors):
        results.append(Pivot("low", center.low, center.day, confirmation.day))
    if all(center.high > bar.high for bar in neighbors):
        results.append(Pivot("high", center.high, center.day, confirmation.day))
    return tuple(results)


def rs_blue_dot(ratios: list[D], index: int) -> bool:
    """A strict new high after five consecutive closes below their respective prior highs."""
    if index < 256 or ratios[index] <= max(ratios[index - 251:index]):
        return False
    return all(ratios[i] < max(ratios[i - 251:i]) for i in range(index - 5, index))


def undercut_rally(bars: tuple[SwingBar, ...], index: int,
                  supports: list[tuple[int, Pivot]]) -> Pivot | None:
    for breach in range(index, max(0, index - 4), -1):
        for confirmed_at, support in reversed(supports):
            if confirmed_at >= breach:
                continue
            if confirmed_at < breach - 20:
                break
            level = support.price
            if (bars[breach - 1].close >= level > bars[breach].low
                    and bars[index].close > level
                    and all(bar.close <= level for bar in bars[breach:index])):
                return support
    return None


def daily_series(bars: tuple[SwingBar, ...], points: tuple, spy: dict[date, SwingBar]) -> tuple[list, list]:
    ratios = [bar.close / spy[bar.day].close for bar in bars]
    direction = [0] + [(bar.close > prev.close) - (bar.close < prev.close)
                       for prev, bar in zip(bars, bars[1:])]
    down_volume = []
    supports = []
    pivots = []
    daily = []
    for i, (bar, point) in enumerate(zip(bars, points, strict=True)):
        confirmed = pivots_at_close(bars, i)
        pivots.extend(confirmed)
        supports.extend((i, p) for p in confirmed if p.kind == "low")
        window = zip(bars[max(0, i - 20):i], direction[max(0, i - 20):i], strict=True)
        up, down = ZERO, ZERO
        for previous, sign in window:
            if sign > 0:
                up += previous.volume
            elif sign < 0:
                down += previous.volume
        pp = (len(down_volume) >= 10 and direction[i] > 0
              and bar.volume > max(down_volume[-10:]))
        if direction[i] < 0:
            down_volume.append(bar.volume)
        reclaim = undercut_rally(bars, i, supports)
        daily.append({
            **candle(bar),
            "change": number(bar.close / bars[i - 1].close - ONE) if i else None,
            "mas": [number(point.ema_21), number(point.sma_50), number(point.sma_200)],
            "volumeRatio": number(point.volume_ratio_50),
            "rs": number(ratios[i]),
            "dot": rs_blue_dot(ratios, i),
            "pp": pp,
            "reclaim": number(reclaim.price) if reclaim else None,
            "ud": number(up / down) if i >= 21 and down else None,
            "clv": number((bar.close - bar.low) / (bar.high - bar.low)) if bar.high > bar.low else None,
        })
    return daily, pivots


def weekly_series(bars: tuple[SwingBar, ...], daily: list[dict], calendar, start: date) -> list[dict]:
    """Use only complete XNYS weeks for MAs, stage, and relative volume comparisons."""
    weekly = []
    closes = []
    volumes = []
    sma30_history = []
    highs, lows = [], []
    last_stage = None
    for _, rows in groupby(zip(bars, daily, strict=True), key=lambda row: iso_week(row[0].day)):
        group = list(rows)
        first, last = group[0][0], group[-1][0]
        monday = last.day - timedelta(days=last.day.weekday())
        expected = tuple(label.date() for label in calendar.sessions_in_range(monday, monday + timedelta(days=6)))
        complete = tuple(b.day for b, _ in group) == expected
        volume = sum(b.volume for b, _ in group)
        volume_ratio = None
        averages = [None] * len(WEEK_MAS)
        slope = tight = base_depth = None
        high = max(b.high for b, _ in group)
        low = min(b.low for b, _ in group)
        if complete:
            baseline = sum(volumes[-10:]) / 10 if len(volumes) >= 10 else ZERO
            volume_ratio = volume / baseline if baseline else None
            previous = closes[-1] if closes else None
            volumes.append(volume)
            closes.append(last.close)
            highs.append(high)
            lows.append(low)
            if len(highs) >= 10:
                base_depth = ONE - min(lows[-10:]) / max(highs[-10:])
            averages = [sum(closes[-n:]) / n if len(closes) >= n else None for n in WEEK_MAS]
            sma30 = averages[1]
            earlier = sma30_history[-4] if len(sma30_history) >= 4 else None
            sma30_history.append(sma30)
            if sma30 is not None and earlier is not None:
                slope = sma30 / earlier - ONE
                if slope >= D(".005") and last.close > sma30:
                    last_stage = 2
                elif slope <= D("-.005") and last.close < sma30:
                    last_stage = 4
                else:
                    last_stage = 3 if last_stage in (2, 3) else 1
            if len(closes) >= 3:
                tight = max(closes[-3:]) / min(closes[-3:]) - ONE <= D(".015")
        else:
            previous = closes[-1] if closes else None
        bar = SwingBar(last.day, first.open, high, low, last.close, volume, last.price_scale)
        visible = [row for session, row in group if session.day >= start]
        weekly.append({
            **candle(bar), "start": first.day.isoformat(), "week": monday.isoformat(),
            "complete": complete, "mas": [number(ma) for ma in averages],
            "change": number(last.close / previous - ONE) if previous else None,
            "volumeRatio": number(volume_ratio), "slope": number(slope), "stage": last_stage,
            "tight": tight, "baseDepth": number(base_depth), "rs": group[-1][1]["rs"],
            "dot": any(row["dot"] for row in visible),
            "pp": any(row["pp"] for row in visible),
            "reclaim": next((row["reclaim"] for row in reversed(visible)
                             if row["reclaim"] is not None), None),
        })
    return weekly


def typical(bar: SwingBar) -> D:
    return (bar.high + bar.low + bar.close) / 3


def anchored_vwap(bars: tuple[SwingBar, ...], pivots: list[Pivot]) -> tuple[SwingBar, dict[str, float]]:
    cutoff = bars[-1].day
    recent_low = next((p.price_day for p in reversed(pivots)
                       if p.kind == "low" and bars[0].day <= p.price_day and p.confirmed_day <= cutoff), None)
    anchor = next(b for b in bars if b.day == recent_low) if recent_low else min(bars, key=lambda b: b.low)
    value, volume = ZERO, ZERO
    values = {}
    for bar in bars:
        if bar.day >= anchor.day:
            value += typical(bar) * bar.volume
            volume += bar.volume
            if volume:
                values[bar.day.isoformat()] = number(value / volume)
    return anchor, values


def volume_profile(window: tuple[SwingBar, ...], cutoff: date) -> list[dict]:
    bars = tuple(bar for bar in window if bar.day <= cutoff)
    low, high = min(b.low for b in bars), max(b.high for b in bars)
    step = (high - low) / BUCKETS
    totals = [ZERO] * BUCKETS
    for bar in bars:
        bucket = min(BUCKETS - 1, int((typical(bar) - low) / step)) if step else 0
        totals[bucket] += bar.volume
    total = sum(totals)
    poc = max(range(BUCKETS), key=totals.__getitem__)
    return [dict(low=number(low + i * step), high=number(low + (i + 1) * step),
                 volume=number(volume), share=number(volume / total) if total else 0, poc=i == poc)
            for i, volume in enumerate(totals)]


def pivot_record(pivot: Pivot) -> dict:
    return dict(day=pivot.price_day.isoformat(), price=number(pivot.price),
                confirmed=pivot.confirmed_day.isoformat())


def structure(bars: tuple[SwingBar, ...], pivots: list[Pivot], point) -> dict:
    close = bars[-1].close
    recent_start = bars[max(0, len(bars) - 45)].day
    highs = [p for p in pivots if p.kind == "high" and p.price_day >= recent_start]
    lows = [p for p in pivots if p.kind == "low" and p.price_day >= recent_start]
    resistance = min((p for p in highs if p.price >= close), key=lambda p: p.price, default=None)
    support = max((p for p in lows if p.price < close), key=lambda p: p.price, default=None)
    prior = bars[max(0, len(bars) - 11):-1]
    pivot = max(prior, key=lambda bar: bar.high)
    support_bar = min(prior, key=lambda bar: bar.low)
    zones = []
    if resistance:
        zones.append({**pivot_record(resistance), "kind": "resistance",
                      "low": number(resistance.price * D(".985")), "high": number(resistance.price)})
    else:
        zones.append(dict(day=pivot.day.isoformat(), price=number(pivot.high), kind="resistance",
                          low=number(pivot.high), high=number(pivot.high * D("1.03"))))
    support_price = support.price if support else support_bar.low
    support_day = support.price_day if support else support_bar.day
    zones.append(dict(day=support_day.isoformat(), price=number(support_price), kind="support",
                      low=number(support_price * D(".985")), high=number(support_price)))
    entry = max(close, pivot.high)
    # Use the nearer structural stop, bounded by the replay strategy's 7% hard stop.
    stop = max(entry * D(".93"), support_price)
    if stop >= entry:
        stop = entry * D(".93")
    entry = entry.quantize(D(".01"))
    stop = min(stop.quantize(D(".01")), entry - D(".01"))
    target = entry + 3 * (entry - stop)
    dtl = next(([pivot_record(older), pivot_record(newer)]
                for newer in reversed(highs)
                for older in reversed(highs)
                if (newer.price_day - older.price_day).days >= 5 and older.price > newer.price), None)
    legs = [{"high": pivot_record(leg.high), "low": pivot_record(leg.low), "depth": number(leg.depth)}
            for leg in point.vcp_tightness.legs[-3:] if leg.high.price_day >= bars[0].day]
    return dict(zones=zones, pivot=number(pivot.high), antiChase=number(pivot.high * D("1.03")),
                rr=dict(entry=number(entry), stop=number(stop), target=number(target)),
                dtl=dtl, legs=legs, contracting=point.vcp_tightness.contracting_legs)


def replay_trade(view: View, ledger: list[dict]) -> dict | None:
    if view.replay_entry is None:
        return None
    raw, = [row for row in ledger if row["symbol"] == view.symbol and row["entry_day"] == view.replay_entry]
    entry, exit_price, risk, pnl = map(D, (raw["entry_price"], raw["exit_price"], raw["initial_risk"], raw["pnl"]))
    stop = entry - risk / raw["shares"]
    return dict(entryDay=raw["entry_day"], exitDay=raw["exit_day"], entry=number(entry),
                exit=number(exit_price), stop=number(stop), target=number(entry + 3 * (entry - stop)),
                pnl=number(pnl), shares=raw["shares"], r=number(pnl / risk), reason=raw["reason"])


def build_view(view: View, tape, spy_bars: tuple[SwingBar, ...], calendar, ledger: list[dict]) -> dict:
    bars = tuple(bar for bar in tape.bars if bar.day <= view.end)
    if not bars or bars[-1].day != view.end or any(bar.volume is None for bar in bars):
        raise ValueError(f"{view.id}: missing finalized OHLCV at {view.end}")
    if [bar.day for bar in bars] != [day for day in tape.sessions if bars[0].day <= day <= view.end]:
        raise ValueError(f"{view.id}: daily tape has missing sessions")
    spy = {bar.day: bar for bar in spy_bars}
    points = SwingIndicatorEngine(sessions=tape.sessions).seed(bars, (spy[bar.day] for bar in bars))
    daily, pivots = daily_series(bars, points, spy)
    cutoff_index = next(i for i, bar in enumerate(bars) if bar.day == view.cutoff)
    start_index = next(i for i, bar in enumerate(bars) if bar.day >= view.start)
    prefix = bars[:cutoff_index + 1]
    visible_prefix = prefix[start_index:]
    cutoff_pivots = [p for p in pivots if view.start <= p.price_day and p.confirmed_day <= view.cutoff]
    anchor, avwap = anchored_vwap(visible_prefix, cutoff_pivots)
    for row in daily[start_index:]:
        row["avwap"] = avwap.get(row["day"])

    def visible_weeks(prices, rows):
        result = [row for row in weekly_series(prices, rows, calendar, view.start) if row["day"] >= view.start.isoformat()]
        for row in result:
            row["avwap"] = avwap.get(row["day"])
        return result

    weekly = visible_weeks(prefix, daily[:cutoff_index + 1])
    weekly_ref = len(weekly) - 1
    last_complete = next(row for row in reversed(weekly) if row["complete"])
    weekly_review = visible_weeks(bars, daily) if view.replay_entry is not None else None
    checklist = evaluate_swing_checklist(view.symbol, prefix, tuple(spy[b.day] for b in prefix),
                                        sessions=tape.sessions)
    ref = daily[cutoff_index]
    point = points[cutoff_index]
    profile = volume_profile(bars[start_index:], view.cutoff)
    trade = replay_trade(view, ledger)
    label = (f"NVDA {view.cutoff.year} {'Stop' if trade['reason'] == 'stop' else 'VCP'} ({trade['r']:+.2f}R)"
             if trade else view.symbol)
    return {
        "id": view.id, "symbol": view.symbol, "label": label, "triage": view.triage,
        "start": view.start.isoformat(), "cutoff": view.cutoff.isoformat(), "end": view.end.isoformat(),
        "priceScale": bars[0].price_scale, "dailyRef": cutoff_index - start_index,
        "daily": daily[start_index:], "weekly": weekly, "weeklyRef": weekly_ref,
        "weeklyReview": weekly_review, "weeklyStage": last_complete["stage"],
        "weeklyStageDay": last_complete["day"], "weeklySlope": last_complete["slope"],
        "weeklyTight": last_complete["tight"], "weeklyBaseDepth": last_complete["baseDepth"],
        "stage2": checklist["stage2"], "rsWeighted": number(point.relative_strength_spy),
        "spy": dict(close=number(point.spy_close), sma200=number(point.spy_sma_200)),
        "flow": {key: ref[key] for key in ("pp", "reclaim", "ud", "clv")},
        "anchor": anchor.day.isoformat(), "avwap": ref["avwap"], "profile": profile,
        "trade": trade, **structure(visible_prefix, cutoff_pivots, point),
    }


def report(view: dict) -> dict:
    poc = next(b for b in view["profile"] if b["poc"])
    daily = view["daily"][:view["dailyRef"] + 1]
    return {
        "id": view["id"], "cutoff": view["cutoff"], "stage2": view["stage2"]["points"],
        "rs": daily[-1]["rs"], "weighted_rs": view["rsWeighted"], "avwap": view["avwap"],
        "anchor": view["anchor"], **view["flow"], "poc": [poc["low"], poc["high"]],
        "blue_dots_d": sum(row["dot"] for row in daily),
        "blue_dots_w": sum(row["dot"] for row in view["weekly"]),
        "weekly_stage": view["weeklyStage"], "weekly_slope": view["weeklySlope"],
        "week_complete": view["weekly"][view["weeklyRef"]]["complete"],
    }


def main() -> None:
    lab = StrategyLab(DATASET, ROOT / "runtime/strategy-preferences.json")
    cutoff = datetime.combine(LIVE_DAY + timedelta(days=1), datetime.min.time(), timezone.utc)
    tapes = {symbol: lab.bars(symbol, cutoff) for symbol in dict.fromkeys(view.symbol for view in VIEWS)}
    spy = tapes["SPY"].bars
    calendar = get_calendar("XNYS", start=f"{spy[0].day.year - 1}-12-15", end=f"{LIVE_DAY.year + 1}-01-15")
    ledger = json.loads((DATASET / "scoreboard-v1/replay-ledger.json").read_text(encoding="utf-8"))
    trades = ledger["continuous"]["stage2_vcp_breakout"]["trades"]
    views = [build_view(view, tapes[view.symbol], spy, calendar, trades) for view in VIEWS]
    data = json.dumps(views, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    OUTPUT.write_text(HTML.replace("<!-- DEMO_DATA -->", data), encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT), "views": [report(view) for view in views]}, indent=2))


HTML = r"""
<!doctype html>
<html lang="zh-Hant" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>GabFin · 波段交易終端</title>
<style>
:root {
  color-scheme: dark;
  --bg:#131722; --card:#1e222d; --raised:#252b38; --ink:#e1e6ef; --muted:#a0acc0;
  --border:#333c4d; --grid:#262d3b; --up:#26a69a; --down:#ef5350; --blue:#2962ff;
  --focus:#88aaff; --gold:#e6ad54; --cyan:#5dd5da; --purple:#b095ed;
  --a1:#79aaff; --a2:#efba63; --a3:#ba9bf4; --risk:rgba(239,83,80,.13); --gain:rgba(38,166,154,.13);
  --hover:#acb8cd; --pill-text:#fff; --close-up:#14746d; --close-down:#a82d3c;
}
:root[data-theme="light"] {
  color-scheme: light;
  --bg:#fff; --card:#f8fafc; --raised:#edf2f8; --ink:#152235; --muted:#516276;
  --border:#d1dae6; --grid:#e8edf4; --up:#089981; --down:#f23645;
  --focus:#2559c8; --gold:#9b620b; --cyan:#007a8d; --purple:#7950bd;
  --a1:#285ba6; --a2:#916115; --a3:#7751a8; --risk:rgba(242,54,69,.10); --gain:rgba(8,153,129,.10);
  --hover:#576880;
}
*, *::before, *::after { box-sizing:border-box; }
[hidden] { display:none!important; }
body {
  margin:0; color:var(--ink); font:13px/1.4 system-ui,"Microsoft JhengHei",sans-serif;
  font-variant-numeric:tabular-nums;
}
:root[data-theme-toggled="true"] body { background:var(--bg); }
button, input, select { font:inherit; color:inherit; }
button {
  background:var(--card); border:1px solid var(--border); border-radius:5px; padding:5px 9px;
  cursor:pointer; white-space:nowrap;
}
button:hover { background:var(--raised); }
button:focus-visible, input:focus-visible, select:focus-visible { outline:2px solid var(--focus); outline-offset:2px; }
button[aria-pressed="true"] { color:var(--focus); border-color:var(--focus); background:var(--raised); }
header, .workspace, footer { max-width:1680px; margin:0 auto; }
header { padding:15px clamp(12px,2.2vw,32px) 0; }
.brandbar, .toolbar, .chart-head, .section-title, .foot-inner {
  display:flex; align-items:center; justify-content:space-between; gap:10px;
}
.brand { display:flex; align-items:center; gap:10px; white-space:nowrap; }
.brand-mark { background:var(--close-up); width:31px; height:31px; border-radius:6px; padding:5px; }
.brand strong { font-size:17px; letter-spacing:.025em; }
.brand span { margin-left:7px; color:var(--muted); font-size:13px; }
.actions, .segments, .replays { display:flex; align-items:center; gap:5px; }
.market-status { font-size:11px; color:var(--muted); white-space:nowrap; }
.market-status::before { content:""; display:inline-block; border:1px solid currentColor; width:7px; height:7px; border-radius:50%; margin-right:6px; }
.watchlist { display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:6px; margin-top:13px; }
.watch {
  display:grid; grid-template-columns:1fr auto; align-items:center; text-align:left;
  gap:2px 5px; padding:6px 8px; min-width:0;
}
.watch strong { color:var(--ink); font-size:14px; }
.watch[aria-pressed="true"] strong { color:var(--focus); }
.watch .score { font:600 11px/1.3 ui-monospace,Consolas,monospace; }
.watch .quote { color:var(--muted); font:11px/1.3 ui-monospace,Consolas,monospace; }
.flag { color:var(--muted); font-size:10px; }
.flag[data-flag="1"] { color:var(--gold); }
.flag[data-flag="3"] { color:var(--down); }
.good { color:var(--up); }
.bad { color:var(--down); }
.caution { color:var(--gold); }
.toolbar { margin:9px 0; flex-wrap:wrap; }
.toolbar button { font-size:12px; }
.label { color:var(--muted); font-size:11px; white-space:nowrap; }
.workspace { display:grid; grid-template-columns:minmax(0,1fr) 285px; gap:10px; padding:0 clamp(12px,2.2vw,32px); align-items:start; }
.workspace.collapsed { grid-template-columns:minmax(0,1fr); }
.panel, .card { border:1px solid var(--border); border-radius:7px; min-width:0; }
.chart-panel { overflow:hidden; background:var(--bg); }
.chart-head { padding:9px 12px; border-bottom:1px solid var(--border); background:var(--card); flex-wrap:wrap; gap:5px 10px; }
h1,h2,p { margin:0; }
h1 { font-size:18px; line-height:1.25; }
.chart-head small { color:var(--muted); font-size:11px; white-space:nowrap; }
.chart-context { text-align:right; display:flex; gap:5px 8px; align-items:center; flex-wrap:wrap; }
.tag { border:1px solid var(--border); border-radius:4px; padding:2px 5px; font-size:11px; white-space:nowrap; }
.layers { display:flex; flex-wrap:wrap; gap:4px; padding:7px 10px; border-bottom:1px solid var(--grid); }
.layers button { border-radius:16px; font-size:11px; padding:3px 7px; color:var(--muted); }
.layers button[aria-pressed="true"] { color:var(--ink); border-color:var(--border); }
.layers button::before { display:inline-block; content:""; width:5px; height:5px; border-radius:50%; background:var(--border); margin-right:4px; vertical-align:2px; }
.layers button[aria-pressed="true"]::before { background:var(--up); }
#legend {
  overflow:auto; white-space:nowrap; scrollbar-width:none; padding:6px 10px 2px; min-height:24px;
  font:11px/1.4 ui-monospace,Consolas,monospace; color:var(--muted);
}
#legend span { margin-right:8px; }
#legend b { font-weight:600; color:var(--ink); }
#chart { display:block; width:100%; height:480px; user-select:none; touch-action:pan-y; }
@media (min-width:1200px) { #chart { height:560px; } }
#chart text { font:11px ui-monospace,Consolas,system-ui,sans-serif; fill:var(--muted); }
#chart .on-pill { fill:var(--pill-text); }
#chart { cursor:crosshair; }
#chart .svg-heading { font-size:10px; font-weight:650; letter-spacing:.06em; }
#chart .point-label { font-size:10px; font-weight:650; }
#chart .grid { shape-rendering:crispEdges; stroke:var(--grid); }
#chart .wick { shape-rendering:crispEdges; }
.chart-note {
  display:flex; gap:4px 13px; flex-wrap:wrap; border-top:1px solid var(--grid);
  color:var(--muted); font-size:11px; padding:6px 9px; min-height:29px;
}
aside { display:grid; gap:8px; }
.card { background:var(--card); padding:9px 10px; }
.section-title { gap:5px; margin-bottom:6px; }
h2 { font-size:13px; }
.stage-score { font:700 14px ui-monospace,Consolas,monospace; white-space:nowrap; }
.checks { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:3px 5px; font-size:11px; }
.check { white-space:nowrap; color:var(--muted); }
.check i { margin-right:4px; font-style:normal; }
.verdict { font-size:12px; font-weight:600; margin-top:7px; }
.inspect-meta { color:var(--muted); font-size:11px; margin-top:3px; }
.stats, .outputs { display:grid; grid-template-columns:1fr 1fr; gap:4px 5px; margin:0; }
.stats div, .outputs div { background:var(--bg); border:1px solid var(--grid); border-radius:4px; padding:3px 6px; }
dt { color:var(--muted); font-size:11px; white-space:nowrap; }
dd { margin:0; font:600 13px/1.4 ui-monospace,Consolas,system-ui,sans-serif; }
.inputs { display:grid; grid-template-columns:1fr 1fr; gap:5px; margin-bottom:6px; }
.inputs label { display:grid; gap:2px; min-width:0; color:var(--muted); font-size:11px; }
.inputs label:first-child { grid-column:1/-1; }
.inputs input, .inputs select {
  width:100%; min-width:0; background:var(--bg); border:1px solid var(--border);
  border-radius:4px; padding:4px 6px; color:var(--ink); font-size:12px;
}
.calc-note { color:var(--muted); font-size:11px; margin:4px 0; }
#calc-alert { font-size:11px; margin-top:5px; }
.event { margin-top:6px; padding-top:6px; border-top:1px solid var(--border); color:var(--gold); font-size:11px; }
footer { padding:7px clamp(12px,2.2vw,32px) 10px; font-size:11px; color:var(--muted); }
.foot-inner { flex-wrap:wrap; gap:4px 12px; }
kbd { border:1px solid var(--border); border-radius:3px; background:var(--card); padding:0 3px; font:inherit; color:var(--ink); }
@media (max-width:1050px) {
  .workspace { grid-template-columns:minmax(0,1fr) 251px; }
  .watch { padding-inline:5px; }
}
@media (max-width:780px) {
  header, .workspace, footer { padding-inline:0; }
  header { padding-top:2px; }
}
@media (max-width:740px) {
  .workspace { grid-template-columns:minmax(0,1fr) 231px; gap:7px; }
  .chart-head { padding-inline:8px; }
  .brand span { margin-left:3px; }
  .market-status { display:none; }
}
@media (max-width:600px) {
  .workspace { grid-template-columns:minmax(0,1fr); }
  .watchlist { grid-template-columns:repeat(3,minmax(0,1fr)); }
  .brand span, .replays .label { display:none; }
}
</style>
</head>
<body>
<header>
  <div class="brandbar">
    <div class="brand">
      <svg class="brand-mark" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 16l5-6 4 3 7-8M14 5h5v5M3 20h17" fill="none" stroke="white" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div><strong>GabFin</strong><span>波段交易終端</span></div>
    </div>
    <div class="actions">
      <span class="market-status">本機日線快照 · 2026-12-04</span>
      <button id="theme" type="button" aria-label="切換 Dark / Light 主題">Dark · Light</button>
      <button id="inspector-toggle" type="button" aria-controls="inspector" aria-expanded="true">收合側欄</button>
    </div>
  </div>
  <nav id="watchlist" class="watchlist" aria-label="收盤觀察名單"></nav>
  <div class="toolbar">
    <div class="replays" id="replays" aria-label="歷史回放">
      <span class="label">歷史回放</span>
    </div>
    <div class="segments" aria-label="K 線時框">
      <button id="daily" type="button" aria-pressed="true">D 日K</button>
      <button id="weekly" type="button" aria-pressed="false">W 週K</button>
    </div>
  </div>
</header>
<main id="workspace" class="workspace">
  <section class="panel chart-panel" aria-labelledby="title">
    <div class="chart-head">
      <div><h1 id="title"></h1><small id="market-detail"></small></div>
      <div class="chart-context"><span id="context" class="tag"></span><button id="review-toggle" type="button" aria-pressed="false" hidden>查看完整回放</button></div>
    </div>
    <div id="layers" class="layers" aria-label="圖層"></div>
    <div id="legend" tabindex="0" aria-label="所選 K 線 OHLCV"></div>
    <svg id="chart" role="img" aria-label="K 線、成交量及相對強度圖"></svg>
    <div class="chart-note" id="chart-note"></div>
  </section>
  <aside id="inspector" aria-label="波段檢核與風險模擬">
    <section class="card" id="stage"></section>
    <section class="card" id="flow"></section>
    <section class="card">
      <div class="section-title"><h2>What-If 風險試算</h2><span class="label">USD</span></div>
      <div class="inputs">
        <label>帳戶權益 $<input id="equity" type="number" min="1" max="1000000000000" step="any" value="100000"></label>
        <label>每筆風險 %
          <select id="risk"><option value=".5">0.5%</option><option value="1" selected>1.0%</option><option value="1.5">1.5%</option></select>
        </label>
        <label>目前曝險 %<input id="exposure" type="number" min="0" max="100" step="any" value="20"></label>
      </div>
      <p id="risk-levels" class="calc-note"></p>
      <dl class="outputs">
        <div><dt>建議股數</dt><dd id="shares">—</dd></div>
        <div><dt>部位占比</dt><dd id="position">—</dd></div>
        <div><dt>最大損失估算</dt><dd id="loss">—</dd></div>
        <div><dt>交易後總曝險</dt><dd id="total-exposure">—</dd></div>
      </dl>
      <p id="calc-alert" role="status"></p>
      <p class="event">財報日未接入・下單前請核對</p>
    </section>
  </aside>
</main>
<footer>
  <div class="foot-inner">
    <span><kbd>Space</kbd> <kbd>↓</kbd> 下一檔 · <kbd>↑</kbd> 上一檔 · <kbd>1</kbd> A級待突破 · <kbd>2</kbd> 觀察 · <kbd>3</kbd> 略過</span>
    <span>來源 本機 Parquet · Replay Ledger</span>
  </div>
</footer>
<script type="application/json" id="demo-data"><!-- DEMO_DATA --></script>
<script>
"use strict";
const byId = (id) => document.getElementById(id);
const views = JSON.parse(byId("demo-data").textContent);
const chart = byId("chart");
const layerDefs = [
  ["ma","均線"], ["zones","支撐/阻力帶"], ["patterns","VCP 弧線 + RS 藍點"], ["rr","盈虧比 R:R 框"],
  ["avwap","Auto-AVWAP"], ["vpfr","籌碼分佈 VPFR (24桶)"], ["flow","資金流代理 (PP / U&R)"], ["dtl","DTL 趨勢線"],
];
const triageLabels = {1:"1:A級", 2:"2:觀察", 3:"3:略過"};
const stageLabels = {1:"打底", 2:"上升", 3:"盤頭", 4:"下跌"};
const checks = [
  ["close_above_sma50","股價 > 50MA"], ["sma50_above_sma150","50MA > 150MA"],
  ["sma150_above_sma200","150MA > 200MA"], ["sma50_above_sma200","50MA > 200MA"],
  ["sma200_slope_positive","200MA 上揚"], ["at_least_30pct_above_52w_low","距52週低 ≥30%"],
  ["at_most_25pct_below_52w_high","距52週高 ≤25%"], ["relative_strength_positive","RS 強於 SPY"],
];
const ink = (token) => `var(--${token})`;
const fmt = (value, decimals=2) => value == null ? "—" : Number(value).toLocaleString("en-US", {
  minimumFractionDigits:decimals, maximumFractionDigits:decimals
});
const pct = (value) => value == null ? "—" : `${value > 0 ? "+" : ""}${fmt(value * 100)}%`;
const compact = (value) => value == null ? "—" : value >= 1e9 ? `${fmt(value / 1e9, 2)}B` : `${fmt(value / 1e6, 1)}M`;

function stored(key, fallback) {
  try { return JSON.parse(localStorage.getItem(`gabfin-pro-${key}`)) ?? fallback; }
  catch { return fallback; }
}
function save(key, value) {
  try { localStorage.setItem(`gabfin-pro-${key}`, JSON.stringify(value)); }
  catch { /* A file viewer can disable local storage. */ }
}
const defaults = Object.fromEntries(layerDefs.map(([key], i) => [key, i < 4]));
const state = {
  index:0, weekly:false, review:false, collapsed:false,
  theme: stored("theme", "dark") === "light" ? "light" : "dark",
  layers:{ ...defaults, ...stored("layers", {}) }, flags:stored("flags", {}),
};
let geometry = null;
let pendingPointer = null;
let frame = 0;

function snapshot() {
  const view = views[state.index];
  const review = Boolean(state.review && view.trade);
  const locked = state.weekly ? view.weekly : view.daily.slice(0, view.dailyRef + 1);
  const rows = review ? (state.weekly ? view.weeklyReview : view.daily) : locked;
  const ref = locked.at(-1);
  const focus = state.weekly ? rows.findIndex(row => row.week === ref.week) : view.dailyRef;
  const rr = review ? view.trade : view.rr;
  return {view, review, rows, ref, focus, rr};
}

function renderToolbar() {
  const view = views[state.index];
  byId("watchlist").innerHTML = views.slice(0, 6).map((item, i) => {
    const points = item.stage2.points;
    const triage = state.flags[item.id] ?? item.triage;
    const close = item.daily[item.dailyRef].close;
    const tone = points === 8 ? "good" : points <= 2 ? "bad" : "caution";
    return `<button type="button" class="watch" data-view="${i}" aria-pressed="${view.id === item.id}">
      <strong>${item.symbol}</strong><span class="score ${tone}">${points}/8 ${points === 8 ? "●" : "○"}</span>
      <span class="quote">$${fmt(close)}</span><span class="flag" data-flag="${triage}">${triageLabels[triage]}</span>
    </button>`;
  }).join("");
  byId("replays").innerHTML = '<span class="label">歷史回放</span>' + views.slice(6).map((item, i) => {
    const triage = state.flags[item.id] ?? item.triage;
    return `<button type="button" data-view="${i + 6}" aria-pressed="${view.id === item.id}">${item.label}
      <span class="flag" data-flag="${triage}">${triageLabels[triage]}</span></button>`;
  }).join("");
  byId("daily").setAttribute("aria-pressed", !state.weekly);
  byId("weekly").setAttribute("aria-pressed", state.weekly);
  byId("layers").innerHTML = layerDefs.map(([key, label]) =>
    `<button type="button" data-layer="${key}" aria-pressed="${Boolean(state.layers[key])}">${label}</button>`
  ).join("");
  document.documentElement.dataset.theme = state.theme;
  byId("theme").textContent = state.theme === "dark" ? "Dark / Light" : "Light / Dark";
  byId("workspace").classList.toggle("collapsed", state.collapsed);
  byId("inspector").hidden = state.collapsed;
  byId("inspector-toggle").setAttribute("aria-expanded", !state.collapsed);
  byId("inspector-toggle").textContent = state.collapsed ? "展開側欄" : "收合側欄";
}

function renderHeader({view, review, ref}) {
  byId("title").textContent = `${view.symbol} · ${state.weekly ? "週 K" : "日 K"}`;
  byId("market-detail").textContent = `XNYS · USD · ${view.priceScale === "split_adjusted" ? "已調整拆股" : "原始價格"} · ${view.start} – ${review ? view.end : view.cutoff}`;
  byId("context").textContent = view.trade ? `訊號日 ${view.cutoff}` : `收盤快照 ${view.cutoff}`;
  const toggle = byId("review-toggle");
  toggle.hidden = !view.trade;
  toggle.textContent = review ? "回到訊號日" : "查看完整回放";
  toggle.setAttribute("aria-pressed", review);
  const notes = ["<span>↑ 量 ≥1.40×</span>", "<span>淡紫 量 &lt;0.75×</span>"];
  if (state.weekly && !ref.complete) notes.push('<span class="caution">訊號週未收盤</span>');
  if (state.layers.avwap) notes.push(`<span>AVWAP ${view.anchor} · $${fmt(view.avwap)}</span>`);
  if (state.layers.vpfr) {
    const poc = view.profile.find(bucket => bucket.poc);
    notes.push(`<span>POC $${fmt(poc.low)}–${fmt(poc.high)}</span>`);
  }
  if (review) {
    notes.push('<span>灰帶含訊號日之後的行情 · 檢核鎖定訊號日</span>');
    notes.push(`<span class="${view.trade.r > 0 ? "good" : "bad"}">帳本出場 ${view.trade.exitDay} · ${view.trade.r > 0 ? "+" : ""}${fmt(view.trade.r)}R</span>`);
  }
  byId("chart-note").innerHTML = notes.join("");
}

function renderInspector({view, ref}) {
  const daily = view.daily[view.dailyRef];
  const score = view.stage2.points;
  const defensive = daily.close < daily.mas[2] && score <= 2;
  if (state.weekly) {
    const stage = view.weeklyStage;
    byId("stage").innerHTML = `<div class="section-title"><h2>Weinstein 週線階段</h2><span class="stage-score ${stage === 2 ? "good" : stage === 4 ? "bad" : "caution"}">${stage ? `Stage ${stage}` : "—"}</span></div>
      <div class="stats"><div><dt>SMA30W · 4週斜率</dt><dd>${pct(view.weeklySlope)}</dd></div><div><dt>當週狀態</dt><dd>${ref.complete ? "已收盤" : "當週未收盤"}</dd></div></div>
      <p class="verdict">${stageLabels[stage] ?? "資料不足"} ${view.weeklyTight ? "· 三週緊縮" : ""}</p>
      <p class="inspect-meta">判讀基準 ${view.weeklyStageDay} · 10週深度 ${fmt(view.weeklyBaseDepth * 100,1)}%</p>`;
  } else {
    const status = defensive ? "Stage 4 紅旗 · 禁買" : score === 8 ? "Stage 2 全數通過 · 觀察突破" :
      view.symbol === "SPY" ? "SPY 大盤基準" : "Stage 2 部分通過 · 觀察";
    byId("stage").innerHTML = `<div class="section-title"><h2>Stage 2 趨勢檢核</h2><span class="stage-score ${defensive ? "bad" : score === 8 ? "good" : "caution"}">${score} / 8</span></div>
      <div class="checks">${checks.map(([key,label]) => {
        const value = view.stage2.checks[key];
        return `<span class="check"><i class="${value === true ? "good" : value === false ? "bad" : ""}">${value ? "●" : "○"}</i>${label}</span>`;
      }).join("")}</div>
      <p class="verdict ${defensive ? "bad" : score === 8 ? "good" : "caution"}">${status}</p>
      <p class="inspect-meta">加權 RS ${pct(view.rsWeighted)} · VCP ${view.contracting} 段連續收縮</p>`;
  }
  const {ud, clv, pp, reclaim} = view.flow;
  byId("flow").innerHTML = `<div class="section-title"><h2>資金流代理</h2><span class="label" title="PP 比較前十個下跌日；U/D 排除當日；U&R 檢查跌破前已確認的近 20 交易日支撐">日線 OHLCV</span></div>
    <dl class="stats">
      <div><dt>U/D Vol Ratio</dt><dd>${ud == null ? "—" : `${fmt(ud)}×`}</dd></div>
      <div><dt>CLV</dt><dd>${clv == null ? "—" : `${fmt(clv * 100, 1)}%`}</dd></div>
      <div><dt>Pocket Pivot</dt><dd class="${pp ? "good" : ""}">${pp ? "有" : "—"}</dd></div>
      <div><dt>U&R 洗盤收回</dt><dd class="${reclaim != null ? "good" : ""}">${reclaim != null ? `$${fmt(reclaim)}` : "—"}</dd></div>
    </dl>`;
}
function calculate({view, rr, review}) {
  const equityInput = byId("equity");
  const exposureInput = byId("exposure");
  const equity = equityInput.valueAsNumber;
  const exposure = exposureInput.valueAsNumber;
  const risk = Number(byId("risk").value) / 100;
  const riskPerShare = rr.entry - rr.stop;
  const valid = equityInput.validity.valid && exposureInput.validity.valid && equity > 0 &&
    Number.isFinite(exposure) && Number.isFinite(risk) && riskPerShare > 0;
  const shares = valid ? Math.floor(equity * risk / riskPerShare) : null;
  const position = valid ? shares * rr.entry / equity : null;
  const total = valid ? position + exposure / 100 : null;
  const bear = view.spy.close < view.spy.sma200;
  byId("risk-levels").textContent = `${review ? "帳本成交" : "情境入場"} $${fmt(rr.entry)} · 停損 $${fmt(rr.stop)}`;
  byId("shares").textContent = fmt(shares, 0);
  byId("position").textContent = position == null ? "—" : `${fmt(position * 100)}%`;
  byId("loss").textContent = shares == null ? "—" : `$${fmt(shares * riskPerShare)}`;
  byId("total-exposure").textContent = total == null ? "—" : `${fmt(total * 100)}%`;
  const alerts = [];
  if (!valid) alerts.push("輸入正數帳戶權益及 0–100% 目前曝險。");
  if (bear) alerts.push(`JLaw 熊市／修正警示 · SPY ${fmt(view.spy.close)} &lt; SMA200 ${fmt(view.spy.sma200)}，宜降低曝險。`);
  if (total > 1) alerts.push("試算總曝險超過 100%。");
  byId("calc-alert").className = alerts.length ? "caution" : "inspect-meta";
  byId("calc-alert").innerHTML = alerts.length ? alerts.join("<br>") : `SPY ${fmt(view.spy.close)} ≥ SMA200 ${fmt(view.spy.sma200)}`;
}

const line = (x1,y1,x2,y2,options="") => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" ${options}/>`;
const rect = (x,y,w,h,options="") => `<rect x="${x}" y="${y}" width="${Math.max(0,w)}" height="${Math.max(0,h)}" ${options}/>`;
const label = (x,y,value,options="") => `<text x="${x}" y="${y}" ${options}>${value}</text>`;
const circle = (x,y,r,options="") => `<circle cx="${x}" cy="${y}" r="${r}" ${options}/>`;
const dash = 'stroke-dasharray="4 4"';
const stroke = (token) => `stroke="${ink(token)}"`;
const fill = (token) => `fill="${ink(token)}"`;
const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
const center = (bucket) => (bucket.low + bucket.high) / 2;
const riskReward = (rr) => (rr.target - rr.entry) / (rr.entry - rr.stop);

function seriesPath(rows, read, x, y, color, dashed=false) {
  let path = "", open = false;
  rows.forEach((row,i) => {
    const value = read(row);
    if (value == null) { open = false; return; }
    path += `${open ? "L" : "M"}${x(i).toFixed(2)} ${y(value).toFixed(2)}`;
    open = true;
  });
  return `<path d="${path}" fill="none" ${stroke(color)} stroke-width="1.45" stroke-linejoin="round" ${dashed ? dash : ""}/>`;
}

function gridStep(range, count) {
  const ideal = range / count;
  const order = 10 ** Math.floor(Math.log10(ideal));
  return [1, 2, 2.5, 5, 10].find(n => n * order >= ideal) * order;
}

function pricePills(g, rows, stateView, levels) {
  const {x0, right, width, top, priceBottom, y} = g;
  const {ref} = stateView;
  const occupied = [];
  const markup = [];
  const keep = (value, color, required, name) => {
    const raw = y(value);
    if (!Number.isFinite(raw) || raw < top || raw > priceBottom) return;
    const free = (v) => occupied.every(other => Math.abs(other - v) >= 19);
    let spot = clamp(raw, top + 8, priceBottom - 8);
    if (!free(spot) && required) {
      spot = [spot - 19, spot + 19, spot - 38, spot + 38]
        .find(p => p >= top + 8 && p <= priceBottom - 8 && free(p));
    }
    if (spot == null || !free(spot)) return;
    occupied.push(spot);
    const offset = right + 4;
    const pillWidth = width - offset - 3;
    markup.push(`<g><title>${name} $${fmt(value)}</title>${
      required ? line(x0,raw,right,raw,`${stroke(color)} ${dash} opacity=".65"`) : ""
    }${line(right,raw,offset,spot,stroke(color))}
    ${rect(offset,spot - 8,pillWidth,16,`rx="3" ${fill(color)}`)}
    ${label(offset + pillWidth/2,spot + 4,fmt(value),'class="on-pill" text-anchor="middle"')}</g>`);
  };
  const peak = Math.max(...rows.map(row => row.close));
  keep(ref.close, ref.change >= 0 ? "close-up" : "close-down", true, "截點收盤");
  if (peak !== ref.close) keep(peak,"close-up",true,"可見區最高收盤");
  if (stateView.review && rows.at(-1).close !== ref.close && rows.at(-1).close !== peak) {
    keep(rows.at(-1).close, "close-up", false, "回放最後收盤");
  }
  levels.forEach(([value,color,name]) => keep(value,color,false,name));
  const step = gridStep(g.hi - g.lo, Math.max(4, Math.floor((priceBottom - top) / 45)));
  const grid = [];
  for (let tick = Math.ceil(g.lo / step) * step; tick < g.hi; tick += step) {
    const at = y(tick);
    grid.push(line(x0,at,right,at,'class="grid"'));
    if (occupied.every(place => Math.abs(place - at) >= 13)) grid.push(label(right + 8,at + 4,fmt(tick, step < 1 ? 2 : 0)));
  }
  return [grid.join(""),markup.join("")];
}

function annotations(g, info, axisLevels) {
  const {x, y, right, x0, step, width} = g;
  const {view, review, rows, rr, focus} = info;
  const limit = Math.min(right, x(focus) + step * .5);
  const at = (day) => rows.findIndex(row => state.weekly
    ? row.start <= day && day <= row.day : row.day === day);
  const markup = [];
  if (state.layers.vpfr) {
    const maxShare = Math.max(...view.profile.map(bucket => bucket.share));
    for (const bucket of view.profile) {
      if (!bucket.share) continue;
      const w = bucket.share / maxShare * Math.min(110, (right - x0) * .25);
      markup.push(rect(right - w, y(bucket.high), w, y(bucket.low) - y(bucket.high),
        `${fill(bucket.poc ? "gold" : "a1")} opacity="${bucket.poc ? .39 : .16}"`));
      if (bucket.poc) axisLevels.push([center(bucket), "close-up", "VPFR POC"]);
    }
  }
  if (state.layers.zones) {
    for (const zone of view.zones) {
      const left = Math.min(limit - step / 3, x(Math.max(0,at(zone.day))));
      const color = zone.kind === "support" ? "up" : "down";
      const name = zone.kind === "support" ? "支撐" : "阻力";
      markup.push(`<g><title>${name} ${zone.day} · $${fmt(zone.price)}</title>
        ${rect(left,y(zone.high),limit-left,y(zone.low)-y(zone.high),fill(zone.kind === "support" ? "gain" : "risk"))}
        ${line(left,y(zone.price),limit,y(zone.price),`${stroke(color)} ${dash} opacity=".75"`)}</g>`);
      axisLevels.push([zone.price, zone.kind === "support" ? "close-up" : "close-down", name]);
    }
  }
  if (state.layers.rr) {
    const actualEntry = review ? at(rr.entryDay) : -1;
    const actualExit = review ? at(rr.exitDay) : -1;
    const left = actualEntry >= 0 ? x(actualEntry) : x(Math.max(0,focus - Math.max(1,Math.round(46/step))));
    const end = review && actualExit >= 0 ? Math.max(left + step * .35, x(actualExit)) : right;
    const labelY = width > 520 ? y(rr.target) + 13 : y(rr.target) + 10;
    markup.push(`<g>
      <title>${review ? "帳本成交" : "情境估算"} · 入場 $${fmt(rr.entry)} · 停損 $${fmt(rr.stop)} · 目標 $${fmt(rr.target)} · ${fmt(riskReward(rr),1)}R</title>
      ${rect(left,y(rr.target),end-left,y(rr.entry)-y(rr.target),`${fill("gain")} ${stroke("up")} stroke-opacity=".65"`)}
      ${rect(left,y(rr.entry),end-left,y(rr.stop)-y(rr.entry),`${fill("risk")} ${stroke("down")} stroke-opacity=".65"`)}
      ${label(end-4,labelY,`${fmt(riskReward(rr),0)}R`,'text-anchor="end" class="point-label"')}
    </g>`);
  }
  if (state.layers.dtl && view.dtl) {
    const [first, second] = view.dtl;
    const a = at(first.day), b = at(second.day);
    if (a >= 0 && b > a) {
      const endValue = second.price + (second.price - first.price) * (focus - b) / (b - a);
      markup.push(line(x(a),y(first.price),x(focus),y(endValue),`${stroke("purple")} ${dash} stroke-width="1.5"`));
    }
  }
  return markup.join("");
}

function patternMarks(g, info) {
  const {x,y,step} = g;
  const {view, rows, review, rr, focus} = info;
  const at = (day) => rows.findIndex(row => state.weekly
    ? row.start <= day && day <= row.day : row.day === day);
  const items = [];
  if (state.layers.patterns) {
    let lastEnd = -Infinity;
    for (const [i, leg] of view.legs.entries()) {
      const a = at(leg.high.day), b = at(leg.low.day);
      if (a < 0 || b < a || b > focus) continue;
      const x1 = x(a) - (a === b ? step * .29 : 0);
      const x2 = x(b) + (a === b ? step * .29 : 0);
      const y1 = y(leg.high.price), y2 = y(leg.low.price);
      const arc = Math.max(y1,y2) + 8;
      const d = `M${x1} ${y1} C${x1+(x2-x1)*.22} ${arc} ${x1+(x2-x1)*.72} ${arc} ${x2} ${y2}`;
      const canLabel = (x1+x2)/2 - lastEnd >= 58;
      const depth = `T${i+1} ${fmt(leg.depth*100,1)}%`;
      const days = Math.round((Date.parse(leg.low.day) - Date.parse(leg.high.day)) / 86400000);
      items.push(`<g><title>${depth} · ${fmt(days/7,1)} 週 · ${leg.high.day} → ${leg.low.day}</title>
        <path d="${d}" fill="none" ${stroke("gold")} stroke-width="1.45" stroke-linecap="round"/>
        ${canLabel ? label((x1+x2)/2,arc+11,depth,'text-anchor="middle" class="point-label"') : ""}</g>`);
      if (canLabel) lastEnd = (x1+x2)/2;
    }
  }
  let lastMark = -Infinity;
  rows.forEach((row,i) => {
    if (i > focus) return;
    const signal = review && state.weekly && i === focus ? view.weekly[view.weeklyRef] : row;
    if (signal.day > view.cutoff) return;
    if (state.layers.patterns && signal.dot) {
      items.push(`<g><title>RS 藍點 · ${signal.day}</title>${circle(x(i),y(row.high)-7,3.4,'fill="#2962ff" stroke="#fff" stroke-width="1.1"')}</g>`);
    }
    if (state.layers.flow && (signal.pp || signal.reclaim != null) && x(i) - lastMark >= 22) {
      const text = signal.pp && signal.reclaim != null ? "PP/U&R" : signal.pp ? "PP" : "U&R";
      items.push(`<g><title>${text} · ${signal.day}</title>${label(x(i),y(row.low)+12,text,'text-anchor="middle" class="point-label"')}</g>`);
      lastMark = x(i);
    }
  });
  if (review) {
    for (const [day, price, caption, color] of [[rr.entryDay,rr.entry,"買入","up"],[rr.exitDay,rr.exit,"出場","down"]]) {
      const i = at(day);
      if (i < 0) continue;
      items.push(`<g><title>${day} ${caption} $${fmt(price)}</title>
        ${circle(x(i),y(price),4,`${fill(color)} stroke="#fff" stroke-width="1"`)}
        ${label(x(i),y(price)-9,caption,'text-anchor="middle" class="point-label"')}</g>`);
    }
  }
  return items.join("");
}


function renderChart(info=snapshot()) {
  const {view, rows, review, focus, rr, ref} = info;
  const width = Math.max(220, chart.clientWidth);
  const height = Math.max(420, chart.clientHeight);
  const x0 = 12, right = width - 68, top = 14;
  const priceBottom = Math.round(height * .69);
  const volTop = priceBottom + 13, volBottom = Math.round(height * .845);
  const rsTop = volBottom + 12, rsBottom = height - 24;
  const step = (right - x0) / (rows.length + 1);
  const x = i => x0 + (i + .5) * step;
  const allowed = rows.map(row => row.day <= view.cutoff);
  const values = rows.flatMap((row,i) => [
    row.high, row.low,
    ...(state.layers.ma && allowed[i] ? row.mas.filter(v => v != null) : []),
    ...(state.layers.avwap && row.avwap != null ? [row.avwap] : []),
  ]);
  if (state.layers.zones) values.push(...view.zones.flatMap(zone => [zone.low, zone.high]));
  if (state.layers.rr) values.push(rr.stop, rr.target);
  if (review) values.push(rr.entry,rr.exit,ref.close);
  const floor = Math.min(...values), ceiling = Math.max(...values);
  const pad = Math.max((ceiling - floor) * .08, floor * .002);
  const lo = floor - pad, hi = ceiling + pad;
  const y = price => priceBottom - (price - lo) / (hi - lo) * (priceBottom - top);
  const maxVolume = Math.max(...rows.map(row => row.volume), 1);
  const volY = vol => volBottom - (vol / maxVolume) * (volBottom - volTop - 10);
  const ratios = rows.filter((_,i) => allowed[i]).map(row => row.rs).concat(ref.rs);
  const rsMin = Math.min(...ratios), rsMax = Math.max(...ratios);
  const rsPad = Math.max((rsMax - rsMin) * .08, rsMax * .002);
  const rsY = value => rsBottom - 5 - (value - rsMin + rsPad) / (rsMax - rsMin + rsPad * 2) * (rsBottom - rsTop - 12);
  const g = {x0,right,top,priceBottom,rsBottom, width, height, x,y,lo,hi,step};
  const candleWidth = clamp(step * .66,1,13);
  const axisLevels = [];
  if (state.layers.avwap) axisLevels.push([view.avwap, "close-up", "Auto-AVWAP"]);
  const overlays = annotations(g,info,axisLevels);
  const [priceGrid,pills] = pricePills(g, rows, info, axisLevels);
  const ticks = [];
  const frequency = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor((right - x0)/76))));
  for (let i=0; i<rows.length; i+=frequency) {
    if (x(i) > right - 28 || (i && x(i) < x0 + 25)) continue;
    const date = rows[i].day.slice(5);
    ticks.push(line(x(i), top, x(i), rsBottom, 'class="grid"'));
    ticks.push(label(x(i) + (i === 0 ? 4 : 0), height - 8, date, i === 0 ? "" : 'text-anchor="middle"'));
  }

  const futureLeft = review ? x(focus) + step * (state.weekly ? -.5 : .5) : right;
  const candles = [], volumes = [];
  for (const [i,row] of rows.entries()) {
    const color = row.close >= row.open ? "up" : "down";
    const partial = state.weekly && !row.complete;
    const body = rect(x(i)-candleWidth/2,y(Math.max(row.open,row.close)),
      candleWidth,Math.max(1,Math.abs(y(row.open)-y(row.close))),
      partial ? `${fill("bg")} ${stroke(color)} ${dash}` : fill(color));
    candles.push(`<g opacity="${allowed[i] ? 1 : .72}">${line(x(i),y(row.high),x(i),y(row.low),`${stroke(color)} class="wick"`)}${body}</g>`);
    const volumeRatio = allowed[i] ? row.volumeRatio : null;
    const breakout = volumeRatio >= 1.4 && row.change > 0;
    const dry = volumeRatio != null && volumeRatio < .75;
    const volumeColor = breakout ? "up" : dry ? "purple" : color;
    const volOpacity = partial ? .27 : breakout ? .95 : dry ? .8 : .45;
    volumes.push(`<g><title>${row.day} · ${compact(row.volume)}${volumeRatio != null ? ` · ${fmt(volumeRatio)}×` : ""}</title>
      ${rect(x(i)-candleWidth/2,volY(row.volume),candleWidth,volBottom-volY(row.volume),
        `${fill(volumeColor)} opacity="${volOpacity}"`)}</g>`);
  }

  const rsLine = seriesPath(rows, row => row.day <= view.cutoff ? row.rs : null, x, rsY, "a1");
  const rsPoint = review && state.weekly && !ref.complete
    ? circle(x(focus),rsY(ref.rs),2.5,fill("a1")) : "";
  const mas = state.layers.ma ? ["a1","a2","a3"].map((color,j) =>
    seriesPath(rows, row => row.day <= view.cutoff ? row.mas[j] : null, x, y, color)).join("") : "";
  const avwap = state.layers.avwap ? seriesPath(rows,row => row.avwap,x,y,"cyan",true) : "";
  const avwapIndex = rows.findLastIndex(row => row.avwap != null);
  const avwapEnd = state.layers.avwap && view.avwap != null ? circle(
    x(Math.max(focus,avwapIndex)),y(view.avwap),2.45,fill("cyan")) : "";
  chart.setAttribute("viewBox", `0 0 ${width} ${height}`);
  chart.innerHTML = `
    <defs><clipPath id="prices"><rect x="${x0}" y="${top}" width="${right-x0}" height="${priceBottom-top}"/></clipPath></defs>
    ${rect(x0,top,right-x0,rsBottom-top,'fill="transparent"')}
    ${review ? rect(futureLeft,top,right-futureLeft,rsBottom-top,`${fill("raised")} opacity=".42"`) : ""}
    ${priceGrid}${ticks.join("")}
    ${line(right,top,right,rsBottom,stroke("border"))}
    ${line(x0,volTop-4,right,volTop-4,stroke("border"))}
    ${line(x0,rsTop-4,right,rsTop-4,stroke("border"))}
    ${line(x0,rsBottom,right,rsBottom,stroke("border"))}
    <g clip-path="url(#prices)">${overlays}${mas}${candles.join("")}${avwap}${avwapEnd}${patternMarks(g,info)}</g>
    ${volumes.join("")}
    ${rsLine}${rsPoint}
    ${label(x0+3,volTop+8,"成交量",'class="svg-heading"')}
    ${label(x0+3,rsTop+8,"RS vs SPY",'class="svg-heading"')}
    ${label(right+8,volTop+13,compact(maxVolume))}
    ${label(right+8,rsTop+11,fmt(ref.rs,3))}
    ${review ? line(futureLeft,top,futureLeft,rsBottom,`${stroke("hover")} ${dash}`) : ""}
    ${pills}
    <g id="crosshair" pointer-events="none"></g>`;
  geometry = {...g, rows, ref, cutoff:view.cutoff};
  renderLegend(ref, view.cutoff);
}

function renderLegend(row, cutoff) {
  const names = state.weekly ? ["10W","30W","40W"] : ["EMA21","SMA50","SMA200"];
  const past = row.day <= cutoff;
  const averages = state.layers.ma && past
    ? names.map((name,i) => `<span style="color:${ink(`a${i+1}`)}">${name} ${fmt(row.mas[i])}</span>`).join("")
    : "";
  const flags = state.layers.avwap && row.avwap != null ? `<span style="color:${ink("cyan")}">AVWAP ${fmt(row.avwap)}</span>` : "";
  byId("legend").innerHTML = `<span><b>${row.day}</b></span>
    <span>O <b>${fmt(row.open)}</b></span><span>H <b>${fmt(row.high)}</b></span>
    <span>L <b>${fmt(row.low)}</b></span><span>C <b>${fmt(row.close)}</b></span>
    <span class="${row.change >= 0 ? "good" : "bad"}">${pct(row.change)}</span><span>V <b>${compact(row.volume)}</b></span>
    ${averages}${past ? `<span>RS <b>${fmt(row.rs,4)}</b></span>` : ""}${flags}`;
}

function moveCrosshair() {
  frame = 0;
  if (!pendingPointer || !geometry) return;
  const g = geometry;
  const bounds = chart.getBoundingClientRect();
  const px = (pendingPointer.x - bounds.left) * g.width / bounds.width;
  const py = (pendingPointer.y - bounds.top) * g.height / bounds.height;
  if (px < g.x0 || px > g.right || py < g.top || py > g.rsBottom) {
    resetCrosshair();
    return;
  }
  const index = clamp(Math.floor((px-g.x0)/g.step),0,g.rows.length-1);
  const row = g.rows[index];
  const x = g.x(index);
  const dateWidth = 78;
  const dateX = clamp(x-dateWidth/2,g.x0,g.right-dateWidth);
  const price = g.hi - (py-g.top)/(g.priceBottom-g.top)*(g.hi-g.lo);
  const guide = `${stroke("hover")} ${dash}`;
  byId("crosshair").innerHTML = `${line(x,g.top,x,g.rsBottom,guide)}
    ${py <= g.priceBottom ? `${line(g.x0,py,g.right,py,guide)}
      ${rect(g.right+3,py-8,g.width-g.right-6,16,`${fill("close-up")} rx="2"`)}
      ${label(g.right+(g.width-g.right)/2,py+4,fmt(price),'class="on-pill" text-anchor="middle"')}` : ""}
    ${rect(dateX,g.rsBottom+3,dateWidth,18,`${fill("raised")} rx="2" ${stroke("border")}`)}
    ${label(dateX+dateWidth/2,g.rsBottom+16,row.day,'text-anchor="middle"')}`;
  renderLegend(row,g.cutoff);
}

function resetCrosshair() {
  pendingPointer = null;
  if (geometry) {
    byId("crosshair").replaceChildren();
    renderLegend(geometry.ref,geometry.cutoff);
  }
}

function render() {
  pendingPointer = null;
  const info = snapshot();
  renderToolbar();
  renderHeader(info);
  renderInspector(info);
  calculate(info);
  renderChart(info);
}

function selectView(index, restoreFocus) {
  state.index = (index + views.length) % views.length;
  state.review = false;
  render();
  if (restoreFocus) document.querySelector(`[data-view="${state.index}"]`).focus({preventScroll:true});
}

function clickedView(event) {
  const button = event.target.closest("[data-view]");
  if (button) selectView(Number(button.dataset.view), true);
}
byId("watchlist").addEventListener("click", clickedView);
byId("replays").addEventListener("click", clickedView);
byId("daily").addEventListener("click", () => { state.weekly = false; render(); });
byId("weekly").addEventListener("click", () => { state.weekly = true; render(); });
byId("review-toggle").addEventListener("click", () => { state.review = !state.review; render(); });
byId("inspector-toggle").addEventListener("click", () => { state.collapsed = !state.collapsed; render(); });
byId("theme").addEventListener("click", () => {
  state.theme = state.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.themeToggled = "true";
  save("theme",state.theme);
  render();
});
byId("layers").addEventListener("click", (event) => {
  const button = event.target.closest("[data-layer]");
  if (!button) return;
  const key = button.dataset.layer;
  state.layers[key] = !state.layers[key];
  save("layers",state.layers);
  render();
  document.querySelector(`[data-layer="${key}"]`).focus({preventScroll:true});
});
for (const id of ["equity","risk","exposure"]) {
  byId(id).addEventListener("input", () => calculate(snapshot()));
  byId(id).addEventListener("change", () => calculate(snapshot()));
}
document.addEventListener("keydown", (event) => {
  const current = document.activeElement;
  if (current?.matches("input,textarea,select,[contenteditable]:not([contenteditable=false])") ||
      event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
  if ([" ","ArrowDown","ArrowUp"].includes(event.key)) {
    event.preventDefault();
    selectView(state.index + (event.key === "ArrowUp" ? -1 : 1), current?.matches("[data-view]"));
  } else if (["1","2","3"].includes(event.key)) {
    event.preventDefault();
    state.flags[views[state.index].id] = Number(event.key);
    save("flags",state.flags);
    renderToolbar();
    if (current?.matches("[data-view]")) document.querySelector(`[data-view="${state.index}"]`).focus({preventScroll:true});
  }
});
chart.addEventListener("pointermove", (event) => {
  pendingPointer = {x:event.clientX,y:event.clientY};
  if (!frame) frame = requestAnimationFrame(moveCrosshair);
});
chart.addEventListener("pointerleave", resetCrosshair);
render();
new ResizeObserver(() => {
  if (geometry?.width !== chart.clientWidth || geometry?.height !== chart.clientHeight) renderChart();
}).observe(chart);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()


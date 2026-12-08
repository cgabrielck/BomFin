"""Generate a TradingView x OpenBB-inspired interactive NVDA JLaw chart demo from real GabFin tape data.

Reads ONLY local verified Parquet data (`runtime/swing-dataset-v1/tape`) and
`runtime/swing-dataset-v1/scoreboard-v1/replay-ledger.json`. Zero fabricated prices,
zero network calls, zero OMS/broker imports.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "services") not in sys.path:
    sys.path.insert(0, str(REPO / "services"))

from gabfin.api.strategies import StrategyLab
from gabfin.indicators.swing import SwingIndicatorEngine
from gabfin.strategies.swing_strategies import evaluate_swing_checklist


def _f(value: Decimal | None, ndigits: int = 2) -> float | None:
    return None if value is None else round(float(value), ndigits)


def _compute_dtl(pivots: list[dict], end_idx: int) -> dict | None:
    """Find the most recent downward-sloping causal trendline (DTL) from confirmed pivot highs."""
    highs = [p for p in pivots if p["kind"] == "high" and p["confirmed_idx"] <= end_idx]
    if len(highs) < 2:
        return None
    for j in range(len(highs) - 1, 0, -1):
        p2 = highs[j]
        for i in range(j - 1, -1, -1):
            p1 = highs[i]
            if p1["price"] > p2["price"] and (p2["idx"] - p1["idx"]) >= 4:
                return {
                    "x1": p1["idx"],
                    "y1": p1["price"],
                    "d1": p1["day"],
                    "x2": p2["idx"],
                    "y2": p2["price"],
                    "d2": p2["day"],
                }
    return None


STAGE2_LABELS = [
    ("close_above_sma50", "股價 > 50MA"),
    ("sma50_above_sma150", "50MA > 150MA"),
    ("sma150_above_sma200", "150MA > 200MA"),
    ("sma50_above_sma200", "50MA > 200MA"),
    ("sma200_slope_positive", "200MA 上揚"),
    ("at_least_30pct_above_52w_low", "距52週低 ≥+30%"),
    ("at_most_25pct_below_52w_high", "距52週高 ≤25%"),
    ("relative_strength_positive", "RS 強於 SPY"),
]


def _build_scene(
    scene_id: str,
    short_label: str,
    title: str,
    subtitle: str,
    badge: str,
    badge_tone: str,
    start_day: date,
    end_day: date,
    all_rows: list[tuple],
    all_nvda_bars: list,
    all_spy_bars: list,
    nvda_trades: list[dict],
    focus_signal_day: str | None = None,
) -> dict:
    window = [(b, pt) for (b, pt) in all_rows if start_day <= b.day <= end_day]
    day_to_idx = {str(b.day): idx for idx, (b, _) in enumerate(window)}

    candles = []
    for idx, (b, pt) in enumerate(window):
        prev_c = float(window[idx - 1][0].close) if idx > 0 else float(b.open)
        chg_pct = round(((float(b.close) / prev_c) - 1.0) * 100.0, 2) if prev_c > 0 else 0.0
        candles.append({
            "i": idx,
            "d": str(b.day),
            "o": _f(b.open, 2),
            "h": _f(b.high, 2),
            "l": _f(b.low, 2),
            "c": _f(b.close, 2),
            "chg": chg_pct,
            "v": round(float(b.volume) / 1_000_000.0, 2),
            "vr": _f(pt.volume_ratio_50, 2),
            "ema10": _f(pt.ema_10, 2),
            "ema21": _f(pt.ema_21, 2),
            "sma50": _f(pt.sma_50, 2),
            "sma150": _f(pt.sma_150, 2),
            "sma200": _f(pt.sma_200, 2),
            "rs": _f(pt.relative_strength_spy * Decimal("100"), 1) if pt.relative_strength_spy is not None else None,
        })

    ref_idx = day_to_idx[focus_signal_day] if focus_signal_day and focus_signal_day in day_to_idx else len(window) - 1
    ref_bar, ref_pt = window[ref_idx]

    # Causal confirmed VCP legs (last 3 most recent for crisp curved arcs)
    vcp_legs = []
    if ref_pt.vcp_tightness and ref_pt.vcp_tightness.legs:
        raw_legs = ref_pt.vcp_tightness.legs[-3:]
        for k, leg in enumerate(raw_legs, 1):
            hi_d = str(leg.high.price_day)
            lo_d = str(leg.low.price_day)
            if hi_d in day_to_idx and lo_d in day_to_idx:
                vcp_legs.append({
                    "label": f"T{k}",
                    "x1": day_to_idx[hi_d],
                    "y1": _f(leg.high.price, 2),
                    "d1": hi_d,
                    "x2": day_to_idx[lo_d],
                    "y2": _f(leg.low.price, 2),
                    "d2": lo_d,
                    "depth_pct": round(float(leg.depth) * 100, 1),
                })

    pivots = []
    seen_pivots = set()
    for _, pt in window:
        if pt.vcp_tightness and pt.vcp_tightness.pivots:
            for p in pt.vcp_tightness.pivots:
                pd = str(p.price_day)
                cd = str(p.confirmed_day)
                key = (p.kind, pd)
                if pd in day_to_idx and cd in day_to_idx and key not in seen_pivots:
                    seen_pivots.add(key)
                    pivots.append({
                        "kind": p.kind,
                        "idx": day_to_idx[pd],
                        "confirmed_idx": day_to_idx[cd],
                        "day": pd,
                        "price": _f(p.price, 2),
                    })
    pivots.sort(key=lambda x: x["idx"])

    scene_trades = []
    for t in nvda_trades:
        if t["entry_day"] in day_to_idx or t["exit_day"] in day_to_idx:
            entry_p = float(t["entry_price"])
            exit_p = float(t["exit_price"])
            pnl = float(t["pnl"])
            init_r = float(t["initial_risk"])
            shares = int(t["shares"])
            r_mult = round(pnl / init_r, 2) if init_r > 0 else None
            pct = round((exit_p / entry_p - 1.0) * 100.0, 2)
            stop_p = round(entry_p - (init_r / shares), 2) if shares > 0 else round(entry_p * 0.93, 2)
            target_2r = round(entry_p + 2.0 * (entry_p - stop_p), 2)
            target_3r = round(entry_p + 3.0 * (entry_p - stop_p), 2)
            scene_trades.append({
                "entry_idx": day_to_idx.get(t["entry_day"]),
                "entry_day": t["entry_day"],
                "entry_price": round(entry_p, 2),
                "exit_idx": day_to_idx.get(t["exit_day"]),
                "exit_day": t["exit_day"],
                "exit_price": round(exit_p, 2),
                "stop_price": stop_p,
                "target_2r": target_2r,
                "target_3r": target_3r,
                "shares": shares,
                "pnl": round(pnl, 2),
                "pct": pct,
                "r_mult": r_mult,
                "reason": t["reason"],
            })

    # Anchored zones (start from anchor_idx -> end_idx, NEVER cluttering old history!)
    zones = []
    u10 = ref_pt.prior_channels.get(10).upper if ref_pt.prior_channels and 10 in ref_pt.prior_channels else None
    d10 = ref_pt.prior_channels.get(10).lower if ref_pt.prior_channels and 10 in ref_pt.prior_channels else None
    rr_box = None
    calc_defaults = None

    if scene_trades and focus_signal_day:
        t = scene_trades[-1]
        pivot_val = _f(u10, 2) or round(t["entry_price"] * 0.985, 2)
        anti_chase = round(pivot_val * 1.03, 2)
        struct_sup = _f(ref_pt.vcp_tightness.last_leg_low, 2) if (ref_pt.vcp_tightness and ref_pt.vcp_tightness.last_leg_low) else (_f(d10, 2) or t["stop_price"])
        anchor_base = vcp_legs[0]["x1"] if vcp_legs else max(0, ref_idx - 25)
        end_zone = min(len(window) - 1, (t["exit_idx"] if t["exit_idx"] is not None else len(window) - 1) + 4)

        zones.append({
            "kind": "resistance",
            "label": "阻力 / Pivot",
            "x1": max(0, ref_idx - 16),
            "x2": min(len(window) - 1, (t["entry_idx"] or ref_idx) + 12),
            "low": pivot_val,
            "high": anti_chase,
            "line_price": pivot_val,
            "sub_label": "+3% 禁追高帶",
        })
        zones.append({
            "kind": "support",
            "label": "結構支撐",
            "x1": anchor_base,
            "x2": end_zone,
            "low": min(struct_sup, t["stop_price"]),
            "high": max(struct_sup, t["stop_price"]),
            "line_price": struct_sup,
            "sub_label": "最後收縮低點",
        })

        reward_top = max(t["exit_price"], t["target_2r"]) if t["pnl"] > 0 else t["target_3r"]
        rr_ratio = round((reward_top - t["entry_price"]) / max(t["entry_price"] - t["stop_price"], 0.01), 2)
        rr_box = {
            "x1": t["entry_idx"] if t["entry_idx"] is not None else ref_idx,
            "x2": t["exit_idx"] if t["exit_idx"] is not None else min(len(window) - 1, ref_idx + 18),
            "entry": t["entry_price"],
            "stop": t["stop_price"],
            "target": round(reward_top, 2),
            "target_2r": t["target_2r"],
            "rr": rr_ratio,
            "risk_pct": round((1.0 - t["stop_price"] / t["entry_price"]) * 100.0, 2),
            "reward_pct": round((reward_top / t["entry_price"] - 1.0) * 100.0, 2),
            "realized_r": t["r_mult"],
            "is_win": t["pnl"] > 0,
        }
        calc_defaults = {
            "entry": t["entry_price"],
            "stop": t["stop_price"],
            "pivot": pivot_val,
            "anti_chase": anti_chase,
            "support": struct_sup,
            "actionable": True,
        }
    else:
        # Live defensive scene up to 2026-12-04: anchored recent resistance & swing support zones
        recent_highs = [p for p in pivots if p["kind"] == "high" and p["idx"] >= len(window) - 45]
        recent_lows = [p for p in pivots if p["kind"] == "low" and p["idx"] >= len(window) - 45]
        close_now = float(ref_bar.close)
        above_res = sorted([p for p in recent_highs if p["price"] > close_now], key=lambda x: x["price"])
        below_sup = sorted([p for p in recent_lows if p["price"] < close_now], key=lambda x: x["price"])
        if above_res:
            r0 = above_res[0]
            zones.append({
                "kind": "resistance",
                "label": "近端反彈阻力",
                "x1": r0["idx"],
                "x2": len(window) - 1,
                "low": round(r0["price"] * 0.985, 2),
                "high": r0["price"],
                "line_price": r0["price"],
                "sub_label": f"形成於 {r0['day']}",
            })
        if len(above_res) >= 2:
            r1 = above_res[1]
            zones.append({
                "kind": "resistance2",
                "label": "強阻力區",
                "x1": r1["idx"],
                "x2": len(window) - 1,
                "low": round(r1["price"] * 0.985, 2),
                "high": r1["price"],
                "line_price": r1["price"],
                "sub_label": f"形成於 {r1['day']}",
            })
        if below_sup:
            s0 = below_sup[-1]
            zones.append({
                "kind": "support",
                "label": "前低關鍵支撐",
                "x1": s0["idx"],
                "x2": len(window) - 1,
                "low": s0["price"],
                "high": round(s0["price"] * 1.015, 2),
                "line_price": s0["price"],
                "sub_label": f"形成於 {s0['day']}",
            })
        calc_defaults = {
            "entry": close_now,
            "stop": below_sup[-1]["price"] if below_sup else round(close_now * 0.93, 2),
            "pivot": above_res[0]["price"] if above_res else None,
            "anti_chase": None,
            "support": below_sup[-1]["price"] if below_sup else None,
            "actionable": False,
        }

    nvda_slice = [b for b in all_nvda_bars if b.day <= ref_bar.day]
    spy_slice = [b for b in all_spy_bars if b.day <= ref_bar.day]
    chk = evaluate_swing_checklist("NVDA", nvda_slice, spy_slice)
    s2 = chk["stage2"]
    s2_items = [{"label": lbl, "ok": bool(s2["checks"].get(key))} for key, lbl in STAGE2_LABELS]

    dtl = _compute_dtl(pivots, ref_idx)

    # Concise plain-Chinese takeaway
    if scene_trades and focus_signal_day:
        t = scene_trades[-1]
        if t["pnl"] > 0:
            summary = f"{t['entry_day']} 次日開盤 ${t['entry_price']:.2f} 突破進場，硬停損 ${t['stop_price']:.2f}；{t['exit_day']} 出場 ${t['exit_price']:.2f}（{t['reason']}），淨獲利 +{t['pct']:.1f}%（+{t['r_mult']:.2f}R）。"
        else:
            summary = f"{t['entry_day']} 突破進場 ${t['entry_price']:.2f} 後跌破結構，{t['exit_day']} 精準觸發硬停損 ${t['exit_price']:.2f}（{t['pct']:.1f}% / {t['r_mult']:.2f}R），把看錯的代價鎖死在 1R 內。"
    else:
        summary = f"截至 {ref_bar.day} 收盤 ${float(ref_bar.close):.2f} 跌破 SMA50（${_f(ref_pt.sma_50, 2):.2f}）與 SMA200（${_f(ref_pt.sma_200, 2):.2f}），大盤 SPY 亦低於 200MA；系統硬性攔截「禁止逆勢撈底」。"

    return {
        "id": scene_id,
        "short_label": short_label,
        "title": title,
        "subtitle": subtitle,
        "badge": badge,
        "badge_tone": badge_tone,
        "as_of": str(ref_bar.day),
        "ref_idx": ref_idx,
        "candles": candles,
        "vcp_legs": vcp_legs,
        "zones": zones,
        "rr_box": rr_box,
        "dtl": dtl,
        "trades": scene_trades,
        "stage2_points": s2["points"],
        "stage2_pass": s2["pass"],
        "stage2_items": s2_items,
        "rs_pct": _f(ref_pt.relative_strength_spy * Decimal("100"), 1) if ref_pt.relative_strength_spy is not None else None,
        "vr50": _f(ref_pt.volume_ratio_50, 2),
        "rsi2": _f(ref_pt.rsi_2, 1),
        "calc": calc_defaults,
        "summary": summary,
    }


def main() -> None:
    lab = StrategyLab(REPO / "runtime/swing-dataset-v1", REPO / "runtime/strategy-preferences.json")
    cutoff = datetime(2026, 12, 5, tzinfo=timezone.utc)
    nvda_bars = list(lab.bars("NVDA", cutoff).bars)
    spy_bars = list(lab.bars("SPY", cutoff).bars)
    spy_map = {b.day: b for b in spy_bars}

    engine = SwingIndicatorEngine()
    all_rows = [(b, engine.update(b, spy_map.get(b.day))) for b in nvda_bars]

    ledger = json.loads((REPO / "runtime/swing-dataset-v1/scoreboard-v1/replay-ledger.json").read_text(encoding="utf-8"))
    nvda_trades = [t for t in ledger["continuous"]["stage2_vcp_breakout"]["trades"] if t["symbol"] == "NVDA"]

    scenes = [
        _build_scene(
            scene_id="vcp_2023",
            short_label="2023 VCP 大賺 (+7.17R)",
            title="NVDA · 日線 · JLaw Stage 2 / VCP",
            subtitle="2023-03-01 至 2023-07-28 · 三段收縮 -6.7% → -6.3% → -4.0% · 1.80× 放量突破",
            badge="經典勝單 +50.2% (+7.17R)",
            badge_tone="success",
            start_day=date(2023, 3, 1),
            end_day=date(2023, 7, 28),
            all_rows=all_rows,
            all_nvda_bars=nvda_bars,
            all_spy_bars=spy_bars,
            nvda_trades=nvda_trades,
            focus_signal_day="2023-05-18",
        ),
        _build_scene(
            scene_id="vcp_2024",
            short_label="2024 均線鎖利 (+2.26R)",
            title="NVDA · 日線 · JLaw Stage 2 / VCP",
            subtitle="2024-03-01 至 2024-07-12 · 突破後沿 EMA21 上行，收破 EMA21 紀律出場",
            badge="均線鎖利 +15.8% (+2.26R)",
            badge_tone="success",
            start_day=date(2024, 3, 1),
            end_day=date(2024, 7, 12),
            all_rows=all_rows,
            all_nvda_bars=nvda_bars,
            all_spy_bars=spy_bars,
            nvda_trades=nvda_trades,
            focus_signal_day="2024-05-23",
        ),
        _build_scene(
            scene_id="stop_2025",
            short_label="2025 硬停損保命 (-1.01R)",
            title="NVDA · 日線 · JLaw 硬停損風控",
            subtitle="2025-08-01 至 2025-11-28 · 假突破觸及硬停損，把虧損鎖在 1R 內",
            badge="風控停損 -7.1% (-1.01R)",
            badge_tone="warning",
            start_day=date(2025, 8, 1),
            end_day=date(2025, 11, 28),
            all_rows=all_rows,
            all_nvda_bars=nvda_bars,
            all_spy_bars=spy_bars,
            nvda_trades=nvda_trades,
            focus_signal_day="2025-10-28",
        ),
        _build_scene(
            scene_id="live_2026",
            short_label="2026-12-04 最新 (禁買)",
            title="NVDA · 日線 · 最新實況檢核",
            subtitle="2026-08-03 至 2026-12-04 · Stage 2 僅 1/8、跌破 50/200MA，系統亮紅旗空手",
            badge="Stage 4 禁買紅旗",
            badge_tone="danger",
            start_day=date(2026, 8, 3),
            end_day=date(2026, 12, 4),
            all_rows=all_rows,
            all_nvda_bars=nvda_bars,
            all_spy_bars=spy_bars,
            nvda_trades=[],
            focus_signal_day=None,
        ),
    ]

    html = _render_html(scenes)
    out_dir = REPO / "runtime/demos"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "nvda-jlaw-demo.html"
    out_path.write_text(html, encoding="utf-8")
    print(json.dumps({
        "output": str(out_path),
        "bytes": len(html.encode("utf-8")),
        "scenes": [{k: s[k] for k in ("id", "as_of", "stage2_points", "stage2_pass")} for s in scenes],
    }, ensure_ascii=False))


def _render_html(scenes: list[dict]) -> str:
    payload = json.dumps(scenes, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>GabFin × TradingView / OpenBB 風格 NVDA JLaw 圖表 Demo</title>
<style>
  * {{ box-sizing: border-box; }}
  :root {{
    --tv-bg: #131722;
    --tv-surface: #1e222d;
    --tv-surface-2: #242938;
    --tv-border: #2a2e39;
    --tv-text: #d1d4dc;
    --tv-muted: #787b86;
    --tv-up: #26a69a;
    --tv-down: #ef5350;
    --tv-blue: #2962ff;
    --tv-amber: #ff9800;
    --tv-purple: #ab47bc;
  }}
  html, body {{
    margin: 0;
    padding: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Trebuchet MS", "Segoe UI", "PingFang TC", "Microsoft JhengHei", sans-serif;
    color: var(--tv-text);
    font-size: 12.5px;
    line-height: 1.4;
  }}
  .shell {{
    background: var(--tv-bg);
    border: 1px solid var(--tv-border);
    border-radius: 8px;
    overflow: hidden;
  }}
  /* Top TradingView-style toolbar */
  .toolbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 8px 12px;
    background: var(--tv-surface);
    border-bottom: 1px solid var(--tv-border);
    flex-wrap: wrap;
  }}
  .tabs {{ display: flex; gap: 4px; flex-wrap: wrap; }}
  .tab {{
    background: transparent;
    color: var(--tv-muted);
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 5px 9px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    font-family: inherit;
    transition: background 0.12s, color 0.12s;
  }}
  .tab:hover {{ color: var(--tv-text); background: var(--tv-surface-2); }}
  .tab.active {{
    background: rgba(41, 98, 255, 0.16);
    color: #5b9cf6;
    border-color: rgba(41, 98, 255, 0.45);
  }}
  .pill-badge {{
    font-size: 11.5px;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 4px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-variant-numeric: tabular-nums;
  }}
  .pill-success {{ background: rgba(38,166,154,0.16); color: #26a69a; border: 1px solid rgba(38,166,154,0.4); }}
  .pill-warning {{ background: rgba(255,152,0,0.16); color: #ffb74d; border: 1px solid rgba(255,152,0,0.4); }}
  .pill-danger  {{ background: rgba(239,83,80,0.16); color: #ef5350; border: 1px solid rgba(239,83,80,0.4); }}

  /* OpenBB-style split workspace: Chart (left) + Inspector (right) */
  .workspace {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) 232px;
  }}
  .chart-col {{
    display: flex;
    flex-direction: column;
    min-width: 0;
    border-right: 1px solid var(--tv-border);
  }}
  .layer-bar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 6px 12px;
    border-bottom: 1px solid var(--tv-border);
    background: var(--tv-bg);
    flex-wrap: wrap;
  }}
  .chips {{ display: flex; gap: 5px; flex-wrap: wrap; }}
  .chip {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 8px;
    border-radius: 4px;
    font-size: 11.5px;
    font-weight: 600;
    cursor: pointer;
    border: 1px solid var(--tv-border);
    background: var(--tv-surface);
    color: var(--tv-muted);
    user-select: none;
  }}
  .chip.on {{
    color: var(--tv-text);
    border-color: #434a5c;
    background: var(--tv-surface-2);
  }}
  .dot {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}

  /* TradingView floating OHLCV + MA legend */
  .tv-legend {{
    padding: 8px 12px 2px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-variant-numeric: tabular-nums;
  }}
  .tv-legend-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 9px;
    font-size: 11.5px;
  }}
  .sym-name {{ font-family: inherit; font-weight: 700; font-size: 13px; color: #f1f5f9; }}
  .ma-legend {{ font-size: 11px; color: var(--tv-muted); }}

  .canvas-wrap {{
    position: relative;
    width: 100%;
    height: 430px;
    background: var(--tv-bg);
  }}
  .canvas-wrap svg {{ display: block; width: 100%; height: 100%; cursor: crosshair; }}

  /* Right OpenBB Inspector */
  .inspector {{
    background: var(--tv-surface);
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 11px;
  }}
  .ins-sec-title {{
    font-size: 11px;
    font-weight: 700;
    color: var(--tv-muted);
    letter-spacing: 0.04em;
    margin: 0 0 6px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .s2-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 4px;
  }}
  .s2-pill {{
    font-size: 10.5px;
    padding: 3px 6px;
    border-radius: 4px;
    background: var(--tv-bg);
    border: 1px solid var(--tv-border);
    display: flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .s2-ok {{ color: #26a69a; }}
  .s2-no {{ color: #ef5350; opacity: 0.8; }}

  .calc-box {{
    background: var(--tv-bg);
    border: 1px solid var(--tv-border);
    border-radius: 6px;
    padding: 9px;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .calc-inputs {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }}
  .field label {{ display: block; font-size: 10.5px; color: var(--tv-muted); margin-bottom: 2px; }}
  .field input, .field select {{
    width: 100%;
    background: var(--tv-surface);
    border: 1px solid var(--tv-border);
    color: var(--tv-text);
    border-radius: 4px;
    padding: 4px 6px;
    font-size: 11.5px;
    font-family: ui-monospace, monospace;
    font-variant-numeric: tabular-nums;
  }}
  .kv-row {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    font-size: 11.5px;
    padding: 2px 0;
  }}
  .kv-row span:first-child {{ color: var(--tv-muted); }}
  .kv-row strong {{ font-family: ui-monospace, monospace; font-variant-numeric: tabular-nums; }}
  .summary-box {{
    background: var(--tv-bg);
    border: 1px solid var(--tv-border);
    border-left: 3px solid var(--tv-blue);
    border-radius: 4px;
    padding: 8px 9px;
    font-size: 11.5px;
    color: var(--tv-text);
    line-height: 1.48;
  }}
  .summary-box.danger {{ border-left-color: var(--tv-down); }}
  .summary-box.success {{ border-left-color: var(--tv-up); }}
  .summary-box.warning {{ border-left-color: var(--tv-amber); }}

  .foot {{
    padding: 7px 12px;
    border-top: 1px solid var(--tv-border);
    background: var(--tv-surface);
    font-size: 11px;
    color: var(--tv-muted);
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 6px;
  }}
  @media (max-width: 680px) {{
    .workspace {{ grid-template-columns: 1fr; }}
    .chart-col {{ border-right: none; border-bottom: 1px solid var(--tv-border); }}
    .canvas-wrap {{ height: 360px; }}
  }}
</style>
</head>
<body>
<div class="shell">
  <div class="toolbar">
    <div class="tabs" id="sceneTabs"></div>
    <span class="pill-badge" id="sceneBadge"></span>
  </div>

  <div class="workspace">
    <div class="chart-col">
      <div class="layer-bar">
        <div class="chips" id="layerChips"></div>
      </div>

      <div class="tv-legend" id="tvLegend"></div>
      <div class="canvas-wrap" id="chartWrap"></div>
    </div>

    <aside class="inspector">
      <div>
        <div class="ins-sec-title">
          <span>JLAW STAGE 2 體檢</span>
          <span id="s2Score" style="font-family:ui-monospace,monospace;"></span>
        </div>
        <div class="s2-grid" id="s2Grid"></div>
      </div>

      <div>
        <div class="ins-sec-title">
          <span>1% 風險倉位計算器</span>
          <span style="font-size:10px;color:#5b9cf6;">即時連動</span>
        </div>
        <div class="calc-box">
          <div class="calc-inputs">
            <div class="field">
              <label for="inEquity">帳戶資金 ($)</label>
              <input id="inEquity" type="number" value="100000" step="10000" min="5000" />
            </div>
            <div class="field">
              <label for="inRisk">單筆風險</label>
              <select id="inRisk">
                <option value="0.005">0.5% 保守</option>
                <option value="0.01" selected>1.0% 標準</option>
                <option value="0.015">1.5% 進取</option>
              </select>
            </div>
          </div>
          <div id="calcMetrics"></div>
        </div>
      </div>

      <div>
        <div class="ins-sec-title"><span>因果實測裁決</span></div>
        <div class="summary-box" id="summaryBox"></div>
      </div>
    </aside>
  </div>

  <div class="foot">
    <span>資料來源：GabFin Massive 真實 NVDA/SPY 日線（嚴格無前視 · t收盤訊號 / t+1開盤成交）</span>
    <span>模擬風格：TradingView lightweight-charts 5.3 + OpenBB Inspector</span>
  </div>
</div>

<script>
const SCENES = {payload};
let activeSceneIdx = 0;
let hoverIdx = null;
const layers = {{
  zones: true,
  rr: true,
  vcp: true,
  ma: true,
  dtl: false,
}};

const layerDefs = [
  ['zones', '支撐 / 阻力帶', '#ff9800'],
  ['rr', '盈虧比 R:R 框', '#26a69a'],
  ['vcp', 'VCP 弧形收縮', '#ab47bc'],
  ['ma', '均線 (21/50/200)', '#2962ff'],
  ['dtl', 'DTL 趨勢線', '#38bdf8'],
];

const tabsEl = document.getElementById('sceneTabs');
SCENES.forEach((s, idx) => {{
  const btn = document.createElement('button');
  btn.className = 'tab' + (idx === 0 ? ' active' : '');
  btn.textContent = s.short_label;
  btn.onclick = () => {{
    activeSceneIdx = idx;
    hoverIdx = null;
    document.querySelectorAll('.tab').forEach((b, i) => b.classList.toggle('active', i === idx));
    render();
  }};
  tabsEl.appendChild(btn);
}});

const chipsEl = document.getElementById('layerChips');
layerDefs.forEach(([key, label, color]) => {{
  const el = document.createElement('span');
  el.className = 'chip' + (layers[key] ? ' on' : '');
  el.innerHTML = `<span class="dot" style="background:${{color}}"></span>${{label}}`;
  el.onclick = () => {{
    layers[key] = !layers[key];
    el.classList.toggle('on', layers[key]);
    render();
  }};
  chipsEl.appendChild(el);
}});

document.getElementById('inEquity').addEventListener('input', updateCalc);
document.getElementById('inRisk').addEventListener('change', updateCalc);

function updateLegend(s, c) {{
  const col = c.chg >= 0 ? '#26a69a' : '#ef5350';
  const sign = c.chg >= 0 ? '+' : '';
  document.getElementById('tvLegend').innerHTML = `
    <div class="tv-legend-row">
      <span class="sym-name">${{s.title}}</span>
      <span style="color:#787b86">${{c.d}}</span>
      <span>開 <strong style="color:${{col}}">${{c.o.toFixed(2)}}</strong></span>
      <span>高 <strong style="color:${{col}}">${{c.h.toFixed(2)}}</strong></span>
      <span>低 <strong style="color:${{col}}">${{c.l.toFixed(2)}}</strong></span>
      <span>收 <strong style="color:${{col}}">${{c.c.toFixed(2)}} (${{sign}}${{c.chg.toFixed(2)}}%)</strong></span>
      <span>量 <strong>${{c.v.toFixed(1)}}M</strong>${{c.vr != null ? ` <span style="color:#787b86">(${{c.vr.toFixed(2)}}×)</span>` : ''}}</span>
    </div>
    <div class="tv-legend-row ma-legend">
      <span style="color:#26a69a">EMA21 ${{c.ema21 != null ? c.ema21.toFixed(2) : '—'}}</span>
      <span style="color:#2962ff">SMA50 ${{c.sma50 != null ? c.sma50.toFixed(2) : '—'}}</span>
      <span style="color:#ff9800">SMA200 ${{c.sma200 != null ? c.sma200.toFixed(2) : '—'}}</span>
      <span style="color:${{(c.rs ?? 0) >= 0 ? '#26a69a' : '#ef5350'}}">RS vs SPY ${{c.rs != null ? (c.rs >= 0 ? '+' : '') + c.rs.toFixed(1) + '%' : '—'}}</span>
    </div>
  `;
}}

function updateCalc() {{
  const s = SCENES[activeSceneIdx];
  const eq = Math.max(1000, Number(document.getElementById('inEquity').value) || 100000);
  const riskFrac = Number(document.getElementById('inRisk').value) || 0.01;
  const c = s.calc;
  const el = document.getElementById('calcMetrics');

  if (!c.actionable) {{
    el.innerHTML = `
      <div class="kv-row"><span>近端阻力位</span><strong style="color:#ff9800">${{c.pivot ? '$' + c.pivot.toFixed(2) : '—'}}</strong></div>
      <div class="kv-row"><span>前低支撐位</span><strong style="color:#5b9cf6">${{c.support ? '$' + c.support.toFixed(2) : '—'}}</strong></div>
      <div class="kv-row"><span>建議操作</span><strong style="color:#ef5350">0 股（空手觀望）</strong></div>
      <div class="kv-row"><span>攔截原因</span><strong style="color:#ef5350">Stage 2 未過關</strong></div>
    `;
    return;
  }}

  const riskPerShare = Math.max(0.01, c.entry - c.stop);
  const riskPct = (riskPerShare / c.entry) * 100;
  const maxRiskUsd = eq * riskFrac;
  const byRisk = Math.floor(maxRiskUsd / riskPerShare);
  const byCap20 = Math.floor((eq * 0.20) / c.entry);
  const shares = Math.max(0, Math.min(byRisk, byCap20));
  const posVal = shares * c.entry;
  const posPct = (posVal / eq) * 100;
  const estLoss = shares * riskPerShare;

  el.innerHTML = `
    <div class="kv-row"><span>Pivot / +3%上限</span><strong style="color:#ff9800">$${{c.pivot.toFixed(2)}} / $${{c.anti_chase.toFixed(2)}}</strong></div>
    <div class="kv-row"><span>入場 / 硬停損</span><strong>$${{c.entry.toFixed(2)}} / <span style="color:#ef5350">$${{c.stop.toFixed(2)}}</span></strong></div>
    <div class="kv-row"><span>單股停損幅度</span><strong style="color:#ef5350">-${{riskPct.toFixed(1)}}%</strong></div>
    <div class="kv-row"><span>建議買入股數</span><strong style="color:#26a69a">${{shares.toLocaleString()}} 股 (${{posPct.toFixed(1)}}%)</strong></div>
    <div class="kv-row"><span>觸停損最大虧損</span><strong style="color:#ef5350">-$${{Math.round(estLoss).toLocaleString()}}</strong></div>
  `;
}}

function render() {{
  const s = SCENES[activeSceneIdx];
  const badge = document.getElementById('sceneBadge');
  badge.textContent = s.badge;
  badge.className = 'pill-badge pill-' + s.badge_tone;

  // Inspector Stage 2 grid
  const s2Score = document.getElementById('s2Score');
  s2Score.textContent = `${{s.stage2_points}} / 8`;
  s2Score.style.color = s.stage2_pass ? '#26a69a' : '#ef5350';
  document.getElementById('s2Grid').innerHTML = s.stage2_items.map(it =>
    `<div class="s2-pill ${{it.ok ? 's2-ok' : 's2-no'}}"><span>${{it.ok ? '●' : '○'}}</span><span>${{it.label}}</span></div>`
  ).join('');

  const sb = document.getElementById('summaryBox');
  sb.textContent = s.summary;
  sb.className = 'summary-box ' + s.badge_tone;
  updateCalc();

  const candles = s.candles;
  const focusIdx = hoverIdx != null ? hoverIdx : s.ref_idx;
  updateLegend(s, candles[focusIdx] || candles[candles.length - 1]);

  // SVG viewport sized cleanly for left panel
  const W = 520, H = 430;
  const padL = 8, padR = 58, padT = 14, priceH = 312, volTop = 338, volH = 66;
  const plotW = W - padL - padR;
  const n = candles.length;
  const step = plotW / Math.max(n, 1);
  const cw = Math.max(2, Math.min(6.2, step * 0.66));

  let minP = Infinity, maxP = -Infinity;
  candles.forEach(c => {{
    minP = Math.min(minP, c.l);
    maxP = Math.max(maxP, c.h);
    if (layers.ma) {{
      [c.ema21, c.sma50, c.sma200].forEach(v => {{
        if (v != null) {{ minP = Math.min(minP, v); maxP = Math.max(maxP, v); }}
      }});
    }}
  }});
  if (layers.zones) {{
    s.zones.forEach(z => {{ minP = Math.min(minP, z.low); maxP = Math.max(maxP, z.high); }});
  }}
  if (layers.rr && s.rr_box) {{
    minP = Math.min(minP, s.rr_box.stop);
    maxP = Math.max(maxP, s.rr_box.target);
  }}
  const span = Math.max(maxP - minP, 1);
  minP -= span * 0.07;
  maxP += span * 0.08;

  const xOf = i => padL + (i + 0.5) * step;
  const yOf = p => padT + ((maxP - p) / (maxP - minP)) * priceH;
  const maxV = Math.max(...candles.map(c => c.v), 1);
  const vyOf = v => volTop + volH - (v / maxV) * volH;

  const parts = [];

  // Subtle TradingView grid
  for (let g = 0; g <= 5; g++) {{
    const p = minP + (maxP - minP) * (g / 5);
    const y = yOf(p);
    parts.push(`<line x1="${{padL}}" y1="${{y.toFixed(1)}}" x2="${{W - padR}}" y2="${{y.toFixed(1)}}" stroke="#2a2e39" stroke-opacity="0.55" stroke-width="1"/>`);
    parts.push(`<text x="${{W - padR + 6}}" y="${{(y + 3.5).toFixed(1)}}" fill="#787b86" font-size="10" font-family="ui-monospace,monospace">${{p.toFixed(p >= 100 ? 0 : 1)}}</text>`);
  }}
  for (let t = 0; t < 5; t++) {{
    const idx = Math.min(n - 1, Math.round((t / 4) * (n - 1)));
    const x = xOf(idx);
    parts.push(`<line x1="${{x.toFixed(1)}}" y1="${{padT}}" x2="${{x.toFixed(1)}}" y2="${{volTop + volH}}" stroke="#2a2e39" stroke-opacity="0.32" stroke-width="1"/>`);
    const anchor = t === 0 ? 'start' : (t === 4 ? 'end' : 'middle');
    const tx = t === 0 ? padL : (t === 4 ? W - padR : x);
    parts.push(`<text x="${{tx.toFixed(1)}}" y="${{H - 7}}" text-anchor="${{anchor}}" fill="#787b86" font-size="10" font-family="ui-monospace,monospace">${{candles[idx].d.slice(2)}}</text>`);
  }}

  // 1. Anchored Support & Resistance Zones (LOCAL only, never cluttering old bars!)
  const rightTags = [];
  if (layers.zones && s.zones.length) {{
    s.zones.forEach(z => {{
      const x1 = xOf(z.x1), x2 = xOf(z.x2);
      const yTop = yOf(z.high), yBot = yOf(z.low), yLine = yOf(z.line_price);
      const isRes = z.kind.startsWith('resistance');
      const col = isRes ? '#ff9800' : '#2962ff';
      const fillOp = isRes ? 0.10 : 0.12;
      const zh = Math.max(4, yBot - yTop);
      parts.push(`<rect x="${{x1.toFixed(1)}}" y="${{yTop.toFixed(1)}}" width="${{Math.max(12, x2 - x1).toFixed(1)}}" height="${{zh.toFixed(1)}}" fill="${{col}}" fill-opacity="${{fillOp}}" rx="2"/>`);
      parts.push(`<line x1="${{x1.toFixed(1)}}" y1="${{yLine.toFixed(1)}}" x2="${{x2.toFixed(1)}}" y2="${{yLine.toFixed(1)}}" stroke="${{col}}" stroke-width="1.3" stroke-dasharray="4,3"/>`);
      const lblY = isRes ? yTop - 4 : yBot + 11;
      const lblX = isRes ? (x1 + 3) : (x2 - 3);
      const lblAnchor = isRes ? 'start' : 'end';
      parts.push(`<text x="${{lblX.toFixed(1)}}" y="${{lblY.toFixed(1)}}" text-anchor="${{lblAnchor}}" fill="${{col}}" font-size="9.5" font-weight="700">${{z.label}} $${{z.line_price.toFixed(2)}}</text>`);
      rightTags.push({{ price: z.line_price, color: col, prio: isRes ? 2 : 3 }});
    }});
  }}

  // 2. TradingView Signature Long Position Risk/Reward Box
  if (layers.rr && s.rr_box) {{
    const rr = s.rr_box;
    const x1 = xOf(rr.x1);
    const x2 = Math.max(x1 + 42, xOf(rr.x2));
    const yEntry = yOf(rr.entry);
    const yStop = yOf(rr.stop);
    const yTarget = yOf(rr.target);
    const rw = x2 - x1;

    // Reward Zone (Emerald)
    parts.push(`<rect x="${{x1.toFixed(1)}}" y="${{yTarget.toFixed(1)}}" width="${{rw.toFixed(1)}}" height="${{Math.max(2, yEntry - yTarget).toFixed(1)}}" fill="#26a69a" fill-opacity="0.14" stroke="#26a69a" stroke-opacity="0.45" stroke-width="1"/>`);
    // Risk Zone (Coral)
    parts.push(`<rect x="${{x1.toFixed(1)}}" y="${{yEntry.toFixed(1)}}" width="${{rw.toFixed(1)}}" height="${{Math.max(2, yStop - yEntry).toFixed(1)}}" fill="#ef5350" fill-opacity="0.18" stroke="#ef5350" stroke-opacity="0.55" stroke-width="1"/>`);
    // Entry midline
    parts.push(`<line x1="${{x1.toFixed(1)}}" y1="${{yEntry.toFixed(1)}}" x2="${{x2.toFixed(1)}}" y2="${{yEntry.toFixed(1)}}" stroke="#d1d4dc" stroke-width="1" stroke-dasharray="2,2"/>`);

    // Centered R:R floating pill inside box
    const midX = x1 + rw / 2;
    const pillText = rr.realized_r != null
      ? `實測 ${{rr.realized_r >= 0 ? '+' : ''}}${{rr.realized_r}}R · 風險 -${{rr.risk_pct.toFixed(1)}}%`
      : `R:R 1:${{rr.rr}} · 風險 -${{rr.risk_pct.toFixed(1)}}%`;
    const pillW = Math.min(rw + 40, Math.max(108, pillText.length * 6.8));
    const px = Math.min(W - padR - pillW - 4, Math.max(padL + 4, midX - pillW / 2));
    const py = yEntry - 9;
    parts.push(`<rect x="${{px.toFixed(1)}}" y="${{py.toFixed(1)}}" width="${{pillW.toFixed(1)}}" height="18" fill="#1e222d" stroke="${{rr.is_win ? '#26a69a' : '#ef5350'}}" stroke-width="1" rx="4"/>`);
    parts.push(`<text x="${{(px + pillW / 2).toFixed(1)}}" y="${{(py + 12.5).toFixed(1)}}" text-anchor="middle" fill="#f1f5f9" font-size="9.5" font-weight="700" font-family="ui-monospace,monospace">${{pillText}}</text>`);

    rightTags.push({{ price: rr.stop, color: '#ef5350', prio: 1 }});
  }}

  // 3. Smooth Curved VCP Base Arcs (MarketSurge / TradingView aesthetic — NO boxy clutter!)
  if (layers.vcp && s.vcp_legs.length) {{
    const placedVcp = [];
    s.vcp_legs.forEach((leg, k) => {{
      const x1 = xOf(leg.x1), x2 = xOf(leg.x2);
      const y1 = yOf(leg.y1), y2 = yOf(leg.y2);
      const spanX = Math.max(14, x2 - x1);
      const xEnd = Math.min(W - padR - 4, x2 + spanX * 0.55);
      const ctrlX = x2;
      const ctrlY = y2 + 16;
      parts.push(`<path d="M ${{x1.toFixed(1)}} ${{(y1 + 4).toFixed(1)}} Q ${{ctrlX.toFixed(1)}} ${{ctrlY.toFixed(1)}} ${{xEnd.toFixed(1)}} ${{(y1 + 2).toFixed(1)}}" fill="none" stroke="#ab47bc" stroke-width="1.6" stroke-opacity="0.88"/>`);
      let tagY = ctrlY + 6;
      while (placedVcp.some(pt => Math.abs(pt.x - ctrlX) < 52 && Math.abs(pt.y - tagY) < 12)) {{
        tagY += 12;
      }}
      tagY = Math.min(volTop - 10, tagY);
      placedVcp.push({{ x: ctrlX, y: tagY }});
      parts.push(`<text x="${{ctrlX.toFixed(1)}}" y="${{tagY.toFixed(1)}}" text-anchor="middle" fill="#ce93d8" font-size="9.5" font-weight="700" font-family="ui-monospace,monospace">${{leg.label}} -${{leg.depth_pct}}%</text>`);
    }});
  }}

  // 4. Clean 3-Line Core Moving Averages (EMA21 / SMA50 / SMA200)
  if (layers.ma) {{
    const maSpecs = [
      ['ema21', '#26a69a', 1.35, ''],
      ['sma50', '#2962ff', 1.45, ''],
      ['sma200', '#ff9800', 1.3, '4,3'],
    ];
    maSpecs.forEach(([key, color, sw, dash]) => {{
      const pts = candles.filter(c => c[key] != null).map(c => `${{xOf(c.i).toFixed(1)}},${{yOf(c[key]).toFixed(1)}}`);
      if (pts.length >= 2) {{
        parts.push(`<polyline fill="none" stroke="${{color}}" stroke-width="${{sw}}" ${{dash ? `stroke-dasharray="${{dash}}"` : ''}} points="${{pts.join(' ')}}" opacity="0.9"/>`);
      }}
    }});
  }}

  // 5. Optional M.E.T.A. DTL Trendline
  if (layers.dtl && s.dtl) {{
    const d = s.dtl;
    const slope = (d.y2 - d.y1) / Math.max(d.x2 - d.x1, 1);
    const extX = Math.min(n - 1, d.x2 + 16);
    const extY = d.y2 + slope * (extX - d.x2);
    if (extY > minP && extY < maxP) {{
      parts.push(`<line x1="${{xOf(d.x1).toFixed(1)}}" y1="${{yOf(d.y1).toFixed(1)}}" x2="${{xOf(extX).toFixed(1)}}" y2="${{yOf(extY).toFixed(1)}}" stroke="#38bdf8" stroke-width="1.4" stroke-dasharray="5,3"/>`);
      parts.push(`<text x="${{xOf(d.x2).toFixed(1)}}" y="${{(yOf(d.y2) - 5).toFixed(1)}}" fill="#38bdf8" font-size="9.5" font-weight="700">DTL</text>`);
    }}
  }}

  // 6. Crisp TradingView Candlesticks & Volume
  candles.forEach(c => {{
    const x = xOf(c.i);
    const up = c.c >= c.o;
    const col = up ? '#26a69a' : '#ef5350';
    const yH = yOf(c.h), yL = yOf(c.l), yO = yOf(c.o), yC = yOf(c.c);
    parts.push(`<line x1="${{x.toFixed(1)}}" y1="${{yH.toFixed(1)}}" x2="${{x.toFixed(1)}}" y2="${{yL.toFixed(1)}}" stroke="${{col}}" stroke-width="1.1"/>`);
    const top = Math.min(yO, yC), bh = Math.max(1.4, Math.abs(yC - yO));
    parts.push(`<rect x="${{(x - cw / 2).toFixed(1)}}" y="${{top.toFixed(1)}}" width="${{cw.toFixed(1)}}" height="${{bh.toFixed(1)}}" fill="${{col}}" rx="0.5"/>`);

    const vy = vyOf(c.v), vh = Math.max(1, volTop + volH - vy);
    let vCol = col, vOp = 0.36;
    if (c.vr != null && c.vr >= 1.4 && up) {{ vCol = '#26a69a'; vOp = 0.92; }}
    else if (c.vr != null && c.vr < 0.75) {{ vCol = '#ab47bc'; vOp = 0.62; }}
    parts.push(`<rect x="${{(x - cw / 2).toFixed(1)}}" y="${{vy.toFixed(1)}}" width="${{cw.toFixed(1)}}" height="${{vh.toFixed(1)}}" fill="${{vCol}}" fill-opacity="${{vOp}}"/>`);
  }});

  parts.push(`<line x1="${{padL}}" y1="${{volTop - 6}}" x2="${{W - padR}}" y2="${{volTop - 6}}" stroke="#2a2e39" stroke-width="1"/>`);
  parts.push(`<text x="${{padL + 3}}" y="${{volTop + 6}}" fill="#787b86" font-size="9.5">成交量 · 亮綠=突破放量≥1.4× · 紫=量縮&lt;0.75×</text>`);

  // 7. Entry / Exit Markers (crisp minimal TradingView badges)
  if (s.trades.length) {{
    s.trades.forEach(t => {{
      if (t.entry_idx != null) {{
        const ex = xOf(t.entry_idx), ey = yOf(t.entry_price);
        parts.push(`<circle cx="${{ex.toFixed(1)}}" cy="${{ey.toFixed(1)}}" r="3.5" fill="#26a69a" stroke="#131722" stroke-width="1.2"/>`);
        const bx = Math.max(padL + 2, Math.min(W - padR - 74, ex - 36));
        const by = Math.min(volTop - 26, ey + 10);
        parts.push(`<rect x="${{bx.toFixed(1)}}" y="${{by.toFixed(1)}}" width="72" height="16" fill="#26a69a" rx="3"/>`);
        parts.push(`<text x="${{(bx + 36).toFixed(1)}}" y="${{(by + 11.5).toFixed(1)}}" text-anchor="middle" fill="#0b141a" font-size="9.5" font-weight="700">BUY $${{t.entry_price.toFixed(2)}}</text>`);
      }}
      if (t.exit_idx != null) {{
        const xx = xOf(t.exit_idx), xy = yOf(t.exit_price);
        const isStop = t.reason === 'stop';
        const col = isStop ? '#ef5350' : '#2962ff';
        const lbl = isStop ? `STOP $${{t.exit_price.toFixed(2)}}` : `EXIT $${{t.exit_price.toFixed(2)}}`;
        parts.push(`<circle cx="${{xx.toFixed(1)}}" cy="${{xy.toFixed(1)}}" r="3.5" fill="${{col}}" stroke="#131722" stroke-width="1.2"/>`);
        const bx = Math.max(padL + 2, Math.min(W - padR - 78, xx - 38));
        const by = Math.max(padT + 2, xy - 24);
        parts.push(`<rect x="${{bx.toFixed(1)}}" y="${{by.toFixed(1)}}" width="76" height="16" fill="${{col}}" rx="3"/>`);
        parts.push(`<text x="${{(bx + 38).toFixed(1)}}" y="${{(by + 11.5).toFixed(1)}}" text-anchor="middle" fill="#ffffff" font-size="9.5" font-weight="700">${{lbl}}</text>`);
      }}
    }});
  }} else if (!s.stage2_pass) {{
    const lc = candles[n - 1];
    const lx = xOf(n - 1), ly = yOf(lc.c);
    const bx = Math.max(padL + 6, lx - 122);
    const by = Math.max(padT + 6, ly - 28);
    parts.push(`<rect x="${{bx.toFixed(1)}}" y="${{by.toFixed(1)}}" width="118" height="20" fill="rgba(239,83,80,0.92)" rx="4"/>`);
    parts.push(`<text x="${{(bx + 59).toFixed(1)}}" y="${{(by + 13.5).toFixed(1)}}" text-anchor="middle" fill="#ffffff" font-size="10" font-weight="700">Stage 4 紅旗・禁買</text>`);
  }}

  // 8. Anti-Collision Right-Axis Price Badges (Latest close highest priority!)
  const lastClose = candles[n - 1].c;
  const lastCol = candles[n - 1].c >= candles[n - 1].o ? '#26a69a' : '#ef5350';
  rightTags.push({{ price: lastClose, color: lastCol, prio: 0, solid: true }});
  rightTags.sort((a, b) => a.prio - b.prio);
  const placedY = [];
  rightTags.forEach(tag => {{
    const y = yOf(tag.price);
    if (placedY.some(py => Math.abs(py - y) < 15)) return; // Anti-collision: drop overlapping lower-prio tag!
    placedY.push(y);
    const fill = tag.solid ? tag.color : '#1e222d';
    const textCol = tag.solid ? '#ffffff' : tag.color;
    parts.push(`<rect x="${{W - padR + 2}}" y="${{(y - 7.5).toFixed(1)}}" width="54" height="15" fill="${{fill}}" stroke="${{tag.color}}" stroke-width="1" rx="2"/>`);
    parts.push(`<text x="${{W - padR + 29}}" y="${{(y + 3.5).toFixed(1)}}" text-anchor="middle" fill="${{textCol}}" font-size="9.5" font-weight="700" font-family="ui-monospace,monospace">${{tag.price.toFixed(tag.price >= 100 ? 1 : 2)}}</text>`);
  }});

  // Crosshair group (updated dynamically on hover)
  parts.push(`<g id="xhair" style="pointer-events:none;display:none;">
    <line id="xhV" x1="0" y1="${{padT}}" x2="0" y2="${{volTop + volH}}" stroke="#787b86" stroke-dasharray="3,3" stroke-width="1"/>
    <line id="xhH" x1="${{padL}}" y1="0" x2="${{W - padR}}" y2="0" stroke="#787b86" stroke-dasharray="3,3" stroke-width="1"/>
    <rect id="xhPB" x="${{W - padR + 2}}" y="0" width="54" height="15" fill="#363a45" rx="2"/>
    <text id="xhPT" x="${{W - padR + 29}}" y="0" text-anchor="middle" fill="#ffffff" font-size="9.5" font-weight="700" font-family="ui-monospace,monospace"></text>
  </g>`);

  const hoverBands = candles.map(c =>
    `<rect x="${{(xOf(c.i) - step / 2).toFixed(1)}}" y="${{padT}}" width="${{step.toFixed(1)}}" height="${{volTop + volH - padT}}" fill="transparent" data-idx="${{c.i}}"/>`
  ).join('');

  const wrap = document.getElementById('chartWrap');
  wrap.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" preserveAspectRatio="xMidYMid meet">${{parts.join('')}}${{hoverBands}}</svg>`;

  const xh = wrap.querySelector('#xhair');
  const xhV = wrap.querySelector('#xhV');
  const xhH = wrap.querySelector('#xhH');
  const xhPB = wrap.querySelector('#xhPB');
  const xhPT = wrap.querySelector('#xhPT');

  wrap.querySelectorAll('rect[data-idx]').forEach(el => {{
    el.addEventListener('mouseenter', () => {{
      const idx = Number(el.dataset.idx);
      hoverIdx = idx;
      const c = candles[idx];
      updateLegend(s, c);
      const cx = xOf(idx), cy = yOf(c.c);
      xh.style.display = 'block';
      xhV.setAttribute('x1', cx.toFixed(1));
      xhV.setAttribute('x2', cx.toFixed(1));
      xhH.setAttribute('y1', cy.toFixed(1));
      xhH.setAttribute('y2', cy.toFixed(1));
      xhPB.setAttribute('y', (cy - 7.5).toFixed(1));
      xhPT.setAttribute('y', (cy + 3.5).toFixed(1));
      xhPT.textContent = c.c.toFixed(c.c >= 100 ? 1 : 2);
    }});
  }});
  wrap.addEventListener('mouseleave', () => {{
    hoverIdx = null;
    xh.style.display = 'none';
    updateLegend(s, candles[s.ref_idx] || candles[candles.length - 1]);
  }});
}}

render();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()

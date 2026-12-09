"""Render the local GabFin research snapshot as a standalone TradingView Lightweight Charts HTML demo."""

import argparse
import base64
import gzip
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO_ROOT / "runtime" / "demos"
LWC_BUNDLE = (
    REPO_ROOT
    / "node_modules"
    / "lightweight-charts"
    / "dist"
    / "lightweight-charts.standalone.production.js"
)
MAX_BYTES = 480_000


def load_lwc_bundle() -> str:
    if not LWC_BUNDLE.is_file():
        raise FileNotFoundError(f"Lightweight Charts bundle missing: {LWC_BUNDLE}")
    return LWC_BUNDLE.read_text(encoding="utf-8")


def render(data: dict) -> bytes:
    """Embed Lightweight Charts v5.3.0 and gzip+base64 research data into a single offline HTML file."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    packed = base64.b64encode(gzip.compress(payload.encode("utf-8"), mtime=0)).decode("ascii")
    lwc_script = base64.b64encode(gzip.compress(load_lwc_bundle().encode("utf-8"), mtime=0)).decode("ascii")
    html = (
        TEMPLATE.replace("__LWC_STANDALONE_BUNDLE__", lwc_script)
        .replace("__COCKPIT_PAYLOAD__", packed)
    )
    page = html.encode("utf-8")
    if len(page) >= MAX_BYTES:
        raise ValueError(f"HTML exceeds the {MAX_BYTES:,}-byte limit ({len(page):,} bytes)")
    return page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEMO_DIR / "cockpit-demo-data.json")
    parser.add_argument("--output", type=Path, default=DEMO_DIR / "gabfin-research-cockpit-demo.html")
    args = parser.parse_args()
    try:
        if args.data.resolve() == args.output.resolve():
            raise ValueError("--data and --output must be different files")
        data = json.loads(args.data.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("tickers"), (dict, list)) or not data["tickers"]:
            raise ValueError("expected a snapshot with at least one ticker")
        page = render(data)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(page)
    except FileNotFoundError as exc:
        parser.exit(1, f"Required input unavailable: {Path(exc.filename).name if exc.filename else 'Lightweight Charts bundle'}\n")
    except (OSError, ValueError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        parser.exit(1, f"Unable to render snapshot: {message}\n")
    print(f"{args.output.name} ({len(page):,} bytes)")
    return 0


TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>GabFin 波段研究戰情室</title>
<style>
:root {
  font-family: var(--font-sans, "Inter", "Segoe UI", "Microsoft JhengHei", "PingFang TC", system-ui, sans-serif);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  --mono: var(--font-mono, ui-monospace, "Cascadia Mono", Consolas, monospace);
  --rad: var(--radius, 8px);
}
html, body {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  line-height: 1.45;
  overflow-x: hidden;
}
html[data-standalone="true"][data-cockpit-theme="dark"],
html[data-standalone="true"][data-cockpit-theme="dark"] body {
  background: #0b0f17;
  color: #e5eaf3;
}
html[data-standalone="true"][data-cockpit-theme="light"],
html[data-standalone="true"][data-cockpit-theme="light"] body {
  background: #f1f5f9;
  color: #0f172a;
}
*, *::before, *::after {
  box-sizing: border-box;
}
.cockpit {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  width: 100%;
  color: var(--ck-fg);
  --ck-fg: var(--foreground, #e5eaf3);
  --ck-card: var(--card, #141923);
  --ck-soft: var(--muted, #1b2230);
  --ck-chip: #1e2636;
  --ck-dim: var(--muted-foreground, #94a3b8);
  --ck-line: var(--border, #2a3447);
  --ck-accent: var(--primary, #3b82f6);
  --ck-up: var(--success, #10b981);
  --ck-down: var(--destructive, #ef4444);
  --ck-warn: var(--warning, #f59e0b);
  --ck-info: var(--info, #06b6d4);
  --ck-up-bg: rgba(16, 185, 129, 0.14);
  --ck-down-bg: rgba(239, 68, 68, 0.14);
  --ck-warn-bg: rgba(245, 158, 11, 0.14);
  --ck-accent-bg: rgba(59, 130, 246, 0.16);
  --ck-legend-bg: rgba(20, 25, 35, 0.86);
}
.cockpit[data-cockpit-theme="dark"] {
  --ck-fg: #e5eaf3;
  --ck-card: #141923;
  --ck-soft: #1b2230;
  --ck-chip: #1e2636;
  --ck-dim: #94a3b8;
  --ck-line: #2a3447;
  --ck-accent: #3b82f6;
  --ck-up: #10b981;
  --ck-down: #ef4444;
  --ck-warn: #f59e0b;
  --ck-info: #22d3ee;
  --ck-up-bg: rgba(16, 185, 129, 0.15);
  --ck-down-bg: rgba(239, 68, 68, 0.15);
  --ck-warn-bg: rgba(245, 158, 11, 0.15);
  --ck-accent-bg: rgba(59, 130, 246, 0.18);
  --ck-legend-bg: rgba(20, 25, 35, 0.88);
}
.cockpit[data-cockpit-theme="light"] {
  --ck-fg: #0f172a;
  --ck-card: #ffffff;
  --ck-soft: #f1f5f9;
  --ck-chip: #f8fafc;
  --ck-dim: #475569;
  --ck-line: #cbd5e1;
  --ck-accent: #2563eb;
  --ck-up: #059669;
  --ck-down: #dc2626;
  --ck-warn: #b45309;
  --ck-info: #0284c7;
  --ck-up-bg: rgba(5, 150, 105, 0.12);
  --ck-down-bg: rgba(220, 38, 38, 0.11);
  --ck-warn-bg: rgba(180, 83, 9, 0.12);
  --ck-accent-bg: rgba(37, 99, 235, 0.13);
  --ck-legend-bg: rgba(255, 255, 255, 0.90);
}
@media (prefers-reduced-motion: no-preference) {
  .strategy-verdict-card, .deck-card {
    transition: opacity 140ms ease, display 140ms allow-discrete;
  }
  .strategy-verdict-card[hidden], .deck-card[hidden] { opacity: 0; }
  @starting-style {
    .strategy-verdict-card:not([hidden]), .deck-card:not([hidden]) { opacity: 0; }
  }
}
[hidden] {
  display: none !important;
}
h2, h3, h4, p, ul {
  margin: 0;
}
button, input {
  font: inherit;
  font-size: 12px;
  color: inherit;
}
.mono {
  font-family: var(--mono);
}
.dim {
  color: var(--ck-dim);
}
.up {
  color: var(--ck-up);
}
.down {
  color: var(--ck-down);
}
.warn {
  color: var(--ck-warn);
}
.info {
  color: var(--ck-info);
}
html[data-standalone="true"] .cockpit {
  max-width: 1600px;
  margin: 0 auto;
  padding: 12px 16px;
}
.workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
  align-items: start;
  width: 100%;
}
.card {
  width: 100%;
  background: var(--ck-card);
  border: 1px solid var(--ck-line);
  border-radius: var(--rad);
  min-width: 0;
}
.chart-shell {
  position: relative;
  overflow: visible;
}
.chart-toast {
  position: absolute;
  z-index: 3;
  inset-inline-end: 8px;
  bottom: 8px;
  max-width: calc(100% - 16px);
  padding: 6px 10px;
  border: 1px solid var(--ck-accent);
  border-radius: 6px;
  background: var(--ck-card);
  color: var(--ck-fg);
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.18);
  font-size: 12px;
  line-height: 1.45;
  opacity: 0;
  pointer-events: none;
  transition: opacity 180ms ease;
}
.chart-toast.is-visible {
  opacity: 1;
}
@media (max-width: 640px), (max-height: 760px) {
  .chart-toast {
    position: fixed;
    bottom: max(8px, env(safe-area-inset-bottom));
  }
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--ck-line);
}
.topbar-tickers {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}
.ticker-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  cursor: pointer;
  font-size: 12px;
  min-height: 28px;
}
.ticker-pill:hover {
  border-color: var(--ck-accent);
}
.ticker-pill[aria-pressed="true"] {
  border-color: var(--ck-accent);
  background: var(--ck-accent-bg);
}
.ticker-sym {
  font-weight: 700;
  font-size: 13px;
}
.held-tag {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--ck-accent-bg);
  color: var(--ck-accent);
  border: 1px solid var(--ck-accent);
  font-size: 12px;
  font-weight: 600;
}
.topbar-tfs {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  padding: 2px;
  border-radius: 6px;
  background: var(--ck-soft);
  border: 1px solid var(--ck-line);
}
.tf-btn {
  padding: 3px 7px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--ck-dim);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  min-height: 24px;
}
.tf-btn:hover {
  color: var(--ck-fg);
}
.tf-btn[aria-pressed="true"] {
  background: var(--ck-accent);
  color: #ffffff;
}
.topbar-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.topbar-tools .icon-btn {
  display: inline-grid;
  place-items: center;
  width: 30px;
  min-width: 30px;
  padding: 0;
}
.icon-btn svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
}
.icon-btn[aria-pressed="true"], .news-locate[aria-pressed="true"] {
  background: var(--ck-accent-bg);
  color: var(--ck-accent);
  border-color: var(--ck-accent);
}
#theme-btn [data-icon] { display: none; }
#theme-btn[data-next-theme="light"] [data-icon="sun"],
#theme-btn[data-next-theme="dark"] [data-icon="moon"] { display: block; }
.zen-status {
  font-size: 12px;
  color: var(--ck-info);
  padding: 2px 6px;
  border: 1px solid var(--ck-line);
  border-radius: 999px;
}
.breadth-wrap {
  position: relative;
}
.breadth-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-radius: 999px;
  border: 1px solid var(--ck-line);
  background: var(--ck-warn-bg);
  color: var(--ck-warn);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  min-height: 28px;
}
.breadth-pill.is-bad {
  background: var(--ck-down-bg);
  color: var(--ck-down);
  border-color: rgba(239, 68, 68, 0.38);
}
.breadth-pill.is-good {
  background: var(--ck-up-bg);
  color: var(--ck-up);
}
.breadth-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
  flex: none;
}
.breadth-popover {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  z-index: 40;
  width: min(330px, 88vw);
  padding: 10px;
  border-radius: 8px;
  background: var(--ck-card);
  border: 1px solid var(--ck-line);
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.35);
  display: grid;
  gap: 6px;
  font-size: 12px;
}
.breadth-stocks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.stock-chip {
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid var(--ck-line);
  font-size: 12px;
}
.stock-chip.on {
  background: var(--ck-up-bg);
  color: var(--ck-up);
}
.tool-btn {
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  cursor: pointer;
  font-size: 12px;
  min-height: 28px;
  white-space: nowrap;
}
.tool-btn:hover {
  border-color: var(--ck-accent);
}
.bubble-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  padding: 5px 8px;
  border-bottom: 1px solid var(--ck-line);
  background: var(--ck-soft);
}
.bubble-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border-radius: 999px;
  border: 1px solid var(--ck-line);
  background: var(--ck-card);
  color: var(--ck-dim);
  cursor: pointer;
  font-size: 12px;
  min-height: 26px;
  white-space: nowrap;
}
.bubble-btn:hover {
  border-color: var(--ck-accent);
  color: var(--ck-fg);
}
.bubble-btn[aria-pressed="true"] {
  border-color: var(--ck-accent);
  background: var(--ck-accent-bg);
  color: var(--ck-fg);
  font-weight: 600;
}
.bubble-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ck-dim);
}
.bubble-btn[aria-pressed="true"] .bubble-dot {
  background: var(--ck-accent);
}
.bubble-btn.is-pulsing {
  outline: 1px solid var(--ck-accent);
  outline-offset: 1px;
  animation: bubble-pulse 0.9s ease-out 2;
}
@keyframes bubble-pulse {
  0%, 100% { box-shadow: 0 0 0 0 transparent; }
  35% { box-shadow: 0 0 0 3px var(--ck-accent-bg); }
}
@media (prefers-reduced-motion: reduce) {
  .chart-toast { transition: none; }
  .bubble-btn.is-pulsing { animation: none; }
}
.legend-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 8px;
  padding: 4px 8px;
  border-bottom: 1px solid var(--ck-line);
  background: var(--ck-card);
  min-height: 30px;
}
.tv-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  font-size: 12px;
  min-width: 0;
}
.tv-legend-inner {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 8px;
  font-size: 12px;
}
.legend-right {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}
.intraday-badge {
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--ck-warn-bg);
  border: 1px solid var(--ck-warn);
  color: var(--ck-warn);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.session-toggle {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 6px;
  background: var(--ck-soft);
  border: 1px solid var(--ck-line);
}
.sess-btn {
  padding: 2px 7px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--ck-dim);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  min-height: 22px;
  white-space: nowrap;
}
.sess-btn:hover {
  color: var(--ck-fg);
}
.sess-btn[aria-pressed="true"] {
  background: var(--ck-accent);
  color: #ffffff;
}
.flow-badge {
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--ck-soft);
  border: 1px solid var(--ck-line);
  font-size: 12px;
}
.chart-stage {
  position: relative;
  width: 100%;
  overflow: hidden;
  border-bottom-left-radius: var(--rad);
  border-bottom-right-radius: var(--rad);
}
.tv-canvas {
  width: 100%;
  height: 405px;
  touch-action: pan-y;
}
.strategy-verdict-card {
  padding: 8px 10px;
  display: grid;
  gap: 6px;
}
.strategy-form {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: center;
}
.strategy-form input[type="text"] {
  flex: 1 1 210px;
  min-width: 0;
  padding: 5px 8px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-soft);
  font-size: 12px;
  min-height: 30px;
}
.btn-primary {
  padding: 5px 10px;
  border-radius: 6px;
  border: 1px solid var(--ck-accent);
  background: var(--ck-accent);
  color: #ffffff;
  font-weight: 600;
  cursor: pointer;
  min-height: 30px;
  white-space: nowrap;
}
.chips-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 8px;
}
.quick-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.chip-btn {
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--ck-line);
  background: var(--ck-soft);
  cursor: pointer;
  font-size: 12px;
  min-height: 25px;
}
.chip-btn:hover {
  border-color: var(--ck-accent);
}
.preset-chip {
  display: inline-flex;
  align-items: stretch;
}
.preset-chip > .chip-btn:first-child {
  border-radius: 999px 0 0 999px;
}
.preset-chip > .chip-btn:last-child {
  border-left: 0;
  border-radius: 0 999px 999px 0;
  padding-inline: 6px;
}
.custom-panel > .tool-btn { justify-self: start; }
.news-locate {
  min-height: 22px;
  padding: 1px 6px;
  white-space: nowrap;
}
.parse-note {
  font-size: 12px;
  color: var(--ck-info);
}
.custom-panel {
  border: 1px solid var(--ck-line);
  border-radius: 6px;
  padding: 8px;
  background: var(--ck-soft);
  display: grid;
  gap: 8px;
}
.custom-cols {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 8px;
}
.custom-group {
  display: grid;
  gap: 4px;
  align-content: start;
}
.custom-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
}
.chk-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  cursor: pointer;
}
.chk-label input {
  accent-color: var(--ck-accent);
  margin: 0;
}
.verdict-strip {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--ck-soft);
  border: 1px solid var(--ck-line);
}
.verdict-badge {
  padding: 4px 9px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 700;
  white-space: nowrap;
  border: 1px solid currentColor;
}
.verdict-badge.good {
  background: var(--ck-up-bg);
  color: var(--ck-up);
}
.verdict-badge.warn {
  background: var(--ck-warn-bg);
  color: var(--ck-warn);
}
.verdict-badge.bad {
  background: var(--ck-down-bg);
  color: var(--ck-down);
}
.verdict-copy {
  font-size: 12px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.deck-card {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  min-width: 0;
}
.tab-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 5px 6px 0;
  border-bottom: 1px solid var(--ck-line);
  background: var(--ck-soft);
  border-top-left-radius: var(--rad);
  border-top-right-radius: var(--rad);
}
.tab-btn {
  padding: 6px 9px;
  border: 1px solid transparent;
  border-bottom: 2px solid transparent;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  background: transparent;
  color: var(--ck-dim);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
}
.tab-btn:hover {
  color: var(--ck-fg);
}
.tab-btn[aria-selected="true"] {
  color: var(--ck-fg);
  background: var(--ck-card);
  border-color: var(--ck-line);
  border-bottom-color: var(--ck-accent);
}
.tab-panel {
  padding: 8px 10px;
  display: grid;
  gap: 8px;
  min-width: 0;
}
.summary-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--ck-soft);
  border: 1px solid var(--ck-line);
  font-size: 12px;
}
.checks-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
  gap: 6px;
}
.news-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
  gap: 8px;
}
.news-card {
  padding: 10px 12px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.news-card-body {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.news-title {
  font-size: 13px;
  font-weight: 650;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.news-summary {
  font-size: 12px;
  color: var(--ck-dim);
  overflow-wrap: anywhere;
}
.news-foot {
  margin-top: auto;
  padding-top: 6px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: nowrap;
  gap: 8px;
  font-size: 12px;
}
.news-foot-meta {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.news-src-pill {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--ck-accent-bg);
  color: var(--ck-accent);
  border: 1px solid rgba(59, 130, 246, 0.35);
  font-size: 12px;
  font-weight: 600;
}
.news-link {
  flex: none;
  margin-left: auto;
  white-space: nowrap;
  align-self: flex-end;
  color: var(--ck-accent);
  text-decoration: none;
  font-weight: 600;
  font-size: 12px;
}
.news-link:hover {
  text-decoration: underline;
}
.check-card {
  padding: 10px 12px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.check-q,
.check-card p.dim,
.check-meta {
  line-height: 1.45;
}
.check-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px;
}
.check-q {
  font-size: 12px;
  font-weight: 650;
}
.status-tag {
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  flex: none;
}
.status-tag.pass {
  background: var(--ck-up-bg);
  color: var(--ck-up);
}
.status-tag.fail {
  background: var(--ck-down-bg);
  color: var(--ck-down);
}
.status-tag.warn {
  background: var(--ck-warn-bg);
  color: var(--ck-warn);
}
.check-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
}
.check-card .check-meta {
  margin-top: auto;
  padding-top: 6px;
  flex-wrap: wrap;
  align-items: flex-end;
}
.check-meta.check-core-meta {
  flex-direction: column;
  flex-wrap: nowrap;
  align-items: flex-start;
  gap: 2px;
  word-break: keep-all;
}
.link-btn {
  padding: 1px 6px;
  border-radius: 4px;
  border: 1px solid var(--ck-line);
  background: var(--ck-soft);
  color: var(--ck-accent);
  cursor: pointer;
  font-size: 12px;
  white-space: nowrap;
}
.link-btn:hover {
  border-color: var(--ck-accent);
}
.link-btn.is-applied {
  border-color: var(--ck-accent);
  background: var(--ck-accent-bg);
  color: var(--ck-fg);
}
.section-block {
  display: grid;
  gap: 6px;
}
.section-title {
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.ai-card {
  padding: 7px 9px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  display: grid;
  gap: 4px;
  font-size: 12px;
}
.ai-card.support {
  border-left: 3px solid var(--ck-up);
}
.ai-card.risk {
  border-left: 3px solid var(--ck-down);
}
.evidence-drawer {
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid var(--ck-accent);
  background: var(--ck-soft);
  display: grid;
  gap: 6px;
  font-size: 12px;
}
.ev-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}
.ev-cell {
  padding: 4px 6px;
  border-radius: 5px;
  background: var(--ck-card);
  border: 1px solid var(--ck-line);
  display: grid;
  gap: 1px;
}
.sim-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}
.sim-field {
  display: grid;
  gap: 3px;
  font-size: 12px;
}
.sim-field input {
  width: 100%;
  min-width: 0;
  padding: 4px 6px;
  border-radius: 5px;
  border: 1px solid var(--ck-line);
  background: var(--ck-soft);
  font-family: var(--mono);
  font-size: 12px;
  min-height: 28px;
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
.kpi-box {
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  display: grid;
  gap: 2px;
  font-size: 12px;
}
.kpi-box b {
  font-size: 14px;
}
.warn-banner {
  padding: 7px 9px;
  border-radius: 6px;
  border: 1px solid rgba(245, 158, 11, 0.45);
  background: var(--ck-warn-bg);
  font-size: 12px;
}
.truth-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  table-layout: fixed;
}
.truth-table th, .truth-table td {
  padding: 6px 6px;
  border-bottom: 1px solid var(--ck-line);
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.truth-table th {
  color: var(--ck-dim);
  font-weight: 600;
}
.boot-error {
  padding: 10px;
  border-radius: 6px;
  border: 1px solid var(--ck-down);
  background: var(--ck-down-bg);
  color: var(--ck-down);
  font-size: 12px;
}
:focus-visible {
  outline: 2px solid var(--ck-accent);
  outline-offset: 1px;
}
@media (max-width: 640px) {
  .custom-cols, .ev-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .sim-grid, .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .verdict-strip {
    grid-template-columns: minmax(0, 1fr);
    justify-items: start;
  }
}
</style>
</head>
<body>
<main class="cockpit" id="cockpit" data-cockpit-theme="dark">
  <div class="workspace">
    <section class="card chart-shell" id="chart-shell" aria-label="TradingView 波段研究圖表">
      <div class="topbar">
        <div class="topbar-tickers" id="tickers" role="group" aria-label="選擇股票"></div>
        <div class="topbar-tfs" id="timeframes" role="group" aria-label="切換 K 線週期"></div>
        <div class="topbar-tools">
          <div class="breadth-wrap" id="breadth-wrap">
            <button type="button" class="breadth-pill" id="breadth-btn" aria-expanded="false" aria-controls="breadth-popover"></button>
            <div class="breadth-popover" id="breadth-popover" role="dialog" aria-label="大盤環境明細" hidden></div>
          </div>
          <button type="button" class="tool-btn icon-btn" id="ruler-btn" aria-pressed="false" aria-label="測量尺">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 15 12-12 6 6L9 21zM7 11l3 3m0-6 2 2m1-5 3 3"/></svg>
          </button>
          <button type="button" class="tool-btn icon-btn" id="zen-btn" aria-pressed="false" aria-label="專注看圖 (F)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/><circle cx="12" cy="12" r="3"/></svg>
          </button>
          <button type="button" class="tool-btn icon-btn" id="theme-btn" aria-label="切換淺色模式">
            <svg viewBox="0 0 24 24" data-icon="sun" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>
            <svg viewBox="0 0 24 24" data-icon="moon" aria-hidden="true"><path d="M20.8 15A9 9 0 0 1 9 3.2 9 9 0 1 0 20.8 15Z"/></svg>
          </button>
          <button type="button" class="tool-btn" id="language-btn" lang="en" aria-label="切換為英文">EN</button>
          <button type="button" class="tool-btn icon-btn" id="reset-view-btn" aria-label="重設視圖 (R)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4v6h6m-5.5-.5A8 8 0 1 1 5 17"/></svg>
          </button>
        </div>
      </div>
      <div class="bubble-bar" id="bubbles" role="group" aria-label="圖表分析圖層"></div>
      <div class="legend-strip" id="legend-strip">
        <div class="tv-legend" id="tv-legend" aria-label="游標 K 線數值"></div>
        <div class="legend-right">
          <span class="zen-status" id="zen-status" hidden></span>
          <span class="flow-badge" id="flow-badge" hidden></span>
          <span class="intraday-badge" id="intraday-badge" hidden>盤中 23H 預覽｜日／週線為真實數據</span>
          <div class="session-toggle" id="session-toggle" role="group" aria-label="盤中時段切換" hidden>
            <button type="button" class="sess-btn" data-session="23h" aria-pressed="true">23H 全時段</button>
            <button type="button" class="sess-btn" data-session="rth" aria-pressed="false">僅正盤</button>
          </div>
        </div>
      </div>
      <div class="chart-stage" id="chart-stage">
        <div class="tv-canvas" id="tv-chart"></div>
      </div>
      <div class="chart-toast" id="chart-toast" role="status" aria-live="polite" aria-atomic="true"></div>
    </section>

    <section class="card strategy-verdict-card" aria-label="一句話策略與白話結論">
      <div class="verdict-strip" id="verdict-strip" aria-label="白話研究結論"></div>
      <form class="strategy-form" id="strategy-form">
        <input id="sentence-input" type="text" autocomplete="off"
               placeholder="用一句話描述想法，例如：「站上 20 日均線且出現波動收斂（VCP）」"
               aria-label="用一句話描述想法">
        <button type="submit" class="btn-primary">套用條件</button>
        <button type="button" class="tool-btn" id="custom-toggle-btn" aria-expanded="false" aria-controls="custom-panel">自訂條件／指標</button>
      </form>
      <div class="chips-row">
        <div class="quick-chips" id="quick-chips" role="group" aria-label="常用策略範例"></div>
        <span class="parse-note" id="parse-note" role="status" hidden></span>
      </div>
      <div class="custom-panel" id="custom-panel" hidden></div>
    </section>

    <section class="card deck-card" aria-label="研究體檢與部位試算">
      <div class="tab-bar" id="tab-bar" role="tablist" aria-label="研究分頁"></div>
      <div class="tab-panel" id="tab-panel" role="tabpanel" tabindex="0"></div>
    </section>
  </div>
  <p id="boot-error" class="boot-error" role="alert" hidden></p>
</main>
<script id="cockpit-data" type="application/octet-stream">__COCKPIT_PAYLOAD__</script>
<script id="chart-bundle" type="application/octet-stream">__LWC_STANDALONE_BUNDLE__</script>
<script>
"use strict";
(function () {
  let language = "zh";
  const msg = (zh, en) => language === "en" ? en : zh;
  const localized = (item, key) => item && (language === "en" ? item[key + "_en"] ?? item[key] : item[key]);

  const UUID_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;
  const cleanText = val => val == null ? "—" : String(val).replace(UUID_RE, "").replace(/\s{2,}/g, " ").trim() || "—";
  const isNum = val => typeof val === "number" && Number.isFinite(val);
  const toNum = val => {
    if (val === null || val === undefined || val === "") return null;
    const n = Number(val);
    return Number.isFinite(n) ? n : null;
  };
  const asList = val => Array.isArray(val) ? val : Object.values(val || {});

  const fmt2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmt0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
  const fmtPrice = val => isNum(val) ? fmt2.format(val) : "—";
  const fmtMoney = val => isNum(val) ? "$" + fmt2.format(val) : "—";
  const fmtPct = (val, digits = 1) => isNum(val) ? val.toFixed(digits) + "%" : "—";
  const fmtSignedPct = (val, digits = 2) => isNum(val) ? (val > 0 ? "+" : "") + val.toFixed(digits) + "%" : "—";
  const fmtVol = val => {
    if (!isNum(val)) return "—";
    if (language === "zh") {
      if (val >= 1e8) return (val / 1e8).toFixed(2) + " 億";
      if (val >= 1e4) return (val / 1e4).toFixed(1) + " 萬";
      return fmt0.format(val);
    }
    if (val >= 1e9) return (val / 1e9).toFixed(2) + "B";
    if (val >= 1e6) return (val / 1e6).toFixed(1) + "M";
    if (val >= 1e3) return (val / 1e3).toFixed(1) + "K";
    return fmt0.format(val);
  };

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== null && text !== undefined) node.textContent = String(text);
    return node;
  }

  function decompress(id) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("瀏覽器不支援離線快照解壓縮。");
    }
    const raw = document.getElementById(id).textContent.trim();
    const bin = atob(raw);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream);
  }

  const PALETTES = {
    dark: {
      bg: "#141923",
      surface: "#1b2230",
      text: "#94a3b8",
      textStrong: "#e5eaf3",
      grid: "#1f2737",
      border: "#2a3447",
      up: "#10b981",
      down: "#ef4444",
      volUp: "rgba(16, 185, 129, 0.36)",
      volDown: "rgba(239, 68, 68, 0.36)",
      blue: "#3b82f6",
      blueGlow: "rgba(59, 130, 246, 0.34)",
      cyan: "#22d3ee",
      amber: "#f59e0b",
      violet: "#a78bfa",
      profitFill: "rgba(16, 185, 129, 0.16)",
      profitStroke: "rgba(16, 185, 129, 0.62)",
      stopFill: "rgba(239, 68, 68, 0.16)",
      stopStroke: "rgba(239, 68, 68, 0.62)",
      supportFill: "rgba(16, 185, 129, 0.11)",
      resistFill: "rgba(239, 68, 68, 0.11)",
      antiChaseFill: "rgba(245, 158, 11, 0.10)",
      vpBar: "rgba(56, 189, 248, 0.18)",
      vpHvn: "rgba(34, 211, 238, 0.28)",
      vpPoc: "rgba(245, 158, 11, 0.42)",
      extBand: "rgba(59, 130, 246, 0.065)",
      nightBand: "rgba(99, 102, 241, 0.085)",
      vcpFill: "rgba(245, 158, 11, 0.06)",
      pillBg: "#0f172a",
      tagText: "#ffffff",
      planTargetBg: "#047857",
      planEntryBg: "#1f2937",
      planEntryBorder: "#60a5fa",
      planStopBg: "#b91c1c",
      plan2rBg: "#065f46"
    },
    light: {
      bg: "#ffffff",
      surface: "#f8fafc",
      text: "#475569",
      textStrong: "#0f172a",
      grid: "#e2e8f0",
      border: "#cbd5e1",
      up: "#059669",
      down: "#dc2626",
      volUp: "rgba(5, 150, 105, 0.32)",
      volDown: "rgba(220, 38, 38, 0.32)",
      blue: "#2563eb",
      blueGlow: "rgba(37, 99, 235, 0.26)",
      cyan: "#0284c7",
      amber: "#b45309",
      violet: "#7c3aed",
      profitFill: "rgba(16, 185, 129, 0.16)",
      profitStroke: "rgba(5, 150, 105, 0.60)",
      stopFill: "rgba(239, 68, 68, 0.16)",
      stopStroke: "rgba(220, 38, 38, 0.60)",
      supportFill: "rgba(5, 150, 105, 0.10)",
      resistFill: "rgba(220, 38, 38, 0.10)",
      antiChaseFill: "rgba(180, 83, 9, 0.09)",
      vpBar: "rgba(37, 99, 235, 0.14)",
      vpHvn: "rgba(2, 132, 199, 0.24)",
      vpPoc: "rgba(217, 119, 6, 0.36)",
      extBand: "rgba(37, 99, 235, 0.05)",
      nightBand: "rgba(99, 102, 241, 0.065)",
      vcpFill: "rgba(180, 83, 9, 0.055)",
      pillBg: "#ffffff",
      tagText: "#ffffff",
      planTargetBg: "#059669",
      planEntryBg: "#1e293b",
      planEntryBorder: "#2563eb",
      planStopBg: "#dc2626",
      plan2rBg: "#047857"
    }
  };

  const RIGHT_OFFSET = 26;

  const TIMEFRAMES = [
    { id: "1m", label: "1分", label_en: "1m", intraday: true, mins: 1, days: 2 },
    { id: "3m", label: "3分", label_en: "3m", intraday: true, mins: 3, days: 3 },
    { id: "5m", label: "5分", label_en: "5m", intraday: true, mins: 5, days: 4 },
    { id: "20m", label: "20分", label_en: "20m", intraday: true, mins: 20, days: 12 },
    { id: "1h", label: "1時", label_en: "1h", intraday: true, mins: 60, days: 25 },
    { id: "2h", label: "2時", label_en: "2h", intraday: true, mins: 120, days: 45 },
    { id: "3h", label: "3時", label_en: "3h", intraday: true, mins: 180, days: 65 },
    { id: "D", label: "日", label_en: "D", intraday: false },
    { id: "W", label: "週", label_en: "W", intraday: false }
  ];

  const STATIC_COPY = [
    ["title", "textContent", "GabFin 波段研究戰情室", "GabFin Research Cockpit"],
    ["#chart-shell", "aria-label", "TradingView 波段研究圖表", "TradingView Swing Research Chart"],
    ["#tickers", "aria-label", "選擇股票", "Choose a stock"],
    ["#timeframes", "aria-label", "切換 K 線週期", "Chart timeframe"],
    ["#breadth-popover", "aria-label", "大盤環境明細", "Market breadth details"],
    ["#zen-status", "textContent", "專注模式 · 按 F 或 Esc 返回", "Zen Mode · Press F or Esc"],
    ["#bubbles", "aria-label", "圖表分析圖層", "Chart overlays"],
    ["#tv-legend", "aria-label", "游標 K 線數值", "Candle values at cursor"],
    ["#intraday-badge", "textContent", "盤中 23H 預覽｜日／週線為真實數據", "Intraday preview · Daily/weekly bars are observed"],
    ["#session-toggle", "aria-label", "盤中時段切換", "Intraday session"],
    ['[data-session="23h"]', "textContent", "23H 全時段", "23H ETH"],
    ['[data-session="rth"]', "textContent", "僅正盤", "RTH Only"],
    [".strategy-verdict-card", "aria-label", "一句話策略與白話結論", "Strategy and verdict"],
    ["#sentence-input", "aria-label", "用一句話描述想法", "Describe your strategy in one sentence"],
    ["#sentence-input", "placeholder", "用一句話描述想法，例如：「站上 20 日均線且出現波動收斂（VCP）」", "Example: Above the 20-day average with VCP contraction"],
    ['#strategy-form [type="submit"]', "textContent", "套用條件", "Apply Strategy"],
    ["#custom-toggle-btn", "textContent", "自訂條件／指標", "Customize Rules / Indicators"],
    ["#quick-chips", "aria-label", "圖表預設", "View presets"],
    ["#verdict-strip", "aria-label", "白話研究結論", "Research verdict"],
    [".deck-card", "aria-label", "研究體檢與部位試算", "Research and position sizing"],
    ["#tab-bar", "aria-label", "研究分頁", "Research tabs"]
  ];

  const BUBBLES = [
    { id: "sr", label: "支撐 / 阻力", label_en: "Support / Resistance" },
    { id: "trade_plan", label: "買點・停損・止盈", label_en: "Entry / Stop / Target" },
    { id: "vcp_rs", label: "波動收斂 (VCP)・相對強弱 (RS)", label_en: "VCP / RS Blue Dots" },
    { id: "ma", label: "均線 / 布林", label_en: "Moving Averages / Bollinger" },
    { id: "avwap_flow", label: "機構成本 (AVWAP)・資金流", label_en: "AVWAP / Money Flow" },
    { id: "vpfr", label: "籌碼集中區 (HVN)", label_en: "High-Volume Nodes (HVN)" },
    { id: "ai", label: "AI 重點圖釘", label_en: "AI Chart Pins" },
    { id: "clean", label: "純淨看圖", label_en: "Clean Chart" }
  ];

  const VIEW_PRESETS = [
    { id: "swing", label: "波段突破", label_en: "Swing Breakout",
      layers: ["sr", "trade_plan", "vcp_rs"],
      text: "出現波動收斂（VCP），規劃突破買點、停損和止盈",
      text_en: "VCP contraction with a breakout entry, stop and target" },
    { id: "pullback", label: "回測支撐", label_en: "Pullback Support",
      layers: ["sr", "trade_plan", "ma"], averages: ["sma20", "ema21", "bollinger"],
      text: "回測 20 日均線支撐帶與布林通道、嚴守停損底線",
      text_en: "Retest 20-day moving average support and Bollinger Bands with a firm stop" },
    { id: "volume", label: "籌碼壓力", label_en: "Volume & S/R",
      layers: ["sr", "vpfr"],
      text: "觀察籌碼集中區（HVN）、支撐與壓力",
      text_en: "Watch HVN volume, support and resistance" },
    { id: "trend", label: "趨勢純看", label_en: "Clean Trend",
      layers: ["ma"], averages: ["sma20", "sma50", "sma200"],
      text: "觀察 20 日、50 日及 200 日均線",
      text_en: "Watch the 20-day, 50-day and 200-day moving averages" }
  ];

  const STORAGE_KEY = "gabfin_cockpit_v34";
  const DEFAULT_BUBBLES = ["trade_plan", "vcp_rs", "ma"];
  const DEFAULT_AVERAGES = ["sma20", "sma50", "sma200", "bollinger"];
  const MAX_USER_LINES = 8;
  const MIN_PLAN_GAP = 0.05;
  const roundPrice = value => Math.round(value * 100) / 100;
  const planRatio = ({ entry, stop, target }) => (target - entry) / (entry - stop);
  const shortRatio = ratio => ratio < 0.01 ? "<0.01" : fmt2.format(ratio).replace(/\.?0+$/, "");
  const inputRatio = ratio => ratio < 0.01 ? Number(ratio.toPrecision(6)) : Number(ratio.toFixed(2));
  const validPlan = ({ entry, stop, target, riskPct }) =>
    [entry, stop, target, riskPct].every(isNum) &&
    stop > MIN_PLAN_GAP && entry > stop + MIN_PLAN_GAP && target > entry + MIN_PLAN_GAP &&
    riskPct > 0 && riskPct <= 20 && isNum(planRatio({ entry, stop, target }));
  const validLine = line => typeof line?.id === "string" && isNum(line.price) && line.price > 0;

  const TABS = [
    { id: "rules", label: "白話體檢", label_en: "Plain Checkup" },
    { id: "ai", label: "AI 重點 & 風險提醒", label_en: "AI Focus & Risks" },
    { id: "news", label: "個股新聞", label_en: "Stock News" },
    { id: "sizing", label: "買幾股才安全", label_en: "Position Sizing" },
    { id: "sources", label: "資料來源與狀態", label_en: "Data & Status" }
  ];

  const HUMAN_RULES = {
    "jlaw.stage2.trend-template": {
      q: "整體中長線趨勢有沒有維持多頭結構？",
      why: "檢查均線排列、年線斜率、與一年高低點距離及相對大盤強弱。",
      q_en: "Is the medium- and long-term trend still bullish?",
      why_en: "Check moving average alignment, the slope of the 200-day average, distance from the 52-week extremes and relative strength."
    },
    "jlaw.vcp.contraction-pivot": {
      q: "波動與量能是不是越洗越收斂、準備突破？",
      why: "洗盤幅度逐波縮小且成交量萎縮，代表浮額清洗乾淨。",
      q_en: "Are price swings and volume contracting ahead of a breakout?",
      why_en: "Shallower pullbacks and lower volume point to fading selling pressure."
    },
    "jlaw.entry.anti-chase-2pct": {
      q: "現在進場會不會追太高（離突破價超過 2%）？",
      why: "靠近關鍵突破買點時進場，才不會一買就承受拉回洗盤。",
      q_en: "Would this entry chase more than 2% above the breakout level?",
      why_en: "Buying close to the pivot limits exposure to a pullback after entry."
    },
    "jlaw.risk.8pct-hard-stop": {
      q: "萬一看錯方向，結構停損距離有沒有在 8% 內？",
      why: "波段單筆停損幅度太寬會稀釋部位並放大受傷程度。",
      q_en: "Is the structural stop within 8% of entry?",
      why_en: "A wider stop raises per-share risk and reduces the number of shares the risk budget can support."
    },
    "jlaw.risk.expectancy-2r": {
      q: "上方潛在獲利空間是不是至少有停損風險的 2 倍？",
      why: "賺賠比划算才值得出手，避免冒 1 元風險只賺不到 1 元。",
      q_en: "Is potential upside at least twice the risk to the stop?",
      why_en: "Compare the upside to the amount at risk per share before entering."
    },
    "jlaw.risk.progressive-exposure": {
      q: "大盤目前適合積極出手放大部位嗎？",
      why: "大盤多數股票轉弱時應縮小部位，等大盤轉強再加碼。",
      q_en: "Does market breadth support taking larger positions?",
      why_en: "Reduce exposure when most stocks weaken and reassess when participation improves."
    },
    "jlaw.regime.bear-sit-out": {
      q: "大盤指數是不是處於順風期（站穩關鍵均線）？",
      why: "大盤在年線下方時成功率偏低，優先保護現金與觀察強勢股。",
      q_en: "Are the major market indices holding their key moving averages?",
      why_en: "When the market is below its 200-day average, protect cash and watch relative leaders."
    },
    "jlaw.meta.ma-zone-layered-stop": {
      q: "股價有沒有守在 20 日均線支撐帶附近？",
      why: "強勢波段股常沿著月線（20 日均線／21 日指數均線）獲得買盤承接。",
      q_en: "Is price holding near the 20-day support zone?",
      why_en: "Strong swing stocks often find buyers near the 20-day SMA and 21-day EMA."
    },
    "minervini.vcp.failure-reset-dryup": {
      q: "整理末端有沒有出現賣壓竭盡的「極致量縮」？",
      why: "想賣的人都賣完了，稍微有買盤點火就容易向上推升。",
      q_en: "Has volume dried up near the end of the base?",
      why_en: "Quiet trading at the end of a base can signal that selling pressure has eased."
    },
    "qullamaggie.flag.20ma-tight-breakout": {
      q: "有沒有沿著上揚 20 日線走出緊湊旗形突破？",
      why: "急漲後窄幅橫盤且不破月線，屬於高動能延續型態。",
      q_en: "Has a tight flag broken out along a rising 20-day average?",
      why_en: "A narrow base after a sharp advance can support a momentum continuation."
    },
    "traderlion.leadership.rs-line-accumulation": {
      q: "相對強度（RS）有沒有領先股價創高並出現吸籌？",
      why: "大盤震盪時個股相對強弱線率先創高（藍點），通常是下一波領頭羊。",
      q_en: "Is the RS line making a new high before price?",
      why_en: "An RS blue dot during an uneven market may identify a stock gaining leadership."
    },
    "uspa.avwap.institutional-cost": {
      q: "股價有沒有站穩近期機構平均成本線（AVWAP）？",
      why: "股價高於關鍵轉折日以來的成交量加權均價，代表主力處於獲利守價狀態。",
      q_en: "Is price above the recent institutional cost reference (AVWAP)?",
      why_en: "Compare price with volume-weighted cost since the key turning point."
    },
    "uspa.orderflow.daily-proxy": {
      q: "近期上漲日的買盤力道有沒有壓過下跌日賣壓？",
      why: "觀察漲跌日量比與口袋買點，確認資金是流入還是流出。",
      q_en: "Has volume on up days outweighed volume on down days?",
      why_en: "Compare up/down volume and look for pocket pivots as evidence of accumulation."
    },
    "uspa.trap.failed-breakdown-bear-trap": {
      q: "近期有沒有出現「假跌破、真拉回」的洗盤訊號？",
      why: "跌破前低誘空後迅速放量站回支撐，常是波段起漲洗盤點。",
      q_en: "Has price reclaimed support after a false breakdown?",
      why_en: "A quick recovery on higher volume can signal that a break below support has failed."
    }
  };

  const MA_STYLES = {
    ema10: { label: "10日指數線", label_en: "EMA10", color: "#34d399", width: 1 },
    ema21: { label: "21日指數線", label_en: "EMA21", color: "#60a5fa", width: 1 },
    sma20: { label: "20日線", label_en: "SMA20", color: "#38bdf8", width: 1.5 },
    sma50: { label: "50日線", label_en: "SMA50", color: "#f59e0b", width: 1.5 },
    sma150: { label: "150日線", label_en: "SMA150", color: "#f472b6", width: 1 },
    sma200: { label: "200日線", label_en: "SMA200", color: "#a78bfa", width: 1.75 }
  };

  class AxisTagView {
    constructor(tag) { this.tag = tag; }
    coordinate() { return -10000; }
    fixedCoordinate() { return this.tag.y; }
    text() { return this.tag.text; }
    textColor() { return this.tag.textColor; }
    backColor() { return this.tag.backColor; }
    visible() { return true; }
    tickVisible() { return false; }
  }

  function findBarIdx(bars, dayStr, clamp = false) {
    if (!bars.length || !dayStr) return -1;
    for (let i = bars.length - 1; i >= 0; i--) {
      const b = bars[i];
      if (b.day === dayStr && (!b.session || b.session === "regular")) return i;
      if (b.start_day && b.start_day <= dayStr && dayStr <= b.day) return i;
    }
    if (!clamp) return -1;
    if (dayStr < (bars[0].start_day || bars[0].day)) return 0;
    if (dayStr > bars[bars.length - 1].day) return bars.length - 1;
    for (let i = bars.length - 1; i >= 0; i--) {
      if (bars[i].day <= dayStr) return i;
    }
    return 0;
  }

  const PILL_FONT = '600 12px "Inter", "Segoe UI", "Microsoft JhengHei", sans-serif';

  const PILL_HEIGHT = 18;

  function measurementText(a, b, bars, isIntraday) {
    const delta = b.price - a.price;
    const sign = delta < 0 ? "-" : "+";
    const move = sign + fmtPct(Math.abs(delta) / a.price * 100, 1) + " (" + sign + fmtMoney(Math.abs(delta)) + ")";
    const barIndex = point => Math.max(0, Math.min(bars.length - 1, Math.round(point.logical)));
    const first = barIndex(a);
    const last = barIndex(b);
    const count = Math.abs(last - first);
    const steps = msg(count + " 根 K 線", count + (count === 1 ? " bar" : " bars"));
    if (isIntraday) return move + " · " + steps;
    const aDay = Date.parse(bars[first].day);
    const bDay = Date.parse(bars[last].day);
    const days = Math.round(Math.abs(bDay - aDay) / 86400000);
    return move + " · " + steps + " · " + msg(days + " 天", days + (days === 1 ? " day" : " days"));
  }

  function pillWidth(ctx, text) {
    ctx.font = PILL_FONT;
    return Math.ceil(ctx.measureText(text).width) + 10;
  }

  function roundedRectPath(ctx, x, y, w, h, radii) {
    const corners = Array.isArray(radii) ? radii : [radii, radii, radii, radii];
    const limit = Math.max(0, Math.min(w, h) / 2);
    const [tl, tr, br, bl] = corners.map(r => Math.min(r, limit));
    ctx.beginPath();
    if (typeof ctx.roundRect === "function") {
      ctx.roundRect(x, y, w, h, [tl, tr, br, bl]);
      return;
    }
    ctx.moveTo(x + tl, y);
    ctx.arcTo(x + w, y, x + w, y + h, tr);
    ctx.arcTo(x + w, y + h, x, y + h, br);
    ctx.arcTo(x, y + h, x, y, bl);
    ctx.arcTo(x, y, x + w, y, tl);
    ctx.closePath();
  }

  function drawPill(ctx, text, x, y, bg, border, fg, align = "left") {
    const pw = pillWidth(ctx, text);
    const ph = PILL_HEIGHT;
    const rx = align === "right" ? x - pw : align === "center" ? x - pw / 2 : x;
    ctx.fillStyle = bg;
    roundedRectPath(ctx, rx, y, pw, ph, 5);
    ctx.fill();
    if (border) {
      ctx.strokeStyle = border;
      ctx.lineWidth = 1;
      roundedRectPath(ctx, rx + 0.5, y + 0.5, pw - 1, ph - 1, 5);
      ctx.stroke();
    }
    ctx.fillStyle = fg;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(text, rx + 5, y + ph / 2);
  }

  class CockpitOverlayPrimitive {
    constructor(getState) {
      this.getState = getState;
      this.param = null;
      this.axisViews = [];
      this.renderedPins = [];
      this.priceLabels = [];
      this._views = [
        {
          zOrder: () => "bottom",
          renderer: () => ({ draw: target => this.drawUnderlay(target) })
        },
        {
          zOrder: () => "top",
          renderer: () => ({ draw: target => this.drawForeground(target) })
        }
      ];
    }
    attached(param) {
      this.param = param;
      this.updateAllViews();
    }
    detached() {
      this.param = null;
      this.axisViews = [];
      this.renderedPins = [];
      this.priceLabels = [];
    }
    paneViews() { return this._views; }
    priceAxisViews() { return this.axisViews; }
    requestRedraw() {
      this.updateAllViews();
      this.param?.requestUpdate();
    }
    xOf(idx) {
      if (!this.param) return null;
      const c = this.param.chart.timeScale().logicalToCoordinate(idx);
      return c !== null && Number.isFinite(c) ? c : null;
    }
    yOf(price) {
      if (!this.param || !isNum(price)) return null;
      const c = this.param.series.priceToCoordinate(price);
      return c !== null && Number.isFinite(c) ? c : null;
    }
    autoscaleInfo(startLogical, endLogical) {
      const st = this.getState();
      if (!st || !st.active.has("trade_plan") || !st.bars.length) return null;
      if (endLogical < st.bars.length - 30) return null;
      const plan = st.scalePlan || st.plan;
      if (!plan || !isNum(plan.entry) || !isNum(plan.stop) || !isNum(plan.target)) return null;
      if (st.isIntraday) return null;
      return {
        priceRange: {
          minValue: Math.min(plan.stop, plan.entry),
          maxValue: Math.max(plan.target, plan.entry)
        }
      };
    }
    updateAllViews() {
      this.axisViews = this.buildAxisViews();
    }
    buildAxisViews() {
      if (!this.param) return [];
      const st = this.getState();
      if (!st || !st.bars.length) return [];
      const pal = PALETTES[st.theme];
      const s = st.ticker.structure || {};
      const vp = st.ticker.rolling_hvn || {};
      const levels = [
        ["avwap_flow", msg("成本", "AVWAP"), s.avwap, pal.cyan],
        ["vpfr", "POC", vp.poc_price, pal.amber]
      ];
      const { height } = this.param.chart.paneSize(0);
      return levels.flatMap(([layer, label, price, backColor]) => {
        if (!st.active.has(layer)) return [];
        const y = this.yOf(price);
        if (y === null || y < 6 || y > height - 6) return [];
        return [new AxisTagView({ y, text: label + " " + fmtPrice(price), backColor, textColor: "#ffffff" })];
      });
    }
    twoRPrice(plan) {
      const price = plan.entry + 2 * (plan.entry - plan.stop);
      return price < plan.target ? price : null;
    }
    planBounds(bars, width) {
      const lastIdx = bars.length - 1;
      const lastX = this.xOf(lastIdx) ?? (width - 36);
      const anchor = this.xOf(Math.max(0, lastIdx - 12));
      const right = width - 6;
      const left = Math.max(6, Math.min(anchor ?? (lastX - 105), right - 82));
      return { left, right };
    }
    drawUnderlay(target) {
      const st = this.getState();
      if (!st || !this.param || !st.bars.length) return;
      const bars = st.bars;
      const pal = PALETTES[st.theme];
      const s = st.ticker.structure || {};
      const vp = st.ticker.rolling_hvn || {};

      target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
        const W = mediaSize.width;
        const H = mediaSize.height;
        if (W <= 0 || H <= 0) return;
        const lastIdx = bars.length - 1;
        const lastX = this.xOf(lastIdx) ?? (W - 36);
        const rightEdge = W - 2;
        ctx.save();

        if (st.news) {
          const x = this.xOf(st.news.index);
          if (x !== null && x >= 0 && x <= W) {
            const width = Math.max(7, this.param.chart.timeScale().options().barSpacing);
            ctx.fillStyle = pal.extBand;
            ctx.fillRect(x - width / 2, 0, width, H);
            ctx.strokeStyle = pal.blueGlow;
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x, H);
            ctx.stroke();
          }
        }

        if (st.isIntraday) {
          const timeScale = this.param.chart.timeScale();
          const visible = timeScale.getVisibleLogicalRange();
          if (visible) {
            const halfBar = timeScale.options().barSpacing / 2;
            const end = Math.min(bars.length, Math.ceil(visible.to) + 1);
            for (let i = Math.max(0, Math.floor(visible.from)); i < end;) {
              const session = bars[i].session;
              const start = i++;
              while (i < end && bars[i].session === session) i++;
              if (session === "regular") continue;
              const left = Math.max(0, this.xOf(start) - halfBar);
              const right = Math.min(W, this.xOf(i - 1) + halfBar);
              if (right <= left) continue;
              ctx.fillStyle = session === "overnight" ? pal.nightBand : pal.extBand;
              roundedRectPath(ctx, left, 0, right - left, H, 4);
              ctx.fill();
            }
          }
        }

        if (st.active.has("vcp_rs")) {
          ctx.fillStyle = pal.vcpFill;
          asList(s.vcp?.legs).forEach(leg => {
            const iHi = findBarIdx(bars, leg.high?.day);
            const iLo = findBarIdx(bars, leg.low?.day);
            if (iHi < 0 || iLo < iHi) return;
            const x1 = this.xOf(iHi);
            const x2 = this.xOf(iLo);
            const y1 = this.yOf(toNum(leg.high?.price));
            const y2 = this.yOf(toNum(leg.low?.price));
            if ([x1, x2, y1, y2].some(v => v === null)) return;
            const left = iHi === iLo ? x1 - 7 : x1;
            const right = iHi === iLo ? x2 + 7 : x2;
            const bowl = Math.min(H - 26, Math.max(y1, y2) + 18);
            ctx.beginPath();
            ctx.moveTo(left, y1);
            ctx.quadraticCurveTo((left + right) / 2, bowl + 10, right, y2);
            ctx.closePath();
            ctx.fill();
          });
        }

        // 1. Right-margin Volume Profile (HVN + POC)
        if (st.active.has("vpfr")) {
          const bins = asList(vp.bins);
          const maxVol = Math.max(0, ...bins.map(b => toNum(b.volume) || 0));
          if (maxVol > 0) {
            const maxBarW = Math.min(118, W * 0.24);
            bins.forEach(bin => {
              const vol = toNum(bin.volume) || 0;
              const yTop = this.yOf(toNum(bin.high));
              const yBot = this.yOf(toNum(bin.low));
              if (vol <= 0 || yTop === null || yBot === null) return;
              const bw = Math.max(2, (vol / maxVol) * maxBarW);
              const ys = Math.min(yTop, yBot);
              const bh = Math.max(1.5, Math.abs(yBot - yTop) - 0.8);
              const isPoc = isNum(vp.poc_price) && Math.abs((toNum(bin.price) || 0) - vp.poc_price) < 0.02;
              ctx.fillStyle = isPoc ? pal.vpPoc : bin.is_hvn ? pal.vpHvn : pal.vpBar;
              roundedRectPath(ctx, W - bw, ys, bw, bh, 4);
              ctx.fill();
            });
          }
          if (isNum(vp.poc_price)) {
            const yPoc = this.yOf(vp.poc_price);
            if (yPoc !== null && yPoc >= 4 && yPoc <= H - 4) {
              const pocLeft = Math.max(12, W * 0.28);
              ctx.strokeStyle = pal.amber;
              ctx.lineWidth = 1.4;
              ctx.setLineDash([5, 4]);
              ctx.beginPath();
              ctx.moveTo(pocLeft, yPoc);
              ctx.lineTo(W, yPoc);
              ctx.stroke();
              ctx.setLineDash([]);
            }
          }
        }

        // 2. Support / Resistance & Pivot Resistance
        const rrActive = st.active.has("trade_plan") && st.plan;

        if (st.active.has("sr")) {
          asList(s.zones).forEach(z => {
            const idx = findBarIdx(bars, z.day, true);
            const sx = Math.max(0, this.xOf(idx) ?? 0);
            const ex = Math.max(sx + 16, rightEdge);
            const yHi = this.yOf(toNum(z.high));
            const yLo = this.yOf(toNum(z.low));
            const yLv = this.yOf(toNum(z.price));
            if (yHi === null || yLo === null) return;
            const top = Math.min(yHi, yLo);
            const bh = Math.max(2, Math.abs(yLo - yHi));
            const isSup = z.kind === "support";
            ctx.fillStyle = isSup ? pal.supportFill : pal.resistFill;
            roundedRectPath(ctx, sx, top, ex - sx, bh, 4);
            ctx.fill();
            if (yLv !== null) {
              ctx.strokeStyle = isSup ? pal.up : pal.down;
              ctx.lineWidth = 1.1;
              ctx.setLineDash([4, 4]);
              ctx.beginPath();
              ctx.moveTo(sx, yLv);
              ctx.lineTo(ex, yLv);
              ctx.stroke();
              ctx.setLineDash([]);
            }
          });
          if (isNum(s.pivot)) {
            const yPiv = this.yOf(s.pivot);
            const yAnti = this.yOf(s.anti_chase_limit);
            if (yPiv !== null) {
              const left = Math.max(12, lastX - Math.min(220, W * 0.42));
              if (yAnti !== null && rightEdge > left) {
                const top = Math.min(yPiv, yAnti);
                ctx.fillStyle = pal.antiChaseFill;
                roundedRectPath(ctx, left, top, rightEdge - left, Math.max(2, Math.abs(yPiv - yAnti)), 4);
                ctx.fill();
              }
              ctx.strokeStyle = pal.blue;
              ctx.lineWidth = 1.3;
              ctx.setLineDash([6, 4]);
              ctx.beginPath();
              ctx.moveTo(left, yPiv);
              ctx.lineTo(rightEdge, yPiv);
              ctx.stroke();
              ctx.setLineDash([]);
            }
          }
        }

        // 3. TradingView Long Position Risk-Reward Block
        if (rrActive) {
          const { entry, stop, target } = st.plan;
          const yEntry = this.yOf(entry);
          const yStop = this.yOf(stop);
          const yTarget = this.yOf(target);
          if (yEntry !== null && yStop !== null && yTarget !== null && entry > stop) {
            const { left: boxLeft, right: boxRight } = this.planBounds(bars, W);
            const boxW = boxRight - boxLeft;

            ctx.fillStyle = pal.profitFill;
            roundedRectPath(ctx, boxLeft, yTarget, boxW, yEntry - yTarget, [6, 6, 0, 0]);
            ctx.fill();
            ctx.strokeStyle = pal.profitStroke;
            ctx.lineWidth = 1;
            ctx.stroke();

            ctx.fillStyle = pal.stopFill;
            roundedRectPath(ctx, boxLeft, yEntry, boxW, yStop - yEntry, [0, 0, 6, 6]);
            ctx.fill();
            ctx.strokeStyle = pal.stopStroke;
            ctx.stroke();

            const y2r = this.yOf(this.twoRPrice(st.plan));
            if (y2r !== null) {
              ctx.strokeStyle = pal.profitStroke;
              ctx.setLineDash([4, 4]);
              ctx.beginPath();
              ctx.moveTo(boxLeft, y2r);
              ctx.lineTo(boxRight, y2r);
              ctx.stroke();
              ctx.setLineDash([]);
            }

            ctx.strokeStyle = pal.blue;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(boxLeft, yEntry);
            ctx.lineTo(boxRight, yEntry);
            ctx.stroke();

            for (const [id, y, color] of [["target", yTarget, pal.up], ["entry", yEntry, pal.blue], ["stop", yStop, pal.down]]) {
              const highlighted = st.planHover === id;
              if (highlighted) {
                ctx.strokeStyle = color;
                ctx.lineWidth = 2.5;
                ctx.beginPath();
                ctx.moveTo(boxLeft, y);
                ctx.lineTo(boxRight, y);
                ctx.stroke();
              }
              if (id === "entry" && !highlighted) continue;
              ctx.fillStyle = highlighted ? color : pal.blue;
              const size = highlighted ? 8 : 6;
              for (const x of [boxLeft, boxRight]) {
                roundedRectPath(ctx, x - size / 2, y - size / 2, size, size, 2);
                ctx.fill();
              }
            }
          }
        }

        ctx.restore();
      });
    }
    drawForeground(target) {
      this.renderedPins = [];
      this.priceLabels = [];
      const st = this.getState();
      if (!st || !this.param || !st.bars.length) return;
      const bars = st.bars;
      const pal = PALETTES[st.theme];
      const s = st.ticker.structure || {};

      target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
        const W = mediaSize.width;
        const H = mediaSize.height;
        if (W <= 0 || H <= 0) return;
        ctx.save();

        // 1. VCP Contraction Bowl Arcs + Price RS Blue Dots
        const contractions = [];
        if (st.active.has("vcp_rs")) {
          const legs = asList(s.vcp?.legs);
          legs.forEach((leg, idx) => {
            const iHi = findBarIdx(bars, leg.high?.day);
            const iLo = findBarIdx(bars, leg.low?.day);
            if (iHi < 0 || iLo < iHi) return;
            const x1 = this.xOf(iHi);
            const x2 = this.xOf(iLo);
            const y1 = this.yOf(toNum(leg.high?.price));
            const y2 = this.yOf(toNum(leg.low?.price));
            if (x1 === null || x2 === null || y1 === null || y2 === null) return;
            const sx = iHi === iLo ? x1 - 7 : x1;
            const ex = iHi === iLo ? x2 + 7 : x2;
            const bowlY = Math.min(H - 26, Math.max(y1, y2) + 18);

            ctx.strokeStyle = pal.amber;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(sx, y1);
            ctx.quadraticCurveTo((sx + ex) / 2, bowlY + 10, ex, y2);
            ctx.stroke();

            const depth = toNum(leg.depth);
            const txt = depth !== null ? ("T" + (idx + 1) + " -" + (depth * 100).toFixed(1) + "%") : ("T" + (idx + 1));
            contractions.push({ text: txt, x: (sx + ex) / 2, y: Math.min(H - PILL_HEIGHT - 2, bowlY + 2) });
          });

          const dtl = asList(s.dtl);
          if (dtl.length >= 2) {
            const iA = findBarIdx(bars, dtl[0].day);
            const iB = findBarIdx(bars, dtl[1].day);
            const pA = toNum(dtl[0].price);
            const pB = toNum(dtl[1].price);
            if (iA >= 0 && iB > iA && isNum(pA) && isNum(pB)) {
              const xA = this.xOf(iA);
              const yA = this.yOf(pA);
              const endI = Math.min(bars.length - 1, iB + Math.round((iB - iA) * 0.9));
              const proj = pB + ((pB - pA) * (endI - iB)) / (iB - iA);
              const xE = this.xOf(endI);
              const yE = this.yOf(proj);
              if (xA !== null && yA !== null && xE !== null && yE !== null) {
                ctx.strokeStyle = pal.violet;
                ctx.lineWidth = 1.5;
                ctx.setLineDash([5, 4]);
                ctx.beginPath();
                ctx.moveTo(xA, yA);
                ctx.lineTo(xE, yE);
                ctx.stroke();
                ctx.setLineDash([]);
              }
            }
          }

          bars.forEach((b, idx) => {
            if (!b.rs_blue_dot) return;
            const x = this.xOf(idx);
            const yHi = this.yOf(b.high);
            if (x === null || yHi === null || x < 0 || x > W) return;
            const dy = Math.max(12, yHi - 10);
            ctx.fillStyle = pal.blueGlow;
            ctx.beginPath();
            ctx.arc(x, dy, 7, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = pal.blue;
            ctx.beginPath();
            ctx.arc(x, dy, 3.8, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 1.1;
            ctx.stroke();
          });
        }

        // 2. AVWAP Anchor & Order-Flow Markers (sleek geometric dots + single latest callout)
        if (st.active.has("avwap_flow")) {
          const anchorDay = s.avwap_anchor_day;
          if (anchorDay) {
            const aIdx = findBarIdx(bars, anchorDay, false);
            if (aIdx >= 0) {
              const ax = this.xOf(aIdx);
              const ay = this.yOf(bars[aIdx].avwap ?? bars[aIdx].low);
              if (ax !== null && ay !== null && ax >= 0 && ax <= W) {
                ctx.fillStyle = pal.cyan;
                ctx.beginPath();
                ctx.arc(ax, ay, 4.5, 0, Math.PI * 2);
                ctx.fill();
                ctx.strokeStyle = "#ffffff";
                ctx.lineWidth = 1.2;
                ctx.stroke();
              }
            }
          }
          let lastMarkerX = -Infinity;
          let latestFlowHit = null;
          bars.forEach((b, idx) => {
            if (!b.pocket_pivot && !b.undercut_and_rally) return;
            const x = this.xOf(idx);
            const yLo = this.yOf(b.low);
            if (x === null || yLo === null || x < 8 || x > W - 8 || x - lastMarkerX < 14) return;
            const my = Math.min(H - 12, yLo + 8);
            ctx.fillStyle = b.pocket_pivot ? pal.up : pal.amber;
            ctx.beginPath();
            if (b.pocket_pivot) {
              ctx.moveTo(x, my - 4);
              ctx.lineTo(x - 4, my + 3);
              ctx.lineTo(x + 4, my + 3);
              ctx.closePath();
            } else {
              ctx.arc(x, my, 3.2, 0, Math.PI * 2);
            }
            ctx.fill();
            lastMarkerX = x;
            latestFlowHit = { x, my, label: b.pocket_pivot ? msg("口袋買點", "Pocket Pivot") : msg("洗盤拉回", "Support Reclaim"), col: b.pocket_pivot ? pal.up : pal.amber };
          });
          if (latestFlowHit) {
            ctx.font = '600 12px "Inter", "Microsoft JhengHei", sans-serif';
            ctx.fillStyle = latestFlowHit.col;
            ctx.textAlign = "center";
            ctx.textBaseline = "top";
            ctx.fillText(latestFlowHit.label, Math.min(W - 34, Math.max(30, latestFlowHit.x)), Math.min(H - 20, latestFlowHit.my + 5));
          }
        }

        // 3. AI Numbered Pins
        if (st.active.has("ai")) {
          const pins = [];
          asList(st.ticker.ai_callouts).forEach((item, idx) => {
            const bIdx = findBarIdx(bars, item.day, false);
            if (bIdx < 0) return;
            const ax = this.xOf(bIdx);
            const rawPrice = toNum(item.price) ?? bars[bIdx].high;
            const ay = this.yOf(rawPrice);
            if (ax === null || ay === null || ax < 10 || ax > W - 10) return;
            const cx = Math.max(14, Math.min(W - 14, ax));
            let cy = Math.max(38, Math.min(H - 24, ay - 22));
            while (pins.some(p => Math.hypot(p.x - cx, p.y - cy) < 23)) {
              cy += 23;
              if (cy > H - 18) break;
            }
            const order = idx + 1;
            const selected = st.selectedPinOrder === order;
            ctx.strokeStyle = pal.violet;
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(ax, Math.max(12, Math.min(H - 12, ay)));
            ctx.lineTo(cx, cy);
            ctx.stroke();

            if (selected) {
              ctx.fillStyle = "rgba(167, 139, 250, 0.32)";
              ctx.beginPath();
              ctx.arc(cx, cy, 14, 0, Math.PI * 2);
              ctx.fill();
            }
            ctx.fillStyle = selected ? pal.blue : pal.violet;
            ctx.beginPath();
            ctx.arc(cx, cy, 10, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 1.5;
            ctx.stroke();

            ctx.font = '700 12px "Inter", "Segoe UI", sans-serif';
            ctx.fillStyle = "#ffffff";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(String(order), cx, cy + 0.5);
            pins.push({ x: cx, y: cy, r: 12, order, item });
          });
          this.renderedPins = pins;
        }

        ctx.strokeStyle = pal.violet;
        ctx.lineWidth = 1.3;
        ctx.setLineDash([5, 4]);
        for (const line of st.userLines) {
          const y = this.yOf(line.price);
          if (y === null || y < 0 || y > H) continue;
          ctx.beginPath();
          ctx.moveTo(0, y);
          ctx.lineTo(W, y);
          ctx.stroke();
        }
        ctx.setLineDash([]);

        // Each pill locks strictly onto its exact price line (above/below for position bounds, centered otherwise).
        const overlaps = (a, b) => a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;
        const place = (label, price, bg, border, fg, anchor = "center") => {
          const y = this.yOf(price);
          if (y === null) return;
          const width = pillWidth(ctx, label);
          const y1 = anchor === "above"
            ? y - PILL_HEIGHT
            : anchor === "below"
              ? y
              : y - PILL_HEIGHT / 2;
          const y2 = y1 + PILL_HEIGHT;
          if (y1 < 2 || y2 > H - 2) return;
          let x2 = W - 8;
          while (x2 - width >= 8) {
            const x1 = x2 - width;
            const overlap = this.priceLabels.find(p => overlaps({ x1, x2, y1, y2 }, p));
            if (overlap) {
              x2 = overlap.x1 - 8;
            } else {
              drawPill(ctx, label, x2, y1, bg, border, fg, "right");
              this.priceLabels.push({ label, price, x1, x2, y1, y2, anchor });
              return;
            }
          }
        };
        const secondary = (label, price, color) => place(label, price, pal.pillBg, color, color, "center");
        const plan = st.active.has("trade_plan") && st.plan;
        if (plan && plan.entry > plan.stop) {
          const { entry, stop, target, targetR } = plan;
          const change = price => fmtSignedPct((price - entry) / entry * 100, 1);
          const ratio = shortRatio(targetR) + "R";
          place(msg("止盈目標 ", "Take Profit ") + fmtMoney(target) + " (" + change(target) + " · " + ratio + ")",
            target, pal.planTargetBg, null, pal.tagText, "above");
          const shares = fmt0.format(st.shares) + msg("股", " sh");
          place(msg("觀察買點 ", "Watch Entry ") + fmtMoney(entry) + " · " + ratio + " · " + shares,
            entry, pal.planEntryBg, pal.planEntryBorder, pal.tagText, "above");
          place(msg("停損底線 ", "Stop Floor ") + fmtMoney(stop) + " (" + change(stop) + ")",
            stop, pal.planStopBg, null, pal.tagText, "below");
          const p2r = this.twoRPrice(plan);
          if (p2r !== null) {
            place("2R " + fmtMoney(p2r) + " (" + change(p2r) + ")", p2r, pal.plan2rBg, null, pal.tagText, "center");
          }
        }
        for (const line of st.userLines) {
          secondary(msg("自訂價 ", "My Line ") + fmtMoney(line.price), line.price, pal.violet);
        }
        if (st.active.has("vpfr") && isNum(st.ticker.rolling_hvn?.poc_price)) {
          const poc = st.ticker.rolling_hvn.poc_price;
          secondary(msg("最大量價區 (POC) ", "POC ") + fmtMoney(poc), poc, pal.amber);
        }
        if (st.active.has("avwap_flow") && isNum(s.avwap)) {
          secondary(msg("機構平均成本 ", "AVWAP ") + fmtMoney(s.avwap), s.avwap, pal.cyan);
        }
        if (st.active.has("sr")) {
          asList(s.zones).forEach(zone => {
            const support = zone.kind === "support";
            const price = toNum(zone.price);
            secondary((support ? msg("波段支撐 ", "Swing Support ") : msg("前高壓力 ", "Prior Resistance ")) + fmtMoney(price), price, support ? pal.up : pal.down);
          });
          if (isNum(s.pivot) && (!plan || Math.abs(plan.entry - s.pivot) >= 0.05)) {
            secondary(msg("觀察突破價 ", "Breakout Level ") + fmtMoney(s.pivot), s.pivot, pal.blue);
          }
        }

        const drawn = [...this.priceLabels];
        for (const { text, x, y } of contractions) {
          const half = pillWidth(ctx, text) / 2;
          const box = { x1: x - half, x2: x + half, y1: y, y2: y + PILL_HEIGHT };
          if (box.x1 < 2 || box.x2 > W - 2 || box.y1 < 2 || drawn.some(placed => overlaps(box, placed))) continue;
          drawPill(ctx, text, x, y, pal.pillBg, pal.amber, pal.amber, "center");
          drawn.push(box);
        }

        if (st.news) {
          const x = this.xOf(st.news.index);
          if (x !== null && x >= 0 && x <= W) {
            const half = pillWidth(ctx, st.news.barDay) / 2 + 4;
            drawPill(ctx, st.news.barDay, Math.max(half, Math.min(W - half, x)), 5,
              pal.pillBg, pal.blue, pal.textStrong, "center");
          }
        }
        if (st.measurement) {
          const { start, end } = st.measurement;
          const x1 = this.xOf(start.logical);
          const x2 = this.xOf(end.logical);
          const y1 = this.yOf(start.price);
          const y2 = this.yOf(end.price);
          if ([x1, x2, y1, y2].every(isNum)) {
            const x = Math.min(x1, x2);
            const y = Math.min(y1, y2);
            const w = Math.max(2, Math.abs(x2 - x1));
            const h = Math.max(2, Math.abs(y2 - y1));
            ctx.fillStyle = pal.blueGlow;
            ctx.strokeStyle = pal.blue;
            ctx.lineWidth = 1;
            roundedRectPath(ctx, x, y, w, h, 5);
            ctx.fill();
            ctx.stroke();
            const copy = measurementText(start, end, bars, st.isIntraday);
            const half = pillWidth(ctx, copy) / 2 + 4;
            const cx = Math.max(half, Math.min(W - half, x + w / 2));
            const cy = Math.max(4, Math.min(H - PILL_HEIGHT - 4, y - PILL_HEIGHT - 4));
            drawPill(ctx, copy, cx, cy, pal.pillBg, pal.blue, pal.textStrong, "center");
          }
        }

        ctx.restore();
      });
    }
  }

  class RsBlueDotPrimitive {
    constructor(getState) {
      this.getState = getState;
      this.param = null;
      this._views = [{
        zOrder: () => "top",
        renderer: () => ({ draw: target => this.draw(target) })
      }];
    }
    attached(param) { this.param = param; }
    detached() { this.param = null; }
    paneViews() { return this._views; }
    requestRedraw() { this.param?.requestUpdate(); }
    draw(target) {
      const st = this.getState();
      if (!st || !this.param || !st.bars.length) return;
      const pal = PALETTES[st.theme];
      const bars = st.bars;
      target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
        const W = mediaSize.width;
        const H = mediaSize.height;
        if (W <= 0 || H <= 0) return;
        ctx.save();
        let dotCount = 0;
        bars.forEach((b, idx) => {
          if (!b.rs_blue_dot || !isNum(b.rs_line)) return;
          dotCount++;
          const x = this.param.chart.timeScale().logicalToCoordinate(idx);
          const y = this.param.series.priceToCoordinate(b.rs_line);
          if (x === null || y === null || x < 0 || x > W) return;
          ctx.fillStyle = pal.blueGlow;
          ctx.beginPath();
          ctx.arc(x, y, 7.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = pal.blue;
          ctx.beginPath();
          ctx.arc(x, y, 4, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 1.2;
          ctx.stroke();
        });
        const label = msg(`相對強弱 (RS) 對比 SPY · 藍點 ${dotCount}`,
                          `RS vs SPY · ${dotCount} blue dots`);
        ctx.font = '600 12px "Inter", "Microsoft JhengHei", sans-serif';
        ctx.fillStyle = pal.text;
        ctx.textAlign = "left";
        ctx.textBaseline = "top";
        ctx.fillText(label, 8, 5, W - 16);
        ctx.restore();
      });
    }
  }

  function mondayKey(dayStr) {
    const [y, m, d] = dayStr.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    const dow = dt.getUTCDay();
    const diff = dow === 0 ? -6 : 1 - dow;
    dt.setUTCDate(dt.getUTCDate() + diff);
    return dt.toISOString().slice(0, 10);
  }

  function addRollingIndicators(bars) {
    const periods = [20, 50, 150, 200];
    const sums = [0, 0, 0, 0];
    let e10 = null;
    let e21 = null;
    bars.forEach((b, idx) => {
      for (let i = 0; i < periods.length; i++) {
        const period = periods[i];
        sums[i] += b.close;
        if (idx >= period) sums[i] -= bars[idx - period].close;
      }
      if (!isNum(b.sma20)) b.sma20 = isNum(b.bb_middle) ? b.bb_middle : idx >= 19 ? sums[0] / 20 : null;
      if (!isNum(b.sma50)) b.sma50 = idx >= 49 ? sums[1] / 50 : null;
      if (!isNum(b.sma150)) b.sma150 = idx >= 149 ? sums[2] / 150 : null;
      if (!isNum(b.sma200)) b.sma200 = idx >= 199 ? sums[3] / 200 : null;
      e10 = e10 === null ? b.close : (b.close * (2 / 11) + e10 * (9 / 11));
      e21 = e21 === null ? b.close : (b.close * (2 / 22) + e21 * (20 / 22));
      if (!isNum(b.ema10)) b.ema10 = e10;
      if (!isNum(b.ema21)) b.ema21 = e21;
      if (!isNum(b.bb_upper) && idx >= 19) {
        const mean = sums[0] / 20;
        let sq = 0;
        for (let i = idx - 19; i <= idx; i++) sq += (bars[i].close - mean) ** 2;
        const sd = Math.sqrt(sq / 20);
        b.bb_middle = mean;
        b.bb_upper = mean + 2 * sd;
        b.bb_lower = mean - 2 * sd;
      }
    });
    return bars;
  }

  function buildWeeklyBars(dailyBars) {
    const groups = new Map();
    dailyBars.forEach(b => {
      const key = mondayKey(b.day);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(b);
    });
    const out = [];
    groups.forEach(list => {
      const first = list[0];
      const last = list[list.length - 1];
      out.push({
        time: last.day,
        day: last.day,
        start_day: first.day,
        open: first.open,
        high: Math.max(...list.map(x => x.high)),
        low: Math.min(...list.map(x => x.low)),
        close: last.close,
        volume: list.reduce((acc, x) => acc + (x.volume || 0), 0),
        ema10: last.ema10,
        ema21: last.ema21,
        sma20: last.bb_middle ?? last.sma20,
        sma50: last.sma50,
        sma150: last.sma150,
        sma200: last.sma200,
        bb_upper: last.bb_upper,
        bb_middle: last.bb_middle,
        bb_lower: last.bb_lower,
        avwap: last.avwap,
        avwap_anchor_day: last.avwap_anchor_day,
        rs_line: last.rs_line,
        rs_blue_dot: list.some(x => x.rs_blue_dot),
        pocket_pivot: list.some(x => x.pocket_pivot),
        undercut_and_rally: list.some(x => x.undercut_and_rally)
      });
    });
    return addRollingIndicators(out);
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function hashStr(str) {
    let h = 2166136261 >>> 0;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return h;
  }

  const MARKET_TZ = "America/New_York";
  const ET_OFFSET = new Intl.DateTimeFormat("en-US", { timeZone: MARKET_TZ, timeZoneName: "shortOffset" });
  const ET_CLOCK = new Intl.DateTimeFormat("en-GB", { timeZone: MARKET_TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const ET_DAY = new Intl.DateTimeFormat("en-US", { timeZone: MARKET_TZ, month: "2-digit", day: "2-digit" });
  const ET_STAMP = new Intl.DateTimeFormat("sv-SE", { timeZone: MARKET_TZ, dateStyle: "short", timeStyle: "short" });
  const ET_SESSIONS = [
    { id: "overnight", start: -180, end: 240 },
    { id: "pre", start: 240, end: 570 },
    { id: "regular", start: 570, end: 960 },
    { id: "after", start: 960, end: 1200 }
  ];

  function tradeDayMidnight(day) {
    const utc = Date.parse(day + "T00:00:00Z");
    const offset = ET_OFFSET.formatToParts(utc + 43200000).find(p => p.type === "timeZoneName").value;
    return utc / 1000 - Number(offset.slice(3)) * 3600;
  }

  function bridgeKnots(count, open, close, noise, rng) {
    const knots = new Array(count + 1);
    knots[0] = 0;
    for (let i = 1; i <= count; i++) knots[i] = knots[i - 1] + rng() - 0.5;
    const drift = knots[count];
    for (let i = 1; i < count; i++) {
      const fraction = i / count;
      knots[i] = open + (close - open) * fraction + (knots[i] - drift * fraction) * noise;
    }
    knots[0] = open;
    knots[count] = close;
    return knots;
  }

  function buildIntradayBars(symbol, dailyBars, tfSpec, sessionMode) {
    const { mins, days } = tfSpec;
    const sessions = sessionMode === "rth" ? ET_SESSIONS.slice(2, 3) : ET_SESSIONS;
    const barsPerDay = sessions.reduce((n, s) => n + Math.ceil((s.end - s.start) / mins), 0);
    const warmupDays = Math.ceil(199 / barsPerDay);
    const displayDays = Math.min(days, Math.max(1, dailyBars.length - warmupDays));
    const displayStart = Math.max(0, dailyBars.length - displayDays);
    const micro = [];

    for (let d = Math.max(0, displayStart - warmupDays); d < dailyBars.length; d++) {
      const bar = dailyBars[d];
      const prev = dailyBars[d - 1];
      const next = dailyBars[d + 1];
      const midnight = tradeDayMidnight(bar.day);
      const prevClose = prev?.close ?? bar.open;
      const gap = bar.open - prevClose;
      const overnightOpen = prevClose + gap * 0.23;
      const preOpen = prevClose + gap * 0.65;
      const afterClose = bar.close + ((next?.open ?? bar.close) - bar.close) * 0.23;
      const opens = { overnight: overnightOpen, pre: preOpen, regular: bar.open, after: bar.close };
      const closes = { overnight: preOpen, pre: bar.open, regular: bar.close, after: afterClose };
      const range = Math.max(0.02, bar.high - bar.low);

      for (const { id: session, start, end } of sessions) {
        const regular = session === "regular";
        const count = Math.ceil((end - start) / mins);
        const rng = mulberry32(hashStr([symbol, bar.day, tfSpec.id, session].join(":")));
        const open = opens[session];
        const close = closes[session];
        const noise = regular ? range * 0.28 : range * 0.24 / Math.sqrt(count);
        const knots = bridgeKnots(count, open, close, noise, rng);
        if (regular) {
          // Map interior bridge knots into the daily range and pin both extremes to wicks.
          const min = Math.min(...knots);
          const max = Math.max(...knots);
          if (max > min) {
            for (let i = 1; i < count; i++) {
              const price = bar.low + (knots[i] - min) / (max - min) * (bar.high - bar.low);
              knots[i] = Math.max(bar.low, Math.min(bar.high, price));
            }
          }
        }
        const highSlot = Math.floor(rng() * count);
        const lowSlot = (highSlot + Math.floor(count / 2)) % count;
        const weights = new Array(count);
        let weightSum = 0;
        for (let i = 0; i < count; i++) {
          const u = 2 * i / Math.max(1, count - 1) - 1;
          weights[i] = (0.55 + 1.15 * u * u) * (0.75 + 0.5 * rng());
          weightSum += weights[i];
        }
        const volume = (bar.volume || 0) * (regular ? 1 : session === "overnight" ? 0.015 : 0.045);
        const wick = range / Math.sqrt(count) * (regular ? 0.65 : 0.085);
        for (let i = 0; i < count; i++) {
          const bo = knots[i];
          const bc = knots[i + 1];
          let high = Math.max(bo, bc) + wick * rng();
          let low = Math.min(bo, bc) - wick * rng();
          if (regular) {
            high = i === highSlot ? bar.high : Math.min(bar.high, high);
            low = i === lowSlot ? bar.low : Math.max(bar.low, low);
          }
          const minute = start + i * mins;
          const fraction = Math.max(0, Math.min(1, (Math.min(end, minute + mins) - 570) / 390));
          const rsStart = prev?.rs_line ?? bar.rs_line;
          const avStart = prev?.avwap ?? bar.avwap;
          micro.push({
            time: midnight + minute * 60,
            day: bar.day,
            session,
            open: bo, high, low, close: bc,
            volume: volume * weights[i] / weightSum,
            avwap: isNum(bar.avwap) ? avStart + (bar.avwap - avStart) * fraction : bar.avwap,
            avwap_anchor_day: bar.avwap_anchor_day,
            rs_line: isNum(bar.rs_line) ? rsStart + (bar.rs_line - rsStart) * fraction : bar.rs_line,
            rs_blue_dot: regular && bar.rs_blue_dot && i === highSlot,
            pocket_pivot: regular && bar.pocket_pivot && i === count - 1,
            undercut_and_rally: regular && bar.undercut_and_rally && i === lowSlot
          });
        }
      }
    }

    return addRollingIndicators(micro).slice(-(dailyBars.length - displayStart) * barsPerDay);
  }

  function normalizeData(data) {
    const breadth = data.market_breadth || {};
    breadth.total_symbols ??= breadth.universe_size ?? 18;
    breadth.pct_above_sma50 ??= breadth.breadth_pct ?? 0;
    breadth.max_exposure_pct ??= breadth.exposure_cap_pct ?? 0;

    asList(data.tickers).forEach(t => {
      const st = t.structure ||= {};
      const rr = st.risk_reward || {};
      st.pivot = toNum(st.pivot);
      st.anti_chase_limit = toNum(st.anti_chase_limit);
      st.entry_price = toNum(st.entry_price ?? rr.entry ?? st.pivot ?? t.close);
      st.stop_price = toNum(st.stop_price ?? rr.stop ?? st.hard_stop);
      st.avwap = toNum(st.avwap ?? st.anchored_vwap);
      t.bars = addRollingIndicators(
        asList(t.bars).slice().sort((a, b) => String(a.day).localeCompare(String(b.day)))
      );
    });
  }

  function detectHostTheme() {
    const root = document.documentElement;
    const body = document.body;
    const attrStr = [
      root.getAttribute("data-theme"),
      root.getAttribute("data-mode"),
      body?.getAttribute("data-theme"),
      root.className,
      body?.className
    ].filter(Boolean).join(" ").toLowerCase();
    if (/\blight\b/.test(attrStr) && !/\bdark\b/.test(attrStr)) return "light";
    if (/\bdark\b/.test(attrStr) && !/\blight\b/.test(attrStr)) return "dark";

    const css = getComputedStyle(root);
    const bgToken = css.getPropertyValue("--background").trim() || css.getPropertyValue("--card").trim();
    if (bgToken) {
      const probe = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
      if (probe) {
        for (const cand of [bgToken, "hsl(" + bgToken + ")"]) {
          probe.clearRect(0, 0, 1, 1);
          probe.fillStyle = "#010203";
          probe.fillStyle = cand;
          probe.fillRect(0, 0, 1, 1);
          const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data;
          if (a > 0 && !(r === 1 && g === 2 && b === 3 && cand !== "#010203")) {
            const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
            return lum > 0.5 ? "light" : "dark";
          }
        }
      }
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }

  function boot(data) {
    normalizeData(data);
    const $ = id => document.getElementById(id);
    const root = document.documentElement;
    const isStandalone = (window.self === window.top) && !getComputedStyle(document.documentElement).getPropertyValue('--background').trim();
    if (isStandalone) root.dataset.standalone = "true";
    const LWC = window.LightweightCharts;
    const tickers = asList(data.tickers);
    const rules = asList(data.rule_catalog);
    const indicators = [
      { id: "sma20", label: "20 日均線（月線）", label_en: "20-day SMA" },
      ...asList(data.indicator_catalog)
    ];
    const breadth = data.market_breadth || {};
    const account = data.account || {};
    const equity = toNum(account.equity) ?? 100316.13;
    const accountShares = plan => Math.max(0, Math.floor(equity * (plan.riskPct / 100) / (plan.entry - plan.stop)));

    const defaultPlans = new Map(tickers.map(t => {
      const st = t.structure || {};
      const entry = roundPrice(isNum(st.entry_price) ? st.entry_price : t.close);
      const stop = roundPrice(isNum(st.stop_price) && st.stop_price < entry ? st.stop_price : entry * 0.93);
      return [t.symbol, { riskPct: 1, entry, stop, target: roundPrice(entry + 3 * (entry - stop)), targetR: 3 }];
    }));
    const symbolSettings = new Map();
    const symbolState = () => symbolSettings.get(state.ticker.symbol);
    const currentPlan = () => symbolState().plan || defaultPlans.get(state.ticker.symbol);
    const defaultTheme = () => isStandalone ? "dark" : detectHostTheme();

    let saved;
    try { saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY)); }
    catch (_) { /* The demo also works with storage blocked. */ }

    function restoreSymbols(prefs) {
      for (const { symbol } of tickers) {
        const record = prefs?.symbols?.[symbol];
        const plan = record?.plan;
        const lines = Array.isArray(record?.userLines) ? record.userLines.filter(validLine).slice(0, MAX_USER_LINES) : [];
        symbolSettings.set(symbol, {
          plan: plan && validPlan(plan) ? {
            entry: plan.entry, stop: plan.stop, target: plan.target, targetR: planRatio(plan), riskPct: plan.riskPct
          } : null,
          userLines: lines.map(({ id, price }) => ({ id, price }))
        });
      }
    }

    function savePreferences() {
      const symbols = Object.fromEntries([...symbolSettings].filter(([, item]) => item.plan || item.userLines.length));
      const prefs = {
        lang: language, theme: state.theme, timeframe: state.timeframe, sessionMode: state.session,
        activeBubbles: [...state.active], selectedMAs: [...state.selectedMAs], symbols
      };
      try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs)); }
      catch (_) { /* Session state remains usable when storage is blocked. */ }
    }

    restoreSymbols(saved);
    language = saved?.lang === "en" ? "en" : "zh";
    const state = {
      ticker: tickers.find(t => t.symbol === "MU") || tickers[0],
      timeframe: TIMEFRAMES.some(tf => tf.id === saved?.timeframe) ? saved.timeframe : "D",
      session: saved?.sessionMode === "rth" ? "rth" : "23h",
      theme: ["light", "dark"].includes(saved?.theme) ? saved.theme : defaultTheme(),
      active: new Set(Array.isArray(saved?.activeBubbles) ? saved.activeBubbles.filter(id => BUBBLES.some(b => b.id === id && id !== "clean")) : DEFAULT_BUBBLES),
      appliedRuleCards: new Map(),
      ruleAddedLayers: new Set(),
      selectedMAs: new Set(Array.isArray(saved?.selectedMAs) ? saved.selectedMAs.filter(id => Object.hasOwn(MA_STYLES, id) || id === "bollinger") : DEFAULT_AVERAGES),
      selectedRules: new Set(rules.filter(r => r.default_selected).map(r => r.card_id)),
      tab: "rules",
      hoverIdx: null,
      selectedPinOrder: null,
      evidenceKey: null,
      evidenceAnchorDay: null,
      tfCache: new Map(),
      zen: false,
      rulerArmed: false,
      measurement: null,
      news: null,
      planHover: null,
      drag: null
    };

    function currentTfSpec() {
      return TIMEFRAMES.find(tf => tf.id === state.timeframe) || TIMEFRAMES[7];
    }

    function getBarsForCurrentState() {
      const sym = state.ticker.symbol;
      const tf = currentTfSpec();
      const cacheKey = sym + ":" + tf.id + (tf.intraday ? ":" + state.session : "");
      if (state.tfCache.has(cacheKey)) return state.tfCache.get(cacheKey);
      let res;
      if (tf.id === "D") {
        res = state.ticker.bars.map(b => ({ ...b, time: b.day }));
      } else if (tf.id === "W") {
        res = buildWeeklyBars(state.ticker.bars);
      } else {
        res = buildIntradayBars(sym, state.ticker.bars, tf, state.session);
      }
      state.tfCache.set(cacheKey, res);
      return res;
    }

    let currentBars = getBarsForCurrentState();
    let syncSizing = null;
    let nextLineId = 0;

    // Initialize TradingView Lightweight Charts v5.3.0
    const chartEl = $("tv-chart");
    const initPal = PALETTES[state.theme];
    function chartHeight() {
      const wantRs = state.active.has("vcp_rs");
      if (!isStandalone) return wantRs ? 405 : 335;
      if (state.zen) return Math.round(Math.max(480, Math.min(760, window.innerHeight * 0.76)));
      if (window.matchMedia("(641px <= width <= 800px)").matches) return wantRs ? 380 : 310;
      return Math.round(Math.max(400, Math.min(620, window.innerHeight * 0.56))) + (wantRs ? 85 : 0);
    }

    const chart = LWC.createChart(chartEl, {
      width: chartEl.clientWidth || 680,
      height: chartHeight(),
      layout: {
        background: { type: LWC.ColorType.Solid, color: initPal.bg },
        textColor: initPal.text,
        fontSize: 12,
        fontFamily: '"Inter", "Segoe UI", "Microsoft JhengHei", system-ui, sans-serif',
        attributionLogo: true
      },
      grid: {
        vertLines: { color: initPal.grid },
        horzLines: { color: initPal.grid }
      },
      crosshair: {
        mode: LWC.CrosshairMode ? LWC.CrosshairMode.Normal : 0
      },
      rightPriceScale: {
        borderColor: initPal.border,
        scaleMargins: { top: 0.10, bottom: 0.24 }
      },
      timeScale: {
        borderColor: initPal.border,
        rightOffset: RIGHT_OFFSET,
        barSpacing: 7.5,
        minBarSpacing: 0.01,
        timeVisible: false,
        secondsVisible: false,
        tickMarkFormatter: (time, type) => typeof time !== "number" ? null :
          (type >= LWC.TickMarkType.Time ? ET_CLOCK : ET_DAY).format(time * 1000)
      },
      localization: {
        locale: msg("zh-TW", "en-US"),
        timeFormatter: time => typeof time === "number" ? ET_STAMP.format(time * 1000) + msg(" 美東", " ET") :
          typeof time === "string" ? time :
          [time.year, String(time.month).padStart(2, "0"), String(time.day).padStart(2, "0")].join("-")
      },
      handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: false, pinch: true },
      kineticScroll: { mouse: true, touch: true }
    });

    const timeScale = chart.timeScale();
    let wheelFrame = 0;
    let wheelTarget = null;
    let wheelPosition = null;
    let wheelLerp = 0.26;
    let gesture = null;
    let lastPointerX = null;
    let defaultViewport = true;

    function cancelWheelMotion() {
      cancelAnimationFrame(wheelFrame);
      wheelFrame = 0;
      wheelTarget = null;
      wheelPosition = null;
    }

    function advanceWheelMotion() {
      const range = wheelPosition;
      if (!range || !wheelTarget) {
        cancelWheelMotion();
        return;
      }
      const fromStep = wheelTarget.from - range.from;
      const toStep = wheelTarget.to - range.to;
      if (Math.max(Math.abs(fromStep), Math.abs(toStep)) < 0.04) {
        timeScale.setVisibleLogicalRange(wheelTarget);
        cancelWheelMotion();
        return;
      }
      wheelPosition = { from: range.from + fromStep * wheelLerp,
                        to: range.to + toStep * wheelLerp };
      timeScale.setVisibleLogicalRange(wheelPosition);
      wheelFrame = requestAnimationFrame(advanceWheelMotion);
    }

    function clampWheelSpan(span) {
      return Math.max(8, Math.min(currentBars.length + RIGHT_OFFSET + 12, span));
    }

    function wheelRange(from, span) {
      const last = currentBars.length - 1;
      const boundedSpan = clampWheelSpan(span);
      const boundedFrom = Math.max(Math.min(0, 1 - boundedSpan),
        Math.min(last - 1, last + RIGHT_OFFSET + 12 - boundedSpan, from));
      return { from: boundedFrom, to: boundedFrom + boundedSpan };
    }

    function zoomAnchor(clientX, range) {
      const width = timeScale.width();
      if (!width) return null;
      const { left, right } = chartEl.getBoundingClientRect();
      const x = Number.isFinite(clientX) && clientX >= left && clientX <= right ? clientX : lastPointerX;
      const localX = x === null ? width / 2 : Math.max(0, Math.min(width, x - left));
      const logical = timeScale.coordinateToLogical(localX);
      const spacing = timeScale.options().barSpacing;
      if (!Number.isFinite(logical) || !spacing) return null;
      const anchor = logical + (localX - timeScale.logicalToCoordinate(logical)) / spacing;
      // Lightweight Charts' logical range includes both endpoint bars.
      return { logical: anchor, rightFraction: (range.to - anchor + 0.5) / (range.to - range.from + 1) };
    }

    function zoomRange(anchor, span) {
      const boundedSpan = clampWheelSpan(span);
      const to = anchor.logical + anchor.rightFraction * (boundedSpan + 1) - 0.5;
      return { from: to - boundedSpan, to };
    }

    chartEl.addEventListener("wheel", e => {
      e.preventDefault();
      if (gesture || state.drag) return;
      const range = timeScale.getVisibleLogicalRange();
      const width = timeScale.width();
      if (!range || !width || currentBars.length < 2) return;
      const base = wheelTarget ?? range;
      const span = base.to - base.from;
      const units = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? chartEl.clientHeight : 1;
      const isPinch = e.ctrlKey === true;
      if (!isPinch && Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        wheelTarget = wheelRange(base.from + e.deltaX * units / width * span, span);
      } else {
        const anchor = zoomAnchor(e.clientX, range);
        if (!e.deltaY || !anchor) return;
        const zoomRate = isPinch ? Math.log(2.5) * 4.5 / 100 : Math.log(1.2) / 100;
        wheelTarget = zoomRange(anchor, span * Math.exp(e.deltaY * units * zoomRate));
      }
      wheelLerp = isPinch ? 0.44 : 0.26;
      defaultViewport = false;
      if (!wheelFrame) {
        wheelPosition = range;
        wheelFrame = requestAnimationFrame(advanceWheelMotion);
      }
    }, { passive: false });

    chartEl.addEventListener("gesturestart", e => {
      e.preventDefault();
      if (state.drag) return;
      cancelWheelMotion();
      const range = timeScale.getVisibleLogicalRange();
      if (!range || currentBars.length < 2) return;
      const anchor = zoomAnchor(e.clientX, range);
      if (anchor) gesture = { anchor, span: range.to - range.from };
    }, { passive: false });

    chartEl.addEventListener("gesturechange", e => {
      e.preventDefault();
      if (!gesture || !Number.isFinite(e.scale)) return;
      defaultViewport = false;
      timeScale.setVisibleLogicalRange(zoomRange(gesture.anchor, gesture.span / Math.pow(Math.max(0.1, e.scale), 1.35)));
    }, { passive: false });

    chartEl.addEventListener("gestureend", e => {
      e.preventDefault();
      gesture = null;
    }, { passive: false });

    function resetViewport() {
      cancelWheelMotion();
      gesture = null;
      defaultViewport = true;
      chart.priceScale("right").applyOptions({ autoScale: true });
      chart.panes()[1]?.priceScale("right").applyOptions({ autoScale: true });
      const paneWidth = Math.max(1, chartEl.clientWidth - 88);
      // Reserve room for full-length labels even when the chart is narrow.
      const candleCount = Math.max(3, Math.floor(RIGHT_OFFSET * (paneWidth / 166 - 1)));
      const shown = Math.min(currentBars.length, candleCount, currentTfSpec().intraday ? 95 : Infinity);
      const last = currentBars.length - 1;
      if (last >= 0) timeScale.setVisibleLogicalRange({ from: last - shown + 1, to: last + RIGHT_OFFSET });
      overlayPrimitive.requestRedraw();
    }

    const candleSeries = chart.addSeries(LWC.CandlestickSeries, {
      upColor: initPal.up,
      downColor: initPal.down,
      borderVisible: false,
      wickUpColor: initPal.up,
      wickDownColor: initPal.down
    });

    const volumeSeries = chart.addSeries(LWC.HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      priceLineVisible: false,
      lastValueVisible: false
    });
    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 }
    });

    const overlayPrimitive = new CockpitOverlayPrimitive(() => {
      const plan = currentPlan();
      return {
        ticker: state.ticker,
        bars: currentBars,
        active: state.active,
        theme: state.theme,
        plan,
        scalePlan: state.drag?.scalePlan,
        planHover: state.planHover,
        shares: accountShares(plan),
        userLines: symbolState().userLines,
        measurement: state.measurement,
        news: state.news,
        isIntraday: currentTfSpec().intraday,
        selectedPinOrder: state.selectedPinOrder
      };
    });
    candleSeries.attachPrimitive(overlayPrimitive);

    let extraMainSeries = [];
    let rsSeries = null;
    let rsPrimitive = null;

    window.__cockpitDebug = {
      getPaneCount: () => chart.panes().length,
      getTimeframe: () => state.timeframe,
      getSymbol: () => state.ticker.symbol,
      getActiveBubbles: () => [...state.active],
      getAxisLabels: () => overlayPrimitive.priceAxisViews().map(view => view.text()),
      getPriceLabels: () => overlayPrimitive.priceLabels.map(label => ({ ...label })),
      getTheme: () => state.theme,
      getPlan: () => ({ ...currentPlan() }),
      getUserLines: () => symbolState().userLines.map(line => ({ ...line })),
      getMeasurementReadout: () => state.measurement
        ? measurementText(state.measurement.start, state.measurement.end, currentBars, currentTfSpec().intraday)
        : null,
      getNewsHighlight: () => state.news ? { ...state.news } : null,
      getDragOptions: () => ({ pan: chart.options().handleScroll.pressedMouseMove, scale: chart.options().handleScale.axisPressedMouseMove }),
      getVisibleRange: () => timeScale.getVisibleLogicalRange(),
      getBars: () => currentBars.map(b => ({ ...b })),
      priceToCoordinate: price => candleSeries.priceToCoordinate(price),
      logicalToCoordinate: logical => timeScale.logicalToCoordinate(logical)
    };

    function syncChartHeight() {
      const width = chartEl.clientWidth;
      const height = chartHeight();
      chartEl.style.height = height + "px";
      if (width > 0) chart.resize(width, height);
    }

    function syncRsSubPane(pal) {
      const wantRs = state.active.has("vcp_rs");
      const rsPoints = currentBars.flatMap(b => isNum(b.rs_line) ? [{ time: b.time, value: Number(b.rs_line.toFixed(4)) }] : []);
      if (wantRs && rsPoints.length > 0) {
        if (chart.panes().length < 2) {
          chart.addPane(true);
        }
        if (!rsSeries) {
          rsSeries = chart.addSeries(LWC.LineSeries, {
            color: pal.blue,
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            crosshairMarkerVisible: true,
            title: msg("相對強弱", "RS")
          }, 1);
          rsPrimitive = new RsBlueDotPrimitive(() => ({
            bars: currentBars,
            theme: state.theme
          }));
          rsSeries.attachPrimitive(rsPrimitive);
        } else {
          rsSeries.applyOptions({ color: pal.blue, title: msg("相對強弱", "RS") });
        }
        rsSeries.setData(rsPoints);
        const panes = chart.panes();
        if (panes[1]) {
          try { panes[1].setHeight(85); } catch (_) { panes[1].setStretchFactor(1); }
          panes[1].priceScale("right").applyOptions({
            autoScale: true,
            scaleMargins: { top: 0.22, bottom: 0.12 }
          });
        }
        rsPrimitive?.requestRedraw();
      } else {
        if (rsSeries) {
          try { chart.removeSeries(rsSeries); } catch (_) {}
          rsSeries = null;
          rsPrimitive = null;
        }
        while (chart.panes().length > 1) {
          try { chart.removePane(1); } catch (_) { break; }
        }
      }
    }

    function syncOverlaySeries(pal) {
      extraMainSeries.forEach(s => {
        try { chart.removeSeries(s); } catch (_) {}
      });
      extraMainSeries = [];

      if (state.active.has("ma")) {
        Object.entries(MA_STYLES).forEach(([key, cfg]) => {
          if (!state.selectedMAs.has(key)) return;
          const pts = currentBars.flatMap(b => isNum(b[key]) ? [{ time: b.time, value: Number(b[key].toFixed(2)) }] : []);
          if (!pts.length) return;
          const line = chart.addSeries(LWC.LineSeries, {
            color: cfg.color,
            lineWidth: cfg.width,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
            ...(currentTfSpec().intraday && (key === "sma150" || key === "sma200")
              ? { autoscaleInfoProvider: () => null } : {})
          }, 0);
          line.setData(pts);
          extraMainSeries.push(line);
        });

        if (state.selectedMAs.has("bollinger")) {
          ["bb_upper", "bb_lower"].forEach(bbKey => {
            const pts = currentBars.flatMap(b => isNum(b[bbKey]) ? [{ time: b.time, value: Number(b[bbKey].toFixed(2)) }] : []);
            if (!pts.length) return;
            const bbLine = chart.addSeries(LWC.LineSeries, {
              color: state.theme === "dark" ? "rgba(148, 163, 184, 0.48)" : "rgba(100, 116, 139, 0.45)",
              lineWidth: 1,
              lineStyle: LWC.LineStyle ? LWC.LineStyle.Dashed : 2,
              priceLineVisible: false,
              lastValueVisible: false,
              crosshairMarkerVisible: false
            }, 0);
            bbLine.setData(pts);
            extraMainSeries.push(bbLine);
          });
        }
      }

      if (state.active.has("avwap_flow")) {
        const segments = [];
        let seg = [];
        let curAnchor;
        currentBars.forEach(b => {
          if (!isNum(b.avwap)) {
            if (seg.length) { segments.push(seg); seg = []; }
            curAnchor = undefined;
            return;
          }
          if (curAnchor !== undefined && b.avwap_anchor_day !== curAnchor) {
            if (seg.length) segments.push(seg);
            seg = [];
          }
          curAnchor = b.avwap_anchor_day;
          seg.push({ time: b.time, value: Number(b.avwap.toFixed(2)) });
        });
        if (seg.length) segments.push(seg);
        segments.forEach(pts => {
          const avSeries = chart.addSeries(LWC.LineSeries, {
            color: pal.cyan,
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false
          }, 0);
          avSeries.setData(pts);
          extraMainSeries.push(avSeries);
        });
      }
    }

    function updateFlowBadge() {
      const badge = $("flow-badge");
      const parts = [];
      const st = state.ticker.structure || {};
      const vp = state.ticker.rolling_hvn || {};
      if (st.activeFlow || state.active.has("avwap_flow")) {
        const ud = toNum(st.order_flow?.up_down_volume_ratio);
        const clv = toNum(st.order_flow?.close_location_value);
        const ratio = isNum(ud) ? ud.toFixed(2) + "×" : "—";
        const location = isNum(clv) ? Math.round(clv * 100) + "%" : "—";
        parts.push(msg(`資金流：漲跌量比 ${ratio} · 收盤位置 ${location}`,
                       `Money Flow: Up/Down Volume ${ratio} · Close Location ${location}`));
      }
      if (state.active.has("vpfr") && isNum(vp.poc_price)) {
        const hvnNear = vp.nearest_hvn_above ?? vp.nearest_hvn_below;
        parts.push(msg("最大量價區 (POC) ", "Point of Control (POC) ") + fmtMoney(vp.poc_price)
          + (isNum(hvnNear) ? msg(" · 鄰近大量區 ", " · Nearby HVN ") + fmtMoney(hvnNear) : ""));
      }
      badge.hidden = parts.length === 0;
      badge.textContent = parts.join(" ｜ ");
    }

    function renderChartData(resetView = true) {
      if (resetView) cancelWheelMotion();
      currentBars = getBarsForCurrentState();
      if (state.news) state.news = mapNews(state.news.id, state.news.day);
      const pal = PALETTES[state.theme];
      const tf = currentTfSpec();

      $("intraday-badge").hidden = !tf.intraday;
      $("session-toggle").hidden = !tf.intraday;
      $("session-toggle").querySelectorAll("[data-session]").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.dataset.session === state.session));
      });
      chart.applyOptions({
        timeScale: {
          timeVisible: tf.intraday,
          secondsVisible: false
        }
      });

      syncChartHeight();

      candleSeries.setData(currentBars.map(b => ({
        time: b.time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close
      })));

      volumeSeries.setData(currentBars.map(b => ({
        time: b.time,
        value: b.volume || 0,
        color: b.close >= b.open ? pal.volUp : pal.volDown
      })));

      syncOverlaySeries(pal);
      syncRsSubPane(pal);
      overlayPrimitive.requestRedraw();
      updateFlowBadge();

      if (resetView) {
        resetViewport();
        revealNewsBar();
      }
      state.hoverIdx = null;
      renderLegend();
    }

    function renderLegend() {
      const host = $("tv-legend");
      if (!currentBars.length) {
        host.textContent = "";
        return;
      }
      const idx = state.hoverIdx !== null && currentBars[state.hoverIdx] ? state.hoverIdx : currentBars.length - 1;
      const bar = currentBars[idx];
      const prev = idx > 0 ? currentBars[idx - 1] : null;
      const chgPct = prev && prev.close > 0 ? ((bar.close - prev.close) / prev.close) * 100 : ((bar.close - bar.open) / (bar.open || 1)) * 100;
      const up = chgPct >= 0;

      const wrap = el("div", null, "tv-legend-inner mono");
      const timeTxt = currentTfSpec().intraday ? ET_STAMP.format(bar.time * 1000) + msg(" 美東", " ET") : bar.day;
      wrap.append(
        el("strong", state.ticker.symbol + " · " + localized(currentTfSpec(), "label")),
        el("span", timeTxt, "dim"),
        el("span", msg("開 ", "Open ") + fmtPrice(bar.open)),
        el("span", msg("高 ", "High ") + fmtPrice(bar.high)),
        el("span", msg("低 ", "Low ") + fmtPrice(bar.low)),
        el("span", msg("收 ", "Close ") + fmtPrice(bar.close)),
        el("span", fmtSignedPct(chgPct), up ? "up" : "down"),
        el("span", msg("量 ", "Vol ") + fmtVol(bar.volume), "dim")
      );
      if (state.active.has("ma")) {
        Object.keys(MA_STYLES).forEach(k => {
          if (state.selectedMAs.has(k) && isNum(bar[k])) {
            const sp = el("span", localized(MA_STYLES[k], "label") + " " + fmtPrice(bar[k]));
            sp.style.color = MA_STYLES[k].color;
            wrap.append(sp);
          }
        });
      }
      if (state.active.has("avwap_flow") && isNum(bar.avwap)) {
        wrap.append(el("span", msg("機構成本 ", "AVWAP ") + fmtPrice(bar.avwap), "info"));
      }
      host.replaceChildren(wrap);
    }

    chart.subscribeCrosshairMove(param => {
      if (!param || param.time === undefined || param.time === null) {
        if (state.hoverIdx !== null) {
          state.hoverIdx = null;
          renderLegend();
        }
        return;
      }
      const idx = currentBars.findIndex(b => b.time === param.time);
      if (idx >= 0 && idx !== state.hoverIdx) {
        state.hoverIdx = idx;
        renderLegend();
      }
    });

    const nameControl = (button, label) => {
      button.title = label;
      button.setAttribute("aria-label", label);
    };

    function updateRulerControl() {
      const button = $("ruler-btn");
      nameControl(button, msg("測量尺（Shift + 拖曳）", "Ruler (Shift + drag)"));
      button.setAttribute("aria-pressed", String(state.rulerArmed));
    }

    function setZen(enabled) {
      state.zen = enabled;
      $("zen-btn").setAttribute("aria-pressed", String(enabled));
      $("zen-status").hidden = !enabled;
      document.querySelector(".strategy-verdict-card").hidden = enabled;
      document.querySelector(".deck-card").hidden = enabled;
      syncChartHeight();
    }

    function setPlan(plan) {
      const defaults = defaultPlans.get(state.ticker.symbol);
      symbolState().plan = plan && ["entry", "stop", "target", "riskPct"].some(k => plan[k] !== defaults[k])
        ? { ...plan, targetR: planRatio(plan) } : null;
      overlayPrimitive.requestRedraw();
    }

    function clearMeasurement() {
      if (state.drag?.kind === "ruler") finishDrag();
      if (!state.measurement && !state.rulerArmed) return;
      state.measurement = null;
      state.rulerArmed = false;
      updateRulerControl();
      chartEl.style.cursor = "";
      overlayPrimitive.requestRedraw();
    }

    function chartPoint(event) {
      const rect = chartEl.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    }

    function inPricePane({ x, y }) {
      const { width, height } = chart.paneSize(0);
      return x >= 0 && x < width && y >= 0 && y < height;
    }

    function nearestPlanLine(point) {
      if (!state.active.has("trade_plan") || !inPricePane(point)) return null;
      const { left, right } = overlayPrimitive.planBounds(currentBars, chart.paneSize(0).width);
      if (point.x < left || point.x > right) return null;
      const plan = currentPlan();
      let field = null;
      let distance = 7;
      for (const key of ["target", "entry", "stop"]) {
        const y = overlayPrimitive.yOf(plan[key]);
        if (y !== null && Math.abs(point.y - y) <= distance) {
          field = key;
          distance = Math.abs(point.y - y);
        }
      }
      return field;
    }

    function setPlanHover(field) {
      if (state.planHover === field) return;
      state.planHover = field;
      overlayPrimitive.requestRedraw();
    }

    function rulerPoint(point) {
      const { width, height } = chart.paneSize(0);
      const x = Math.max(0, Math.min(width - 1, point.x));
      const y = Math.max(0, Math.min(height - 1, point.y));
      const index = timeScale.coordinateToLogical(x);
      const price = candleSeries.coordinateToPrice(y);
      const spacing = timeScale.options().barSpacing;
      if (!isNum(index) || !isNum(price) || price <= 0 || !spacing || !currentBars.length) return null;
      const logical = index + (x - timeScale.logicalToCoordinate(index)) / spacing;
      return { logical, price };
    }

    function startDrag(event, kind, extra) {
      const opts = chart.options();
      state.drag = {
        kind, pointerId: event.pointerId, pointerType: event.pointerType,
        pan: opts.handleScroll.pressedMouseMove, touchPan: opts.handleScroll.horzTouchDrag,
        scale: { ...opts.handleScale.axisPressedMouseMove }, ...extra
      };
      chart.applyOptions({
        handleScroll: { pressedMouseMove: false, horzTouchDrag: false },
        handleScale: { axisPressedMouseMove: false }
      });
      chartEl.style.cursor = kind === "plan" ? "ns-resize" : "crosshair";
      try { chartEl.setPointerCapture?.(event.pointerId); }
      catch (_) { /* Window pointer handlers also complete uncaptured drags. */ }
      event.preventDefault();
    }

    function finishDrag() {
      const drag = state.drag;
      if (!drag) return;
      state.drag = null;
      chart.applyOptions({
        handleScroll: { pressedMouseMove: drag.pan, horzTouchDrag: drag.touchPan },
        handleScale: { axisPressedMouseMove: drag.scale }
      });
      if (chartEl.hasPointerCapture?.(drag.pointerId)) chartEl.releasePointerCapture(drag.pointerId);
      if (drag.kind === "plan" && drag.changed) savePreferences();
      setPlanHover(null);
      chartEl.style.cursor = "";
      overlayPrimitive.requestRedraw();
    }

    function toggleUserLine(point) {
      const lines = symbolState().userLines;
      let nearest = -1;
      let distance = 7;
      for (const [i, line] of lines.entries()) {
        const y = overlayPrimitive.yOf(line.price);
        if (y !== null && Math.abs(y - point.y) <= distance) {
          nearest = i;
          distance = Math.abs(y - point.y);
        }
      }
      if (nearest >= 0) {
        lines.splice(nearest, 1);
        showRuleToast(() => msg("已移除自訂價位線", "Removed custom line"));
      } else {
        const price = candleSeries.coordinateToPrice(point.y);
        if (!isNum(price) || price <= 0) return;
        if (lines.length >= MAX_USER_LINES) {
          showRuleToast(() => msg("每個股票最多 8 條自訂價位線", "Up to 8 custom lines per symbol"));
          return;
        }
        lines.push({ id: Date.now().toString(36) + "-" + nextLineId++, price });
        showRuleToast(() => msg("已新增自訂價位線", "Added custom line"));
      }
      savePreferences();
      overlayPrimitive.requestRedraw();
    }

    function pinAt(point, padding) {
      if (!state.active.has("ai")) return null;
      return overlayPrimitive.renderedPins.find(p => Math.hypot(p.x - point.x, p.y - point.y) <= p.r + padding);
    }

    let pointerDownPos = null;
    let claimedClick = false;
    chartEl.addEventListener("pointerdown", e => {
      if (e.button !== 0 || !e.isPrimary || state.drag) return;
      cancelWheelMotion();
      const point = chartPoint(e);
      pointerDownPos = point;
      claimedClick = false;
      if (!inPricePane(point)) {
        if (!e.shiftKey && !e.altKey && !state.rulerArmed) clearMeasurement();
        return;
      }
      if (e.altKey) {
        e.preventDefault();
        claimedClick = true;
        return;
      }
      if (e.shiftKey || state.rulerArmed) {
        const start = rulerPoint(point);
        if (!start) return;
        claimedClick = true;
        setPlanHover(null);
        state.rulerArmed = false;
        updateRulerControl();
        state.measurement = { start, end: start };
        startDrag(e, "ruler", {});
        overlayPrimitive.requestRedraw();
        return;
      }
      clearMeasurement();
      const field = nearestPlanLine(point);
      if (field) {
        claimedClick = true;
        setPlanHover(field);
        startDrag(e, "plan", { field, scalePlan: currentPlan(), changed: false });
      }
    }, { capture: true });

    chartEl.addEventListener("pointermove", e => {
      lastPointerX = e.clientX;
      if (state.drag) return;
      if (e.buttons || e.pointerType === "touch") defaultViewport = false;
      const point = chartPoint(e);
      const measuring = (e.shiftKey || state.rulerArmed) && inPricePane(point);
      const field = measuring || e.altKey ? null : nearestPlanLine(point);
      setPlanHover(field);
      chartEl.style.cursor = measuring ? "crosshair" : field ? "ns-resize" : pinAt(point, 2) ? "pointer" : "";
    });
    chartEl.addEventListener("pointerleave", () => {
      if (state.drag) return;
      setPlanHover(null);
      chartEl.style.cursor = "";
    });

    window.addEventListener("pointermove", e => {
      const drag = state.drag;
      if (drag?.pointerId !== e.pointerId) return;
      const point = chartPoint(e);
      if (drag.kind === "ruler") {
        const end = rulerPoint(point);
        if (end) state.measurement.end = end;
        overlayPrimitive.requestRedraw();
        return;
      }
      const price = candleSeries.coordinateToPrice(point.y);
      if (!isNum(price)) return;
      const plan = { ...currentPlan(), [drag.field]: roundPrice(price) };
      if (!validPlan(plan) || plan[drag.field] === currentPlan()[drag.field]) return;
      drag.changed = true;
      setPlan(plan);
      syncSizing?.();
    });

    function endPointerDrag(e) {
      if (state.drag?.pointerId === e.pointerId) finishDrag();
    }
    // Pointer capture routes events to the chart. A claimed touch still needs
    // to cancel page scrolling and the library's separate TouchEvent handler.
    function claimTouchDrag(e) {
      if (state.drag?.pointerType !== "touch") return;
      if (e.touches.length > 1) {
        if (state.drag.kind === "ruler") clearMeasurement();
        else finishDrag();
        return;
      }
      if (e.cancelable) e.preventDefault();
      e.stopPropagation();
    }
    const captureTouch = { capture: true, passive: false };
    chartEl.addEventListener("touchstart", claimTouchDrag, captureTouch);
    chartEl.addEventListener("touchmove", claimTouchDrag, captureTouch);

    window.addEventListener("pointerup", endPointerDrag);
    window.addEventListener("pointercancel", endPointerDrag);
    chartEl.addEventListener("lostpointercapture", endPointerDrag);

    chartEl.addEventListener("click", e => {
      const point = chartPoint(e);
      if (!inPricePane(point)) return;
      if (pointerDownPos && Math.hypot(point.x - pointerDownPos.x, point.y - pointerDownPos.y) > 5) return;
      if (e.altKey && !e.shiftKey) {
        toggleUserLine(point);
        return;
      }
      if (e.shiftKey || claimedClick) return;
      clearMeasurement();
      const hit = pinAt(point, 3);
      if (hit) {
        state.selectedPinOrder = hit.order;
        overlayPrimitive.requestRedraw();
        openEvidence(hit.item.evidence_key || "swing_summary", hit.item.day);
      }
    });

    $("ruler-btn").addEventListener("click", () => {
      if (state.rulerArmed) {
        clearMeasurement();
      } else {
        state.rulerArmed = true;
        updateRulerControl();
        chartEl.style.cursor = "crosshair";
      }
    });
    $("zen-btn").addEventListener("click", () => setZen(!state.zen));

    let previousWidth = chartEl.clientWidth;
    new ResizeObserver(() => {
      if (chartEl.clientWidth === previousWidth) return;
      previousWidth = chartEl.clientWidth;
      syncChartHeight();
      if (defaultViewport) resetViewport();
    }).observe(chartEl);
    window.addEventListener("resize", syncChartHeight);

    function applyTheme(nextTheme) {
      const changed = nextTheme !== state.theme;
      state.theme = nextTheme;
      root.dataset.cockpitTheme = nextTheme;
      $("cockpit").dataset.cockpitTheme = nextTheme;
      const next = nextTheme === "dark" ? "light" : "dark";
      const themeBtn = $("theme-btn");
      themeBtn.dataset.nextTheme = next;
      nameControl(themeBtn, next === "light" ? msg("切換淺色模式", "Switch to Light Theme") : msg("切換深色模式", "Switch to Dark Theme"));
      if (!changed) return;
      const pal = PALETTES[nextTheme];
      chart.applyOptions({
        layout: {
          background: { type: LWC.ColorType.Solid, color: pal.bg },
          textColor: pal.text
        },
        grid: {
          vertLines: { color: pal.grid },
          horzLines: { color: pal.grid }
        },
        rightPriceScale: { borderColor: pal.border },
        timeScale: { borderColor: pal.border }
      });
      candleSeries.applyOptions({
        upColor: pal.up,
        downColor: pal.down,
        wickUpColor: pal.up,
        wickDownColor: pal.down
      });
      volumeSeries.setData(currentBars.map(b => ({
        time: b.time,
        value: b.volume || 0,
        color: b.close >= b.open ? pal.volUp : pal.volDown
      })));
      syncOverlaySeries(pal);
      syncRsSubPane(pal);
      overlayPrimitive.requestRedraw();
    }

    $("theme-btn").addEventListener("click", () => {
      const next = state.theme === "dark" ? "light" : "dark";
      applyTheme(next);
      savePreferences();
    });

    function onHostThemeChange() {
      const detected = detectHostTheme();
      if (!isStandalone && detected !== state.theme) applyTheme(detected);
    }

    new MutationObserver(onHostThemeChange).observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "style", "data-theme", "data-mode", "color-scheme"]
    });
    new MutationObserver(onHostThemeChange).observe(document.body, {
      attributes: true,
      attributeFilter: ["class", "style", "data-theme"]
    });
    if (window.matchMedia) {
      window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", onHostThemeChange);
    }

    $("reset-view-btn").addEventListener("click", resetViewport);
    $("session-toggle").addEventListener("click", e => {
      const btn = e.target.closest("[data-session]");
      if (!btn || state.session === btn.dataset.session) return;
      state.session = btn.dataset.session;
      clearMeasurement();
      savePreferences();
      renderChartData(true);
    });

    // Top Bar: Ticker Pills
    function selectTicker(ticker) {
      if (state.ticker === ticker) return;
      finishDrag();
      clearMeasurement();
      clearNews();
      state.ticker = ticker;
      state.appliedRuleCards.clear();
      if (state.ruleAddedLayers.size) {
        for (const id of state.ruleAddedLayers) state.active.delete(id);
        state.ruleAddedLayers.clear();
        savePreferences();
      }
      pulsingBubbles.clear();
      renderBubbles();
      state.selectedPinOrder = null;
      state.evidenceKey = null;
      state.evidenceAnchorDay = null;
      renderTickers();
      renderVerdict();
      renderChartData(true);
      renderTabPanel();
    }

    function renderTickers() {
      $("tickers").replaceChildren(...tickers.map(t => {
        const active = t.symbol === state.ticker.symbol;
        const btn = el("button", null, "ticker-pill");
        btn.type = "button";
        btn.dataset.symbol = t.symbol;
        btn.setAttribute("aria-pressed", String(active));
        btn.append(
          el("span", t.symbol, "ticker-sym mono"),
          el("span", fmtPrice(t.close), "mono"),
          el("span", fmtSignedPct(t.change_pct), "mono " + (t.change_pct < 0 ? "down" : "up"))
        );
        if (t.held_position) {
          btn.append(el("span", msg("持倉", "Held"), "held-tag"));
        }
        btn.addEventListener("click", () => selectTicker(t));
        return btn;
      }));
    }

    // Top Bar: Timeframes
    function renderTimeframes() {
      $("timeframes").replaceChildren(...TIMEFRAMES.map(tf => {
        const btn = el("button", localized(tf, "label"), "tf-btn mono");
        btn.type = "button";
        btn.dataset.tf = tf.id;
        btn.setAttribute("aria-pressed", String(state.timeframe === tf.id));
        btn.addEventListener("click", () => {
          if (state.timeframe === tf.id) return;
          state.timeframe = tf.id;
          clearMeasurement();
          savePreferences();
          renderTimeframes();
          renderChartData(true);
        });
        return btn;
      }));
    }

    // Top Bar: Market Breadth Pill & Popover
    function renderBreadth() {
      const { above_sma50_count: above, total_symbols: total, tier } = breadth;
      const isWeak = tier === 4 || breadth.max_exposure_pct === 0;
      const mood = isWeak ? msg("大盤偏弱", "Weak Market") : tier === 3
        ? msg("大盤震盪", "Mixed Market") : msg("大盤偏強", "Strong Market");
      const btn = $("breadth-btn");
      btn.className = "breadth-pill " + (isWeak ? "is-bad" : tier === 3 ? "" : "is-good");
      const summary = mood + " " + above + "/" + total;
      nameControl(btn, summary + msg(" · 大盤環境明細", " · Market Breadth Details"));
      btn.replaceChildren(el("span", null, "breadth-dot"), el("span", summary));

      const { spy = {}, iwm = {} } = breadth;
      const index = (name, row, label) =>
        `${name} ${fmtMoney(toNum(row.close))} (${label} ${fmtSignedPct(toNum(row.pct_from_sma))})`;
      const stocksBox = el("div", null, "breadth-stocks");
      for (const c of asList(breadth.constituents)) {
        stocksBox.append(el("span", c.symbol + (c.above_sma50 ? " ▲" : ""),
          "stock-chip mono" + (c.above_sma50 ? " on" : " dim")));
      }
      const day = cleanText(breadth.day || data.cutoff_day);
      $("breadth-popover").replaceChildren(
        el("strong", msg(`大盤溫度計（截至 ${day}）`, `Market Breadth (as of ${day})`)),
        el("p", cleanText(localized(breadth, "detail"))),
        el("p", index("SPY", spy, msg("距年線", "vs 200-day SMA")) + " · " +
          index("IWM", iwm, msg("距季線", "vs 50-day SMA")), "mono dim"),
        stocksBox
      );
    }

    function setExpanded(buttonId, panelId, open) {
      $(panelId).hidden = !open;
      $(buttonId).setAttribute("aria-expanded", String(open));
    }

    function setupBreadth() {
      const pop = $("breadth-popover");
      $("breadth-btn").addEventListener("click", () => setExpanded("breadth-btn", "breadth-popover", pop.hidden));
      document.addEventListener("click", e => {
        if (!pop.hidden && !$("breadth-wrap").contains(e.target) && !$("language-btn").contains(e.target)) {
          setExpanded("breadth-btn", "breadth-popover", false);
        }
      });
    }

    // Bubble Toolbar
    const pulsingBubbles = new Set();
    let pulseTimer;
    let toastTimer;
    let toastCopy = null;

    function renderBubbles() {
      syncAppliedRules();
      syncCustomCheckboxes();
      $("bubbles").replaceChildren(...BUBBLES.map(b => {
        const isClean = b.id === "clean";
        const pressed = isClean ? state.active.size === 0 : state.active.has(b.id);
        const btn = el("button", null, "bubble-btn");
        btn.classList.toggle("is-pulsing", pressed && pulsingBubbles.has(b.id));
        btn.type = "button";
        btn.dataset.bubble = b.id;
        btn.setAttribute("aria-pressed", String(pressed));
        btn.append(el("span", null, "bubble-dot"), el("span", localized(b, "label")));
        btn.addEventListener("click", () => {
          if (isClean) {
            state.active.clear();
          } else if (state.active.has(b.id)) {
            state.active.delete(b.id);
          } else {
            state.active.add(b.id);
          }
          savePreferences();
          renderBubbles();
          renderChartData(false);
          chart.priceScale("right").applyOptions({ autoScale: true });
        });
        return btn;
      }));
    }

    // Custom Selector Panel
    const chkRefs = [];
    function renderCustomPanel() {
      chkRefs.length = 0;
      const panel = $("custom-panel");
      const cols = el("div", null, "custom-cols");

      const ruleGrp = el("div", null, "custom-group");
      ruleGrp.append(el("strong", msg("白話實戰條件（勾選納入體檢）", "Rules to include in your checkup")));
      const ruleList = el("div", null, "custom-list");
      rules.forEach(r => {
        const lbl = el("label", null, "chk-label");
        const inp = el("input");
        inp.type = "checkbox";
        inp.checked = state.selectedRules.has(r.card_id);
        inp.addEventListener("change", () => {
          if (inp.checked) state.selectedRules.add(r.card_id);
          else state.selectedRules.delete(r.card_id);
          if (state.tab === "rules") renderTabPanel();
        });
        chkRefs.push({ type: "rule", id: r.card_id, inp });
        const humanTitle = localized(HUMAN_RULES[r.card_id], "q") || localized(r, "title");
        lbl.append(inp, el("span", humanTitle.replace(/[？?]$/, "")));
        ruleList.append(lbl);
      });
      ruleGrp.append(ruleList);

      const indGrp = el("div", null, "custom-group");
      indGrp.append(el("strong", msg("圖表技術指標", "Chart indicators")));
      const indList = el("div", null, "custom-list");
      indicators.forEach(ind => {
        const lbl = el("label", null, "chk-label");
        const inp = el("input");
        inp.type = "checkbox";
        inp.checked = state.selectedMAs.has(ind.id) || (ind.id === "rs_line" && state.active.has("vcp_rs")) || (ind.id === "avwap" && state.active.has("avwap_flow"));
        inp.addEventListener("change", () => {
          if (ind.id === "rs_line") {
            if (inp.checked) state.active.add("vcp_rs"); else state.active.delete("vcp_rs");
          } else if (ind.id === "avwap") {
            if (inp.checked) state.active.add("avwap_flow"); else state.active.delete("avwap_flow");
          } else {
            if (inp.checked) { state.selectedMAs.add(ind.id); state.active.add("ma"); }
            else state.selectedMAs.delete(ind.id);
          }
          savePreferences();
          renderBubbles();
          renderChartData(false);
        });
        chkRefs.push({ type: "ind", id: ind.id, inp });
        lbl.append(inp, el("span", localized(ind, "label")));
        indList.append(lbl);
      });
      indGrp.append(indList);

      cols.append(ruleGrp, indGrp);
      const reset = el("button", msg("還原預設", "Reset Defaults"), "tool-btn");
      reset.id = "reset-defaults-btn";
      reset.type = "button";
      reset.addEventListener("click", resetDefaults);
      panel.replaceChildren(cols, reset);
    }

    function setupCustomPanel() {
      const panel = $("custom-panel");
      $("custom-toggle-btn").addEventListener("click", () => {
        setExpanded("custom-toggle-btn", "custom-panel", panel.hidden);
      });
    }

    function resetDefaults() {
      finishDrag();
      clearMeasurement();
      clearNews();
      clearChartToast();
      restoreSymbols(null);
      language = "zh";
      state.timeframe = "D";
      state.session = "23h";
      state.active = new Set(DEFAULT_BUBBLES);
      state.selectedMAs = new Set(DEFAULT_AVERAGES);
      state.selectedRules = new Set(rules.filter(r => r.default_selected).map(r => r.card_id));
      state.appliedRuleCards.clear();
      state.ruleAddedLayers.clear();
      clearTimeout(pulseTimer);
      pulsingBubbles.clear();
      state.selectedPinOrder = null;
      state.evidenceKey = null;
      state.evidenceAnchorDay = null;
      parseMessage = null;
      $("parse-note").hidden = true;
      $("sentence-input").value = "";
      try { window.localStorage.removeItem(STORAGE_KEY); }
      catch (_) { /* Defaults still apply to the current session. */ }
      applyTheme(defaultTheme());
      chart.applyOptions({ localization: { locale: "zh-TW" } });
      renderLanguage();
      renderChartData(true);
    }

    function syncCustomCheckboxes() {
      chkRefs.forEach(ref => {
        if (ref.type === "rule") {
          ref.inp.checked = state.selectedRules.has(ref.id);
        } else if (ref.id === "rs_line") {
          ref.inp.checked = state.active.has("vcp_rs");
        } else if (ref.id === "avwap") {
          ref.inp.checked = state.active.has("avwap_flow");
        } else {
          ref.inp.checked = state.selectedMAs.has(ref.id);
        }
      });
    }

    // Deterministic Local One-Sentence Parser (Traditional Chinese + English)
    let parseMessage = null;

    function setParseNote(copy) {
      parseMessage = copy;
      $("parse-note").textContent = copy();
      $("parse-note").hidden = false;
    }

    function applySentence(raw) {
      const txt = String(raw || "").normalize("NFKC").toLowerCase().trim();
      if (!txt) return;

      if (/純淨|清空|全關|clean/.test(txt)) {
        state.active.clear();
        savePreferences();
        setParseNote(() => msg("已切換為純淨看圖模式", "Clean chart enabled"));
        renderBubbles();
        renderChartData(false);
        return;
      }

      const nextBubbles = new Set();
      const nextMAs = new Set();
      const nextRules = new Set();

      if (/均線|月線|季線|年線|多頭|趨勢|moving average|bullish|trend|\d+[- ]day|ema|sma|布林|bollinger/.test(txt)) {
        nextBubbles.add("ma");
      }
      if (/20\s*(日|ma|[- ]day)|月線|回測|旗形/.test(txt)) nextMAs.add("sma20");
      if (/10\s*(日|ema)|ema\s*10/.test(txt)) nextMAs.add("ema10");
      if (/21\s*(日|ema)|ema\s*21/.test(txt)) nextMAs.add("ema21");
      if (/50\s*(日|ma|[- ]day)|季線|多頭|趨勢/.test(txt)) nextMAs.add("sma50");
      if (/150\s*(日|ma|[- ]day)/.test(txt)) nextMAs.add("sma150");
      if (/200\s*(日|ma|[- ]day)|年線|長線|多頭|趨勢/.test(txt)) nextMAs.add("sma200");
      if (/布林|通道|bollinger/.test(txt)) nextMAs.add("bollinger");
      if (nextBubbles.has("ma") && nextMAs.size === 0) {
        nextMAs.add("sma20"); nextMAs.add("sma50"); nextMAs.add("sma200");
      }

      if (/vcp|收斂|收縮|縮量|波形|\brs\b|藍點|強勢|跑贏大盤|多頭|bullish|outperform/.test(txt)) nextBubbles.add("vcp_rs");
      if (/突破|支撐|阻力|壓力|回測|pivot|買點|breakout|support|resistance|retest/.test(txt)) nextBubbles.add("sr");
      if (/買點|停損|止盈|風險|盈虧比|[23]r|突破|多頭|回測|entry|stop|target|breakout|bullish|retest/.test(txt)) nextBubbles.add("trade_plan");
      if (/機構|成本|低吸|avwap|資金|主力|洗盤/.test(txt)) nextBubbles.add("avwap_flow");
      if (/籌碼|集中|大量|套牢|hvn|poc|volume/.test(txt)) nextBubbles.add("vpfr");
      if (/\bai\b|圖釘|重點|標註/.test(txt)) nextBubbles.add("ai");

      rules.forEach(r => {
        const hay = [r.card_id, r.title, HUMAN_RULES[r.card_id]?.q, ...asList(r.trigger_tags)].join(" ").toLowerCase();
        if (
          (/vcp|收斂|縮量/.test(txt) && /vcp|dryup/.test(hay)) ||
          (/20\s*(日|ma|[- ]day)|月線|回測|均線/.test(txt) && /20ma|ma-zone|trend/.test(hay)) ||
          (/多頭|趨勢|跑贏|大盤|\brs\b|bullish|outperform/.test(txt) && /stage2|leadership|progressive|regime/.test(hay)) ||
          (/機構|成本|低吸|avwap|資金/.test(txt) && /avwap|orderflow|trap/.test(hay)) ||
          (/突破|買點|停損|止盈|breakout|entry|stop|target/.test(txt) && /anti-chase|hard-stop|expectancy|pivot/.test(hay))
        ) {
          nextRules.add(r.card_id);
        }
      });

      if (!nextBubbles.size && !nextRules.size) {
        setParseNote(() => msg("未辨識出關鍵字，已保留目前圖層", "No matching keywords. Current overlays retained."));
        return;
      }
      if (!nextRules.size) rules.filter(r => r.default_selected).forEach(r => nextRules.add(r.card_id));

      state.active = nextBubbles;
      if (nextMAs.size) state.selectedMAs = nextMAs;
      state.selectedRules = nextRules;
      savePreferences();
      const layerCount = state.active.size;
      const ruleCount = state.selectedRules.size;
      setParseNote(() => msg(`已套用 ${layerCount} 個圖層與 ${ruleCount} 項體檢條件`,
                            `Applied ${layerCount} overlays and ${ruleCount} rules`));

      renderBubbles();
      renderChartData(false);
      if (state.tab === "rules") renderTabPanel();
    }

    function renderStrategyChips() {
      $("quick-chips").replaceChildren(...VIEW_PRESETS.map(preset => {
        const chip = el("span", null, "preset-chip");
        const btn = el("button", localized(preset, "label"), "chip-btn");
        btn.type = "button";
        btn.dataset.preset = preset.id;
        btn.addEventListener("click", () => {
          state.active = new Set(preset.layers);
          if (preset.averages) state.selectedMAs = new Set(preset.averages);
          state.appliedRuleCards.clear();
          state.ruleAddedLayers.clear();
          pulsingBubbles.clear();
          parseMessage = null;
          $("parse-note").hidden = true;
          savePreferences();
          renderBubbles();
          renderChartData(false);
          chart.priceScale("right").applyOptions({ autoScale: true });
        });
        const edit = el("button", "✎", "chip-btn");
        edit.type = "button";
        edit.dataset.editPreset = preset.id;
        nameControl(edit, msg("填入輸入框微調", "Fill input to edit"));
        edit.addEventListener("click", () => {
          const input = $("sentence-input");
          input.value = localized(preset, "text");
          input.focus();
        });
        chip.append(btn, edit);
        return chip;
      }));
    }

    function setupStrategyBar() {
      $("strategy-form").addEventListener("submit", e => {
        e.preventDefault();
        applySentence($("sentence-input").value);
      });
    }

    // Plain-Language Verdict Strip
    function renderVerdict() {
      const { ticker } = state;
      const st = ticker.structure || {};
      const pts = st.stage2?.points ?? 0;
      const pivot = toNum(st.pivot);
      const gap = pivot > 0 ? (ticker.close - pivot) / pivot * 100 : null;
      const tone = pts >= 7 && gap !== null && gap >= -1.5 && gap <= 3.5 ? "good"
        : pts <= 2 || (gap !== null && gap < -12) ? "bad" : "warn";
      const label = tone === "good" ? msg("接近波段買點", "Near Swing Entry")
        : tone === "bad" ? msg("趨勢偏弱", "Weak Trend") : msg("先觀察等待", "Watch");
      $("verdict-strip").replaceChildren(
        el("span", label, "verdict-badge " + tone),
        el("div", cleanText(localized(ticker, "verdict")), "verdict-copy")
      );
    }

    // Research Tabs
    function setTab(tabId) {
      state.tab = tabId;
      [...$("tab-bar").children].forEach(btn => {
        const active = btn.dataset.tab === tabId;
        btn.setAttribute("aria-selected", String(active));
        btn.tabIndex = active ? 0 : -1;
      });
      renderTabPanel();
    }

    function openEvidence(evKey, anchorDay = null) {
      state.evidenceKey = evKey;
      state.evidenceAnchorDay = anchorDay;
      setTab("ai");
      const drawer = $("evidence-drawer");
      if (drawer) drawer.scrollIntoView({ block: "nearest" });
    }

    function updateRuleButton(button) {
      const applied = state.appliedRuleCards.has(button.dataset.ruleCard);
      button.textContent = applied ? msg("✓ 已套用至圖表", "✓ Applied to Chart") : msg("圖上對照", "Show on Chart");
      button.classList.toggle("is-applied", applied);
      button.setAttribute("aria-pressed", String(applied));
    }

    function layerRequired(id) {
      return [...state.appliedRuleCards.values()].some(layers => layers.includes(id));
    }

    function syncAppliedRules() {
      for (const [cardId, layers] of state.appliedRuleCards) {
        if (layers.some(id => !state.active.has(id))) state.appliedRuleCards.delete(cardId);
      }
      for (const id of state.ruleAddedLayers) {
        if (!layerRequired(id)) state.ruleAddedLayers.delete(id);
      }
      $("tab-panel").querySelectorAll("[data-rule-card]").forEach(updateRuleButton);
    }

    function clearChartToast() {
      clearTimeout(toastTimer);
      toastCopy = null;
      const toast = $("chart-toast");
      toast.classList.remove("is-visible");
      toast.textContent = "";
    }

    function showRuleToast(copy) {
      const toast = $("chart-toast");
      clearTimeout(toastTimer);
      toastCopy = copy;
      toast.textContent = copy();
      toast.classList.add("is-visible");
      toastTimer = setTimeout(() => {
        toast.classList.remove("is-visible");
        toastTimer = setTimeout(() => { toast.textContent = ""; toastCopy = null; }, 180);
      }, 3000);
    }

    function toggleRuleOnChart(cardId, ids) {
      const layers = BUBBLES.filter(b => b.id !== "clean" && ids.includes(b.id));
      if (!layers.length) return;
      const label = () => layers.map(b => localized(b, "label")).join(msg("、", ", "));
      const applied = state.appliedRuleCards.get(cardId);
      if (applied) {
        state.appliedRuleCards.delete(cardId);
        for (const id of applied) {
          if (!layerRequired(id) && state.ruleAddedLayers.delete(id)) state.active.delete(id);
        }
        showRuleToast(() => msg(`已取消圖上對照：${label()}`, `Removed from chart: ${label()}`));
      } else {
        state.appliedRuleCards.set(cardId, layers.map(b => b.id));
        for (const { id } of layers) {
          if (state.active.has(id)) continue;
          state.active.add(id);
          state.ruleAddedLayers.add(id);
          pulsingBubbles.add(id);
        }
        clearTimeout(pulseTimer);
        pulseTimer = setTimeout(() => {
          pulsingBubbles.clear();
          $("bubbles").querySelectorAll(".is-pulsing").forEach(pill => pill.classList.remove("is-pulsing"));
        }, 1800);
        showRuleToast(() => msg(`已套用至圖表：${label()}`, `Applied to chart: ${label()}`));
        $("chart-shell").scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      savePreferences();
      renderBubbles();
      renderChartData(false);
    }

    function buildCoreStage2Checks(t) {
      const st = t.structure || {};
      const chk = st.stage2?.checks || {};
      const ind = t.indicators_latest || t.bars[t.bars.length - 1] || {};
      const rsPct = isNum(ind.rs_vs_spy) ? ind.rs_vs_spy * 100 : null;
      return [
        {
          q: msg("股價有沒有站穩中期趨勢線（50日季線）？", "Is price holding above its 50-day average?"),
          pass: Boolean(chk.close_above_sma50),
          num: msg("收盤 $", "Close $") + fmtPrice(t.close) + msg(" 對比 50日線 $", " vs 50-day $") + fmtPrice(ind.sma50),
          sub: msg("收盤價 > 50日線", "Close > SMA50"),
          bubbles: ["ma"]
        },
        {
          q: msg("中期均線有沒有領先半年均線？", "Is the 50-day average above the 150-day average?"),
          pass: Boolean(chk.sma50_above_sma150),
          num: msg("50日線 $", "50-day $") + fmtPrice(ind.sma50) + msg(" 對比 150日線 $", " vs 150-day $") + fmtPrice(ind.sma150),
          sub: msg("50日線 > 150日線", "SMA50 > SMA150"),
          bubbles: ["ma"]
        },
        {
          q: msg("中長線均線有沒有走成多頭排列？", "Is the 150-day average above the 200-day average?"),
          pass: Boolean(chk.sma150_above_sma200),
          num: msg("150日線 $", "150-day $") + fmtPrice(ind.sma150) + msg(" 對比 200日線 $", " vs 200-day $") + fmtPrice(ind.sma200),
          sub: msg("150日線 > 200日線", "SMA150 > SMA200"),
          bubbles: ["ma"]
        },
        {
          q: msg("長期大趨勢有沒有維持往上結構？", "Is the 50-day average above the 200-day average?"),
          pass: Boolean(chk.sma50_above_sma200),
          num: msg("50日線 $", "50-day $") + fmtPrice(ind.sma50) + msg(" 對比 200日線 $", " vs 200-day $") + fmtPrice(ind.sma200),
          sub: msg("50日線 > 200日線", "SMA50 > SMA200"),
          bubbles: ["ma"]
        },
        {
          q: msg("年線是不是還在向上爬坡？", "Is the 200-day average still rising?"),
          pass: Boolean(chk.sma200_slope_positive),
          num: msg("200日線 $", "200-day $") + fmtPrice(ind.sma200) + (chk.sma200_slope_positive ? msg("（斜率向上）", " (rising)") : msg("（斜率走平／下彎）", " (flat or falling)")),
          sub: msg("200日線近月斜率 > 0", "SMA200 monthly slope > 0"),
          bubbles: ["ma"]
        },
        {
          q: msg("股價離近一年低點是不是已拉開安全距離？", "How far is price above its 52-week low?"),
          pass: Boolean(chk.at_least_30pct_above_52w_low),
          num: msg("高於一年低點 $", "Above 52-week low $") + fmtPrice(t.low_52w) + msg(" 達 +", " by +") + fmtPct(t.pct_above_52w_low, 1),
          sub: msg("需高於 52 週低點 ≥ 30%", "At least 30% above the 52-week low"),
          bubbles: ["sr"]
        },
        {
          q: msg("距離近一年高點會不會太遠（套牢賣壓小）？", "Is price still close to its 52-week high?"),
          pass: Boolean(chk.at_most_25pct_below_52w_high),
          num: msg("距一年高點 $", "Distance from 52-week high $") + fmtPrice(t.high_52w) + msg(" 為 ", " is ") + fmtPct(t.pct_from_52w_high, 1),
          sub: msg("需距 52 週高點 25% 以內", "Within 25% of the 52-week high"),
          bubbles: ["sr"]
        },
        {
          q: msg("走勢有沒有跑贏大盤（SPY）？", "Is price outperforming SPY?"),
          pass: Boolean(chk.relative_strength_positive),
          num: msg("對 SPY 相對表現 ", "Relative performance vs SPY ") + (isNum(rsPct) ? fmtSignedPct(rsPct, 1) : "—"),
          sub: msg("加權相對強度 > 0%", "Weighted relative strength > 0%"),
          bubbles: ["vcp_rs"]
        }
      ];
    }

    function renderRulesTab(host) {
      const t = state.ticker;
      const core = buildCoreStage2Checks(t);
      const passedCount = core.filter(c => c.pass).length;

      const sumStrip = el("div", null, "summary-strip");
      sumStrip.append(
        el("strong", msg(`${t.symbol} 核心趨勢體檢：通過 ${passedCount} / ${core.length} 項`,
            `${t.symbol} Trend Checkup: ${passedCount} / ${core.length} Passed`)),
        el("span", passedCount >= 7 ? msg("個股多頭結構完整", "Bullish Structure") : passedCount >= 4 ? msg("長線有底但中線整理中", "Long-Term Support, Mid-Term Base") : msg("均線空頭排列・宜保守", "Weak Moving Average Alignment"), passedCount >= 7 ? "up" : passedCount >= 4 ? "warn" : "down")
      );
      host.append(sumStrip);

      const coreGrid = el("div", null, "checks-grid");
      core.forEach(item => {
        const card = el("article", null, "check-card");
        const head = el("div", null, "check-head");
        head.append(
          el("span", item.q, "check-q"),
          el("span", item.pass ? msg("通過", "Pass") : msg("未通過", "Fail"), "status-tag " + (item.pass ? "pass" : "fail"))
        );
        const meta = el("div", null, "check-meta check-core-meta");
        meta.append(el("span", item.num, "mono"), el("span", item.sub, "dim"));
        card.append(head, meta);
        coreGrid.append(card);
      });
      host.append(coreGrid);

      // Selected Practical Strategy & Market Checks
      const evalMap = new Map(asList(t.rule_evaluations).map(e => [e.card_id, e]));
      const activePlaybook = rules.filter(r => r.card_id !== "jlaw.stage2.trend-template" && state.selectedRules.has(r.card_id));
      if (activePlaybook.length) {
        const sec = el("div", null, "section-block");
        const titleRow = el("div", null, "section-title");
        titleRow.append(el("span", msg(`進出場與大盤風控（${activePlaybook.length} 項）`, `Entry, Exit & Market Risk (${activePlaybook.length})`)));
        sec.append(titleRow);

        const pbGrid = el("div", null, "checks-grid");
        activePlaybook.forEach(r => {
          const ev = evalMap.get(r.card_id) || {};
          const human = HUMAN_RULES[r.card_id];
          const stKey = ev.status === "pass" ? "pass" : ev.status === "warn" ? "warn" : "fail";
          const stTxt = ev.status === "pass" ? msg("通過", "Pass") : ev.status === "warn" ? msg("留意", "Watch") : msg("未通過", "Fail");

          const card = el("article", null, "check-card");
          const head = el("div", null, "check-head");
          head.append(el("span", localized(human, "q") || localized(r, "title"), "check-q"), el("span", stTxt, "status-tag " + stKey));
          const detailTxt = cleanText(localized(ev, "detail") || localized(human, "why") || localized(r, "summary"));
          const meta = el("div", null, "check-meta");
          meta.append(el("span", cleanText(localized(ev, "metric")), "mono dim"));
          const layers = asList(ev.highlight_bubbles || r.recommended_bubbles);
          if (layers.length) {
            const btn = el("button", null, "link-btn");
            btn.type = "button";
            btn.dataset.ruleCard = r.card_id;
            updateRuleButton(btn);
            btn.addEventListener("click", () => toggleRuleOnChart(r.card_id, layers));
            meta.append(btn);
          }
          card.append(head, el("p", detailTxt, "dim"), meta);
          pbGrid.append(card);
        });
        sec.append(pbGrid);
        host.append(sec);
      }
    }

    function humanEvidenceTitle(key, item) {
      if (!item) return msg("本機研究證據", "Local Research Evidence");
      const ex = asList(item.excerpts)[0] || "";
      if (/RSI/i.test(ex)) return msg("RSI 動能實測讀數", "RSI Momentum");
      if (/MACD (histogram|柱狀圖)/i.test(ex)) return msg("MACD 柱狀體動能判讀", "MACD Histogram");
      if (/MACD/i.test(ex)) return msg("MACD 趨勢位置判讀", "MACD Trend");
      if (/布林|%B/i.test(ex)) return msg("布林通道位置判讀", "Bollinger Band Position");
      if (/ATR/i.test(ex)) return msg("ATR 真實波動幅度判讀", "Average True Range");
      if (/隨機指標|Stochastic/i.test(ex)) return msg("KD 隨機指標判讀", "Stochastic Oscillator");
      if (/單筆風險上限/.test(ex)) return msg("紙上風控政策上限核對", "Paper Risk Limits");
      if (/總曝險/.test(ex)) return msg("帳戶持倉與總曝險核對", "Holdings & Gross Exposure");
      return cleanText(localized(item, "title") || msg("研究數據證據", "Research Evidence"));
    }

    function closeEvidence() {
      state.evidenceKey = null;
      state.evidenceAnchorDay = null;
      state.selectedPinOrder = null;
      overlayPrimitive.requestRedraw();
      if (state.tab === "ai") renderTabPanel();
    }

    function buildEvidenceDrawer(t) {
      const evIndex = t.evidence_index || {};
      const item = evIndex[state.evidenceKey];
      const drawer = el("section", null, "evidence-drawer");
      drawer.id = "evidence-drawer";

      const head = el("div", null, "section-title");
      head.append(el("strong", msg("證據明細：", "Evidence: ") + humanEvidenceTitle(state.evidenceKey, item)));
      const closeBtn = el("button", msg("收起證據", "Close Evidence"), "link-btn");
      closeBtn.type = "button";
      closeBtn.addEventListener("click", closeEvidence);
      head.append(closeBtn);
      drawer.append(head);

      const targetBar = (state.evidenceAnchorDay && t.bars.find(b => b.day === state.evidenceAnchorDay)) || t.bars[t.bars.length - 1] || {};
      const st = t.structure || {};
      const vp = t.rolling_hvn || {};
      const ind = t.indicators_latest || targetBar;

      const grid = el("div", null, "ev-grid");
      const cells = [
        [msg("基準交易日", "Trading Date"), cleanText(targetBar.day || t.cutoff_day)],
        [msg("當日開 / 高 / 低 / 收", "Open / High / Low / Close"), [targetBar.open, targetBar.high, targetBar.low, targetBar.close].map(fmtMoney).join(" / ")],
        [msg("成交量與均量比", "Volume & Volume Ratio"), fmtVol(targetBar.volume) + (isNum(targetBar.vol_ratio_50) ? msg("（相對 50 日均量 ", " (50-day avg. × ") + targetBar.vol_ratio_50.toFixed(2) + msg("×）", ")") : "")],
        [msg("均線與動能讀數", "Moving Averages & Momentum"), msg("20日線 ", "20-day SMA ") + fmtMoney(targetBar.bb_middle ?? targetBar.sma20) + msg(" · 50日線 ", " · 50-day SMA ") + fmtMoney(targetBar.sma50) + msg(" · 相對強弱指標 (RSI) ", " · RSI ") + fmtPrice(ind.rsi14)],
        [msg("機構平均成本 (AVWAP)", "Institutional Cost (AVWAP)"), fmtMoney(st.avwap) + (st.avwap_anchor_day ? msg(`（錨點 ${st.avwap_anchor_day}）`, ` (anchor ${st.avwap_anchor_day})`) : "")],
        [msg("籌碼集中區 (POC / HVN)", "Volume Concentration (POC / HVN)"), "POC " + fmtMoney(vp.poc_price) + (isNum(vp.nearest_hvn_above) ? msg(" · 大量區 ", " · HVN ") + fmtMoney(vp.nearest_hvn_above) : "")]
      ];
      cells.forEach(([k, v]) => {
        const c = el("div", null, "ev-cell");
        c.append(el("span", k, "dim"), el("span", v, "mono"));
        grid.append(c);
      });
      drawer.append(grid);

      if (item) {
        if (item.detail) drawer.append(el("p", cleanText(localized(item, "detail"))));
        asList(localized(item, "excerpts")).forEach(ex => drawer.append(el("p", cleanText(ex), "dim")));
      }
      return drawer;
    }

    function renderAiTab(host) {
      const t = state.ticker;
      const evIndex = t.evidence_index || {};

      if (state.evidenceKey) {
        host.append(buildEvidenceDrawer(t));
      }

      // Quick Chart AI Pin strip
      const pins = asList(t.ai_callouts);
      if (pins.length) {
        const pinRow = el("div", null, "quick-chips");
        pins.forEach((p, idx) => {
          const order = idx + 1;
          const btn = el("button", "#" + order + " " + cleanText(localized(p, "title")) + " (" + p.day.slice(5) + ")", "chip-btn");
          btn.type = "button";
          btn.addEventListener("click", () => {
            state.selectedPinOrder = order;
            state.active.add("ai");
            state.ruleAddedLayers.delete("ai");
            savePreferences();
            renderBubbles();
            renderChartData(false);
            openEvidence(p.evidence_key || "swing_summary", p.day);
          });
          pinRow.append(btn);
        });
        host.append(pinRow);
      }

      // 1. Findings (Support / Entry Reasons)
      const supSec = el("div", null, "section-block");
      supSec.append(el("h3", msg("支持觀察／進場理由", "Reasons to Watch / Enter"), "section-title up"));
      asList(t.findings).forEach(f => {
        const card = el("article", null, "ai-card support");
        const top = el("div", null, "check-meta");
        top.append(el("strong", cleanText(localized(f, "title"))));
        if (f.evidence_key) {
          const btn = el("button", msg("查看證據", "View Evidence"), "link-btn");
          btn.type = "button";
          btn.addEventListener("click", () => openEvidence(f.evidence_key));
          top.append(btn);
        }
        card.append(top, el("p", cleanText(localized(f, "detail") || localized(f, "text"))));
        const rel = asList(f.related_evidence_keys).filter(k => evIndex[k]).slice(0, 3);
        if (rel.length) {
          const relRow = el("div", null, "quick-chips");
          rel.forEach(rk => {
            const rb = el("button", msg("佐證：", "Evidence: ") + humanEvidenceTitle(rk, evIndex[rk]), "link-btn");
            rb.type = "button";
            rb.addEventListener("click", () => openEvidence(rk));
            relRow.append(rb);
          });
          card.append(relRow);
        }
        supSec.append(card);
      });
      host.append(supSec);

      // 2. Counter Evidence & Warnings
      const riskSec = el("div", null, "section-block");
      riskSec.append(el("h3", msg("必須留意的風險／反面證據", "Risks & Counter-Evidence"), "section-title down"));
      asList(t.counter_evidence).forEach(ce => {
        const card = el("article", null, "ai-card risk");
        const top = el("div", null, "check-meta");
        top.append(el("strong", cleanText(localized(ce, "title"))));
        if (ce.evidence_key) {
          const btn = el("button", msg("查看證據", "View Evidence"), "link-btn");
          btn.type = "button";
          btn.addEventListener("click", () => openEvidence(ce.evidence_key));
          top.append(btn);
        }
        card.append(top, el("p", cleanText(localized(ce, "detail") || localized(ce, "text"))));
        riskSec.append(card);
      });
      host.append(riskSec);

    }

    function mapNews(id, day) {
      if (!currentBars.length) return null;
      const rawCutoff = state.ticker.cutoff_day || data.cutoff_day;
      const cutoff = String(rawCutoff || state.ticker.bars.at(-1)?.day).slice(0, 10);
      const afterCutoff = day > cutoff;
      let index = afterCutoff ? currentBars.length - 1 : findBarIdx(currentBars, day, true);
      if (currentTfSpec().intraday) {
        const regularClose = currentBars.findLastIndex(bar => bar.session === "regular" && bar.day <= day);
        if (regularClose >= 0) index = regularClose;
      }
      const bar = currentBars[index];
      return { id, day, cutoff, afterCutoff, index, barDay: bar.day, startDay: bar.start_day };
    }

    function revealNewsBar() {
      if (!state.news) return;
      const range = timeScale.getVisibleLogicalRange();
      const index = state.news.index;
      if (range && (index < range.from + 2 || index > range.to - 2)) {
        const span = range.to - range.from;
        cancelWheelMotion();
        defaultViewport = false;
        timeScale.setVisibleLogicalRange(wheelRange(index - span / 2, span));
      }
    }

    function syncNewsControls() {
      $("tab-panel").querySelectorAll(".news-locate").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.dataset.newsId === state.news?.id));
      });
    }

    function clearNews() {
      if (!state.news) return;
      state.news = null;
      syncNewsControls();
      clearChartToast();
      overlayPrimitive.requestRedraw();
    }

    function locateNews(id, day) {
      if (state.news?.id === id) {
        clearNews();
        return;
      }
      const news = mapNews(id, day);
      if (!news) return;
      state.news = news;
      syncNewsControls();
      revealNewsBar();
      overlayPrimitive.requestRedraw();
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      $("chart-shell").scrollIntoView({ behavior: reduceMotion ? "instant" : "smooth", block: "start" });
      showRuleToast(() => {
        if (news.afterCutoff) {
          const shortDate = value => value.slice(5).replace("-", "/");
          return msg(
            "新聞發布於 " + shortDate(day) + "（快照截止 " + shortDate(news.cutoff) + " 後），已定位至最近收盤 K 線",
            "Published " + shortDate(day) + " (after the " + shortDate(news.cutoff) + " snapshot). Marked the latest closing bar."
          );
        }
        if (news.barDay === day) {
          return msg("已標記 " + day + " 新聞交易日", "Marked the " + day + " news session");
        }
        if (news.startDay && news.startDay <= day && day < news.barDay) {
          return msg("已標記新聞發布週（週線收於 " + news.barDay + "）",
                     "Marked the publication week ending " + news.barDay);
        }
        return news.barDay < day
          ? msg("新聞發布於 " + day + "，已標記前一交易日 " + news.barDay,
                "Published " + day + "; marked the previous trading bar on " + news.barDay)
          : msg("已標記可用 K 線日期 " + news.barDay + "（新聞發布於 " + day + "）",
                "Marked the available bar on " + news.barDay + " (published " + day + ")");
      });
    }

    function renderNewsTab(host) {
      const t = state.ticker;
      const news = t.news_status || {};
      const headlines = asList(news.headlines);
      const header = el("div", null, "summary-strip");
      header.append(
        el("strong", `${t.symbol} · ${msg(`個股新聞 ${headlines.length} 則`, `${headlines.length} Stock News Articles`)}`),
        el("span", "Finnhub · " + cleanText(news.window_from) + msg(" ～ ", " – ") + cleanText(news.window_to), "dim")
      );
      host.append(header);
      if (headlines.length === 0) {
        host.append(el("p", msg("此快照沒有收錄個股新聞。", "This snapshot contains no stock news."), "dim"));
        return;
      }

      const grid = el("div", null, "news-grid");
      for (const [index, article] of headlines.entries()) {
        const card = el("article", null, "news-card");
        const body = el("div", null, "news-card-body");
        body.append(el("h3", cleanText(msg(article.headline_zh, article.headline)), "news-title"));
        const summary = msg(article.summary_zh, article.summary) || msg("來源未提供摘要。", "Source did not provide a summary.");
        body.append(el("p", cleanText(summary), "news-summary"));

        const foot = el("div", null, "news-foot");
        const meta = el("div", null, "news-foot-meta");
        meta.append(el("span", cleanText(article.publisher || article.source || "Finnhub"), "news-src-pill"));
        const date = new Date(article.published_at || Number(article.datetime) * 1000);
        if (Number.isFinite(date.getTime())) {
          const time = el("time", ET_STAMP.format(date) + msg(" 美東", " ET"), "dim mono");
          time.dateTime = date.toISOString();
          const day = String(article.published_at || time.dateTime).slice(0, 10);
          const id = String(index);
          const locate = el("button", msg("圖上標記", "Locate on Chart"), "tool-btn news-locate");
          locate.type = "button";
          locate.dataset.newsId = id;
          locate.dataset.newsDay = day;
          locate.setAttribute("aria-pressed", String(state.news?.id === id));
          locate.addEventListener("click", () => locateNews(id, day));
          meta.append(time, locate);
        }
        foot.append(meta);
        try {
          const url = new URL(article.url);
          if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password) {
            const link = el("a", msg("閱讀原文 ↗", "Read Original ↗"), "news-link");
            link.href = url.href;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            foot.append(link);
          }
        } catch (_) {
          // Invalid or missing URLs leave the snapshot article readable.
        }
        card.append(body, foot);
        grid.append(card);
      }
      host.append(grid);
    }

    function renderSizingTab(host) {
      const t = state.ticker;
      const cash = toNum(account.cash) ?? 78108.29;
      const bp = toNum(account.buying_power) ?? 374615.11;
      const positions = asList(account.positions);

      // Account header
      const acctStrip = el("div", null, "summary-strip");
      const posSummary = positions.length ? positions.map(p =>
        `${p.symbol} ${fmt0.format(p.quantity)}${msg(" 股", " shares")} (${fmtMoney(p.market_value)})`).join(" · ")
        : msg("無持倉", "No positions");
      acctStrip.append(
        el("span", msg(`總資產 ${fmtMoney(equity)} · 現金 ${fmtMoney(cash)} · 購買力 ${fmtMoney(bp)}`,
                       `Equity ${fmtMoney(equity)} · Cash ${fmtMoney(cash)} · Buying Power ${fmtMoney(bp)}`), "mono"),
        el("span", msg("現有持倉：", "Positions: ") + posSummary, "dim")
      );
      host.append(acctStrip);

      if (breadth.tier === 4) {
        const warn = el("div", null, "warn-banner");
        warn.append(
          el("strong", msg("第 4 級防禦", "Tier 4 Defense")),
          el("span", cleanText(localized(breadth, "detail"))),
          el("span", msg("示範新倉上限為 0%。下方可照常試算。",
                         "The demo exposure cap for new positions is 0%. What-if sizing remains available."))
        );
        host.append(warn);
      }

      const plan = currentPlan();
      const presetRow = el("div", null, "chips-row");
      const presetBtns = el("div", null, "quick-chips");
      presetBtns.append(el("span", msg("快速風險：", "Risk presets: "), "dim"));
      [0.25, 0.5, 1.0, 1.5].forEach(rp => {
        const b = el("button", rp.toFixed(2).replace(/0$/, "") + "%", "chip-btn mono");
        b.type = "button";
        b.addEventListener("click", () => {
          riskInp.value = String(rp);
          applySizingInputs();
        });
        presetBtns.append(b);
      });
      const resetPlanBtn = el("button", msg("重設建議價", "Reset Plan"), "tool-btn");
      resetPlanBtn.type = "button";
      resetPlanBtn.id = "reset-plan-btn";
      presetRow.append(presetBtns, resetPlanBtn);
      host.append(presetRow);

      const formGrid = el("div", null, "sim-grid");
      function makeInput(label, id, val, step) {
        const wrap = el("label", null, "sim-field");
        wrap.append(el("span", label, "dim"));
        const inp = el("input");
        inp.type = "number";
        inp.id = id;
        inp.step = step;
        inp.value = String(val);
        wrap.append(inp);
        formGrid.append(wrap);
        return inp;
      }
      const riskInp = makeInput(msg("單筆最大虧損 %", "Risk per Trade %"), "sim-risk-pct", plan.riskPct, "0.01");
      const entryInp = makeInput(msg("買入價 ($)", "Entry Price ($)"), "sim-entry", plan.entry, "0.01");
      const stopInp = makeInput(msg("停損價 ($)", "Stop Price ($)"), "sim-stop", plan.stop, "0.01");
      const rInp = makeInput(msg("止盈倍數 (R)", "Target Multiple (R)"), "sim-target-r", inputRatio(plan.targetR), "any");
      host.append(formGrid);

      const outGrid = el("div", null, "kpi-grid");
      const noteLine = el("p", "", "dim");
      host.append(outGrid, noteLine);

      function kpi(label, val, cls = "") {
        const box = el("div", null, "kpi-box");
        box.append(el("span", label, "dim"), el("b", val, "mono " + cls));
        return box;
      }

      function renderSizing(plan) {
        resetPlanBtn.hidden = !symbolState().plan;
        if (!plan) {
          outGrid.replaceChildren(
            kpi(msg("建議買入股數", "Share Count"), "—"),
            kpi(msg("總投入金額", "Position Cost"), "—"),
            kpi(msg("佔總資產 %", "% of Equity"), "—"),
            kpi(msg("最大可能虧損 ($)", "Loss at Stop ($)"), "—"),
            kpi(msg("目標獲利 ($)", "Profit at Target ($)"), "—"),
            kpi(msg("目標止盈價", "Target Price"), "—")
          );
          noteLine.textContent = msg("請輸入正數，買入價須高於停損價，且止盈須高於買入價。",
                                     "Enter positive values with the stop below entry and the target above entry.");
          return;
        }
        const { entry, stop, target, targetR } = plan;
        const perShareRisk = entry - stop;
        const shares = accountShares(plan);
        const totalCost = shares * entry;
        const weightPct = (totalCost / equity) * 100;

        outGrid.replaceChildren(
          kpi(msg("建議買入股數", "Share Count"), fmt0.format(shares) + msg(" 股", " shares"), "info"),
          kpi(msg("總投入金額", "Position Cost"), fmtMoney(totalCost)),
          kpi(msg("佔總資產 %", "% of Equity"), fmtPct(weightPct, 1), weightPct > 25 ? "warn" : ""),
          kpi(msg("最大可能虧損 ($)", "Loss at Stop ($)"), "-" + fmtMoney(shares * perShareRisk), "down"),
          kpi(msg("目標獲利 ($)", "Profit at Target ($)"), "+" + fmtMoney(shares * (target - entry)), "up"),
          kpi(msg("目標止盈價 (", "Target Price (") + shortRatio(targetR) + "R)", fmtMoney(target), "up")
        );
        const distance = fmtMoney(perShareRisk) + " (−" + (perShareRisk / entry * 100).toFixed(1) + "%)";
        noteLine.textContent = msg("每股停損距離 " + distance + "。修改價位或倍數會同步更新圖表盈虧框。",
                                   "Risk per share: " + distance + ". Price and target changes update the chart.");
      }

      function applySizingInputs() {
        const previous = currentPlan();
        const entry = toNum(entryInp.value);
        const stop = toNum(stopInp.value);
        const r = toNum(rInp.value);
        const risk = toNum(riskInp.value);
        if (![entry, stop, r, risk].every(isNum) || r <= 0 || risk <= 0) {
          renderSizing(null);
          return;
        }
        const sameRatio = r === inputRatio(previous.targetR);
        const sameLevels = entry === previous.entry && stop === previous.stop;
        const ratio = sameRatio ? previous.targetR : Math.min(20, r);
        const target = sameLevels && sameRatio ? previous.target : roundPrice(entry + ratio * (entry - stop));
        const plan = { entry, stop, target, riskPct: Math.min(20, risk) };
        if (!validPlan(plan)) {
          renderSizing(null);
          return;
        }
        setPlan(plan);
        if (!state.active.has("trade_plan")) {
          state.active.add("trade_plan");
          renderBubbles();
          chart.priceScale("right").applyOptions({ autoScale: true });
        }
        savePreferences();
        renderSizing(currentPlan());
      }

      syncSizing = () => {
        const current = currentPlan();
        riskInp.value = String(current.riskPct);
        entryInp.value = String(current.entry);
        stopInp.value = String(current.stop);
        rInp.value = String(inputRatio(current.targetR));
        renderSizing(current);
      };
      [riskInp, entryInp, stopInp, rInp].forEach(inp => inp.addEventListener("input", applySizingInputs));
      resetPlanBtn.addEventListener("click", () => {
        setPlan(null);
        savePreferences();
        syncSizing();
      });
      renderSizing(plan);
    }

    function renderSourcesTab(host) {
      const t = state.ticker;
      const news = t.news_status || {};
      const hasNewsSnapshot = news.status === "live_snapshot";
      const tbl = el("table", null, "truth-table");
      const thead = tbl.createTHead().insertRow();
      [msg("模組項目", "Module"), msg("目前狀態", "Status"), msg("資料來源與誠實邊界說明", "Source & Coverage")].forEach((h, i) => {
        const th = el("th", h);
        if (i === 0) th.style.width = "26%";
        if (i === 1) th.style.width = "22%";
        thead.append(th);
      });
      const tbody = tbl.createTBody();
      const day = cleanText(t.cutoff_day || data.cutoff_day);
      const rows = [
        [msg("日線／週線", "Daily / Weekly"), msg("真實本機數據", "Archived Data"),
          msg(`本機封存至 ${day}，共 ${t.bars.length} 根已做拆股調整的日線，週線由日線彙整。`,
              `Local archive through ${day}, with ${t.bars.length} split-adjusted daily bars aggregated into weekly bars.`), "up"],
        [msg("盤中分鐘／小時線", "Intraday"), msg("互動預覽", "Interactive Preview"),
          msg("依近期日線模擬分鐘與小時走勢，供測試縮放與平移。",
              "Minute and hourly bars are simulated from recent daily bars for zoom and pan testing."), "warn"],
        [msg("波動收斂・機構成本・量價分布", "VCP, AVWAP & Volume Profile"), msg("真實因果計算", "Calculated from Observations"),
          msg("以日線計算波動收斂（VCP）、相對強弱（RS）藍點、機構成本（AVWAP）及 60 日量價分布。",
              "Daily bars drive VCP contractions, RS blue dots, anchored VWAP and the 60-day volume profile."), "up"],
        [msg("帳戶資產與持倉", "Account & Positions"), msg("真實唯讀快照", "Read-Only Snapshot"),
          msg(`Alpaca 紙上帳戶總資產 ${fmtMoney(toNum(account.equity))}，持倉見部位試算。`,
              `Alpaca paper account equity: ${fmtMoney(toNum(account.equity))}. See Position Sizing for holdings.`), "up"],
        [msg("個股新聞", "Stock News"), hasNewsSnapshot ? msg("Finnhub 離線快照", "Finnhub Offline Snapshot")
          : msg("暫無快照", "No Snapshot"), cleanText(localized(news, "detail")), "info"],
        [msg("回測保留集與下單權限", "Backtest Holdout & Execution"), msg("零消耗・純研究", "Unused · Research Only"),
          msg("回測保留集自 2025-12-04 起，維持零消耗。示範無下單權限。",
              "The backtest holdout starts on 2025-12-04 and remains unused. The demo has no execution authority."), "info"]
      ];
      rows.forEach(([module, status, description, tone]) => {
        const row = tbody.insertRow();
        row.append(el("td", module), el("td", status, tone), el("td", description, "dim"));
      });
      host.append(tbl);
    }

    function renderTabPanel() {
      syncSizing = null;
      const host = $("tab-panel");
      host.replaceChildren();
      if (state.tab === "rules") renderRulesTab(host);
      else if (state.tab === "ai") renderAiTab(host);
      else if (state.tab === "news") renderNewsTab(host);
      else if (state.tab === "sizing") renderSizingTab(host);
      else renderSourcesTab(host);
    }

    function renderTabs() {
      const bar = $("tab-bar");
      bar.replaceChildren(...TABS.map((tb, idx) => {
        const btn = el("button", localized(tb, "label"), "tab-btn");
        btn.type = "button";
        btn.id = "tab-" + tb.id;
        btn.dataset.tab = tb.id;
        btn.setAttribute("role", "tab");
        btn.setAttribute("aria-controls", "tab-panel");
        btn.setAttribute("aria-selected", String(state.tab === tb.id));
        btn.tabIndex = state.tab === tb.id ? 0 : -1;
        btn.addEventListener("click", () => setTab(tb.id));
        btn.addEventListener("keydown", e => {
          if (e.altKey || e.ctrlKey || e.metaKey || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
          e.preventDefault();
          const next = e.key === "ArrowRight" ? (idx + 1) % TABS.length : (idx + TABS.length - 1) % TABS.length;
          setTab(TABS[next].id);
          bar.children[next]?.focus();
        });
        return btn;
      }));
    }

    function renderLanguage() {
      root.lang = msg("zh-Hant", "en");
      for (const [selector, property, zh, en] of STATIC_COPY) {
        const node = document.querySelector(selector);
        if (property === "textContent") node.textContent = msg(zh, en);
        else node.setAttribute(property, msg(zh, en));
      }
      const button = $("language-btn");
      button.lang = msg("en", "zh-Hant");
      button.textContent = msg("EN", "繁中");
      nameControl(button, msg("切換為英文", "Switch to Traditional Chinese"));
      nameControl($("zen-btn"), msg("專注看圖 (F)", "Zen Focus (F)"));
      nameControl($("reset-view-btn"), msg("重設視圖 (R)", "Reset View (R)"));
      updateRulerControl();
      applyTheme(state.theme);
      renderTickers();
      renderTimeframes();
      renderBreadth();
      renderCustomPanel();
      renderBubbles();
      renderStrategyChips();
      renderTabs();
      renderVerdict();
      renderTabPanel();
      if (parseMessage) setParseNote(parseMessage);
      if (toastCopy) $("chart-toast").textContent = toastCopy();
    }

    $("language-btn").addEventListener("click", () => {
      const input = $("sentence-input");
      const chip = VIEW_PRESETS.find(item => localized(item, "text") === input.value);
      language = msg("en", "zh");
      if (chip) input.value = localized(chip, "text");
      savePreferences();
      chart.applyOptions({ localization: { locale: msg("zh-TW", "en-US") } });
      renderLanguage();
      renderLegend();
      updateFlowBadge();
      rsSeries?.applyOptions({ title: msg("相對強弱", "RS") });
      rsPrimitive?.requestRedraw();
      overlayPrimitive.requestRedraw();
    });

    document.addEventListener("keydown", e => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.isComposing ||
          e.target.closest?.("input, textarea, select") || e.target.isContentEditable) return;
      const key = e.key.toLowerCase();
      if (key === "escape") {
        finishDrag();
        clearMeasurement();
        clearNews();
        if (state.zen) setZen(false);
        setExpanded("breadth-btn", "breadth-popover", false);
        setExpanded("custom-toggle-btn", "custom-panel", false);
        if (state.evidenceKey) closeEvidence();
      } else if (!e.repeat && !e.altKey && key === "f") {
        e.preventDefault();
        setZen(!state.zen);
      } else if (!e.altKey && key === "r") {
        e.preventDefault();
        resetViewport();
      } else {
        const direction = key === "[" || (e.altKey && key === "arrowleft") ? -1
          : key === "]" || (e.altKey && key === "arrowright") ? 1 : 0;
        if (!direction) return;
        e.preventDefault();
        selectTicker(tickers[(tickers.indexOf(state.ticker) + direction + tickers.length) % tickers.length]);
      }
    });

    setupBreadth();
    setupStrategyBar();
    setupCustomPanel();
    renderLanguage();
    renderChartData(true);
  }

  async function loadOfflineDemo() {
    const [bundle, snapshot] = await Promise.all([decompress("chart-bundle").text(), decompress("cockpit-data").json()]);
    const script = el("script", bundle);
    document.head.append(script);
    if (!window.LightweightCharts?.createChart) throw new Error("圖表引擎尚未就緒。");
    boot(snapshot);
  }

  loadOfflineDemo().catch(err => {
    const node = document.getElementById("boot-error");
    node.hidden = false;
    node.textContent = "無法載入研究戰情室快照：" + (err && err.message ? err.message : String(err));
  });
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())

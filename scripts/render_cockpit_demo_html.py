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
    return LWC_BUNDLE.read_text(encoding="utf-8").replace("</", "<\\/")


def render(data: dict) -> bytes:
    """Embed Lightweight Charts v5.3.0 and gzip+base64 research data into a single offline HTML file."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    packed = base64.b64encode(gzip.compress(payload.encode("utf-8"), mtime=0)).decode("ascii")
    lwc_script = load_lwc_bundle()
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
  animation: bubble-pulse 1.1s ease-out 2;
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
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid var(--ck-line);
  background: var(--ck-chip);
  display: grid;
  gap: 5px;
  align-content: space-between;
  min-width: 0;
}
.news-card-body {
  display: grid;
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
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
}
.news-foot-meta {
  display: inline-flex;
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
          <button type="button" class="tool-btn" id="theme-btn" aria-label="切換深色或淺色模式">淺色</button>
          <button type="button" class="tool-btn" id="reset-view-btn">重設視圖</button>
        </div>
      </div>
      <div class="bubble-bar" id="bubbles" role="group" aria-label="圖表分析圖層"></div>
      <div class="legend-strip" id="legend-strip">
        <div class="tv-legend" id="tv-legend" aria-label="游標 K 線數值"></div>
        <div class="legend-right">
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
      <form class="strategy-form" id="strategy-form">
        <input id="sentence-input" type="text" autocomplete="off"
               placeholder="用一句話描述想法，例如：「站上 20 日均線且出現 VCP 收斂」"
               aria-label="用一句話描述想法">
        <button type="submit" class="btn-primary">套用條件</button>
        <button type="button" class="tool-btn" id="custom-toggle-btn" aria-expanded="false" aria-controls="custom-panel">自訂條件／指標</button>
      </form>
      <div class="chips-row">
        <div class="quick-chips" id="quick-chips" role="group" aria-label="常用策略範例"></div>
        <span class="parse-note" id="parse-note" role="status" hidden></span>
      </div>
      <div class="custom-panel" id="custom-panel" hidden></div>
      <div class="verdict-strip" id="verdict-strip" aria-label="白話研究結論"></div>
    </section>

    <section class="card deck-card" aria-label="研究體檢與部位試算">
      <div class="tab-bar" id="tab-bar" role="tablist" aria-label="研究分頁"></div>
      <div class="tab-panel" id="tab-panel" role="tabpanel" tabindex="0"></div>
    </section>
  </div>
  <p id="boot-error" class="boot-error" role="alert" hidden></p>
</main>
<script id="cockpit-data" type="application/octet-stream">__COCKPIT_PAYLOAD__</script>
<script>__LWC_STANDALONE_BUNDLE__</script>
<script>
"use strict";
(function () {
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

  async function decompressSnapshot() {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("此瀏覽器環境不支援 DecompressionStream('gzip')。");
    }
    if (!window.LightweightCharts || typeof window.LightweightCharts.createChart !== "function") {
      throw new Error("TradingView Lightweight Charts 引擎尚未就緒。");
    }
    const raw = document.getElementById("cockpit-data").textContent.trim();
    const bin = atob(raw);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream).json();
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
      tagText: "#ffffff"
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
      tagText: "#ffffff"
    }
  };

  const RIGHT_OFFSET = 26;

  const TIMEFRAMES = [
    { id: "1m", label: "1m", intraday: true, mins: 1, days: 2 },
    { id: "3m", label: "3m", intraday: true, mins: 3, days: 3 },
    { id: "5m", label: "5m", intraday: true, mins: 5, days: 4 },
    { id: "20m", label: "20m", intraday: true, mins: 20, days: 12 },
    { id: "1h", label: "1h", intraday: true, mins: 60, days: 25 },
    { id: "2h", label: "2h", intraday: true, mins: 120, days: 45 },
    { id: "3h", label: "3h", intraday: true, mins: 180, days: 65 },
    { id: "D", label: "D", intraday: false },
    { id: "W", label: "W", intraday: false }
  ];

  const BUBBLES = [
    { id: "sr", label: "支撐 / 阻力" },
    { id: "trade_plan", label: "買點・停損・止盈" },
    { id: "vcp_rs", label: "VCP 波形 + RS 藍點" },
    { id: "ma", label: "均線 / 布林" },
    { id: "avwap_flow", label: "AVWAP + 資金流" },
    { id: "vpfr", label: "籌碼集中區 (HVN)" },
    { id: "ai", label: "AI 重點圖釘" },
    { id: "clean", label: "純淨看圖" }
  ];

  const QUICK_CHIPS = [
    { label: "波段多頭趨勢", text: "站上 20 日與 50 日均線且走勢跑贏大盤的多頭趨勢" },
    { label: "VCP 縮量突破", text: "出現 VCP 波動收斂與關鍵突破買點、停損止盈規劃" },
    { label: "機構低吸成本", text: "站穩機構平均成本 AVWAP 與籌碼集中區 HVN 支撐" },
    { label: "回測均線支撐", text: "回測 20 日均線支撐帶與布林通道、嚴守停損底線" }
  ];

  const TABS = [
    { id: "rules", label: "白話體檢" },
    { id: "ai", label: "AI 重點 & 風險提醒" },
    { id: "news", label: "個股新聞" },
    { id: "sizing", label: "買幾股才安全" },
    { id: "sources", label: "資料來源與狀態" }
  ];

  const HUMAN_RULES = {
    "jlaw.stage2.trend-template": {
      q: "整體中長線趨勢有沒有維持多頭結構？",
      why: "檢查均線排列、年線斜率、與一年高低點距離及相對大盤強弱。"
    },
    "jlaw.vcp.contraction-pivot": {
      q: "波動與量能是不是越洗越收斂、準備突破？",
      why: "洗盤幅度逐波縮小且成交量萎縮，代表浮額清洗乾淨。"
    },
    "jlaw.entry.anti-chase-2pct": {
      q: "現在進場會不會追太高（離突破價超過 3%）？",
      why: "靠近關鍵突破買點時進場，才不會一買就承受拉回洗盤。"
    },
    "jlaw.risk.8pct-hard-stop": {
      q: "萬一看錯方向，結構停損距離有沒有在 8% 內？",
      why: "波段單筆停損幅度太寬會稀釋部位並放大受傷程度。"
    },
    "jlaw.risk.expectancy-2r": {
      q: "上方潛在獲利空間是不是至少有停損風險的 2 倍？",
      why: "賺賠比划算才值得出手，避免冒 1 元風險只賺不到 1 元。"
    },
    "jlaw.risk.progressive-exposure": {
      q: "大盤目前適合積極出手放大部位嗎？",
      why: "大盤多數股票轉弱時應縮小部位，等大盤轉強再加碼。"
    },
    "jlaw.regime.bear-sit-out": {
      q: "大盤指數是不是處於順風期（站穩關鍵均線）？",
      why: "大盤在年線下方時成功率偏低，優先保護現金與觀察強勢股。"
    },
    "jlaw.meta.ma-zone-layered-stop": {
      q: "股價有沒有守在 20 日均線支撐帶附近？",
      why: "強勢波段股常沿著月線（20MA／EMA21）獲得買盤承接。"
    },
    "minervini.vcp.failure-reset-dryup": {
      q: "整理末端有沒有出現賣壓竭盡的「極致量縮」？",
      why: "想賣的人都賣完了，稍微有買盤點火就容易向上推升。"
    },
    "qullamaggie.flag.20ma-tight-breakout": {
      q: "有沒有沿著上揚 20 日線走出緊湊旗形突破？",
      why: "急漲後窄幅橫盤且不破月線，屬於高動能延續型態。"
    },
    "traderlion.leadership.rs-line-accumulation": {
      q: "相對強度（RS）有沒有領先股價創高並出現吸籌？",
      why: "大盤震盪時個股 RS 率先創高（藍點），通常是下一波領頭羊。"
    },
    "uspa.avwap.institutional-cost": {
      q: "股價有沒有站穩近期機構平均成本線（AVWAP）？",
      why: "股價高於關鍵轉折日以來的成交量加權均價，代表主力處於獲利守價狀態。"
    },
    "uspa.orderflow.daily-proxy": {
      q: "近期上漲日的買盤力道有沒有壓過下跌日賣壓？",
      why: "觀察漲跌日量比與口袋支點（Pocket Pivot），確認資金是流入還是流出。"
    },
    "uspa.trap.failed-breakdown-bear-trap": {
      q: "近期有沒有出現「假跌破、真拉回」的洗盤訊號？",
      why: "跌破前低誘空後迅速放量站回支撐，常是波段起漲洗盤點。"
    }
  };

  const MA_STYLES = {
    ema10: { label: "EMA10", color: "#34d399", width: 1 },
    ema21: { label: "EMA21", color: "#60a5fa", width: 1 },
    sma20: { label: "SMA20", color: "#38bdf8", width: 1.5 },
    sma50: { label: "SMA50", color: "#f59e0b", width: 1.5 },
    sma150: { label: "SMA150", color: "#f472b6", width: 1 },
    sma200: { label: "SMA200", color: "#a78bfa", width: 1.75 }
  };

  function deoverlapTags(items, paneHeight) {
    const minY = 12;
    const maxY = Math.max(minY, paneHeight - 12);
    const gap = 20;
    const vis = items
      .filter(it => isNum(it.rawY) && it.rawY >= -10 && it.rawY <= paneHeight + 10)
      .map(it => ({ ...it, y: Math.max(minY, Math.min(maxY, it.rawY)) }));
    if (!vis.length) return [];
    vis.sort((a, b) => a.y !== b.y ? a.y - b.y : a.prio - b.prio);
    for (let i = 1; i < vis.length; i++) {
      if (vis[i].y - vis[i - 1].y < gap) vis[i].y = vis[i - 1].y + gap;
    }
    if (vis[vis.length - 1].y > maxY) {
      vis[vis.length - 1].y = maxY;
      for (let i = vis.length - 2; i >= 0; i--) {
        if (vis[i + 1].y - vis[i].y < gap) vis[i].y = Math.max(minY, vis[i + 1].y - gap);
      }
    }
    return vis.filter(it => it.y >= minY && it.y <= maxY).map(it => ({
      text: it.text,
      y: Math.round(it.y),
      backColor: it.color,
      textColor: "#ffffff"
    }));
  }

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

  function drawPill(ctx, text, x, y, bg, border, fg, align = "left") {
    ctx.font = PILL_FONT;
    const tw = Math.ceil(ctx.measureText(text).width);
    const pw = tw + 12;
    const ph = 20;
    const rx = align === "right" ? x - pw : align === "center" ? x - pw / 2 : x;
    ctx.fillStyle = bg;
    ctx.fillRect(rx, y, pw, ph);
    if (border) {
      ctx.strokeStyle = border;
      ctx.lineWidth = 1;
      ctx.strokeRect(rx + 0.5, y + 0.5, pw - 1, ph - 1);
    }
    ctx.fillStyle = fg;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(text, rx + 6, y + ph / 2 + 0.5);
    return { x: rx, y, w: pw, h: ph };
  }

  class CockpitOverlayPrimitive {
    constructor(getState) {
      this.getState = getState;
      this.param = null;
      this.axisViews = [];
      this.renderedPins = [];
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
      const plan = st.plan;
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
      const cands = [];
      const plan = st.plan;
      const s = st.ticker.structure || {};
      const vp = st.ticker.rolling_hvn || {};

      if (st.active.has("trade_plan") && plan && isNum(plan.entry) && isNum(plan.stop) && isNum(plan.target)) {
        cands.push({ text: "止盈 " + fmtPrice(plan.target), price: plan.target, color: pal.up, prio: 1 });
        cands.push({ text: "買點 " + fmtPrice(plan.entry), price: plan.entry, color: pal.blue, prio: 2 });
        cands.push({ text: "停損 " + fmtPrice(plan.stop), price: plan.stop, color: pal.down, prio: 3 });
      }
      if (st.active.has("sr") && isNum(s.pivot)) {
        const dup = st.active.has("trade_plan") && plan && isNum(plan.entry) && Math.abs(plan.entry - s.pivot) < 0.05;
        if (!dup) cands.push({ text: "突破 " + fmtPrice(s.pivot), price: s.pivot, color: pal.blue, prio: 4 });
      }
      if (st.active.has("avwap_flow") && isNum(s.avwap)) {
        cands.push({ text: "成本 " + fmtPrice(s.avwap), price: s.avwap, color: pal.cyan, prio: 5 });
      }
      if (st.active.has("vpfr") && isNum(vp.poc_price)) {
        cands.push({ text: "POC " + fmtPrice(vp.poc_price), price: vp.poc_price, color: pal.amber, prio: 6 });
      }
      if (!cands.length) return [];
      let paneH = 320;
      try {
        const sz = this.param.chart.paneSize(0);
        if (sz && sz.height > 0) paneH = sz.height;
      } catch (_) {}
      const mapped = cands.flatMap(it => {
        const rawY = this.yOf(it.price);
        return rawY === null ? [] : [{ ...it, rawY }];
      });
      return deoverlapTags(mapped, paneH).map(t => new AxisTagView(t));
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
              ctx.fillRect(left, 0, right - left, H);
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
              ctx.fillRect(W - bw, ys, bw, bh);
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
        const rrAnchorIdx = Math.max(0, lastIdx - 12);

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
            ctx.fillRect(sx, top, ex - sx, bh);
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
              if (yAnti !== null) {
                const top = Math.min(yPiv, yAnti);
                ctx.fillStyle = pal.antiChaseFill;
                ctx.fillRect(left, top, rightEdge - left, Math.max(2, Math.abs(yPiv - yAnti)));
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
          const { entry, stop, target, targetR } = st.plan;
          const yEntry = this.yOf(entry);
          const yStop = this.yOf(stop);
          const yTarget = this.yOf(target);
          if (yEntry !== null && yStop !== null && yTarget !== null && entry > stop) {
            const rawLeft = this.xOf(rrAnchorIdx);
            const boxRight = W - 6;
            const boxLeft = Math.max(6, Math.min(rawLeft ?? (lastX - 105), boxRight - 82));
            const boxW = boxRight - boxLeft;

            const clampY = y => Math.max(2, Math.min(H - 2, y));
            const cEntry = clampY(yEntry);
            const cTarget = clampY(yTarget);
            const cStop = clampY(yStop);

            // Upper emerald profit zone
            const rewTop = Math.min(cTarget, cEntry);
            const rewH = Math.max(2, Math.abs(cEntry - cTarget));
            ctx.fillStyle = pal.profitFill;
            ctx.fillRect(boxLeft, rewTop, boxW, rewH);
            ctx.strokeStyle = pal.profitStroke;
            ctx.lineWidth = 1;
            ctx.strokeRect(boxLeft + 0.5, rewTop + 0.5, boxW - 1, rewH - 1);

            // Subtle 2R dashed midline
            if (targetR >= 2.2) {
              const p2r = entry + 2 * (entry - stop);
              const y2r = this.yOf(p2r);
              if (y2r !== null && y2r > rewTop && y2r < cEntry) {
                ctx.strokeStyle = pal.profitStroke;
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(boxLeft, y2r);
                ctx.lineTo(boxLeft + boxW, y2r);
                ctx.stroke();
                ctx.setLineDash([]);
              }
            }

            // Lower crimson stop zone
            const riskTop = Math.min(cEntry, cStop);
            const riskH = Math.max(2, Math.abs(cStop - cEntry));
            ctx.fillStyle = pal.stopFill;
            ctx.fillRect(boxLeft, riskTop, boxW, riskH);
            ctx.strokeStyle = pal.stopStroke;
            ctx.lineWidth = 1;
            ctx.strokeRect(boxLeft + 0.5, riskTop + 0.5, boxW - 1, riskH - 1);

            // Middle crisp horizontal blue entry divider
            ctx.strokeStyle = pal.blue;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(boxLeft, cEntry);
            ctx.lineTo(boxLeft + boxW, cEntry);
            ctx.stroke();

          }
        }

        ctx.restore();
      });
    }
    drawForeground(target) {
      this.renderedPins = [];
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
        if (st.active.has("vcp_rs")) {
          const legs = asList(s.vcp?.legs);
          let lastRight = -Infinity;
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
            const midX = (sx + ex) / 2;
            if (midX - 36 > lastRight) {
              const box = drawPill(ctx, txt, midX, Math.min(H - 24, bowlY + 2), pal.pillBg, pal.amber, pal.amber, "center");
              lastRight = box.x + box.w + 4;
            }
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
            latestFlowHit = { x, my, label: b.pocket_pivot ? "口袋買點" : "洗盤拉回", col: b.pocket_pivot ? pal.up : pal.amber };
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

        // Price annotation pills share the candle-free gutter on the top layer.
        const lastX = this.xOf(bars.length - 1);
        const right = W - 6;
        const left = Math.max(6, lastX + 12, lastX + this.param.chart.timeScale().options().barSpacing / 2 + 2);
        if (lastX !== null && lastX >= 0 && left < right) {
          const pills = [];
          const add = (label, price, color, keepAtEdge = false) => {
            const rawY = this.yOf(price);
            if (rawY === null || (!keepAtEdge && (rawY < 0 || rawY > H))) return;
            pills.push({ label, rawY, color });
          };
          const plan = st.active.has("trade_plan") && st.plan;
          if (plan && plan.entry > plan.stop) {
            const { entry, stop, target, targetR } = plan;
            const gain = ((target - entry) / entry * 100).toFixed(1);
            add("止盈目標 +" + gain + "% (" + targetR.toFixed(1) + "R)", target, pal.up, true);
            add("觀察買點 $" + fmtPrice(entry), entry, pal.blue, true);
            add("停損底線 " + ((stop - entry) / entry * 100).toFixed(1) + "%", stop, pal.down, true);
            if (targetR >= 2.2) {
              const p2r = entry + 2 * (entry - stop);
              add("2R $" + fmtPrice(p2r), p2r, pal.up, true);
            }
          }
          if (st.active.has("sr")) {
            asList(s.zones).forEach(zone => {
              const support = zone.kind === "support";
              add((support ? "波段支撐 $" : "前高壓力 $") + fmtPrice(toNum(zone.price)), toNum(zone.price), support ? pal.up : pal.down);
            });
            if (!plan || Math.abs(plan.entry - s.pivot) >= 0.05) {
              add("觀察突破價 $" + fmtPrice(s.pivot), s.pivot, pal.blue);
            }
          }
          if (st.active.has("avwap_flow") && isNum(s.avwap)) {
            add("機構平均成本 " + fmtMoney(s.avwap), s.avwap, pal.cyan, true);
          }
          if (st.active.has("vpfr")) {
            const poc = toNum(st.ticker.rolling_hvn?.poc_price);
            add("POC $" + fmtPrice(poc), poc, pal.amber);
          }

          ctx.font = PILL_FONT;
          const gap = 24;
          const top = 6;
          const bottom = H - 26;
          const visible = pills.filter(p => Math.ceil(ctx.measureText(p.label).width) + 12 <= right - left)
            .slice(0, Math.max(0, Math.floor((bottom - top) / gap) + 1))
            .sort((a, b) => a.rawY - b.rawY);
          let y = top - gap;
          for (const pill of visible) {
            y = Math.max(y + gap, Math.min(bottom, pill.rawY - 10));
            pill.y = y;
          }
          y = bottom + gap;
          for (let i = visible.length - 1; i >= 0; i--) {
            const pill = visible[i];
            y = Math.min(y - gap, pill.y);
            drawPill(ctx, pill.label, right, Math.round(y), pal.pillBg, pill.color, pill.color, "right");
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
        const label = dotCount > 0
          ? ("RS 相對大盤強弱 (vs SPY) · " + dotCount + " 顆 RS 藍點（領先創高）")
          : "RS 相對大盤強弱 (vs SPY) · 區間內無 RS 領先創高藍點";
        ctx.font = '600 12px "Inter", "Microsoft JhengHei", sans-serif';
        ctx.fillStyle = pal.text;
        ctx.textAlign = "left";
        ctx.textBaseline = "top";
        ctx.fillText(label, 8, 5);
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
      { id: "sma20", label: "20 日均線 (月線)" },
      ...asList(data.indicator_catalog)
    ];
    const breadth = data.market_breadth || {};
    const account = data.account || {};

    const simPlans = {};
    tickers.forEach(t => {
      const st = t.structure || {};
      const entry = isNum(st.entry_price) ? st.entry_price : t.close;
      const stop = isNum(st.stop_price) && st.stop_price < entry ? st.stop_price : Number((entry * 0.93).toFixed(2));
      simPlans[t.symbol] = {
        riskPct: 1.0,
        entry: Number(entry.toFixed(2)),
        stop: Number(stop.toFixed(2)),
        targetR: 3.0
      };
    });

    const state = {
      ticker: tickers.find(t => t.symbol === "MU") || tickers[0],
      timeframe: "D",
      session: "23h",
      theme: isStandalone ? "dark" : detectHostTheme(),
      active: new Set(["trade_plan", "vcp_rs", "ma"]),
      selectedMAs: new Set(["sma20", "sma50", "sma200", "bollinger"]),
      selectedRules: new Set(rules.filter(r => r.default_selected).map(r => r.card_id)),
      tab: "rules",
      hoverIdx: null,
      selectedPinOrder: null,
      evidenceKey: null,
      evidenceAnchorDay: null,
      tfCache: new Map()
    };

    function currentPlan() {
      const p = simPlans[state.ticker.symbol];
      const risk = Math.max(0.01, p.entry - p.stop);
      return {
        ...p,
        target: Number((p.entry + p.targetR * risk).toFixed(2))
      };
    }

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

    // Initialize TradingView Lightweight Charts v5.3.0
    const chartEl = $("tv-chart");
    const initPal = PALETTES[state.theme];
    function chartHeight() {
      const wantRs = state.active.has("vcp_rs");
      if (!isStandalone) return wantRs ? 405 : 335;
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
        timeFormatter: time => typeof time === "number" ? ET_STAMP.format(time * 1000) + " ET" :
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
      wheelPosition = wheelRange(range.from + fromStep * 0.26,
        range.to - range.from + (toStep - fromStep) * 0.26);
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

    chartEl.addEventListener("wheel", e => {
      e.preventDefault();
      const range = timeScale.getVisibleLogicalRange();
      const width = timeScale.width();
      if (!range || !width || currentBars.length < 2) return;
      const localX = Math.max(0, Math.min(width, e.clientX - chartEl.getBoundingClientRect().left));
      const logical = timeScale.coordinateToLogical(localX);
      const base = wheelTarget ?? range;
      const span = base.to - base.from;
      const units = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? chartEl.clientHeight : 1;
      if (!e.ctrlKey && Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        wheelTarget = wheelRange(base.from + e.deltaX * units / width * span, span);
      } else if (e.deltaY && logical !== null) {
        const anchor = logical + (localX - timeScale.logicalToCoordinate(logical)) / timeScale.options().barSpacing;
        const ratio = Math.max(0, Math.min(1, (anchor - range.from) / (range.to - range.from)));
        const factor = Math.exp(e.deltaY * units * Math.log(1.2) / 100);
        const newSpan = clampWheelSpan(span * factor);
        wheelTarget = wheelRange(base.from + (span - newSpan) * ratio, newSpan);
      } else {
        return;
      }
      defaultViewport = false;
      if (!wheelFrame) {
        wheelPosition = range;
        wheelFrame = requestAnimationFrame(advanceWheelMotion);
      }
    }, { passive: false });

    function resetViewport() {
      cancelWheelMotion();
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

    const overlayPrimitive = new CockpitOverlayPrimitive(() => ({
      ticker: state.ticker,
      bars: currentBars,
      active: state.active,
      theme: state.theme,
      plan: currentPlan(),
      isIntraday: currentTfSpec().intraday,
      selectedPinOrder: state.selectedPinOrder
    }));
    candleSeries.attachPrimitive(overlayPrimitive);

    let extraMainSeries = [];
    let rsSeries = null;
    let rsPrimitive = null;

    window.__cockpitDebug = {
      getPaneCount: () => chart.panes().length,
      getTimeframe: () => state.timeframe,
      getSymbol: () => state.ticker.symbol,
      getActiveBubbles: () => [...state.active],
      getTheme: () => state.theme,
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
            title: "RS"
          }, 1);
          rsPrimitive = new RsBlueDotPrimitive(() => ({
            bars: currentBars,
            theme: state.theme
          }));
          rsSeries.attachPrimitive(rsPrimitive);
        } else {
          rsSeries.applyOptions({ color: pal.blue });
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
        parts.push("資金流：漲跌量比 " + (isNum(ud) ? ud.toFixed(2) + "×" : "—") + " · 收盤強弱位置 " + (isNum(clv) ? Math.round(clv * 100) + "%" : "—"));
      }
      if (state.active.has("vpfr") && isNum(vp.poc_price)) {
        const hvnNear = vp.nearest_hvn_above ?? vp.nearest_hvn_below;
        parts.push("籌碼：POC $" + fmtPrice(vp.poc_price) + (isNum(hvnNear) ? " · 鄰近大量區 $" + fmtPrice(hvnNear) : ""));
      }
      badge.hidden = parts.length === 0;
      badge.textContent = parts.join(" ｜ ");
    }

    function renderChartData(resetView = true) {
      if (resetView) cancelWheelMotion();
      currentBars = getBarsForCurrentState();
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

      if (resetView) resetViewport();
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
      const timeTxt = currentTfSpec().intraday ? ET_STAMP.format(bar.time * 1000) + " ET" : bar.day;
      wrap.append(
        el("strong", state.ticker.symbol + " · " + state.timeframe),
        el("span", timeTxt, "dim"),
        el("span", "開 " + fmtPrice(bar.open)),
        el("span", "高 " + fmtPrice(bar.high)),
        el("span", "低 " + fmtPrice(bar.low)),
        el("span", "收 " + fmtPrice(bar.close)),
        el("span", fmtSignedPct(chgPct), up ? "up" : "down"),
        el("span", "量 " + fmtVol(bar.volume), "dim")
      );
      if (state.active.has("ma")) {
        Object.keys(MA_STYLES).forEach(k => {
          if (state.selectedMAs.has(k) && isNum(bar[k])) {
            const sp = el("span", MA_STYLES[k].label + " " + fmtPrice(bar[k]));
            sp.style.color = MA_STYLES[k].color;
            wrap.append(sp);
          }
        });
      }
      if (state.active.has("avwap_flow") && isNum(bar.avwap)) {
        wrap.append(el("span", "機構成本 " + fmtPrice(bar.avwap), "info"));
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

    // Pointer hover & click on AI pins in Pane 0
    let pointerDownPos = null;
    chartEl.addEventListener("pointermove", e => {
      if (e.buttons || e.pointerType === "touch") defaultViewport = false;
    });
    chartEl.addEventListener("pointerdown", e => {
      cancelWheelMotion();
      pointerDownPos = { x: e.clientX, y: e.clientY };
    });
    chartEl.addEventListener("pointermove", e => {
      if (!state.active.has("ai") || !overlayPrimitive.renderedPins.length) {
        chartEl.style.cursor = "";
        return;
      }
      const rect = chartEl.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;
      const hit = overlayPrimitive.renderedPins.find(p => Math.hypot(p.x - px, p.y - py) <= p.r + 2);
      chartEl.style.cursor = hit ? "pointer" : "";
    });
    chartEl.addEventListener("click", e => {
      if (!state.active.has("ai") || !overlayPrimitive.renderedPins.length) return;
      if (pointerDownPos && Math.hypot(e.clientX - pointerDownPos.x, e.clientY - pointerDownPos.y) > 5) return;
      const rect = chartEl.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;
      const hit = overlayPrimitive.renderedPins.find(p => Math.hypot(p.x - px, p.y - py) <= p.r + 3);
      if (hit) {
        state.selectedPinOrder = hit.order;
        overlayPrimitive.requestRedraw();
        openEvidence(hit.item.evidence_key || "swing_summary", hit.item.day);
      }
    });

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
      $("theme-btn").textContent = nextTheme === "dark" ? "淺色" : "深色";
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
      renderChartData(true);
    });

    // Top Bar: Ticker Pills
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
          btn.append(el("span", "持倉", "held-tag"));
        }
        btn.addEventListener("click", () => {
          if (state.ticker.symbol === t.symbol) return;
          state.ticker = t;
          state.selectedPinOrder = null;
          state.evidenceKey = null;
          state.evidenceAnchorDay = null;
          renderTickers();
          renderVerdict();
          renderChartData(true);
          renderTabPanel();
        });
        return btn;
      }));
    }

    // Top Bar: Timeframes
    function renderTimeframes() {
      $("timeframes").replaceChildren(...TIMEFRAMES.map(tf => {
        const btn = el("button", tf.label, "tf-btn mono");
        btn.type = "button";
        btn.dataset.tf = tf.id;
        btn.setAttribute("aria-pressed", String(state.timeframe === tf.id));
        btn.addEventListener("click", () => {
          if (state.timeframe === tf.id) return;
          state.timeframe = tf.id;
          renderTimeframes();
          renderChartData(true);
        });
        return btn;
      }));
    }

    // Top Bar: Market Breadth Pill & Popover
    function renderBreadth() {
      const above = breadth.above_sma50_count ?? 4;
      const total = breadth.total_symbols ?? 18;
      const pctAbove = toNum(breadth.pct_above_sma50) ?? 22.2;
      const isWeak = (breadth.tier ?? 4) >= 4 || (breadth.max_exposure_pct ?? 0) === 0;
      const mood = isWeak ? "大盤偏弱" : (breadth.tier === 3 ? "大盤震盪" : "大盤偏強");
      const btn = $("breadth-btn");
      btn.className = "breadth-pill " + (isWeak ? "is-bad" : (breadth.tier === 3 ? "" : "is-good"));
      const dot = el("span", null, "breadth-dot");
      btn.replaceChildren(dot, el("span", mood + " " + above + "/" + total + " 檔強勢"));

      const pop = $("breadth-popover");
      const spy = breadth.spy || {};
      const iwm = breadth.iwm || {};
      const stocksBox = el("div", null, "breadth-stocks");
      asList(breadth.constituents).forEach(c => {
        stocksBox.append(el("span", c.symbol + (c.above_sma50 ? " ▲" : ""), "stock-chip mono" + (c.above_sma50 ? " on" : " dim")));
      });
      pop.replaceChildren(
        el("strong", "大盤溫度計（截至 " + cleanText(breadth.day || data.cutoff_day) + "）"),
        el("p", "觀察池中僅 " + above + " / " + total + " 檔（" + pctAbove.toFixed(1) + "%）站上 50 日季線，處於 Tier " + cleanText(breadth.tier) + " 防禦期。"),
        el("p", "SPY 收 $" + fmtPrice(toNum(spy.close)) + "（距年線 " + fmtSignedPct(toNum(spy.pct_from_sma)) + "）｜IWM 收 $" + fmtPrice(toNum(iwm.close)) + "（距季線 " + fmtSignedPct(toNum(iwm.pct_from_sma)) + "）", "mono dim"),
        stocksBox
      );

      btn.addEventListener("click", e => {
        e.stopPropagation();
        const nextOpen = pop.hidden;
        pop.hidden = !nextOpen;
        btn.setAttribute("aria-expanded", String(nextOpen));
      });
      document.addEventListener("click", e => {
        if (!pop.hidden && !$("breadth-wrap").contains(e.target)) {
          pop.hidden = true;
          btn.setAttribute("aria-expanded", "false");
        }
      });
      document.addEventListener("keydown", e => {
        if (e.key === "Escape" && !pop.hidden) {
          pop.hidden = true;
          btn.setAttribute("aria-expanded", "false");
        }
      });
    }

    // Bubble Toolbar
    const pulsingBubbles = new Set();
    let appliedRuleButton = null;
    let appliedTimer;
    let toastTimer;

    function renderBubbles() {
      $("bubbles").replaceChildren(...BUBBLES.map(b => {
        const isClean = b.id === "clean";
        const pressed = isClean ? state.active.size === 0 : state.active.has(b.id);
        const btn = el("button", null, "bubble-btn");
        btn.classList.toggle("is-pulsing", pressed && pulsingBubbles.has(b.id));
        btn.type = "button";
        btn.dataset.bubble = b.id;
        btn.setAttribute("aria-pressed", String(pressed));
        btn.append(el("span", null, "bubble-dot"), el("span", b.label));
        btn.addEventListener("click", () => {
          if (isClean) {
            state.active.clear();
          } else if (state.active.has(b.id)) {
            state.active.delete(b.id);
          } else {
            state.active.add(b.id);
          }
          renderBubbles();
          renderChartData(false);
          chart.priceScale("right").applyOptions({ autoScale: true });
        });
        return btn;
      }));
    }

    // Custom Selector Panel
    const chkRefs = [];
    function setupCustomPanel() {
      const panel = $("custom-panel");
      const cols = el("div", null, "custom-cols");

      const ruleGrp = el("div", null, "custom-group");
      ruleGrp.append(el("strong", "白話實戰條件（勾選納入體檢）"));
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
        const humanTitle = HUMAN_RULES[r.card_id]?.q || r.title;
        lbl.append(inp, el("span", humanTitle.replace(/？$/, "")));
        ruleList.append(lbl);
      });
      ruleGrp.append(ruleList);

      const indGrp = el("div", null, "custom-group");
      indGrp.append(el("strong", "圖表技術指標"));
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
          renderBubbles();
          renderChartData(false);
        });
        chkRefs.push({ type: "ind", id: ind.id, inp });
        lbl.append(inp, el("span", ind.label));
        indList.append(lbl);
      });
      indGrp.append(indList);

      cols.append(ruleGrp, indGrp);
      panel.replaceChildren(cols);

      $("custom-toggle-btn").addEventListener("click", () => {
        const nextOpen = panel.hidden;
        panel.hidden = !nextOpen;
        $("custom-toggle-btn").setAttribute("aria-expanded", String(nextOpen));
      });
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
    function applySentence(raw) {
      const txt = String(raw || "").normalize("NFKC").toLowerCase().trim();
      if (!txt) return;
      const note = $("parse-note");
      note.hidden = false;

      if (/純淨|清空|全關|clean/.test(txt)) {
        state.active.clear();
        note.textContent = "已切換為純淨看圖模式";
        syncCustomCheckboxes();
        renderBubbles();
        renderChartData(false);
        return;
      }

      const nextBubbles = new Set();
      const nextMAs = new Set();
      const nextRules = new Set();

      if (/均線|月線|季線|年線|多頭|趨勢|20\s*(日|ma)|50\s*(日|ma)|200\s*(日|ma)|ema|sma|布林|bollinger/.test(txt)) {
        nextBubbles.add("ma");
      }
      if (/20\s*(日|ma)|月線|回測|旗形/.test(txt)) nextMAs.add("sma20");
      if (/10\s*(日|ema)|ema\s*10/.test(txt)) nextMAs.add("ema10");
      if (/21\s*(日|ema)|ema\s*21/.test(txt)) nextMAs.add("ema21");
      if (/50\s*(日|ma)|季線|多頭|趨勢/.test(txt)) nextMAs.add("sma50");
      if (/150\s*(日|ma)/.test(txt)) nextMAs.add("sma150");
      if (/200\s*(日|ma)|年線|長線|多頭|趨勢/.test(txt)) nextMAs.add("sma200");
      if (/布林|通道|bollinger/.test(txt)) nextMAs.add("bollinger");
      if (nextBubbles.has("ma") && nextMAs.size === 0) {
        nextMAs.add("sma20"); nextMAs.add("sma50"); nextMAs.add("sma200");
      }

      if (/vcp|收斂|收縮|縮量|波形|\brs\b|藍點|強勢|跑贏大盤|多頭/.test(txt)) nextBubbles.add("vcp_rs");
      if (/突破|支撐|阻力|壓力|回測|pivot|買點/.test(txt)) nextBubbles.add("sr");
      if (/買點|停損|止盈|風險|盈虧比|[23]r|突破|多頭|回測/.test(txt)) nextBubbles.add("trade_plan");
      if (/機構|成本|低吸|avwap|資金|主力|洗盤/.test(txt)) nextBubbles.add("avwap_flow");
      if (/籌碼|集中|大量|套牢|hvn|poc|volume/.test(txt)) nextBubbles.add("vpfr");
      if (/\bai\b|圖釘|重點|標註/.test(txt)) nextBubbles.add("ai");

      rules.forEach(r => {
        const hay = [r.card_id, r.title, HUMAN_RULES[r.card_id]?.q, ...asList(r.trigger_tags)].join(" ").toLowerCase();
        if (
          (/vcp|收斂|縮量/.test(txt) && /vcp|dryup/.test(hay)) ||
          (/20\s*(日|ma)|月線|回測|均線/.test(txt) && /20ma|ma-zone|trend/.test(hay)) ||
          (/多頭|趨勢|跑贏|大盤|\brs\b/.test(txt) && /stage2|leadership|progressive|regime/.test(hay)) ||
          (/機構|成本|低吸|avwap|資金/.test(txt) && /avwap|orderflow|trap/.test(hay)) ||
          (/突破|買點|停損|止盈/.test(txt) && /anti-chase|hard-stop|expectancy|pivot/.test(hay))
        ) {
          nextRules.add(r.card_id);
        }
      });

      if (!nextBubbles.size && !nextRules.size) {
        note.textContent = "未辨識出特定關鍵字，已保留目前圖層設定";
        return;
      }
      if (!nextRules.size) rules.filter(r => r.default_selected).forEach(r => nextRules.add(r.card_id));

      state.active = nextBubbles;
      if (nextMAs.size) state.selectedMAs = nextMAs;
      state.selectedRules = nextRules;
      note.textContent = "已套用 " + state.active.size + " 個圖層與 " + state.selectedRules.size + " 項體檢條件";

      syncCustomCheckboxes();
      renderBubbles();
      renderChartData(false);
      if (state.tab === "rules") renderTabPanel();
    }

    function setupStrategyBar() {
      $("quick-chips").replaceChildren(...QUICK_CHIPS.map(c => {
        const btn = el("button", c.label, "chip-btn");
        btn.type = "button";
        btn.addEventListener("click", () => {
          $("sentence-input").value = c.text;
          applySentence(c.text);
        });
        return btn;
      }));
      $("strategy-form").addEventListener("submit", e => {
        e.preventDefault();
        applySentence($("sentence-input").value);
      });
    }

    // Plain-Language Verdict Strip
    function renderVerdict() {
      const t = state.ticker;
      const st = t.structure || {};
      const vp = t.rolling_hvn || {};
      const checks = st.stage2?.checks || {};
      const pts = toNum(st.stage2?.points) ?? Object.values(checks).filter(Boolean).length;
      const pivot = st.pivot;
      const distPct = isNum(pivot) && pivot > 0 ? ((t.close - pivot) / pivot) * 100 : null;
      const aboveCnt = breadth.above_sma50_count ?? 4;
      const totalCnt = breadth.total_symbols ?? 18;

      let badgeText;
      let badgeTone;
      let takeaway;

      if (pts >= 7 && isNum(distPct) && distPct >= -1.5 && distPct <= 3.5) {
        badgeText = "符合波段買點條件";
        badgeTone = "good";
        const heldNote = t.held_position ? ("（帳戶已持倉 " + fmt0.format(t.held_position.quantity) + " 股）") : "";
        takeaway = "收盤 $" + fmtPrice(t.close) + " 站上觀察突破價 $" + fmtPrice(pivot) + "（+" + Math.abs(distPct).toFixed(2) + "%），8 項核心趨勢全數過關" + heldNote +
          "；但目前大盤偏弱（僅 " + aboveCnt + "/" + totalCnt + " 檔站上季線），不宜重倉追高，嚴守停損底線 $" + fmtPrice(st.stop_price) + "。";
      } else if (pts <= 2 || (isNum(distPct) && distPct < -12)) {
        badgeText = "趨勢偏弱建議避開";
        badgeTone = "bad";
        takeaway = "收盤 $" + fmtPrice(t.close) + " 位於季線與年線下方，距離上方關鍵突破價 $" + fmtPrice(pivot) +
          " 仍差 " + (isNum(distPct) ? distPct.toFixed(1) + "%" : "甚遠") +
          (isNum(vp.poc_price) ? "，且上方 $" + fmtPrice(vp.poc_price) + " 有籌碼套牢壓力" : "") +
          "；配合目前大盤偏弱（" + aboveCnt + "/" + totalCnt + " 檔強勢），建議避開搶反彈。";
      } else {
        badgeText = "先觀察等待";
        badgeTone = "warn";
        takeaway = "收盤 $" + fmtPrice(t.close) + " 仍在觀察突破價 $" + fmtPrice(pivot) + " 下方（差 " +
          (isNum(distPct) ? Math.abs(distPct).toFixed(1) + "%" : "一段距離") + "），長線底氣通過 " + pts + "/8 項但中期仍在整理；加上目前大盤偏弱（" +
          aboveCnt + "/" + totalCnt + " 檔強勢），先放觀察清單等待帶量站上關鍵位。";
      }

      const badge = el("span", badgeText, "verdict-badge " + badgeTone);
      const copy = el("div", takeaway, "verdict-copy");
      $("verdict-strip").replaceChildren(badge, copy);
    }

    // Bottom 4 Tabs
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

    function resetAppliedRuleButton() {
      if (!appliedRuleButton) return;
      appliedRuleButton.textContent = "圖上對照";
      appliedRuleButton.classList.remove("is-applied");
      appliedRuleButton = null;
    }

    function highlightBubblesOnChart(ids, button) {
      const layers = BUBBLES.filter(b => b.id !== "clean" && ids.includes(b.id));
      if (!layers.length) return;

      clearTimeout(appliedTimer);
      resetAppliedRuleButton();
      appliedRuleButton = button;
      button.textContent = "✓ 已套用至圖表";
      button.classList.add("is-applied");

      pulsingBubbles.clear();
      layers.forEach(({ id }) => {
        state.active.add(id);
        pulsingBubbles.add(id);
      });
      renderBubbles();
      renderChartData(false);
      appliedTimer = setTimeout(() => {
        resetAppliedRuleButton();
        pulsingBubbles.clear();
        $("bubbles").querySelectorAll(".is-pulsing").forEach(pill => pill.classList.remove("is-pulsing"));
      }, 2200);

      const toast = $("chart-toast");
      clearTimeout(toastTimer);
      toast.textContent = "已套用" + layers.map(({ label }) => "「" + label + "」").join("、") + "至 K 線圖";
      toast.classList.add("is-visible");
      toastTimer = setTimeout(() => {
        toast.classList.remove("is-visible");
        toastTimer = setTimeout(() => { toast.textContent = ""; }, 180);
      }, 3000);

      $("chart-shell").scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    function buildCoreStage2Checks(t) {
      const st = t.structure || {};
      const chk = st.stage2?.checks || {};
      const ind = t.indicators_latest || t.bars[t.bars.length - 1] || {};
      const rsPct = isNum(ind.rs_vs_spy) ? ind.rs_vs_spy * 100 : null;
      return [
        {
          q: "股價有沒有站穩中期趨勢線（50日季線）？",
          pass: Boolean(chk.close_above_sma50),
          num: "收盤 $" + fmtPrice(t.close) + " vs 季線 $" + fmtPrice(ind.sma50),
          sub: "收盤價 > SMA50",
          bubbles: ["ma"]
        },
        {
          q: "中期均線有沒有領先半年均線？",
          pass: Boolean(chk.sma50_above_sma150),
          num: "季線 $" + fmtPrice(ind.sma50) + " vs 150日線 $" + fmtPrice(ind.sma150),
          sub: "SMA50 > SMA150",
          bubbles: ["ma"]
        },
        {
          q: "中長線均線有沒有走成多頭排列？",
          pass: Boolean(chk.sma150_above_sma200),
          num: "150日線 $" + fmtPrice(ind.sma150) + " vs 年線 $" + fmtPrice(ind.sma200),
          sub: "SMA150 > SMA200",
          bubbles: ["ma"]
        },
        {
          q: "長期大趨勢有沒有維持往上結構？",
          pass: Boolean(chk.sma50_above_sma200),
          num: "季線 $" + fmtPrice(ind.sma50) + " vs 200日年線 $" + fmtPrice(ind.sma200),
          sub: "SMA50 > SMA200",
          bubbles: ["ma"]
        },
        {
          q: "年線是不是還在向上爬坡？",
          pass: Boolean(chk.sma200_slope_positive),
          num: "年線 $" + fmtPrice(ind.sma200) + (chk.sma200_slope_positive ? "（斜率向上）" : "（斜率走平／下彎）"),
          sub: "SMA200 近月斜率 > 0",
          bubbles: ["ma"]
        },
        {
          q: "股價離近一年低點是不是已拉開安全距離？",
          pass: Boolean(chk.at_least_30pct_above_52w_low),
          num: "高於一年低點 $" + fmtPrice(t.low_52w) + " 達 +" + fmtPct(t.pct_above_52w_low, 1),
          sub: "需高於 52 週低點 ≥ 30%",
          bubbles: ["sr"]
        },
        {
          q: "距離近一年高點會不會太遠（套牢賣壓小）？",
          pass: Boolean(chk.at_most_25pct_below_52w_high),
          num: "距一年高點 $" + fmtPrice(t.high_52w) + " 為 " + fmtPct(t.pct_from_52w_high, 1),
          sub: "需距 52 週高點 25% 以內",
          bubbles: ["sr"]
        },
        {
          q: "走勢有沒有跑贏大盤（SPY）？",
          pass: Boolean(chk.relative_strength_positive),
          num: "對 SPY 相對表現 " + (isNum(rsPct) ? fmtSignedPct(rsPct, 1) : "—"),
          sub: "加權相對強度 > 0%",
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
        el("strong", t.symbol + " 核心趨勢體檢：通過 " + passedCount + " / 8 項核心檢查"),
        el("span", passedCount >= 7 ? "個股多頭結構完整" : passedCount >= 4 ? "長線有底但中線整理中" : "均線空頭排列・宜保守", passedCount >= 7 ? "up" : passedCount >= 4 ? "warn" : "down")
      );
      host.append(sumStrip);

      const coreGrid = el("div", null, "checks-grid");
      core.forEach(item => {
        const card = el("article", null, "check-card");
        const head = el("div", null, "check-head");
        head.append(
          el("span", item.q, "check-q"),
          el("span", item.pass ? "通過" : "未通過", "status-tag " + (item.pass ? "pass" : "fail"))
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
        titleRow.append(el("span", "進出場時機與大盤風控檢查（" + activePlaybook.length + " 項）"));
        sec.append(titleRow);

        const pbGrid = el("div", null, "checks-grid");
        activePlaybook.forEach(r => {
          const ev = evalMap.get(r.card_id) || {};
          const human = HUMAN_RULES[r.card_id] || { q: r.title, why: r.summary };
          const stKey = ev.status === "pass" ? "pass" : ev.status === "warn" ? "warn" : "fail";
          const stTxt = ev.status === "pass" ? "通過" : ev.status === "warn" ? "留意" : "未通過";

          const card = el("article", null, "check-card");
          const head = el("div", null, "check-head");
          head.append(el("span", human.q, "check-q"), el("span", stTxt, "status-tag " + stKey));
          const detailTxt = cleanText(ev.detail || human.why);
          const meta = el("div", null, "check-meta");
          meta.append(el("span", cleanText(ev.metric), "mono dim"));
          const layers = asList(ev.highlight_bubbles || r.recommended_bubbles);
          if (layers.length) {
            const btn = el("button", "圖上對照", "link-btn");
            btn.type = "button";
            btn.addEventListener("click", () => highlightBubblesOnChart(layers, btn));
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
      if (!item) return "本機研究證據";
      const ex = asList(item.excerpts)[0] || "";
      if (/RSI/i.test(ex)) return "RSI 動能實測讀數";
      if (/MACD histogram/i.test(ex)) return "MACD 柱狀體動能判讀";
      if (/MACD/i.test(ex)) return "MACD 趨勢位置判讀";
      if (/布林|%B/i.test(ex)) return "布林通道位置判讀";
      if (/ATR/i.test(ex)) return "ATR 真實波動幅度判讀";
      if (/隨機指標|Stochastic/i.test(ex)) return "KD 隨機指標判讀";
      if (/單筆風險上限/.test(ex)) return "紙上風控政策上限核對";
      if (/總曝險/.test(ex)) return "帳戶持倉與總曝險核對";
      return cleanText(item.title || "研究數據證據");
    }

    function buildEvidenceDrawer(t) {
      const evIndex = t.evidence_index || {};
      const item = evIndex[state.evidenceKey];
      const drawer = el("section", null, "evidence-drawer");
      drawer.id = "evidence-drawer";

      const head = el("div", null, "section-title");
      head.append(el("strong", "證據明細：" + humanEvidenceTitle(state.evidenceKey, item)));
      const closeBtn = el("button", "收起證據", "link-btn");
      closeBtn.type = "button";
      closeBtn.addEventListener("click", () => {
        state.evidenceKey = null;
        state.evidenceAnchorDay = null;
        renderTabPanel();
      });
      head.append(closeBtn);
      drawer.append(head);

      const targetBar = (state.evidenceAnchorDay && t.bars.find(b => b.day === state.evidenceAnchorDay)) || t.bars[t.bars.length - 1] || {};
      const st = t.structure || {};
      const vp = t.rolling_hvn || {};
      const ind = t.indicators_latest || targetBar;

      const grid = el("div", null, "ev-grid");
      const cells = [
        ["基準交易日", cleanText(targetBar.day || t.cutoff_day)],
        ["當日開 / 高 / 低 / 收", [targetBar.open, targetBar.high, targetBar.low, targetBar.close].map(fmtMoney).join(" / ")],
        ["成交量與均量比", fmtVol(targetBar.volume) + (isNum(targetBar.vol_ratio_50) ? "（50日均量 " + targetBar.vol_ratio_50.toFixed(2) + "×）" : "")],
        ["均線與動能讀數", "20MA " + fmtMoney(targetBar.bb_middle ?? targetBar.sma20) + " · 50MA " + fmtMoney(targetBar.sma50) + " · RSI " + fmtPrice(ind.rsi14)],
        ["機構平均成本 (AVWAP)", fmtMoney(st.avwap) + (st.avwap_anchor_day ? "（錨點 " + st.avwap_anchor_day + "）" : "")],
        ["籌碼集中區 (POC / HVN)", "POC " + fmtMoney(vp.poc_price) + (isNum(vp.nearest_hvn_above) ? " · 大量區 " + fmtMoney(vp.nearest_hvn_above) : "")]
      ];
      cells.forEach(([k, v]) => {
        const c = el("div", null, "ev-cell");
        c.append(el("span", k, "dim"), el("span", v, "mono"));
        grid.append(c);
      });
      drawer.append(grid);

      if (item) {
        if (item.detail) drawer.append(el("p", cleanText(item.detail)));
        asList(item.excerpts).forEach(ex => drawer.append(el("p", cleanText(ex), "dim")));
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
          const btn = el("button", "#" + order + " " + cleanText(p.title) + " (" + p.day.slice(5) + ")", "chip-btn");
          btn.type = "button";
          btn.addEventListener("click", () => {
            state.selectedPinOrder = order;
            state.active.add("ai");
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
      supSec.append(el("h3", "支持觀察／進場理由", "section-title up"));
      asList(t.findings).forEach(f => {
        const card = el("article", null, "ai-card support");
        const top = el("div", null, "check-meta");
        top.append(el("strong", cleanText(f.title)));
        if (f.evidence_key) {
          const btn = el("button", "查看證據", "link-btn");
          btn.type = "button";
          btn.addEventListener("click", () => openEvidence(f.evidence_key));
          top.append(btn);
        }
        card.append(top, el("p", cleanText(f.detail || f.text)));
        const rel = asList(f.related_evidence_keys).filter(k => evIndex[k]).slice(0, 3);
        if (rel.length) {
          const relRow = el("div", null, "quick-chips");
          rel.forEach(rk => {
            const rb = el("button", "佐證：" + humanEvidenceTitle(rk, evIndex[rk]), "link-btn");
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
      riskSec.append(el("h3", "必須留意的風險／反面證據", "section-title down"));
      asList(t.counter_evidence).forEach(ce => {
        const card = el("article", null, "ai-card risk");
        const top = el("div", null, "check-meta");
        top.append(el("strong", cleanText(ce.title)));
        if (ce.evidence_key) {
          const btn = el("button", "查看證據", "link-btn");
          btn.type = "button";
          btn.addEventListener("click", () => openEvidence(ce.evidence_key));
          top.append(btn);
        }
        card.append(top, el("p", cleanText(ce.detail || ce.text)));
        riskSec.append(card);
      });
      host.append(riskSec);

    }

    function renderNewsTab(host) {
      const t = state.ticker;
      const news = t.news_status || {};
      const headlines = asList(news.headlines);
      const header = el("div", null, "summary-strip");
      header.append(
        el("strong", t.symbol + " 個股新聞 · " + headlines.length + " 則"),
        el("span", "Finnhub · " + cleanText(news.window_from) + " ～ " + cleanText(news.window_to), "dim")
      );
      host.append(header);
      if (headlines.length === 0) {
        host.append(el("p", "此快照沒有收錄個股新聞。", "dim"));
        return;
      }

      const grid = el("div", null, "news-grid");
      for (const article of headlines) {
        const card = el("article", null, "news-card");
        const body = el("div", null, "news-card-body");
        body.append(el("h3", cleanText(article.headline), "news-title"));
        if (article.summary) body.append(el("p", cleanText(article.summary), "news-summary"));

        const foot = el("div", null, "news-foot");
        const meta = el("div", null, "news-foot-meta");
        meta.append(el("span", cleanText(article.publisher || article.source || "Finnhub"), "news-src-pill"));
        const date = new Date(article.published_at || Number(article.datetime) * 1000);
        if (Number.isFinite(date.getTime())) {
          const time = el("time", ET_STAMP.format(date) + " ET", "dim mono");
          time.dateTime = date.toISOString();
          meta.append(time);
        }
        foot.append(meta);
        try {
          const url = new URL(article.url);
          if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password) {
            const link = el("a", "閱讀原文 ↗", "news-link");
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
      const st = t.structure || {};
      const equity = toNum(account.equity) ?? 100316.13;
      const cash = toNum(account.cash) ?? 78108.29;
      const bp = toNum(account.buying_power) ?? 374615.11;
      const positions = asList(account.positions);

      // Account header
      const acctStrip = el("div", null, "summary-strip");
      const posSummary = positions.length
        ? positions.map(p => p.symbol + " " + fmt0.format(p.quantity) + "股 (" + fmtMoney(p.market_value) + ")").join(" · ")
        : "無持倉";
      acctStrip.append(
        el("span", "總資產 " + fmtMoney(equity) + " · 現金 " + fmtMoney(cash) + " · 購買力 " + fmtMoney(bp), "mono"),
        el("span", "現有持倉：" + posSummary, "dim")
      );
      host.append(acctStrip);

      // Explicit Tier 4 Market Breadth Warning (never locks user)
      const warn = el("div", null, "warn-banner");
      warn.append(
        el("strong", "大盤 Tier 4 偏弱提醒："),
        el("span", "目前僅 " + cleanText(breadth.above_sma50_count) + "/" + cleanText(breadth.total_symbols) + " 檔觀察股站上季線（SPY 低於年線，系統建議新倉上限 0%）。以下模擬器不鎖定試算，實戰若欲試單建議將單筆風險縮小至 0.25%–0.50%。")
      );
      host.append(warn);

      const plan = simPlans[t.symbol];
      const presetRow = el("div", null, "chips-row");
      const presetBtns = el("div", null, "quick-chips");
      presetBtns.append(el("span", "快速風險：", "dim"));
      [0.25, 0.5, 1.0, 1.5].forEach(rp => {
        const b = el("button", rp.toFixed(2).replace(/0$/, "") + "%", "chip-btn mono");
        b.type = "button";
        b.addEventListener("click", () => {
          plan.riskPct = rp;
          riskInp.value = String(rp);
          recalc();
        });
        presetBtns.append(b);
      });
      const resetPlanBtn = el("button", "還原結構價位", "link-btn");
      resetPlanBtn.type = "button";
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
      const riskInp = makeInput("單筆最大虧損 %", "sim-risk-pct", plan.riskPct, "0.1");
      const entryInp = makeInput("買入價 ($)", "sim-entry", plan.entry, "0.1");
      const stopInp = makeInput("停損價 ($)", "sim-stop", plan.stop, "0.1");
      const rInp = makeInput("止盈倍數 (R)", "sim-target-r", plan.targetR, "0.5");
      host.append(formGrid);

      const outGrid = el("div", null, "kpi-grid");
      const noteLine = el("p", "", "dim");
      host.append(outGrid, noteLine);

      function kpi(label, val, cls = "") {
        const box = el("div", null, "kpi-box");
        box.append(el("span", label, "dim"), el("b", val, "mono " + cls));
        return box;
      }

      function recalc() {
        const rPct = toNum(riskInp.value);
        const ent = toNum(entryInp.value);
        const stp = toNum(stopInp.value);
        const tr = toNum(rInp.value);

        if (isNum(rPct) && rPct > 0) plan.riskPct = Math.min(20, rPct);
        if (isNum(ent) && ent > 0) plan.entry = ent;
        if (isNum(stp) && stp > 0) plan.stop = stp;
        if (isNum(tr) && tr > 0) plan.targetR = Math.min(20, tr);

        state.active.add("trade_plan");
        renderBubbles();
        overlayPrimitive.requestRedraw();

        if (!isNum(ent) || !isNum(stp) || !isNum(rPct) || !(ent > stp && stp > 0 && rPct > 0)) {
          outGrid.replaceChildren(
            kpi("建議買入股數", "—"),
            kpi("總投入金額", "—"),
            kpi("佔總資產 %", "—"),
            kpi("最大可能虧損 ($)", "請確認買價 > 停損", "warn"),
            kpi("目標獲利 ($)", "—"),
            kpi("目標止盈價", "—")
          );
          noteLine.textContent = "做多試算需買入價高於停損價。";
          return;
        }

        const riskBudget = equity * (plan.riskPct / 100);
        const perShareRisk = ent - stp;
        const shares = Math.max(0, Math.floor(riskBudget / perShareRisk));
        const totalCost = shares * ent;
        const weightPct = (totalCost / equity) * 100;
        const maxLoss = shares * perShareRisk;
        const targetPrice = ent + plan.targetR * perShareRisk;
        const targetProfit = shares * plan.targetR * perShareRisk;

        outGrid.replaceChildren(
          kpi("建議買入股數", fmt0.format(shares) + " 股", "info"),
          kpi("總投入金額", fmtMoney(totalCost)),
          kpi("佔總資產 %", fmtPct(weightPct, 1), weightPct > 25 ? "warn" : ""),
          kpi("最大可能虧損 ($)", "-" + fmtMoney(maxLoss), "down"),
          kpi("目標獲利 ($)", "+" + fmtMoney(targetProfit), "up"),
          kpi("目標止盈價 (" + plan.targetR.toFixed(1) + "R)", fmtMoney(targetPrice), "up")
        );
        noteLine.textContent = "每股停損距離 $" + fmtPrice(perShareRisk) + "（-" + ((perShareRisk / ent) * 100).toFixed(1) + "%）｜修改上方買價、停損或 R 倍數已即時同步更新左側 TradingView 綠紅盈虧框。";
      }

      [riskInp, entryInp, stopInp, rInp].forEach(inp => inp.addEventListener("input", recalc));
      resetPlanBtn.addEventListener("click", () => {
        const defEntry = isNum(st.entry_price) ? st.entry_price : t.close;
        const defStop = isNum(st.stop_price) && st.stop_price < defEntry ? st.stop_price : Number((defEntry * 0.93).toFixed(2));
        plan.riskPct = 1.0;
        plan.entry = Number(defEntry.toFixed(2));
        plan.stop = Number(defStop.toFixed(2));
        plan.targetR = 3.0;
        riskInp.value = "1";
        entryInp.value = String(plan.entry);
        stopInp.value = String(plan.stop);
        rInp.value = "3";
        recalc();
      });

      recalc();
    }

    function renderSourcesTab(host) {
      const t = state.ticker;
      const news = t.news_status || {};
      const hasNewsSnapshot = news.status === "live_snapshot";
      const tbl = el("table", null, "truth-table");
      const thead = tbl.createTHead().insertRow();
      ["模組項目", "目前狀態", "資料來源與誠實邊界說明"].forEach((h, i) => {
        const th = el("th", h);
        if (i === 0) th.style.width = "26%";
        if (i === 1) th.style.width = "22%";
        thead.append(th);
      });
      const tbody = tbl.createTBody();
      const rows = [
        ["日線／週線 K 線 (D / W)", "真實本機數據", "讀取本機封存日線（截至 " + cleanText(t.cutoff_day || data.cutoff_day) + "，共 " + t.bars.length + " 根日線與真實聚合週線，已做拆股調整）。"],
        ["盤中分鐘／小時線 (1m–3h)", "Demo 互動預覽", "錨定近期真實日線開高低收與波動度決定性生成，供測試 TradingView 縮放與平移，切換時顯示醒目預覽徽章。"],
        ["VCP・AVWAP・籌碼 HVN", "真實因果計算", "依真實日線計算 VCP 收縮弧線、RS 領先藍點、機構錨定 AVWAP 與 60 日 40 階籌碼集中區（POC）。"],
        ["帳戶資產與持倉 (LLY/MA)", "真實唯讀快照", "讀取本機 desktop.sqlite（Alpaca Paper 唯讀帳戶：總資產 $" + fmtPrice(toNum(account.equity)) + "，持倉 LLY 8 股、MA 16 股）。"],
        ["個股新聞", hasNewsSnapshot ? "Finnhub 快照（live_snapshot）" : "暫無快照",
          hasNewsSnapshot ? t.symbol + " 收錄 " + asList(news.headlines).length + " 則。查詢區間 " +
            cleanText(news.window_from) + " ～ " + cleanText(news.window_to) + "，離線開啟時呈現快照。" : "此股票尚無已封存的新聞。"],
        ["回測保留集與下單權限", "0 消耗・純研究", "最終保留區（Holdout >= 2025-12-04 回測保留集）維持 0 消耗；execution_authority = none，絕不自動送單。"]
      ];
      rows.forEach(([col1, col2, col3]) => {
        const tr = tbody.insertRow();
        tr.append(
          el("td", col1),
          el("td", col2, /真實/.test(col2) ? "up" : /預覽|待接線/.test(col2) ? "warn" : "info"),
          el("td", col3, "dim")
        );
      });
      host.append(tbl);
    }

    function renderTabPanel() {
      resetAppliedRuleButton();
      const host = $("tab-panel");
      host.replaceChildren();
      if (state.tab === "rules") renderRulesTab(host);
      else if (state.tab === "ai") renderAiTab(host);
      else if (state.tab === "news") renderNewsTab(host);
      else if (state.tab === "sizing") renderSizingTab(host);
      else renderSourcesTab(host);
    }

    function setupTabs() {
      const bar = $("tab-bar");
      bar.replaceChildren(...TABS.map((tb, idx) => {
        const btn = el("button", tb.label, "tab-btn");
        btn.type = "button";
        btn.id = "tab-" + tb.id;
        btn.dataset.tab = tb.id;
        btn.setAttribute("role", "tab");
        btn.setAttribute("aria-controls", "tab-panel");
        btn.setAttribute("aria-selected", String(state.tab === tb.id));
        btn.tabIndex = state.tab === tb.id ? 0 : -1;
        btn.addEventListener("click", () => setTab(tb.id));
        btn.addEventListener("keydown", e => {
          if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
          e.preventDefault();
          const next = e.key === "ArrowRight" ? (idx + 1) % TABS.length : (idx + TABS.length - 1) % TABS.length;
          setTab(TABS[next].id);
          bar.children[next]?.focus();
        });
        return btn;
      }));
    }

    renderTickers();
    renderTimeframes();
    renderBreadth();
    renderBubbles();
    setupStrategyBar();
    setupCustomPanel();
    setupTabs();
    applyTheme(state.theme);
    renderVerdict();
    renderChartData(true);
    renderTabPanel();
  }

  decompressSnapshot().then(boot).catch(err => {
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

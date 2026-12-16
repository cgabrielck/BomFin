<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bomfin-logo-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/bomfin-logo-light.svg" />
    <img alt="BomFin logo" src="docs/assets/bomfin-logo-light.svg" width="84" height="84" />
  </picture>
</p>

<h1 align="center">BomFin — Institutional-Grade AI Quant Trading Desk</h1>

<p align="center">
  <strong>Evidence-Grounded 4-Agent AI Equity Research · Point-in-Time Anti-Overfit Backtesting · 24/7 Risk-Controlled Paper Auto-Trading</strong>
</p>

<p align="center">
  <img alt="Branch of record: gabriel-dev" src="https://img.shields.io/badge/branch%20of%20record-gabriel--dev-0F172A?style=flat-square" />
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square" />
  <img alt="React 19 + TypeScript" src="https://img.shields.io/badge/React-19%20%2B%20TypeScript-1D4ED8?style=flat-square" />
  <img alt="Execution Mode: Paper Only" src="https://img.shields.io/badge/Execution-Paper%20Only-15803D?style=flat-square" />
  <img alt="UI Languages: EN / ZH-HK" src="https://img.shields.io/badge/Desk%20UI-EN%20%2F%20ZH--HK-475569?style=flat-square" />
</p>

---

## Overview

**BomFin** is an AI-assisted quantitative equity research, scientific backtesting, and 24/7 paper-trading workbench built to bring institutional research rigor and risk discipline to individual US-equity swing traders.

Individual traders routinely run into four structural failure modes:

1. **Chasing late breakouts** without checking top-down market regime, trend structure, or downside risk.
2. **LLM hallucination** when generic chatbots fabricate financial numbers or mix stale, mismatched data across prompts.
3. **Flattering, survivorship-biased backtests** that omit bankrupt/delisted equities, ignore transaction costs and market impact, and overfit parameters through repeated trials.
4. **Overnight gap and crash exposure** when US markets trade while Asia-timezone traders are asleep.

BomFin addresses all four gaps in a single local-first, zero-public-exposure desk spanning three core engines, a 23-hour charting cockpit, an options research plane, and a mobile Telegram control desk.

> [!NOTE]
> **Branch of Record & Repository Navigation**
> - **`gabriel-dev`** is the branch of record containing the complete delivered system described in this README.
> - **`main`**, **`carlos-dev`**, and **`vicky-dev`** are earlier snapshots or per-developer branches.
> - **`legacy-full`** archives the retired Streamlit / FastAPI v0 prototype; its audit reports remain under [`docs/audit/`](docs/audit/) as historical evidence.
> - **Internal Package Path:** While the product and repository are branded **BomFin**, the Python domain package, canonical schema, and frontend workspace retain their original internal identifiers: `services/gabfin/`, `schemas/gabfin-1.0.json`, and `@gabfin/desk-web`.

---

## System Architecture

BomFin enforces strict process, credential, and execution isolation. Research agents have **zero order-placement authority**, backtests run inside an isolated OS subprocess (plus optional WSL2 `seccomp` sandbox), Telegram operates in a separate child process with **zero broker keys**, and the web desk is served exclusively over local TLS or a private Tailscale tailnet.

```mermaid
flowchart TB
    subgraph Clients["Private Client Surfaces (Zero Public Internet Exposure)"]
        Web["React 19 + Vite Desk Web (EN / ZH-HK)"]
        TG["Telegram Mobile Desk (Zero Broker Keys)"]
    end

    subgraph Boundary["Private Transport & Session Boundary"]
        TLS["TLS 127.0.0.1:19443 / Tailscale Tailnet-Only"]
        Auth["One-Time Console Pairing · Origin/CSRF · no-store"]
    end

    subgraph Core["BomFin Core Services (services/gabfin/)"]
        API["FastAPI + WebSocket Gateway (?mode=ro SQLite Reads)"]
        Market["23H Market Coordinator & Massive WS (1m Bars · Pre/RTH/Post/Overnight)"]
        Pillar1["Pillar 1: 4-Agent LangGraph Research (3 Anti-Hallucination Gates)"]
        Pillar2["Pillar 2: PIT Backtest & AI Strategy Studio (Decimal · DSR/PSR · Subprocess)"]
        Pillar3["Pillar 3: 24/7 Swing Auto-Trade Engine (Scorecard · Guard · Sentinel · Journal)"]
    end

    subgraph External["External Market Data & Paper Broker"]
        Feeds["Massive Quotes · Alpaca Tape · FRED Macro · Finnhub News"]
        Broker["Alpaca Paper Broker (Native GTC Stops + Trade Updates WS)"]
    end

    Web --> TLS --> Auth --> API
    TG --> API
    API --> Market
    API --> Pillar1
    API --> Pillar2
    API --> Pillar3
    Market --> Feeds
    Pillar1 -. "Strict Execution Firewall (No Order Authority)" .-x Broker
    Pillar2 -. "Mandatory Audit Gate (Holdout 2025-11-18 Locked)" .-> Pillar3
    Pillar3 --> Broker
```

---

## Workspace Tour & Core Pillars

### 23-Hour Smart Stock Cockpit & Daily Overview

Every session begins with a top-down market read (exposure ceiling, event shield, and Stage 2 / RS ranked Top 3 Battle Plan) before drilling into the **23-Hour Stock Cockpit**:

- **23H Session Coverage:** Real-time and historical US equity charting across `pre-market`, `regular (RTH)`, `post-market`, and `overnight` sessions with explicit session markers and feed freshness indicators.
- **Zero-Look-Ahead Overlays:** Volume Profile (60D/120D POC), Support/Resistance, Moving Averages (SMA 20/50/150/200), Auto-AVWAP, VCP arcs, and Risk/Reward boxes.
- **Built-In Drawing & Sizing Tools:** 12 persistent drawing tools (trendlines, info line, channels, Fibonacci, rectangles) synced to local workspace preferences, alongside a deterministic **Position Sizing** calculator, **Stock News**, **AI Focus & Risks**, and **Plain Checkup** tabs.
- **Full Bilingual & Theme Support:** Instant switching between **English** and **Traditional Chinese (`ZH-HK`)**, Eastern Time (`ET`) and Hong Kong Time (`HKT`), and light/dark themes.

<p align="center">
  <img src="docs/assets/stock-cockpit.png" alt="BomFin 23-Hour Stock Cockpit showing live AAPL quote, overnight session bands, VCP, Auto-AVWAP, Volume Profile POC, and Chief Trader Decision Brief" width="90%" />
</p>

<p align="center">
  <img src="docs/assets/overview.png" alt="BomFin Watchlist Overview and Daily Top 3 Battle Plan" width="90%" />
</p>

---

### Pillar 1 — 4-Agent Evidence-Grounded AI Equity Research

Instead of querying a single unconstrained chatbot, BomFin runs **three isolated specialist agents in parallel** (preventing cross-agent anchoring bias) and feeds their structured outputs into a **Chief Trader** synthesizer via LangGraph, paired with a strictly read-only **Research Assistant** drawer:

- **01 Discovery Agent:** Catalysts, earnings schedules, and headline news.
- **02 Technical Agent:** Stage 2 trend structure, causal VCP contraction tightness, and volume profile.
- **03 Portfolio Agent:** Existing holdings, position sizing headroom, and sector overlap.
- **04 Chief Trader Synthesizer:** Weighs bull vs. bear conflicts, surfaces missing data explicitly as **Data Gaps**, and delivers a concise verdict (including explicit `Avoid` ratings when risk/reward is unfavorable).

#### Three Deterministic Anti-Hallucination Gates

| Gate | Mechanism | Enforcement |
|---|---|---|
| **Gate 01 — Frozen UTC Snapshot** | All 4 agents read the exact same timestamped snapshot of quotes, filings, news, and holdings. | Eliminates split-brain contradictions across agents. |
| **Gate 02 — Zero Mental Math** | All technical indicators, ratios, and risk figures are computed deterministically in Python (`Decimal` / verified math) before LLM interpretation. | Models interpret verified metrics; they never invent calculations. |
| **Gate 03 — Strict Evidence Verification** | Every cited `Evidence ID` is programmatically verified against the frozen snapshot before rendering. | Any ungrounded or broken citation is blocked automatically (`snapshot_reference_broken`). |

All four agents and the Research Assistant operate behind a **hard execution firewall** — they draft plans and answer questions with clickable citations, and hold zero order-placement authority.

<p align="center">
  <img src="docs/assets/research-report.png" alt="BomFin 4-Agent Research Report showing Chief Trader Decision Brief, Bull vs Bear Conflict Resolution, Key Price Levels, and Risk Sizing" width="90%" />
</p>

---

### Pillar 2 — Scientific Point-in-Time Backtesting & AI Strategy Studio

#### Zero-Look-Ahead Financial Math

- **Stage 2 Trend Template (8 Hard Checks):** Price above SMA 50, 150, and 200; rising 200-day slope; at least 30% above the 52-week low; and positive relative strength outperforming SPY.
- **Causal VCP Detection:** Minimum two contracting volatility waves with pivots locked strictly two closes later (`u = p + 2`); strategies evaluate prior-day state only.
- **Institutional Cost Basis & POC:** Auto-AVWAP tracks institutional entry cost; normalized 60D/120D Volume Profile pinpoints the Point of Control.
- **Disciplined Risk Geometry:** Playbook cap enforces `<= 8%` stop / `>= 2R` reward-to-risk; chart defaults tighten further to `+3%` anti-chase limit, `7%` stop, and `3R (+21%)` target.

#### No-Code Visual ↔ YAML AI Strategy Studio

Users can browse trader playbooks, clone built-in strategies, or compose custom universe, entry, exit, and stop rules using visual blocks in real-time **bi-directional sync with YAML DSL** (zero `eval()`). Backtest jobs execute inside an **isolated OS subprocess** (`services/gabfin/backtest_studio/_worker.py`) to keep the desk UI and live stream responsive, with an optional **WSL2 `seccomp` sandbox** for custom code isolation. Completed runs open an interactive tear-sheet modal featuring:

- Equity curve vs. real SPY synchronized with underwater drawdown (`%`, `$`, and `Log` scale) and A/B comparison overlays.
- Clickable monthly returns calendar heatmap synchronized with the equity and drawdown panels.
- Per-rule funnel counts, full trade log, and anti-overfitting audit detail tabs.

<p align="center">
  <img src="docs/assets/backtest-report.png" alt="BomFin Interactive Backtest Report Modal with Equity Curve vs SPY, Underwater Drawdown, Monthly Returns Heatmap, and PSR/DSR Audit" width="90%" />
</p>

<p align="center">
  <img src="docs/assets/strategy-studio.png" alt="BomFin AI Strategy Studio with Visual Rules, YAML Sync, and Holdout-Locked End Date" width="90%" />
</p>

#### Point-in-Time (PIT) Universe, Friction Model & Overfit Guards

- **Unbiased PIT Database:** `35,772` US equities — preserving **`23,241` bankrupt and delisted tickers** — across **`5.25M` unadjusted daily bars**, so each historical date observes only equities that existed on that day.
- **Realistic Retail Friction Model:** Whole-share sizing, `$0.005/share` commission, square-root market impact ($0.5 \cdot \sigma_{20D} \cdot \sqrt{Q / \text{ADV}_{20D}}$), a `2%` daily volume participation cap, and a `-30%` delisting liquidation haircut.
- **Empirical Survivorship-Bias Benchmark (Stage 2 VCP):**

| Metric (Stage 2 VCP) | Legacy 18 Survivors | Unbiased PIT Top 100 (Real Costs) | Impact |
|---|---|---|---|
| **Max Drawdown** | `6.96%` | `17.21%` | `+147%` worse |
| **Profit Factor** | `2.72` | `1.32` | Cut in half |
| **Excess Sharpe** | `0.78` | `0.43` | `-45%` lower |

- **Multiple-Testing & Holdout Guardrails:**
  - **Deflated Sharpe Ratio (DSR) & Probabilistic Sharpe Ratio (PSR):** Quantifies genuine skill probability above zero with a `95%` Sharpe confidence band. For example, an observed Sharpe of `1.45` carries `99.2%` genuine-skill probability on trial `1`, drops to `80.1%` after `10` trials, and falls to `45.4%` after `100` parameter tweaks.
  - **Dual-Locked Sealed Holdout (`2025-11-18`):** Enforced in both the frontend and backend; exceeding `3` holdout peeks flags the strategy and disqualifies it from audited deployment.
  - **Mandatory Live Deployment Gate:** Drafts, `quick` visual previews (`QUICK_PREVIEW_ONLY`), `zero_cost_theoretical` runs, and failed `1.5x` cost-stress runs are strictly locked out of live/paper arming.

---

### Pillar 3 — 24/7 Risk-Controlled Paper Auto-Trading Desk

#### Pre-Market 4-Stage Scan & Zero-Latency Intraday Trigger

Every US trading day before market open (`08:45–09:20 ET`), BomFin runs an idempotent 4-stage pipeline (Top-200 liquidity filter → strategy triggers + zero-cost Layer-0 vetoes → deterministic ranking + dynamic AI quota → audited standby queue). Once regular trading hours (`RTH`) open, trigger execution runs with **zero LLM calls on the intraday hot path**.

Each candidate receives a transparent **0–10 Evidence Quality Scorecard**:
- **`7.0` points** from deterministic quantitative checks (trend & volume structure, risk/reward geometry & strategy evidence, market regime & macro shield, portfolio risk headroom).
- **`3.0` points** from pre-market qualitative AI news/catalyst screening plus deterministic Layer-0 `HARD VETO` filters (earnings blackout, duplicate holdings, CPI/FOMC event windows, SEC/delisting/dilution shocks).

#### Full Operator Control & Account-Level Safety Limits

- **Dual Execution Modes:** `Full Auto` or `Semi-Manual` (one-tap operator approval required before trigger arming).
- **Four Risk Profiles:** `Conservative`, `Balanced` (default: `4.5%` total open risk, max `6` positions), `Aggressive` (`6.0%` open risk, max `8` positions), and `Rules-Only`.
- **Three-State Strategy Switches:** `Off` / `Research-Only` / `Armed` across 6 built-in swing strategies (`rsi2_trend_pullback`, `avwap_bear_trap_swing`, `donchian_trend_atr`, `stage2_vcp_breakout`, `qullamaggie_flag_breakout`, `dual_momentum_rotation`) plus gate-approved custom strategies.
- **Immutable Policy Hard Caps** ([`config/swing-paper-policy.json`](config/swing-paper-policy.json)): Max `1.0%` loss per trade, `4.0%` daily loss, `15.0%` total drawdown, `1.0x` gross leverage (zero margin borrowing), and RTH-only execution.
- **Portfolio Guard & Dual Risk Accounting:** Cross-strategy symbol deduplication, automatic isolation of external manual broker positions, breakeven-aware sector concentration step-down (`2+` un-breakeven positions in the same sector → half-size next entry), and separate accounting of **Principal Risk** vs. **Mark-to-Market Open Profit Giveback**.

#### Three-Layer Protection Shield

1. **Layer 1 — Native Broker GTC Stops & Monotonic Ratchet:** Immediately after an entry fills, BomFin submits a real GTC stop-loss order on Alpaca Paper and synchronizes fills over `AlpacaTradeUpdatesStream`. Stops only ratchet upward (break-even → profit lock) and survive local reboots or Wi-Fi drops.
2. **Layer 2 — `-8%` Overnight Gap Stress & Live Black Swan Sentinel:** Daily stress-testing models an `-8%` overnight sector gap past stops. During live RTH, `BlackSwanSentinel` monitors for `SPY <= -2.5%`, `QQQ <= -3.0%`, single holdings `<= -5.0%` on `3x` volume, or trading halts/delistings — issuing protective limit exits (`1.5%–2.0%`, default `1.75%`) to avoid uncontrolled market-order slippage.
3. **Layer 3 — Event Blackouts & Two-Step Panic Button:** Automatically pauses new entries `2` trading days before major macro releases (CPI/FOMC) and `5` trading days before earnings. A two-step **Panic / Flat All** action cancels all open orders, flattens positions, and locks the desk until explicitly unlocked.

#### Continuous Learning Loop

- **Daily Trade Journal:** Logs every closed US-session trade (`closed_trading_day`, entry/exit, R-multiple, `MAE-R`, `MFE-R`, and rule compliance).
- **AI VETO Counterfactual Tracking:** Tracks vetoed tickers `5`, `10`, and `20` trading days forward to measure whether AI vetoes avoided real losses or missed winners.
- **Off-Hours Review Loop:** A 5th Postmortem AI inspects closed trades individually, paired with a weekend **Weekly Postmortem Review** running strictly off-hours.

<p align="center">
  <img src="docs/assets/auto-trade-console.png" alt="BomFin 24/7 Auto-Trading Console with Open Risk KPIs and Audited Standby Queue" width="88%" />
</p>

---

### Options Research Plane, Telegram Mobile Desk & Zero-Exposure Security

- **Options Research (Read-Only):** Dedicated options workspace inspecting SPY macro event shields, historical checkpoint coverage (`holdout_cutoff=2025-11-18`), and an interactive option payoff & risk-sizing visualizer — strictly read-only with no options execution capability.
- **Telegram Mobile Desk:** Runs in a dedicated isolated child process with **zero broker API keys**. Provides button-driven menus for Pre-Market Radar, `/why <SYMBOL>` 0–10 scorecard explanations, 4-Agent research triggers, strategy switches, two-step Emergency Pause/Flatten, and instant push alerts for fills, stop ratchets, and Black Swan events.
- **Zero-Exposure Security Foundation:** Served over TLS (`127.0.0.1:19443`) inside an encrypted **Tailscale** tailnet (`tailnet only`, Funnel disabled), protected by one-time console device pairing, strict Origin/CSRF checks, `Cache-Control: no-store` on authenticated API responses, and SQLite read-only (`?mode=ro`) query boundaries.

<p align="center">
  <img src="docs/assets/options-research.png" alt="BomFin Options Research Workspace with Event Shield and Payoff Visualizer" width="88%" />
</p>

---

## Repository Layout

> **Path Note:** The backend Python package directory is `services/gabfin/` (installed as package `gabfin` via [`pyproject.toml`](pyproject.toml)).

| Path | Responsibilities |
|---|---|
| `services/gabfin/contracts/` | Canonical Pydantic v2 domain models aligned with [`schemas/gabfin-1.0.json`](schemas/gabfin-1.0.json) |
| `services/gabfin/market/` | 23H `MarketCoordinator`, dynamic WS subscriptions, bar builders, freshness & gap recovery |
| `services/gabfin/analysis/` | Indicator, macro (FRED), and measured capability planes |
| `services/gabfin/indicators/` | Deterministic technical indicators (Stage 2, causal VCP, AVWAP, Volume Profile, RS) |
| `services/gabfin/research/` | 4-Agent LangGraph research harness, frozen UTC snapshots, evidence verifier, model budget ledger, pre-market `trade_gate` |
| `services/gabfin/strategies/` | Built-in swing strategy rules, trader playbooks, and daily copilot scanner |
| `services/gabfin/backtest_studio/` | PIT `Decimal` backtest engine, visual/YAML DSL compiler, DSR/PSR/holdout audit, tear-sheet analytics, subprocess `_worker.py`, WSL2 `seccomp` sandbox |
| `services/gabfin/swing/` | 4-stage universe scanner, 0–10 `scorecard`, `portfolio_guard`, `proposal_store`, `swing_executor`, `premarket_scheduler`, `black_swan_sentinel`, custom strategy gate |
| `services/gabfin/oms/` | Alpaca Paper broker adapter, `AlpacaTradeUpdatesStream`, GTC protective stop management, two-tier account reconciler, durable SQLite OMS ledger |
| `services/gabfin/risk/` | Hard risk policy invariants, 24/7 day-start rollover (`basis.py`), drawdown & exposure controls |
| `services/gabfin/ops/` | Process launcher & secret isolation (`bootstrap.py`), runtime swing config, trade journal & counterfactuals, Telegram bot/UI, health `doctor`, SQLite backup/restore, weekly postmortem |
| `services/gabfin/providers/` | Massive quotes/WS, Alpaca data, FRED macro, Finnhub news, options & symbol catalogs |
| `services/gabfin/storage/` | Parquet market-data tape and SQLite storage utilities |
| `services/gabfin/universe/` | Dynamic equity universe discovery, composition, and budget scheduling |
| `services/gabfin/api/` | FastAPI + WebSocket app, pairing/session auth, CSRF/Origin guards, `/v1/{market,analysis,research,strategies,backtests,swing,account,options,chat}` |
| `apps/desk-web/` | React 19 + TypeScript + Vite desk UI (`cockpit`, `chart`, `research`, `chat`, `strategies`, `swing`, `portfolio`, `options`, `macro`, EN/ZH-HK i18n) |
| `schemas/gabfin-1.0.json` | Canonical JSON Schema used to generate typed TypeScript contracts (`npm run contracts`) |
| `config/` | Paper risk policies (`swing-paper-policy.json`, `paper-policy.json`), provider catalogs, macro/event calendars, research budgets |
| `scripts/` | Operator entry points ([`start-desk.ps1`](scripts/start-desk.ps1), [`setup-local-tailscale.ps1`](scripts/setup-local-tailscale.ps1), [`desk-server.py`](scripts/desk-server.py), contract generator, replay benchmarks) |
| `tests/` | Python domain/provider suites (`tests/gabfin/`, `tests/providers/`) and TLS Playwright browser E2E suites (`tests/e2e/`) |
| `docs/` | Architecture specs ([`docs/superpowers/`](docs/superpowers/)), verification evidence ([`docs/audit/`](docs/audit/)), auto-trading overview ([`docs/247-auto-trading-overview.md`](docs/247-auto-trading-overview.md)), and engineering memory ([`docs/memory/`](docs/memory/)) |

---

## Tech Stack

| Layer | Technologies & Verified Versions |
|---|---|
| **Backend & Domain** | Python `3.12+`, FastAPI `0.165.0`, Pydantic `2.14.4`, Uvicorn `0.54.0`, WebSockets `17.4`, PyArrow `>=17.0.0`, Exchange Calendars `4.13.3`, SQLite (WAL) |
| **AI Research & DSL** | LangGraph `1.2.24`, Jinja2 `3.1.6`, PyYAML `6.0.4`, `jsonschema 4.26.0`, deterministic `Decimal` analytics |
| **Frontend Desk** | Node `24.19.0` / npm `11.17.0`, React `19.3.1`, TypeScript `7.0.2`, Vite `8.3.8`, TanStack React Query `5.108.4`, Lightweight Charts `5.3.0`, Ajv `8.20.0`, `yaml 2.9.1` |
| **Testing & Security** | `pytest`, Playwright `1.65.1` (Microsoft Edge over local TLS), GitHub Actions CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), Tailscale private mesh, WSL2 `seccomp` |

---

## Getting Started

### Prerequisites

- **Python 3.12+**
- **Node.js 24.x & npm 11.x** (tested with Node `24.19.0` / npm `11.17.0`)
- **OpenSSL** (included with Git for Windows) for local self-signed TLS certificates

### 1. Clone the Branch of Record

```bash
git clone -b gabriel-dev https://github.com/cgabrielck/BomFin.git
cd BomFin
```

### 2. Install Python & Frontend Dependencies

Matches the exact CI setup in [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m pip install exchange-calendars==4.13.3
.venv\Scripts\python.exe -m pip install --no-deps -e .
npm ci
```

*(Alternatively, for a lightweight local editable install using extras defined in [`pyproject.toml`](pyproject.toml): `pip install -e ".[web,tape,calendar,research]"`.)*

### 3. Configure Environment Variables

Copy [`.env.example`](.env.example) to `.env` at the repository root and populate only the integrations you intend to use:

```powershell
Copy-Item .env.example .env
```

Key environment rules:
- **Never commit `.env` or real credentials.** All provider and broker keys remain strictly server-side and are never bundled into `apps/desk-web/`.
- Keep `APP_ENV=paper` and `APCA_PAPER=true` (the Alpaca Paper origin is pinned in code).
- Optional integrations (`MASSIVE_*`, `FRED_API_KEY`, `FINNHUB_API_KEY`, `LLM_*`, `TELEGRAM_BOT_TOKEN`) degrade cleanly when omitted without halting core services.

### 4. Run the Local Desk & Operator CLI

Start the full local TLS desk (builds `apps/desk-web/dist`, generates a local TLS certificate under `runtime/tls/` if absent, and prints a one-time console pairing code):

```powershell
.\scripts\start-desk.ps1
```

Or launch directly via the `gabfin` operational CLI (`services/gabfin/__main__.py`):

```powershell
# Serve the local paper desk (supports --offline for no-network verification)
.venv\Scripts\python.exe -m gabfin serve --mode paper --offline --cert runtime/tls/cert.pem --key runtime/tls/key.pem --port 19443

# Inspect local service health (read-only; never activates trading)
.venv\Scripts\python.exe -m gabfin doctor --runtime runtime

# Create / restore a consistent SQLite snapshot (never overwrites existing files)
.venv\Scripts\python.exe -m gabfin backup --database runtime/oms.sqlite --output runtime/oms-backup.sqlite
.venv\Scripts\python.exe -m gabfin restore --source runtime/oms-backup.sqlite --destination runtime/oms-restored.sqlite
```

For frontend-only hot reload during UI development:

```powershell
npm run dev
```

*(For private remote access over a Tailscale tailnet without public Funnel exposure, see [`scripts/setup-local-tailscale.ps1`](scripts/setup-local-tailscale.ps1).)*

---

## Verification & Testing

### Python Domain & Provider Test Suites

```powershell
.venv\Scripts\python.exe -m pytest tests/gabfin tests/providers -q
```

Focused subsystem suites:

```powershell
# Backtest Studio & Strategy Engine
.venv\Scripts\python.exe -m pytest tests/gabfin/backtest_studio tests/gabfin/strategies -q

# 24/7 Swing Auto-Trade, Scorecard, Sentinel & Ops
.venv\Scripts\python.exe -m pytest tests/gabfin/swing tests/gabfin/ops -q
```

### Contract Generation, Typecheck & Production Frontend Build

```powershell
npm run typecheck
npm run build
```

### Browser E2E Tests (Playwright over Local TLS)

Build the frontend first (`npm run build`), then execute Playwright tests against the local TLS fixture server (uses installed Microsoft Edge via `channel: 'msedge'`):

```powershell
npm run build
npx playwright test tests/e2e/s10-desk.spec.ts tests/e2e/chat-drawer.spec.ts tests/e2e/research-ui.spec.ts tests/e2e/candidates-ui.spec.ts
```

Additional feature E2E specs live under `tests/e2e/`, including `strategies-lab.spec.ts`, `swing-auto-desk.spec.ts`, `bilingual_checkup_news.spec.ts`, and `chart-drawings-sessions.spec.ts`.

---

## Key Project Documentation

- **System Architecture & Requirements:** [`docs/superpowers/specs/2026-11-25-gabfin-system-design.md`](docs/superpowers/specs/2026-11-25-gabfin-system-design.md)
- **Unified Upgrade Roadmap:** [`docs/superpowers/plans/2026-12-13-bomfin-unified-upgrade-plan.md`](docs/superpowers/plans/2026-12-13-bomfin-unified-upgrade-plan.md)
- **Backtest Visual Report Plan:** [`docs/superpowers/plans/2026-12-14-backtest-visual-report-4session-plan.md`](docs/superpowers/plans/2026-12-14-backtest-visual-report-4session-plan.md)
- **24/7 Auto-Trading Overview:** [`docs/247-auto-trading-overview.md`](docs/247-auto-trading-overview.md)
- **Verification & Audit Evidence:** [`docs/audit/v1-feature-matrix.md`](docs/audit/v1-feature-matrix.md) · [`docs/audit/security.md`](docs/audit/security.md) · [`docs/audit/2026-12-07-swing-scoreboard-v2.md`](docs/audit/2026-12-07-swing-scoreboard-v2.md)
- **Engineering Execution Checkpoint:** [`docs/memory/execution.md`](docs/memory/execution.md)

---

## Safety & Academic Disclaimer

BomFin is developed as an academic research and software-engineering project (**SEEM 4998 Final Year Project I**). All automated execution paths are restricted to **paper trading (`APCA_PAPER=true`)**, and all AI research agents operate strictly in **read-only** mode with zero order authority. Nothing in this repository constitutes investment, trading, or financial advice.

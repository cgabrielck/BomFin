# GabFin Function Report

Date: 2026-11-27
Scope: the 14 functions you listed, plus the web menu layout.
Status key: **Built** = code exists. **Partial** = some parts exist or are designed. **Planned** = designed only, not built. **Not supported** = the data source does not provide it.

---

## 1. Function List

| No. | Function | What it does | Status |
|---|---|---|---|
| 1 | Real-time quotes | See a stock's live bid, ask, and last trade price. | Partial (skeleton exists) |
| 2 | Order-book depth | See the buy and sell orders at each price level. | Not supported (data source does not provide it) |
| 3 | Full-history bars and volume | View daily or intraday price history, including volume. | Planned |
| 4 | Technical indicators | Compute MACD, RSI, ATR, and Bollinger Bands locally, and show whether there is enough data. | Planned |
| 5 | Macro data | View inflation, jobs, and interest-rate data from official sources, with the data version shown. | Planned |
| 6 | Evidence-based research | Each research conclusion lists supporting evidence, counter-evidence, and admitted data gaps. | Partial (counter-evidence field added to the design) |
| 7 | Candidate pool | The system refreshes a watch list daily and before the market opens, and records why stocks enter or leave. | Partial (schedule defined, not built) |
| 8 | Dynamic stop-loss, position sizing, and risk limits | Compute stop-loss and position size from risk rules, and cap exposure and drawdown. | Planned (needs your approval of the numbers) |
| 9 | Options research | View the options chain and Greeks, and simulate profit and loss under different market moves. Research only, no orders. | Planned |
| 10 | Strategy registry | Each strategy has versioned records. Activating one requires your approval. | Planned |
| 11 | Agent-proposed trade intents | The AI may propose trades only inside the strategy and risk bounds you approved. | Planned |
| 12 | Paper trading | A US$100,000 simulated account covering pre-market, regular, and after-hours sessions, long and short. | Planned (needs broker paper account verified) |
| 13 | Full trade history | Every trade can be traced: data source, evidence, trade intent, and fill. | Planned |
| 14 | Chat assistant | Explains app features and simple market facts only. Cannot place orders, start research, or approve strategies. | Planned (permissions narrowed) |
| 15 | Data integrity labels | Every number shows whether it is stale, delayed, indicative, or has a gap, plus its source. | Partial (label rules defined) |
| 16 | Telegram real-time alerts | Alerts sent over Telegram, each with its source and data age. | Planned (placed in the UI stage) |

Note: the original list had 14 items. Row 1 (real-time quotes) and row 2 (order book) are counted separately, and rows 15 and 16 (integrity labels and Telegram) are listed on their own, so the table has 16 rows.

---

## 2. Web Menu and Layout

### Top status bar (on every page)
- Paper account status
- Connection status
- Data time and delay
- Session: pre-market / regular / after-hours
- Alert bell
- Chat toggle

### Left menu (9 items)

| Menu | Contents |
|---|---|
| Home (Workbench) | Status bar, items needing attention, exposure and P&L, today's opportunities, macro summary, control buttons |
| Market / Chart | Real-time quotes, price chart with indicators, history data, order book marked "not supported" |
| Opportunities | Candidate stocks, reason for entry, source and update time, exit log |
| Research | Supporting evidence, counter-evidence, data gaps, technical conclusion, portfolio advice, invalidation conditions |
| Options | Options chain, Greeks, profit/loss simulation (read-only) |
| Account / Orders | Positions, exposure, drawdown, order status, full trace |
| Strategy Lab | Strategy versions, approval status, backtest reports |
| Logs / Trace | Full record from data to fill |
| System Status | Market connection, subscription count and traffic, executor uniqueness check, schedule history |

### Right chat drawer
- Read-only. Explains features and simple market facts only.
- Cannot place orders, start research, or approve strategies.

### Home control area
- Three separate buttons: pause new orders, cancel open orders, reduce exposure.
- Kept apart from the information area to avoid accidental clicks.

---

## 3. Decisions Still Needed From You

1. Whether to adopt the candidate-pool schedule (overnight full refresh at 06:00 ET, pre-market refresh at 08:00 ET).
2. The concrete stop-loss and position-sizing numbers. These need your approval before they can be enabled.
3. Whether Telegram alerts stay in the UI stage.

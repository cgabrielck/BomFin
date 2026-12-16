# Backtest Studio 機構級視覺化報告 — 系統架構與 4-Session 總控實作計畫

> **定案日期**：2026-12-14
> **總工期控制**：嚴格控制於 **4 個獨立 Session** 完成
> **技能紀律**：每 Session 強制執行 `bomfin-scope-gate` → `docs/agents/workflow.md`（TDD）→ `bomfin-wave-handoff` → `pre-compact-handoff`
> **多模型編制**：Coordinator `antigravity / gemini-4-neon` ＋ `codex / gpt-6.2-sol` ＋ `antigravity / gemini-4-carbon`

## 1. 核心架構與硬工程防呆紅線

1. **零共享紅區改動**：絕不修改 `apps/desk-web/src/app/App.tsx`、`apps/desk-web/src/app/styles.css`、`services/gabfin/api/strategies.py`、`services/gabfin/swing/swing_executor.py`。
2. **零 OMS 匯入與零新依賴**：`services/gabfin/backtest_studio/` 嚴禁匯入 `gabfin.oms`；後端僅用 Python 標準庫、`Decimal`、`numpy`、`pyarrow`（無 `scipy`／`duckdb`）；前端復用既有 `lightweight-charts 5.3.0` 與 `<BomFinChartBadge />`。
3. **單一來源數學對帳鎖**：所有 KPI、每日淨值、水下回撤、年份摘要、月報酬熱力圖皆由同一組 `equity_curve` 與同起點 SPY 序列衍生，單元測試斷言 `∏(1 + monthly[y,m]) - 1 == ytd[y]`、`∏(1 + ytd[y]) - 1 == total_return`、`dd[t] == equity[t]/running_max[t] - 1 <= 0`。
4. **防 `NaN` / `Infinity` / 負毛利誤導**：`0` 交易、`gross_profit <= 0`、`vol == 0` 或樣本 `< 30` 日時，對應比率回傳 `null`；JSON 編碼強制 `allow_nan=False`。
5. **統計專業表達**：`PSR` / `DSR` 當 `>= 0.9995` 前端顯示 `>99.9%`，不印 `100.0%`。
6. **決定性 Bootstrap CI**：Circular Block Bootstrap（`B=500`, `block=10`）固定由 `sha256(snapshot_hash)` 衍生種子。
7. **嚴格因果體制分類**：Bull／Bear／Chop 僅依當日含以前之 SPY 價格與因果均線分桶。
8. **舊工作向後相容**：`report?: BacktestReportV1 | null` 嚴格可選，既有 SQLite 紀錄與 E2E mock 零崩潰。
9. **`lightweight-charts` v5 規範**：使用 `addSeries(LineSeries | AreaSeries, ...)`、同步加 `isSyncingRef` 重入鎖、`Log` 軸僅用於 `equity > 0`、`ResizeObserver`＋`chart.remove()` 完整清理、A/B 抓取配 `AbortController`。
10. **UI 設計紅線**：`strategyStudio.css` 零 UTF-16 BOM、零 CSS 漸層、零 Emoji、字體 `>= 12px`、`tabular-nums`、深淺雙主題、390px 手機零水平溢出、零 `localStorage` 行情快取。

## 2. 凍結 Python 介面與 `BacktestReportV1` JSON 契約

### `services/gabfin/backtest_studio/analytics.py`
```python
def build_backtest_report(
    *,
    baseline: BacktestRunResult,
    audit: AntiOverfittingAudit | Mapping[str, object],
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    corporate_actions: Sequence[CorporateAction] = (),
    eval_start: date,
    eval_end: date,
    initial_capital: D,
    cost_profile_name: str,
    snapshot_hash: str,
    historical_trial_sharpes: Sequence[D] = (),
    benchmark_symbol: str = 'SPY',
    max_trades: int = 500,
) -> dict[str, object]: ...
```

### `services/gabfin/backtest_studio/audit.py`
```python
def run_anti_overfitting_audit_with_baseline(...) -> tuple[AntiOverfittingAudit, BacktestRunResult]: ...
```

### `BacktestReportV1` 頂層鍵值
`schema_version` (`1`), `initial_capital`, `cost_profile`, `eval_start`, `eval_end`, `benchmark_symbol`, `verdict`, `extended_metrics`, `equity_series`, `yearly_summary`, `monthly_returns`, `regime_breakdown`, `trade_analytics`, `trades`, `trades_truncated`.

## 3. 四個 Session 執行清單

- **Session 1（後端數學引擎與 API）**：`analytics.py` + `test_analytics.py` (`codex / gpt-6.2-sol`) ∥ `audit.py` + `jobs.py` + `api/backtests.py` + `test_backtests_api.py` (`antigravity / gemini-4-carbon`) → `pytest tests/gabfin/backtest_studio tests/gabfin/strategies`。
- **Session 2（前端契約、雙面板互動圖與熱力圖）**：`backtestChartPrimitive.ts` + `BacktestEquityChart.tsx` (`codex / gpt-6.2-sol`) ∥ `backtestsClient.ts` + `MonthlyReturnsHeatmap.tsx` + `backtestReportI18n.ts` (`antigravity / gemini-4-carbon`) → `npm run typecheck; npm run build`。
- **Session 3（展開報告視窗、交易／審計分頁與整合）**：`BacktestTradesTab.tsx` + `BacktestAuditDetailTab.tsx` (`antigravity / gemini-4-carbon`) ∥ `BacktestReportModal.tsx` + `StrategyStudio.tsx` + `StrategyLabWorkspace.tsx` + `useBacktestJobs.ts` + `strategyStudio.css` (`codex / gpt-6.2-sol`) → `typecheck`, `build`, CSS BOM/gradient 檢查。
- **Session 4（E2E、跨模型獨立審查、重啟服務與終驗）**：`tests/e2e/strategies-lab.spec.ts` (`codex / gpt-6.2-sol`) ∥ 唯讀獨立審查 (`antigravity / gemini-4-carbon`) → Coordinator 修補、全套回歸、重啟 `GabFinDeskServer`、更新 `docs/memory/*.md` 與 `walkthrough.md`。

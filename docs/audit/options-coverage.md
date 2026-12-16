# SPY 期權歷史報價有限抽樣

2026-12-01 UTC 實際執行；Task6b 全量覆蓋驗收尚未完成。

| 請求日期範圍 | 合約數 | 合約×交易日 | 至少一筆有效盤中bid/ask | REST請求 |
| --- | ---: | ---: | ---: | ---: |
| 2025-03-01–2025-03-31 | 2 | 2 | 2 | 3 |
| 2026-03-01–2026-03-31 | 2 | 2 | 2 | 3 |

執行器：`scripts/options_coverage.py`，各次 `--max-contracts 2`；原始結果 `runtime/options-coverage-{2025,2026}-sample.json`。

兩次均只讀第一頁catalog，且catalog_has_more=true；選中最早到期日的兩張call，深ITM而非ATM。各樣本實際只覆蓋一個交易日，不能代表整個請求月份。每合約只查最後七個日曆日與每session最前十筆quotes；有限樣本缺失率0不具有母體代表性，不能稱2025–2026覆蓋率100%。

沒有證明開盤／收盤時點quote、歷史listing／OI／volume可得性，也未涵蓋put、ATM、其他月份或完整存續期。沒有執行真實策略回放，不能宣稱passes_gate／獲利。

下一步：分頁列舉已到期SPY call/put、按當時SPY價格及7–30 DTE選定ATM候選，逐日核對所需成交時點的bid/ask與當時可見流動性。定義正式回放區間及有界請求／續跑checkpoint，再產生全量缺口報告；未具備歷史OI／volume時需另作明確資料裁定，不得用當日收盤統計回填開盤。

## Session 7 有界實測探測（2026-12-09T08:32:05Z UTC 重測）

- 執行器：`scripts/run_options_coverage_v2.py --start 2025-10-01 --end 2025-11-18 --max-requests 80`
- 輸出檔案：`runtime/options-coverage-v2-summary.json`、`runtime/options-history-checkpoint.sqlite`（可續跑 checkpoint）
- Holdout 防護：`holdout_cutoff=2025-11-18`、`holdout_consumed=false`、`execution_authority=none`
- 資料口徑：`historical_oi_status=unavailable_from_massive_historical_rest`（合約查詢傳入 `as_of=session_day`，開盤前篩選嚴守 T-1 延遲日成交量 + 開／收盤 09:30–09:35 / 15:55–16:00 ET 雙邊報價與 `bid_size`/`ask_size >= 1`、`<=10%` 價差，不用當日 EOD 統計回填，且僅納入 `completed=true` 交易日進入雙軌回放）

| 實測欄位 | 數值（有界 80 請求樣本） |
| --- | --- |
| 請求視窗 | `2025-10-01` – `2025-11-18`（嚴守 `<= 2025-11-18`） |
| 實際 REST 請求數 | `80`（`2025-10-01` 用 `80` 次，因 `request_budget_exhausted` 中止，`completed_sessions=0`；未完成日不送入回放） |
| `session_count` / `contract_session_pairs` | `1` / `26` |
| `eligible_opening_pairs` / `closing_quote_pairs` / `missing_opening_pairs` | `26` / `26` / `0` |
| `v1_exact`（0.5% / RV<30 / 7–30 DTE） | `trades=0`、`fills_count=0`、`missing_quote_days=35`、`strategy_return="0"`、`passes_gate=false` |
| `v2_adaptive_research`（1.0% / 14–45 DTE） | `trades=0`、`fills_count=0`、`missing_quote_days=35`、`strategy_return="0"`、`passes_gate=false` |
| G7 狀態 | `G7_not_passed` |

結論與限制：重測後已確認 Massive 合約清單（帶 `as_of=2025-10-01`）與開／收盤雙邊有效掛量報價可正常取得 `26` 筆合格合約日對，但 `--max-requests 80` 預算於第 1 個交易日即耗盡，`completed_sessions=0`，且因回放引擎嚴格排除未完成交易日，雙軌回放未在缺資料下產生未平倉或虛擬收益（`trades=0`、`fills_count=0`、`missing_quote_days=35`）。現階段僅為「可續跑有界驗證樣本（`completed_bounded_sample`）」，尚未達成完整開發期回放或 `G7` 放行，不得宣稱 `passes_gate` 或策略獲利。後續須以 `run_options_coverage_v2.py` 較高請求預算分批續跑 checkpoint 完成剩餘交易日。

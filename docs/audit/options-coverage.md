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

# GabFin 機構級高可信回測環境與 App 內自助策略工作室（重新檢討與終極架構計畫）

- **日期**：2026-12-09（Rev 2 審查補強定稿）
- **狀態**：`handoff-ready-blueprint`（已完成全數 4 項關鍵決策與 7 項程式碼核對架構補強拍板；本文件為交接給實作 AI 的完整架構與驗收藍圖，**尚未修改任何生產程式碼**，最終保留集維持 0 消耗）
- **已鎖定決策（Owner Confirmed）**：
  1. **資料源（零額外月費・Grouped Daily 高效建庫）**：**不額外付費訂閱 Norgate Data（US$630/年）**，改用現有 **Massive (Polygon) API**——以 **Grouped Daily Bars（`/v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=false`）** 按交易日整市場拉取（5 年僅 ~1,260 次請求，避免逐檔拉 15,000–30,000+ 檔觸發限流），搭配 `tickers?market=stocks&active=true/false`、`composite_figi`/`cik` 實體鍵、`/v3/reference/splits`、`/v3/reference/dividends`、5m 盤中 K 線，以及 **FRED（於 [fred/series.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/fred/series.py) 白名單補登 `DTB3`，並以現有 `SOFR` 對照）** 建構本地 **PIT Security Master**；實作獨立 raw PIT ingestion 模組（不改壞既有 [massive/history.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/massive/history.py) 契約），採「每日動態流動性排名 PIT 宇宙」＋明確的 **退市保守折價政策（Delisting Haircut Policy）** 消滅存活偏差；同時保留可插拔 Data Adapter 介面以備未來選配外部數據。
  2. **App 內自助寫策略順序與安全邊界（架構師拍板）**：**三模式全納入、分層共用引擎**——Phase 2 先落地「Mode 1 宣告式 YAML/JSON DSL 編譯器 ＋ Mode 3 升級版 WSL2 `seccomp` Python 策略沙盒（嚴守不開放 `open`/`openat`，採單一持久 NDJSON stdin/stdout pipe 串流 `<= t` 壓縮快照）」雙底座，Phase 4 前端 Studio 採輕量 **CodeMirror 6**（拒裝臃腫 Monaco Editor）一次交付 **Mode 1（視覺化/YAML）＋ Mode 2（AI 自然語言 → Mode 1 DSL，嚴守四步人工確認護欄）＋ Mode 3（App 內 Python 編輯器）**。
  3. **精度、效能分工與並存隔離（Owner 指定：極致精準）**：第一階段全力打透 **美股日線／波段 ＋ 5m 盤中撮合驗證**；採 **「指標層因果向量化快取（`numpy`/`pandas`/`pyarrow`）＋ 撮合與資金帳本 100% 純 `Decimal`」** 雙層架構，兼顧秒級回測與會計零誤差；所有新模組隔離於獨立命名空間（`services/gabfin/backtest_studio/` ＋ `/v1/backtests/*`），以只讀 adapter 承接既有 6 套策略對比，**零破壞既有 3,401 支測試與線上 `19443` 服務**；不為趕 1m 全市場分鐘線而犧牲精度或撐爆僅剩 `18.64 GB` 的 C 槽。
  4. **多策略比較與四關淘汰賽（Strategy Tournament Funnel）**：新增策略與驗證最佳表現時，嚴禁只比歷史報酬率（防 Data Snooping），統一在同起跑線 PIT 宇宙下執行 **L1 誠信一票否決 → L2 抗過擬合（DSR / 參數高原 / 2×成本） → L3 低相關性多策略互補組合 → L4 單次 Holdout 保險庫** 四關淘汰賽。
- **核心目標（User `/goal`）**：
  1. **最準確、最值得信賴的美股回測環境**——不遷就現有 App 架構的局限，從第一性原理對齊機構級美股回測標準。
  2. **App 內完全自助化（No T3 Code Needed）**——使用者直接在 GabFin Web App 內撰寫自己的策略（無論是視覺化規則、自然語言還是 Python 程式碼），即可一鍵跑回測、自動防前視審計並產出完整驗收報告，不再需要回到 T3 Code 手動改寫後端程式。

---

## 1. 對原計畫的殘酷自我檢討（為什麼之前的方案「不夠準、也不夠用」）

先前計畫傾向「沿用 GabFin 現有 18 檔資料集＋`swing_replay.py`＋補一張 HTML Tearsheet」，這屬於**沉沒成本偏差**。若以「**最準、最可信、使用者在 App 自助寫策略就能跑**」的最高標準檢視，現有系統存在 **6 個結構性致命缺口**：

| 缺口編號 | 現況問題（均有 repo 檔案為證） | 為什麼這會讓回測「失真／不可信」 |
|---|---|---|
| **Gap 1：嚴重存活偏差與選樣偏差** | [api/strategies.py:50,71](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/api/strategies.py#L50-L75) 僅回測 **18 檔事後挑選的 2021–2025 大贏家**（`NVDA, AAPL, MSFT, META, AVGO, LLY, COST...`），**0 檔退市／破產／腰斬過氣龍頭**。 | 在 18 檔已知贏家上跑 VCP／動能策略（`+39.54%`）必然嚴重高估真實期望值；缺少像 `SIVB`、`FRC`、`PTON`、`ZM`、`PYPL`、`ENPH`、`INTC`、`WBA` 及歷史已退市標的，無法證明策略在真實市場不會踩雷。 |
| **Gap 2：無股息、缺雙軌復權記帳** | [api/strategies.py:72](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/api/strategies.py#L72) 僅使用拆股調整價、**不含現金股息**，且未區分「指標用復權價」與「帳本用當時未復權原始價＋拆股事件」。 | 忽略股息會扭曲 `SPY/QQQ/XOM/JPM/UNH` 總報酬與空單股息負債；直接拿拆股調整價算整股股數與每股 `$0.005` 佣金，會讓 10 拆 1 前的歷史交易手續費被錯誤放大 10 倍。 |
| **Gap 3：靜態成本＋日線撮合盲點＋漏算現金無風險利息** | [swing_replay.py:11-18](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/strategies/swing_replay.py#L11-L18) 固定 `spread=10bps / slippage=5bps`，未依流動性（ADV 佔比）動態調整，無 T+1 結算、無空倉國債利息（2022–2025 Fed Funds 達 4–5%），且純日線無法區分盤中停損／突破觸發順序。 | 對低流動性股會低估滑價、對 `SPY` 會高估滑價；高現金比率策略（如 2022 熊市空手）漏算 T-bill 利息會歪曲與 SPY 的超額報酬比較；盤中突破買單與日內停損無法核對真實成交順序。 |
| **Gap 4：缺乏多重檢定與過擬合防線** | 目前僅有 3-fold Walk-Forward 與隨機進場中位數，**沒有實驗次數帳本（Trial Ledger）**、沒有 **Deflated Sharpe Ratio (DSR)**、**PBO（過擬合機率）**、**參數高原測試**與 **Bootstrap 信賴區間**。 | 一旦使用者能在 App 裡反覆修改策略試跑 50–100 次，若無自動化多重檢定懲罰，極容易把純運氣調出來的參數當成聖杯。 |
| **Gap 5：單一自研引擎「自己改自己考卷」風險** | 目前所有結果只依賴自家 Python 迴圈，缺少與第三方權威引擎的交叉對帳機制。 | 任何微小的會計或邊界邏輯錯誤若未經第二套獨立引擎核對，可能長期不被察覺。 |
| **Gap 6：App 內零自助寫策略與回測能力** | [StrategyLabWorkspace.tsx](file:///C:/Users/001/Downloads/GabFin-ai-trade/apps/desk-web/src/features/strategies/StrategyLabWorkspace.tsx) 是唯讀頁面，6 套策略全寫死在 `swing_strategies.py`；[sandbox.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/experiments/sandbox.py) 僅接受靜態預計算訊號（上限 2,000 根、256 KB）。 | 使用者每次想驗證自己的新策略，**被迫回到 T3 Code 改後端 Python 再跑腳本**，完全不符合「在 App 內寫完直接回測」的產品願景。 |

---

## 2. 第一性原理：全球最準、最可信的美股回測系統長什麼樣？

撇開現有程式碼不談，一個真正達到**機構級可信度**且**支援使用者在 App 內自助寫策略**的美股回測平台，必須由 **4 層不可妥協的底座** 構成：

```mermaid
flowchart TD
    U["使用者在 GabFin Web App 寫策略"] --> M1["Mode 1: 視覺化 / YAML DSL (零前視保證)"]
    U --> M2["Mode 2: 自然語言 -> AI 編譯成 DSL 規格"]
    U --> M3["Mode 3: App 內 Python 策略編輯器 (WSL2 seccomp 沙盒)"]

    M1 --> COMP["統一編譯器 & 靜態 AST 前視檢查"]
    M2 --> COMP
    M3 --> COMP

    COMP --> JOB["非同步 Backtest Job Queue (SQLite + Worker)"]
    SM["Layer 1: PIT Security Master (含退市股/歷史成分/拆股/股息/5m盤中驗證)"] --> ENG
    JOB --> ENG["Layer 2: Institutional Dual-Track Decimal 組合回測引擎"]

    ENG --> AUD["Layer 3: 6 道自動防偽與審計引擎 (前視抽驗/DSR/PBO/Bootstrap/壓力測試/Holdout鎖)"]
    ENG -.-> XCHK["外部獨立交叉核對: 一鍵匯出 QuantConnect LEAN Python 腳本"]
    AUD --> UI["Layer 4: 互動式 HTML Tearsheet + Trust Score 體檢卡 (直接顯示於 App)"]
```

---

## 3. 底座技術選型比較（不遷就現狀的誠實評比）

針對「**美股回測準確度天花板**」，全球開源與商業生態只有 3 種真正合格的架構路線：

| 比較維度 | 方案 1：Massive+FRED 自建 PIT Security Master ＋ GabFin 雙軌 `Decimal` 引擎 ＋ LEAN 匯出對帳 *(已選定・$0 額外月費)* | 方案 2：本機自架 QuantConnect LEAN (Docker) 作為 App 後端引擎 | 方案 3：Microsoft Qlib / VectorBT 作為主引擎 |
|---|---|---|---|
| **消滅存活偏差（含退市股＋動態 PIT 宇宙）** | **高（Grade A- / 零額外月費）**：用現有 Massive `active=true/false`＋`composite_figi/cik`＋splits/dividends＋每日動態流動性 Top N 宇宙消滅存活偏差；另保留可插拔 adapter 支援未來選配 Norgate。 | **滿分（Grade A）**：但需額外付費購買/訂閱 QuantConnect 美股數據包。 | **中下**：Qlib 偏因子/ML 訓練，VectorBT 無原生企業行動與證券主檔。 |
| **撮合與會計精度（雙軌復權/股息/流動性滑價/空倉利息）** | **極高**：純 `Decimal` 零浮點誤差、雙軌復權＋現金股息帳本、ADV 流動性衝擊＋T+1 結算＋可選 5m 盤中驗證。 | **極高**：原生支援 `Raw / SplitAdjusted / TotalReturn`、分鐘/秒級與美股期權。 | **不足**：VectorBT 無法精確表達多檔共用現金池、動態移動停損與 T+1 規則。 |
| **App 內自助寫策略（DSL + AI + Python 沙盒）整合難度** | **極佳**：原生整合 GabFin FastAPI + React Studio + 本機已就緒的 WSL2 `seccomp` 沙盒。 | **偏高**：須維護 C#/Pythonnet + Docker 容器生命週期、除錯堆疊複雜、單次回測啟動開銷大。 | **中等**：僅適合研究腳本，缺乏嚴格事件隔離與防前視驗證。 |
| **對你目前本機硬體的適配度** *(實測 C 槽僅剩 18.65 GB、已裝 WSL2 Ubuntu、無 Docker)* | **極佳（~1–2 GB Parquet 空間，免裝 Docker Desktop）**。 | **受硬碟空間卡死**：Docker Desktop + WSL VHDX + LEAN 映像檔與數據至少吃掉 **15–40 GB**，會直接撐爆目前僅剩 18.65 GB 的 C 槽。 | 適合當輕量輔助工具，不宜當唯一權威引擎。 |
| **獨立第三方交叉驗證能力** | **內建「一鍵匯出 LEAN Python 策略檔」**：重要策略可直接丟進 QuantConnect Cloud 交叉核對淨值曲線與交易明細！ | 引擎本身即為 LEAN，但仍缺乏自動化的 DSR / PBO / 單次 Holdout 鎖。 | 無。 |

> **架構裁決**：採用 **方案 1（升級為「雙軌機構級引擎＋PIT Security Master＋App 內三模式自助策略工作室＋一鍵匯出 LEAN 交叉驗證」）**。它同時達成 **與機構級回測一致的數據與撮合精度**、**在現有 Windows + WSL2 環境穩定運作不爆硬碟**、以及 **100% 在 App 內寫策略即跑回測，徹底告別回 T3 Code 寫腳本**。

---

## 4. 四大核心模組詳細設計

### 模組 A：Point-in-Time 美股證券主檔與資料層（消滅存活偏差的核心）

要讓回測真正可信，**資料層必須從「18 檔清單」升級為「分級標示的 Security Master」**：

1. **雙軌價格與企業行動 Schema（Apache Parquet）**：
   - `security_master.parquet`：`perm_id`（永久唯一公司 ID，徹底解決代碼回收與改名如 `FB→META`）、`symbol_history`（起迄日期）、`listing_status`（active / delisted / merged / bankrupt）、`delist_date`、`delist_price`（退市清算價，防止破產股停在最後一根假裝沒虧錢！）。
   - `universe_membership.parquet`：每日 Point-in-Time 成分表（例如 `SP500_PIT`、`NDX100_PIT`、`R1000_PIT`、`US_LIQUID_TOP500`）——在 $t$ 日只能掃描「$t$ 日當天真正在名單裡的股票」。
   - `bars_daily.parquet`：同時保存 **未復權原始價（`raw_o/h/l/c/v`）**、**拆股調整因子（`split_factor`）** 與 **含息總報酬因子（`total_return_factor`）**。
   - `corporate_actions.parquet`：逐筆 `ex_date` 現金股息與拆股比率（含反向合股）。
   - `bars_intraday_5m.parquet`（選配，利用現有 Massive API 按需緩存）：用於針對觸發停損/突破的關鍵交易日做**盤中 5 分鐘真實觸發順序核對**。
   - `risk_free_rate.parquet`：利用現有 FRED API（如 `DTB3` / 3M T-Bill）記錄每日無風險利率，精準計算空倉現金收益與正確的超額 Sharpe（不再假設 `rf=0`）。

2. **資料源實作策略（零額外月費・Grouped Daily 高效建庫 ＋ 獨立模組隔離）**：
   - **主線方案（0 額外費用・Grade A- / 動態流動性 PIT）**：在獨立模組（`services/gabfin/backtest_studio/pit_ingest.py`）實作 raw PIT 採集，**不改壞既有 [massive/history.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/massive/history.py)（鎖定 `adjusted`）與 [massive/reference.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/massive/reference.py)（單檔查詢）契約**：
     1. **按交易日整市場拉取原始價（核心效能設計）**：改用 Massive **Grouped Daily Bars（`/v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=false`）**，**1 次請求取得當日全美股（含當時尚未退市之標的）未復權 OHLCV**；5 年（~1,260 個交易日）僅需 ~1,260 次請求並支援 SQLite checkpoint 斷點續抓，徹底避開逐檔查詢 15,000–30,000+ 檔的限流與數日等待。
     2. **實體主鍵與企業行動對帳**：透過 `/v3/reference/tickers?market=stocks&active=true` 與 **`active=false`** 分頁拉取全量上市＋已退市清單，以 **`composite_figi` / `cik`** 作為 `perm_id` 實體主鍵（防止代碼回收混淆）並記錄 `delisted_utc`；搭配 `/v3/reference/splits` 與 `/v3/reference/dividends` 自建 `as-of-t` 局部復權因子與現金股息事件表，並抽樣對比 Massive `adjusted=true` 做一致性稽核。
     3. **用「當日動態流動性 PIT 宇宙」徹底避開指數成分授權限制**：在每個歷史交易日 $T$，從所有滿足 `first_trade_date <= T <= delist_date` 的普通股（CS/ADRC，排除 OTC/權證）中，依當日以前已收盤的 `20D 平均美元成交額` 與 `股價 >= $5` 動態選出 Top 300 / Top 500 作為可交易宇宙——**這對美股波段／動能策略反而比 S&P 500 更貼近實戰且 100% 保留日後破產退市股**。
     4. **無風險利率與 5m 盤中核對**：於 [fred/series.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/fred/series.py) 白名單正式補登 `DTB3`（3M T-Bill，並以既有 `SOFR` 作為缺失日交叉對照）；對觸發停損/目標同根模糊日，按需透過 Massive 拉取並快取 **5m 盤中 K 線**（設硬磁碟上限）核對真實先後順序。
     5. **退市保守折價政策（Delisting Haircut Policy）與資料品質稽核**：因 Massive API 不提供退市後的破產實際清算回收價，建立明確且透明的清算政策——標記退出狀態（能辨識併購換股者按最後有效價，一般退市／無後續報價者預設於最後可交易日收盤價套用 **保守折價 `-30%`**，並在 Phase 3 壓力測試自動對照 **`-50%` 與 `-100%`（歸零）** 敏感度），每份回測報告均須揭露「受退市股影響的交易筆數與損益占比」。
   - **選配擴充介面（未來可插拔・非必要）**：將資料匯入封裝為 `SecurityMasterSource` Protocol，未來若使用者想買 Norgate Data（US$630/年）取得官方歷史 S&P 500 / Russell 1000 指數成分表，只需新增一支 adapter 即可零改動引擎無縫切換。

---

### 模組 B：機構級雙軌 `Decimal` 組合回測引擎（Engine v2）

在獨立命名空間 **`services/gabfin/backtest_studio/`**（搭配獨立 API `services/gabfin/api/backtests.py`、路由 `/v1/backtests/*`）建置全新組合回測引擎，承襲 [kernel.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/experiments/kernel.py) 與 [swing_replay.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/strategies/swing_replay.py) 的嚴格 `Decimal` 會計基因，並透過只讀 adapter 包裝既有 6 套策略進行「舊 18 檔 vs 新 PIT Top 500」對照，**不更動既有 `swing_replay.py`、`api/strategies.py` 與 `scoreboard-v1` 契約**：

1. **雙層精度與效能分工（秒級運算 × 會計零誤差）**：
   - **橫截面指標與訊號層（因果向量化快取）**：利用既有 `numpy` / `pandas` / `pyarrow` 預計算嚴格 `as-of-t` 因果局部復權指標表（SMA/EMA/ATR/RSI/橫截面 RS 排名/Breadth），使 500 檔 × 1,260 日（~63 萬根 K 線）的指標運算與 1,000 次 Bootstrap 維持在數秒～數十秒級，並受 20 切點 Prefix-Invariance 驗證保護。
   - **撮合與資金帳本層（100% 純 `Decimal`）**：現金、整股股數、佣金、動態流動性滑價、現金股息入帳／空單股息扣款、正／反向拆股、退市折價清算、T+1 結算現金、T-bill 閒置利息與每日淨值曲線，**全數維持純 `Decimal` 精確計算，零浮點誤差**。
2. **雙軌會計（Dual-Track Accounting）**：
   - **訊號與指標計算**：統一使用 `as-of-t` 局部復權價（絕不使用會隨未來事件變動的整段向後預復權價格來產生歷史訊號！）。
   - **成交與現金帳本**：依 `t+1` 當日真實未復權價計算可買整股股數、每股真實佣金；遇到 `ex_date` 自動入帳現金股息（做空則扣股息）；遇到拆股日自動按比率調整持倉股數與停損價；遇到退市日依 Delisting Haircut Policy 強制結算（含破產歸零壓力選項）。
3. **動態流動性成本與撮合模型**：
   - 支援多種成本檔位（`Zero-Cost Theoretical` / `Realistic Retail (Alpaca/IBKR)` / `Conservative Institutional`）。
   - **流動性滑價模型**：$\text{Slippage} = \text{base\_half\_spread} + k \cdot \sigma_{20} \cdot \sqrt{\frac{\text{OrderShares}}{\text{ADV}_{20}}}$，並預設**單日成交量參與上限（預設 ≤ 2% ADV）**，超過則部分成交或拒絕，杜絕「用 100 萬美元無滑價掃光冷門小盤股」的假象。
   - **委託類型支援**：`Market-on-Open (MOO)`、`Limit`、`Stop-Entry`（突破單，含跳空開盤按開盤價成交規則）、`Bracket Stop/Target`（同根 K 線雙觸強制停損優先；若啟用 5m 盤中核對模式，則讀取 5m 序列還原真實先後）。
4. **真實資金與融券規則**：
   - 支援 **T+1 結算現金檢查**（或 Margin 帳戶設定）、**閒置現金每日計息（FRED 3M T-Bill - 50bps）**、**分級空單借券費率**與 **組合層級風險限制**（單一標的上限、單一板塊上限、Market Breadth 漸進曝險上限）。

---

### 模組 C：App 內「三模式自助策略回測工作室」（徹底告別 T3 Code）

全面升級前端 `#strategies`（[StrategyLabWorkspace.tsx](file:///C:/Users/001/Downloads/GabFin-ai-trade/apps/desk-web/src/features/strategies/StrategyLabWorkspace.tsx)），新增 **「Strategy Studio（策略工作室）」** 與 **「Backtest Runs（回測紀錄與審計）」**，讓使用者在瀏覽器內完成「寫策略 → 驗證 → 跑回測 → 看 Tearsheet → 比較版本」全流程：

#### Mode 1：視覺化規則建構器 ＋ 宣告式 YAML/JSON DSL（預設・100% 物理防前視）
使用者透過圖形化積木或直接編輯簡潔的 YAML 規格即可定義策略：
```yaml
strategy_id: my_vcp_avwap_v1
universe: SP500_PIT          # 指向 Point-in-Time 宇宙
timeframe: 1day
regime_filter:
  all:
    - breadth_above_sma50 >= 0.45
    - spy_close > spy_sma200
entry:
  all:
    - close > sma50 and sma50 > sma150 and sma150 > sma200
    - rs_rank_percentile >= 80
    - close > prior_high(20)
    - volume_ratio_50 >= 1.5
    - close > anchored_vwap
    - pct_above_pivot <= 0.03   # JLaw 3% 防追高
ranking:
  by: rs_rank_percentile
  order: desc
sizing:
  risk_per_trade_pct: 1.0
  max_position_pct: 20.0
  max_open_positions: 6
  progressive_exposure: true
exits:
  initial_stop: max(vcp_last_leg_low, entry_price - 1.5 * atr14)
  trailing_stop: close < ema21
  take_profit: nearest_hvn_above
  max_holding_bars: 45
```
- **核心優勢**：DSL 引擎只開放已驗證的因果指標庫（SW-08 全系列 + 標準 TA 指標 + 橫截面排名 `rank()` + 盤勢廣度 + Volume Profile HVN/LVN + 財報避讓窗），**物理上不可能寫出未來函數**，且支援一鍵做 `±20%` 參數高原掃描。

#### Mode 2：App 內建「自然語言 → 策略規格編譯器（AI Strategy Assistant）」
- 使用者直接在 Studio 輸入白話交易構想（甚至貼一段 YouTube/IG 策略筆記），App 呼叫已接通的共用預算 LLM（受 `ModelBudget` 管控），**自動編譯為 Mode 1 的透明 YAML 規格**並附帶白話逐條解釋與風險提醒（例如「你沒寫停損，我幫你補了 2×ATR 硬停損，請確認」）。
- **強制四步安全護欄（嚴禁 AI 越權執行）**：`① AI 產出 YAML ＋ 白話解釋` → `② 嚴格 JSON Schema ＋ 因果指標白名單驗證` → `③ UI 高亮標示由 AI 自動補齊之風控/倉位參數，須由使用者人工審閱微調並明確點擊確認` → `④ 才送入非同步 Backtest Job Queue`；AI 永遠不具備自動跑重度參數掃描或解鎖 Holdout 的權限。

#### Mode 3：App 內建「Python 策略編輯器 ＋ 升級版 WSL2 `seccomp` 沙盒」（進階自由寫程式）
當使用者想寫 DSL 表達不了的複雜邏輯（例如多段狀態機、自訂加碼金字塔、機器學習打分器），可直接切換到 **Code Mode**：
- 前端採用輕量 **CodeMirror 6** 語法高亮編輯器（不引入臃腫的 Monaco Editor，維持 [apps/desk-web/package.json](file:///C:/Users/001/Downloads/GabFin-ai-trade/apps/desk-web/package.json) 輕量化），範本只有清晰簡潔的 `Strategy` 介面：
  ```python
  class MyCustomStrategy:
      def on_bar(self, ctx):
          # ctx 嚴格只暴露 <= t 日的因果資料快照 (bar, indicators, portfolio)
          # 無法存取未來資料、無法存取檔案系統或網路
          ...
  ```
- **安全與防作弊隔離（複用本機已就緒的 WSL2 Ubuntu `seccomp`）**：
  1. **靜態 AST 預檢**：封鎖危險模組（`os/sys/socket/subprocess/open/eval`）並警示常見前視反模式（如 `.shift(-1)`、全樣本 `.max()`）。
  2. **物理級防前視餵數與單一持久管道 IPC**：為維持既有 [isolation.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/experiments/isolation.py) 嚴格的 `libseccomp` 白名單（**不開放 `open` / `openat` syscall**，子行程無法開任何臨時檔、無網路、無子程序），改由父行程透過 **單一持久 stdin/stdout pipe（NDJSON 逐日串流當日 `<= t` 壓縮特徵快照，或父行程預先開啟之匿名只讀/只寫 fd）** 與子行程互動；子行程記憶體內物理上不存在 `t+1` 價格，並於背景 Worker 放寬 payload / 輸出 / RAM（1–2 GB）/ CPU（60–300 秒）上限，同時預設單次上限（例如 `<= 500` 檔 × `1,500` 日）防止跨 Windows↔WSL2 序列化阻塞。
  3. **持久化任務佇列（`backtest_jobs.sqlite`）**：支援非同步執行、即時進度條、取消任務、策略版本歷史（Git-like 不可變快照與 SHA-256 雜湊）與多版本並排比較。

---

### 模組 D：6 道自動化「可信度審計與防偽關卡（Trust & Audit Engine）」

每一筆從 App 跑出來的回測，系統都會**自動執行審計**並產出 **Trust Score（0–100 分＋紅綠燈護欄）** 與 **互動式 HTML Tearsheet（內嵌於 App，亦可單檔下載）**：

1. **自動化前視偏差證明（Automated Prefix-Invariance Audit）**：
   - 自動隨機挑選 20 個歷史日期 $t_k$，將資料集硬截斷於 $t_k$ 重跑策略，驗證 $t_k$ 日產生的訊號與完整跑法 **100% 逐位一致**。
   - **只要有 1 筆不一致 → 直接標記 `FAIL: LOOKAHEAD_LEAKAGE`，禁止該策略進入排行榜或解鎖 Holdout！**
2. **資料誠信與覆蓋標章（Data Provenance Badge）**：
   - 自動標明 `PIT Grade (A/B/C)`、退市股數量、是否含股息、是否計入無風險利率、標的池與總交易筆數（`< 30` 筆直接標示 `INSUFFICIENT_SAMPLE`）。
3. **多重檢定防過擬合檢定（Trial Ledger + DSR + PBO）**：
   - 系統自動記錄該使用者在該資料集上累計跑過多少次策略／參數變體（$N_{\text{trials}}$），自動計算：
     - **Purged & Embargoed Walk-Forward**（多折滾動＋隔離窗 `horizon + embargo`）
     - **Deflated Sharpe Ratio (DSR)**（修正多次試錯後的真實顯著性）
     - **Probability of Backtest Overfitting (PBO / CPCV)**
4. **穩健性與極端壓力測試（Robustness & Stress Suite）**：
   - **1,000 次 Stationary Block Bootstrap**：給出 95% 信賴區間的 Max Drawdown 上界與報酬下界。
   - **成本壓力矩陣**：自動對照 `1× / 2× / 3×` 滑價成本與 `Next-Open vs Next-VWAP` 衰減幅度。
   - **單一標的集中度檢查**：移除貢獻最大的前 1–2 檔股票（如剔除 `NVDA`）後，策略是否依然正期望值？
   - **參數高原穩定度（Mode 1 DSL 自動支援）**：把策略核心數值參數自動微調 `±15% / ±20%`，若績效懸崖式崩潰即亮紅燈 `OVERFIT_CLIFF`。
5. **互動式機構級 Tearsheet（直接渲染在 App 內）**：
   - 對標 `openstatz` / `july-backtester`：權益曲線（對數/線性 vs SPY & 等權基準）、水下回撤圖、月度／年度報酬熱力圖、R-Multiple 與 MAE/MFE 散佈圖、牛／熊／震盪盤勢（Breadth Tier）分桶損益、以及**點擊任一筆歷史交易直接跳轉 K 線圖查看當時進出場點與指標狀態**！
6. **單次封存最終考場（Single-Shot Holdout Vault）**：
   - 所有日常編輯與試跑強制鎖在 **Dev / Validation 區間**（永遠看不到最後 12 個月 Holdout）。
   - 僅當策略通過上述 1–5 項體檢，使用者才能手動點選 **「解鎖單次最終 Holdout 考試」**，且系統永久寫入不可竄改的審計帳本（沿用 GabFin 既有 [audit.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/experiments/audit.py) 與 `G7` 門檻，`execution_authority='none'` 絕不自動下單）。
   - **零額外重型依賴原則**：DSR、PBO 與 Stationary Block Bootstrap 統計檢定統一以既有 `numpy` ＋ Python 標準函式庫 `math.erf` 實作確定性演算法，無須額外安裝重型 `scipy` 或 `duckdb`。

#### 多策略比較與「四關淘汰賽（Strategy Tournament Funnel）」設計（消滅挑選偏差）

為了解決「持續新增策略後，如何科學找出最佳表現而不掉進 Data Snooping 陷阱」，Phase 3 審計引擎與 Phase 4 比較工作台內建 **四關淘汰賽排行榜**：

| 關卡 | 淘汰／評選邏輯 | 為什麼不能省 |
|---|---|---|
| **起跑線對齊** | 所有內建與自訂策略，連同 `SPY 買入持有`、`等權大盤`、`隨機進場` 基準，強制跑在**同一套 PIT 宇宙、同一套成本檔位與同一切分視窗** | 避免不同策略在不同標的池或成本下拿蘋果比橘子 |
| **L1 誠信門檻（一票否決）** | 20 切點 Prefix-Invariance 100% 通過 ＋ 交易數 ≥ 30（或按週期門檻）＋ 剔除貢獻最高前 1–2 檔標的仍為正期望值 ＋ 揭露退市股影響筆數 | 先踢掉偷看未來、樣本過少與靠單一妖股撐場面的假冠軍 |
| **L2 穩健與反過擬合門檻** | Purged Walk-Forward 多折穩定 ＋ 參數微調 `±15% / ±20%` 無斷崖（非 `OVERFIT_CLIFF`）＋ **DSR（依 Trial Ledger 累計次數 $N_{\text{trials}}$ 自動加嚴）** ＋ `2×` 成本與退市 `-50%` 壓力測試維持正值 | 阻止「調參數 100 次硬湊出來的運氣冠軍」晉級 |
| **L3 組合互補性評分（重點）** | 在比較頁直接計算各候選策略的 **日報酬相關係數矩陣**、**牛／熊／震盪盤勢分桶表現**，以及 **2–3 策略等權／波動率加權組合後的 Calmar / Sharpe 提升幅度** | 實戰應尋找「牛市吃波段 ＋ 震盪／熊市防守生息」的低相關組合，而非押注單一策略 |
| **L4 單次 Holdout 考場** | 僅允許通過 L1–L3 且由使用者明確凍結的 Top 1–2 名候選策略解鎖單次最終 Holdout（`2025-12-04`–`2026-12-04`）；通過後才進入 20 天真紙上觀察 | 保護最終樣本外考卷不被重複偷看污染 |

---

## 5. 本機硬體與依賴實測評估（這套終極架構能跑在你電腦嗎？）

根據 2026-12-09 實機量測結果：
- **CPU**：AMD Ryzen 7 7840H（8C / 16T）— 跑 500–1,000 檔美股日線因果向量化指標 ＋ 純 `Decimal` 雙軌帳本 ＋ 1,000 次 Bootstrap 僅需數秒～數十秒。
- **RAM**：15.19 GB — 足夠支撐 S&P 500 / Russell 1000 全日線 + 盤中抽樣核對。
- **GPU**：RTX 4060 Laptop 8 GB VRAM — 未來若擴充 ML 因子模型（LightGBM/PyTorch）本機即可直接跑。
- **WSL2**：`Ubuntu (WSL 2)` **已安裝就緒** — 升級版 `seccomp` Python 策略沙盒可零額外安裝直接落地。
- **現有環境依賴核對**：
  - Python `.venv` 已安裝 `pyarrow`、`pandas`、`numpy`、`yaml`、`fastapi`；**未安裝 `scipy` / `duckdb` / `polars`**（DSR/PBO/Bootstrap 採 `numpy` + `math.erf` 零依賴實作，無須增肥環境）。
  - 前端 [apps/desk-web/package.json](file:///C:/Users/001/Downloads/GabFin-ai-trade/apps/desk-web/package.json) 僅含 `react`、`@tanstack/react-query`、`lightweight-charts`、`ajv`（無程式碼編輯器）；Phase 4 選用輕量 **CodeMirror 6**，避免引入重型 Monaco Editor。
- **唯一硬體警訊**：**C 槽實測僅剩 `18.64 GB`**（且無 D 槽）— **強烈建議不裝 Docker Desktop / 本機 LEAN 容器**，改用輕量 **ZSTD Parquet Security Master（~1–2 GB）＋ WSL2 `seccomp` 沙盒**；若未來要存多年份全市場 1m 分鐘線，再外接 SSD 或騰出 50+ GB 空間。

---

## 6. 分階段實作路線圖（Phase 1 → Phase 5）

| 階段 | 交付里程碑 | 關鍵驗收標準（Acceptance Gate） |
|---|---|---|
| **Phase 1：Massive Grouped Daily PIT Security Master 與雙軌 `Decimal` 引擎 v2** | 於獨立模組 `services/gabfin/backtest_studio/` 利用 Massive **Grouped Daily Bars（`adjusted=false`）** + `tickers (active=true/false)` + `splits` + `dividends` + FRED（白名單補登 `DTB3`，`SOFR` 對照）建立 ZSTD Parquet `security_master` / `corporate_actions` / 動態流動性 `universe_membership` / `risk_free_rate`（保留可插拔 `SecurityMasterSource`）；實作「因果向量化指標 ＋ 100% 純 `Decimal` 雙軌會計」、股息、Delisting Haircut Policy（`-30%` 預設＋`-50%/-100%` 壓力）、ADV 流動性滑價、T+1 與 T-bill 利息。 | 10+ 組獨立手算 `Decimal` 契約測試（涵蓋拆股、除息、空單除息、退市折價／歸零、ADV 滑價上限、同根雙觸止損優先）全過；以只讀 adapter 重跑既有 6 套策略並產出「舊 18 檔 vs 新動態流動性 PIT 宇宙」真相對比；既有 3,401 支測試零回歸。 |
| **Phase 2：策略 DSL 編譯器 ＋ 升級版 WSL2 Python 沙盒 ＋ 非同步任務佇列** | 實作 Mode 1 YAML/JSON 策略 DSL 編譯器（串接 SW-08 全指標＋橫截面 RS 排名＋Breadth＋Volume Profile）；升級 WSL2 `seccomp` 沙盒（**嚴守不開 `open`/`openat`**，採單一持久 NDJSON stdin/stdout pipe 串流 `<= t` 壓縮快照）支援 Mode 3 Python 策略；建立 `backtest_jobs.sqlite` 與獨立 API（`services/gabfin/api/backtests.py`、`/v1/backtests/*`）。 | 安全紅隊測試（試圖讀檔、`openat`、連網、偷看 `t+1`、死迴圈 OOM）100% 攔截；自動化 20 切點 Prefix-Invariance 前視證明測試 100% 通過。 |
| **Phase 3：6 道防偽審計引擎 ＋ 四關策略淘汰賽 ＋ Tearsheet ＋ LEAN 匯出器** | 以 `numpy` + `math.erf` 零重型依賴實作 `Trial Ledger`、Purged Walk-Forward / CPCV、DSR、PBO、1,000× Block Bootstrap、成本與退市折價壓力矩陣、剔除最佳標的檢定、參數高原掃描、**四關策略淘汰賽（含策略相關性矩陣與盤勢分桶組合評估）**、互動式 Tearsheet 產出器與「一鍵匯出 QuantConnect LEAN Python 腳本」。 | 人工植入前視策略與過擬合策略作為負樣本，確認審計引擎能精準抓出 `LOOKAHEAD_LEAKAGE` 與 `OVERFIT_CLIFF`；淘汰賽能計算多策略相關性與組合改善；同一策略匯出 LEAN 與本機引擎對帳誤差在容許值內。 |
| **Phase 4：App 前端「Strategy Studio」全自助工作台** | 升級 `#strategies` 頁面：Mode 1 視覺化／YAML 編輯器、Mode 2 AI 自然語言轉策略（**四步人工確認護欄**）、Mode 3 **CodeMirror 6** Python 編輯器、即時任務進度、版本與淘汰賽排行榜比較（含相關性矩陣）、互動 Tearsheet 圖表、「點交易跳回 K 線圖複盤」與「Holdout 單次考試保險庫」。 | 使用者**完全不開 T3 Code**，在瀏覽器內從零寫出一套新策略（DSL、自然語言、Python 三種路徑各驗一次）→ 一鍵跑完回測 → 查看完整 Tearsheet、Trust Score 與淘汰賽比較；Playwright E2E 全綠。 |
| **Phase 5：選配進階強化（5m 盤中撮合核對 ＋ ML 因子插件）** | 加入按需 Massive 5m 盤中 K 線核對模式（解開日線停損/目標同根觸發模糊性，並設磁碟快取上限），並開放只讀特徵匯出接口供 Qlib / LightGBM 進階研究。 | 針對歷史高波動財報日與跳空日抽樣比對，驗證盤中 5m 撮合與日線保守規則之差異透明揭露且 C 槽用量受控。 |

---

## 7. 給接手實作 AI 的交接紅線與驗收紀律（Handoff Guardrails）

接手建置此藍圖的開發 AI（Codex / Claude / Antigravity 等）必須嚴守以下工程與量化紅線，違者視同驗收失敗：

1. **零前視與零 Holdout 洩漏**：
   - 嚴禁使用未來復權價（整段向後復權）計算歷史訊號，必須以 `as-of-t` 局部復權計算指標、以 `raw` 未復權價與拆股/除息事件記帳。
   - 最終保留區間（`2025-12-04`–`2026-12-04`）預設鎖死不可讀取，僅允許在 UI 明確解鎖「單次最終考試」後消耗一次並永久寫入審計帳本。
2. **純 `Decimal` 會計與 10+ 契約測試先寫後做（TDD）**：
   - 指標層允許因果向量化加速，但**撮合與會計帳本必須 100% 純 `Decimal`**；Phase 1 實作前必須先撰寫獨立手算 `Decimal` 契約測試，覆蓋：正向/反向拆股、多單除息、空單除息扣款、退市保守折價／歸零清算、ADV 2% 上限部分成交、流動性滑價、T+1 資金結算、閒置現金 T-bill 計息、同根雙觸止損優先、5m 盤中先後核對。
3. **沙盒安全紅線（Mode 3 Python 編輯器）**：
   - 嚴禁在主 FastAPI 行程 `exec()` 使用者策略程式；必須透過本機 WSL2 Ubuntu + `libseccomp` 白名單（**嚴格禁止開放 `open`/`openat`**、零網路、零寫檔、零子程序）＋父行程單一持久 NDJSON stdin/stdout pipe 逐日串流只讀 `<= t` 壓縮快照執行，並附帶紅隊安全測試（偷看 `t+1`、讀 `.env`、`openat` 試探、開 socket、無限迴圈 OOM 皆須 100% 攔截）。
4. **執行權限與 AI 編譯雙重物理隔離**：
   - 本 Backtest Studio 所有新 API（`/v1/backtests/*`）與模組（`services/gabfin/backtest_studio/`）不得匯入 `gabfin.oms`、broker adapter 或下單執行器，回傳皆須明確標註 `execution_authority: "none"` 與 `g7_status`。
   - Mode 2 AI 編譯器嚴守「產出 YAML → 白名單驗證 → 高亮自動補齊風控參數並由人工確認 → 提交佇列」四步護欄，禁止 AI 自動觸發重度掃描或消耗 Holdout。
5. **並存隔離與不破壞既有契約**：
   - 嚴禁破壞既有 [massive/history.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/providers/massive/history.py)、[swing_replay.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/strategies/swing_replay.py)、[api/strategies.py](file:///C:/Users/001/Downloads/GabFin-ai-trade/services/gabfin/api/strategies.py) 與封存 `scoreboard-v1`；既有 6 套策略以只讀 adapter 接入新引擎比較，既有測試套件須維持全綠。
6. **磁碟空間與輕量依賴紀律**：
   - 本機 C 槽剩餘空間實測僅 **`18.64 GB`**（無 D 槽），禁止安裝 Docker Desktop、重型 Monaco Editor 或無界下載全市場 1m 資料；Parquet Security Master 應使用 ZSTD 壓縮、按年/月分區、採 Grouped Daily Bars 斷點續抓並限制 5m 盤中快取上限；統計審計採 `numpy` + `math.erf` 零 `scipy` 依賴實作。
7. **防 Data Snooping 淘汰賽與每階段獨立驗收交付**：
   - 策略排行榜禁止僅以歷史總報酬排序，必須強制呈現 L1–L4 四關淘汰賽狀態、Trial Ledger 累計次數 $N_{\text{trials}}$、DSR、退市股影響筆數與策略間日報酬相關性。
   - 每個 Phase 完成必須附上：確定性 `pytest` 通過證據、前視 20 切點 Prefix-Invariance 驗證證據、實跑前後對比報告（例如既有 6 套策略在「舊 18 檔 vs 新 PIT 動態流動性宇宙」的真實績效差異），以及 Phase 4 的 Playwright E2E（驗證不碰 T3 Code 即可在瀏覽器內完成 Mode 1/2/3 寫策略→回測→淘汰賽比較→看 Tearsheet 全流程）。

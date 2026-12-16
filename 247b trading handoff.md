# 已完成改動

> **專案現況基準**：分支 `feat/stream-stability-upgrade`（base HEAD `0c9bb0c6`，混合工作樹，未 commit／未 push）；僅本機 Windows 運行（不遷移 VPS／雲端 VM）；本機服務 `GabFinDeskServer`（`127.0.0.1:19443`，Tailscale Serve 私人 HTTPS `https://desktop-btbr5sc.tail2a3fa4.ts.net/`，Zero Funnel）已驗證上線（PID `23728`、`desk-daemon-err.log` `0 bytes`）。

## 1. Sprint 1 交易底座、持久化設定與交易日誌（已完成並驗證）
- **Alpaca 盤中帳戶擷取修復**（`services/gabfin/oms/alpaca.py`）：`AlpacaPaperBroker.capture_account()` 新增可調 `default_capture_seconds`，持倉盤中改以結構欄位與 `cash` 不變量驗證（容忍盤中 `equity` / `buying_power` mark-to-market 跳價），空倉維持嚴格全欄位校驗。
- **兩級帳戶對帳改造**（`services/gabfin/oms/account.py`）：`AccountReconciler` 新增選填 `allow_external_positions=False`（預設維持嚴格模式）；啟用後，OMS 系統管理標的失配仍嚴格 `fail-closed` 阻擋防 Double Fill，外部手動持倉則計入總權益／曝險並揭露於 `last_external_positions`，不鎖死其他系統策略。
- **24/7 安全跨日風險基準滾動**（`services/gabfin/risk/basis.py`）：新增 `rollover_day_start()`，每個美東交易日盤前或首筆新鮮券商快照自動確立當日 `day_start`，**永不重設盤中基準、永不拉低高水位 `high_water`、絕不自動解鎖 `halted`**。
- **共享多 AI 風格與策略運行設定**（`services/gabfin/ops/swing_config.py`）：原子讀寫 `runtime/swing-runtime-config.json`（修改即時生效、免重啟），內建預設 **`full_auto` ＋ `balanced`（均衡成長）**、4 組 AI 風格預設與 4 套波段策略開關。
- **結構化每日／逐筆交易日誌**（`services/gabfin/ops/trade_journal.py`）：WAL 模式 `runtime/trade-journal.sqlite`，取代原 20 日觀察期，記錄每筆進出場 PnL／R 倍數／出場原因／AI 評分與 `VETO` 攔截追蹤，並提供符合 D016/D018 規範之 `?mode=ro` 唯讀摘要 `read_journal_summary()`。
- **服務停機競態修復**（`scripts/desk-server.py`）：修復 `health_loop` 在 Windows 停服 `CancelledError` 期間與執行緒池競態寫回 `healthy` 的既有缺陷。

## 2. 日線時間戳對齊與共用雷達管線修復（已完成並實機驗證）
- **Massive `02:00Z` 日線日期修復**（`services/gabfin/analysis/chart_market_data.py`、`services/gabfin/api/strategies.py`）：新增 `daily_bar_session_date()` 改以 UTC 日曆日對齊日線（根除 Massive 自 `2026-12-07` 起回傳 `02:00:00Z` 轉美東時區退後一日的問題），Web `/v1/strategies/radar` 與 `/v1/strategies/breadth` 已同步對齊最新已收盤交易日 **`2026-12-10`**。
- **共享並行載入與快取**（`services/gabfin/api/strategies.py`）：將 `radar_universe()`、`load_universe_bars(max_workers=8, ttl_seconds=300)` 與 `compute_live_radar()` 抽升至 `StrategyLab`（後續 Sprint 2 波段掃描器直接共用）；實機 Web `/v1/strategies/radar` 熱快取回應 **`0.073s`**。

## 3. 已通過之自動化測試與實機驗證
- Sprint 1 底座回歸（`tests/gabfin/execution/test_sprint1_foundation.py`、`tests/gabfin/ops/test_swing_config_and_journal.py` 與受影響 `ops`/`execution`/`risk`/`security` 套件）：**`196 passed in 21.67s`**。
- 日線與策略管線回歸（`tests/gabfin/test_chart_market_data.py`、`tests/gabfin/strategies/test_premarket_radar.py`、`tests/gabfin/test_strategies_api.py` 等）：**`86 passed in 23.50s`**（排除 1 筆既有無關 `test_chat_lens` 舊斷言），`git diff --check` exit `0`。

---

# 踩過的坑

1. **Massive 日線時間戳格式突變（`04:00Z/05:00Z` → `02:00:00Z`）**
   - 2026-12-04 前本地 Parquet 日線時間戳為 `04:00Z`/`05:00Z`，但自 `2026-12-07` 起 Massive REST 回傳 `02:00:00Z`。直接轉 `America/New_York`（EST UTC-5）會退回前一天 21:00，導致週一 `12-07` 被當週日丟棄、週四 `12-10` 被誤標為 `12-09`。
   - **已解**：改由 `daily_bar_session_date()` 取 UTC 日曆日對齊 XNYS 交易日（對 `00:00Z/02:00Z/04:00Z/05:00Z` 與收盤 `20:00Z/21:00Z` 皆精準），且已補單元測試鎖死。
2. **Alpaca Paper 盤中 `capture_account()` 跳價誤殺與現存手動持倉**
   - 原實作要求兩次快照 `equity`/`buying_power` 完全相等，持倉期間盤中只要跳動 `$0.01` 即判定快照不穩而中斷。已在 Sprint 1 修復。
   - 目前 Alpaca Paper 帳戶（Equity 約 `$99,740`）仍持有兩筆歷史手動部位（`LLY × 8`、`MA × 16`）。對帳阻擋不可移除（防 Double Fill），**正式掛載波段執行器前須先於 Alpaca Paper 手動平倉 `LLY` / `MA`**，同時已透過兩級對帳防範未來手動持倉鎖死系統。
3. **`risk-basis.sqlite` 跨日 `day_start` 缺漏會導致開盤鎖單**
   - 若跨交易日未建立新 `day_start`，風控會 fail-closed 拒單。Sprint 2 執行器開盤必須呼叫 `rollover_day_start()` 自動滾動（保留 `high_water`、不自動解鎖 `halted`）。
4. **單日虧損 `1%` 門檻過窄（不適用於多標的波段）**
   - 舊 `1%` 是為單一 `SPY` 當沖 ORB 設計；多標的同時持 4–6 檔成長股時，一般震盪日即有 `-1.8% ~ -2.5%` 正常波動。已重估並將預設「均衡成長檔」調整為 **日虧熔斷 `3.0%`（僅暫停新進場，絕不強平健康持倉）**。
5. **REST 行情延遲與 `StrategyLab` 介面缺漏**
   - Massive REST 快照偶發超過 `2s`；Sprint 2 執行器盤中監控與停損保護必須**優先讀本機已穩定的 Massive WebSocket（`InternalMarketServer`）**，REST 僅作備援。
   - `StrategyLab.compute_live_radar()` 需傳入 `$100` 分桶後之 `account_equity`，避免盤中 1 分錢權益波動不斷擊穿 300s 雷達快取。
6. **既有檔案與環境細節**
   - `services/gabfin/api/strategies.py` 沒有 `from __future__ import annotations`，使用型別標註時務必確認匯入（如 `Sequence`）。
   - Windows 停服時 `asyncio.CancelledError` 繼承自 `BaseException` 而非 `Exception`，清理邏輯須注意 `except BaseException:` 與 `finally`。
   - `test_strategies_api.py::test_chat_lens_injects_selected_cards_and_only_read_only_playbook_tools` 屬既有舊斷言失敗（`invalid_arguments` vs `forbidden`），與本次改動無關。

---

# 待辦清單

## 一、24/7 AI 自動交易設計計劃（已拍板規格）

> **核心拍板原則**：跳過單一 `SPY ORB`；**移除 20 日觀察期**改以逐筆／每日交易日誌持續追蹤；**僅本機 Windows 運行**（不遷移雲端／VPS）；預設模式 **`full_auto`** ＋ 預設風格 **`balanced`（均衡成長）**；不干擾既有的 ORB 測試套件（獨立波段政策檔 `config/swing-paper-policy.json`）。

### 1. 系統分層架構（非同步 AI 委員會 ＋ 同步確定性風控與執行）
1. **非同步智慧層**（盤前 08:00 ET／盤中定時／事件觸發）：
   - **大盤 Regime 總開關**（借鏡 Composer.trade）：複用 `breadth.py`（SPY/QQQ 趨勢＋市場廣度）與 `options_events.py`（CPI/FOMC 官方事件護盾），弱勢大盤自動收縮曝險或停開新倉。
   - **量化規則初篩**（借鏡 Trade Ideas Holly AI）：由 `swing_strategies.py` 產生具明確進場價、結構／ATR 停損與 2R 目標之候選，AI 不憑空編造停損。首波策略（依 PIT Top-100 無倖存者偏差驗證）：`rsi2_trend_pullback`、`donchian_trend_atr`、`stage2_vcp_breakout`（並支援選配 `dual_momentum_rotation`）。
   - **AI 多角色委員會**（借鏡 Danelfin/Kavout ＋ TradingAgents）：複用 4 角色 LangGraph（`discovery`/`technical`/`portfolio` → `synthesizer`），擴充 Chief Trader 輸出嚴格 JSON：`verdict`（`APPROVE`/`VETO`/`REDUCE`）、`conviction_score`（`0–100`）、`size_multiplier`（`0.5`/`1.0`）、`earnings_risk_flag` 與白話理由；同日多檔按 **RS 強度 × AI Conviction** 排序分配倉位。
   - 提案持久化於 `runtime/swing-proposals.sqlite`。
2. **模式切換閘門**：支援 `full_auto`（預設：規則＋AI `APPROVE`＋通過風控即自動送單）與 `semi_auto`（人工於 Web 核准送單）即時切換。
3. **同步確定性執行與保護層**（借鏡 TradersPost ＋ QuantConnect LEAN）：
   - `RiskService` ＋ `PortfolioRiskAllocator` 硬閘門 → `OMSEngine` ＋ `AlpacaPaperBroker`（整股下單、冪等保護、本機 Massive WS 優先報價）→ `TradeJournalStore` 落盤＋平倉自動觸發 `postmortem` 復盤。

### 2. 雙層即時切換控制器（持久化於 `runtime/swing-runtime-config.json`）
- **第一層：AI 風格（4 選 1，借鏡 Trade Ideas ＋ Danelfin）**

| AI 風格 | AI 最低分 | 單筆停損風險 | 日虧熔斷（僅停新單） | 高水位總回撤熔斷 | 單股上限 | 最大持倉 | 總槓桿 | 弱勢大盤規則 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `conservative` 穩健防禦 | `>= 80` | `0.50%` | `2.5%` | `8.0%` | `18%` | `5` 檔 | `1.0x` | 立即停開新單 |
| **`balanced` 均衡成長（預設）** | **`>= 70`** | **`0.75%`** | **`3.0%`** | **`10.0%`** | **`20%`** | **`6` 檔** | **`1.0x`** | **自動降半倉** |
| `aggressive` 積極動能 | `>= 60` | `1.00%` | `4.0%` | `15.0%` | `25%` | `8` 檔 | `1.0x` | 維持開倉 |
| `rules_only` 純規則模式 | 跳過 LLM | `0.75%` | `3.0%` | `10.0%` | `20%` | `6` 檔 | `1.0x` | 依規則與廣度 |

- **第二層：多策略複選開關（借鏡 Tickeron ＋ Composer）**：可同時並跑 `rsi2_trend_pullback`（預設開）、`donchian_trend_atr`（預設開）、`stage2_vcp_breakout`（預設開）、`dual_momentum_rotation`（預設關），共用總曝險預算。
- **切換安全原則**：切換風格或啟停策略**僅影響未來新進場**；既有持倉嚴格沿用進場當下綁定的保護引擎直到平倉，絕不產生孤兒單或誤砍健康倉位。

### 3. 三階段持倉保護與移動停利（停損線只上移、絕不下移）
- 定義 `1R = 進場價 - 初始停損價`：
  1. **階段一（獲利 `< +1.5R`）— 初始硬停損**：盤中即時報價 `Bid <= 初始停損` 立即減倉停損。
  2. **階段二（`+1.5R` ~ `< +2.0R`）— 自動保本（Breakeven）**：首次觸及 `+1.5R` 時停損自動上移至 `進場價 + 微小滑價緩衝`，達成零本金風險單。
  3. **階段三（`>= +2.0R`）— 動態移動停利**（可選 `+2R` 先減 `1/3` 或 `100%` 奔跑）：
     - **引擎 A（`EMA10 / EMA21` 收盤確認制，用於 `Stage 2 / VCP`、`Qullamaggie`）**：每日美東收盤前（`15:55 ET`）確認日線 `Close < EMA21`（獲利 `>= +4R` 收緊為 `Close < EMA10`）出場；盤中另掛緊急底線 `max(保本線, EMA21 - 1 × ATR)` 防崩盤。
     - **引擎 B（`Chandelier ATR` 盤中即時制，用於 `Donchian / ATR`）**：追蹤進場後最高價 `Highest_High`，動態維護 `trailing_stop = max(舊停損, Highest_High - 2.5 × ATR(14))`，盤中 `Bid <= trailing_stop` 立即出場。
     - **均值回歸例外（`RSI(2) 趨勢回檔`）**：不走 `+2R` 奔跑，日線收盤 `Close > SMA(5)` 或 `RSI(2) > 70` 即獲利出場。
     - **時間停損（Max Holding Days）**：超過策略上限（如 `RSI(2)` 10 交易日、波段 30–40 交易日）自動平倉釋放資金。

---

## 二、商業產品 Web UI 借鏡

沿用 GabFin 現有 **TradingView Dark / Institutional Light 雙主題、零漸層、`tabular-nums` 等寬數字、無 Emoji 純文字風格**，從五家商業訂閱產品各取核心 UX：

| 商業產品 | 借鏡的招牌 Web UI 模式 | GabFin Web 具體落點 |
|---|---|---|
| **Trade Ideas（Holly AI）** | 即時訊號流 ＋ 頂部 AI 人格／風險切換條 | 頂部四顆純文字 Segmented 按鈕切換 4 種 AI 風格 ＋ 下方即時提案隊列（含策略、停損、2R、AI 分數與執行狀態） |
| **Danelfin / Kavout** | 1–100 可解釋 AI 評分卡 ＋ 多維度拆解 | 每筆提案顯示 `AI 分數 XX/100 · APPROVE/VETO`，點擊展開 4 角色 LangGraph 正反論據與財報排雷結果 |
| **Tickeron（AI Robots）** | 策略機器人卡片 `[ 啟用中 / 已關閉 ]` 開關 | 升級 `StrategyLabWorkspace.tsx`，策略卡新增「投入 24/7 自動交易」即時開關（不影響既有持倉） |
| **Composer.trade** | 大盤 Regime 儀表 ＋ 資金袖口／風險水位條 | 頂部 Regime & 風險預算條：顯示大盤廣度、CPI/FOMC 盾牌、日虧進度（對照 `3.0%`）、高水位回撤（對照 `10.0%`）與持倉槽位（如 `3/6 檔`） |
| **TradersPost** | 執行生命週期監控 ＋ 每筆部位動態保護條 | 升級 `AccountWorkspace.tsx` 與活躍持倉頁：視覺化三階段保護條（硬停損 → 保本線 → EMA21/ATR 移動停利與 `+R` 倍數），以每日交易日誌取代 20 日觀察期 |

---

## 三、具體頁面版面與功能設計

不另建新網站；在既有 `apps/desk-web/src/app/App.tsx` 側邊欄新增 1 個核心分頁 **「AI 自動交易控制台（Auto Trade Desk）」**，並與既有個股頁／策略頁／帳戶頁共享單一事實來源（4 支 REST API：`GET/PUT /v1/swing/config`、`GET /v1/swing/proposals`、`POST /v1/swing/proposals/{id}/decision`、`GET /v1/swing/journal`）。

### 1. 主頁面版面結構
```text
+--------------------------------------------------------------------------------------+
| [ 總控狀態條 ]  狀態: 運行中 (FULL AUTO)  |  大盤環境: RISK-ON (SPY > SMA50/200)       |
|  事件盾牌: 未來 2 日無 CPI/FOMC   |  今日已開倉: 2/6 檔   |  [ 暫停新單 ] [ 立即掃描 ] |
+--------------------------------------------------------------------------------------+
| [ 運行設定區（寫入 swing-runtime-config.json，即時生效）]                              |
|  執行模式:   [ 全自動 (FULL AUTO) ]  [ 半自動確認 (SEMI) ]                              |
|  AI 風格:    [ 穩健防禦 ]  [ 均衡成長 (目前) ]  [ 積極動能 ]  [ 純規則 ]                 |
|  風控水位:   日損益 -0.42% / -3.00% 熔斷   |  回撤 -1.15% / -10.00% 熔斷  | 曝險 48%   |
|  啟用策略:   [ 開啟 ] RSI(2) 回檔   [ 開啟 ] Donchian ATR   [ 開啟 ] Stage 2 VCP       |
+--------------------------------------------------------------------------------------+
| [ 分頁切換 ]   (1) AI 決策隊列 (今日 5)   (2) 活躍持倉與移動停利 (3)   (3) 每日交易日誌  |
+--------------------------------------------------------------------------------------+
| 標的  | 策略來源        | AI 評分 / 裁決      | 進場 / 停損 / 2R    | 建議倉位 | 操作  |
| NVDA  | Stage 2 / VCP   | 86/100  APPROVE    | 138.2 / 131.5 / 151 | 110 股   | 已自動|
| MU    | Donchian ATR    | 74/100  APPROVE    | 104.5 / 98.0 / 117  | 115 股   | [送單]|
| TSLA  | Stage 2 / VCP   | 42/100  VETO       | 252.0 / 238.0 / 280 | --       | AI攔截|
+--------------------------------------------------------------------------------------+
```

### 2. 三大分頁與既有關聯頁整合
1. **分頁 (1) AI 決策隊列（Decision Queue）**：列出今日量化觸發並經 AI 審核的標的，標示 `已自動送單`／`待核准`／`AI 否決 (VETO)`／`風控攔截`；點列展開 4 角色 AI 審核抽屜，附 `[ 開啟個股圖表 ]` 一鍵跳至 `StockDetail.tsx`。
2. **分頁 (2) 活躍持倉與移動停利監控**：區分**系統策略持倉**與**外部手動持倉**；每筆顯示進場價、現價、未實現損益（`$` / `%` / **`+R`**）、已持有天數／上限、**三階段保護條與當前動態停損價**，附 `[ 減倉 50% ]`、`[ 全平 ]`（確認框 → `DeskBridge` 冪等信箱）。
3. **分頁 (3) 每日交易日誌與復盤（Trade Journal）**：頂部績效卡（累計淨損益、勝率、Avg R、Profit Factor、最大回撤、對比 SPY、**AI 審核貢獻度＝被 `VETO` 攔截標的後續漲跌驗證**）＋ 逐日／逐筆時間軸（策略 → AI 評分理由 → 成交價 → 出場原因 → 盤後 AI 自動復盤）。
4. **既有頁面無縫串聯**：
   - `StockDetail.tsx`：有系統持倉或提案時於 K 線疊加進場線與動態移動停損線（不更動零卸載切股與快取架構）。
   - `StrategyLabWorkspace.tsx`：策略卡同步顯示並切換「投入 24/7 自動交易」。
   - `AccountWorkspace.tsx`：共用 `/v1/account`、`/v1/controls`、`/v1/swing/*`，保持全站單一事實來源。

---

## 四、在 Web 上的日常操作流程

1. **平時全自動掛機（`FULL AUTO` ＋ `均衡成長`）**：早上開啟 Web，3 秒檢視頂部狀態條（`運行中`、大盤環境、無對帳異常）；盤中系統自動掃描 → AI 評分排雷 → 送單 Alpaca Paper → 自動維護硬停損／保本／移動停利。
2. **依盤勢 5 秒微調風格**：盤勢劇烈震盪時直接切換 `穩健防禦` 或關閉特定策略（如暫停 `Stage 2 VCP`、只留 `RSI(2)`），設定立即生效且不影響既有持倉保護。
3. **盤後 2 分鐘覆盤**：切至「每日交易日誌」檢視當日成交、移動停利多賺的 R 數、AI `VETO` 避雷統計與每筆平倉自動復盤筆記。
4. **隨時手動介入**：點擊提案進個股圖表確認形態（半自動時可一鍵 `[ 核准送單 ]`）；持倉列可手動 `[ 減倉 50% ]`／`[ 全平 ]`；遇突發大事件按頂部 `[ 暫停新單 ]` 一鍵煞車。

---

## 五、總實作排程與下一步動工順序

- **Sprint 1（已完成）**：交易底座修復（盤中 `capture_account`、兩級對帳、跨日 `rollover_day_start`、`swing_config.py`、`trade_journal.py`）＋ 日線 `02:00Z` 修復與共用雷達管線。
- **Sprint 2（下一步立即動工）：量化掃描 ＋ AI 委員會閘門 ＋ 多標的波段執行器 ＋ `/v1/swing/*` API**
  1. `services/gabfin/strategies/swing_signal_hub.py`：複用 `StrategyLab.load_universe_bars()`，整合 4 套波段策略、`breadth.py` Regime Gate 與 `options_events.py` CPI/FOMC 護盾，產出含結構停損、2R 目標與 RS 排名的候選訊號。
  2. `services/gabfin/research/trade_gate.py`：非同步 4 角色 LangGraph AI 委員會審核閘門，輸出 `verdict`/`conviction_score`/`size_multiplier`/排雷旗標並寫入 `runtime/swing-proposals.sqlite`；另建立波段風控政策 `config/swing-paper-policy.json`。
  3. `services/gabfin/strategies/swing_executor.py` 與 `services/gabfin/ops/swing_setup.py`：實作多標的 `swing_executor_factory`（`InstrumentDirectory` 動態標的、`RiskService` ＋ `PortfolioRiskAllocator`、本機 Massive WS 優先報價＋REST 備援、三階段硬停損／+1.5R 保本／+2R `EMA10/EMA21` 與 `Chandelier ATR` 移動停利／`RSI(2)` 出場／最大持有日、`rollover_day_start()`、`full_auto`/`semi_auto` 熱切換與 `TradeJournalStore` 落盤）。
  4. `services/gabfin/api/swing.py`（掛載至 FastAPI `app.py`）：實作認證與 CSRF 保護之 `GET/PUT /v1/swing/config`、`GET /v1/swing/proposals`、`POST /v1/swing/proposals/{id}/decision`、`GET /v1/swing/journal`。
  5. 完整 TDD 測試（多標的並發、AI `VETO`、重複下單防護、部分成交、三階段移動停利、跨日滾動、API 權限與狀態切換）。
- **Sprint 3（接續 Sprint 2）：Web「AI 自動交易控制台」UI 上線 ＋ 本機 24/7 Alpaca Paper 實盤閉環**
  1. 前端建置 `apps/desk-web/src/features/swing/`（總控狀態條、模式／風格／策略熱切換、3 大分頁：AI 決策隊列／活躍持倉與三階段保護條／每日交易日誌與 AI VETO 統計）並串接 `StockDetail.tsx`、`StrategyLabWorkspace.tsx`、`AccountWorkspace.tsx`（含繁英雙語、`tsc --noEmit`、`vite build` 與 Playwright E2E）。
  2. 用戶於 Alpaca Paper 手動平倉既有 `LLY` / `MA`。
  3. 透過 `scripts/setup-local-tailscale.ps1 -Apply` 掛載 `-ExecutorFactory "gabfin.ops.swing_setup:swing_executor_factory"` 正式啟用本機 24/7 自動交易閉環並完成實機聯調驗證（含 Windows 電源不休眠與重啟自癒確認）。

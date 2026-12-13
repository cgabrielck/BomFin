# BomFin 24/7 自動交易與策略工作室 — 統一工程升級藍圖（v1.0 鎖定版）

> **定案日期**：2026-12-13\
> **適用專案**：`C:\Users\001\Downloads\GabFin-ai-trade`（分支 `feat/stream-stability-upgrade`，基準 `HEAD 0c9bb0c6`）\
> **目標定位**：自用優先、機構級扁平操作台（美股日線波段 Swing Trading ＋ 月度防禦輪動）。對外商業化與多用戶功能明確排除於本輪範圍外。\
> **適用對象**：Codex / Antigravity / Cursor / OpenCode 接手開發之單一真相來源（Single Source of Truth）。

---

## 1. 覆蓋舊決定清單（Supersedes — 務必先讀）

本藍圖正式覆蓋先前交接文件（`247 auto trading.md`、`handoff-backtest.md`）中以下 5 項衝突設定，接手 Agent 請一律以本表為準：

| 編號 | 舊文件紀錄 | 本藍圖最終拍板（權威規格） | 連帶影響與必做事項 |
| :--- | :--- | :--- | :--- |
| **S1** | `247 auto trading.md`：板塊風險僅純顯示最高板塊佔比，無倉位調整 | 維持**永不硬擋單**（`sector_hard_cap_enabled=false`），升級為 **隔夜跳空壓力警示板 ＋ 保本位階梯降倉規則**（同板塊第 1–2 檔標準倉；第 3 檔起自動半倉，除非舊倉 GTC 停損已推至保本位以上）。 | 嚴守舊規：**UI 禁止出現 `1.0x / 0.5x` 及內部代號（如 `Plan B`）**，統一以白話顯示 `買入 · 標準倉` / `買入 · 半倉`（副標 `同板塊集中降倉`）。 |
| **S2** | `247 auto trading.md`：6 套內建＋自訂策略開關「常駐展開」 | `AutoTradeDesk` 改為 **單行摺疊策略列**（顯示已啟用數與摘要，點擊展開明細），把首屏空間留給 4 欄 KPI 與預規劃隊列。 | 實作 Wave 2 時須同步更新 `tests/e2e/swing-auto-desk.spec.ts` 對應斷言。 |
| **S3** | `services/gabfin/swing/backtest_gate.py` 與 `services/gabfin/backtest_studio/` 雙軌並行 | **策略工作室全面歸口 `services/gabfin/backtest_studio/`（Phase 2–4）**。嚴禁在 `swing/backtest_gate.py` 重造第二套 DSL 編譯器或防過擬合引擎。 | `swing/` 僅作只讀消費端，讀取過審策略進入 Canary 半倉／正式交易；`backtest_studio` 嚴守 **零匯入 `gabfin.oms`** 紅線。 |
| **S4** | 原規劃獨立盤中影子撮合引擎（Shadow Mode） | **正式砍除獨立盤中影子撮合引擎**。策略通過審計後直接進入 **Canary 迷你真倉爬坡**（首 5 筆實單自動 `0.25x–0.5x` 倉位，核對真實滑點後升格標準倉）。 | 節省雙套撮合維護成本，避免模擬與實盤分叉。 |
| **S5** | 曾討論在 UI 顯示 `0 Token` 或每日 Token 用量 | **UI 全面隱藏 Token 技術細節**。掃描按鈕統一命名為 `純量化快掃` 與 `完整盤前掃描`。 | 後端仍保留分層漏斗與同日快取控成本，但不暴露於前端畫面。 |

---

## 2. 專案現場硬紅線（不可違反）

1. **Windows PowerShell 5.1 環境**：
   - 指令分隔一律用 `;`，**禁止使用 `&&` 或 `||`**。
   - Python 測試固定使用 `.\.venv\Scripts\python.exe`，執行前設定 `$env:PYTHONPATH = 'services'`。
   - `.venv` 無 `scipy` 與 `duckdb`，統計審計須用 `numpy` ＋ Python 標準庫（如 `math.erf`）零依賴實作。
   - Playwright 全套回歸必加 `$env:CI = '1'`（30s timeout 防止全站掃描偶發逾時）。
2. **Git 與共享檔案鎖（防止多 Agent 踩踏）**：
   - 未獲 Owner 明確要求前，**嚴禁執行 `git commit` 或 `git push`**。
   - 單一寫入鎖定檔（不可同時由兩個並行 Agent 修改）：`apps/desk-web/src/app/App.tsx`、`apps/desk-web/src/app/styles.css`、`services/gabfin/api/strategies.py`、`services/gabfin/swing/swing_executor.py`。
   - 允許安全並行組合：**Wave 3（`services/gabfin/backtest_studio/`）** 與 **Wave 1/2（`swing/` 或 `features/swing/`）** 檔案零重疊。
3. **SQLite 唯讀與 API 安全紅線**：
   - 跨程序唯讀 GET（`swing-oms.sqlite`、`swing-proposals.sqlite`、`trade-journal.sqlite`、`desktop.sqlite`）一律遵守 **D016/D018**：`?mode=ro` ＋ `busy_timeout=5000` ＋ `query_only=ON`，嚴禁 `immutable=1`。
   - 帶 query string 的唯讀 GET 必須經 `gabfin.api.analysis._guarded_query`。
   - `secure-market.spec.ts` 紅線：`localStorage` / `sessionStorage` 嚴禁寫入任何認證或行情快取；全站 `TimezoneContext` 僅允許儲存 `'America/New_York' | 'Asia/Hong_Kong'`。
4. **Massive 行情與日線日期防呆**：
   - 單／雙訂閱限 **1 條 WebSocket 連線**（50/100 訂閱參數、120/240 GiB/30 天）。所有新功能必須復用本機 `InternalMarketServer`，**嚴禁另開第二條 WebSocket**。
   - Massive 自 `2026-12-07` 起日線回傳 `02:00:00Z`，日線／週線必須繼續沿用 `daily_bar_session_date()` 以 UTC 日曆日對齊；全站 `ET / HKT` 切換只作用於分鐘／小時線與時間戳顯示，**絕不影響美東交易日歸戶（`closed_trading_day`）**。
5. **GabFin 扁平機構風 UI 規範**：
   - 嚴格支援深／淺雙主題（沿用 `styles.css` CSS 變數）、繁中／英文雙語、390px 手機零水平溢出。
   - `styles.css` 嚴禁 UTF-16 BOM（`CSS_BOM=False`）、零 CSS 漸層（`GRADIENTS=0`）、零 Emoji。
   - 嚴格 5 級字階：`22px`（主標／核心 KPI）/ `16px`（區塊標）/ `14px`（正文／主數值）/ `13px`（表身／按鈕）/ `12px`（標籤／副標），全站不得出現 `< 12px` 字體，數字統一 `tabular-nums`。

---

## 3. 分波次工程排期與檔案白名單（Wave 0 → Wave 4）

### Wave 0｜開工前止血與基線對齊（不動業務程式碼）
- **背景**：目前 `feat/stream-stability-upgrade` 上同時疊加「前端零卸載快取＋去黃標」、「Backtest Studio Phase 1」、「24/7 Swing Sprint 2」三批未提交改動；且 Alpaca Paper 帳戶因手動 `LLY × 8` 與策略 `LLY × 2` 合併為 10 股，導致 `controls_connected=false`。
- **任務清單**：
  1. 與 Owner 確認整理工作樹（分批原子化 commit 或建立本地安全備份 tag），確保後續每個 Wave 可獨立回滾。
  2. 與 Owner 確認在 Alpaca Paper 處理歷史手動部位（`LLY × 8`、`MA × 16`），使券商持倉與 `runtime/swing-oms.sqlite` 一致。
- **驗收門檻**：`git status` 清晰可控；重啟 `GabFinDeskServer` 後驗證 `controls_connected=true`、`mismatches=[]`。

---

### Wave 1｜自動交易底座收尾、風控校準與分層 AI 漏斗（後端優先）
- **納入項目**：`B2-2`（收尾）、`B2-3`、`B2-1`、`B1-1`、`B1-2`、`B1-3`
- **檔案寫入白名單**：
  - `services/gabfin/ops/swing_config.py`
  - `services/gabfin/swing/portfolio_guard.py`
  - `services/gabfin/swing/universe_engine.py`
  - `services/gabfin/swing/scorecard.py`
  - `services/gabfin/swing/swing_executor.py`
  - `services/gabfin/research/trade_gate.py`
  - `services/gabfin/api/swing.py`
  - `tests/gabfin/swing/*`、`tests/gabfin/ops/*`
- **明確不碰（Out of Scope）**：`services/gabfin/backtest_studio/*`、`services/gabfin/oms/account.py`（Sprint 1 已完成兩級對帳核心，毋須重寫）、前端 `apps/desk-web/*`。
- **詳細規格**：
  1. **B2-2 外部手動持倉真隔離收尾**：在 `api/swing.py`（`post_scan` 的 `held_syms`）與 `swing_executor.py`（`entries()` 去重檢查）將 `external_positions` / `last_external_positions` 併入禁止重複開倉黑名單，杜絕策略與手動倉撞股。
  2. **B2-3 資金與風險口徑校準**：
     - `/v1/swing/status` 與 `/v1/swing/positions` 補齊帳戶總權益（`equity`）與可用買力（`buying_power`）。
     - 持倉與組合風險拆分為兩個獨立欄位：**本金風險（`principal_risk_usd` = `max(0, (entry - stop) * qty)`）** 與 **淨值／浮盈回吐風險（`mtm_risk_usd` = `max(0, (last - stop) * qty)`）**，確保推上保本位後本金風險歸零，且頂部 KPI 合計與下方持倉明細嚴格一致。
     - 回傳完整風格雙門檻（`min_score_10` 標準倉門檻與 `reduce_floor_10` 半倉門檻）以及「當前風格回撤上限 vs 系統硬天花板 15%」。
  3. **B2-1 板塊集中風控與 4 級停損優先權**：
     - 計算最高集中板塊若隔夜跳空 `-8%`（可設定）之估計穿價額外虧損金額與佔總權益比，供前端「隔夜跳空壓力警示板」顯示。
     - **保本位階梯規則**：同板塊第 1–2 檔標準倉；第 3 檔起自動降半倉（`size_reason = "sector_concentration_stepdown"`），若該板塊既有持倉之生效 GTC 停損已 `>= entry_price`（保本位），則不計入未保本佔額並解鎖標準倉。
     - **4 級停損優先權鎖死**：
       - P1 帳戶級硬熔斷（單日虧損 / 高水位回撤 / `FLAT`）＞
       - P2 進場前倉位裁決（絕不篡改策略停損價，只縮減股數）＞
       - P3 持倉中唯一 GTC 硬停損（只升不跌：`effective_gtc = max(old_gtc, initial_stop, trailing_stop)`）＞
       - P4 盤中 RTH 硬停損 vs 收市條件出場／最大持有天數（誰先觸發跟誰走）。
  4. **B1 統一三態策略狀態機 ＋ 三層 LLM 排雷漏斗**：
     - `runtime/swing-runtime-config.json` 策略狀態改為三態（向後相容舊布林讀取）：`off`（停用）/ `research_only`（僅掃描，0 Token，絕不落單）/ `armed`（投入自動交易）。
     - 盤前排雷升級三層漏斗：`Tier 0 純量化硬篩（全市場 Top 200 → 前 8–12 檔，0 Token）` → `Tier 1 輕量模型快速排雷（僅近 7 日新聞標題與公告，致命利空直接 HARD VETO）` → `Tier 2 高階推理模型 ＋ Top 2–3 條最相關 Playbook RAG 裁決（僅通過排雷前 3–5 檔）`。
     - 新增**同日結果快取（Memoization）**：同美東交易日若個股新聞集未變，重掃直接復用當日 AI 評分。
     - 修正手動掃描支援 `mode: "quant_only" | "full_premarket"`，回傳時間戳一律使用標準 ISO-8601 UTC。
- **驗收指令（PowerShell 5.1）**：
  ```powershell
  $env:PYTHONPATH = 'services'; .\.venv\Scripts\python.exe -m pytest tests/gabfin/swing tests/gabfin/ops tests/gabfin/execution -q; git diff --check
  ```
  重啟服務並執行 `gabfin doctor --runtime runtime`，確認 `controls_connected=true`、`entry_ready=true`、`desk-daemon-err.log` 為 `0 bytes`。

---

### Wave 2｜主控台 V3 漸進改版與全站頂欄 `ET / HKT` 時區切換
- **納入項目**：`B3-1`、`B3-2`、`B3-3`、`B3-4`、`B3-5`、全站頂欄時區切換
- **檔案寫入白名單**：
  - `apps/desk-web/src/app/TimezoneContext.tsx`（新建，比照 `ThemeContext.tsx`）
  - `apps/desk-web/src/app/App.tsx`、`apps/desk-web/src/app/styles.css`
  - `apps/desk-web/src/shared/time/formatters.ts`（新建統一時間格式化工具）
  - `apps/desk-web/src/features/chart/SwingChartCanvas.tsx`
  - `apps/desk-web/src/features/swing/AutoTradeDesk.tsx`、`apps/desk-web/src/features/swing/demo-data.ts`
  - `apps/desk-web/src/shared/transport/swing.ts`、`apps/desk-web/src/shared/i18n/{zh-TW,en}.ts`
  - `tests/e2e/swing-auto-desk.spec.ts`、`tests/e2e/secure-market.spec.ts`
- **明確不碰（Out of Scope）**：任何後端 Python 檔、`apps/desk-web/src/features/strategies/StrategyLabWorkspace.tsx`（留待 Wave 3）。
- **詳細規格**：
  1. **全站頂欄 `ET / HKT` 切換**：
     - `TimezoneContext` 狀態值限定 `'America/New_York' | 'Asia/Hong_Kong'`，僅使用瀏覽器原生 `Intl.DateTimeFormat` 自動處理美股冬夏令（禁止寫死 `+12/+13h`）。
     - 按鈕置於 `.top-controls`（語言制與主題制旁），沿用 `.topbar-compact-btn`。
     - `SwingChartCanvas.tsx` 僅對分鐘／小時線（`1m`–`4hour`）套用 `localization.timeFormatter` 與 `timeScale.tickMarkFormatter`；日線／週線維持交易日日期。**必須嚴格保留既有的 `useLayoutEffect` 建圖與填值順序，禁止破壞切股零卸載防閃影。**
  2. **`AutoTradeDesk` V3 升級**：
     - 4 欄首屏 KPI（總權益與可用買力、組合止損風險拆示本金 vs 淨值、隔夜跳空壓力警示板、24/7 執行脈搏）。
     - 策略列收斂為單行摺疊摘要，展開後顯示三態切換（停用／僅掃描／自動交易）。
     - 掃描按鈕命名 `純量化快掃` / `完整盤前掃描`（零 Token 字眼）；買賣裁決欄完全隱藏內部代號。
     - 新增 460px 右側 `/why` 證據抽屜（5 維評分細項、價位階梯 SVG、倉位公式明細）與鍵盤操作（`↑`/`↓`/`Enter`/`X`）。
     - 嚴守 5 級字階（`22/16/14/13/12px`）、深淺雙主題配色與 390px 手機佈局。
- **驗收指令（PowerShell 5.1）**：
  ```powershell
  npm.cmd run typecheck; npm.cmd run build; $env:CI = '1'; npx.cmd playwright test tests/e2e/swing-auto-desk.spec.ts tests/e2e/secure-market.spec.ts tests/e2e/chart.spec.ts; git diff --check
  ```
  並核對 `styles.css` 無 UTF-16 BOM 與零 CSS 漸層。

---

### Wave 3｜AI 策略工作室（與 `backtest_studio` Phase 2–4 合流）
- **納入項目**：`B4-1`（架構歸口）、`B4-2`、`B4-3`、`B4-4`（Canary 爬坡）、`B5-3`（提早納入之 5 大類 OHLCV 指標）
- **檔案寫入白名單**：
  - `services/gabfin/backtest_studio/*`（Phase 2 `eval_start`、`dsl.py`、`indicators_cache.py`、Phase 3 防偽審計、Phase 4 API）
  - `services/gabfin/api/backtests.py`
  - `services/gabfin/swing/custom_strategies.py`（僅作只讀消費端橋接＋Canary 計數）
  - `apps/desk-web/src/features/strategies/*`（將自訂策略編輯從 `AutoTradeDesk` 搬入 `#strategies`）
  - `tests/gabfin/backtest_studio/*`
- **明確不碰（Out of Scope）**：`services/gabfin/oms/*`（嚴格維持 `backtest_studio` 零 OMS 匯入紅線）。
- **詳細規格**：
  1. **7 模組分層策略編輯器（4 核心必填 ＋ 3 可摺疊進階覆寫）**：
     - 核心 1：選股範圍（Guards）與同日多股衝突排序（如按 `rs_percentile` / `volume_ratio_50`）。
     - 核心 2：進場觸發（Triggers）。
     - 核心 3：硬停損（強制 `0.5–5.0x ATR`）＋ 可選獲利達 `X R` 自動推保本／分批止盈。
     - 核心 4：條件出場（`exits.any`）與最大持有日數。
     - 進階 5–7（預設繼承全域）：單策略併發上限、執行追價上限（防開盤跳空追高）、Freqtrade 式保護（單股止蝕冷卻期 ＋ 連蝕自動降級回僅掃描）。
  2. **安全 DSL 擴充（零 `eval()`）**：
     - 新增 3 個通用原語：**倍數偏離**（`close <= ema21 * 1.05`）、**時間偏移**（`close > high[1]`）、**視窗持續性**（連續 $N$ 日符合或過去 $M$ 日至少發生 $K$ 次），並允許在進階 YAML 定義局部衍生變數。
  3. **5 大類純日線 OHLCV 指標庫（按需 Lazy Evaluation，零額外 API 費用）**：
     - 趨勢與均線：`MACD`（快慢線／柱）、`ADX / +DI / -DI`、`SuperTrend`、`ema8`、`ema50`、`sma10`、`sma20`。
     - 動能與震盪：`rsi14`、`stoch_k`、`stoch_d`、`roc`、`williams_r`。
     - 波動率與通道：`bb_upper/mid/lower/width`、`keltner_upper/lower`、`atr_pct`、`adr_pct`、`pct_from_52w_high`。
     - 成交量與資金流：`obv`、`mfi`、`cmf`、`dollar_volume_20`。
     - 市場與相對強弱：`spy_sma50`、`qqq_close`、`qqq_sma50`、`rs_percentile`（0–99）。
     - UI 必須按上述 5 組摺疊顯示；若同類震盪指標超過 2 個顯示多重共線輕提示。
  4. **防過度擬合 4 條硬規（接入 PIT `backtest_studio`）**：
     - **物理隔離盲測區**：保留 `2025-12-04`–`2026-12-04`（`holdout_cutoff = 2025-11-18`）為終審考卷，記錄查閱次數（`> 3` 次亮紅燈失效警告）。
     - **最小交易筆數門檻**：4 年回測不足最小獨立成交筆數（預設 `>= 40–50` 筆，依週期調整）不准過關；編輯器即時顯示每條條件篩除筆數。
     - **抗極端與參數高原壓測**：單股淨利佔比 `<= 50%`、抽走表現最佳 10%–20% 標的壓測、核心數字超參數 `±15%` 鄰域微調穩健度檢查、20 切點 Prefix-Invariance ＋ 遞迴指標暖機期（`eval_start` 歸零起算）。
     - **AI 診斷護欄（復用左側 `ChatDrawer`，按需觸發）**：僅准提出結構性修改（加濾網／換均線／調出場），**禁止 AI 輸出奇怪小數點擦邊刷分**；遇引擎不支援需求必須誠實拒絕而非硬湊。
  5. **Canary 迷你真倉上線通道**：
     - 生命週期：`草稿 → PIT 回測審計通過 → Canary 半倉（首 5 筆實單 0.25x–0.5x） → 正式標準倉`。
  6. **嵌入式輕量教學**：首次可摺疊 3 步引導條 ＋ 底部即時中文白話翻譯欄 ＋ 內建策略「以此為藍本自訂」一鍵衍生。
- **驗收指令（PowerShell 5.1）**：
  ```powershell
  $env:PYTHONPATH = 'services'; .\.venv\Scripts\python.exe -m pytest tests/gabfin/backtest_studio tests/gabfin/strategies -q -p no:randomly -p no:cacheprovider; npm.cmd run typecheck; npm.cmd run build
  ```

---

### Wave 4｜P2 進階防護與覆盤（待 Wave 1–3 實盤穩定後啟動）
- **B5-1 持倉黑天鵝哨兵（雙重驗證 ＋ 保護限價自動斬倉）**：
  - 僅監控**已持有倉位 ＋ `SPY`/`QQQ`**，強制復用本機 `InternalMarketServer`（**零新增 WebSocket**）。
  - 宏觀突發崩盤（`SPY`/`QQQ` 盤中急挫超門檻）：純規則觸發撤銷所有未成交買單，依設定對未保本倉位減半或全平。
  - 個股硬利空（破產、退市、會計師辭職、折價增發）：須滿足「SEC 8-K／多源電訊確認」**且**「實時股價急挫／異常放量」雙重驗證，自動送出**保護性限價單（Marketable Limit，現價下浮 1.5%–2.0%）**，絕不用無底線市價單。
  - 個股停牌（T1 Halt）：鎖定該股、撤銷掛單並推 Telegram 高優警報，復牌首分鐘走保護限價上限或人工確認。
  - 開盤大幅跳空穿過停損：開盤首 1–3 分鐘濾除首秒亂價後以保護限價止損。
- **B5-2 週度 AI 交易覆盤日記**：按需或每週覆盤已平倉 `trade-journal.sqlite`（MAE/MFE、紀律偏離、反事實對照），零盤中資源佔用。

---

## 4. 明確排除清單（Out of Scope — 嚴禁擅自擴張）

1. 獨立盤中影子撮合引擎（已由 Canary 半倉取代）
2. 對外商業化、多租戶權限、訂閱與金流系統
3. 日內當沖（Day Trade）、期權自動下單、做空與槓桿（維持 `gross_leverage = 1.0`）
4. 盤中由 LLM 即時看分鐘 K 線下單
5. 需額外付費數據源之指標（財報基本面明細、期權 IV Rank、暗池流向）

---

## 5. 下一手 Agent 啟動指令（可直接複製）

> 請先使用 `bomfin-scope-gate` 技能，依序閱讀 `AGENTS.md`、`docs/memory/tasks.md`、`docs/memory/execution.md` 與 `docs/superpowers/plans/2026-12-13-bomfin-unified-upgrade-plan.md`。先檢查 `git status` 與 `LLY` 持倉失配現況，只針對 **Wave 0 / Wave 1** 輸出「開工確認卡」，等我回覆 `GO` 再修改任何程式碼。

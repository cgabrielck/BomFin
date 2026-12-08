# 子計畫 3：半自動 AI 副駕駛前端體驗（自由選指標、策略實驗室與名師視角）

- **隸屬總計劃**：[2026-12-07-swing-copilot-master-plan.md](./2026-12-07-swing-copilot-master-plan.md)
- **涵蓋工單**：`SW-11`、`SW-12`、`SW-13`、`SW-14`
- **日期**：2026-12-07
- **狀態**：`plan-ready`

---

## 1. 使用者理想體驗（對齊已確認偏好）

使用者明確選擇 **「先 A（半自動 AI 副駕駛）＋ 日線波段為主」**，並期待最後達成：
1. **看圖自由選指標**：不用懂複雜參數，就能一鍵套用「JLaw Stage-2 / VCP 指標組」或其他流派組合，也可以逐項勾選/取消個別技術指標。
2. **選策略有憑有據**：在介面上看到所有可選策略的白話介紹、適用行情、初學者風險等級，以及由 GabFin 回測引擎跑出來的**同一標準歷史成績單**，清楚知道哪些策略通過 G7、哪些只是研究觀察。
3. **AI 用名師框架幫你把關**：點開任何一檔美股，可以請 AI 套用「JLaw VCP 檢核清單」或「Qullamaggie 突破檢核」，逐條檢查這支股票現在符不符合買點、停損該設哪裡、有沒有紅旗風險。
4. **半自動安全下單草稿**：系統每日掃描出候選名單並算好停損價與建議股數，生成**人工確認草稿（Draft Trade Plan）**——使用者看得懂、點確認才交給模擬盤執行器；絕不會在沒搞清楚狀況前亂下單。

---

## 2. 功能模組拆解

### 模組 1：圖表「指標套組」與自由組合（`SW-11`）
- **涉及範圍**：
  - 後端分析平面：`services/gabfin/analysis/plane.py`（開放 `SW-08` 新增指標的查詢參數與輸出）
  - 前端圖表：`apps/desk-web/src/features/chart/IndicatorOverlay.tsx`、`indicator-lines.ts`、`chart-port.ts`、`ChartPanel.tsx`
- **設計重點**：
  - 延續 2026-12-07 完成的**無漸層雙主題券商設計系統**（深色預設 / 機構淺色、14px 正文、12px 下限、數值等寬 `tabular-nums`）。
  - 在 `IndicatorOverlay` 頂部新增「**指標預設套組（Presets）**」快選膠囊：
    - `JLaw 波段組`：`EMA10` + `EMA21` + `SMA50` + `SMA150` + `SMA200` + `量能均線(50)` + `RS vs SPY` 副圖
    - `經典趨勢組`：`Donchian 20` + `SMA200` + `ATR14` 副圖
    - `均值回歸組`：`Bollinger 20,2` + `SMA200` + `RSI` 副圖
    - `自訂`：使用者自由勾選任意主圖疊線與副圖窗格（偏好自動存入 `localStorage`）。
  - 當選取 `JLaw 波段組` 時，在圖表上方以簡潔徽章顯示當前個股的 **Stage 2 條件通過數（例如 `Stage 2: 7/8`）** 與 **VCP 壓縮狀態**。

### 模組 2：全新「策略與回測實驗室（Strategy Lab）」頁面（`SW-12`）
- **導航位置**：於桌面左側邊欄與 hash 路由（`#strategies`）新增「**策略實驗室**」分頁（與首頁、個股、研究、帳戶、期權並列）。
- **後端唯讀 API（新增安全端點，僅讀已驗證回測封存與設定，不碰 broker）**：
  - `GET /v1/strategies/catalog`：回傳所有策略中繼資料（繁中名稱、流派來源、白話玩法、適合盤勢、風險等級、所需指標組、G7 狀態、最新 Walk-Forward 記分板摘要）。
  - `GET /v1/strategies/{strategy_id}/report`：回傳完整分段績效（牛/熊/震盪年份拆解、vs SPY、交易筆數、最大回撤、已知限制警語）。
  - `POST /v1/strategies/preferences`（需配對 session + CSRF）：儲存使用者在「半自動副駕駛每日掃描」中**想啟用的策略清單**與**預設指標套組**（此偏好僅控制研究掃描與看板排序，**絕不**等同於自動下單批准！）。
- **前端介面呈現（專為初學者設計）**：
  - **頂部篩選列**：依「全部 / 已過 G7 候選 / 穩健防禦 / 進取波段」篩選。
  - **統一回測比較表（靈感取自 `Alorse BACKTEST.md`，但嚴格遵守美股防作弊標準）**：一覽所有策略在相同美股考卷下的年化報酬、最大回撤、勝率、盈虧比、對比 SPY 表現與 G7 徽章。
  - **策略詳情抽屜 / 展開卡**：
    - 「白話解釋這個策略怎麼賺錢、什麼時候會虧錢」
    - 「對應知識來源」（可直接點擊查看由 Sub-Plan 1 整理的 JLaw / Minervini / Qullamaggie 筆記摘要與來源影片）
    - 明顯的「**啟用於每日副駕駛掃描**」切換開關（若策略未過 G7，清楚標註「僅供研究學習，不可啟用自動執行」）。

### 模組 3：名師 Playbook 視角接入「AI 研究中心」與「Chat 助手」（`SW-13`）
- **涉及範圍**：
  - 後端研究：`services/gabfin/research/{roles,nodes,service,chat,wiki}.py`
  - 前端：`apps/desk-web/src/features/research/ResearchCenter.tsx`、`apps/desk-web/src/features/chat/ChatDrawer.tsx`
- **功能設計**：
  - 在發起 AI 研究或使用 `ChatDrawer` 時，新增可選的「**分析視角（Playbook Lens）**」下拉選單：
    - `綜合標準分析`（原有三角色流程）
    - `JLaw / Minervini VCP 檢核視角`（從 `WikiStore` 載入 `playbook:jlaw-vcp-v1`）
    - `Qullamaggie 動能突破視角`
    - `穩健防禦視角`
  - **防杜撰約束（維持 GabFin 既有硬護欄）**：
    - AI 只能根據真實凍結快照（`SnapshotTools` 計算出的真實均線、RS、成交量、ATR、財報/宏觀資料）逐條回答「符合 / 不符合 / 缺少資料」，禁止憑空捏造股價或圖形。
    - 報告底部清楚列出引用的 Playbook 版本與影片出處。

### 模組 4：每日半自動副駕駛流程（首頁升級 ＋ 交易計畫草稿）
- **在首頁（`HomePage.tsx` / `CandidateWorkspace.tsx`）整合「今日波段掃描」**：
  - 根據使用者在「策略實驗室」勾選的策略，對觀察名單執行離線日線掃描，依符合度排序顯示（例如：`NVDA — 符合 JLaw Stage-2 VCP 候選，距突破點 1.8%`）。
  - 點擊任一候選股 → 進入個股頁自動套用該策略指標組 → 一鍵啟動「名師視角 AI 深度檢查」→ 如滿意，點「**產出交易計畫草稿**」（計算進場區間、硬停損位、依帳戶淨值 1% 風險上限反推建議股數、潛在盈虧比）。
- **草稿與模擬盤執行邊界（對接 `SW-14`）**：
  - Phase D 階段草稿一律維持 `status: "draft"`（複用 `ChatService` 既有的 `draft_trade_plan` 契約），**零自動送單**。
  - 等 Phase E（美股開市通過 G2 ＋ Paper Executor 啟動）後，再於獨立確認彈窗提供「由本人確認送出模擬單（Alpaca Paper）」按鈕，落實完整的「先 A（半自動）」工作流。

---

## 3. 驗證與品質把關

1. **契約同步**：若新增 API 欄位或策略端點，依專案規範更新 `schemas/gabfin-1.0.json` 並執行 `npm run contracts`（不得手改 `generated.ts`）。
2. **視覺與可用性驗收**：
   - 維持零漸層、深淺雙主題、14px 正文 / 12px 下限、桌面 (`1440×900` / `1024×768`) 與窄屏 (`390×844`) 零橫向溢位。
   - 新增 Playwright E2E 測試覆蓋：指標套組切換、策略實驗室回測表載入、G7 未通過策略鎖定警語、名師視角研究發起與交易草稿顯示。
3. **權限與安全測試**：
   - 驗證 `POST /v1/strategies/preferences` 缺 session/CSRF 一律 401/403，且任何偏好修改都無法賦予 `execution_authority`。

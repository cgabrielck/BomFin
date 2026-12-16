# GabFin 24/7 AI 波段自動交易 — 接手交接文件（Handoff）

> 建立日期：2026-12-12\
> 適用對象：新開啟之 T3 Code / Codex / Antigravity 對話接續開發與維運

---

## 1. 目前環境與現場快照

- **Repository Root**：`C:\Users\001\Downloads\GabFin-ai-trade`（Windows PowerShell 5.1，指令分隔用 `;`，勿用 `&&`）
- **Git 狀態**：分支 `feat/stream-stability-upgrade`，HEAD `0c9bb0c6`（工作樹含多批未提交變更；**未獲 owner 明確要求前不得 commit／push**）
- **Python 環境**：`.\.venv\Scripts\python.exe`（執行測試須設 `$env:PYTHONPATH = 'services'`）
- **本機常駐服務**：`GabFinDeskServer` 監聽 `127.0.0.1:19443`（**PID `34000`**），經 Tailscale Serve 提供私人 HTTPS `https://desktop-btbr5sc.tail2a3fa4.ts.net/`（`tailnet only`，Zero Funnel）
- **服務狀態**：
  - Web 前端與 API：`GET /` `200 OK`、已配對 `/v1/account` 與 `/v1/swing/proposals` `200 OK`（`Cache-Control: no-store`）、`runtime/logs/desk-daemon-err.log` **`0` bytes**
  - Telegram Bot：`@Buy_sell_cgabrielck_bot` 隔離子程序 `ready`
  - **唯一待解決阻擋（`controls_connected=false`）**：詳見下方第 4 節 `LLY` 持倉失配

---

## 2. 已拍板設計規格（Owner Confirmed — 請勿重新推翻）

1. **策略範圍**：僅保留原本 **6 套內建波段策略**（`rsi2_trend_pullback`、`avwap_bear_trap_swing`、`donchian_trend_atr` 預設開啟；`stage2_vcp_breakout`、`qullamaggie_flag_breakout`、`dual_momentum_rotation` 預設關閉）＋ 通過 `InternalBacktestGate`（5 項純 `Decimal` 因果回測）之用戶自訂策略。**不新增額外日內策略**。
2. **去重與板塊風險**：
   - **硬規則**：跨策略同標的去重（同一股票同時只允許一個策略持倉／開單）。
   - **取消單一板塊硬擋單**（`sector_hard_cap_enabled=false`）：Web 與 Telegram 僅純顯示最高板塊佔比（如 `Tech/Semi 2 檔 · 32.40%`），永不擋單。
   - **硬規則**：組合總止損風險（Total Open Risk）上限受當前風格約束（`balanced` 預設 `4.50%`）。
3. **四段式全市場掃描 ＋ 盤前 AI 排雷**：
   - Stage 1 流動性前 200 檔全掃（`close >= $10`, `ADV20 >= $50M`）→ Stage 2 策略命中＋零成本 Layer-0（已持有、5 日內財報黑窗、CPI/FOMC 護盾）→ Stage 3 客觀排序與動態配額 `K = min(12, max(6, remaining_slots * 3))` 盤前質性排雷 → Stage 4 盤中零 LLM 延遲觸價執行。
4. **0–10 分項證據評分卡 ＋ 白話裁決**：
   - `7.0` 純客觀量化（A–D）＋ `3.0` AI 盤前排雷與 `HARD VETO`（E）。
   - 介面禁止出現 `1.0x / 0.5x` 術語，統一以白話顯示（`買入 · 標準倉`、`買入 · 半倉`、`已持有 · 略過`、`臨近財報 · 暫避`、`不買入 · 重大利空`）及具體美元投入與最大止損金額。
5. **券商保護與緊急鎖定**：
   - 每筆策略成交自動掛上 Alpaca 原生 GTC 保護停損單（`oms_protective_orders`）；保護邏輯僅於**正常盤（RTH）**觸發。
   - `Panic / Flat All` 須二步輸入 `FLAT` 確認並鎖定 `DISARMED`（寫入 `runtime/swing-panic-lock.json`），解鎖須輸入 `UNLOCK`。
6. **UI／文案規範**：
   - 執行模式命名：**`全自動交易`** / **`半人工操作`**（禁用 `SEMI 確認`）。
   - 自動交易控制台標題前掛上 45° 倒角幾何 **`BR`** 圖示；原本 6 套內建＋過 Gate 自訂策略開關**常駐展開**。
   - 嚴守 GabFin 扁平設計系統：**無 CSS 漸層**、`styles.css` **無 UTF-16 BOM**、**全字體 `>= 12px`**、**統一無襯線 `tabular-nums`**、零 Emoji、繁中／英文雙語、深／淺主題、390px 手機無水平溢出。

---

## 3. 已完成模組與檔案清單（已驗證）

### 後端與執行器（Python）
- **政策、設定與日誌**：
  - `config/swing-paper-policy.json`（硬天花板 `1% / 4% / 15% / 1.0x`、僅限 RTH）
  - `services/gabfin/ops/swing_config.py`（共用設定檔 `runtime/swing-runtime-config.json`）
  - `services/gabfin/ops/trade_journal.py`（美東交易日 `closed_trading_day`、`mae_r`/`mfe_r`、`journal_counterfactuals`）
- **波段核心引擎（`services/gabfin/swing/`）**：
  - `portfolio_guard.py`（跨策略同標的去重、純顯示板塊佔比、Total Open Risk）
  - `universe_engine.py`（四段式掃描、動態配額 `K`、總經事件護盾）
  - `scorecard.py`（0–10 五區塊證據評分卡＋白話裁決＋具體美元部位）
  - `proposal_store.py`（`runtime/swing-proposals.sqlite`、`?mode=ro` 唯讀查詢、半人工核准與事件軌）
  - `backtest_gate.py`（5 項純 `Decimal` 因果回測 Gate、1.5x 成本壓測、前綴不變性）
  - `custom_strategies.py`（零 `eval()` YAML 編譯器、`runtime/custom-strategies.sqlite`、未過 Gate 硬鎖）
  - `swing_executor.py`（RTH 保護、GTC 停損維護、零 LLM 進場、2 步 `FLAT`、`DeskBridge`/`DeskService` 同步）
- **AI 排雷、OMS、API 與 Telegram**：
  - `services/gabfin/research/trade_gate.py`（盤前／盤後質性排雷＋致命新聞確定性規則）
  - `services/gabfin/oms/{alpaca,store,account,desk,engine,worker}.py`（`AlpacaTradeUpdatesStream`、GTC 保護單表與對帳、60s 解耦輪詢、L1/L2/L3 容錯）
  - `services/gabfin/ops/swing_setup.py`（零參數工廠 `gabfin.ops.swing_setup:swing_executor_factory`）
  - `services/gabfin/api/swing.py`（已掛載於 `services/gabfin/api/app.py`；含 Massive 批量即時成交價補齊）
  - `services/gabfin/ops/{telegram_ui,telegram_bot}.py`（`半人工操作`、`/why <SYMBOL>`、最高板塊與總止損風險）

### Web 前端（React / TypeScript）
- `apps/desk-web/src/shared/transport/swing.ts`（`/v1/swing/*` API 封裝＋CSRF）
- `apps/desk-web/src/features/swing/AutoTradeDesk.tsx`（主控台 4 分頁、拆欄後之盤前隊列含「即時成交價」與活躍持倉表）
- `apps/desk-web/src/features/swing/StrategyBuilder.tsx`（4 套模板＋下拉／輸入可視化條件建構器，與進階 YAML 雙向同步）
- `apps/desk-web/src/features/swing/BrMonogramBadge.tsx`（45° 倒角 `BR` 圖示）
- `apps/desk-web/src/features/portfolio/AccountWorkspace.tsx`（消除 UUID／開發者術語、顯示股票代號與買賣股數、「最大部位／權益」固定 3 位小數、已移除 20 日觀察帳本面板）
- 接線：`apps/desk-web/src/app/{App.tsx,useRoute.ts,styles.css}`、`apps/desk-web/src/shared/i18n/{zh-TW.ts,en.ts}`、`apps/desk-web/src/shared/ui/Icons.tsx`

### 最近一次實測驗證紀錄
- **Python**：Sprint 2A/2B＋全套 `tests/gabfin/{swing,ops,execution}`＋`test_session_auth.py` **`561 passed, 2 skipped`**；最新 UI／API 調整後指定回歸 **24 passed**＋補充測試 **96 passed**。
- **前端建置與規範**：`tsc --noEmit` 通過、`vite build` 通過、`git diff --check` 通過、`CSS_BOM=False`、`GRADIENTS=0`。
- **Playwright E2E**：`CI=1` 時限下 **`18/18 passed`**（含 `swing-auto-desk.spec.ts`、`ui-redesign.spec.ts`、`s10-desk.spec.ts`、`session78-cockpit.spec.ts`）。

---

## 4. 當前唯一阻擋與下一步（First Actions）

### 現場問題：`LLY` 持倉失配導致執行器拒絕啟動（`controls_connected=false`）
- **根因**：Alpaca Paper 帳戶原本已有手動持倉 **LLY 8 股**，波段策略又買入 **LLY 2 股**，券商端合併為 **LLY 10 股**，但本地 `runtime/swing-oms.sqlite` 僅記錄策略批次 **2 股**。啟動對帳（`AccountReconciler`）因此報 `position_mismatch` 並安全拒絕啟動（重試耗盡 `restart_budget_exhausted`）。
- **建議處理順序**：
  1. **對齊帳戶持倉**：與 owner 確認在 Alpaca Paper 平掉原本手動持有的 **8 股 LLY**（或處理既有手動 `LLY`/`MA`），讓券商 LLY 張數與 `swing-oms.sqlite` 一致。
  2. **補上長期防呆規則**：在 `services/gabfin/api/swing.py`（`post_scan` 的 `held_syms`）與 `services/gabfin/swing/swing_executor.py`（`entries()` 去重檢查）將 **券商端外部手動持倉（`external_positions` / `last_external_positions`）一併納入禁止重複開倉名單**，徹底杜絕未來對已手動持有股票疊加下單。
  3. **重啟並驗收**：
     ```powershell
     .\scripts\setup-local-tailscale.ps1 -Apply -ExecutorFactory gabfin.ops.swing_setup:swing_executor_factory
     ```
     重啟後驗證 `gabfin doctor --runtime runtime` 與 `DeskBridge.snapshot()` 確認 `controls_connected=true`、`entry_ready=true`、`mismatches=[]`、`desk-daemon-err.log` 為 `0` bytes。

---

## 5. 接手必守護欄（避免踩雷）

- **D016 / D018 SQLite 唯讀紀律**：所有跨程序 GET 查詢（`swing-oms.sqlite`、`swing-proposals.sqlite`、`trade-journal.sqlite`、`desktop.sqlite`）一律用 `?mode=ro` ＋ `busy_timeout=5000` ＋ `query_only=ON`，嚴禁 `immutable=1` 或於 GET 取寫鎖。
- **Auth Query Guard**：`gabfin.api.auth.validate_request` 預設拒收所有 query string；帶查詢參數的唯讀 GET 路由必須用 `gabfin.api.analysis._guarded_query`。
- **共用設定路徑**：Web API、Telegram Bot、Swing Executor 三端統一讀寫 `runtime/swing-runtime-config.json`。
- **零密鑰紀律**：絕不將 `.env`、API Key、Telegram Token、Pairing Code 寫入文件或程式碼。
- **Playwright 時限**：本機跑全套 E2E 時使用 `CI=1`（30s timeout）避免全站字體掃描偶發逾時。

---

## 6. 新對話啟動提示詞（直接複製使用）

> 請先閱讀 `AGENTS.md`、`247 auto trading.md`、`docs/memory/tasks.md` 與 `docs/memory/execution.md`，確認目前 `LLY` 持倉失配（`controls_connected=false`）與外部手動持倉防呆需求後，接續執行下一步。

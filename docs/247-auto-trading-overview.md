# GabFin 24/7 AI 波段自動交易 — 功能總覽與進度報告

> 最後更新：2026-12-12（對應分支：`feat/stream-stability-upgrade`，尚未 commit／push）

這份文件整理了你在 **24/7 AI 自動交易（Alpaca Paper）** 模組中已經完成的設計、功能實作、驗證成果，以及目前的實機運行進度與待處理事項。

---

## 一、核心設計原則（已拍板並實作）

1. **僅保留原本 6 套內建波段策略 ＋ 驗證通過的自訂策略**
   - 內建策略：`rsi2_trend_pullback`、`avwap_bear_trap_swing`、`donchian_trend_atr`（預設啟用）、`stage2_vcp_breakout`、`qullamaggie_flag_breakout`、`dual_momentum_rotation`（未另加日內策略）。
   - 用戶自訂策略須透過視覺化編輯器或 YAML 建立，並通過 5 項因果回測門檻（`InternalBacktestGate`）後才可解鎖投入自動交易。
2. **風控護欄：跨策略去重 ＋ 總止損風險上限（板塊純顯示不擋單）**
   - **跨策略同標的去重**：同一檔股票在任何時候只允許一個策略持有或開新倉。
   - **取消單一板塊硬擋單**（`sector_hard_cap_enabled=false`）：Web 與 Telegram 僅顯示最高板塊佔比（如 `Tech/Semi 2 檔 · 32.40%`）作為資訊提醒，不阻擋下單。
   - **組合總止損風險（Total Open Risk）**：所有活躍持倉至停損價之合計風險曝險須在當前風格上限內（如均衡模式 `4.50%`）。
3. **盤前 AI 排雷、盤中零延遲觸價執行**
   - AI 質性排雷（新聞／催化／致命風險檢查）僅於**盤前／盤後**執行，盤中熱路徑零 LLM 延遲。
   - 進場時自動於 Alpaca Paper 掛上**券商端原生 GTC 保護停損單**，並嚴格限制於**美股正常盤（RTH）**觸發保護，避免盤前盤後流動性插針誤殺。
4. **0–10 分項證據評分卡 ＋ 白話裁決**
   - `7.0` 分純客觀量化（趨勢量價、風報比幾何與策略實證、大盤環境與總經護盾、組合風險餘裕）＋ `3.0` 分 AI 盤前質性排雷與 `HARD VETO`（Layer-0 5 日內財報黑窗、重複標的、CPI/FOMC 事件日、重大負面新聞確定性攔截）。
   - 取消 `1.0x / 0.5x` 術語，改以白話顯示（`買入 · 標準倉`、`買入 · 半倉`、`已持有 · 略過`、`臨近財報 · 暫避`、`不買入 · 重大利空`）與具體投入金額、最多虧損金額。

---

## 二、你已經完成了什麼？（分階段明細）

### 1. Phase 0 — 政策與日誌基礎（已完成）
- **硬天花板政策**：[config/swing-paper-policy.json](../config/swing-paper-policy.json)（單筆上限 `1.0%`、日虧 `4.0%`、回撤 `15.0%`、總槓桿 `1.0x`、僅限 RTH、`sector_hard_cap_enabled=false`）。
- **跨時區日誌與反事實追蹤**：[services/gabfin/ops/trade_journal.py](../services/gabfin/ops/trade_journal.py) 修正美東交易日歸戶（`closed_trading_day`），新增 `mae_r`、`mfe_r` 與 `journal_counterfactuals`（追蹤 AI VETO 攔截後 5/10/20 日真實走勢，計算避損率與淨節省 R 數）。
- **共用執行期設定**：[services/gabfin/ops/swing_config.py](../services/gabfin/ops/swing_config.py) 管理 `runtime/swing-runtime-config.json`，支援 Web、Telegram、Executor 即時熱切換 AI 風格（`穩健 / 均衡 / 積極 / 純規則`）、執行模式（`全自動交易 / 半人工操作`）與策略開關。

### 2. Sprint 1 — 24/7 底座與 Telegram 主控台（已完成並上線）
- **帳戶與跨日滾動**：[services/gabfin/risk/basis.py](../services/gabfin/risk/basis.py) 新增 `rollover_day_start()` 安全跨日滾動（不清空盤中回撤與熔斷鎖）；[services/gabfin/oms/account.py](../services/gabfin/oms/account.py) 支援兩級對帳。
- **Telegram 純文字零 Emoji 控制台**：[services/gabfin/ops/telegram_ui.py](../services/gabfin/ops/telegram_ui.py)、[services/gabfin/ops/telegram_bot.py](../services/gabfin/ops/telegram_bot.py) 隔離執行於 `telegram` 子程序（零券商金鑰），提供常駐選單、即時個股查詢、盤前雷達、AI 控制切換、`/why <代號>` 評分卡查詢與 Sentinel 60 秒巡檢告警。

### 3. Sprint 2A — 四段式掃描、券商端 GTC 停損與韌性執行器（已完成）
- **投資組合護欄**：[services/gabfin/swing/portfolio_guard.py](../services/gabfin/swing/portfolio_guard.py)（同標的去重、純顯示板塊集中度、總止損風險計算）。
- **四段式選股管線**：[services/gabfin/swing/universe_engine.py](../services/gabfin/swing/universe_engine.py)（Stage 1 流動性 Top 200 全掃 → Stage 2 策略命中＋零成本 Layer-0 → Stage 3 客觀排序與動態 AI 配額 `K = min(12, max(6, remaining_slots * 3))` → Stage 4 待命隊列）。
- **券商保護與限流解耦**：
  - [services/gabfin/oms/alpaca.py](../services/gabfin/oms/alpaca.py)：新增 `AlpacaTradeUpdatesStream`（WebSocket 即時成交推播）、GTC 保護停損單提交／修改／撤單，將對帳頻率解耦至 60 秒，徹底解決每分鐘 240 次 REST 打爆限流問題。
  - [services/gabfin/oms/store.py](../services/gabfin/oms/store.py)：新增 `oms_protective_orders` 與 `oms_position_state`。
  - [services/gabfin/oms/worker.py](../services/gabfin/oms/worker.py) 與 [services/gabfin/ops/launcher.py](../services/gabfin/ops/launcher.py)：3 級故障容錯（區分瞬態網路錯、交易拒單、帳號異常）。
- **波段執行器與接線**：[services/gabfin/swing/swing_executor.py](../services/gabfin/swing/swing_executor.py) 與 [services/gabfin/ops/swing_setup.py](../services/gabfin/ops/swing_setup.py)（零 LLM 熱路徑觸價、追價上限防跳空、GTC 停損維護、2 步驟 `FLAT` 緊急全平鎖定）。

### 4. Sprint 2B — 評分卡、盤前排雷、自訂策略 Gate 與 API（已完成）
- **0–10 評分卡與待命隊列**：[services/gabfin/swing/scorecard.py](../services/gabfin/swing/scorecard.py)、[services/gabfin/swing/proposal_store.py](../services/gabfin/swing/proposal_store.py)（`runtime/swing-proposals.sqlite`，嚴守 `?mode=ro` 唯讀查詢）。
- **盤前／盤後質性排雷**：[services/gabfin/research/trade_gate.py](../services/gabfin/research/trade_gate.py)（含 SEC 調查、審計延遲、折價增發、FDA 遭拒、高層離職等確定性新聞護欄）。
- **自訂策略安全閉環**：[services/gabfin/swing/custom_strategies.py](../services/gabfin/swing/custom_strategies.py)（零 `eval()` 因果欄位 DSL 編譯器）＋ [services/gabfin/swing/backtest_gate.py](../services/gabfin/swing/backtest_gate.py)（5 項純 `Decimal` 因果回測與 1.5x 成本壓力測試，未過 Gate 嚴格鎖定禁止啟用）。
- **FastAPI 路由**：[services/gabfin/api/swing.py](../services/gabfin/api/swing.py)（掛載於 [services/gabfin/api/app.py](../services/gabfin/api/app.py)，`/v1/swing/{status,config,proposals,scan,positions,panic-flatten,panic-unlock,custom-strategies,journal}`，具備 owner 權限、Origin 與 CSRF 保護）。

### 5. Sprint 3 ＋ 最新 UI／顯示優化（已完成）
- **自動交易控制台**：[apps/desk-web/src/features/swing/AutoTradeDesk.tsx](../apps/desk-web/src/features/swing/AutoTradeDesk.tsx)、[BrMonogramBadge.tsx](../apps/desk-web/src/features/swing/BrMonogramBadge.tsx)（45° 倒角 `BR` 圖示）、[apps/desk-web/src/shared/transport/swing.ts](../apps/desk-web/src/shared/transport/swing.ts)。
  - 採用 GabFin 原生扁平介面與統一無襯線 `tabular-nums`（零漸層、零 Emoji、字體 `>=12px`），支援深／淺主題與繁中／英文切換。
  - **常駐展開**原本 6 套內建＋過 Gate 自訂策略開關，模式名稱為 `全自動交易` / `半人工操作`。
  - **2026-12-12 最新優化**：
    - **可視化策略建構器**（[StrategyBuilder.tsx](../apps/desk-web/src/features/swing/StrategyBuilder.tsx)）：內建 4 套預設範本、下拉選單與輸入框，表單與進階 YAML 即時雙向同步。
    - **重設表格版面與「即時成交價」**：盤前買入隊列與活躍持倉表拆成清晰獨立欄位、充分利用橫列空間，買入隊列補上 Massive 批量「即時成交價」（實機已驗證取得 6/6 筆）。
- **帳戶與委託頁面優化**（[AccountWorkspace.tsx](../apps/desk-web/src/features/portfolio/AccountWorkspace.tsx)）：
  - 消除開發者 UUID／「標的 ID」／「帶方向數量」，直接顯示股票代號、買入／賣出方向與股數、進場價、市值與未實現損益。
  - 「最大部位／權益」統一格式化為小數點後 3 位。
  - 已自畫面移除「20 交易日紙上觀察帳本」區塊（保留 `/v1/ops/observation` 後端相容）。

---

## 三、目前進度與現場狀態總結

| 項目 | 狀態 | 說明 / 驗證結果 |
|---|---|---|
| **後端引擎與 API** | **已完成** | Phase 0 + Sprint 2A + Sprint 2B 全部實作完成並已掛載上線 |
| **Web 前端控制台** | **已完成** | TypeScript (`tsc --noEmit`) 零錯誤、Vite build 通過、CSS 零漸層無 BOM |
| **自動化測試** | **已通過** | Sprint 2A/2B＋相關回歸通過；Playwright (`CI=1`) **18/18 通過** |
| **Web 私人 HTTPS 與 Telegram** | **運行中** | `127.0.0.1:19443`（PID `34000`），`GET /` `200 OK`，`desk-daemon-err.log` **0 bytes**，`telegram` 子程序 `ready` |
| **實盤執行器控制權（`controls_connected`）** | **待解除持倉衝突** | 目前為 **`false`**（因 Alpaca Paper 帳戶內 `LLY` 持倉為 10 股，與 OMS 策略帳本記錄的 2 股不一致，觸發 `position_mismatch` 安全鎖定） |

---

## 四、接下來只需要做什麼？（解除鎖定即可正常自動跑）

目前唯一阻擋執行器連線的是 **`LLY` 持倉數量不一致（券商 10 股 vs 策略帳本 2 股，因原本手動持有 8 股＋策略又買入 2 股合併所致）**：

1. **處置既有手動持倉（二選一）**：
   - 在 Alpaca Paper 手動平掉原本手買的 **8 股 LLY**（或清掉既有手動 `LLY`/`MA`），讓券商持倉與 OMS 帳本一致；或直接平倉後重新對帳。
2. **補上長期防呆機制（強烈建議）**：
   - 將券商既有外部手動持倉同步納入 Layer-0 去重與執行器進場檢查的 `held_symbols`，確保系統永遠不會對你手動已持有的股票重複開新單，避免未來再次出現合併張數失配。
3. **重新啟動服務**：
   - 完成後重啟 `GabFinDeskServer`（掛載 `-ExecutorFactory gabfin.ops.swing_setup:swing_executor_factory`），`controls_connected` 即會恢復 `true`。

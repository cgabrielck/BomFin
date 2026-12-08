# GabFin 多代理總指揮開發總計劃（Orchestrator Master Build Plan）

- **日期**：2026-12-07
- **狀態**：`completed`（Wave 1A–2C 全部完成與驗收，已重啟 `https://127.0.0.1:19443/` 並驗證上線）
- **適用工作區**：`C:\Users\001\Downloads\GabFin-ai-trade`
- **基準狀態**：Phase A–D 已完成（3,026 Python / 158 Phase C+D 合併回歸通過、50 篇多交易員 YouTube 筆記 + 16 張 JLaw 規則卡、`lightweight-charts 5.3.0` 已內建、最終保留集 `2025-12-04`–`2026-12-04` 維持 0 消耗）
- **整合來源計畫**：
  - [2026-12-07-chart-jlaw-visual-overlays-plan.md](./2026-12-07-chart-jlaw-visual-overlays-plan.md)（Rev 3.1 跨 8 大券商圖表與工作區計畫）
  - [2026-12-07-us-price-action-avwap-orderflow-plan.md](./2026-12-07-us-price-action-avwap-orderflow-plan.md)（美股價格行為、AVWAP 與資金流代理指標計畫）
  - [2026-12-07-swing-copilot-master-plan.md](./2026-12-07-swing-copilot-master-plan.md)

---

## 1. 對 `2026-12-07-us-price-action-avwap-orderflow-plan.md` 的引入時機裁決（現在加 vs 稍後加）

針對使用者詢問「應否現在加進 App，還是之後再加」，經核對現有程式碼與架構邊界，給出明確分層決議如下：

### ✅ 現在就加（併入 Wave 1，一步到位）
1. **`Auto-Anchored VWAP` ＋ 美股日線資金流代理三件組（`pocket_pivot`、`up_down_volume_ratio`、`close_location_value`）＋ `undercut_and_rally`（Bear Trap / 假跌破收回）**
   - **理由**：Rev 3.1 圖表計畫已經要修改 `services/gabfin/indicators/swing.py` 與新增 `chart_annotations.py` 來算 `Auto-AVWAP` 與因果圖層；兩者 100% 共用同一條日線 OHLCV 因果管線，一次實作可避免重複拆改指標引擎與圖表 API，且能立即在個股右側 Inspector 顯示機構資金流證據，零額外資料依賴。
2. **P0 規則卡（`us-price-action-trap-avwap-cards.json`）＋ 其餘多交易員筆記原子化（`multi-trader-swing-cards.json`）**
   - **理由**：零執行權限（`execution_authority: "none"`）、零過擬合風險，立刻強化 LangGraph `ResearchRuntime` 與 `Chat` `playbook_lens` 的實戰判斷力（辨識 Bear Trap / 洗盤收回 / 機構 AVWAP 成本）。
3. **順手修復該計畫預先揪出的 2 個技術相容 Bug（於 Wave 1A/1B 一併解掉）**：
   - **Bug 1（路徑不符）**：`2026-12-07-us-price-action-avwap-orderflow-plan.md` 原寫存放於 `docs/knowledge/rule-cards/`，但 [desk-server.py:268-269](../../../scripts/desk-server.py#L268-L269) 實際載入路徑是 `docs/knowledge/traders/rule-cards/`。必須改放到 `docs/knowledge/traders/rule-cards/us-price-action-trap-avwap-cards.json` 才能開機自動入庫。
   - **Bug 2（Schema 拒收非 YouTube 來源）**：[playbooks.py:185](../../../services/gabfin/research/playbooks.py#L185) 的 `RuleCard` 目前強制 `source_video_ids` 必填至少 1 個 11 碼 YouTube ID（`min_length=1`），會直接拒絕 `@alphatrends` / `@abeteddymaruta` 這類 Instagram Reel 或文字來源。Wave 1A 將把 `RuleCard` 潔淨擴充為支援選填 `source_urls`（同時透過模型驗證器規定 `source_video_ids` 與 `source_urls` 至少擇一非空，確保來源溯源不可偽造，並對既有 16 張 JLaw 規則卡 100% 向後相容）。

### ⏭️ 接著做（Wave 2B，緊接在圖表與指標工具完成審查後執行）
- **`avwap_bear_trap_swing` 候選策略回測 ＋ 策略 v2 校準**：
  - 把獨立審查指出的「同日現金改依 **RS 相對強度由高到低分配**（取代字母序）」、Qullamaggie 量縮分母修正，以及新的 `avwap_bear_trap_swing` 候選策略放進訓練／驗證窗跑一輪公平對照（**嚴格遵守 0 消耗最終保留集 `2025-12-04`–`2026-12-04`**，不與圖表 UI 工期混在一起卡住主線）。

### ⏸️ 稍後再加（Phase E 之後）
- **P2 盤中 ORB 流動性掃蕩過濾層（`spy-orb-paper-v1`）**：
  - 維持 `services/gabfin/strategies/orb.py` 不動，先讓 Phase E 完成 Massive 即時報價（G2）與基礎 Paper Executor 閉環後，再另開 `v2` 分支驗證盤前高低點 Sweep 過濾，避免混入 ETH 資料依賴影響基準歸因。

---

## 2. 多模型總指揮架構與端點紅線（Claude via AGY ＋ Codex ＋ Gemini）

> [!IMPORTANT]
> **嚴守額度與供應商紅線**：
> - **全程禁用 `claudeAgent`（Claude CLI endpoint）**：完全保留使用者僅剩約 US$20 的獨立 CLI 額度。
> - **僅路由至 `codex` 與 `antigravity`（AGY）**：透過 `codex`（`gpt-6.2-sol`）負責後端精確量化／Schema／TDD，透過 `antigravity`（`gemini-4-neon`、`claude-opus-5-5`）負責前端 `lightweight-charts 5.3` 視覺工作區、知識庫蒸餾與跨供應商獨立審查。

| 波次 | 代號 | 任務範圍與交付物 | 負責供應商與模型 | 前置依賴 |
|---|---|---|---|---|
| **Pre-Wave（立即啟動）** | **Demo** | 以 **100% 本機真實 Parquet 日線與回測帳本**製作 Rev 3.1「專業券商終端互動 Demo」（6 檔最新 `2026-12-04` 實盤標的 `LLY/AAPL/COST/TSLA/NVDA/SPY` ＋ 2 檔 NVDA 歷史代表戰役；含日/週 K 切換、4 大核心圖層＋4 大進階開關、Auto-AVWAP、VPFR 24 桶、資金流代理、RS 藍點冷卻、What-If 倉位與總曝險計算、深淺主題與鍵盤掃描） | `codex` / `gpt-6.2-sol (high)` | 無（可立刻跑） |
| **Wave 1A**（待核准） | **CV-01 + CV-02 + Playbook Schema** | 1. 擴充 `services/gabfin/indicators/swing.py`：因果 `anchored_vwap`、`pocket_pivot`、`up_down_volume_ratio`、`close_location_value`、`undercut_and_rally`、邊緣冷卻 `rs_blue_dot`（維持 `seed == update` 前綴不變式）。<br>2. 新增 `services/gabfin/strategies/chart_annotations.py`：支援 `1day` 與 XNYS 完整週判定 `1week`（`SMA10W/30W/40W` + 未收完當週警語）、cutoff 鎖定 24 桶 `VPFR`、4 流派、區分 `historical_setups` vs `active_structure`、選配 PineScript v5 匯出。<br>3. 擴充 `services/gabfin/api/strategies.py` 掛載 `/v1/strategies/{chart-annotations,triage,pinescript}`。<br>4. 擴充 `services/gabfin/research/playbooks.py` 讓 `RuleCard` 支援 `source_urls` 並保有嚴格溯源驗證。<br>5. 完整 TDD 測試覆蓋。 | `codex` / `gpt-6.2-sol (xhigh)` | 使用者看完 Demo 核准計畫 |
| **Wave 1B**（待核准，可與 1A 並行） | **Knowledge Cards** | 產出兩組原子規則卡寫入 `docs/knowledge/traders/rule-cards/`：<br>1. `us-price-action-trap-avwap-cards.json`（4 張：Failed Breakdown / U&R / Anchored VWAP / 美股資金流代理）<br>2. `multi-trader-swing-cards.json`（涵蓋 JLaw M.E.T.A. EP1–4、Mark Minervini、Qullamaggie、TraderLion、Quantified Strategies 共約 12–16 張卡）<br>全部通過 `StrategyPlaybooks.from_directory` 與 pytest 驗證。 | `antigravity` / `claude-opus-5-5 (high)`（走 AGY） | 等待 1A（或若 `source_urls` 先就位即並行） |
| **Wave 1C**（待核准，接 1A API 定案後） | **CV-03 + CV-04 Frontend** | 1. 新增 `apps/desk-web/src/features/chart/jlaw-primitives.ts`（基於 `lightweight-charts 5.3.0` `ISeriesPrimitive` Canvas 外掛）：平滑 VCP 弧線、錨定 S/R 色帶、Long Position R:R 框、右緣淡色 VPFR 與 POC、RS 藍點、Auto-AVWAP、PP/U&R 標記、持倉成本線、DTL 趨勢線、右軸防碰撞、深淺雙主題。<br>2. 新增 `ChartInspector.tsx` ＋ 升級 `StockDetail.tsx` / `ChartPanel.tsx` / `IndicatorOverlay.tsx`：`D/W` 切換、TradingView 單行 Legend、`Space/↑/↓` + `1/2/3` 鍵盤掃描（含 `<input>` 焦點隔離）、Stage 2 8 燈號、Order-Flow Proxy 卡片、IBKR What-If 1% 風險＋買後總曝險計算、誠實財報未接入提醒、AI/草稿/PineScript 快捷鍵。<br>3. 新增 `tests/e2e/chart-overlays.spec.ts`（`1440×900` 深淺主題＋`390×844` 無溢位）。 | `antigravity` / `gemini-4-neon (high)` | Wave 1A 鎖定 API 契約後 |
| **Wave 2A**（待核准） | **CV-05 Review** | 跨供應商獨立 Quant & Security Review 實查 Wave 1A + 1C：核對 VPFR `cutoff_day` 鎖定、RS 藍點冷卻、半週保護、AVWAP 錨點因果性、零 `gabfin.oms` 匯入、CSRF/Origin 權限、前端 0 console error，輸出至 `docs/audit/2026-12-07-chart-overlays-review.md`。 | `antigravity` / `claude-opus-5-5 (high)`（走 AGY） | Wave 1A + 1B + 1C 完成 |
| **Wave 2B**（待核准） | **Strategy v2 Backtest** | 在 `swing_strategies.py` 與 `swing_replay.py` 加入 `avwap_bear_trap_swing`、RS 排名現金分配取代字母序、Qullamaggie 分母修正，於訓練／驗證窗重跑評分板（**嚴格 0 消耗最終 holdout**）。 | `codex` / `gpt-6.2-sol (xhigh)` | Wave 2A 無阻斷缺陷 |
| **Wave 2C**（最終整合） | **Final QA & 19443** | 總指揮跑全套 Python + Playwright 回歸驗證、更新 `docs/memory/{execution,tasks}.md`、確認後重啟 `https://127.0.0.1:19443/` 供實機體驗。 | Orchestrator（`gemini-pro-orchestrator-neon`） | Wave 2A + 2B 完成 |

---

## 3. 驗證與不可妥協之工程護欄

1. **無前視偏差（Causal Invariants）**：所有新增指標與圖表註解均須通過「截斷前綴重算 == 完整資料至該日結果」測試；VPFR 嚴格鎖定 `cutoff_day`，未收完當週拒絕輸出完整週線突破結論。
2. **資金與執行安全紅線**：所有策略回測、掃描、圖表標註、Triage 旗標與規則卡維持 `execution_authority: "none"` 與零 `gabfin.oms`／broker 匯入；所有測試不得消耗最終保留集 `2025-12-04`–`2026-12-04`。
3. **雙主題零漸層設計紀律**：前端新元件沿用 TradingView Dark / Institutional Light 雙主題變數、`14px` 正文、`12px` 字級下限、`tabular-nums` 與零漸層規則。

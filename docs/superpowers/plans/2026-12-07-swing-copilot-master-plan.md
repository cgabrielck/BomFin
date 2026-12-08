# GabFin 美股波段副駕駛、策略回測與知識庫總計劃（Master Plan）

- **日期**：2026-12-07
- **狀態**：`plan-ready`（規劃完成，等待使用者確認後開始執行；本階段尚未修改應用程式原始碼或啟動抓取）
- **適用專案路徑**：`C:\Users\001\Downloads\GabFin-ai-trade`
- **基準狀態**：分支 `feat/research-harness-langgraph`（base `11d6633` 混合工作樹，最近實測 Python 2,926 passed / Playwright 101 passed，見 `docs/memory/execution.md`）
- **規劃遵循**：[workflow.md](../../agents/workflow.md)、[domain.md](../../agents/domain.md)

---

## 1. 使用者已確認目標與產品定位

1. **操作模式（先 A 後 B）**：
   - **第一階段主打「A：半自動 AI 副駕駛」**——系統每日自動掃描美股波段機會、套用使用者勾選的策略與名師檢核清單打分、產出繁體中文白話分析與風控草稿（入場位、硬停損、建議倉位與最大虧損金額），**由使用者審閱確認後才送模擬盤委託**。
   - 保留既有 OMS／風控／治理架構，等模擬盤與回測驗證滿意後，可平滑升級開啟「B：全自動策略掛機」。
2. **交易節奏（波段為主）**：
   - 主力聚焦**美股日線波段交易（Swing Trading，持股數天至數週）**，不要求夜間盯盤。
   - 既有的 `spy-orb-paper-v1`（盤中開盤區間當沖）與 `SPY 期權買方`保留為次要/選配支線，不阻塞日線波段主線。
3. **策略與指標自選體驗（初學者友善 ＋ 量化把關）**：
   - 使用者自述為美股初學者，因此系統不能把未驗證的指標丟給使用者自己猜，而必須：
     - 把所有來自 YouTube 實戰交易員與開源 GitHub 的策略，**全部放進 GabFin 權威日線回測核心 `daily-kernel-v1`（防偷看未來、次日開盤成交、含真實費用滑價、保守停損優先）統一考試**。
     - 在介面上提供「指標套組自由切換」＋「策略回測記分板（白話風險評級、適用盤勢、vs SPY 實測表現、G7 通過標章）」。
4. **YouTube 實戰交易員知識萃取（零遺漏語音轉錄）**：
   - 以 **JLaw（超績投資客 `@jlawstock`）** 為第一優先，搭配其他國際公認有公開實績的美股波段交易員（Mark Minervini、Qullamaggie 等）。
   - **禁止只依賴 YouTube 內建字幕**：整合已安裝的 `agent-reach` Skill 與本機 **NVIDIA RTX 4060 8 GB GPU + `faster-whisper large-v3`** 做 3 層自動回退轉錄，確保廣東話/中文/英文影片都不遺漏。
   - 每一集依「YouTuber ＋ 主題分類」整理並儲存在本機檔案系統，供使用者與本機所有 AI Agent 隨時檢索。
5. **基礎設施延後**：VM（GCP Credits）、Tailscale 遠端、Telegram 通知全部排在策略回測與本機模擬盤跑穩之後（Phase F）。

---

## 2. 子計畫文件索引（給使用者與所有 AI Agent 查閱）

本總計劃拆分為三份獨立可執行子計畫，每個子計畫都包含資料規格、檔案落點、驗收標準與風險護欄：

| 編號 | 子計畫文件 | 負責領域 | 能否立刻開工（免等美股開盤） |
|---|---|---|---|
| **Sub-Plan 1** | [2026-12-07-youtube-knowledge-pipeline-plan.md](./2026-12-07-youtube-knowledge-pipeline-plan.md) | YouTube 零遺漏轉錄（`agent-reach` + RTX 4060 `faster-whisper`）、逐集分類歸檔、Playbook 蒸餾與 `WikiStore` 接線 | **可以（立刻）** |
| **Sub-Plan 2** | [2026-12-07-us-equity-oss-strategies-and-backtest-plan.md](./2026-12-07-us-equity-oss-strategies-and-backtest-plan.md) | 美股開源策略庫調研與借鏡、標準美股考卷資料集、指標引擎擴充、5+1 套波段策略實作與 G7 統一回測擂台 | **可以（立刻）** |
| **Sub-Plan 3** | [2026-12-07-desk-copilot-strategy-ui-plan.md](./2026-12-07-desk-copilot-strategy-ui-plan.md) | 前端「指標自由套組」、「策略與回測實驗室（Strategy Lab）」、「名師視角 AI 研究／Chat」與每日副駕駛草稿流程 | **可以（立刻）** |

---

## 3. 五階段執行順序（優先完成現在立刻可做的任務）

```
[Phase A: 基準與考卷] ──┬──▶ [Phase B: YouTube 轉錄與知識庫] ──┐
  (立刻可做)            │       (Sub-agent 並行，立刻可做)     ├──▶ [Phase D: 前端自選指標 / 策略實驗室 / 副駕駛 UI]
                        └──▶ [Phase C: 美股指標與策略回測擂台] ─┘         (立刻可做)
                                (立刻可做)                                  │
                                                                            ▼
                                                              [Phase E: 開市 G2 驗收 + Paper Executor 閉環]
                                                                            │
                                                                            ▼
                                                              [Phase F: 期權回放補齊 + GCP VM / Tailscale / Telegram]
```

### Phase A：安全基準 ＋ 美股標準回測資料集 ＋ 第 0 號基準線（立刻可做）
- **SW-01（Git Checkpoint）**：盤點工作樹並建立乾淨的本地檢查點，保護目前全綠版本。
- **SW-02（標準美股歷史考卷）**：透過 Massive REST 拉取 15–20 檔跨板塊美股＋大盤 ETF（涵蓋 **2022 熊市 ＋ 2023–2026 多頭/震盪**）日線 Parquet 與 manifest，建立無偏頗的統一回測資料集。
- **SW-03（第 0 號基準與 AI 對照實測）**：跑通現有 `baselines.py`（`trend` / `mean_reversion` / `long_short`）多折 Walk-Forward ＋ 錄製真實 LLM 決策跑 `AIComparator`，建立「最低及格線」。

### Phase B：YouTube 零遺漏轉錄 ＋ 逐集分類筆記 ＋ Playbook（Sub-agent 並行，立刻可做）
- **SW-04（轉錄引擎安裝與驗證）**：啟用 `agent-reach`（`youtube` 渠道）並於隔離環境準備 `yt-dlp` ＋ `faster-whisper` (`large-v3` on RTX 4060 CUDA) ＋ `opencc`，完成 1 支 JLaw 廣東話影片與 1 支英文影片端對端煙霧測試。
- **SW-05（JLaw 優先全量清單與逐集轉錄歸檔）**：Sub-agent 抓取 `@jlawstock` 公開影片目錄 → 依 6 大主題分類 → 逐集執行 3 層零遺漏轉錄 → 寫入本機 `docs/knowledge/traders/jlaw/`。
- **SW-06（互補名師精華 ＋ 結構化 Playbook 與 `WikiStore` 接入）**：補抓 Mark Minervini / Qullamaggie 核心公開教學 → 蒸餾跨集總筆記、檢核清單、紅旗規則與「策略數學規格卡」→ 匯入 GabFin `WikiStore`。

### Phase C：美股開源策略借鏡 ＋ 指標升級 ＋ 統一回測擂台（立刻可做）
- **SW-07（開源美股策略審計報告）**：由研究 Sub-agent 實地拉取並拆解 Sub-Plan 2 清單中重點美股 GitHub 專案（VCP / Trend Template / Qullamaggie / CAN SLIM / Dual Momentum），核對開源授權、濾除未來函數陷阱，輸出乾淨的演算法規格。
- **SW-08（指標引擎升級）**：擴充 `services/gabfin/indicators/`（`EMA 10/21`、`SMA 50/150/200`、200MA 斜率、52 週高低點距離、`RS vs SPY`、`Volume vs 50D Avg`、`VCP Squeeze/Contraction`），並同步分析 API 與契約測試。
- **SW-09（首批 5 套波段策略實作與 TDD）**：以純 Python + `Decimal` 實作並通過防偷看未來測試：
  1. `stage2_vcp_breakout`（JLaw / Minervini 動能波段）
  2. `qullamaggie_flag_breakout`（高動能旗形突破 ＋ 10/20MA 移動停利）
  3. `donchian_trend_atr`（經典開源趨勢追蹤 ＋ ATR 停損）
  4. `rsi2_trend_pullback`（多頭趨勢內短線超賣均值回歸，對沖盤整市）
  5. `dual_momentum_rotation`（SPY/QQQ 雙動能大盤防禦，熊市轉現金）
- **SW-10（統一回測記分板與 G7 裁決）**：全數在 `daily-kernel-v1` 上跑多折 Walk-Forward（未消耗最終 holdout 前先做 validation，定案後單次消費 holdout），產出中文化白話記分板與 G7 資格判定。

### Phase D：前端自選指標 ＋ 策略實驗室 ＋ 半自動副駕駛（立刻可做）
- **SW-11（圖表指標套組與自由勾選）**：升級 `IndicatorOverlay.tsx` 與圖表引擎，支援「流派一鍵套組（如 JLaw Stage-2/VCP）」與單一指標開關。
- **SW-12（策略與回測實驗室 Strategy Lab UI）**：新增桌面分頁與唯讀後端端點，展示策略白話介紹、風險分級、回測對比表（vs SPY）、G7 徽章與使用者「啟用研究掃描」勾選清單。
- **SW-13（名師 Playbook 視角接入研究中心與 Chat ＋ 副駕駛交易草稿）**：在研究中心與 `ChatDrawer` 讓使用者切換分析視角（標準 / JLaw VCP / Qullamaggie），自動輸出含停損價與建議股數的「人工確認交易計畫草稿」（`status='draft'`，絕不自動送單）。

### Phase E：美股開市即時行情（G2）＋ 模擬盤閉環（開市時段配合）
- **SW-14（G2 即時驗證 ＋ 副駕駛模擬盤串接）**：美股開盤時段（香港時間 21:30–04:00）驗收 Massive 雙股票＋期權即時報價；依正規治理流程對齊 owner、批准通過 G7 的波段策略 artifact（以及選配的 `spy-orb-paper-v1`）與建立 risk basis，啟動獨立 Paper Executor 連上 Alpaca Paper，驗證「人工確認下單 → 保護單 → 啟動對帳」完整閉環。

### Phase F：後續延後項（Phase A–E 跑穩後再啟動）
- SPY 期權買方全量歷史覆蓋（Task 6b）與 CPI/FOMC 事件日曆驗證。
- 20 個交易日模擬盤正式觀察期（S12 Paper Acceptance）。
- 使用 Google AI Ultra 附贈 GCP Credits 部署 24/7 Linux VM ＋ Tailscale 私有 HTTPS ＋ Telegram 實機通知 ＋ 遠端 GitHub CI。

---

## 4. 多模型自動調度策略（嚴格保護 Claude CLI 額度）

> [!IMPORTANT]
> **端點與額度紅線（2026-12-07 使用者明確指示）**：
> `claudeAgent`（Claude CLI endpoint）僅有約 **US$20** 剩餘額度，**嚴禁將日常、批次或重度開發任務派發到 `claudeAgent`**。所有工作一律優先使用 **`codex`** 與 **`antigravity`（AGY 端點，內含 Gemini 4 系列及 AGY 配額下的 Claude Opus/Sonnet）**。

| 任務類型 | 實際路由端點與模型檔次 | 選用理由 |
|---|---|---|
| **總指揮 / 規劃 / 整合驗證 / 決策同步** | `antigravity / gemini-4-neon (high–xhigh)` | 長上下文、全盤架構追蹤與多代理協調 |
| **重度量化回測、資料管線、指標數學與 TDD 後端** | `codex / gpt-6.2-sol` 或 `gpt-6.2-astra (high–xhigh)` | 嚴謹邏輯推理、數值精確度、防邊界條件與測試驅動開發 |
| **深度交易員筆記蒸餾、Playbook 規格化與複雜分析** | `antigravity / claude-opus-5-5` 或 `claude-sonnet-5-5`（走 AGY，**不走 `claudeAgent`**） | 長文知識萃取與繁體中文金融表達清晰度 |
| **高併發批次工作（YouTube 逐集清洗、分類打標、開源碼審計）** | `antigravity / gemini-4-carbon (high)` | 低延遲、高吞吐，完全不消耗 Claude CLI 額度 |
| **前端 UI 設計與 React / CSS 實作** | `antigravity / gemini-4-neon` 或 `antigravity / claude-sonnet-5-5` | 視覺品味與零漸層券商風格設計系統一致性 |
| **獨立跨供應商 Code / Quant Review（風控、回測防作弊、安全邊界）** | `codex` 與 `antigravity` 跨模型互審（例如 Codex 寫完由 AGY `claude-opus-5-5` 或 `gemini-4-neon` 審） | 消除同模型盲點，符合 `workflow.md` 獨立審查規範且零消耗 Claude CLI |

---

## 5. 初學者防雷與 G7 策略合格預設門檻

由於使用者未特別限定回撤上限，本計畫先採用**雙風險分級預設門檻**（執行前或執行中可隨時調整）：

| 風險分級 | 適用策略類型 | 樣本外最大回撤上限（Max DD） | 樣本外最低檢驗標準（含真實手續費/點差/滑價） |
|---|---|---|---|
| **穩健防禦級** | 雙動能大盤防禦、均值回歸 | **≤ 15%** | 淨報酬 > 0、Profit Factor ≥ 1.3、熊市年份回撤明顯低於 SPY |
| **進取波段級** | JLaw VCP、Qullamaggie 旗形、Donchian 趨勢 | **≤ 20%–25%** | 淨報酬 > 0、風險調整報酬（Sharpe / Calmar）優於同期間單純隨機入場、跨多折 Walk-Forward 至少多數折為正、單一股票不貢獻超過 50% 總獲利 |

**不可妥協的工程安全紅線（對所有策略與 AI 有效）**：
1. 任何開源或 YouTube 策略一律預設 `status: draft` / `execution_authority: none`，**未過 `daily-kernel-v1` 多折回測前絕不開放自動執行**。
2. 嚴格維持「次日開盤成交、禁止偷看未來、停損優先於停利」；任何策略若只有單年單股漂亮數字、換標的就崩潰，記分板直接標示「過擬合警示」。
3. 交易憑證、`.env` 與真實下單路徑維持完全隔離；Phase A–D 全程不觸發任何真實或模擬委託。

---

## 6. 本機知識庫與計畫檔案總覽

規劃完成後，以下路徑為本機單一事實來源（Single Source of Truth），所有 AI Agent 接手時均應優先閱讀：
- 總計劃：`docs/superpowers/plans/2026-12-07-swing-copilot-master-plan.md`（本檔）
- 子計畫 1（YouTube 轉錄與分類庫）：`docs/superpowers/plans/2026-12-07-youtube-knowledge-pipeline-plan.md`
- 子計畫 2（美股開源策略與回測擂台）：`docs/superpowers/plans/2026-12-07-us-equity-oss-strategies-and-backtest-plan.md`
- 子計畫 3（前端自選指標與副駕駛體驗）：`docs/superpowers/plans/2026-12-07-desk-copilot-strategy-ui-plan.md`
- 未來產出的交易員本機分類筆記庫：`docs/knowledge/traders/`（詳見子計畫 1）
- 專案待辦入口：`docs/memory/tasks.md`

# GabFin 外部策略評估與架構決策交接簡報（給其他 LLM 審閱用）

- **日期**：2026-12-07
- **用途**：本文件為**獨立自包含簡報（Self-contained Handoff Brief）**，可直接貼給另一位架構師／量化審查 LLM，用於做出最終產品功能取捨與 Wave 3 架構決策。
- **完整背景計畫檔**：`docs/superpowers/plans/2026-12-07-us-price-action-avwap-orderflow-plan.md`
- **實測評分板依據**：`docs/audit/2026-12-07-swing-scoreboard-v2.md`

---

## 1. 系統現況與不可妥協的工程紅線

- **產品定位**：GabFin 美股日線波段 AI 副駕駛（US Equity Daily Swing Copilot），面向美股初學者／進階波段交易者，核心目標是「**先幫使用者少虧錢（風控／盤勢濾網），再幫使用者提高勝算（A+ 標的與風報比地圖）**」。
- **現有資料與能力邊界**：
  - 擁有 18 檔美股 2021–2026 日線 OHLCV（Massive split-adjusted），純 Python + `Decimal` 因果指標引擎（`SW-08`）與日線回測核心（`SW-09` / `swing-replay-v1`）。
  - **無 Level 2 / Order Book / BBO**（專案已明確暫緩 WU-4/WU-5）；因此所有新指標必須能由 **OHLCV 純因果計算（零未來函數）**。
  - 前端已具備 `lightweight-charts 5.3.0` 原生疊圖、`ChartInspector`、What-If 部位試算與 `PlaybookIndex` FTS5（50 篇筆記＋36 張原子規則卡）。
- **回測與治理紅線**：
  - 最終保留集（`2025-12-04`–`2026-12-04`）目前為 **0 消耗（`final_consumed=false`）**，所有調整僅限訓練窗／既有驗證窗。
  - 所有策略維持 `G7_not_passed`、`execution_authority='none'`；副駕駛僅輸出人工審閱的交易計畫草稿（`status='draft'`）。

---

## 2. 最新實測基準（`scoreboard-v2`，18 檔 2022–2025 連續回放）

| 策略 | v2 淨報酬（vs v1） | 最大回撤 | Sharpe | Calmar | Profit Factor | 勝率 | 交易數 | 2022 熊市 | 2025 震盪 | 關鍵診斷 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Stage 2 / VCP** | **+39.54%** (+4.34 pp) | **6.59%** | **1.01** | **1.36** | **2.84** | **50.91%** | 55 | **-1.47%** | -2.48% | 最強核心；RS 排序現金分配顯著提效，但主驗證單股集中度過高 |
| **Donchian / ATR** | **+40.16%** (+6.56 pp) | 13.80% | 0.79 | 0.66 | 1.41 | 40.93% | 281 | -7.09% | **+5.31%** | RS 排序讓 2025 震盪市由負轉正（+6.81 pp） |
| **雙動能 ETF 100%** | **+57.79%** | 22.96% | 0.79 | 0.54 | 2.11 | 57.14% | 7 | -8.73% | +12.58% | 報酬高但回撤超過防禦級 15% 上限 |
| **RSI(2) 趨勢回檔** | +9.58% (-1.74 pp) | 13.03% | 0.33 | 0.18 | 1.12 | 63.64% | 495 | -9.15% | -2.62% | 勝率高但平均盈虧比僅 0.64 |
| **AVWAP 假跌破收復** *(新)* | **+6.85%** | 9.77% | 0.25 | 0.18 | 1.12 | **29.67%** | **182** | -4.66% | -4.28% | **重要反例**：無盤勢／領漲股過濾下雜訊過高，落後 VCP >32 pp |
| **Qullamaggie 旗形** | -0.49% (+1.03 pp) | 2.85% | -0.14 | -0.04 | 0.68 | 25.00% | 4 | 0.00% | -0.43% | 條件仍過嚴（4 年僅 4 筆） |
| **SPY 買入持有** | +37.38% | 25.61% | 0.54 | 0.33 | — | 100% | 1 | -20.23% | +12.49% | 基準對照 |

---

## 3. 四支 IG 貼文完整審查與取捨（`ADOPT / ADAPT / REJECT`）

1. **`@abeteddymaruta`（`reel/Dgnka80CwuS`，期貨 10 概念盲排）** → **REJECT 原始版 / 僅留思維**
   - 原文將 AMD Model (#1)、Liquidity Sweep (#2)、Order Flow (#3) 排最前，貶低 EMA (#7)、RSI (#8)、MACD (#10)，並宣稱「本週 100% 勝率」。
   - **拒絕理由**：期貨日內視角貶低 EMA 與美股機構行為背道而馳（GabFin v2 證明基於均線的 VCP/RS 是最強核心）；「100% 勝率」屬社群話術。只保留「Context 優先於單一指標」思維。
2. **`@dariusfxtrading`（`reel/DfvcqPBIWqQ`，Volume Profile + Delta Profile）** → **REJECT 逐筆 Delta / ADAPT 代理指標**
   - 原文用 NQ 期貨 1 分線示範：價格打進高成交量節點（Big Volume Node）+ 極端負 Delta 卻不破低 → 買方被動吸收（Absorption）反轉。
   - **拒絕逐筆 Delta 理由**：外部實證美股 **>50% 成交量在暗池（Dark Pools / ATS）與做市商內部化**，逐筆 Delta Profile 在美股會嚴重失真，且本專案無 Level 2/BBO。
   - **已轉譯落地**：用純 OHLCV 的 **Pocket Pivot + 20D 漲跌量比 + CLV（Close Location Value）** 捕捉機構吸籌。
3. **`@alphatrends`（Brian Shannon，`reel/DgXb6jppC9u`，Bear Trap + Anchored VWAP）** → **ADOPT（需降噪改版）**
   - 原文示範美股生技板塊明顯頭肩頂跌破頸線後演變成 Bear Trap 急拉，搭配 Anchored VWAP 追蹤機構平均成本。
   - **v2 實證修正**：保留 AVWAP 圖表疊圖與規則卡；但獨立策略 `avwap_bear_trap_swing`（182 筆、勝率 29.7%）雜訊過高，應收斂為 **「僅限 Stage 2 + 高 RS + 盤勢廣度良好時觸發」** 的精選濾網。
4. **`@tradewrite`（`p/Df2a4pLDvoK`，VRVP HVN/LVN + EMA Cloud）** → **ADOPT（高優先新增）**
   - 原文用 TradingView VRVP（Row=200）找 **HVN（高量磁鐵區）** 與 **LVN（低量真空加速區）**，搭配 EMA Cloud 定方向，在 HVN 進場、目標下一個 HVN、停損前一個 HVN。
   - **採用理由**：完全不需 Delta/Level 2，純 OHLCV 可算；直接補齊 GabFin 目前最缺的「**客觀結構停損與下一段 HVN 目標位（風報比地圖）**」。
   - **工程防雷**：禁止手動縮放視野（防未來函數），改採**固定因果滾動窗（60/120 日）**且僅用於高流動性美股。

---

## 4. 外部調研精選 5 位互補美股 YouTuber（對應既有 5 大頻道缺口）

*(既有知識庫已收錄：JLaw、Mark Minervini、Qullamaggie、TraderLion、Quantified Strategies)*

1. **Pradeep Bonde (`Stockbee`)**：Market Monitor **市場廣度（Breadth）大閘門** ＋ Episodic Pivots (EP) 財報跳空 → 解決「何時空手保命、何時重倉」。
2. **SMB Capital & Lance Breitstein (`SMB Capital`)**：**Playbook A+ 級別打分**、Expected Value (EV) 動態加碼、Stocks in Play → 解決「決策分級與倉位紀律」。
3. **Brian Shannon (`Alphatrends`)**：規則化事件 Anchored VWAP 與多時間框架結構 → 優化 AVWAP 錨點與去雜訊。
4. **Oliver Kell（US Investing Champion，`TraderLion` 訪談）**：Cycle of Price Action、Failed Breakdown、10/20 EMA 絲帶出場。
5. **Gil Morales（OWL 體系）**：Pocket Pivot 與 Undercut & Rally 精確數學定義。

---

## 5. 待另一位 LLM 裁決的核心架構問題（Wave 3A–3C）

請接收本簡報的架構師 LLM 針對以下 4 個關鍵設計題做出最終架構裁定：

1. **Market Breadth Regime（Wave 3A）的資料源設計**：
   - 在現有 18 檔觀察籃子裡算「站上 50MA 比例」會不會樣本太小（雜訊大）？應該直接用 18 檔籃子＋SPY/QQQ 雙重門檻，還是額外拉取外部大盤廣度代理（如等權 `RSP` / 小盤 `IWM` / 部門 ETF 站上 50MA 比例）來驅動 4 層漸進式曝險（`100% / 50% / 25% / 0%`）？
2. **因果 Rolling Volume Profile（Wave 3B）的數學與效能規格**：
   - 採用 60 日還是 120 日滾動窗？價格分箱（binning）應採固定等寬（如 40–60 bins）還是 ATR 自適應寬度？HVN 峰值偵測如何避免在日線 OHLC（無盤中分佈）下產生過多假節點（例如將每日量均勻分攤到 `[Low, High]` 區間 vs. 集中在 Typical Price）？
3. **`avwap_bear_trap_swing` 的去雜訊 vs. 直接降格為濾網**：
   - 鑑於 v2 實測 182 筆僅 +6.85%，架構上應：(a) 保留為獨立策略但加上 Stage 2 + 高 RS + 廣度 Tier 1–2 嚴格過濾；還是 (b) **直接從獨立進場策略退場，改為 VCP / 圖表專用的「洗盤收回洞察標籤」**，避免策略清單過多稀釋焦點？
4. **前端「A+ 體檢卡＋HVN/AVWAP 風報比草稿」（Wave 3C）的契約設計**：
   - 如何在不破壞既有 `/v1/strategies/{chart-annotations,triage}` 契約的前提下，把 **盤勢紅綠燈（Regime Cap）、A+ 評分細項、反追高警報（>3%）、HVN 目標／停損 R:R** 整合成單一乾淨的決策介面，讓初學者 10 秒內完成「買／不買／買多少」的決策？

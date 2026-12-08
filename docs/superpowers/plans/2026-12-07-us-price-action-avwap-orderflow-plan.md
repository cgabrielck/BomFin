# GabFin 美股交易策略、外部知識萃取與決策功能深度評估計畫（v2 實測校準版）

- **日期**：2026-12-07
- **狀態**：`plan-ready`（已核對最新 Wave 2B / `scoreboard-v2` 實測數據、4 支 IG 貼文、外部實證與頂尖美股 YouTuber 調研；最終保留集 `2025-12-04`–`2026-12-04` 維持 0 消耗，所有策略維持 `G7_not_passed`）
- **適用專案**：`C:\Users\001\Downloads\GabFin-ai-trade`（美股日線波段副駕駛主線）
- **關聯證據**：
  - [美股波段策略評分板 v2（最新實測）](../../audit/2026-12-07-swing-scoreboard-v2.md)
  - [美股波段策略評分板 v1](../../audit/2026-12-07-swing-scoreboard-v1.md)
  - [美股波段副駕駛總計劃](./2026-12-07-swing-copilot-master-plan.md)
  - [圖表視覺標註 Rev 3.1 計畫](./2026-12-07-chart-jlaw-visual-overlays-plan.md)

---

## 1. 殘酷真相檢查（v2 實測證據）：我們的 App 真的需要塞這些 IG 功能嗎？

截至目前，專案已完成 Wave 1A–2C（含 36 張規則卡、RS 排序現金分配、SW-08 新增 AVWAP／資金流代理／U&R、SW-09 新增第 6 套 `avwap_bear_trap_swing`）。直接看剛出爐的 **[scoreboard-v2](../../audit/2026-12-07-swing-scoreboard-v2.md)**（18 檔美股 2022–2025 連續回放）：

| 策略 | v2 淨報酬（vs v1） | 最大回撤 | Sharpe | Calmar | Profit Factor | 勝率 | 交易數 | 2022 熊市 | 2025 震盪 | 實測結論 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Stage 2 / VCP** | **+39.54%** (+4.34 pp) | **6.59%** | **1.01** | **1.36** | **2.84** | **50.91%** | 55 | **-1.47%** | -2.48% | **全場最佳風險調整核心**（報酬超車 SPY +37.38%，回撤僅 SPY 1/4） |
| **Donchian / ATR** | **+40.16%** (+6.56 pp) | 13.80% | 0.79 | 0.66 | 1.41 | 40.93% | 281 | -7.09% | **+5.31%** | RS 排序讓 2025 震盪市由負轉正（+6.81 pp） |
| **雙動能 ETF 100%** | **+57.79%** | 22.96% | 0.79 | 0.54 | 2.11 | 57.14% | 7 | -8.73% | +12.58% | 總報酬最高，但回撤超防禦級 15% 上限 |
| **RSI(2) 趨勢回檔** | +9.58% (-1.74 pp) | 13.03% | 0.33 | 0.18 | 1.12 | 63.64% | 495 | -9.15% | -2.62% | 勝率高但平均盈虧比僅 0.64，期望值極薄 |
| **AVWAP 假跌破收復** *(新)* | **+6.85%** | 9.77% | 0.25 | 0.18 | 1.12 | **29.67%** | **182** | -4.66% | -4.28% | **重要警示**：單獨當進場策略雜訊過多（182 筆、勝率 <30%），遠不如 VCP |
| **Qullamaggie 旗形** | -0.49% (+1.03 pp) | 2.85% | -0.14 | -0.04 | 0.68 | 25.00% | 4 | 0.00% | -0.43% | 條件仍過嚴（4 年僅 4 筆），尚待放寬結構條件 |
| **SPY 買入持有** | +37.38% | 25.61% | 0.54 | 0.33 | — | 100% | 1 | -20.23% | +12.49% | 基準對照 |

### v2 實測給我們的 3 個無情教訓（回答「到底該不該塞這些東西？」）

1. **盲目把 IG 策略做成獨立進場機器人只會稀釋績效**：
   - 我們剛實測完的 `avwap_bear_trap_swing`（182 筆交易、勝率 29.67%、淨報酬 +6.85%），直接證明：**沒有盤勢濾網與領漲股過濾的「假跌破」只會反覆被掃停損**，績效落後 `Stage 2 / VCP` 超過 **32 個百分點**！
   - **定位修正**：`AVWAP` 與 `Bear Trap / U&R` **不該當成高頻獨立進場策略**，而應定位為 **「高 RS 領漲股的精選回踩濾網」與「圖表視覺決策洞察」**。
2. **真正讓報酬與回撤質變的，是「資金分配與盤勢控管」，不是多畫 10 條指標**：
   - 僅僅把同日現金分配從字母序改成 **RS 相對強度排序**，就讓 `Stage 2 / VCP` 淨報酬直接多賺 **+4.34 pp**（PF 升至 2.84）、讓 `Donchian` 多賺 **+6.56 pp** 且 2025 震盪市翻正（`+5.31%`）！
3. **要過 G7 並幫使用者真正「省錢＋賺大錢」，接下來最缺的不是新進場噱頭，而是 3 個系統級能力**：
   - **盤勢廣度大閘門（Market Breadth Regime + Progressive Exposure）**：在弱勢／震盪期自動降倉，把無效交易砍掉。
   - **結構化風報比與目標定位（Rolling HVN / LVN + AVWAP）**：讓使用者進場前一眼看清「停損放哪、下一段壓力目標在哪、值不值得做」。
   - **A+ Setup 嚴選與反追高紀律（SMB Capital Playbook + JLaw 2–3% 規則）**：寧可少做 70% 的 B/C 級雜訊單，把子彈集中在 A+ 領漲股。

---

## 2. 四支已上傳 IG 貼文深度審查（留什麼？改什麼？砍什麼？）

結合外部美股微結構實證（暗池佔比、事件錨定 VWAP、U&R / Failed Breakdown 文獻）與 GabFin `scoreboard-v2` 結果，對 4 支 IG 貼文做出最終裁決：

| 來源 IG 貼文 | 主張核心 | 最終裁決 | 實證與美股微結構理由 |
|---|---|---|---|
| **#1 `@abeteddymaruta`**<br>`reel/Dgnka80CwuS`<br>*(10 概念盲排)* | #1 AMD、#2 Liquidity Sweep、#3 Order Flow；貶低 EMA (#7)、RSI (#8)、MACD (#10)；宣稱「100% 勝率」 | **REJECT 原始版**<br>**ADAPT 僅留思維** | ❌ **拒絕**：期貨/外匯日內視角貶低 EMA 是美股大忌（GabFin v2 證明基於 EMA/SMA 的 VCP 與 RS 是最強核心）；「100% 勝率」屬社群行銷話術。<br>✅ **轉譯**：只保留「Context（市場背景）大於單一指標」與洗盤收回思維。 |
| **#2 `@alphatrends`**<br>`reel/DgXb6jppC9u`<br>*(Brian Shannon — Bear Trap)* | 明顯頭肩頂跌破頸線演變成 **Bear Trap** 反轉；搭配 **Anchored VWAP** 追蹤機構平均成本 | **ADOPT（降噪改版）** | ✅ **保留 AVWAP 指標與圖表疊圖（已實作）**。<br>⚠️ **依 v2 實測修正**：獨立策略 `avwap_bear_trap_swing` 雜訊過高（182 筆、勝率 29.7%），**下一步改為「僅限 Stage 2 多頭＋高 RS 領漲股＋廣度 Tier 1–2 觸發」**，大幅壓低交易數、提高勝率與 PF。 |
| **#3 `@dariusfxtrading`**<br>`reel/DfvcqPBIWqQ`<br>*(Volume + Delta Profile)* | NQ 期貨 1m 圖：急殺進 Big Volume Node + 極端負 Delta 卻不破低 → 買方被動吸收（Absorption）反轉 | **REJECT 逐筆 Delta**<br>**ADAPT 代理指標** | ❌ **拒絕逐筆 Delta**：外部實證指出美股 **超過 50% 成交量發生在暗池（Dark Pools / ATS）與做市商內部化**，不像 CME 期貨集中撮合；散戶在美股看 Delta Profile 會失真，且 GabFin 已暫緩 WU-4/WU-5 BBO/Order Book。<br>✅ **已轉譯落地**：用純 OHLCV 的 **Pocket Pivot + 20D Up/Down Volume Ratio + CLV 收盤位置** 捕捉機構吸籌。 |
| **#4 `@tradewrite`**<br>`p/Df2a4pLDvoK`<br>*(VRVP HVN/LVN + EMA Cloud)* | VRVP（Row=200）找 **HVN（機構磁鐵）** 與 **LVN（真空加速區）**；用 **EMA Cloud** 定方向，HVN 進場、目標下一個 HVN、停損前一個 HVN | **ADOPT（新增高優先：結構目標與圖表輔助）** | ✅ **值得納入**：完全不需 Delta 或 Level 2，純 OHLCV 即可計算；能直接幫使用者把抽象的「支撐壓力」變成客觀的 **HVN 停損位與下一個 HVN 目標位**，補齊目前 `ChartInspector` 與交易草稿最缺的「目標位／風報比地圖」。<br>⚠️ **工程防雷**：禁止手動縮放視野（防未來函數），必須實作為**固定因果滾動窗（60/120 日）**，且僅用於高流動性美股。 |

---

## 3. 外部權威 YouTuber 與方法論精選（互補既有 5 大頻道）

GabFin Phase B 目前已收錄 5 大頻道（**JLaw、Mark Minervini、Qullamaggie、TraderLion、Quantified Strategies**，50 篇筆記＋36 張規則卡）。經外部調研排除炫富／賣訊號帳號後，精選以下 **5 位互補度最高、實戰紀錄可驗證的美股專家** 納入下一批知識庫擴充：

| 優先級 | 創作者／頻道 | 核心方法論 | 填補 GabFin 的具體缺口 | 預計轉化產出 |
|---|---|---|---|---|
| **1** | **Pradeep Bonde**<br>*(YouTube: `Stockbee`)* | **Market Monitor 市場廣度（Breadth）**、**Episodic Pivots (EP)** 財報跳空、動能爆發 | 補齊「**盤勢大閘門（何時空手保命、何時重倉）**」——解決 2025 震盪與弱勢期磨損 | Market Breadth Regime 分層模組 + 規則卡 |
| **2** | **SMB Capital & Lance Breitstein**<br>*(YouTube: `SMB Capital`)* | **Playbook A+ 級別打分**、**Expected Value (EV)** 動態加碼、Stocks in Play（高 RVOL）、嚴格覆盤 | 補齊「**讓使用者穩定省錢與賺錢的決策打分與倉位加碼框架**」 | A+ Setup 體檢卡 + 交易草稿 EV / R-Multiple 評級 |
| **3** | **Brian Shannon**<br>*(YouTube: `Alphatrends`)* | **Anchored VWAP (AVWAP)**、多時間框架結構、Bear Trap / Failed Breakdown | 補齊「規則化事件錨定（財報／跳空）AVWAP」與多週期過濾細節 | 優化 `avwap_bear_trap_swing`（去雜訊）＋規則卡 |
| **4** | **Oliver Kell**<br>*(US Investing Champion；`TraderLion` 深度訪談)* | **Cycle of Price Action**、Wedge Pop、Failed Breakdown、10/20 EMA 絲帶出場 | 補齊「趨勢轉折早期的低風險進場＋均線移動停利」節奏 | 均線絲帶移動停利規則卡與出場對照 |
| **5** | **Gil Morales**<br>*(O'Neil 門徒；OWL 體系)* | **Pocket Pivot（口袋支點）**、**Undercut & Rally (U&R)** | 補齊取代期貨 Order Flow 的**美股日線機構吸籌與洗盤收回精確條件** | 強化 SW-08 資金流代理與 VCP 進場過濾 |

### 明確避坑紅旗（絕不納入 GabFin）
- 宣稱「100% 勝率」、「保證翻倍」、無回撤數據的短影音帳號。
- 強行把外匯／加密貨幣／CME 期貨 1 分鐘 ICT/Order Flow 搬運到美股日線的教學。
- 沒有明確停損、沒有樣本外（Out-of-Sample）驗證的指標堆疊法。

---

## 4. GabFin 下一階段「省錢＋賺大錢」實作藍圖（銜接 Wave 2C 之後）

由於 P0 規則卡（4 張 AVWAP/價格行為）、RS 排序與 `avwap_bear_trap_swing` 初版已於 Wave 1A–2C 完成，接下來應聚焦在 **真正能把績效推過 G7、並讓使用者做出高品質決策的 4 個高 ROI 模組**：

### Wave 3A — 「省錢大閘門」：Market Breadth Regime ＋ Progressive Exposure（Stockbee + JLaw）
- **目標**：解決 2025 震盪市與熊市初期的無效虧損，壓低回撤並提升 Sharpe / Calmar。
- **實作規格**：
  - 於 `services/gabfin/indicators/swing.py` 新增因果市場廣度指標（計算觀察籃子／基準池站上 50 日均線比例，加 2–3 日遲滯緩衝防雙巴）：
    - **Tier 1（>70% 擴張牛市）**：總曝險上限 `100%`，單筆風險 `1.0x`（允許積極突破）。
    - **Tier 2（45–70% 中性震盪）**：總曝險上限 `50%`，單筆風險 `0.5x`（僅限 A+ 高 RS 標的）。
    - **Tier 3（30–45% 早期收縮）**：總曝險上限 `25%`，單筆風險 `0.25x`（嚴格停損、快進快出）。
    - **Tier 4（<30% 熊市防禦）**：總曝險 `0%`（強制空手或轉雙動能防禦）。
  - 補入 **JLaw 2–3% 禁追高規則**（突破日收盤距離支點超過 3% 拒絕追單）。

### Wave 3B — 「結構地圖」：因果 Rolling Volume Profile（HVN / LVN）＋ `avwap_bear_trap` 去雜訊
- **目標**：落地 `@tradewrite` 的 HVN/LVN 結構定位，並把 `avwap_bear_trap_swing` 從 182 筆雜訊策略收斂為高勝算 A+ 策略。
- **實作規格**：
  1. `services/gabfin/indicators/swing.py` 新增 `rolling_volume_profile`（固定 60/120 交易日滾動因果窗、固定價格 bin）：輸出 `nearest_hvn_above`（上方目標位）、`nearest_hvn_below`（下方結構支撐）、`in_lvn_vacuum`（是否處於低量加速區）。
  2. 新增第 5 張規則卡 `rolling-hvn-lvn-structure` 至 `docs/knowledge/rule-cards/us-price-action-trap-avwap-cards.json`。
  3. 優化 `avwap_bear_trap_swing`（僅訓練窗調整）：強制要求 **Stage 2 趨勢背景 + 高 RS + 廣度 Tier 1–2 + CLV > 0.65**，驗證交易筆數大幅下降後 PF 與 Sharpe 是否顯著改善。
  4. 同步檢視 Qullamaggie 旗形為何僅 4 筆，於訓練窗微調整理寬度／旗桿門檻。

### Wave 3C — 「使用者決策與洞察介面」：A+ 體檢卡 ＋ HVN/AVWAP 風報比地圖
- **目標**：讓美股初學者打開 GabFin 10 秒內就能回答「今天能不能買？這檔值不值得買？買多少股？停損和目標放哪？」。
- **前端升級（延續 Rev 3.1 `ChartInspector` 與 Strategy Lab）**：
  1. **盤勢紅綠燈橫幅**：即時顯示今日 Market Breadth Tier（1–4）與建議總曝險上限。
  2. **A+ Setup 體檢卡（SMB Capital + JLaw）**：逐項亮燈（Stage 2、RS 排名、站上 AVWAP、資金流 Pocket Pivot / 漲跌量比、反追高檢查 ≤ 3%），自動給出 `A+ / B / C` 等級與白話風險提醒。
  3. **HVN / AVWAP 圖表疊圖與自動風報比草稿**：在 `lightweight-charts` 上一鍵顯示 Rolling HVN 支撐壓力帶；What-If 部位試算自動帶入「下方 HVN / 洗盤低點＝硬停損」、「上方下一個 HVN＝第一目標」與預估 R-Multiple。

### Wave 3D（可選知識擴充）＋ Phase E/F（延後項）
- **知識庫擴充**：使用既有 RTX 4060 `faster-whisper` 管線轉錄 **Pradeep Bonde (Stockbee)**、**SMB Capital**、**Brian Shannon (Alphatrends)** 核心教學各 5–10 支，蒸餾為 `rule-cards/`。
- **P2 明確延後**：盤中 ORB（`spy-orb-paper-v1`）PMH/PML Liquidity Sweep 過濾層維持不動，待 **Phase E（開市 G2 即時報價＋Paper Executor 閉環）** 驗收後再立獨立 `v2` 分支測試。
- **G7 鐵律**：所有 Wave 3A–3B 調校均在訓練窗／現有驗證窗完成，**0 消耗最終保留集（`2025-12-04`–`2026-12-04`）**，待重驗證達標後才單次開啟最終 holdout。

---

## 5. 驗收標準與下一步執行清單

- [ ] **Step 1（Wave 3A）**：實作因果 Market Breadth Regime（4 層漸進式曝險）＋ JLaw 3% 禁追高，在訓練窗重跑 `run_swing_scoreboard.py` 對比 `v2`（檢驗 2025 震盪市回撤與 Sharpe）。
- [ ] **Step 2（Wave 3B）**：實作因果 `rolling_volume_profile`（HVN/LVN）＋ `rolling-hvn-lvn-structure` 規則卡，並將 `avwap_bear_trap_swing` 收斂為高 RS / Stage 2 精選版。
- [ ] **Step 3（Wave 3C）**：於 `chart_annotations.py` 與前端 `ChartInspector` 接入「盤勢紅綠燈、A+ 體檢卡、HVN 支撐壓力帶＋目標 R:R 試算」。
- [ ] **Step 4（知識擴充）**：批次轉錄 Stockbee / SMB Capital / Alphatrends 核心影片並入庫 `PlaybookIndex`。
- [ ] **Step 5（G7 總考前審查）**：確認跨折穩定性、單檔獲利佔比 ≤ 50% 且勝過隨機對照後，再由使用者授權單次消耗最終 holdout 進行 G7 裁決。

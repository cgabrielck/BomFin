# 子計畫 2：美股開源策略研究、指標庫升級與統一回測擂台（G7 驗證）

- **隸屬總計劃**：[2026-12-07-swing-copilot-master-plan.md](./2026-12-07-swing-copilot-master-plan.md)
- **涵蓋工單**：`SW-01`、`SW-02`、`SW-03`、`SW-07`、`SW-08`、`SW-09`、`SW-10`
- **日期**：2026-12-07
- **狀態**：`plan-ready`

---

## 1. 美股開源策略與回測資源調研（對應 `Alorse/pinescript-strategies` 的美股 Python 生態）

使用者分享了 GitHub 的 `Alorse/pinescript-strategies`（把指標、策略、統一回測表放在同一個研究起點），但該倉庫為 TradingView Pine Script 且基準資料為 BTCUSDT 加密貨幣。以下為本計畫實地篩選出的**美股（US Equities）Python 開源對標專案**，專供 `SW-07` 調取原始碼做演算法研究與規則借鏡：

### A. Minervini Trend Template & VCP 專項（直接對接 JLaw 流派）
| GitHub 倉庫 | 性質與亮點 | 給 GabFin 的具體借鏡點 |
|---|---|---|
| `icedevil2001/mark_minervini_stock_screener` | Python 美股掃描器，完整實作 Minervini 8 項 Trend Template（50/150/200MA、52 週高低點、RS）＋ RSI/MACD/ADX/ATR | 直接參考 8 項條件的邊界處理與選股濾網定義 |
| `RyanJHamby/stock-screener` | 美股 Stage 2 掃描器，內建大盤環境過濾（Market Regime Filter）與停損/部位風控計算 | 借鏡大盤多空濾網與 200MA 斜率量化公式 |
| `marco-hui-95/vcp_screener.github.io` | 專門以程式幾何偵測 VCP（2–4 段遞減回撤收縮與突破樞軸點） | 借鏡波段高點/低點（Pivot High/Low）收縮序列演算法，改寫為無未來函數版本 |
| `tradermonty/claude-trading-skills`（VCP Screener） | 針對 S&P 500 實作 VCP 掃描，並具備單股多年歷史 VCP 訊號回放（突破 vs 觸及停損統計） | 借鏡 VCP 形態歷史統計與評分模型 |
| `ZhuLinsen/alphaevo` | 將美股策略表達為人類可讀 YAML 範本（含 VCP 波動壓縮突破、區間保護、追蹤停利） | 借鏡「策略宣告式設定檔」形狀，方便未來前端讓使用者調整/瀏覽策略參數 |

### B. 系統化美股波段合集（最接近「美股版 Alorse」）
| GitHub 倉庫 | 性質與亮點 | 給 GabFin 的具體借鏡點 |
|---|---|---|
| `easy-swing/swing-trading-strategies` | 系統化美股波段參考庫：涵蓋 Minervini VCP、O'Neil Cup & Handle、Qullamaggie 突破規則與 Walk-Forward 參數 | 借鏡多流派波段策略統一介面與規則對照設計 |
| `ycchew/CQ_breakout_strategy` & `axidzz/Qullamaggie-Setups` | Qullamaggie 高動能突破與 Episodic Pivot (EP) 掃描/評分（0–100）與事件驅動回測 | 借鏡前期動能漲幅篩選（1M/3M/6M 強勢股）與緊湊整固偵測 |
| `xang1234/stock-screener` & `ivelin/canswim` | 80+ 項美股 CAN SLIM / Minervini / 板塊強度 / 市場寬度濾網（`canswim` 採 DuckDB/Parquet 本地優先架構） | 借鏡相對強度（RS Ranking）與市場寬度（Market Breadth）評分邏輯 |
| `je-suis-tm/quant-trading` | 廣泛的 Python 經典量化策略集合（突破、均線、均值回歸、形態辨識） | 補齊均值回歸與通道突破的標準化參考實作 |

### C. 大盤防禦與美股回測報表標竿
| GitHub 倉庫 | 性質與亮點 | 給 GabFin 的具體借鏡點 |
|---|---|---|
| `haowoo0112/Dual-Momentum` & `Stockflicks/acc_dual` | Gary Antonacci 經典／加速雙動能（SPY/QQQ vs 現金/無風險資產輪動） | 作為「初學者穩健防禦型」基準策略，在大熊市自動空手避險 |
| `zachisit/july-backtester` | 美股專用回測與報表框架（點時無倖存者偏差、Walk-Forward、1,000 次蒙地卡羅、R-Multiple 分布與 VIX 環境熱圖） | **不取代** GabFin 的 `daily-kernel-v1`，但借鏡其「R-Multiple 分布、牛熊/VIX 分段績效拆解」設計進我們的記分板報告 |

### 開源代碼借鏡紅線（安全與正確性守門）
1. **研究隔離**：開源專案僅以唯讀方式下載到隔離參考目錄（如 `runtime/oss-reference/`，不進正式程式碼目錄）做演算法與開源授權（MIT/Apache/BSD）檢查，**嚴禁直接把外部回測引擎或未審計腳本直接掛上交易執行路徑**。
2. **全部重寫進 `daily-kernel-v1`**：網路開源腳本常使用 `rolling().max()` 雙向窗口或以當日收盤價同時判定突破與成交（look-ahead bias）。所有採納的邏輯一律重寫為 GabFin 純 Python + `Decimal`、逐根 K 線推進、**強制次日開盤成交 ＋ 保守先停損**，並附帶防偷看未來單元測試（輸入第 `t` 天前的資料產生的訊號，加入第 `t+1` 天以後資料時絕不得改變！）。

---

## 2. 標準美股考卷資料集（`SW-02`）

目前本機 `runtime/s07-20261128/` 僅有 SPY 與 AAPL（2025–2026，不含完整大熊市），不足以作為可信的策略考場。

1. **標的池（18 檔跨板塊流動性美股＋大盤基準）**：
   - **大盤與風格基準（3 檔）**：`SPY`（S&P 500）、`QQQ`（Nasdaq 100）、`IWM`（小型股羅素 2000）
   - **科技與半導體高動能（6 檔）**：`AAPL`, `MSFT`, `NVDA`, `META`, `AMD`, `AVGO`
   - **成長與消費龍頭（4 檔）**：`AMZN`, `TSLA`, `COST`, `NFLX`
   - **醫療、金融、能源與工業防禦（5 檔）**：`LLY`, `JPM`, `XOM`, `CAT`, `UNH`
   - *(未來擴充：納入已退市/轉弱股作負樣本壓力測試，降低倖存者偏差)*
2. **時間跨度（盡可能覆蓋完整牛熊週期）**：
   - 依 Massive 現有帳號歷史深度拉取最長可用區間（目標 **2021-01 至 2026-12**，至少覆蓋 **2022 熊市、2023–2024 AI 多頭、2025–2026 波動市**）。若供應商歷史深度為 2 年或 5 年，明確於資料集 manifest 記錄真實範圍與限制，不杜撰。
3. **嚴格時間切分（配合 `experiments/runner.py`）**：
   - **Train / Validation**：多折滾動 Walk-Forward（帶 `horizon + embargo` 隔離，防止資料洩漏）。
   - **Final Holdout**：鎖定最近一段完整樣本外區間，**所有調參與篩選階段嚴禁碰觸**，只有最終入圍策略才單次消耗 holdout 驗證。

---

## 3. 指標引擎升級清單（`SW-08`）

在現有 [services/gabfin/indicators/engine.py](../../../services/gabfin/indicators/engine.py)（16 項基礎指標）上，新增以下美股波段核心指標，維持 O(1) 增量更新與「seed == full recompute」不變式：

| 新指標 | 參數 | 用途與對應流派 |
|---|---|---|
| `ema_10`, `ema_21` | `10`, `21` | Qullamaggie / JLaw 強勢股短中期動態支撐與移動停利線 |
| `sma_50`, `sma_150`, `sma_200` | `50`, `150`, `200` | Minervini / JLaw Stage 2 趨勢樣板核心均線 |
| `sma_200_slope` | `lookback=20` | 確認 200 日均線至少連續 1 個月呈上升趨勢 |
| `week52_position` | `window=252` | 計算距離 52 週低點漲幅（需 ≥ +30%）與距離 52 週高點回撤（需 ≤ 25%） |
| `volume_ratio_50` | `window=50` | 當日量 ÷ 50 日均量（偵測 VCP 量能枯竭 < 0.7x 與突破放量 ≥ 1.5x） |
| `relative_strength_spy` | `windows=(63,126,252)` | 個股對 SPY 的加權相對強度（RS 曲線與動能評分，判斷是否為市場領漲股） |
| `vcp_tightness` | `short=10, long=50` | 量化波動壓縮指標：`ATR10/Close` 與 `10D高底幅` 相對 `50D高底幅` 的收縮比率 ＋ 收縮次數計數 |

---

## 4. 首批 5 套風格互補美股波段策略（`SW-09`）

在 `SW-03` 完成既有 3 套簡單基準（`trend` / `mean_reversion` / `long_short`）＋ AI 對照實測後，於 `services/gabfin/strategies/` 新增以下 **5 套具明確金融邏輯、涵蓋不同盤勢的美股波段策略**：

### 策略 1：`stage2_vcp_breakout`（JLaw / Minervini 趨勢收縮突破）
- **核心前提（Stage 2 濾網）**：`Close > SMA50 > SMA150 > SMA200`、`SMA200` 20 日斜率 > 0、距 52 週低點 ≥ +30%、距 52 週高點 ≤ 25%、`RS vs SPY` 為正。
- **形態與買點**：偵測至少 2 段高點回撤遞減收縮（或近 10 日區間振幅收窄至近 50 日的 ≤ 40% 且近 5 日出現量能枯竭 `vol < 0.75 * vol_sma50`），收盤突破近 10 日樞軸高點且放量（`vol ≥ 1.4 * vol_sma50`），次日開盤進場。
- **硬停損與出場**：硬停損設於 `max(最後收縮區間低點, 進場價 × (1 - 7%))`；持倉後若獲利達 +2R 可上移保本，最終以跌破 `EMA21` 或最長持有天數（如 40 交易日）出場。

### 策略 2：`qullamaggie_flag_breakout`（高動能旗形突破）
- **核心前提**：過去 1–3 個月具領先漲幅（例如 63 日報酬 ≥ +20% 且處於 `EMA10 > EMA21 > SMA50` 多頭排列）。
- **形態與買點**：急漲後進入 5–20 日橫盤緊縮整理（高低點波動收窄、量縮、價格貼近 `EMA10/21`），突破整理上緣次日開盤進場。
- **硬停損與出場**：硬停損設於進場日/整理區低點（上限 `1 × ATR14` 或 6%）；採 `EMA10` / `EMA21` 追蹤停利（收盤跌破次日開盤出清）。

### 策略 3：`donchian_trend_atr`（經典開源趨勢追蹤 — 對標海龜 / Alorse 趨勢派）
- **核心邏輯**：大盤 `SPY > SMA200` 環境濾網下，個股收盤突破 20 日（或 55 日）Donchian 通道上緣進場；以 `2 × ATR14` 設動態追蹤停損，或跌破 10 日（或 20 日）通道下緣出場。
- **定位**：高解釋性、低參數數量的純技術趨勢基準，用來檢驗複雜形態（VCP/旗形）是否真的勝過簡單突破。

### 策略 4：`rsi2_trend_pullback`（Larry Connors 多頭超賣均值回歸 — 震盪盤互補）
- **核心邏輯**：只做長期上升趨勢股（`Close > SMA200`），當短線急跌造成 `RSI(2) < 10`（或觸及布林下軌且未爆負面跳空）時，次日開盤進場撿反彈。
- **硬停損與出場**：當收盤站回 `SMA5`（或 `RSI(2) > 70`）獲利了結，搭配 `2.5 × ATR14` 防護停損與最長 10 交易日時間停損。
- **定位**：在趨勢策略容易來回打停損的盤整市提供負相關互補。

### 策略 5：`dual_momentum_rotation`（雙動能大盤防禦 — 初學者壓艙石）
- **核心邏輯**：每月月底（固定再平衡日）比較 `SPY`、`QQQ` 過去 6 個月與 12 個月超額動能（對比無風險利率/現金門檻）；若領先者動能為正則持有領先 ETF，若兩者皆為負則 **100% 退回現金避險**。
- **定位**：極低換手率、幾乎免盯盤、專門躲開 2022 級別大熊市，作為所有個股波段策略的「低回撤穩健基準」。

---

## 5. 統一回測擂台與 G7 評分標準（`SW-10`）

1. **公平考場設定（`BacktestConfig` 全策略完全相同）**：
   - 模擬本金：`USD 100,000`
   - 單筆風險上限：依既有 `risk/sizing.py` 規則（例如單筆停損虧損 ≤ 總資金 `1.0%`，單一標的倉位上限 ≤ `20%`）
   - 交易成本：佣金 `$0.005/股` ＋ 點差 `10 bps` ＋ 滑價 `5 bps` ＋（如有做空）借券年化 `3%`
   - 成交規則：收盤訊號 → 次一交易日開盤成交；同日觸及停損與停利 → **一律保守判先停損**
2. **記分板輸出（`runtime/backtests/swing-scoreboard-v1.json` + Markdown 報告）**：
   - 逐策略彙總：**總報酬、年化報酬（CAGR）、最大回撤（Max DD）、Sharpe、Calmar、勝率、盈虧比（Avg Win / Avg Loss）、Profit Factor、交易次數、對比買進持有 SPY 超額報酬**。
   - **分段健檢**：拆開「熊市段 / 牛市段 / 震盪段」與「個股貢獻集中度（檢查是否只靠 NVDA 一檔撐起全部獲利）」。
   - **AI 對照加分項**：在驗證集比較「純規則策略」vs「規則篩選 ＋ AI（JLaw Playbook）過濾低品質訊號」是否能提升勝率或降低回撤。
3. **G7 裁決標記**：
   - 嚴格區分 `PASSED_G7_CANDIDATE`（可進一步走治理批准進模擬盤）與 `RESEARCH_ONLY_REJECTED`（保留於實驗室供學習對照，禁止進執行器）。

---

## 6. 驗收測試要求（遵循 TDD 與 `workflow.md`）

- 每個新指標必測「增量更新 == 全量重算」與空值/暖身期邊界。
- 每個新策略必測 **No-Lookahead Invariant**（截斷序列測試：第 `t` 天訊號不受 `t+1..N` 價格影響）、**停損優先契約**、與 **零 `gabfin.oms` / broker 匯入隔離**。
- 實作完成後由**不同供應商的高階模型**執行一次獨立唯讀 Quant/Code Review，專門抓未來函數、除零/Decimal 精確度與倖存者偏差漏洞。

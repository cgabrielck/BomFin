---
video_id: "gX8FjjKR7ec"
youtuber: "quant-swing-balance"
channel: "@QuantifiedStrategies"
title: "I Backtested 6 Larry Connors Strategies (Results Revealed)"
url: "https://www.youtube.com/watch?v=gX8FjjKR7ec"
published_at: "2023-06-21"
duration_seconds: 513
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "03-entry-exit-execution"
tags: ["LarryConnors", "MeanReversion", "RSI2", "Double5", "BollingerPercentB", "200SMA", "SPY", "QuantBacktest"]
raw_transcript_path: "runtime/youtube-transcripts/quant-swing-balance/clean/gX8FjjKR7ec.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **Larry Connors 六套經典均值回歸（Mean Reversion）策略在 2010 年出版後逾十年的樣本外回測依然有效，核心支柱是「`Close > 200SMA` 牛市濾網 ＋ 極短線超賣買入 ＋ 反彈即走」**：Quantified Strategies 針對 `SPY`（S&P 500）回測自 1985 年以來的六套改良版 Connors 短線策略（Double 5、連跌日策略、Bollinger `%B`、`R3`、`RSI(5) 30/50`、三日高低點下移），全部最大回撤（Max Drawdown）均壓制在 **`<= 14%`** 且回撤修復極快。
2. **極高勝率（`76%–88%`）與極低資金佔用率（Time in Market 僅 `4.57%–28%`）使其成為動能突破系統的理想互補器**：例如 `R3` 策略（`RSI(2)` 連跌 3 日且 `< 20`）勝率高達 **`88%`**、單筆平均獲利 **`1.16%`**，卻有 **`95.43%`** 的時間持現觀望；`RSI(5) < 30` 策略年化 `6.1%`，但因資金佔用不到 `12%`，風險調整後報酬（Annual Return / Exposure）高達近 **`52%`**。
3. **單一均值回歸策略勝出，但「把六套同質均值回歸策略疊成一個組合」反而劣化單筆期望值**：將六套高度相關的 `SPY` 抄底策略合併交易時，總曝險僅升至 `23.8%`、年化 `6.3%`、勝率 `76%`，但因訊號重疊在同類下跌日，平均獲利縮小且極端下跌時的虧損交易惡化——真正的組合分散必須跨機制（例如「順勢動能突破 ＋ 極短線超賣均值回歸」），而非複製六個相似的超賣指標。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **全策略共通大盤環境濾網（Bull Regime Filter）**：
  - 標的：`SPY`（S&P 500 ETF），日線收盤價必須滿足 **`Close > SMA(200)`**（確保僅在長期多頭趨勢中逢急跌承接，避開熊市主跌段接飛刀）。
- **六套可程式化進出場規則與回測統計**：
  1. **改良版 Double 5（原 Double 7 縮短週期以增加樣本數）**：
     - 進場：`Close > SMA(200)` 且 `Close == LowestClose(5)`（創 5 個交易日收盤新低）。
     - 出場：`Close == HighestClose(5)`（創 5 個交易日收盤新高）。
     - 表現：共 `352` 筆交易，單筆平均獲利 **`0.65%`**，最大回撤 **`14%`**。
  2. **Multiple Days Down 連跌買入策略**：
     - 進場：`Close > SMA(200)` 且 `Close < SMA(5)`，且過去 5 個交易日中至少有 `4` 日下跌。
     - 出場：`Close > High[1]`（收盤價高於昨日最高價即獲利了結）。
     - 表現：單筆平均獲利 **`0.55%`**，年化報酬 `4%`，市場曝險時間僅 **`10%`**。
  3. **Bollinger `%B(5, 2.0)` 連續超賣策略**：
     - 指標設定：5 日布林通道、2 倍標準差計算 `%B`（衡量收盤價位於上下軌之相對位置，性質近似 `IBS`）。
     - 進場：`Close > SMA(200)` 且 `%B < 0.2` **連續 3 個交易日**。
     - 出場：`Close > High[1]`。
     - 表現：共 `55` 筆交易，勝率 **`87%`**，單筆平均獲利近 **`1.0%`**（盈虧比約 `1:1`）。
  4. **Connors `R3` 極短線 `RSI(2)` 策略**：
     - 進場：`Close > SMA(200)` 且 **`RSI(2)` 連續 3 日下降** 且當日 **`RSI(2) < 20`**。
     - 出場：反彈轉強訊號出場（標準 Connors 規則為 `RSI(2) > 70` 或收盤高於前日高點）。
     - 表現：共 `94` 筆交易，勝率 **`88%`**，單筆平均獲利 **`1.16%`**，市場曝險時間僅 **`4.57%`**（逾 `95%` 時間空倉可用於其他策略）。
  5. **`RSI(5)` 30 / 50 區間回歸策略**：
     - 進場：`Close > SMA(200)` 且 **`RSI(5) < 30`**。
     - 出場：**`RSI(5) > 50`** 向上穿越時平倉。
     - 表現：年化報酬 **`6.1%`**，曝險時間 `< 12%`，風險調整後曝險報酬率近 **`52%`**，且平均獲利略大於平均虧損。
  6. **3-Day High-Low 三日高低點連降策略**：
     - 進場：`Close > SMA(200)` 且當日 `High` 與 `Low` 同時連續 `3` 個交易日下移（`High < High[1] < High[2] < High[3]` 且 `Low < Low[1] < Low[2] < Low[3]`）。
     - 出場：反彈收高出場，年化報酬 `3.6%`（絕大部分時間空倉）。
- **組合配置禁令（Anti-Correlation Rule）**：
  - 禁止將多套同質指數均值回歸策略同時滿倉疊加於同一標的（高度相關會放大尾部同步虧損）；應挑選 `1` 套高效率均值回歸策略（如 `R3` 或 `RSI(5) < 30`），與趨勢追蹤／成長股突破策略共享閒置現金。

## 交易心態與初學者避坑提醒

- **別把「高勝率無硬性窄止損的指數 ETF 均值回歸」直接套用在單一小型題材股**：`SPY` 不會歸零且具備成分股汰弱留強機制，因此 `Close > 200SMA` 下買急跌能維持 `80%+` 勝率與 `14%` 內回撤；個股可能因財報暴雷永久破底，絕不可無止損硬扛。
- **期貨槓桿陷阱**：雖然相同邏輯可遷移至股指期貨（如 `ES` / `MES`），但必須先以自身資金與保證金規則獨立回測最大連續不利波動，避免在 `14%` 回撤期遭強制平倉。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[01:02]** "When the close is above the 200-day moving average and closes at a 5-day low, we buy. We sell when the close is at a 5-day high... 352 trades in total, average gain per trade is 0.65%, and drawdowns are moderate at max 14%."（當收盤高於 200MA 且創 5 日收盤新低時買入、創 5 日收盤新高時賣出；352 筆交易平均賺 0.65%，最大回撤僅 14%。）
- **[03:54]** "R3 Strategy: The close must be above the 200-day moving average... The 2-day RSI must have fallen for 3 days in a row, and today's value must be below 20... Win rate is 88% and average gain per trade is 1.16%, with market exposure of only 4.57%."（R3 策略要求收盤在 200MA 之上、RSI(2) 連跌 3 天且低於 20；勝率達 88%、單筆均賺 1.16%，且資金曝險僅 4.57%。）
- **[04:46]** "We enter when close is above the 200-day moving average and 5-day RSI is below 30, sell when 5-day RSI crosses 50... annual returns of 6.1% despite being invested less than 12% of the time—a risk-adjusted return of almost 52%."（收盤高於 200MA 且 RSI(5) < 30 買入、升穿 50 賣出；不到 12% 曝險時間創造 6.1% 年化，風險調整後報酬近 52%。）
- **[07:18]** "You can't trade all six strategies as a portfolio of strategies because they are pretty similar and don't complement each other well... average winning trade goes down and losing trades become worse."（切勿將六套同質均值回歸策略當成投資組合一起跑，訊號高度重疊會拉低平均獲利並惡化虧損交易。）

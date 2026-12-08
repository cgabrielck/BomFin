---
video_id: "UkoTdKV65yk"
youtuber: "quant-swing-balance"
channel: "@QuantifiedStrategies"
title: "3 Mean Reversion Strategies (Backtested)"
url: "https://www.youtube.com/watch?v=UkoTdKV65yk"
published_at: "2023-04-26"
duration_seconds: 302
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "03-entry-exit-execution"
tags: ["MeanReversion", "IBS", "WilliamsR", "RSI", "XLP", "FXI", "SPY", "BearMarketVolatility"]
raw_transcript_path: "runtime/youtube-transcripts/quant-swing-balance/clean/UkoTdKV65yk.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **均值回歸（Mean Reversion）是股票市場最易摘取的「低垂果實（Low-Hanging Fruit）」，但在其他大宗商品／外匯資產未必適用**：由於程式交易與指數再平衡機制，全球主要股市與高流動性產業 ETF 在**日線級別（Daily Timeframe）**呈現顯著的「急跌後反彈、急漲後回吐」特性。
2. **三大最佳均值回歸指標為 `IBS`（Internal Bar Strength）、短週期 `RSI` 與 `Williams %R`**：以 `XLP`（必需消費品 ETF）做多急跌，僅用 **`28%`** 的市場曝險時間便創造 **`6.7%`** 年化報酬（幾乎追平買進持有的 `6.8%`，風險調整後報酬達 **`23.6%`**）；`SPY` 極簡日線急跌策略自 1993 年起僅用 **`19%`** 曝險時間即獲 **`8.8%`** 年化報酬（逼近買進持有的 `9.5%`）。
3. **兩大反直覺量化實證結論：「均值回歸在熊市高波動期賺最多」且「做多遠優於放空」**：股市長期具備向上偏誤（Upward Drift），放空均值回歸難度極高（僅如中國大型股 `FXI` 等區間震盪市場在 2008 年後放空策略有效，可作為多頭部位的分散對沖）；而在熊市中因恐慌波動率劇增、死貓跳反彈幅度極大，嚴守快速出場規則的短線均值回歸反而表現最佳。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **適用時間框架與標的篩選濾網**：
  - **最佳週期**：統一採用 **日線圖（Daily Bars）**。
  - **核心指標庫**：
    - **`IBS`（Internal Bar Strength）**：`(Close - Low) / (High - Low)`（收盤貼近當日最低價如 `< 0.2` 代表日內極度超賣；貼近最高價如 `> 0.8` 代表超買）。
    - 短週期 **`RSI`** 與 **`Williams %R`**。
- **三套跨 ETF 實證策略模板（2012–2013 年發表後逾十年樣本外追蹤）**：
  1. **防禦型產業做多均值回歸（`XLP` Consumer Staples ETF）**：
     - 邏輯：防禦性板塊下跌偏離均值後買入、反彈轉強即賣出。
     - 統計表現：`457` 筆交易，單筆平均報酬 **`0.38%`**，年化報酬 **`6.7%`**，市場曝險時間僅 **`28%`**，風險調整後報酬 **`23.6%`**。
  2. **非美震盪市場做空均值回歸對沖（`FXI` 中國大型股 ETF，基於 `IBS`）**：
     - 邏輯：利用 `FXI` 2008 年後缺乏長期牛市趨勢、反覆衝高回落的特性，於 `IBS` 極端高位放空、回落平倉。
     - 組合角色：因與美股多頭部位負相關／低相關，可作為多頭組合的空方分散來源（注意：2008 年前單邊大牛市期間不適用）。
  3. **`SPY` 極簡日線抄底時間止損／強勢出場法（1993–2023）**：
     - 進場：日線出現顯著短期超賣回檔訊號時於收盤買入。
     - 出場（二選一先到為準）：**`Close > High[1]`（收盤價高於前一日最高價，趁反彈強勢秒走）**，或 **持有滿 `5` 個交易日強制時間出場（Time Stop）**。
     - 統計表現：年化報酬 **`8.8%`**（對比 Buy & Hold `9.5%`），但市場曝險時間僅 **`19%`**（逾八成時間空倉避開系統性長跌風險）。

## 交易心態與初學者避坑提醒

- **均值回歸必須搭配「賣在強勢（`Close > Yesterday's High`）＋ 嚴格時間出場（如 `5` 天）」**：均值回歸吃的是急跌後的流動性反抽（Snapback），一旦反彈過昨日高點或超過 5 天仍彈不起來，代表短線超賣紅利已耗盡，戀戰不走會把短線反彈單變成深套長倉。
- **切勿在強勢成長股主升段亂空超買**：股市整體有長期向上偏誤，除非在特定長期箱型市場（如 2008 後的 `FXI`）並經完整回測驗證，否則貿然放空高 `IBS`／高 `RSI` 標的極易遭軋空。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[01:46]** "XLP: The 457 trades returned 0.38% per trade and annual returns of 6.7%, compared to buy and hold's 6.8% despite being invested only 28% of the time. The risk-adjusted return is 23.6%."（XLP 策略 457 筆交易單筆均賺 0.38%，僅 28% 時間在場內便取得 6.7% 年化報酬，風險調整後報酬達 23.6%。）
- **[02:57]** "We consider the IBS, Relative Strength Index, and the Williams Percent R as the best mean reversion indicators... In all our strategies we use the daily time frame."（IBS、RSI 與 Williams %R 是最佳的三大均值回歸指標，且回測證明日線是最佳時間框架。）
- **[03:38]** "SPY... sell when the close is higher than yesterday's high or after 5 trading days... 8.8% annual returns compared to buy and hold's 9.5%, despite being invested only 19%."（SPY 策略在收盤高於昨日高點或持有滿 5 個交易日時出場，僅用 19% 曝險時間即創造 8.8% 年化複利。）
- **[04:12]** "Believe it or not, our backtests reveal that mean reversion works best during a bear market—the reason is increased volatility. And long works better than short."（反直覺的是，回測顯示均值回歸在熊市表現最好，因為波動率放大帶來劇烈反抽；同時做多依然顯著優於放空。）

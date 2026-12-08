---
video_id: "nm8iNDjHRoE"
youtuber: "qullamaggie"
channel: "@Qullamaggie"
title: "My scanning process and scans"
url: "https://www.youtube.com/watch?v=nm8iNDjHRoE"
published_at: "2017-03-13"
duration_seconds: 901
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "01-stock-selection"
tags: ["Qullamaggie", "TC2000", "StockScanning", "ADR20", "TrendIntensity", "RecentIPO", "MomentumWatchlist"]
raw_transcript_path: "runtime/youtube-transcripts/qullamaggie/clean/nm8iNDjHRoE.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **Qullamaggie（Kristjan Kullamägi）選股引擎的第一道鐵律是用 `ADR%`（平均日內振幅百分比）剔除牛皮慢股**：不同於以美元絕對金額計算、且會被隔夜跳空扭曲的 `ATR`，`ADR(20)` 只衡量日內高低振幅百分比（例如 `FB` 僅 `1.06%`、`NFLX` `1.49%`，而高波動股可達 `2.63%` 甚至更高）；基礎池強制要求 **`Price >= $1`、`Volume >= 40,000`、日成交額 `Dollar Volume >= $1.5M`、`ADR(20) >= 2.2%`**，只把資金與注意力放在真正會跑的股票上。
2. **盤後／盤前五大常駐掃描器（Nightly / Weekly Scans）同時覆蓋強勢突破、次新股、極端放空與超跌反轉**：包含（1）**過去 1 個月漲幅排名前 `3%` 最強股（Biggest 1-Month Gainers）**、（2）**Stockbee 趨勢強度 `Trend Intensity (TI65) > 108`**、（3）**上市未滿 1 年的次新股（Recent IPOs `< 1 year`，技術形態與動能特別乾淨）**、（4）**5 日暴漲股（5-Day Gainers，尋找拋物線過熱放空標的）**、以及（5）**過去 1–2 年最弱前 `3.45%` 慘跌股（在大盤見底後抓從雙位數跌至 `$1` 附近的翻倍底部反轉）**。
3. **盤中即時動能雷達（Intraday Scans）與生技二元事件避險原則**：將夜盤篩出的候選股匯入 `Today's Momentum Watchlist`，盤中掃描「當日高點 `> 昨日收盤價`」且「當日漲幅已達自身 `ADR` 之 **`55%`** 以上」（另設全市場小型股盤中 **`+7%`** 帶新聞突破掃描）；同時嚴格迴避即將公佈臨床數據（Data Release）的生技股重倉隔夜，以免遭遇 `-50%` 跳空腰斬賭局。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **基礎流動性與波動率母池濾網（Base Universe Filter）**：
  - `Price >= $1.00`
  - `AvgVolume >= 40,000` 股，且日均成交金額 **`Dollar Volume >= $1,500,000`**（核心強勢股掃描進一步拉高成交額與 `ADR` 門檻）
  - **`ADR%(20) >= 2.2%`**（20 日平均日內高低振幅百分比，過濾低波動權值股；外國 `ADR` 存託憑證於 TC2000 獨立建表掃描）。
- **五大收盤後選股掃描模組（End-of-Day / Weekly Scans）**：
  1. **單月最強動能突破池（1-Month Leaders）**：過去 1 個月股價漲幅排名位於全市場**前 `3%`（97th percentile+）** ＋ 高成交額與高 `ADR%`。
  2. **趨勢強度池（Stockbee Trend Intensity）**：`TI65`（65 日趨勢強度指標）**`> 108`** ＋ 流動性與 `ADR%` 濾網。
  3. **次新股動能池（Recent IPOs）**：篩選 `1-Year Price Growth == null`（即掛牌交易未滿 `252` 個交易日／1 年之新股，約百餘檔），專抓上市首年乾淨突破。
  4. **5 日極端強勢池（5-Day Gainers — Short Watchlist）**：過去 5 個交易日急漲股，作為次日／第三日過熱轉弱放空觀察名單（反向 `5-Day Losers` 偶爾提供短線均值回歸做多機會）。
  5. **1–2 年深跌轉機池（1Y / 2Y Biggest Losers）**：篩選過去 1 年與 2 年跌幅最深的前 **`3.45%`** 股票，於大盤週期見底後捕捉低價倍數反彈。
- **盤中突破觸發掃描（Intraday Early Breakout Triggers）**：
  - **觀察名單盤中異動**：`High > Close[1]` 且 `TodayChange% >= 0.55 * ADR%`（例如 `ADR = 10%` 時，盤中漲逾 `+5.5%` 立即彈出提醒）。
  - **全市場小型股異動**：中小型股盤中漲幅 **`>= +7%`** 搭配催化新聞或帶量突破；低流通股若漲至關鍵整數關卡（如 `$10`）且成交量放大至 `> 1,000,000` 股，納入隔日放空觀察；第 `3` 次財報跳空（3rd Earnings Gap-Up）延續機率低，不予追高。
- **事件風險硬性出場規則（Binary Event Exit Rule）**：
  - 若持倉個股（特別是生技醫藥股）處於臨床試驗數據公佈窗口期（Data due any day），**當日收盤前強制賣出清倉**，絕不持大倉位賭隔夜 `-50%` 跳空風險。

## 交易心態與初學者避坑提醒

- **掃描器越簡單越好，真正的功夫是每天 20–30 分鐘按空白鍵快速翻閱數百張圖表訓練眼力**：指標參數用 `10 日`、`20 日` 或 `30 日 ADR` 差異極小，重點是用極簡條件把數千檔美股濃縮成幾十到一百檔高波動候選池，每天人工檢視結構緊縮度。
- **區分「第 1–2 次財報跳空」與「第 3 次末端跳空」**：趨勢前中期的缺口勝率高，連續第三次財報跳空往往已過度延伸、缺乏後續買盤跟進。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[00:45]** "Minimum price $1, volume 40,000, minimum dollar volume $1.5 million, ADR (average daily range in percent the past 20 days) is 2.2%... I like it to weed out the slower-moving stocks—I want stocks that have range."（最低股價 $1、成交量 4 萬股、日成交額 150 萬美元以上、過去 20 日 ADR 至少 2.2%——用 ADR 篩掉牛皮股，我只做有波動空間的股票。）
- **[03:04]** "I want the 3% strongest stocks in the past one month... And this is a pure high Trend Intensity scan (from Stockbee) where Trend Intensity is over 108, plus my liquidity and ADR criteria."（我篩選過去一個月表現最強的前 3% 股票，以及 Stockbee 趨勢強度指標大於 108 的高趨勢密度股。）
- **[08:52]** "Today's momentum watchlist scan: high of the day above yesterday's close, and today's move picks up stocks that are up at least 55% of their average daily range... Plus intraday micro/small-cap scans for stocks up at least 7% with news."（盤中動能掃描：當日高點高於昨收且漲幅達自身 ADR 的 55% 以上，外加盤中大漲 7% 以上帶新聞的中小型突破掃描。）
- **[12:48]** "They have biotech data any day—I'm definitely going to sell it today, because this thing could gap down 50% on bad data and I don't want to lose multiple five figures."（這檔生技股隨時可能公佈數據，我今天一定會賣掉——壞消息可能讓它隔夜跳空暴跌 50%，絕不能拿數萬美元去賭。）

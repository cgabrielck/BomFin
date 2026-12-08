---
video_id: "8QmuOlOprO8"
youtuber: "quant-swing-balance"
channel: "@QuantifiedStrategies"
title: "A QQQ Trading Strategy With a 3.94 Profit Factor"
url: "https://www.youtube.com/watch?v=8QmuOlOprO8"
published_at: "2026-10-09"
duration_seconds: 203
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "03-entry-exit-execution"
tags: ["QQQ", "ProfitFactor", "RSI3", "100EMA", "RollingVWAP", "PullbackSystem", "SubperiodValidation"]
raw_transcript_path: "runtime/youtube-transcripts/quant-swing-balance/clean/8QmuOlOprO8.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **三因子分工明確的 `QQQ` 波段拉回系統（1999–2026/09 共 `215` 筆交易）：獲利因子（Profit Factor）高達 `3.94`、勝率 `78.6%`、最大回撤減半至 `10.9%`**：不再盲目買進每一次 `RSI` 超賣，而是讓三個低相關條件各司其職——**`RSI(3)` 抓極短線急跌、`EMA(100)` 斜率確認中長期上升趨勢、`10 日滾動 VWAP` 確認價格相對近期成交量加權成本出現真實折價**。
2. **因子歸因消融實驗（Ablation Study）證明「趨勢斜率 ＋ 量價折價」的協同減震效果**：單靠 `RSI(3) < 22` 雖已獲利（Profit Factor **`2.27`**，最大回撤 `21.6%`），加入 `EMA(100)` 上升濾網後 PF 升至 **`3.08`**；當同時疊加 `10 日 Rolling VWAP` 折價 `1%` 條件後，Profit Factor 躍升至 **`3.94`**，且最大回撤由 `21.6%` 砍半至 **`10.9%`**（以固定 `$100,000` 倉位計約 `$10,943`）。
3. **跨三段歷史時期（含網路泡沫、金融海嘯、疫情與 2022 科技熊市）分段穩健性全數過關**：將 1999–2026 拆分為三個獨立子區間檢驗（包含 `2009–2017` PF **`3.29`**、`2018–2026/09` PF **`3.47`**），三個時期的 Profit Factor **全部維持在 `3.0` 以上**，證明並非單一牛市紅利產物。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **交易標的與週期**：`QQQ`（Nasdaq-100 ETF），**日線圖（Daily Bars）**。
- **日線滾動成交量加權均價（`RollingVWAP_10`）定義**：
  - 因日線回測不使用盤中當日 Session VWAP，改以每日典型價格 `TypicalPrice = (High + Low + Close) / 3` 乘以當日 `Volume`：
  - `RollingVWAP(10) = Sum(TypicalPrice * Volume, 10) / Sum(Volume, 10)`。
- **三合一進場條件（收盤同時滿足以下 3 條，於次一交易日開盤 `Next Open` 買入）**：
  1. **極短線動能超賣**：**`RSI(3) < 22`**。
  2. **中期趨勢向上濾網**：**`EMA(100) > EMA(100)[5]`**（當日 100 日指數移動平均線高於 5 個交易日前之數值，確保處於上升趨勢而非下跌趨勢中的反彈）。
  3. **量價成本折價濾網**：**`Close <= 0.99 * RollingVWAP(10)`**（收盤價低於 10 日滾動 VWAP 至少 **`1%`**，確認相對近期換手成本顯著便宜）。
- **出場規則**：
  - 當日線 **`RSI(3) > 55`** 收盤確認短線動能恢復後平倉出場。
- **回測績效基準（1999 – 2026/09，固定 `$100,000` 倉位）**：
  - 總交易次數：**`215` 筆**
  - 勝率（Win Rate）：**`78.6%`**
  - 獲利因子（Profit Factor）：**`3.94`**（對比單用 `RSI(3)` 為 `2.27`、`RSI(3) + EMA(100)` 為 `3.08`）
  - 最大回撤（Max Drawdown）：**`$10,943`（約 `10.9%`）**（對比單用 `RSI(3)` 為 `21.6%`）

## 交易心態與初學者避坑提醒

- **「指標多」不等於好，只有「正交分工（Orthogonal Roles）」的濾網才具備真實增益**：許多散戶同時疊加 `RSI`、`Stochastic`、`CCI` 三個都在量測同一件事的震盪指標，只會減少樣本卻無法降低回撤；本策略將震盪（`RSI`）、趨勢斜率（`EMA` 斜率）與量價折價（`Rolling VWAP`）三種獨立維度結合，才是把回撤腰斬的關鍵。
- **注意日線 `Rolling VWAP` 與看盤軟體預設日內 `VWAP` 不同**：實盤編寫訊號腳本時必須以日線 `TypicalPrice * Volume` 10 日滾動計算，切勿誤接分鐘線當日重置的 VWAP。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[00:08]** "These three indicators are doing different jobs: RSI looks for short-term weakness, the EMA tells us whether the broader trend is still moving higher, and the rolling VWAP tells us whether QQQ is trading unusually cheap compared with recent volume-weighted prices."（三個指標各司其職：RSI 找短線轉弱、EMA 確認大趨勢向上、滾動 VWAP 確認股價相對近期成交量加權均價出現折價。）
- **[00:46]** "The rules are simple: RSI(3) must be below 22, the 100-day EMA must be higher than it was 5 trading days ago, QQQ must close at least 1% below its 10-day rolling volume-weighted price. We buy at the next open and exit after RSI recovers above 55."（規則極簡：RSI(3) < 22、100EMA 高於 5 天前、QQQ 收盤低於 10 日滾動 VWAP 至少 1%，隔日開盤買入，待 RSI(3) 回升突破 55 出場。）
- **[01:28]** "RSI alone had a 2.27 profit factor. Adding the EMA improved it to 3.08... When both filters were used together, the profit factor rose to 3.94, and the drawdown fell from about 21.6% to 10.9%."（單靠 RSI 獲利因子為 2.27，加 EMA 升至 3.08，兩大濾網並用使獲利因子躍升至 3.94，最大回撤從 21.6% 降至 10.9%。）
- **[01:54]** "We split the sample... 3.29 in 2009 through 2017 and 3.47 from 2018 through September 2026. All three periods stayed above 3."（分段檢驗中，2009–2017 獲利因子 3.29、2018–2026/09 為 3.47，全部三個子時期皆穩居 3 以上。）

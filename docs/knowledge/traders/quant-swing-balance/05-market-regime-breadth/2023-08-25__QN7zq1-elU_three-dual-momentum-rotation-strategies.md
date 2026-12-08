---
video_id: "_QN7zq1-elU"
youtuber: "quant-swing-balance"
channel: "@QuantifiedStrategies"
title: "3 Dual Momentum Trading Strategies"
url: "https://www.youtube.com/watch?v=_QN7zq1-elU"
published_at: "2023-08-25"
duration_seconds: 544
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "05-market-regime-breadth"
tags: ["DualMomentum", "GaryAntonacci", "AssetRotation", "SPY", "TLT", "GLD", "RegimeFilter", "OutOfSample"]
raw_transcript_path: "runtime/youtube-transcripts/quant-swing-balance/clean/_QN7zq1-elU.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **雙重動能（Dual Momentum）結合「相對動能（強者恆強）」與「絕對動能（避險防禦）」，僅需月底換倉一次即可大幅壓低純持股的腰斬回撤**：學術與歷史實證顯示，股票與跨資產動能效應在 **`1–12 個月`（月線級別）** 回顧期最顯著；透過月底比較過去 `3 個月`（或 `12 個月`）報酬率，將資金輪動至表現最強的資產（美股 `SPY`、長債 `TLT`、黃金 `GLD` 或非美股市 `EFA`），無須主觀預測大盤頂底即可順勢切換攻守。
2. **「美股 vs 長債（`SPY / TLT`）」與「美股 vs 黃金（`SPY / GLD`）」三個月動能輪動長期年化達 `11.5%–12.8%`，但各有宏觀結構盲區**：2003 年起 `SPY / TLT` 輪動年化 **`11.5%`**、最大回撤 **`30%`**（遠低於買進持有），僅 2015 與 2022 兩年虧損；2005 年起 `SPY / GLD` 輪動年化 **`12.8%`**、平均持倉 `5 個月`、最大回撤 **`34%`**（優於 `SPY` 的 `55%`），但在 1980–2005 年黃金長熊期間表現低迷。
3. **Gary Antonacci 經典雙重動能出版後的樣本外警訊與「2022 股債雙殺」教訓**：Antonacci 書中回測至 1950 年雖大幅跑贏大盤 `4%`/年，但以 `SPY / EFA / AGG` 自 2004 年實測至今，年化僅約 **`6.1%`**，主因是 2022 年高通膨升息導致股債同步崩跌、產生近 **`30%`** 回撤（無處可躲）——再次印證量化鐵律：**「歷史回測還沒見過最壞的最大回撤（The worst drawdown is yet to come）」，防禦資產應納入現金／短債（T-Bills）而非僅靠綜合債券 `AGG` 或長債 `TLT`**。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **策略一：股債 3 個月動能輪動（`SPY` vs `TLT`）**：
  - 頻率：每月最後一個交易日收盤評估並換倉（Monthly Rebalance）。
  - 進場／持有規則：計算 `SPY` 與 `TLT` 過去 **`3 個月`（季報酬率）** 百分比漲跌幅，全倉買入報酬率較高者並持有下一個月。
  - 歷史表現（2003–2023）：`$100,000` 成長至 `$920,000`，年化 **`11.5%`**，最大回撤 **`30%`**（發生於 2022 股債同跌年）。
- **策略二：股金 3 個月動能輪動（`SPY` vs `GLD`）**：
  - 頻率與訊號：每月月底比較 `SPY` 與 `GLD` 過去 **`3 個月`** 百分比報酬率，做多較強者。
  - 歷史表現（2005–2023）：`$100,000` 成長至 `$920,000`，年化 **`12.8%`**，平均單次持有期約 **`5 個月`**，最大回撤 **`34%`**（對比同期 `SPY` 最大回撤 `55%`）。
- **策略三：Gary Antonacci 雙重動能（`SPY` / `EFA` / `AGG`）**：
  - 標的池：美股 `SPY`、非美已開發市場股票 `EFA`、美國綜合債券 `AGG`。
  - 月底決策樹：
    1. **絕對／避險動能檢驗**：比較回顧期內債券（`AGG`）與美股（`SPY`）的報酬率；若 **`Return(AGG) > Return(SPY)`**，下個月全倉持有防禦資產 `AGG`。
    2. **相對動能擇強**：若 **`Return(SPY) > Return(AGG)`**（風險資產佔優），則比較 `SPY` 與 `EFA`，全倉買入兩者中回顧期表現最佳之股票 ETF。
  - 樣本外表現（2004–2023）：`$100,000` 成長至 `$328,000`，年化 **`6.1%`**，2008 金融海嘯回撤溫和，但 2022 股債雙殺回撤近 **`30%`**。
- **參數穩健性（Anti-Curve-Fitting）檢驗規則**：
  - 有效動能回顧期與持有期應落在 **`1–12 個月`** 區間；若某策略僅在 `3 個月` 回顧期表現優異，換成 `1 個月` 或 `6 個月` 績效便大幅崩潰，即判定為過度擬合（Curve-Fitted），禁止實盤採用。

## 交易心態與初學者避坑提醒

- **簡單規則不等於輕鬆賺錢（Easy to implement ≠ Easy money）**：月底看一次月線雖然只需幾分鐘，但在如 2020 後或 2022 股債雙殺連續跑輸大盤的數年間，多數投資人會在黎明前放棄系統。
- **稅務摩擦成本（Tax Drag）**：頻繁跨資產換倉會觸發已實現資本利得稅，實務上優先配置於免稅或遞延稅務帳戶，或作為 GabFin 整體倉位曝險（Risk-On / Risk-Off）的宏觀體制儀表板（Regime Indicator）。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[00:54]** "At the end of every month, buy the ETF that has performed the best over the last three months percentage-wise... Momentum has historically worked best between three and twelve months."（每月底買入過去三個月百分比表現最佳的 ETF；歷史上動能效應在 3 到 12 個月回顧期表現最穩健。）
- **[03:45]** "If bonds performed better than SPY, then you buy bonds and hold it for the next month. If SPY performed better than bonds, then you buy the best-performing ETF of SPY and EFA."（若債券表現優於 SPY 則轉入債券避險一個月；若 SPY 優於債券，則買入美股 SPY 與非美股 EFA 之中最強者。）
- **[04:49]** "There was nowhere to hide in 2022 when both stocks and bonds crashed. This happens often when you are backtesting: the worst drawdown is yet to come."（2022 年股債雙殺時無處可躲——這是回測常見的殘酷真相：歷史上最嚴重的回撤往往還沒發生。）
- **[08:02]** "A strategy might work exceptionally well with a 3-month look-back period, but perform a lot worse with a 1- or 6-month period. Would you trust a setting of 3 months if this is the case?"（若某套動能策略只在 3 個月參數大賺，改為 1 個月或 6 個月就大幅衰退，代表參數過度擬合，絕不可輕信。）

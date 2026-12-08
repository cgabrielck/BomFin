---
video_id: "3Q9Be3jMArM"
youtuber: "quant-swing-balance"
channel: "@QuantifiedStrategies"
title: "A Massive SPY Indicator Study With an Unexpected Result"
url: "https://www.youtube.com/watch?v=3Q9Be3jMArM"
published_at: "2026-12-04"
duration_seconds: 295
language: "en"
transcript_source: "local_faster_whisper_large_v3"
category: "04-risk-position-sizing"
tags: ["OutOfSample", "HoldoutValidation", "Overfitting", "SPY", "KeltnerChannel", "PlusDI", "ResearchGovernance"]
raw_transcript_path: "runtime/youtube-transcripts/quant-swing-balance/clean/3Q9Be3jMArM.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **對 `SPY` 進行 `510` 個獨立指標的大規模審計實證：開發與驗證期排名第 1 的「最強聖杯指標」在真正封存的樣本外（Sealed Holdout）徹底失敗**：研究團隊不拿參數微調灌水，而是測試 `510` 個真正獨立的技術指標（跨通道、量能、週期、統計、波動率家族），僅 `184` 個通過驗證期（Validation），並在打開最後封存區間（**`2019/12 – 2026/09`**）前先行凍結 `5` 個不同機制的決賽指標。
2. **震撼對照——Validation 排名第 1 的 `Keltner Channel`（驗證期 Profit Factor 高達 `5.75`）在開封 Holdout 後 `5` 個持有週期有 `4` 個轉負**：`Keltner` 在 `3、5、10、20 日` 持有期全數虧損，成為決賽五強中唯一未通過最低標準的淘汰者；第 2 名 `Fisher Transform` 的中位數 Profit Factor 亦由驗證期的 **`> 4.0`** 大幅縮水至樣本外的 **`1.24`**。
3. **唯一在 `1、3、5、10、20 日` 五個持有期全數維持正報酬的乾淨倖存者是排名第 10 的 `+DI`（Plus Directional Indicator）**：`+DI` 在樣本外 5 日持有期 PF 約 **`2.00`**、20 日持有期（21 筆不重疊交易）平均報酬約 **`1.50%`**；此外 `Stochastic Momentum Index`（20 日均賺 `1.29%`、PF `1.64`）與 `Upside/Downside Volume` 皆通過 `4/5` 個持有期——核心結論不是「`+DI` 是萬能神指標」，而是**任何策略上線真倉前必須強制保留「一次都不能偷看的最終封存樣本（Final Sealed Holdout）」與「跨機制多樣性（Mechanism Diversity）」**。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **量化策略研發三段式防過度擬合（Anti-Overfitting Governance）標準流程**：
  1. **去重指標池審計（Audited Distinct Universe）**：禁止將同一指標的不同參數變體算作獨立策略（本研究審計 `440` 個原始指標 ＋ `70` 個擴充指標 = `510` 個真正獨立機制）。
  2. **開發期（In-Sample）→ 驗證期（Validation）雙層淘汰**：先篩掉無法通過驗證期的策略（`510 -> 184` 個存活，淘汰率 `63.9%`）。
  3. **強制機制多樣性凍結（Mechanism Diversity Freeze）**：在開啟最終樣本外數據前，從不同指標家族（通道、轉換震盪、動能、方向性指標、上下行量能）各選代表並**永久凍結名單與參數**，嚴禁事後偷換（如本研究排名第 5–7 的 `QSRSI`、`Starc Bands`、`DeMarker` 因機制重複不予重複入選）。
  4. **封存樣本外多週期壓力測試（Sealed Holdout Multi-Horizon Test，如 `2019/12 – 2026/09`）**：
     - 同時檢驗 **`1、3、5、10、20` 個交易日**（不重疊交易、扣除交易成本後）的報酬與 Profit Factor。
     - **淘汰紅線**：若如 `Keltner Channel` 僅 `1 日` 為正而 `3/5/10/20 日` 全數為負，即使開發／驗證期 PF 高達 `5.75`，仍判定為週期脆弱／體制失效，禁止配置實盤資金。
- **樣本外績效打折預算規則（Haircut Rule for Position Sizing）**：
  - 即便通過最終封存測試（如 `Fisher Transform` 通過 `4/5` 週期），驗證期中位數 PF `> 4.0` 在真實未知市場中亦會收斂至 **`~1.24–2.00`**；實盤部位規模與風險預算必須以**樣本外打折後的保守期望值**（而非回測排行榜第 1 名的華麗數字）計算。

## 交易心態與初學者避坑提醒

- **永遠警惕「回測冠軍幻覺（Rank #1 Illusion）」**：在數百個指標中挑出歷史回測第 1 名（如 `PF 5.75` 的 Keltner），極高機率挑到的是「最剛好貼合過去噪音」的幸運兒（Selection Bias / Winner's Curse）。若沒有封存 Holdout，交易者會在最有信心的時刻重倉踏入失效模型。
- **這正是 GabFin 為何將所有外部提取規則標記為 `extracted_unverified` 並要求獨立樣本外驗證的原因**：無論 YouTuber 或論文展示的回測多漂亮，未經封存區間與多持有期檢驗前，一律視為待驗證假設。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[00:00]** "We tested 510 distinct trading indicators on SPY. 184 made it through validation, 5 finalists were frozen before the last unseen period was opened, and the number 1 ranked indicator failed when the final holdout was finally revealed."（我們在 SPY 測試了 510 個獨立指標，184 個通過驗證期，開封最後未知數據前凍結了 5 個決賽指標，結果排名第 1 的指標在最終樣本外徹底失敗。）
- **[02:16]** "Plus Directional Indicator (+DI) was the cleanest holdout survivor. All 5 horizons were positive. The 5-day profit factor was about 2.00 and the 20-day average return was about 1.50% across 21 non-overlapping trades."（+DI 是最乾淨的樣本外倖存者，5 個持有週期全數正報酬，5 日獲利因子約 2.00，20 日平均報酬約 1.50%。）
- **[03:16]** "Fisher Transform... Validation median profit factor was above 4, while the holdout median was only about 1.24."（Fisher Transform 在驗證期的中位數獲利因子超過 4，到了最終樣本外中位數卻大幅收斂至約 1.24。）
- **[03:30]** "Before we opened the holdout, Keltner Channel was ranked number 1. Its validation profit factor was 5.75... Then we opened the final data. It failed. Only the 1-day horizon stayed positive; the 3-, 5-, 10-, and 20-day horizons were all negative... A strong development and validation result can still fail on genuinely unseen data."（開封前 Keltner 高居第 1、驗證期獲利因子達 5.75；打開最終封存數據後卻慘敗，3/5/10/20 日全數虧損——再強的開發與驗證結果，面對真正未見過的市場仍可能失效。）

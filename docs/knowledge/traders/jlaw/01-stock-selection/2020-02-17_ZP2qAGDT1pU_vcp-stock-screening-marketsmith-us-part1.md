---
video_id: "ZP2qAGDT1pU"
youtuber: "jlaw"
channel: "@jlawstock"
title: "神級交易員是這樣篩選股票的！VCP選股方法｜美股篇上集｜Volatility Contraction Pattern｜股票教學｜股票入門｜超績投資客 @jlawstock"
url: "https://www.youtube.com/watch?v=ZP2qAGDT1pU"
published_at: "2020-02-17"
duration_seconds: 1207
language: "yue"
transcript_source: "local_faster_whisper_large_v3"
category: "01-stock-selection"
tags: ["VCP", "Stage2", "TrendTemplate", "MarketSmith", "RelativeStrength", "SalesAcceleration", "PivotAlert"]
raw_transcript_path: "runtime/youtube-transcripts/jlaw/clean/ZP2qAGDT1pU.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **VCP 選股採「量化趨勢初篩 ＋ 肉眼形態精選」兩步法**：市面並無軟件能 100% 自動識別完美 VCP，第一步必須先篩出符合 Mark Minervini《超級績效》**Stage 2 趨勢樣板（8 大條件）**的長期上升股，因為脫離 Stage 2 的 VCP 形態極易失效。
2. **JLaw 在 Minervini 樣板上的 5 項進階收斂條件**：為將 550 檔初篩股濃縮至每日可快速審閱的約 170–212 檔高質標的，JLaw 將「距離 52 週高點」由 `<= 25%` 收緊至 `<= 15%`、剔除 `< $12` 低質股、要求 `50 日均量 > 25,000 股`、排除公用股（Utilities）與 ETF，並加入「上季營收增長 `>= 5%` 且連兩季營收增速加快（Sales Acceleration）」。
3. **為何基本面只篩營收增速而不篩 EPS 盈餘**：許多處於爆發搶市佔階段的高成長軟件股（Software）或生技股（Biotech，ASR 原文誤聽為「Fiat」）尚未扭虧為盈，若硬性要求當期 EPS 增長會錯殺這類超級飆股；營收連續加速更能捕捉早期成長動能。
4. **按產業分組（Industry Sort）鎖定強勢板塊，設 Pivot 到價警示分級出擊**：將篩出標的按行業排序即可一眼辨識當下資金最集中的領漲板塊；逐一用空白鍵看圖挑選右側緊縮標的、設定樞軸點（Pivot）突破警示，再依 RS 線斜率、毛利率與盈利預測分為優先級別（Grade），絕不盲目見突破就買。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **第一層：Mark Minervini Stage 2 趨勢樣板 8 大條件**：
  1. `Close > SMA150` 且 `Close > SMA200`。
  2. `SMA150 > SMA200`（註：逐字稿第 073 段口誤或 ASR 轉為「高於 250 天線」，緊接第 075、090、102 段皆明確為 `50 天 > 150 天 > 200 天線`）。
  3. `SMA200` 持續上升至少 `>= 1 個月`（最理想為 `>= 4–5 個月`；需人工看圖確認）。
  4. `SMA50 > SMA150` 且 `SMA50 > SMA200`。
  5. `Close > SMA50`。
  6. `Close >= 52 週低點 × 1.30`（較 52 週低點至少高出 `30%`）。
  7. `Close >= 52 週高點 × 0.75`（距離 52 週高點不超過 `25%`，越接近越好）。
  8. **IBD 相對強度評級（RS Rating，原文部分誤轉為 RX）**：書中底線 `>= 70`（理想 `80–90+`）；Minervini 實戰常用切分點為 `RS >= 89`（極嚴格時設 `>= 96`，但易篩出已過度延伸股；JLaw 建議若欲納入走勢較穩的大型股，可微調至 `RS >= 85`）。
- **第二層：JLaw 個人實戰優化濾網（將母體收斂至 ~170–212 檔）**：
  - **52 週高點距離收緊**：距離 52 週高點 `<= 15%`（拒絕回撤過深的標的）。
  - **最低股價門檻**：`Price >= $12`（Minervini 個人底線；若採 William O'Neil《笑傲股市》標準則為 `Price >= $20`）。
  - **基本面營收加速（Sales Acceleration）**：上一季銷貨增長 `>= 5%`，且**連續兩季銷貨增長率加速**（例如前季 `+8%` → 上季 `+10%` 通過；前季 `+12%` → 上季 `+2%` 剔除）。
  - **流動性與防滑價門檻**：過去 `50 天平均成交量 > 25,000 股`（避免買賣差價 Bid-Ask Spread 過闊，導致觸發 Stop Order 時買貴或止損多蝕 `1%–2%`〔原文第 255 段「1%10至2%」即 1% 至 2%〕）。
  - **類別排除**：剔除公用事業股（`Sector != Utility`）及 `ETF = No`（直接買強勢板塊領頭股必定跑贏該板塊 ETF）。
- **第三層：看圖分級（Grading）與突破確認**：
  - **A 級優先觀察特徵**：底部構築充分（如大半年）、波幅由大至小經歷 3 次收縮、上漲有大成交配合而拉回量縮、**RS 評級高（如 `>= 90`）且 RS 線同步向上或創高**、季度營收與盈利預測強勁。
  - **降級觀察特徵**：即使出現 VCP 或杯柄形態（Cup with Handle），若 `RS = 87` 偏低，或雖 `RS = 94` 但**近期 RS 線向下走弱（跑輸大市）**，僅列入次級觀察，突破時未必出手。
  - **突破量能實例**：首日突破成交量高於 50 日均量（如 `+7%`），次日正式擴大突破時成交量較 50 日均量暴增（如 `+114%`）。

## 交易心態與初學者避坑提醒

- **每日固定看圖流程優於盤中亂追**：善用工具將基本面與技術面整合於單一畫面，將每檔看圖審核壓縮至 1 分鐘內，在右側緊縮尚未突破前設好 Pivot Alert（如 `$99.72`、`$33.54`），避免突破後才事後追高。
- **RS 數值高不等於當下強勢**：必須同時檢查「RS 線（Relative Strength Line）」最新方向；若過去大漲墊高 RS 評級但近期 RS 線持續下彎，代表資金正在撤離或跑輸大盤。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[02:02]** 「Mark 書裏面強調，VCP 嘅股票必須要喺嗰隻股票處於 Stage 2（長期上升階段）嘅時候，嗰個形態先至係有效；換言之第一步就係要搵出處於 Stage 2 嘅股票。」
- **[06:01]** 「根據 Mark 本人操作，大多數情況以 RS 89 為 cutoff，更嚴格會 set 96 以上；但以我自己經驗 set 96 有時揀出嚟已經呈 extend（延伸）狀態，一般嚟講 89（或納入大型股調至 85）比較 make sense。」
- **[07:51]** 「我喺 Mark 基礎上改嘅準則：第一距離 52 周高位進一步收窄做唔超於 15%；第二剔除低於 12 蚊嘅 low quality 股；第三揀兩季連續銷貨增長加速（Sales Acceleration）且上季銷貨增長至少 5%。」
- **[10:27]** 「點解唔 set 盈餘（Earnings）增長？因為當你 set 盈餘條件，好容易排除咗未有盈餘但搶緊市場份額嘅高速成長股，譬如生物科技（Biotech）同好多 Software 公司。」
- **[13:30]** 「我通常撳按照 Industry 排序，咁就好清楚見到有乜嘢行業反覆出現——換言之呢啲 industry 處於強勢類別；搵出十幾隻 VCP 後我會再睇 RS 線方向同基本面分 Grade，到 Pivot 價位響 Alert 先決定買唔買。」

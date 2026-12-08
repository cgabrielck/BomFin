---
video_id: "RGpQXvvULFI"
youtuber: "traderlion"
channel: "@TraderLion"
title: "The ONLY Position Sizing Guide You'll EVER Need!"
url: "https://www.youtube.com/watch?v=RGpQXvvULFI"
published_at: "2024-07-25"
duration_seconds: 1541
language: "en"
transcript_source: "yt_manual_cc"
category: "04-risk-position-sizing"
tags: ["PositionSizing", "TraderStages", "StaircaseSizing", "DrawdownControl", "EdgeStacking", "ProgressiveExposure"]
raw_transcript_path: "runtime/youtube-transcripts/traderlion/clean/RGpQXvvULFI.txt"
verification_status: "extracted_unverified"
---

## 核心重點摘要（3–5 條白話版）

1. **「如果你的淨值曲線正在往下走，你根本沒有資格放大倉位（If you have a downward-trending equity curve, you haven't earned the right to size up）」**：TraderLion（Ray 與 Richard Moglen）將交易者分為三個演進階段——**Stage 1 新手期**（單筆上限嚴鎖 **`8%–10%`**、總持股 `< 10` 檔、強制設最大停損）、**Stage 2 暴賺暴賠過渡期**（單筆 **`12%–15%`**，專注壓低平均虧損）、**Stage 3 成熟大師期**（歷經多輪牛熊驗證後才擁有單筆 **`20%–30%`**、集中 `4–5` 檔的資格）；社群媒體最大毒藥就是讓第一年新手盲目模仿 30 年老手下 `30%` 重倉，瞬間引爆情緒失控與爆倉風險。
2. **「階梯式加減碼（Staircase Position Sizing）」數學模型：連贏 `3` 筆才升一階，連輸 `3–4` 筆或回撤逾 `5%–10%` 立即砍至 `1/8` 或 `1/16` 試單倉**：以 `$10,000` 帳戶（勝率 `45%`、平均獲利 `+10%`、平均停損 `-3%`）實證推演——開局連虧 3 筆 `$1,250`（`12.5%` 倉位）後，第 4 筆強制降至 `$625`（`6.25%` 倉位）；直到連贏兩筆 `+10%` 重返損益兩平之上，才依序爬回 `$937 -> $1,250 -> $2,500`，使連續 7 筆逆風虧損期的總回撤被大幅壓扁。
3. **同階段內的差異化下注——依「單一標的疊加之量化優勢數量（Number of Edges）」決定倉位等級**：例如 2020 年疫情底部的 `AMZN` 同時具備「大盤方向共振 ＋ `RS` 線領先股價創高 ＋ 修正期 `62%` 歷史相對強度統計優勢 ＋ 巨量突破樞軸」多重 Edge，才配得上動用個人上限 `30%` 倉位；若僅具備單一優勢，則降級為標準或輕倉（如 `15%–20%`）。

## 可量化交易規則（進場 / 濾網 / 停損 / 出場）

- **交易員三階段（Stage 1–3）單筆倉位上限與持股數硬約束**：
  - **Stage 1（淨值曲線向下／未建立多年穩定統計）**：
    - 單筆倉位上限：**`8% – 10%`**（絕對禁止 `20%–30%`）。
    - 總持股檔數上限：**`< 10` 檔**（禁止分散成 15+ 檔無法追蹤的雜亂組合）。
    - 晉級門檻：強制執行單筆最大停損（Max Stop-Loss Rule），直到淨值曲線跨越多個市場週期走出明確「更高的低點（Higher Lows）」。
  - **Stage 2（大賺後易回吐之過渡期）**：
    - 單筆倉位上限：**`12% – 15%`**，總持股 `< 10` 檔，核心任務是將平均虧損壓制到顯著小於平均獲利。
  - **Stage 3（具備完整正期望值與逆境砍倉紀律）**：
    - 單筆核心倉位：**`20% – 30%`**（集中持有 `4–5` 檔最強領頭羊；單筆 `>= 50%` 跳空風險過高不建議）。
- **階梯式動態倉位切換機（Staircase Sizing State Machine，以 `$10,000` 帳戶、`+10% / -3%` 為例）**：
  - **升階條件（Step-Up Trigger）**：連續 `2–3` 筆交易獲利（如 `3` 筆 `5%` 試單皆達成 `+8%` 目標，或從縮減倉位連贏回到前高／損益兩平之上），允許將下一筆倉位上調一階（例如 `5% -> 8%`，或 `$625 -> $937 -> $1,250 -> $2,500`）。
  - **降階條件（Step-Down Trigger）**：
    1. 帳戶自淨值高點回撤 **`> 5% – 10%`**，或
    2. 連續出現 **`3 – 4` 筆止損交易**（代表市況轉為震盪／空頭負回饋）。
    - **強制動作**：立即停止使用標準滿倉，將單筆測試倉位砍半再砍半（降至原標準倉位的 **`1/2`、`1/4`，嚴重逆風時降至 `1/8` 甚至 `1/16`**），直到試單重新獲利才准回升。
- **多重優勢加權定倉法（Edge-Stacking Position Sizing）**：
  - 計算進場訊號同時具備的獨立優勢數（1. 大盤趨勢順風、2. `RS` 線領先價格創高、3. 突破巨量 K 線、4. 板塊領漲）：
    - 僅 `1` 項優勢 → 基礎倉位（如上限之 `50%–65%`）。
    - `3+` 項優勢完全對齊 → 允許動用當前階段之最高單筆倉位上限（如 Stage 3 之 `25%–30%`）。
- **依交易風格鎖定單一均線出場框架**：
  - 短波段 Base-to-Base：沿上升 `21 EMA` 持倉；中線 Position Trader：沿上升 `50 SMA / 65 EMA` 持倉；長線 Stage Investor：沿上升 `200 SMA` 持倉。牛市給正常洗盤留空間，震盪市（Choppy Market）一旦走勢不對立即收緊停損零容忍。

## 交易心態與初學者避坑提醒

- **用滿倉去「測試市場水溫」等於財務自殺**：「覺得連輸四筆後下一筆一定會反彈」而維持全倉硬幹，是散戶在轉折頂部把一整年牛市利潤賠光的頭號元兇；試水溫只能用腳趾頭（`1/8` 或 `5%` 小倉），水暖了再下水。
- **永遠以「未來 3–4 年執行 500 筆交易」的統計視角看待單筆跳空**：即使順風期大倉位遭遇罕見 `-8%` 隔夜跳空止損（如範例第 24 筆交易），只要前面是靠階梯獲利一步步推升上來的，頂多只是退回第 20 筆交易的水位，完全不會傷及本金根基。

## 關鍵時間戳引文（[MM:SS] 原話重點）

- **[00:08]** "If you have a downward-trending equity curve, you haven't earned the right to size up... Keep it to 8 to 10%. Size magnifies emotion and yields poor decision-making."（如果你的淨值曲線正在往下走，你就還沒有贏得放大倉位的權利——乖乖鎖在 8%–10%，因為過大倉位只會放大情緒並導致糟糕決策。）
- **[04:35]** "If your drawdown from your highs is more than 5 to 10% already... and you're putting on full positions to test the market, that's insanity. If you have four losses in a row, you have to go from your full position size to an eighth or a sixteenth to test if the waters are warm enough to swim."（當帳戶已從高點回撤逾 5%–10% 或連輸 4 筆時，還用全倉去試盤簡直是瘋了——你必須降到全倉的 1/8 甚至 1/16 去測試市場水溫。）
- **[14:40]** "You test the market three times ($1,250 each) and the market says nope, nope, nope—now you reduce your position size to $625 (6%)... Once the market rewards you with two 10% gains back above breakeven, you've earned the right to scale back up ($625 -> $937 -> $1,250 -> $2,500)."（連試三筆 $1,250 皆停損後，立即縮倉至 $625；直到市場給你兩筆 +10% 正回饋回到損益兩平之上，才贏得逐階加回 $937、$1,250、$2,500 的權利。）
- **[22:08]** "Amazon coming out of the 2020 COVID correction had multiple edges: market pointing up, RS line making a new high before price, and massive volume above the pivot—those combined made it a 30% position instead of 20%."（2020 年疫情底部的 AMZN 同時具備大盤順風、RS 領先創高與巨量突破多重優勢，因此倉位從標準 20% 提升至滿格 30%。）

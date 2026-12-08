# 交易員 YouTube 逐字稿與多流派分類知識庫索引

本目錄收錄五大互補交易流派之公開 YouTube 頻道目錄、逐字稿狀態與結構化分類筆記（全頻道索引見 [catalog.json](catalog.json) 的 `channels.<youtuber>.videos`，以 YouTube `video_id` 查找）：

1. **[JLaw (`@jlawstock`)](https://www.youtube.com/@jlawstock/videos)**（粵語 `yue`）：2024 USIC 百萬美元真倉冠軍（`+353.9%`），主軸為 VCP、M.E.T.A. 多重優勢重疊、移動平均線與利潤軟墊風控。
2. **[Mark Minervini (`@TheRealMarkMinervini`)](https://www.youtube.com/@TheRealMarkMinervini/videos)**（英語 `en`）：兩屆 USIC 冠軍與 SEPA / VCP 創始人，涵蓋正期望值聖杯公式、形態失敗重置（Failure Reset）、週線賣壓真空與崩盤前廣度預警。
3. **[Qullamaggie (`@Qullamaggie`)](https://www.youtube.com/@Qullamaggie/videos)**（英語 `en`）：Kristjan Kullamägi，專精高 `ADR%` 強勢股突破、財報事件樞軸（`EP`）、開盤區間高低點（`ORH/ORL`）與拋物線力竭放空。
4. **[TraderLion (`@TraderLion`)](https://www.youtube.com/@TraderLion/videos)**（英語 `en`）：匯集 Stan Weinstein 四階段分析、`21 EMA` 波段管理、Minervini / Mark Ritchie II 漸進式曝險（2-for-1 法則）與交易員三階段階梯倉位模型。
5. **[Quantified Strategies (`@QuantifiedStrategies`, slug: `quant-swing-balance`)](https://www.youtube.com/@QuantifiedStrategies/videos)**（英語 `en`）：純規則化歷史回測與樣本外封存驗證（Larry Connors `RSI(2)`、雙重動能、`QQQ` 三因子拉回與 `510` 指標防過度擬合實證）。

| 優先級 | 用途 |
| --- | --- |
| `core_teaching` | 策略、選股、VCP、EP、進出場、回測或風控等優先轉錄教學片 |
| `market_recap` | 單期市況評論、直播雜談與其他非優先長片 |
| `short_clip` | Shorts 分頁或 90 秒內的短片 |

目錄以公開影片、Shorts 及直播分頁存檔為準。`currently_listed` 表示影片出現在最近一次完整掃描，既有轉錄紀錄隨目錄刷新保留。所有外部萃取筆記統一標記 `verification_status: "extracted_unverified"`，供 `PlaybookIndex` 唯讀檢索與後續樣本外驗證。

## 多頻道處理進度總覽（共 50 篇結構化筆記）

| 交易員頻道 (`youtuber`) | 語言 | 全頻道公開數 | 已轉錄集數（含 `core_teaching` 進度） | 已分類結構化筆記 | 失敗數 | 狀態 |
| --- | :---: | ---: | ---: | ---: | ---: | --- |
| JLaw (`jlaw` / `@jlawstock`) | `yue` | 111 | **30**（`core_teaching` **30 / 42**） | **30** | 0 | Phase B Batch 1–3 完成（含 M.E.T.A. EP1–EP4） |
| Mark Minervini (`mark-minervini` / `@TheRealMarkMinervini`) | `en` | 74 | **5**（代表性核心專題精選） | **5** | 0 | 核心 5 篇完成（`extracted_unverified`） |
| Qullamaggie (`qullamaggie` / `@Qullamaggie`) | `en` | 588 | **5**（`core_teaching` 精選，共 117 部候選） | **5** | 0 | 核心 5 篇完成（`extracted_unverified`） |
| TraderLion (`traderlion` / `@TraderLion`) | `en` | 807 | **5**（`core_teaching` **5 / 245**） | **5** | 0 | 核心 5 篇完成（`extracted_unverified`） |
| Quantified Strategies (`quant-swing-balance` / `@QuantifiedStrategies`) | `en` | 721 | **5**（量化回測與樣本外精選，共 187 部候選） | **5** | 0 | 核心 5 篇完成（`extracted_unverified`） |
| **合計（5 大頻道）** | — | **2,301** | **50** | **50** | **0** | **全數通過 `PlaybookIndex` 驗證** |

JLaw 彙整手冊與規則卡可另見 [波段交易手冊](jlaw/PLAYBOOK.md)、[原子規則卡](rule-cards/jlaw-vcp-cards.json) 與 [策略規則比較](jlaw/strategy-rules.json)。

## 主題分類目錄結構（`docs/knowledge/traders/<youtuber>/`）

| 分類資料夾 | 涵蓋主題 | JLaw | Minervini | Qullamaggie | TraderLion | Quant | 合計 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `01-stock-selection` | 選股條件、Stage 2 樣板、高 P/E 成長溢價、`ADR%`／`EP` 掃描與修正期新領頭羊 | 6 | 0 | 2 | 1 | 0 | **9** |
| `02-chart-patterns-vcp` | VCP 波動收縮、M.E.T.A. 四大趨勢線與 2+1 通道、Failure Reset、高窄旗形與 Stage Analysis | 5 | 1 | 1 | 1 | 0 | **8** |
| `03-entry-exit-execution` | 突破／拉回轉折買點、均線系統（10/20/21/50/200MA）、IPO 買賣時機、拋物線放空與 ETF 均值回歸 | 9 | 1 | 1 | 1 | 3 | **15** |
| `04-risk-position-sizing` | 8% 硬停損、禁止攤平、正期望值聖杯、漸進式曝險、階梯倉位模型與 510 指標樣本外防過度擬合 | 3 | 1 | 0 | 2 | 1 | **7** |
| `05-market-regime-breadth` | 大盤四大見頂訊號、50 年熊市八大見底訊號、閃崩前市寬背離預警與跨資產雙重動能輪動 | 4 | 1 | 0 | 0 | 1 | **6** |
| `06-mindset-postmortem` | 投資者 vs 交易員身分定位、冠軍心智紀律、套牢股機會成本與實盤錯單深度復盤 | 3 | 1 | 1 | 0 | 0 | **5** |
| `99-market-commentary-misc` | 單期盤勢評論與雜談（低權重，不混入永久規則） | 0 | 0 | 0 | 0 | 0 | **0** |

## 1. JLaw (`@jlawstock`) 已完成分類筆記清單（30 / 42 `core_teaching`）

| # | 上傳日期 | `video_id` | 主題分類 | 影片標題與分類筆記連結 | 轉錄來源 | 片長 |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 2020-02-17 | `ZP2qAGDT1pU` | `01-stock-selection` | [神級交易員是這樣篩選股票的！VCP選股方法｜美股篇上集｜Volatility Contraction Pattern｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/01-stock-selection/2020-02-17_ZP2qAGDT1pU_vcp-stock-screening-marketsmith-us-part1.md) | `local_faster_whisper_large_v3` | 20:07 |
| 2 | 2020-02-19 | `lsuiElNaN5o` | `01-stock-selection` | [最推薦的免費選股工具｜VCP選股方法｜美股篇下集｜Volatility Contraction Pattern｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/01-stock-selection/2020-02-19_lsuiElNaN5o_vcp-free-screener-finviz-us-part2.md) | `local_faster_whisper_large_v3` | 13:26 |
| 3 | 2020-03-04 | `2gN-aqv1jrg` | `01-stock-selection` | [股票暴賺就要選對最佳買股時機｜15分鐘學懂｜股票教學｜超績投資客 @jlawstock](jlaw/01-stock-selection/2020-03-04_2gN-aqv1jrg_stage-2-best-buying-timing-30wma.md) | `local_faster_whisper_large_v3` | 14:52 |
| 4 | 2020-04-18 | `PbcJ7M9LX3k` | `01-stock-selection` | [找出強勢爆升港股的實用方法｜VCP選股方法港股應用篇｜Volatility Contraction Pattern｜股票教學｜股票入門｜超績投資客 J Law](jlaw/01-stock-selection/2020-04-18_PbcJ7M9LX3k_vcp-stock-screening-hk-52week-high-marketsmith.md) | `local_faster_whisper_large_v3` | 15:59 |
| 5 | 2020-04-28 | `G_PCqoF_1ek` | `01-stock-selection` | [市盈率90%的人都用錯！結果輸大錢｜PE竟然是這樣用...？｜Price Earnings Ratio P/E｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/01-stock-selection/2020-04-28_G_PCqoF_1ek_pe-ratio-trap-high-pe-growth-premium.md) | `yt_manual_cc` | 16:12 |
| 6 | 2020-05-09 | `efYTowQA414` | `01-stock-selection` | [18分鐘看通股票基本分析！很多人用錯虧大錢｜新手老手必看｜股票教學｜股票入門｜超績投資客 J Law](jlaw/01-stock-selection/2020-05-09_efYTowQA414_corporate-lifecycle-five-stages-fundamental-analysis.md) | `local_faster_whisper_large_v3` | 17:39 |
| 7 | 2020-02-27 | `qBAcdEshRX8` | `02-chart-patterns-vcp` | [買中超強勢股票的3個交易技巧｜如何買在起漲時？｜VCP股價形態｜Volatility Contraction Pattern｜股票教學｜超績投資客 @jlawstock](jlaw/02-chart-patterns-vcp/2020-02-27_qBAcdEshRX8_vcp-three-techniques-buy-breakout.md) | `local_faster_whisper_large_v3` | 16:30 |
| 8 | 2020-03-28 | `EtGMlNU21Wc` | `02-chart-patterns-vcp` | [30分鐘學會股票技術圖！可能連老手都不知道的圖表秘技｜K線圖輕易上手｜全職交易者如何設置參數｜股票教學｜股票入門｜超績投資客 J Law](jlaw/02-chart-patterns-vcp/2020-03-28_EtGMlNU21Wc_chart-setup-sma-20-50-200-vcp-breadth-rs.md) | `yt_manual_cc` | 27:24 |
| 9 | 2023-10-04 | `zbb09zSKYts` | `02-chart-patterns-vcp` | [如何捕捉股價的關鍵轉折點？｜趨勢線 Trend Line 最完全教學｜終極股票交易課程｜多重優勢進場點 Multiple Edge Trading Area｜股票教學｜新手入門｜EP2｜J Law](jlaw/02-chart-patterns-vcp/2023-10-04_zbb09zSKYts_meta-ep2-four-trendlines-turning-points.md) | `yt_manual_cc` | 01:11:36 |
| 10 | 2023-11-21 | `BM3jm780w4Q` | `02-chart-patterns-vcp` | [反映買賣供求的股價運行模式｜Parallel Channel 平行通道 最完全教學｜新手老手都要知道｜終極股票交易課程｜多重優勢進場點 M.E.T.A.｜EP3｜J Law](jlaw/02-chart-patterns-vcp/2023-11-21_BM3jm780w4Q_meta-ep3-parallel-channel-2plus1-method.md) | `yt_manual_cc` | 46:23 |
| 11 | 2026-08-15 | `_lUJIHcbZBc` | `02-chart-patterns-vcp` | [【股票實操教學】股價升到阻力位，是否應該賣出持倉？@jlawstock](jlaw/02-chart-patterns-vcp/2026-08-15__lUJIHcbZBc_resistance-selling-vs-vcp-breakout-hold.md) | `local_faster_whisper_large_v3` | 04:45 |
| 12 | 2020-08-09 | `k_xW3EQI8uw` | `03-entry-exit-execution` | [股票快速獲利必學｜如何做短線交易｜Swing Trade 教學｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/03-entry-exit-execution/2020-08-09_k_xW3EQI8uw_swing-trading-five-rules-and-2r-discipline.md) | `local_faster_whisper_large_v3` | 17:01 |
| 13 | 2021-02-06 | `1_QYg9V5xqc` | `03-entry-exit-execution` | [錯失飆漲股不要高追！用拉回買入法｜Pullback Buy 完整股票教學｜股票入門｜投資理財｜超績投資客 @jlawstock](jlaw/03-entry-exit-execution/2021-02-06_1_QYg9V5xqc_pullback-buy-eight-rules-complete-guide.md) | `local_faster_whisper_large_v3` | 23:43 |
| 14 | 2023-07-19 | `vpKJoVtic_Y` | `03-entry-exit-execution` | [獲利最快的買賣時機：強勁趨勢發動時｜減少輸錢 更易賺錢｜別再浪費時間坐艇｜多重優勢進場點 Multiple Edge Trading Area｜終極股票交易課程｜20萬訂閱回饋｜EP1｜J Law](jlaw/03-entry-exit-execution/2023-07-19_vpKJoVtic_Y_meta-ep1-strong-trend-and-support-resistance.md) | `yt_manual_cc` | 01:43:24 |
| 15 | 2025-07-26 | `Q4Ersajf9qg` | `03-entry-exit-execution` | [99%散戶一直都用錯！移動平均線真正用法｜Moving Average 終極教學課程｜美國投資冠軍親授：超級回報率秘訣｜EP4｜J Law @jlawstock](jlaw/03-entry-exit-execution/2025-07-26_Q4Ersajf9qg_meta-ep4-moving-averages-usic-353pct-champion.md) | `yt_manual_cc` | 58:24 |
| 16 | 2026-07-25 | `yIZOvhDgKRg` | `03-entry-exit-execution` | [【股票實操教學】怎樣判斷強勢股是否已經「延伸」？@jlawstock](jlaw/03-entry-exit-execution/2026-07-25_yIZOvhDgKRg_how-to-judge-extended-leader-stock.md) | `local_faster_whisper_large_v3` | 04:19 |
| 17 | 2026-07-31 | `4UJvLrOYAMg` | `03-entry-exit-execution` | [【股票實操教學】如何判斷強勢股已經「見頂」？@jlawstock](jlaw/03-entry-exit-execution/2026-07-31_4UJvLrOYAMg_how-to-judge-leader-stock-topping.md) | `local_faster_whisper_large_v3` | 08:13 |
| 18 | 2026-08-07 | `YEqkRFxN1IU` | `03-entry-exit-execution` | [【股票實操教學】如何判斷領導股已經轉弱？｜沽空教學](jlaw/03-entry-exit-execution/2026-08-07_YEqkRFxN1IU_leader-stock-weakening-and-short-selling.md) | `local_faster_whisper_large_v3` | 05:38 |
| 19 | 2026-08-21 | `Myh-R2oald4` | `03-entry-exit-execution` | [【股票實操教學】如何區分強勢股是受大市拖累下跌還是升浪結束？@jlawstock](jlaw/03-entry-exit-execution/2026-08-21_Myh-R2oald4_market-drag-pullback-vs-trend-end.md) | `local_faster_whisper_large_v3` | 03:58 |
| 20 | 2026-11-18 | `-pVodnx1PK0` | `03-entry-exit-execution` | [【股票實操教學】Anthropic 上市在即｜新股IPO應該買入還是沽空？@jlawstock](jlaw/03-entry-exit-execution/2026-11-18_-pVodnx1PK0_ipo-base-entry-vs-short-timing.md) | `yt_manual_cc` | 08:53 |
| 21 | 2020-03-09 | `h8DAT_tvGBc` | `04-risk-position-sizing` | [很多人做卻會輸爆的投資：月供股票/基金/懶人投資法/平均成本法/抄底/傻瓜無腦投資法...股市暴跌你更須小心｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/04-risk-position-sizing/2020-03-09_h8DAT_tvGBc_averaging-down-dca-crash-trap-and-drawdown-math.md) | `yt_manual_cc` | 10:18 |
| 22 | 2020-03-13 | `5LZ2hvTD5e4` | `04-risk-position-sizing` | [股票暴跌虧損很多怎麼辦？3招助你快速谷底翻身｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/04-risk-position-sizing/2020-03-13_5LZ2hvTD5e4_eight-percent-stop-and-drawdown-recovery.md) | `local_faster_whisper_large_v3` | 17:03 |
| 23 | 2021-01-30 | `34W10kFBC0U` | `04-risk-position-sizing` | [海龜派交易法 年回報80%是如何練成的｜超績投資客 J Law 研究部 MC｜股票分析｜股票教學｜股票入門 @jlawstock](jlaw/04-risk-position-sizing/2021-01-30_34W10kFBC0U_turtle-trading-expectancy-and-position-sizing.md) | `local_faster_whisper_large_v3` | 16:22 |
| 24 | 2020-03-19 | `RDJSqFoyegc` | `05-market-regime-breadth` | [如何準確判斷股市見底？過去50年熊市都會出現的8大入市信號｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/05-market-regime-breadth/2020-03-19_RDJSqFoyegc_eight-bear-market-bottom-signals-50-years.md) | `yt_manual_cc` | 31:03 |
| 25 | 2020-04-04 | `eayF-Xc9S2g` | `05-market-regime-breadth` | [股市下跌前4大見頂訊號！從此學會及時賣出離場｜股票教學｜股票入門｜超績投資客 J Law](jlaw/05-market-regime-breadth/2020-04-04_eayF-Xc9S2g_four-market-topping-signals-and-exit-rules.md) | `local_faster_whisper_large_v3` | 25:52 |
| 26 | 2020-09-19 | `YEhOJaQqhZQ` | `05-market-regime-breadth` | [股市調整時長期贏家會做什麼？｜學會了你以後會愛上市場下跌｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/05-market-regime-breadth/2020-09-19_YEhOJaQqhZQ_market-correction-playbook-and-progressive-exposure.md) | `local_faster_whisper_large_v3` | 15:20 |
| 27 | 2025-04-04 | `MoVU4tpLmIU` | `05-market-regime-breadth` | [美國投資冠軍避開股災的預判方法，同場加映熊市保命策略 @jlawstock](jlaw/05-market-regime-breadth/2025-04-04_MoVU4tpLmIU_crash-prediction-and-bear-market-survival.md) | `local_faster_whisper_large_v3` | 12:04 |
| 28 | 2020-03-24 | `MVDdSmy7wd0` | `06-mindset-postmortem` | [股票大幅虧損，沽出又怕馬上反彈？套牢股票應如何處理｜我每次反勝全靠這策略和心法｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/06-mindset-postmortem/2020-03-24_MVDdSmy7wd0_handling-trapped-losers-and-opportunity-cost.md) | `local_faster_whisper_large_v3` | 11:50 |
| 29 | 2020-05-30 | `W1dAj4VXgTE` | `06-mindset-postmortem` | [股市輸錢四大致命傷！連補救策略｜新手老手必看｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/06-mindset-postmortem/2020-05-30_W1dAj4VXgTE_four-fatal-trading-mistakes-and-remedies.md) | `local_faster_whisper_large_v3` | 13:56 |
| 30 | 2020-07-26 | `Cmy-cgSxVWM` | `06-mindset-postmortem` | [最糟糕是股票套牢後：被迫做長線投資者！如何找出適合你的股票投資策略？｜股票教學｜股票入門｜超績投資客 @jlawstock](jlaw/06-mindset-postmortem/2020-07-26_Cmy-cgSxVWM_investor-vs-trader-identity-and-compounding.md) | `yt_manual_cc` | 09:13 |

## 2. Mark Minervini (`@TheRealMarkMinervini`) 已完成分類筆記清單（5 篇）

| # | 上傳日期 | `video_id` | 主題分類 | 影片標題與分類筆記連結 | 轉錄來源 | 片長 |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 2020-11-11 | `YoI2frjWhxI` | `02-chart-patterns-vcp` | [Mark Minervini goes through his MELI trade; a failure reset during a correction.](mark-minervini/02-chart-patterns-vcp/2020-11-11_YoI2frjWhxI_meli-failure-reset-vcp-and-volume-dryup.md) | `local_faster_whisper_large_v3` | 09:46 |
| 2 | 2021-03-07 | `VXM0QbEgziE` | `03-entry-exit-execution` | [Mark Minervini explains his ANF trade and how he interpreted price and volume.](mark-minervini/03-entry-exit-execution/2021-03-07_VXM0QbEgziE_anf-volume-markers-pullback-turnup-pyramiding.md) | `local_faster_whisper_large_v3` | 06:35 |
| 3 | 2025-07-08 | `JcFbWRs1myU` | `04-risk-position-sizing` | [Mark Minervini Explains the Holy Grail in Trading](mark-minervini/04-risk-position-sizing/2025-07-08_JcFbWRs1myU_holy-grail-expectancy-and-edge-turnover.md) | `local_faster_whisper_large_v3` | 08:17 |
| 4 | 2010-05-07 | `VWQVG4lAIN0` | `05-market-regime-breadth` | [Mark Minervini warns his clients of a crash ahead just 12-minutes before the Flash Crash.](mark-minervini/05-market-regime-breadth/2010-05-07_VWQVG4lAIN0_pre-flash-crash-breadth-distribution-warnings.md) | `local_faster_whisper_large_v3` | 06:24 |
| 5 | 2020-10-21 | `aXqtv_w5Q-8` | `06-mindset-postmortem` | [Mindset Secrets for Winning - By Mark Minervini - INTRODUCTION](mark-minervini/06-mindset-postmortem/2020-10-21_aXqtv_w5Q-8_mindset-secrets-for-winning-champion-psychology.md) | `local_faster_whisper_large_v3` | 28:42 |

## 3. Qullamaggie (`@Qullamaggie`) 已完成分類筆記清單（5 篇）

| # | 上傳日期 | `video_id` | 主題分類 | 影片標題與分類筆記連結 | 轉錄來源 | 片長 |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 2017-03-13 | `nm8iNDjHRoE` | `01-stock-selection` | [My scanning process and scans](qullamaggie/01-stock-selection/2017-03-13_nm8iNDjHRoE_tc2000-scanning-process-adr-momentum-and-ipos.md) | `local_faster_whisper_large_v3` | 15:01 |
| 2 | 2022-04-19 | `yn2pIMXdFg8` | `01-stock-selection` | [EP scan](qullamaggie/01-stock-selection/2022-04-19_yn2pIMXdFg8_ep-scan-settings-and-high-friction-adaptation.md) | `local_faster_whisper_large_v3` | 38:27 |
| 3 | 2020-05-27 | `KciAjkEFA6s` | `02-chart-patterns-vcp` | [My setups, methodology, and how to build trading mastery](qullamaggie/02-chart-patterns-vcp/2020-05-27_KciAjkEFA6s_three-core-setups-orh-vwap-and-trading-mastery.md) | `local_faster_whisper_large_v3` | 37:32 |
| 4 | 2019-03-10 | `pNWdgezy2VA` | `03-entry-exit-execution` | [How to trade (and not to trade) insanity stocks. $BPTH $LFIN $DRYS $AQXP $KBIO $DGLY $VLTC](qullamaggie/03-entry-exit-execution/2019-03-10_pNWdgezy2VA_parabolic-microcap-short-rules-and-swing-cycles.md) | `local_faster_whisper_large_v3` | 29:07 |
| 5 | 2017-02-12 | `wjqH-payJz0` | `06-mindset-postmortem` | [$71K in profits and 41% win rate for January - Review of mistakes made](qullamaggie/06-mindset-postmortem/2017-02-12_wjqH-payJz0_january-postmortem-41pct-winrate-five-mistakes.md) | `local_faster_whisper_large_v3` | 21:48 |

## 4. TraderLion (`@TraderLion`) 已完成分類筆記清單（5 篇）

| # | 上傳日期 | `video_id` | 主題分類 | 影片標題與分類筆記連結 | 轉錄來源 | 片長 |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 2023-10-04 | `M_tD6X0CSOI` | `01-stock-selection` | [The Perfect VCP Trading Setup with Mark Minervini](traderlion/01-stock-selection/2023-10-04_M_tD6X0CSOI_minervini-vcp-new-leaders-breadth-and-corrections.md) | `yt_manual_cc` | 38:24 |
| 2 | 2022-04-30 | `xRUVtA5lWVM` | `02-chart-patterns-vcp` | [How to Analyze Stocks Using Stage Analysis ft. Stan Weinstein](traderlion/02-chart-patterns-vcp/2022-04-30_xRUVtA5lWVM_stan-weinstein-four-stage-analysis-rules.md) | `local_faster_whisper_large_v3` | 06:10 |
| 3 | 2022-03-29 | `NOJSInh0mNA` | `03-entry-exit-execution` | [The Best Moving Average for Swing Trading ｜ The 21 Exponential Moving Average](traderlion/03-entry-exit-execution/2022-03-29_NOJSInh0mNA_21ema-swing-trading-entry-extension-exit-guide.md) | `yt_manual_cc` | 11:08 |
| 4 | 2024-07-25 | `RGpQXvvULFI` | `04-risk-position-sizing` | [The ONLY Position Sizing Guide You'll EVER Need!](traderlion/04-risk-position-sizing/2024-07-25_RGpQXvvULFI_trader-stages-staircase-position-sizing-guide.md) | `yt_manual_cc` | 25:41 |
| 5 | 2024-08-14 | `C9Pvd9UD0jM` | `04-risk-position-sizing` | [Mark Minervini's #1 Risk Management Secret to Grow Your Trading Profit💲!](traderlion/04-risk-position-sizing/2024-08-14_C9Pvd9UD0jM_minervini-progressive-exposure-two-for-one-rule.md) | `yt_manual_cc` | 10:20 |

## 5. Quantified Strategies (`quant-swing-balance` / `@QuantifiedStrategies`) 已完成分類筆記清單（5 篇）

| # | 上傳日期 | `video_id` | 主題分類 | 影片標題與分類筆記連結 | 轉錄來源 | 片長 |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 2023-04-26 | `UkoTdKV65yk` | `03-entry-exit-execution` | [3 Mean Reversion Strategies (Backtested)](quant-swing-balance/03-entry-exit-execution/2023-04-26_UkoTdKV65yk_three-etf-mean-reversion-ibs-strategies.md) | `local_faster_whisper_large_v3` | 05:02 |
| 2 | 2023-06-21 | `gX8FjjKR7ec` | `03-entry-exit-execution` | [I Backtested 6 Larry Connors Strategies (Results Revealed)](quant-swing-balance/03-entry-exit-execution/2023-06-21_gX8FjjKR7ec_larry-connors-six-rsi2-mean-reversion-strategies.md) | `local_faster_whisper_large_v3` | 08:33 |
| 3 | 2026-10-09 | `8QmuOlOprO8` | `03-entry-exit-execution` | [A QQQ Trading Strategy With a 3.94 Profit Factor](quant-swing-balance/03-entry-exit-execution/2026-10-09_8QmuOlOprO8_qqq-rsi3-ema100-rolling-vwap-pullback.md) | `local_faster_whisper_large_v3` | 03:23 |
| 4 | 2026-12-04 | `3Q9Be3jMArM` | `04-risk-position-sizing` | [A Massive SPY Indicator Study With an Unexpected Result](quant-swing-balance/04-risk-position-sizing/2026-12-04_3Q9Be3jMArM_spy-510-indicator-out-of-sample-holdout-study.md) | `local_faster_whisper_large_v3` | 04:55 |
| 5 | 2023-08-25 | `_QN7zq1-elU` | `05-market-regime-breadth` | [3 Dual Momentum Trading Strategies](quant-swing-balance/05-market-regime-breadth/2023-08-25__QN7zq1-elU_three-dual-momentum-rotation-strategies.md) | `local_faster_whisper_large_v3` | 09:04 |

## 更新與續跑（高速字幕優先 ＋ `BatchedInferencePipeline` GPU 加速）

在專案根目錄使用獨立的 Python 3.12 轉錄環境執行，管線會優先擷取官方人工字幕（含粵語頻道之繁中人工字幕 `zh-HK` / `zh-Hant` / `zh-TW` 及英語頻道之 `en` 人工字幕，單支約 `8–12 秒`），無人工字幕時自動啟用 `faster-whisper large-v3` CUDA `BatchedInferencePipeline(batch_size=8)` 進行高速批次轉錄：

```powershell
$ytPython = '.tools/yt-asr-venv/Scripts/python.exe'
& $ytPython -B scripts/yt_knowledge_pipeline.py catalog --youtuber jlaw --channel https://www.youtube.com/@jlawstock/videos --language yue
& $ytPython -B scripts/yt_knowledge_pipeline.py catalog --youtuber qullamaggie --channel https://www.youtube.com/@Qullamaggie/videos --language en
& $ytPython -B scripts/yt_knowledge_pipeline.py transcribe --youtuber jlaw --limit 5 --priority core_teaching --device cuda
& $ytPython -B scripts/yt_knowledge_pipeline.py transcribe --youtuber traderlion --language en --video-ids xRUVtA5lWVM C9Pvd9UD0jM --device cuda
```

- 以 `--video-ids=-pVodnx1PK0` 傳入以連字號開頭的 ID，可重複使用 `--video-ids`。
- `--device cuda` 預設使用 `large-v3`（`int8_float16`）搭配 `BatchedInferencePipeline`；在 8 GB VRAM GPU 上請保持單一程序依序執行，切勿平行啟動多個本機 ASR 程序。
- 原始時間戳分段存放於 `runtime/youtube-transcripts/<youtuber>/raw/<video_id>.json`，純文字存放於 `runtime/youtube-transcripts/<youtuber>/clean/<video_id>.txt`。

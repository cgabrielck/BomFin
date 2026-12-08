# JLaw 波段交易手冊

本手冊整合 [交易員索引](../README.md) 所列的 20 集 JLaw 核心教學。閱讀順序是先用第 5 節判斷大盤環境，再用第 1–3 節篩選與辨認形態，最後用第 4 節核對風險，並按第 6 節復盤。Pivot 指整理區上緣的突破價位，RS 指相對強度，1R 指進場前設定的初始風險。

各條規則均為 `verification_status: extracted_unverified`，`execution_authority: none`。來源中的案例、幅度和天數用於形成研究假設。取得任何執行權限前，規則必須先通過 GabFin 回測與既有審批關卡。程式基準及 v2 候選見 [strategy-rules.json](strategy-rules.json)，可供研究角色檢索的條件見 [RuleCards](../rule-cards/jlaw-vcp-cards.json)。

## 1. 選股與 Stage 2 趨勢樣板

- **先確認 Stage 2（長期上升階段）。** 週線先看到打底末段縮幅縮量、帶量突破底部，以及 30 週均線由平轉升。均線走平或轉跌時，暫停新多單並檢查既有倉位。日線逐項核對：收盤高於 SMA150 與 SMA200、SMA150 高於 SMA200、SMA200 至少上升一個月、SMA50 高於 SMA150 與 SMA200、收盤高於 SMA50、距 52 週低點至少高 30%、距 52 週高點在 25% 以內、IBD RS Rating 至少 70。RS 評級與 RS 線斜率分別記錄，評級高但 RS 線走弱者降級。來源 `video_id` [ZP2qAGDT1pU]、[2gN-aqv1jrg] · `verification_status: extracted_unverified`。
- **用營收加速、流動性和同業群聚收斂名單。** 美股實戰濾網示例為距 52 週高點 ≤15%、股價 ≥US$12、50 日均量 >25,000 股、排除公用事業及 ETF。要求最近一季營收增長 ≥5% 且增速較上一季加快，讓仍在搶市佔、EPS 為負的企業也可入列。免費工具可用股價與均量、創高距離及機構持股建立粗篩，缺少的 SMA150、長均線斜率及 RS 欄位留待查核。港股示例採 52 週新高清單，依成交額排序、檢查價差與同日創高的同業群聚。進候選清單後再按產業與近期 RS 排序、看圖設 Pivot 警示。來源 `video_id` [ZP2qAGDT1pU]、[lsuiElNaN5o]、[PbcJ7M9LX3k] · `verification_status: extracted_unverified`。
- **把企業五時期對齊價格週期。** 新興期和快速成長期分別檢查 Stage 2 初段及主升段。成熟期警戒 Stage 3 高檔橫行、強勁財報下的價格轉弱；衰落期的 Stage 4 以避開多頭和攤平為主。復甦只有在底部重建、價格由 Stage 1 突破回 Stage 2 時才重新納入，財報仍為負成長但優於預期亦可能出現此情境。用財報相對預期與市場反應互相核對。來源 `video_id` [efYTowQA414] · `verification_status: extracted_unverified`。

## 2. VCP、量能枯竭與前高阻力

- **先找收縮，再找突破。** VCP（波動收縮形態）至少有兩段逐次變淺的回檔，常見三至四段。首段理想約 20–35%，末段約 10% 以內。首段若深達 50–60%，需更長的底部消化賣壓。末段應見下跌日量縮、上漲日量相對放大，Pivot 設於右側緊縮區上緣。標準 VCP 的突破量應明顯放大，高於相關均量基準，來源以 20 日均量為例。走勢仍鬆散或缺少右側橫向收縮時留在觀察名單。來源 `video_id` [qBAcdEshRX8]、[lsuiElNaN5o]、[ZP2qAGDT1pU] · `verification_status: extracted_unverified`。
- **接近相同前高時，看來路與當天反應。** 多月大底尾段逐次收縮且量枯，首日以放量強陽突破、或高開後守穩開盤價時，已有倉位依原風控續抱。短期 V 型直拉、中途缺少整理，到了前高又高開低走、看跌吞沒或放大日振幅時，視為減倉訊號。案例中的 15% 升幅供分批止盈研究。來源 `video_id` [_lUJIHcbZBc] · `verification_status: extracted_unverified`。

## 3. 買點、Pullback Recovery 與雙軌出場

- **確認買點並預先設定禁追區。** 日線確認趨勢，2H 或 4H 圖框出數日緊縮區，價格突破上緣才有買點。JLaw 的 Pullback Buy 教學以離原買點逾 2–3% 作為停止追價的門檻，跳空同樣要重算風險。五招短波段教學以 ≥4% 舉例說明剩餘上行空間會侵蝕 2R，該數字屬另一情境。短波段的突破放量屬加分項，標準 VCP 查核仍要求量價確認。來源 `video_id` [1_QYg9V5xqc]、[k_xW3EQI8uw]、[qBAcdEshRX8] · `verification_status: extracted_unverified`。
- **錯過突破就等 Pullback Recovery。** 限 Stage 2 早中期且高低點上移。自然回檔通常數日至兩週、陰燭短小且下跌量比上漲量低。切到 2H／4H 圖，等小整理後向上穿過區間上緣及局部下降趨勢線，初始停損定位於回檔低點下方。碰到均線仍只算觀察，放量長黑、向下裂口或失守 SMA50 兼結構鬆散則放棄。來源中的理想風險約 5–6%、上限區間 8–10%；與本手冊的 8% 硬上限共同測試時採更嚴的 8% 約束。來源 `video_id` [1_QYg9V5xqc]、[5LZ2hvTD5e4] · `verification_status: extracted_unverified`。
- **第一軌看有序延伸與衝頂。** 領導股有序沿 10／20 日均線走高且結構完好，可按原計劃管理；若經過長漲後斜率突然陡升、日振幅明顯放大而呈拋物線（Climax Run），停止用日線波段方法加碼，已有倉位研究趁強勢分批賣出。短波段若入場後遲遲未發動，可評估時間停損。來源 `video_id` [yIZOvhDgKRg]、[4UJvLrOYAMg]、[k_xW3EQI8uw] · `verification_status: extracted_unverified`。
- **第二軌按轉弱結構減倉與離場。** 高檔裂口長黑跌破趨勢線且收盤無法收復時減倉；弱勢反抽至下彎均線或前支撐轉成的阻力亦可減倉。跌破前一波段低點或預設停損則離場。判斷是否只是大盤拖累時，比較個股與指數是否同步破底、個股高低點、歷史波幅及回檔量。來源中約 40% 回撤且在 50／63 日均線下徘徊約一個月，是該領導股中期走勢終結的案例，屬早期止損後的結構診斷。來源 `video_id` [4UJvLrOYAMg]、[YEqkRFxN1IU]、[Myh-R2oald4] · `verification_status: extracted_unverified`。

## 4. 8% 雙重硬停損、2R 與漸進式曝險

- **個股與組合各有 8% 上限。** 個股先按結構設定停損，入場至停損的距離上限為 8%，超限就放棄該買點。組合自高水位回撤達 8% 另觸發降低或停止曝險的研究風控。兩者分母分別是個股入場價及組合權益高水位。停損價是觸發點，跳空、滑價和費用會影響實際損失。回本幅度為 `d / (1 - d)`，回撤 8% 需升約 8.7%，回撤 50% 需升 100%。來源 `video_id` [5LZ2hvTD5e4]、[qBAcdEshRX8] · `verification_status: extracted_unverified`。
- **以 2R 核對入場，再用樣本估計期望值。** 每股 1R 為入場價與計畫停損價之差。若停損幅度 4%、合理上行空間 8%，計畫報酬為 2R。每筆期望值為 `勝率 × 平均盈利R − 敗率 × 平均虧損R`（虧損以正數計）。勝率 50%、平均勝 2R、平均負 1R 時，成本前為 +0.5R；回測應按實際成交計入滑價、佣金與跳空。來源 `video_id` [k_xW3EQI8uw]、[34W10kFBC0U] · `verification_status: extracted_unverified`。
- **按市場回饋逐步調整曝險。** 調整或震盪期以組合 20–30% 曝險試倉、來源上限為 50%，必要時回到現金。試倉累積浮盈並且趨勢延續時，以可覆蓋新增風險的利潤墊逐級提高曝險，滿倉須有利潤墊支持。連續止損或趨勢轉壞時減倉，持續弱勢時停手。來源用 `30% × 10% = 3%` 說明簡化情境中的組合風險；套用 8% 停損上限時，對應的成本前名義估算為 2.4%。來源 `video_id` [YEhOJaQqhZQ]、[34W10kFBC0U]、[5LZ2hvTD5e4] · `verification_status: extracted_unverified`。

## 5. 大盤見頂、市寬與熊市空手

- **核對四類見頂訊號。** ① 出貨日是指數下跌或高開後滯漲，且成交量同時高於前日及 50 日均量。排除 3、6、9、12 月第三個星期五的期貨結算異量，10–20 個交易日內出現至少 4 日即警戒。② 檢查約 3% 或以上的突兀大陰燭或向下裂口，尤其收近當日低位。③ 指數創高但成分股站上 SMA50／SMA200 的比例走低，兩者同跌屬較強背馳。④ 長期上升先延伸、再急劇變陡為 Climax Run，之後的罕見大跌是離場警訊。多個訊號共振時提高現金，突兀長黑首日暫停新倉。來源 `video_id` [eayF-Xc9S2g]、[YEhOJaQqhZQ] · `verification_status: extracted_unverified`。
- **牛市後段檢查多週期位置。** 對照納指與標普 500 的週線趨勢線、日線上升通道上軌、等幅升浪目標和時間對稱，再記錄市場情緒與宏觀預期差。共振區用於降曝險研究，逐日以價格結構、市寬與個股形態的實際變化確認。來源 `video_id` [MoVU4tpLmIU] · `verification_status: extracted_unverified`。
- **熊市先保留購買力。** 沒有成熟雙向系統時採空手觀望（Sit Out），停止搶反彈與報復性交易。觀察指數再破底時率先形成更高低點的個股，核對同業是否同步抗跌，等大盤企穩及候選股出現新 VCP 或 Stage 2 買點才重新評估。來源 `video_id` [MoVU4tpLmIU]、[5LZ2hvTD5e4]、[MVDdSmy7wd0] · `verification_status: extracted_unverified`。

## 6. 心態、套牢處理與復盤

- **套牢先重評原始假設和剩餘購買力。** 把買入理由、原始停損、當前結構及可承擔風險寫清楚。停損已觸發或持續破底時，以保留剩餘資金為優先，避免向下攤平或為等到回本而久留。復盤用「這筆購買力還能用在哪裡」衡量機會成本，並承擔每次決策責任。來源 `video_id` [MVDdSmy7wd0] · `verification_status: extracted_unverified`。
- **逐筆查核四大致命傷。** ① 聽貼士但缺買賣、部位與停損計劃。② 波段交易卻盤中頻繁盯價，因正常波動臨時改單。③ 跌破停損仍拖延，或急漲見頂時未按計劃鎖定收益。④ 忽略個股底部及大盤 SMA50／SMA200 攻守環境。以入場前計劃和當時可見的資料檢查偏差，記錄一項下次可驗證的修正。來源 `video_id` [W1dAj4VXgTE]、[MVDdSmy7wd0] · `verification_status: extracted_unverified`。

[ZP2qAGDT1pU]: 01-stock-selection/2020-02-17_ZP2qAGDT1pU_vcp-stock-screening-marketsmith-us-part1.md
[lsuiElNaN5o]: 01-stock-selection/2020-02-19_lsuiElNaN5o_vcp-free-screener-finviz-us-part2.md
[2gN-aqv1jrg]: 01-stock-selection/2020-03-04_2gN-aqv1jrg_stage-2-best-buying-timing-30wma.md
[PbcJ7M9LX3k]: 01-stock-selection/2020-04-18_PbcJ7M9LX3k_vcp-stock-screening-hk-52week-high-marketsmith.md
[efYTowQA414]: 01-stock-selection/2020-05-09_efYTowQA414_corporate-lifecycle-five-stages-fundamental-analysis.md
[qBAcdEshRX8]: 02-chart-patterns-vcp/2020-02-27_qBAcdEshRX8_vcp-three-techniques-buy-breakout.md
[_lUJIHcbZBc]: 02-chart-patterns-vcp/2026-08-15__lUJIHcbZBc_resistance-selling-vs-vcp-breakout-hold.md
[k_xW3EQI8uw]: 03-entry-exit-execution/2020-08-09_k_xW3EQI8uw_swing-trading-five-rules-and-2r-discipline.md
[1_QYg9V5xqc]: 03-entry-exit-execution/2021-02-06_1_QYg9V5xqc_pullback-buy-eight-rules-complete-guide.md
[yIZOvhDgKRg]: 03-entry-exit-execution/2026-07-25_yIZOvhDgKRg_how-to-judge-extended-leader-stock.md
[4UJvLrOYAMg]: 03-entry-exit-execution/2026-07-31_4UJvLrOYAMg_how-to-judge-leader-stock-topping.md
[YEqkRFxN1IU]: 03-entry-exit-execution/2026-08-07_YEqkRFxN1IU_leader-stock-weakening-and-short-selling.md
[Myh-R2oald4]: 03-entry-exit-execution/2026-08-21_Myh-R2oald4_market-drag-pullback-vs-trend-end.md
[5LZ2hvTD5e4]: 04-risk-position-sizing/2020-03-13_5LZ2hvTD5e4_eight-percent-stop-and-drawdown-recovery.md
[34W10kFBC0U]: 04-risk-position-sizing/2021-01-30_34W10kFBC0U_turtle-trading-expectancy-and-position-sizing.md
[eayF-Xc9S2g]: 05-market-regime-breadth/2020-04-04_eayF-Xc9S2g_four-market-topping-signals-and-exit-rules.md
[YEhOJaQqhZQ]: 05-market-regime-breadth/2020-09-19_YEhOJaQqhZQ_market-correction-playbook-and-progressive-exposure.md
[MoVU4tpLmIU]: 05-market-regime-breadth/2025-04-04_MoVU4tpLmIU_crash-prediction-and-bear-market-survival.md
[MVDdSmy7wd0]: 06-mindset-postmortem/2020-03-24_MVDdSmy7wd0_handling-trapped-losers-and-opportunity-cost.md
[W1dAj4VXgTE]: 06-mindset-postmortem/2020-05-30_W1dAj4VXgTE_four-fatal-trading-mistakes-and-remedies.md

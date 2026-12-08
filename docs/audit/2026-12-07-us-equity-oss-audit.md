# SW-07 美股波段策略與回測工程審計

日期 2026-12-07。證據為本機 `runtime/oss-reference/` 內 12 個 Git 快照及 GabFin 三份原始檔。全程靜態閱讀 Git 物件及文字，所有第三方程式及回測均未執行。授權核對以各快照的 Git 樹及檔頭為準。下文 `檔案:行–行` 相對於該段所標示的 repo 根目錄，使用表列 SHA 可重現行號。GabFin 工作目錄的 `HEAD` 為 `11d663397d2d063403cd3c0f2e02ec4f0a5f33dd`，三份實讀檔案的 Git blob 依序為 `engine.py=7c38353f50c283e22dcc4f3f245fe0d9f1a3e14d`、`baselines.py=da0af4608c8b0519a771c86100c9bdadf28c7c52`、`kernel.py=a25c94c76f0dffdc415a889a67ae72581bf556e4`。

## 1. 來源及授權

每個連結是從本機 `.git/config` 的 `remote.origin.url` 讀出的網址並去除尾端 `.git`，SHA 來自該 clone 的 `HEAD`。MIT 與 Apache-2.0 的授權文件都存在於正確快照。研究採用獨立公式與測試向量。若日後另有來源程式重用需求，須逐檔核對授權及保留適用聲明。

| Repo | 快照 SHA | 授權證據 |
|---|---|---|
| [Alorse/pinescript-strategies](https://github.com/Alorse/pinescript-strategies) | `8fb3837ddcd137f1450c3e82d654ff3df24d54d5` | 無 repo 級 LICENSE。`package.json:14` 標 MIT，多份 Pine 檔頭標 MPL-2.0，例如 `strategies/momentum/Double RSI.pine:1`。逐檔授權優先核對。 |
| [axidzz/Qullamaggie-Setups](https://github.com/axidzz/Qullamaggie-Setups) | `02d661d00d925b2cb358239ee7a9be4be6e5f080` | MIT，`LICENSE:1–5` |
| [haowoo0112/Dual-Momentum](https://github.com/haowoo0112/Dual-Momentum) | `3edb72d16ff616b74582ffc7e98d9ab073f9dfad` | 未找到 LICENSE 或 README 授權聲明 |
| [icedevil2001/mark_minervini_stock_screener](https://github.com/icedevil2001/mark_minervini_stock_screener) | `403f7aed2100add580b3c587f73b5e267508366d` | MIT，`LICENSE:1–5` |
| [marco-hui-95/vcp_screener.github.io](https://github.com/marco-hui-95/vcp_screener.github.io) | `80473e61e56cfb90e28cfb8d215fbec2a9c928ac` | 未找到 LICENSE 或 README 授權聲明 |
| [mrhustlex/Trading-Masters-Strategies](https://github.com/mrhustlex/Trading-Masters-Strategies) | `fbaa1a89e75752966ba68c346522647150a20f88` | MIT，`LICENSE:1–5` |
| [RyanJHamby/stock-screener](https://github.com/RyanJHamby/stock-screener) | `2b4773936fff1f2fc27b7cea5344f1a286d1250a` | MIT，`LICENSE:1–5` |
| [sofus-nl/swing-trading-strategies](https://github.com/sofus-nl/swing-trading-strategies) | `1b7cf1ce3784c233f247b33b741e9c541693cbb6` | MIT，`LICENSE:1–5` |
| [tradermonty/claude-trading-skills](https://github.com/tradermonty/claude-trading-skills) | `e87ddf076ff23f40799177826026e8166d0ffd5c` | MIT，`LICENSE:1–5` |
| [xang1234/stock-screener](https://github.com/xang1234/stock-screener) | `a4c3caaa53ca46c337d6274609710463b045b734` | Apache-2.0，`LICENSE:1–5` 和 `stockscreen-mcp/LICENSE:1–5` |
| [ycchew/CQ_breakout_strategy](https://github.com/ycchew/CQ_breakout_strategy) | `626a865f18c7effbd37719a32f3dccfec4ad3bc2` | `README.md:6,668–670` 宣稱 MIT 並連到 LICENSE，但該 SHA 的樹沒有此檔。列為授權文字缺件。 |
| [zachisit/july-backtester](https://github.com/zachisit/july-backtester) | `bf5923b626acf1f41f00456698d9da28cd393a9d` | MIT，`LICENSE:1–5` |

統計為 7 個完整 MIT、1 個 Apache-2.0、1 個 MIT 聲明缺授權檔、1 個無總授權且檔級含 MPL-2.0、2 個未找到授權。這次未發現 GPL 授權文件。Alorse clone 的工作目錄只有 `.git`，以 `git show HEAD:<path>` 及 `git grep … HEAD` 直接讀已存在的 Git 物件。

原計畫的 `easy-swing/swing-trading-strategies` 未出現在本機，交接列為 404，這次靜態審計無法重證當時 HTTP 狀態。實際替代為 `sofus-nl/swing-trading-strategies` 的策略文件及 `mrhustlex/Trading-Masters-Strategies` 的實作用例。`ZhuLinsen/alphaevo`、`ivelin/canswim`、`je-suis-tm/quant-trading`、`Stockflicks/acc_dual` 也未出現在本機 12 個快照，內容、授權及 HTTP 狀態均未查核。

## 2. 原始公式與可借鏡範圍

### 2.1 Trend Template 和相對強度

- **icedevil2001**。8 項為 (1) `C>SMA150` 且 `C>SMA200`，(2) `SMA150>SMA200`，(3) 現值 `SMA200` 大於比較值，(4) `SMA50>SMA150>SMA200`，(5) `C>SMA50`，(6) `C≥1.30×L52`，(7) `C≥0.75×H52`，(8) RS 評分 ≥70，全部須通過。`L52/H52` 為最多 260 根的收盤極值。比較值用 `iloc[-20]`，距 `iloc[-1]` 實為 19 步，200–219 根時回退至通常仍為 NaN 的第一筆 SMA200。RS 為日收益非負子樣本均值除以負報酬均值絕對值，未有負值用 `1e-10`，再以 `min(200,round(100×RS_stock/RS_index,2))` 比較，指數 RS 為零回傳零。這是相對兩組漲跌幅的比值，與橫截面百分位的定義不同。`indicators.py:17–24,31–56,226–268,334–374`。
- **RyanJHamby**。SMA200 趨勢量用近 20 個位置去 NaN 後，以 `x=0…n−1` 做 OLS，斜率除以樣本均價再乘 100。Trend Template 第 3 個布林條件另用 `iloc[-20]` 與現值，第 8 項為 Stage 2，8 項通過至少 7 項。對 SPY 的 RS 取對齊日期的股票/SPY 價格比 ×100，SPY 缺口用前值。另有 SPY 階段與市場廣度的市場濾網。`src/screening/phase_indicators.py:26–122,490–565`、`src/screening/benchmark.py:20–64,132–163,260–290`。
- **marco-hui-95**。50/150/200 日收盤均線四捨五入至兩位。以 20 個 SMA200 做線性斜率，以 `Low>1.30×L260` 與 `High>0.75×H260` 作 52 週篩選。`RS=C/C_SPX` 雖計算 RS 線斜率，實際 `condition_8` 比較的是 SMA200 的 `slope`，因而重複條件 3。`vcp_screener.py:25–42,45–80`。
- **mrhustlex**。掃描器 `tt` 使用收盤大於三條 SMA、SMA 排列、`C[t]>C[t−20]`、近 252 根收盤極值的 30%/25% 門檻。RS 在掃描後另外套 ≥89。Weinstein 範例另以當前 MA150 大於 `iloc[-63]`、價在 MA50 和 MA150 之上、MA150>MA200 歸類 Stage 2。`scripts/minervini_scanner.py:170–199,251–268`、`skills/weinstein-stage/references/stage.py:22–47`。
- **tradermonty**。Trend Template 聚合 7 項評分，條件為價高於 SMA150/SMA200、SMA150>SMA200、SMA200 高於 22 日前、價高於 SMA50、距年低 ≥25%、距年高 ≤25%、RS 估計 >70。個股對 SPY 使用 63/126/189/252 根區間報酬差加權，權重 0.40/0.20/0.20/0.20，歷史較短時有替代期間及半權重分支。歷史掃描可按 offset 截斷已給歷史，普查的 S&P 500 路徑走當期成分名單。下文以 `T/` 代表 `plugins/screeners/skills/vcp-screener/scripts/`。`T/calculators/trend_template_calculator.py:9–18,69–171`、`T/calculators/relative_strength_calculator.py:28–34,59–152`、`T/screen_vcp.py:390–421,810–837`。
- **xang1234**。各期超額報酬先做橫截面排名，平手取平均，將名次映射到 1–99。再以 21/63/126/189/252 日的百分位乘 0.20/0.30/0.20/0.15/0.15，合成後再做百分位。這套設計可作選股排序參考，依賴同日具可比性的股票母體。`backend/app/domain/relative_strength/calculator.py:20–48,102–125,218–244`。

### 2.2 VCP 收縮、量縮與突破

| Repo | 公式與取樣 |
|---|---|
| **marco-hui-95** | `argrelextrema` 以兩側各 10 根找 H/L。配對回撤 `100×(H_p−L_q)/H_p`。由最新向舊數連續嚴格變深的腿，接受 2–4 腿，最深 ≤50%、最新 ≤15%、跨度至少 2 週（5 根為一週）。`mean(V,5)<mean(V,30)`，當前最高價低於最近 pivot 時列為整固候選。`vcp_screener.py:85–138,140–229` |
| **RyanJHamby** | 以置中窗口與前後鄰點找擺動高低，回撤深度百分比由峰至谷，至少 2 腿才計相鄰收縮比例，至少 50% 比上一腿淺。腿量/腿前量 <1 計入量縮比例，突破量比較前 20 根均量，≥1.5 確認。另一個純波幅 proxy 比較當前 20 根收盤標準差與前段的滾動標準差均值，門檻 <0.7。`src/screening/phase_indicators.py:138–185,648–742,856–888` |
| **mrhustlex** | 最近最多 120 根收盤最大值 `P` 是 pivot，在此前搜尋左右一根的局部低點。各腿以共同 `P` 算 `(P−L_i)/P`，最新往前計嚴格遞減段，程式 `contractions≥1` 可通過，這相當於至少一組深度下降。另以 `(H−L)/C` 的最近 20 根均值與此前 60 根均值比較，前者 <0.85×後者，或至少 3 組下降才標 validated。`scripts/minervini_scanner.py:70–116,143–166,192–205` |
| **tradermonty** | ATR ZigZag 搭配雙側局部高低點的 fallback，腿深 `100×(H_p−L_q)/H_p`，預設腿長至少 5 根，相鄰腿深比 ≤0.75。診斷有 `ATR10/ATR50`。量縮優先使用最後收縮區，無結構時取最新 bar 之前 10 根，除以最多 50 根均量，分段門檻 0.30/0.50/0.70/1.00。獨立的突破偵測器以 prior history 架 setup，再比較 `C₀>pivot` 與 `V₀≥1.4×前 50 根均量`。`T/calculators/vcp_pattern_calculator.py:40–49,109–126,193–206,265–368,475–507,538–611`、`T/calculators/volume_pattern_calculator.py:83–155,205–253`、`T/calculators/breakout_today_calculator.py:21–30,68–115` |
| **xang1234** | Legacy VCP 預設 150 根、3–5 段、左右各 4 根峰，兩個峰之間至少 10 個觀測，第一腿深 5–45%，後續 5–35%。相鄰深度下降比例 ≥0.75，量縮分支比較各腿平均量是否嚴格下降，與 RS rank 分屬不同功能。`backend/app/scanners/criteria/vcp_detection.py:1–10`、`backend/app/analysis/patterns/legacy_vcp_detection.py:30–128,146–187,189–225` |
| **sofus-nl** | 策略文字要求 Stage 2 均線、遞減收縮、末腿量低於 50 日均量、突破量 ≥1.4× 均量，另列初停 1.5 ATR、2/4 ATR 分批目標。這個 clone 的可核對策略是 Markdown，文件內績效敘述沒有在本次重跑。`strategies/01-vcp.md:23–47,64–68` |

### 2.3 Qullamaggie、RSI(2)、Donchian 與雙動能

- **axidzz**。Python 先看最近 60 根含當日的 `(max H−min L)/min L≥30%`，這是區間振幅，兩個極值並無先後約束。過去 15 根排除當日的 `(max H−min L)/min L≤15%`，`C[t]>max H_prev` 且 `C[t]>C[t−1]`，量 ≥1.5×含當日的 20 日均量，價高於 EMA20，預設亦須高於 SMA50。Pine 也用 `high[1]` 設整理阻力。指南偏向當日或整理低點設停損，部分落袋後以收盤跌破 EMA10 或較慢的 EMA20 追蹤。日線次開撮合只能在送單時使用已知整理低點。`qullamaggie_scanner.py:101–118,1045–1093`、`Qullamaggie_Setups.pine:100–116`、`guide.html:446–469`。
- **ycchew**。Python classic 採配置的前期 surge、`ATR14<SMA20(ATR14)×0.8` 的連續根數、`C>H20.shift(1)`、`RVOL>門檻` 與選配 EMA fan-out。初始訊號停損是 `C−2×ATR`，ATR 是 TR 的簡單移動平均。回測先判硬停，再檢查 EMA / 時間出場與分批減倉，分批後上移保本。Pine 發佈版亦以 `high20[1]` 設阻力。`strategies/breakout.py:120–164,363–380`、`indicators/volatility.py:10–35`、`deploy/tradingview/qullamaggie_breakout_v6.pine:133–162`、`backtest/engine.py:280–350`、`risk/risk_manager.py:290–337`。
- **sofus-nl**。旗形文字採先漲 ≥30%（30–90 日曆天）、整理 5–15 根、旗幅約小於前腿高度的 10%、ADR 壓縮、EMA10/20 支撐、放量 ≥1.5× 50 日均量。Donchian 文案用 `C>max(H前20根)`、量 >1.3× 50 日均量、SMA50 向上，出場 `C<min(L前10根)` 或從最高收盤回撤 1.5–2 ATR。Connors 文案用 `C>SMA200`、`RSI(2)<10`、排除最近兩根消息跳空，停損 2 ATR、 `RSI(2)>70` 或 5 根退出。它給門檻，RSI 遞迴的 seed 須由 GabFin 指定。`strategies/11-qullamaggie-breakout.md:11–25`、`strategies/19-hhv-breakout.md:13–25`、`strategies/22-rsi-reversion.md:11–22`。
- **Alorse**。借鏡 PineTS 策略批次比較表，涵蓋交易數、勝率、報酬、Max DD、Sharpe、Sortino、CAGR。兩份 BTCUSDT 日線切片共用比較形狀，圖表基礎與成交語義跟美股逐根回放相異。`indicators/PivotHighLow.pine:2–9` 用右側 bars 確認 pivot，可視化位置與事件可得時間應分開。`README.md:131–143`、`BACKTEST.md:7–16,110–116`、`scripts/backtest.mjs:82–94`。
- **haowoo0112**。樣本交易 `0050.TW/SHY`。兩套月資料先取月內日收盤均值，再四捨五入到兩位。每月以 `(P[i]−P[i−1])/P[i−1]` 與另一資產比較，股票平手勝，用贏家的 `P[i+1]/P[i]−1` 複利。只有 1 個月相對動能、未設現金門檻；兩序列從 DB 只取價格、按位置比較，缺月會移位，月均價也無可交易成交時點。`dual_momentum.py:51–64,104–110,138–149,154–194`。

### 2.4 July-Backtester tearsheet

- **核心績效**。Sharpe 用日收益減 `(1+rf)^(1/252)−1`，以樣本標準差標準化乘 `sqrt(252)`。Sortino 以低於日 MAR 的偏差計 downside，Max DD 由 running equity peak 計正值跌幅，CAGR 為 `(E_end/E_start)^(1/years)−1`，Calmar 為 CAGR 除以同單位的 Max DD。Profit Factor 為正 P&L 總和除以負 P&L 總和絕對值，勝率/平均盈虧基於 trade rows。`trade_analyzer/calculations.py:11–65,68–102,193–207,296–309,372–418`。
- **擴充項**。年化波動率、Ulcer（逐日回撤平方均根）、回撤時間比、歷史 VaR/CVaR、Payoff、月度／年度／滾動收益。v3 與 classic 有不同輸出版面及圖表。R-multiple 的投資組合交易記錄為 `net_pnl/(initial_risk_per_share×shares×point_value)`，分布與 MAE/MFE 可對照但要保留未定義樣本數。VIX 壓力分桶為 <15、15–25、>25，按入場日期歸因 P&L。若未來把 VIX 用作開盤前選股濾網，必須改用入場前已發布的觀測。`trade_analyzer/metrics_v3.py:46–110,209–260,280–328`、`helpers/portfolio_simulations.py:1867–1869`、`trade_analyzer/_pdf_pages.py:393–415`、`helpers/regime.py:20–79,84–137`、`README.md:271–276`。
- **穩健性和 PIT**。交易 P&L bootstrap 預設 1,000 路徑，支援 iid 或 block，累加抽樣 P&L 生成權益和回撤。另有 Walk-Forward verdict。S&P 500/Nasdaq 100 的 PIT 路徑按日期成分區間遮罩訊號，但一般設定 `include_delisted=False`、`delisted_symbols_file=None`，資料覆蓋與退市處置仍須明列。`helpers/monte_carlo.py:9–58`、`helpers/pit_enforcement.py:202–238,263–316`、`config.py:325–345`、`README.md:104–121,271–295`。

## 3. 已核實的時序、數值與樣本偏差

| 問題 | 靜態可證的因果或數值後果 | 回歸判據 |
|---|---|---|
| Marco 對稱極值 | `vcp_screener.py:85–87,140–155` 的 `argrelextrema(order=10)` 以左右兩側比較。若把 pivot 直接標作當日可用，後來 10 根內出現更高峰便會覆寫舊訊號。對已截斷的最新截面算整體形態本身可因果，事件須記確認時間。 | pivot 歸屬日為 p，最快 p+10 收盤後才確認，且尾端不得假設右側已齊。 |
| Ryan 置中 rolling 及 xang 局部高點 | Ryan `src/screening/phase_indicators.py:648–679` 的 `center=True` 加上 `i+1:i+6` 明確讀 pivot 右側；xang `backend/app/analysis/patterns/legacy_vcp_detection.py:100–126` 類似地讀右側 4 根。 | 兩個共享同一前綴、但下一根方向相反的輸入，在 pivot 確認前輸出一致。 |
| Ryan 突破阻力包含當日值 | `src/screening/phase_indicators.py:189–220,860–899` 的 base/pivot 從含最後值的收盤序列取最大值；`src/screening/batch_processor.py:185` 與 `src/screening/optimized_batch_processor.py:235` 用同一根收盤作 current_price。因此收盤資料路徑的 base 及 pivot 子條件均要求 `C[t]>max(...,C[t])`，恆假。VCP 和 SMA 枝另行判斷。若誤把含當日 High 的 Donchian 上緣接入，也由 `C[t]≤H[t]` 導致同一死鎖。ycchew classic 和 axidzz 已把自身突破阻力 shift，見 §2.3。 | 前段最高 10、當日 H=12、C=11 時，舊比較永遠失敗，排除今天的上緣應得真正突破。 |
| Alorse 高時框 repaint | `strategies/other/Javo v1 [Repaint].pine:4–7,14–21,25–38` 的 180 分鐘 `mshift` 預設 0，搭配 `lookahead_on` 可將當根高時框的最終結果提前映射到低時框歷史。下游對映射序列做低時框位移，無法保證高時框已收完。 | 禁止用未收完高時框值，並把已確認時間對齊實際訊號時間。 |
| CQ 同一根訊號與成交 | `strategies/breakout.py:321–331,363–380` 用完整日 K 生成訊號，entry price 設為該根 close；`backtest/engine.py:413–434` 當 `signal_date==current_date` 立刻以該價加成本成交。`:280–294,413–434` 還將既有持倉的退出判定放在當日新倉之前。 | t 收盤產生訊號，僅 t+1 的有效開盤可成交。t 恰為最後一根時，保留訊號，成交保持空。 |
| CQ 停損價及 EMA 出場價 | `risk/risk_manager.py:177–196` 以 `Low≤stop` 判定觸發，`backtest/engine.py:284–306` 以整根結束才知道的 close 當停損成交價，也以 EMA 破位的同日 close 出場。例如 O=100/L=90/C=105、stop=95 時，停損成交應以 95 為基準再加成本。TraderMonty `T/calculators/forward_outcome.py:66–106` 的 stop_hit 只比較後續 close，適合作形態標籤，會漏掉 low 穿越後收復的日 K。 | 開盤跳空穿 S 以實際開盤為基準，日中穿 S 以 S 為基準，同根雙觸且先後無法得知時停損優先。 |
| mrhustlex 熊市 RS 排序倒置 | `scripts/minervini_scanner.py:183–187,251–267` 用個股從年度低點反彈幅度作分子，SPY 從期間首日至末日的報酬作分母，再做 `clip(round(50+50×n/(SPY_ret+1e-9)),1,99)`。SPY −20% 時，反彈 5% 得 37 分，反彈 15% 得 12 分，反彈越好反而越低分。不同基期也使所得數值無法解讀為超額報酬。 | 同窗股票 −10%、SPY −20%，超額 +0.10。股票 −30% 的超額 −0.10 應排在後面。 |
| 資產樣本、成本及隨機成交 | icedevil `stock_screener.py:55–107` 取現行成分，axidzz `qullamaggie_scanner.py:509–582,715–746` 取現行可交易群和快取，tradermonty `T/screen_vcp.py:810–837` 取當前成分。把今日結果回套歷史會漏掉退市或被移除的標的。haowoo `dual_momentum.py:51–64` 的 equity 遞迴完全沒有點差、滑價、佣金，也未模擬借券；該策略只選多頭，借券僅在移植到含做空的公平對照時適用。CQ `config.py:57–65`、`backtest/engine.py:67–137` 已建 spread/slippage/commission，但以全域 `random.random()` 模擬成交機率，該構造路徑沒有顯式注入種子。 | 重播固定前綴，限制當日合資格的 PIT 成分；短單另依持有日計 borrow，成本與隨機假設須逐欄可重現。 |
| 指標邊界與初始不足 | Marco `vcp_screener.py:74–80` 計了 `slope_rs` 卻取 `slope`，`:171–173,188–196` 即使沒偵測到腿仍索引 `contraction[0]`。icedevil `indicators.py:63–76` 對零平均損失及暖身缺值一併回填 RSI 50，純上漲亦會受影響。 | 檢驗 RS 負、SMA 斜率正仍拒絕。沒有腿時回報 0 腿及未形成。全升 RSI=100、全跌=0、全平=50，暖身保持缺值。 |

## 4. GabFin 現行接點與能力缺口

| 現態 | SW-08／SW-09 落點 |
|---|---|
| [IndicatorEngine](../../services/gabfin/indicators/engine.py#L46) 有既定參數與單標的狀態，`seed` 和 `update` 共用 `_apply`，時間嚴格遞增，`update` 先寫入當根，再組 `IndicatorPoint`。volume 為 None 時，既有量類指標會跳過更新。見 `engine.py:46–101,117–158,160–214`。 | 新日線指標沿用單一遞迴路徑，舊點鍵值及週期照既有契約。新 `volume_ratio_50` 另記位置對應的缺值。用日線資料的 session key 為 RS 顯式注入 SPY，避免全量讀取或全域市場狀態。`computed_at` 是產出 metadata，前綴相等驗證以市場時間、參數、值和來源為準。 |
| [策略基準](../../services/gabfin/strategies/baselines.py#L12) 接受 `trend/mean_reversion/long_short`，產生以當日收盤為可用日的 `Signal`，並提前安排固定持有窗的 flat。見 `baselines.py:12–49`。 | 沿用「收盤確認後才可交易」契約。新增策略的持倉狀態依實際成交／停損事件推進，持有期從有成交的日期起算。五套新策略用版本化設定和重播接點。 |
| [撮合核心](../../services/gabfin/experiments/kernel.py#L25) 的 `Bar` 缺 volume，`Signal` 無 symbol、目標權重、entry-time stop rule 或可更新 bracket。`run_backtest` 以 `bisect_right` 取下一個資料 bar、同 fill index 只保留最後訊號，且只在空倉建立新 bracket。預設持有到末日按收盤估值。見 `kernel.py:25–50,112–144,156–225`。 | 保留舊呼叫契約。研究 producer 可有含 volume 的日線輸入，以 session 日曆檢查下一根可交易性。動態停損需要 open 階段讀初始停損規則、收盤後更新下一日 bracket，並回傳 fill 與 position 事件。輪動用同一本金的多資產帳本／target API。兩條獨立單股回測不能表達共享現金、換倉順序和成交原子性。 |
| 原始核心參照全現金預算整股 sizing、雙邊成本、空單借券，現有 bracket 用 OHLC，已掛停損跳空優先；到期清算是選配。見 `kernel.py:78–109,156–225`。 | 本計畫 1% 風險及 20% 部位限制須由策略回放配置或核心擴充落地，現有 sizing 只檢查是否買得起。首批策略維持預設 mark-to-market。用 `liquidate_at_end=True` 時標為報表邊界清算，前綴驗證不納入此人為事件。 |

## 5. SW-08 日線指標規格

### 5.1 時間、有效值與精度

- 索引 t 是 US 交易所正式 regular-session 日線，`[a,b]` 包含兩端。`O,H,L,C,V` 為開高低收量。同一配置固定日曆、標的、價格調整和可得時間。同一次決策的價格、歷史窗口及停損使用一致的拆股尺度，成交股數、停損和成本必須可還原至當時可交易單位。ETF 動能可用帶可得時間的總報酬指數，成交仍用交易 OHLC。資料修訂與復權須能重建當時版本。
- 指標讀取有效且 finalized 的收盤資料，按嚴格交易日順序推進，拒絕重覆及倒序。開盤事件只看到當天 O 和既有狀態。價格須有限且正，OHLC 關係 `L≤min(O,C)≤max(O,C)≤H`。V 有效值為非負有限數。資料缺口應回報，必要漲跌幅端點、窗口或對照未就緒時回傳 `None`，策略不新開倉。已持倉但缺 OHLC 的回放標記不可評估。缺量也按 session 留空，不能用舊成交量填補。歷史輸入固定後，任何後來資料不得重寫已產生的決策。
- 所有價格、量、報酬、風險與係數用 `Decimal`。常數從字串構造，計數用整數，除法遵守同一固定 context，零分母回 `None`（RSI 例外見下）。不以 float、任意 epsilon、提前量化或 NaN 比較做門檻。顯示可量化，整股數最後向下取整。
- 窗口 SMA 可用 ring buffer＋滾動和。極值用單調 deque，攤銷 O(1)。本規格的「增量等於全量」指用相同的 seed 和一步遞迴重播固定有序前綴，數值與參數鍵逐筆相等。用同一 Decimal context；加總窗口可在來源允許的小數尺度轉整數累加，避免先加後減與重新加總的捨入差。

### 5.2 數值及 warm-up

| 指標 | 公式及第一個有效觀測 |
|---|---|
| `sma_50/150/200`，另供 `sma_5` | `SMA_n[t]=ΣC[t−n+1..t]/n`，滿 n 根後才有值。 |
| `ema_10/21` | `α=2/(n+1)`，首個值為 n 根 SMA；其後 `EMA[t]=EMA[t−1]+α×(C[t]−EMA[t−1])`。兩個新週期使用同一明確 seed，接既有 EMA 類別前以 fixture 核對相容性。 |
| `sma_200_slope` | `(SMA200[t]/SMA200[t−20]−1)/20`，無量綱每交易日變化，滿 220 根。正值測端點上升，期間不要求每根上升。策略門檻 `>0`。 |
| `week52_position` | `Lo252=min(L[t−251..t])`，`Hi252=max(H[t−251..t])`，輸出 `C/Lo252−1` 與 `1−C/Hi252` 兩個敘述量，滿 252 根。 |
| `volume_ratio_50` | `B50(t)=ΣV[t−50..t−1]/50`，`VR50[t]=V[t]/B50(t)`。需 51 個同日曆位置的有效量與 `B50>0`。零當日量有效並產生零，窗口內缺量則回 `None`。 |
| `relative_strength_spy` | `r_X(n,t)=P_X[t]/P_X[t−n]−1`，`RS=0.50×(r_X63−r_SPY63)+0.25×(r_X126−r_SPY126)+0.25×(r_X252−r_SPY252)`。首筆需 253 根歷史與完全一致的各期限點，時區、解讀尺度、可得時間須一致。RS 線可另輸出 `P_X[t]/P_SPY[t]`。兩者是不同單位的純量。 |
| `atr_10/14` | `TR[0]=H[0]−L[0]`，之後 `max(H−L,abs(H−C_prev),abs(L−C_prev))`。首值 n 根 TR 的均值，其後 `ATR[t]=((n−1)×ATR[t−1]+TR[t])/n`。 |
| `rsi_2` | `Δ=C[t]−C[t−1]`，`G=max(Δ,0)`、`D=max(−Δ,0)`；在兩次變動後以各自的兩次均值初始化，後續 `A[t]=(A[t−1]+x[t])/2`。通常 `RSI=100×AG/(AG+AD)`，兩者均零為 50，單邊為 100 或 0。需 3 根。 |
| Donchian 與區間 | `U_n(t)=max(H[t−n..t−1])`，`D_n(t)=min(L[t−n..t−1])`。前 n 根完整且已收才可供 t 突破比較；既有「含當根」圖表可提供 t−1 的點。`W_n(t)=U_n(t)−D_n(t)`。 |
| `vcp_tightness` | 在 u 收盤發佈 `ATR10[u]/C[u]`、`W10(u+1)/W50(u+1)`、最近確認的收縮腿數及最近一腿低價。前兩者依各自暖身規則輸出，區間除數須正；收縮計數由下節時序定義。因 `IndicatorPoint` 是單一 Decimal 欄位，多分量以明確點名／參數輸出。策略在 t 用 `u=t−1` 的形態。 |

### 5.3 已確認的 VCP 腿

1. 使用 `k=2`。到 u 收盤時，檢查 `p=u−k` 的 H 是否嚴格高於 p 左右各 k 根的 H，以及 L 是否嚴格低於各對應 L。相等不產生 pivot。同一 p 同時滿足高與低則略過，以免捏造日中先後。各 pivot 記 `price_day=p, confirmed_day=u`。沒有把 pivot 決策時鐘移回 p。
2. 從 u 的最近 50 根實際位置保留確認事件，按 p 排序並重播，最早須為高點。相鄰同類高點保留較高、低點保留較低，平手保留較早。只由交替的 H 到 L 配對形成腿，`depth=(H_p−L_q)/H_p`，要求 `q>p` 且 `depth>0`。最新高點未接低點時，前一完整腿仍可讀。
3. 由最近完整腿向前數嚴格遞減（新腿更淺）的連續各腿，第一腿計 1，無完整腿為 0。最後一腿低點可用於停損。含每個 pivot 歸屬與確認時間的判據使形態在同一資料前綴下可重放。固定 50 根上限可直接以有界 buffer 重掃，變動窗口規格須另量測複雜度。到 t 的形態和 pivot 阻力由 `t−1` 快照凍結。

## 6. SW-09 五套策略的可測試規則

以下是審計提出的 v1 確定性預設，用來釘住計畫中的可選參數。採下一交易日開盤、止損優先及 long-only。14/20/40 日等均按交易 session 計。規則或參數變更時更新策略配置版本。ETF 分數、旗形門檻、量縮聚合、RS 權重及缺資料行為均屬本規格的選擇。

### 6.1 共用成交狀態

計畫的公平成本預設為本金 USD 100,000、佣金每股 USD 0.005、完整點差 10 bps、每次滑價 5 bps，因此每側價格不利位移為 10 bps。含空頭的基準臂另以「前收盤空頭名目 × 0.03 × 曆日差 / 365」計借券。

1. 收盤依據已完成 t 的資料計算訊號，訂單的 `signal_day` 與 `available_at` 為 t。下一實際交易 session 的開盤嘗試一次，資料末端留 pending，已知開盤缺資料則有原因的失效，避免滑到更晚 session。實際成交日前不可持倉。已平倉的標的最早可在該日收盤用新訊號進入，開盤平倉與當日 close 再入場分屬不同事件。持倉中的重覆買入忽略。
2. 對多頭入場，令 `Oe` 為 raw open，`E` 為含 adverse costs 的買入成交價。由策略傳入已知結構低點或 ATR 及倍數，於開盤從已知資訊解出 initial `S`。若 `S≤0`、`S≥Oe` 或沒有正的價格風險即取消入場。初始 `R0=E−S`，初停可於成交後當日生效。以同一成本模型計每單不利位移 `a=(spread_bps/2+slippage_bps)/10000`，買入 `raw×(1+a)`、賣出 `raw×(1−a)`，另扣每股佣金。
3. 股票風險／配置 sizing 可固定「實際入場含成本」測試口徑。每股預估停損損失 `r=E−S×(1−a)+2×commission`，持倉名目使用 E。取 `floor(min(cash/(E+commission),equity×0.20/E,equity×0.01/r))`，equity 為開盤以可得價重估的使用中帳戶，結果 <1 股則跳過。風險預算是停價成交時估算，跳空會使實現虧損超過預估。輪動的全權重目標用單獨的 ETF 研究配置，與計畫的 20% 單標的上限存在需於 G7 固定的政策差異。若全臂必須共用 20% 上限，輪動實際最多 20% 風險資產及至少 80% 現金，須以另一明示配置產出。
4. 若已持倉，盤前已有效的硬停損遇 `O≤S` 以 O 出，既有 flat 訂單也在 O 執行。無跳空且未走開盤退出，日中 `L≤S` 以 S 為 raw exit。「同根雙觸」在順序不可知時停損優先。開盤已達預掛目標且停損尚未觸及時，開盤即是先發生且可觀測的事件，沿用核心對目標價無跳空改善的做法。收盤才看到的目標／停損調整與 EMA 訊號最早下一根生效。持有日從 fill day=1，達上限的收盤送 flat，下個開盤賣。
5. 若回測只見到資料末端而仍有持倉，使用收盤估值。當日先完成已知撮合與日中停損再計收盤決策，避免持倉意圖與實際 ledger 脫節。報告的 R multiple 可用「淨損益 / (初始價格風險×股數)」，與含往返費用的 sizing 風險口徑同時標明。缺初始風險的輪動及其他未定義樣本留空。

### 6.2 `stage2_vcp_breakout`

- t 收盤前提 `C[t]>SMA50[t]>SMA150[t]>SMA200[t]`、`sma_200_slope>0`、距 252 日低點 ≥0.30、距高點 ≤0.25、`RS>0`。形態支線 A 為 `t−1` 快照有至少兩段確認且遞減的腿。支線 B 為 `W10(t)/W50(t)≤0.40` 且 `mean(V[t−5..t−1])/B50(t)<0.75`。任一支線有效即可，所有分支共用嚴格「`C[t]>U10(t)` 且 `VR50[t]≥1.4`」突破。
- 結構低點若 A 有效用最後一個已確認腿低，否則用 `D10(t)`。進場 `S=max(結構低點,0.93×E)`。收盤 `C≥E+2×R0` 從下一根起上移 `S=max(S,E)`，此處的保本指成交價，往返成本後淨 P&L 可能略負。
- 已持倉收盤 `C<EMA21` 或滿 40 根送 flat。保本狀態不降低，遇先前硬停損成交即結案。

### 6.3 `qullamaggie_flag_breakout`

- t 收盤要求 `EMA10[t]>EMA21[t]>SMA50[t]`。對 `n=5…20` 的整理區 `[b,t−1]`（`b=t−n`）取前腿報酬 `C[b−1]/C[b−64]−1≥0.20`。前腿截至整理區開始前，因此 t 的突破本身不能湊成先漲幅。
- 候選旗形須同時滿足 `(U_n(t)−D_n(t))/D_n(t)≤0.15`。以 `d=floor(n/2)` 比較後 d 根與前 d 根互不重疊的 `mean((H−L)/C)`，後段均值 ≤0.8×前段且前段為正。`mean(V[b..t−1])/B50(t)≤0.80`，末日 `min(abs(C[t−1]/EMA10[t−1]−1),abs(C[t−1]/EMA21[t−1]−1))≤0.03`。價和量資料須齊備。
- 在滿足「`C[t]>U_n(t)` 且 `VR50[t]≥1.5`」的候選中取最大 n，取得整固低點 `Lbase=D_n(t)`。ATR14 必須存在且為正。t+1 開盤定 `S=max(Lbase,E−min(ATR14[t],0.06×E))`。只用整理低點與已知 ATR，不讀進場日當天最終 Low。
- v1 收盤 `C<EMA21` 後次開清倉。可用參數 `trail_period=10` 取得 EMA10 版本，預設 21。每筆只用所選週期的出場線，不啟用分批與固定目標。

### 6.4 `donchian_trend_atr`

- 同日已完成 `SPY_C[t]>SPY_SMA200[t]`、標的 `C[t]>U20(t)` 且「ATR14 有效並正」才開倉。預設進／出通道 20/10，55/20 為另一具名配置。
- 開盤 `S=E−2×ATR14[t]`。持倉從入場當日收盤累積 `M[u]=max(C[entry..u])`，`S_next=max(S_current,M[u]−2×ATR14[u])`，下次開盤生效，不以當日已結束的 low 回頭撮合。收盤 `C[u]<D10(u)` 則送 flat。市場濾網只管入口，無固定目標與持有期。

### 6.5 `rsi2_trend_pullback`

- t 收盤 `C>SMA200`、`RSI(2)<10` 且「ATR14 有效並正」才買入。進場 `S=E−2.5×ATR14[t]`。已持倉只要收盤 `C>SMA5` 或滿 10 根即送 flat。這版將 RSI <10 與 SMA5 出場固定為預設，布林帶進場及 RSI>70 出場可留其他版本評估。
- RSI=10、C=SMA200、C=SMA5 均按嚴格比較處理。暖身不足或全平的窗口不可誤報超賣。

### 6.6 `dual_momentum_rotation`

- 用可得的交易日曆確認某次收盤 t 是該月最後 session。只在 t 計算排名，不依等待下一根行情來發現月末。各 ETF 及現金基準使用當時已知的 6、12 個月前月末觀測（跳月也按年月鍵，缺資料不可用鄰月代填）。
- 對 `X∈{SPY,QQQ}`，`r_X(m)=P_X[t]/P_X[month_end(t−m)]−1`，`score_X=(r_X(6)−r_cash(6)+r_X(12)−r_cash(12))/2`。預設 `r_cash(6)=r_cash(12)=0` 且現金帳戶不計息。若用 cash index 版本，須同時以同一已發布現金序列作門檻及現金 accrual，版本固定並按日記錄。
- 先檢查兩 ETF、兩個端點及現金基準資料。資料不全則記缺口並沿用目標，直至下個合規重平衡。兩分數皆 ≤0 送 cash；否則 100% 目標給最高正分者，精確同分 SPY 優先。已有相同標的就持有，不製造往返成交。
- 共同帳本下，次月第一個 session 的開盤檢查所有必要有效標價，缺必要腿時不開始換倉並記錄失效。切換時先賣舊腿扣成本，再以餘現金、同開盤新腿價格和佣金計算最大整股數。100% 指未限額組的目標權重，整股後保留零頭現金。現金目標只賣舊腿。全年只用同一組 frozen 設定，沒有日中 stop。

## 7. SW-08／SW-09 的驗收向量

| 測試 | 必要斷言 |
|---|---|
| 指標前綴與暖身 | 對每個 t 比『全量逐根到 t 後的值』、『只讀到 t 時的值』及『前段 seed＋其後 update』。未齊時不得發點。例 199/200、219/220、251/252/253 根，V ratio 的 50/51 根，2/3 根 RSI。`computed_at` 比較時排除。 |
| 零值、缺值、重播順序 | 兩次純升 RSI=100、純跌=0、全平=50。全零量 denominator 或窗口內缺量為 None，當日 V=0 且 prior mean>0 得 0。價 100→90 與 SPY 100→80 得同窗超額 +0.10。亂序、重覆、日期錯位及復權尺度衝突應被擋。 |
| VCP 邊界 | 腿深 0.20→0.10 時 count=2，0.10→0.10 不增；候選 p 的 H 被 p+2 右側超越時沒有 pivot。確認後加 p+3 的更高 bar 不可改寫 p+2 已產生的輸出。`W10/W50=0.40` 可用，`Dry5=0.75` 不行，`VR50=1.40` 可。prior high=10、當日 H=12/C=11 的突破必須通過價格枝。 |
| 回放階段與止損 | t 訊號的日期、原因及檔案尾端不可被 t+1 未來 bar 改寫。t+1 才能有 fill。對 E=100、初停 95 與 close 達 110，下一根才用保本停。同日 E 後 L≤初停會觸發；原持倉次日跳空 O=90≤95 用 90，日中完整 H/L 雙觸用 95，兩者再各扣成本。初停≥raw open 時應拒絕新入而非買入後立刻假成交。 |
| 五策略決策表 | Stage 2 測兩個可替代形態枝及 RS 正負。旗形測沒有事前 63 日漲幅、量縮、貼線、兩種候選長度的確定性選取。Donchian 測 SPY 破均線及向上 trail 永不下降。RSI 測 10 與 SMA5 等界。雙動能測跨年／假日、缺月、同分、全零、非同日資產價格、未變更持倉、資本不足及換倉成交順序。 |
| 資料及權限隔離 | 固定輸入資料重播時，訊號、掛單及已完成 trade 的前綴逐事件相同。以 PIT 成分或明示固定觀察籃子回放，報表明列兩者口徑及任何退市缺漏。損益、佣金、滑價與借券需以同一成本模型覆核。Import 檢查無 `gabfin.oms` 或 broker；Walk-Forward 在 horizon+embargo 隔離區內調參，holdout 只用一次。 |

SW-07 交付靜態分析與可實作規格。SW-08／SW-09／SW-10 負責指標與策略實作、TDD、撮合驗收及 G7 裁決。


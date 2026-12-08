# Rev 3.1 圖表疊加層 Quant 與安全審查（Wave 2A／CV-05）

- 日期：2026-12-07（Asia/Hong_Kong）
- 審查者：跨供應商獨立審查子代理（AGY，僅審查）
- 範圍：Wave 1A（`swing.py` 指標）、Wave 1B（規則卡／`playbooks.py`）、Wave 1C（`chart_annotations.py`、`/v1/strategies/{chart-annotations,triage,pinescript}`、desk-web 圖表／Inspector／快捷鍵）
- 邊界：未修改任何程式、測試、知識庫、腳本或設定；未重啟 `19443`；未動 git 歷史。唯一寫入的檔案是本報告（另有 brain 目錄下的唯讀檢查腳本，不在 repo 內）。

---

## 1. 審查摘要與整體結論

| 等級 | 數量 |
|---|---|
| **P0（阻斷）** | **0** |
| **P1（重要／上線前應修）** | **4** |
| **P2（改善建議）** | **12** |

**結論：沒有 P0。Wave 2B（`swing_strategies.py`／`swing_replay.py`）有條件放行。**

- 因果核心（AVWAP 錨點、Pocket Pivot、U/D 量比、Undercut 收回、RS 藍點、VPFR、XNYS 完整週防護）在合成資料和真實 18 檔 tape 上都驗證沒有前視：`seed == 逐筆 update`，25 個隨機截點前綴 0 不一致，圖表層 24 組截點比對 0 不一致，VPFR 的 `volume_share` 加總精確等於 1。
- 認證、CSRF、`execution_authority='none'`、零 OMS／broker 匯入、`source_urls` 白名單、FTS5 查詢注入防護都經實測，沒有問題。
- **放行條件**：P1-01（最終保留區的歷史回放外洩）必須在 Wave 2B 調整任何策略參數**之前**修好，或至少作為 Wave 2B 的第一個提交。原因是 Wave 2B 本身就是策略開發；如果開發期間能在圖表上看到 `2025-12-04`–`2026-12-04` 的逐筆 realized R，最終保留區就等同被提前消耗。P1-02 到 P1-04 不擋 Wave 2B，但需在 CV-05 收尾或上線前修好。

---

## 2. 實測檢查證據

| # | 指令／動作 | 結果 |
|---|---|---|
| E1 | `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/gabfin/indicators/test_swing.py tests/gabfin/strategies/test_chart_annotations.py tests/gabfin/test_swing_indicators.py` | **58 passed**（16.27s） |
| E2 | 同上，再加 `tests/gabfin/test_strategies_api.py tests/gabfin/research/test_playbooks.py tests/gabfin/test_swing_strategies.py` | **159 passed**，0 failed（34.33s） |
| E3 | `apps/desk-web> npx --no-install tsc --noEmit -p .`（沒有跑會改寫 `generated.ts` 的根目錄 `npm run typecheck`） | **exit 0** |
| E4 | 唯讀腳本 `check_playbooks.py`：`StrategyPlaybooks.from_directory` 連續載入兩次 | **36 張卡**（16＋16＋4）**＋50 篇筆記**；兩次的 `content_hash` 完全相同，可重現 |
| E5 | 同上：用 `RuleCard.model_validate` 測 `source_urls` | `javascript:`、`file:`、`data:`、`JAVASCRIPT://`、`ftp:`、含空白、含 `"`、含 NUL 都被拒絕；只接受 `https://ok.example/a` |
| E6 | 同上：FTS5 輸入 `"`、`a OR b`、`NEAR(x y)`、`*`、`title:VCP`、SQL 注入字串 | 都當作字面片語處理，沒有例外，結果為 0 筆；`VCP` 回 5 筆、`AVWAP` 回 4 筆 |
| E7 | 唯讀腳本 `check_tape.py`，用真實 `runtime/swing-dataset-v1` tape（`2021-01-04`–`2026-12-04`，1,488 根）和 `StrategyLab.bars` | NVDA：`seed==incremental` **True**；25 個隨機截點前綴 **0 不一致**；`anchor_day > day` **0 次**；圖表層（`jlaw_vcp`／`donchian_atr` × `1day`／`1week` × 6 個截點）**0 不一致**；每組 VPFR 的 Σshare 都 ==1、POC 恰好 1 個 |
| E8 | 同上：截點設在週三 `2026-11-18`，看 `1week` | `is_complete_week=False`，`dry_volume=None`，`sma30w_breakdown=None`，`stage=None`，有「當週未收盤」警示 |
| E9 | 同上：預設截點（`cutoff=None`，時鐘設在 2026-12-07）下的 `historical_setups` | 落在 holdout 內的交易：NVDA `donchian_atr` 7/11、`rsi2_pullback` 12/17；AAPL `donchian_atr` 7/11、`rsi2_pullback` 15/19、`jlaw_vcp` 1/1；TSLA 6/10、9/11；META 5/9、2/6。**每筆都帶 `realized_r`**（證據見 P1-01） |
| E10 | 同上：同一天比較 `1day` 和 `1week` | 四檔的 `1day` 都是 `spy_regime.below_sma_200=True`，並有「SPY 低於 200 日均線・大盤偏弱」；`1week` 的 `spy_regime=None` 且**沒有警示**（P1-02） |
| E11 | 計時：`StrategyLab.bars`（NVDA＋SPY）＋ `build_chart_annotations` | 讀 tape 1.683s，日 K 建構 0.503s，週 K 建構 0.065s |
| E12 | 標記密度（最近 180 根日 K，`jlaw_vcp`） | `undercut_and_rally`：NVDA 50、AAPL 42、XOM 43、COST 52（佔 23–29% 交易日）；`pocket_pivot` 13–21；`rs_blue_dot` 0–4 |
| E13 | `Select-String` 掃描 `apps/desk-web/src` | 沒有 `dangerouslySetInnerHTML`、`innerHTML`、`insertAdjacentHTML`、`window.open`、`eval`、`new Function`；沒有任何 `gradient(`；`lightweight-charts` 只在 `features/chart/{chart-port.ts,jlaw-primitives.ts,SwingChartCanvas.tsx}` 匯入 |
| E14 | 以 AST 和 grep 檢查六個模組的 import | `swing.py`、`chart_annotations.py`、`strategies.py`、`playbooks.py`、`swing_replay.py`、`swing_strategies.py` 都沒有 `gabfin.oms`、broker、providers、alpaca、futu 的 import |
| E15 | 讀取下列檔案 | `swing.py`、`chart_annotations.py`、`api/strategies.py`、`api/auth.py`、`api/sessions.py`（CSRF）、`swing_replay.py`、`playbooks.py`（L30–50）、三份規則卡 JSON、`scoreboard.json`（`holdout_reserved_from`）、`oms/{account,desk,position_value}.py`（`gross_exposure` 單位）、前端 `StockDetail.tsx`、`ChartInspector.tsx`、`ChartPanel.tsx`、`SwingChartCanvas.tsx`、`jlaw-primitives.ts`、`strategies.ts`、`App.tsx`、`ChatDrawer.tsx`，以及兩個 API 測試和 e2e 測試的 fixture 日期 |

---

## 3. 分級問題清單

### P0（Blocking 阻斷）

無。

### P1（Important／上線前應修）

#### P1-01　預設圖表在最終保留區（`2025-12-04`–`2026-12-04`）上做策略回放，並顯示逐筆 realized R

- **證據**
  - [strategies.py:594-611](services/gabfin/api/strategies.py)：沒帶 `cutoff` 時用 `strategies.clock()`，所以 `daily(key, end)` 會讀到 tape 最後一天 `2026-12-04`。
  - [chart_annotations.py:281](services/gabfin/strategies/chart_annotations.py)：`replay_equities(..., end=bars[-1].day)` 一路回放到最後一天。
  - [chart_annotations.py:285-305](services/gabfin/strategies/chart_annotations.py)：輸出 `exit` 和 `realized_r`。
  - [jlaw-primitives.ts:983-1020](apps/desk-web/src/features/chart/jlaw-primitives.ts)：把這些結果畫在圖上。
  - `runtime/swing-dataset-v1/scoreboard-v1/scoreboard.json:6,54-55`：`final_consumed: false`，`holdout_reserved_from: 2025-12-04`。
  - 實測 E9：每檔每個 lens 在 holdout 內會露出 1–15 筆交易的 realized R。18 檔 × 4 個 lens 加起來，等於在 UI 上把整個 holdout 回測做了一遍。
- **影響**：這違反「holdout 只能消耗一次」的研究治理（`decisions.md:159`，SW-10），也和 Phase C 報告的「holdout 0 消耗」相矛盾。Wave 2B 調參時只要有人（使用者或代理）看過圖表，最終驗證就失去樣本外的效力。不影響交易安全（`execution_authority='none'`）。測試和 e2e 只用合成資料（API 測試 tape 截至 `2025-11-28`，單元測試到 2024，e2e 是 mock），**測試本身沒有碰 holdout**。
- **最小修復**
  1. `StrategyLab` 讀 `scoreboard()` 的 `holdout_reserved_from`；只要 `final_consumed is not True`，就把它當作 embargo 日傳給 `build_chart_annotations(..., replay_embargo=date)`。
  2. `_historical_setups`：`replay_equities(..., end=min(bars[-1].day, embargo - 1 day))`；或繼續回放，但把 `signal_day >= embargo` 的 setup 的 `exit`／`realized_r` 設成 `None`，並加上 `holdout_redacted: true`。
  3. 加警示「最終保留區間內歷史回放已遮蔽」。
  4. 補一個測試：沒有消耗 holdout 時，`entry_day >= embargo` 的 setup 不可帶 `realized_r`。
  - `active_structure`（今天的即時結構／訊號）是副駕駛的即時用途，不屬於 holdout 評估，可以保留。

#### P1-02　`1week` 視圖缺少 SPY 大盤狀態和「SPY 低於 200 日均線」警示（指定抽查項）

- **證據**
  - [strategies.py:604-607](services/gabfin/api/strategies.py)：`if timeframe == '1day' and lens != 'none':` 只在日 K 才載入 SPY，週 K 時 `benchmark=()`。
  - [chart_annotations.py:398-402](services/gabfin/strategies/chart_annotations.py)：週 K 分支直接寫死 `'spy_regime': None`，也不加 SPY 警示。兩層都缺，只改 API 不夠。
  - 實測 E10：截至 `2026-12-04`，四檔日 K 都是 `below_sma_200=True`，週 K 卻是 `None` 而且沒有警示。
- **影響**：目前**真實存在**的大盤偏弱風險訊息，在週 K 視圖上完全消失。週 K 正是使用者判斷 Weinstein 階段、決定要不要進場的視角。前端 [ChartInspector.tsx:200-201](apps/desk-web/src/features/chart/ChartInspector.tsx) 的 `spyBearWarning` 因此永遠是 false。屬於風控資訊遺漏，不是因果錯誤，所以列 P1。
- **最小修復**
  1. API：改成 `if lens != 'none':`，週 K 也載入 `_spy_bars(stock, spy)`。
  2. 建構器的週 K 分支：用和日 K 相同的語意（按股票交易日對齊、缺 SPY 就視為缺值）算出截點當天的 `spy_close` 和 `spy_sma_200`。最省事的做法是對齊後的 SPY 收盤跑一次 `_Mean(200)`；或沿用 `SwingIndicatorEngine(sessions).seed(bars, benchmark)[-1]` 的 `spy_close`／`spy_sma_200`（約多 0.4s）。接著填好 `spy_regime`，`below_sma_200` 為 true 時加入同一句警示。
  3. 補一個測試：同一個截點下，`1week` 和 `1day` 的 `spy_regime` 要相同，警示也要一致。

#### P1-03　What-If 把 `gross_exposure`（美元金額）當成比例或百分比，有持倉時試算失效

- **證據**
  - [ChartInspector.tsx:97-102](apps/desk-web/src/features/chart/ChartInspector.tsx)：`gross <= 2 ? gross*100 : gross` 是用猜的。
  - 後端單位是美元：[position_value.py:55](services/gabfin/oms/position_value.py) 寫的是 `sum(abs(market_value)) == capture.gross_exposure`；[account.py:27](services/gabfin/oms/account.py) 和 [desk.py:44](services/gabfin/oms/desk.py) 也一致。
- **影響**：只要有 $35,000 的持倉，`exposureInput` 就會變成 `35000`，超過 [ChartInspector.tsx:180-182](apps/desk-web/src/features/chart/ChartInspector.tsx) 的 `<= 200` 檢查，整個試算顯示 `—`。如果持倉只有 $1.5，會被當成 150%。也就是說，「下單後總曝險」在有持倉時永遠錯誤或不可用。
- **最小修復**：`liveExposurePct = gross_exposure / liveEquity * 100`（兩者都要是有限值，且 equity > 0）。拿不到 equity 時回 `null`，讓使用者手動填。補 Vitest 或 e2e 測試：`gross_exposure='35000'`、`equity='100000'` 時要得到 `35.0`。

#### P1-04　持倉成本線會用錯的成本：最新一筆買單成交價，或 `market_value/qty`（現價）

- **證據**
  - [StockDetail.tsx:88-108](apps/desk-web/src/features/market/StockDetail.tsx)：broker 持倉契約（[desk.ts:7](apps/desk-web/src/shared/transport/desk.ts)）只有 `symbol/quantity/market_value/mapping`，所以 `avg_entry_price`／`cost_basis` 永遠拿不到，最後會落到 `filledBuy` 或 `marketValue / qty`。
  - `account.orders` 由 [desk.py](services/gabfin/oms/desk.py) 用 `ORDER BY created_at DESC` 排序，`find` 取到的是**最新**一筆成交的買單，不是平均成本。
  - [StockDetail.tsx:134-141](apps/desk-web/src/features/market/StockDetail.tsx) 的內部持倉分支也有同樣問題。
- **影響**：分批買入、或部分賣出後又再買時，成本線和未實現損益就是錯的。落到 `market_value/qty` 時，畫出來的「成本線」其實是現價，損益接近 0%，看起來卻像真實成本。誤導性的財務資訊會直接影響停損和加碼判斷。
- **最小修復**：只有在權威的平均成本可得時才畫成本線（例如後端在 `positions` 加上 `avg_entry_price`，或用 `lots` 按成交量加權平均）。否則回 `null`，Inspector 顯示「成本未知（帳戶快照未提供均價）」。**不要**退回用 `market_value/qty` 或單筆成交價。

### P2（Minor 改善建議）

| # | 問題 | 證據 | 影響 | 最小修復 |
|---|---|---|---|---|
| P2-01 | 焦點在 `<button>`／`<summary>`／`<a>`／可捲動容器時，快捷鍵會攔截 Space 和方向鍵 | [StockDetail.tsx:62-70](apps/desk-web/src/features/market/StockDetail.tsx) 的 `isEditableElement` 只排除 input、textarea、select、contenteditable；[StockDetail.tsx:299-308](apps/desk-web/src/features/market/StockDetail.tsx) 會 `preventDefault()` 後切換股票；頁面上有 `<summary>`（L637、L643、L647、L677）和多個 button | 用 Tab 移到按鈕或 `<details>` 後按 Space，不會觸發按鈕，而是**跳到下一檔股票**，違反 WCAG 2.1.1。方向鍵也無法捲動 Inspector。另外沒有檢查 `event.repeat`，長按會連續換股、連續送出 triage | 把 `button, summary, a[href], [role=button], [role=tab], [role=listbox], [role=slider], [tabindex]:not([tabindex="-1"])` 也排除（Space 和方向鍵都適用）；加上 `if (event.repeat \|\| event.defaultPrevented) return;` |
| P2-02 | 切換 symbol、時框、lens 時，畫面仍顯示舊資料 | [StockDetail.tsx:216-218](apps/desk-web/src/features/market/StockDetail.tsx) 和 [ChartPanel.tsx:96-98](apps/desk-web/src/features/chart/ChartPanel.tsx) 只把 loading 設 true，沒有清掉舊的 `swingData`；Inspector 的 entry/stop 會依 `symbol` 同步（[ChartInspector.tsx:155-158](apps/desk-web/src/features/chart/ChartInspector.tsx)） | AbortController 能防止舊回應覆蓋新回應（已確認），但新請求約 2.2s（E11）回來之前，B 股的標題下會顯示 A 股的 K 線、結構和 What-If 預設值；週 K 標題下也會短暫畫出日 K 資料 | 請求開始時 `setSwingData(null)`，或渲染前檢查 `data.symbol === symbol && data.timeframe === timeframe && data.lens === lens` |
| P2-03 | Triage 連續寫入有競態，失敗也不回滾 | [App.tsx:111-124](apps/desk-web/src/app/App.tsx) 先樂觀更新再 `void save...`；[App.tsx:91-99](apps/desk-web/src/app/App.tsx) 的 hydrate 會整個覆蓋 `triageMap` | 快速按 1→2→3 時，伺服器可能依到達順序存成 2；寫入失敗時畫面和伺服器不一致；hydrate 前的本機標記會被覆蓋；登出後舊標記仍留著 | 每個 symbol 只保留最新請求（用序號，或 abort 前一個）；失敗時回滾成上一個值；hydrate 時和本機尚未送出的值合併 |
| P2-04 | `strategy-triage.json` 沒有筆數上限；檔案壞掉會讓讀寫一律 503 | [strategies.py:273-298](services/gabfin/api/strategies.py) | 只有 owner 加 CSRF 才能寫，風險低；但每次寫入都重寫整個檔案，成本 O(n)，筆數沒有上限。`_triage_rows` 遇到壞檔一律丟 `ValueError`，之後只能手動修檔 | 加 `MAX_TRIAGE_ROWS`（例如 1,000），超過時回 409 或 422；壞檔就隔離並改名成 `.corrupt-<ts>`，再回空集合，或保留 503 但寫一行 log |
| P2-05 | `note` 用 `<…>` 正則清除會吃掉合法文字 | [strategies.py:105](services/gabfin/api/strategies.py) | 例如 `"價 <100 且 >90"` 會變成 `"價 90"`。React 本來就會跳脫輸出，不需要清除 HTML | 只移除 `Cc`/`Cf` 字元並正規化空白，`<` 和 `>` 原樣保存 |
| P2-06 | CLV 在 H==L 時的定義和規則卡不一致 | [swing.py:529](services/gabfin/indicators/swing.py) 回 `0.5`（測試 [test_swing.py:40,44](tests/gabfin/indicators/test_swing.py) 也這樣斷言）；`uspa.orderflow.daily-proxy` 卡片（`us-price-action-trap-avwap-cards.json:92`）寫的是「H = L 時記為缺值」。值域 `[0,1]`（IBS）和卡片一致 | 研究時一字線（停牌、漲跌停、低流動性）會被當成中性 0.5 收進統計，卡片本身也提醒「混用不同 CLV 定義」是陷阱 | 二選一：程式改回 `None`，或把卡片改成「記為 0.5（中性）」。兩邊對齊並補測試 |
| P2-07 | `undercut_and_rally` 和 `pocket_pivot` 標記太密，沒有趨勢背景和量能確認 | [swing.py:331-341,488-491](services/gabfin/indicators/swing.py)（支撐包含 20／50 日通道低點，1–3 日內收回即成立）；[chart_annotations.py:331-334](services/gabfin/strategies/chart_annotations.py)；E12 實測 U&R 佔 23–29% 交易日 | 指標本身符合計劃 L61 的定義，但規劃 L28 寫「帶量收回」，卡片的情境是 Stage 2，程式兩者都沒做。180 根 K 線上約 50 個標記，訊號被稀釋，使用者容易誤當成買點 | 指標保持不變，留給 Wave 2B 的 `avwap_bear_trap_swing` 加 gating；**圖表標記層**只在 Stage 2 或 `close > sma_50` 時顯示，並要求收回日量比 ≥ 1.0；同一個 level 連續觸發時去重 |
| P2-08 | 單日缺 SPY 就清空 RS 藍點的 251 日歷史 | [swing.py:350-353](services/gabfin/indicators/swing.py) | 偏保守、不會前視，但一次資料缺口會讓藍點沉默 251 個交易日 | 缺值時跳過、不清空，或只在 SPY 缺口超過 N 日時才重置；並在 `warnings` 揭露 |
| P2-09 | 客戶端 abort 後，伺服器仍在算；沒有快取 | [strategies.py:587-613](services/gabfin/api/strategies.py) 是同步 `def`，跑在 threadpool；E11 一次請求約 2.2s | 快速 `1m→D→W` 切換或換股時，前一個請求的運算不會取消，threadpool 會堆積 | 對 `(symbol, lens, timeframe, limit, cutoff, 最新 manifest 指紋)` 做小型 LRU 快取；SPY tape 也可以按同一個指紋快取 |
| P2-10 | AVWAP 重新錨定時，線會連到新錨點；錨點標註會被夾到視窗起點 | [SwingChartCanvas.tsx:446-466](apps/desk-web/src/features/chart/SwingChartCanvas.tsx) 把整條 `anchored_vwap` 當成一條 `LineSeries`；[jlaw-primitives.ts:875-891](apps/desk-web/src/features/chart/jlaw-primitives.ts) 搭配 `findBarIndex(..., true)`（[L180-186](apps/desk-web/src/features/chart/jlaw-primitives.ts)） | 這不是前視，每一點都是當時已知的值（E7 檢查 `anchor_day > day` 為 0 次），但重新錨定處會畫出一段假的連續斜線。錨點早於視窗時，圓點畫在第 0 根，標籤卻是真實日期 | 依 `anchor_day` 分段，用多條 series，或在錨點切換處插入 whitespace；錨點落在視窗外時改顯示「◀ AVWAP mm-dd」，不要畫圓點 |
| P2-11 | What-If 部位計算沒有現金／配置上限，和後端成本口徑不同；也沒檢查帳戶快照是否過期 | [ChartInspector.tsx:191-197](apps/desk-web/src/features/chart/ChartInspector.tsx) 對照 [swing_replay.py:163-172](services/gabfin/strategies/swing_replay.py)；[ChartInspector.tsx:89-95](apps/desk-web/src/features/chart/ChartInspector.tsx) 沒看 `account.quality` | 停損很緊時 `shares*entry` 可能超過權益（`weightPct > 100%`）卻不提示；沒有計入滑價和佣金；`quality='stale'` 的權益仍會自動帶入 | 用 `min(風險股數, 權益*上限/價格, 現金/價格)`，超過上限要提示；`quality !== 'available'` 時不要自動帶入，或加上「快照過期」標記 |
| P2-12 | 其他小項 | (a) [strategies.ts:499-509](apps/desk-web/src/shared/transport/strategies.ts) 的 `readJson` 沒有在執行期檢查 `execution_authority === 'none'`；(b) [chart_annotations.py:185-190,216](services/gabfin/strategies/chart_annotations.py) 的 JLaw 預設硬停損等於支撐價，落在支撐區上緣，而不是區間下緣 `×0.985` 之下；(c) [chart_annotations.py:14](services/gabfin/strategies/chart_annotations.py) 匯入了 `swing_strategies` 的私有函式 `_stage2_checks`，和 Wave 2B 耦合；(d) [chart_annotations.py:63-64](services/gabfin/strategies/chart_annotations.py) 的 VPFR 會默默略過 `volume=None` 的 K 線，沒有警示 | 縱深防禦和可維護性 | (a) 加一個 type guard，不符就丟 `StrategyRequestError`；(b) 停損改用 `min(support*0.985, …)`，並在測試中鎖定；(c) Wave 2B 不可改 `decide_entry/decide_exit/_stage2_checks` 的簽名，或把它們提升成公開 API；(d) 有缺量的 K 線時加警示「部分 K 線缺成交量，未計入量價分佈」 |

---

## 4. 已驗證通過項目（Verified Clean）

**Quant 和因果性**
1. **`anchored_vwap`／`avwap_anchor_day`**（[swing.py:284-306,509-516](services/gabfin/indicators/swing.py)）
   - 樞紐低點要到 r2 收盤才確認，確認後只用 `window[-3:]`（center、r1、r2，全都 ≤ t）重新累計 TP×V／V。突破日則以當日錨定。
   - 已輸出的 `SwingPoint` 不會被改寫。缺量時值保持 `None`，直到重新錨定。
   - 合成測試和真實 tape 都通過：`anchor_day > day` 0 次，前綴 0 不一致。
2. **`pocket_pivot`**：只看前 10 個方向日；沒有下跌日或有缺量時為 false。**`up_down_volume_ratio`**：20 日窗口，下跌量為 0 或有缺量時為 `None`，不會除以 0。
3. **`undercut_and_rally`／`undercut_reclaim_level`**：只用前一根收盤和既有支撐（L488-491，在當日 `_vcp.add` 和通道更新**之前**取得），在當日或之後 3 日內收回才成立。沒有偷看未來的收回日。
4. **`rs_blue_dot`**：`ratios` 的 `maxlen=251`，判斷式是 `ratio > max(prior 251)`，不含當日；有 5 日冷卻，或「連續 2 日低於 RS 高點且股價距 52 週高 ≤15%」可重新武裝。合成資料和真實 NVDA 都驗證 `seed(bars, spy) == 逐筆 update`。
5. **VPFR**（[chart_annotations.py:52-80](services/gabfin/strategies/chart_annotations.py)）：先過濾 `day <= cutoff_day`；24 個桶；用 `Fraction` 加最大餘數法，總量大於 0 時 Σ`volume_share` **精確** ==1，總量為 0 時全為 0；H==L 時 step=0，全部落在第 0 桶。
6. **XNYS 週 K 防護**（[chart_annotations.py:87-151](services/gabfin/strategies/chart_annotations.py)）：完整週的定義是當週實際交易日完全等於 XNYS 交易日；只有完整週才計算 SMA、量比、`dry_volume`、`sma30w_breakdown`、`stage`；遇到缺口週會重置滾動窗口；當週未完成時加入「當週未收盤」。週三截點的實測見 E8。
7. **`historical_setups` 的成交時序**：訊號在 t 日收盤產生，`Pending` 在 t+1 開盤成交（[swing_replay.py:282-303](services/gabfin/strategies/swing_replay.py)）；停損依成交價計算，並在當日 `low` 檢查；四個 lens 都有 `EntryStop`，所以 `initial_risk` 不會是 `None`。測試 `test_replay_only_adds_entry_and_realized_r_once_their_bars_are_final` 通過。
8. **截點鎖定**：`cutoff` 會在讀 tape **之前**修剪 partition（`test_chart_cutoff_prunes_future_partitions_before_tape_read`），完整資料和截斷資料的輸出完全相同（E7）。
9. 時框守門：分鐘線一律回 `supported_for_timeframe=False`、空的 overlays、`execution_authority='none'`。

**後端安全**
10. 零 OMS／broker／provider 匯入（AST 測試加 grep，E14）。
11. `/catalog`、`/scan`、`/swing-indicators`、`/chart-annotations`、`/triage`（GET 和 POST）、`/pinescript`、`/playbooks` 全部回傳 `execution_authority='none'`，Pine 腳本只有 `plot`/`plotshape`，沒有 `strategy.*`。
12. 認證（[strategies.py:468-490](services/gabfin/api/strategies.py)）
    - GET：session 加 `READ_MARKET`，且必須是 OWNER。帶 `Origin` 時必須完全一致，沒帶 `Origin` 時視為同源（`read_origin`）。
    - POST：`Origin` 必須完全一致（401），且 `store.check_csrf(token, X-CSRF-Token)` 必須通過（403）。
    - 測試已涵蓋：無 session 401、無 CSRF 403、外來 Origin 401、缺 Origin 401；寫入失敗會清掉暫存檔、原檔不變。
13. 輸入驗證
    - `symbol` 必須符合 ASCII 正則，長度 ≤15；`grade` 為 `StrictInt` 1–3 或 null，`True` 和 `'1'` 都回 422；`note` ≤200 字，並移除 Cc/Cf（含 bidi 控制字元）；`extra='forbid'`（例如帶 `execution_authority` 會回 422）。
    - `limit`：圖表 60–365，其他端點有各自上限；`cutoff` 必須是 `YYYY-MM-DD`、不可晚於今天、必須是本機 tape 的最後一個交易日，否則 400；未知的 lens 或 timeframe 回 400；沒有日 K 資料回 404；tape 或日曆異常回 503。
14. `_atomic_write`：寫暫存檔、fsync、replace，失敗時 `finally` 會清掉暫存檔；有 RLock 保護同一行程內的讀寫。
15. `RuleCard.source_urls`：雙重檢查（`^https?://[^\s<>"']+$` 正則加 `HttpUrl`），實測擋下 `javascript:`、`file:`、`data:`、`ftp:`（E5）。`content_hash` 可重現（E4）。FTS5 把使用者輸入當字面片語，運算子不會進入 `MATCH`（E6）。

**前端**
16. 沒有任何不安全的 DOM 寫入或 `window.open`（E13）。PineScript 只透過 `navigator.clipboard.writeText` 寫入純文字，失敗時會降級並提示。
17. chart-annotations、triage、`/v1/account` 三個請求都有 AbortController，並在 `signal.aborted` 時丟棄結果，不會發生舊回應覆蓋新回應（舊資料暫留問題見 P2-02）。
18. Canvas 安全
    - 所有數值都先經 `parseFiniteDecimal` 過濾。`xOfIndex`／`yOfPrice` 遇到 null 或 NaN 都會回 null。`deoverlapAxisTags` 會先排除非有限的 y。
    - 空 K 線時會清空 series 和 primitive；缺 `volume_profile` 或 `active_structure` 時有 `hasChartOverlays` 和 `?.` 防護；VPFR 有 `maxShare > 0` 的防護。
    - 卸載時依序執行 `ResizeObserver.disconnect`、`unsubscribeCrosshairMove`、`chart.remove()`，primitive 的 `detached()` 也會清掉參考。
19. 快捷鍵隔離（P2-01 的邊界例外除外）：會排除 `Ctrl`/`Alt`/`Meta`/`isComposing`、可編輯元素，以及 `ChatDrawer` 開啟或 `PlannedDialog` 開啟時（`shortcutsDisabled={chatOpen || planned !== null}`，見 [App.tsx:355](apps/desk-web/src/app/App.tsx)）。
20. `/v1/account` 嚴格唯讀：只有 GET，失敗時降級成手動輸入 $100k。
21. 修改過的 CSS 和 TSX 中沒有任何 `gradient(`；`lightweight-charts` 的匯入只出現在 `features/chart/` 內；`1m` 仍走原本的 `ChartCanvas` 和 WS 訂閱（[ChartPanel.tsx:76-81](apps/desk-web/src/features/chart/ChartPanel.tsx)），切到日 K／週 K 時才暫停訂閱。`tsc --noEmit` 通過（E3）。

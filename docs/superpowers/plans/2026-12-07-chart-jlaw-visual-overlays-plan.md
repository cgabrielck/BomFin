# GabFin 專業券商級圖表與波段工作區完整計畫（Rev 3 — 跨券商調研「一步到位」定稿版）

- **日期**：2026-12-07（Rev 3 — 整合 8 大國際券商與專業終端調研成果之完整架構定稿）
- **狀態**：`plan-v3-ready`（純規劃定稿，等待使用者最後確認後立即按 Wave 1 → Wave 2 啟動實作）
- **隸屬總計劃**：[2026-12-07-swing-copilot-master-plan.md](./2026-12-07-swing-copilot-master-plan.md)
- **真實 NVDA 互動視覺參考（v2 Demo）**：[nvda-jlaw-demo.html](../../../runtime/demos/nvda-jlaw-demo.html) · [generate_nvda_jlaw_demo.py](../../../scripts/generate_nvda_jlaw_demo.py)
- **選配 TradingView 參考腳本**：[gabfin_jlaw_vcp_reference.pine](../../../runtime/demos/gabfin_jlaw_vcp_reference.pine)

---

## 1. 國際 8 大券商與專業圖表終端調研摘要（只取精華、去蕪存菁）

為確保 GabFin 個股頁與圖表設計「一步到位」、避免日後反覆重構，我們系統性調研了 8 個美股波段交易員與專業投資人最常使用的平台，並只挑選**能以 GabFin 現有真實資料 100% 無前視實作、且真正幫初學者提高勝率與風控紀律**的高價值設計：

| 標竿平台 | 該平台最受好評的核心功能 | GabFin 採納與落地方案（零額外付費依賴） |
|---|---|---|
| **TradingView** | `#131722` 深色終端配色、`#26A69A/#EF5350` 經典 K 線、頂部單行浮動 OHLCV Legend、**多頭盈虧比框（Long Position R:R Box）**、十字線磁吸與右軸價格標籤 | 專案已內建官方 **`lightweight-charts 5.3.0`**，直接以 `ISeriesPrimitive` 原生 Canvas 外掛實作紅綠 R:R 框、錨定區間與右軸防碰撞 |
| **MarketSurge (IBD)** & **Deepvue** | JLaw / Minervini 本人主力終端：**RS 相對強度線＋「藍點（RS 率先創 52 週新高 Blue Dot）」**、VCP 平滑弧形基底＋基底深度/週數標記、**日線／週線（`30WMA`）一鍵切換** | 全部以現有日線 OHLCV＋SPY 免費因果算出：新增 **RS 藍點標記**、**平滑 VCP 弧線（含總深度與週數）**、以及 **`D / W` 日週切換**（週線自動切 `SMA10W / SMA30W / SMA40W` Stan Weinstein 四階段檢核） |
| **Futu (moomoo)** & **Webull** | 圖表上直接疊加**「既有持倉均價線＋浮動盈虧膠囊」**、右側淡色**籌碼分佈（Volume-by-Price）**直觀顯示壓力/支撐籌碼區、直覺式側欄下單預覽 | 連動既有 `/v1/account` 在圖表上直接畫出**持倉成本線**；用現有日線 OHLCV 計算可開關的**極淡右側量價分佈（VPFR）**，清楚標示上方套牢壓力與下方支撐籌碼 |
| **TrendSpider** & **Thinkorswim** | **Auto-Anchored VWAP（自動錨定成交量加權均價）**追蹤主力成本、時間軸**事件防護旗標**（避免在財報／重大宏觀事件前誤觸地雷） | 新增可選圖層 **Auto-AVWAP**（自動錨定於最近確認波段低點或突破起漲日，100% 因果計算）；底部時間軸整合已驗證宏觀事件位，缺財報日來源時明確顯示「財報日未接入・下單前請核對」，絕不杜撰 |
| **IBKR Desktop** | **What-If 下單前風控預覽**（不只算單筆股數，還先算「買完這筆後總倉位曝險變成幾 %、是否違反大盤漸進式曝險」） | 升級右側計算器為 **What-If 交易計畫預覽卡**：連動 `/v1/account` 淨值與現有持倉，即時顯示「單筆風險 %」「買後總曝險 %」「是否觸發 JLaw 大盤空頭／調整市曝險紅旗」 |
| **Koyfin** & **OpenBB** | **零滑鼠極速掃描工作流**（`Space` / `↑` / `↓` 秒切觀察清單下一檔股票 ＋ 單鍵 `1/2/3` 旗標分級）＋ 可折疊右側 Inspector 雙欄佈局 | 於個股工作區內建**鍵盤極速掃描模式**：按 `Space` / `↓` / `↑` 瞬間切換候選池／觀察名單股票，按 `1`（A 級待突破）/ `2`（觀察）/ `3`（跳過）即時標記並持久化，60 秒掃完每日清單 |

**刻意排除的反模式（不讓系統變雜亂）**：不做社交貼文／彈幕、不做花俏漸層動畫、不一次把 10 條粗線全開在圖上、絕不在未確認下單前自動送出任何真實或模擬委託。

---

## 2. 「一步到位」最終介面佈局藍圖（StockDetail 專業波段工作區）

```text
┌──────────────────────────────────────────────────────────────────────────────────┐
│ [觀察列 / 鍵盤掃描: Space/↑↓]  NVDA 8/8 ● | AVGO 7/8 ● | AAPL 5/8 ○ | [1:A級][2:觀察][3:略過] │
├─────────────────────────────────────────────────────────────┬────────────────────┤
│ [D 日K | W 週K] [流派: JLaw VCP ▾] [圖層膠囊: 均線·支撐阻力·R:R框·VCP弧·RS藍點·AVWAP·籌碼] │  JLAW STAGE 2 體檢 │
│ NVDA · 日線  2026-12-04  開.. 高.. 低.. 收.. 量..            │  [8 項迷你綠/紅燈]  │
│ EMA21 ...  SMA50 ...  SMA200 ...  RS vs SPY ...             │────────────────────│
│                                                             │  WHAT-IF 風控預覽   │
│         [ TradingView lightweight-charts 5.3.0 ]            │  帳戶淨值 / 風險 %  │
│         • 錨定局部支撐 / 阻力帶 (+3% 禁追高)                  │  Pivot / 硬停損    │
│         • 紅綠 Long Position R:R 盈虧比框                    │  建議股數 / 最大虧損│
│         • 平滑 VCP 弧形碗底 (T1→T2→T3 + 基底深度/週數)        │  買後總曝險 % 警示 │
│         • MarketSurge RS 藍點 (●) & Auto-AVWAP              │────────────────────│
│         • 既有持倉成本線 (來自 /v1/account)                   │  事件與紅旗檢查     │
│         • 右側極淡籌碼分佈 (VPFR，可開關)                     │  (宏觀/財報提醒)   │
│         • 底部成交量柱 (放量亮綠 / 量縮淡紫) + 副圖 RS 線     │────────────────────│
│         • 嚴格右軸防碰撞價位膠囊 ＋ 磁吸十字線                │ [問AI JLaw視角]    │
│                                                             │ [生成交易草稿]     │
│                                                             │ [複製PineScript]   │
└─────────────────────────────────────────────────────────────┴────────────────────┘
```

### 視覺與體驗硬標準
- **雙主題同步**：完美支援 TradingView Dark（`#131722` / `#1E222D` / `#26A69A` / `#EF5350`）與 Institutional Light（`#FFFFFF` / `#F8FAFC` / `#089981` / `#F23645`），全程**零 CSS 漸層**、`14px` 正文 / `12px` 字級下限、全數值 `tabular-nums`。
- **預設乾淨不眼花**：首次進入只預設開啟 **4 個核心層**（`3 條細均線 EMA21/SMA50/SMA200` + `支撐/阻力帶` + `VCP 弧線與 RS 藍點` + `盈虧比 R:R 框`）；進階圖層（`Auto-AVWAP`、`籌碼分佈 VPFR`、`DTL 趨勢線`）以一鍵膠囊按需開啟並記住偏好。
- **可收合側欄與手機適配**：桌面可一鍵收合右側 Inspector 讓 K 線佔滿 100% 寬度；`390×844` 窄屏自動轉為上下堆疊，嚴格保證零橫向溢位。

---

## 3. 後端嚴格因果引擎與 API 契約（零前視偏差、零假資料）

### 3.0 二次審計補強（Rev 3.1 — 動工前再抓出的 4 個細部陷阱與硬護欄）
1. **VPFR 籌碼分佈的截斷日鎖定**：禁止在歷史回放時把「未來日線成交量」混入當日 VPFR！所有 VPFR 計算強制傳入 `cutoff_day`，只彙總 `day <= cutoff_day` 的已收盤成交量。
2. **RS 藍點（Blue Dot）防雜訊去重**：強勢牛股連續創高時若每日都畫藍點會變成滿圖麻點；改採**邊緣觸發＋基底冷卻（Edge-Triggered Cooldown）**——必須先落於 52 週 RS 高點下方至少 5 個交易日（或股價仍在距 52 週高 15% 內的基底整理區）再創新高才打藍點，每波基底只標出最關鍵的 1–3 顆主力領漲藍點。
3. **週線（`1week`）未收完當週防護**：聚合週線時以 XNYS 交易日曆判定每根週 K 的 `is_complete_week`；若為盤中／週三未收完之當週，**絕不**以殘缺週量誤判「量能枯竭」或 `SMA30W` 跌破，改於 UI 誠實顯示「當週未收盤」標章。
4. **鍵盤掃描焦點隔離與預設減法**：當游標停在任何 `<input>` / `<textarea>` / `<select>`（例如調整資金或搜尋欄）時，全域 `Space / ↑ / ↓ / 1 / 2 / 3` 快捷鍵立即讓位；圖面預設只開 **4 個核心層**（均線、`支撐阻力帶`、`VCP 弧線 + RS 藍點`、`盈虧比 R:R 框`），其餘 3 個進階層（`Auto-AVWAP`、`VPFR 籌碼分佈`、`DTL 趨勢線`）預設關閉、一鍵按需開啟，兼顧清爽與專業深度。

### 3.1 新增因果標註模組：`services/gabfin/strategies/chart_annotations.py`
1. **嚴格時框分離（Timeframe Guard）**：
   - `1day`（日線）：完整計算 JLaw Stage 2 / VCP / RS 藍點 / Auto-AVWAP / VPFR / DTL / 歷史因果買賣點。
   - `1week`（週線，由日線按 XNYS 週期無前視聚合）：計算 **Stan Weinstein 四階段**（`SMA10W / SMA30W / SMA40W`、`SMA30W` 斜率、週線基底深度與「三週緊縮 3 Weeks Tight」標記）！
   - 分鐘線（`1min` / `5min`）：明確回傳 `supported_for_timeframe: false` 並提示「波段形態僅適用於日 K／週 K」，**嚴禁跨時框誤導**。
2. **MarketSurge 風格 RS 藍點（100% 因果）**：
   - 計算 `rs_line[t] = close[t] / spy_close[t]`；當 `rs_line[t] > max(rs_line[t-251..t-1])`（嚴格只看前 251 個交易日，不含未來！）且處於上升基底整理期時，標記 `rs_blue_dot: true`。
3. **Auto-Anchored VWAP（100% 因果）**：
   - 自動錨定於當前視窗內最近一個已確認的**波段重要低點**（或最近一次 VCP 突破起漲日），逐日以 `Σ(typical_price × volume) / Σ(volume)` 嚴格往後累加，絕不使用未來成交量。
4. **Visible-Range Volume-by-Price（VPFR，24 層價位分桶）**：
   - 僅彙總當前顯示視窗內已收盤日線之成交量（依每根 K 線典型價分佈至 24 個等距價位帶），輸出 `volume_profile: [{ price_low, price_high, volume_share, is_poc }]`，標示最大成交密集價位（POC）。
5. **多流派支援（`lens` 參數）**：
   - `jlaw_vcp`（首發完整交付）
   - `qullamaggie`（`EMA10/21/SMA50` ＋ 旗形整理框 ＋ 突破量比）
   - `donchian_atr`（20 日突破線 ＋ 10 日出場線 ＋ `2×ATR` 移動停損）
   - `rsi2_pullback`（`SMA200` 底線 ＋ `SMA5` 反彈目標 ＋ `RSI(2) < 10` 訊號）
   - `none`（純淨 K 線）
6. **明確區分「歷史回放訊號」與「最新活體結構」**：
   - `historical_setups`：視窗內所有曾因果觸發的入場／出場／硬停損紀錄（含實測 R 倍數）。
   - `active_structure`：截至最新已收盤交易日的活體支撐區、阻力區、Pivot、+3% 禁追高上限、硬停損、VCP 弧線（含基底週數與最大深度）、預估 Risk/Reward 框、Stage 2 8 項逐條燈號與誠實裁決代碼。
   - **安全紅線**：全數 `execution_authority: "none"`、零 `gabfin.oms` / broker 匯入。

### 3.2 新增後端路由（於 `services/gabfin/api/strategies.py`）
- `GET /v1/strategies/chart-annotations?symbol=NVDA&lens=jlaw_vcp&timeframe=1day&limit=180`（需配對 session + `READ_MARKET`）
- `GET /v1/strategies/triage` & `POST /v1/strategies/triage`（需 session + Origin + CSRF，持久化使用者對觀察清單的 `1: A級待突破 / 2: 觀察中 / 3: 略過` 旗標分級，純研究整理，絕不賦予執行權）
- `GET /v1/strategies/pinescript?lens=jlaw_vcp`（選配 P2：回傳含誠實差異警語的 PineScript v5 視覺參考腳本）

---

## 4. 一步到位執行工單（分 2 波無衝突並行交付，零消耗 `claudeAgent` CLI）

### Wave 1：後端因果引擎 ＋ 前端原生 `lightweight-charts 5.3` 工作區
| 工單 | 負責模型（零 Claude CLI） | 交付與驗收標準 |
|---|---|---|
| **CV-01 & CV-02**（後端引擎與 API） | `codex / gpt-6.2-sol (xhigh)` | 實作 `chart_annotations.py`（日 K / 週 K 聚合、RS 藍點、VCP 弧線、Auto-AVWAP、VPFR 24 桶、4 流派、時框守門）＋ `/v1/strategies/{chart-annotations,triage,pinescript}` API；完整 TDD 測試覆蓋無前視前綴不變式、401/403 CSRF、零 OMS 匯入 |
| **CV-03**（原生 Canvas 圖元外掛） | `antigravity / gemini-4-neon (high)` | 新增 `apps/desk-web/src/features/chart/jlaw-primitives.ts`（基於 `lightweight-charts 5.3.0` `ISeriesPrimitive`）：繪製紅綠 Long Position R:R 框、平滑 VCP 弧線、錨定支撐阻力帶、右側極淡籌碼分佈 VPFR、RS 藍點、Auto-AVWAP、持倉成本線、DTL 趨勢線與右軸防碰撞；深淺雙主題即時同步 |
| **CV-04**（OpenBB × Koyfin 工作區與 Inspector） | `antigravity / gemini-4-neon (high)` | 升級 `StockDetail.tsx` / `ChartPanel.tsx` / 新增 `ChartInspector.tsx`：整合 `D/W` 切換、頂部 TradingView OHLCV Legend、鍵盤極速掃描（`Space / ↑ / ↓` ＋ `1/2/3` 旗標）、右側可折疊 Inspector（Stage 2 8 燈號 ＋ What-If 1% 風險與組合曝險預覽 ＋ 事件誠實警語 ＋「問 AI JLaw 視角」／「生成交易草稿」／「複製 PineScript」） |

### Wave 2：跨模型獨立審查 ＋ E2E 回歸 ＋ 實機啟動體驗
| 工單 | 負責模型（零 Claude CLI） | 交付與驗收標準 |
|---|---|---|
| **CV-05**（審查、E2E 與實機驗收） | 跨供應商獨立 Review（AGY `claude-opus-5-5`）＋ Playwright E2E ＋ 主代理整合 | 獨立複核因果無前視（特別檢查週 K 聚合、RS 藍點、Auto-AVWAP、VPFR 與既有持倉顯示無資料洩漏）；跑通 `tsc` / `vite build` / 新增 `chart-overlays.spec.ts`（1440×900 深淺雙主題 ＋ 390×844 零溢位 ＋ `D/W` 切換 ＋ 鍵盤掃描 ＋ Inspector 計算連動）；同步 `docs/memory/execution.md`；經使用者同意後重啟 `19443` 實機體驗！ |

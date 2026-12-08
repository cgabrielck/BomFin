# 期权買方策略（單腿 SPY call／put，paper）實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (Native, 已由 owner 授權決定). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 實作 SPY 單腿期權買方的信號、合約選擇、張數、事件窗口、回放驗收與出場判斷；全部預設關閉，只限 Alpaca paper。

**Architecture:** 純函數模組負責信號、合約、成本與回放（無 I/O）；張數沿用 RiskService 的既有 sizing 路徑；事件日曆由本機設定檔提供；OMS 期權下單不在本計畫（見 Task 7）；執行器工廠預設拒絕。

**Tech Stack:** Python 3、pytest、`Decimal`、現有 `services/gabfin` 模組。

**Spec:** `docs/superpowers/specs/2026-12-01-options-long-premium.md`

**Execution:** Native（本次對話逐任務實作，每任務結束跑測試後提交）。

## Global Constraints

- 標的只有 SPY。
- 到期 7–30 天；ATM 履約價。
- 買賣價差 ≤ 中間價 10%；未平倉量 ≥ 500；當日成交量 ≥ 100。
- 20 日已實現波動率在過去 252 日中的百分位 < 30（代替 IV 百分位）。
- 單筆最大虧損 ≤ 帳戶權益 0.5%，無條件捨去成整數張；不足 1 張拒絕。
- 每筆訂單佣金 2 美元。
- 買入成交價 = 中間價 + 25% × 買賣價差；賣出成交價 = 中間價 − 25% × 買賣價差。
- 進場：收盤後，20 日 EMA > 50 日 EMA 且收盤 > 20 日 EMA → call；反向 → put；其餘不交易。
- 出場（任一）：收盤後 20 日 EMA 下穿（call）或上穿（put）50 日 EMA；權利金虧損 ≥ 50%；事件前 1 個交易日；到期前 1 個交易日收盤前。
- 事件窗口：未來 2 個交易日內有事件，不開新倉；事件日曆缺失視為有事件。
- 回放通過：扣成本後同時優於「不交易」與「持有 SPY」；最大回撤 ≤ 10%。缺報價日跳過並計數，不估價。
- 執行器工廠預設拒絕，owner 審查後才可啟用。

## Review Focus

1. 歷史期權報價缺失或為 0：回放跳過並計數，不補價。 → Task 6
2. 事件日曆檔不存在或格式錯誤：視為有事件，不開新倉。 → Task 5
3. 帳戶權益不足 1 張：拒絕進場，不強買 1 張。 → Task 4
4. 到期前 1 個交易日仍未平倉：產生警示，不靜默持有到期。 → Task 2（出場判斷）
5. 出場條件同時成立（例如停損與方向反轉）：只產生一個出場原因，依優先序排列。 → Task 2

## Priority of exit reasons（定案）

同一根 K 線多個條件成立時，依序取第一個：
1. 到期前 1 個交易日（`expiry_day`）
2. 權利金虧損 ≥ 50%（`stop_loss`）
3. 事件前 1 個交易日（`event`）
4. 方向反轉（`trend_reversal`）

## Task 1–2 執行裁定（2026-12-01）

- 範圍只有 Task 1–2；保留既有混合工作樹與索引，不自動提交，不派 subagent。base `11d6633`，branch `feat/research-harness-langgraph`。
- Task 1：EMA 輸出由第 period 根開始，以 SMA 起算；不足資料不產生方向。RV 用 20 個 log returns 的 sample standard deviation × sqrt(252)，當期與前 252 個 RV 比較；百分位為 `100 * count(prior <= current) / 252`，最少 273 根收盤價；相等保守計入。
- Task 2：原日曆日減一／週一至週五 fallback 不符合交易日語意，撤回；新增必要 `calendar: CalendarSnapshot` 參數，沿用 XNYS 有限覆蓋契約，缺失／覆蓋不足／休市 trade_date 拋 ValueError。使用到期日前最後一個 regular session，支援假日與半日市，逾期未平仍回傳 `expiry_day`。
- `premium_now=None` 表示缺價，零值為有效 100% 虧損；排程到期／事件原因不依賴標的 bars 或當期權利金。函式只回傳原因，真正委託／未成交警示及盤中排程仍屬後續 runtime。
- Task 1–2：實作及驗證完成（下列原步驟作驗收清單；commit 未執行）。均已觀察缺少模組／函式 RED，再 GREEN；新增 39 項測試，最終策略回歸 87 passed。完整回歸結果由 `docs/memory/execution.md` 擁有。自查發現部分到期日日曆覆蓋錯被接受，新增失敗測試後修正。未經獨立審查，未啟用交易。

## Task 1: 趨勢與波動率信號

**Files:**
- Create: `services/gabfin/strategies/options_signal.py`
- Test: `tests/gabfin/strategies/test_options_signal.py`

**Interfaces:**
- Produces:
  - `ema(closes: Sequence[float], period: int) -> list[float]`（首值為前 `period` 根 SMA，之後 α = 2/(n+1)）
  - `entry_direction(closes: Sequence[float]) -> Literal["call","put"] | None`
  - `trend_reversed(closes, held: Literal["call","put"]) -> bool`（只在最後一根收盤判斷，EMA20 與 EMA50 由前一根到本根發生交叉）
  - `realized_vol_percentile(closes, window=20, lookback=252) -> float | None`（資料不足回傳 None）

- [ ] **Step 1: 寫失敗測試**：60 根單調上升收盤 → `entry_direction == "call"`；單調下降 → `"put"`；水平序列 → `None`。`trend_reversed` 對 call：構造前一根 EMA20 ≥ EMA50、本根 EMA20 < EMA50 → True。`realized_vol_percentile` 資料不足 252+20 根 → `None`。
- [ ] **Step 2: 執行確認失敗**：`pytest tests/gabfin/strategies/test_options_signal.py -v`，預期 FAIL（模組不存在）。
- [ ] **Step 3: 實作四個函式。**
- [ ] **Step 4: 執行確認通過**：同上指令，預期 PASS。
- [ ] **Step 5: 提交**：`git commit -m "feat(options): add trend and volatility signal"`。

## Task 2: 出場判斷

**Files:**
- Modify: `services/gabfin/strategies/options_signal.py`（新增函式，不改 Task 1 介面）
- Test: `tests/gabfin/strategies/test_options_exit.py`

**Interfaces:**
- Consumes: Task 1 `trend_reversed`。
- Produces: `exit_reason(*, held, closes, premium_now, premium_entry, trade_date, expiry, event_next_day: bool, calendar: CalendarSnapshot) -> str | None`，回傳值為 `expiry_day` / `stop_loss` / `event` / `trend_reversal` / `None`，依「Priority of exit reasons」排序。

- [ ] **Step 1: 寫失敗測試**：（a）到期前 1 個交易日同時方向反轉 → 回傳 `expiry_day`；（b）權利金下跌 50% 且無其他條件 → `stop_loss`；（c）`event_next_day=True` → `event`；（d）只有方向反轉 → `trend_reversal`；（e）全部不成立 → `None`。
- [ ] **Step 2: 執行確認失敗**。
- [x] **Step 3: 實作**，依優先序逐條判斷。依上方執行裁定使用必要 `CalendarSnapshot`；無日曆日或 weekday fallback。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

## Task 3–4 執行裁定（2026-12-01）

- Task 3–4 實作與聚焦驗證完成；原混合工作樹，不提交／啟用，不派 subagent。
- Contract 補上 `side` 與 `underlying`，並驗證 Massive `O:SPY...` 符號的日期／C/P／履約價一致；無效資料跳過，重複 symbol 資料衝突拒絕。規格 §3.2 優先於原計畫：先選最近合格到期日，再選 ATM；等距取較低履約價，固定結果不依輸入順序。
- 原每張加2美元 sizing 公式撤回：每筆訂單只收一次，張數 = floor((equity × ratio − 2) / (premium × 100))，最低0；502美元預算可買5張100美元權利金，非4張。只計開倉佣金，平倉2美元仍由後續回放單獨扣除。
- Decimal 對外，內部 Fraction 精確算術避免呼叫者低 precision 將張數往上捨入；成交價採 HALF_UP cents。size_option 為獨立計算函式，尚未接 RiskService／account-wide 預留，不能當成完整交易風控。
- 測試 RED（缺模組）→GREEN；策略＋風控213 passed。後續事件來源／回放／OMS／factory仍待。

## Task 3: 合約選擇

**Files:**
- Create: `services/gabfin/strategies/options_contract.py`
- Test: `tests/gabfin/strategies/test_options_contract.py`

**Interfaces:**
- Produces: `Contract` dataclass（`symbol, strike, expiry, bid, ask, open_interest, volume`）；`select_contract(chain: Sequence[Contract], *, spot, side, today) -> Contract | None`。

- [ ] **Step 1: 寫失敗測試**：ATM 履約價被選中；到期 6 天與 31 天被排除；價差 > 中間價 10% 被排除；未平倉量 499 被排除；成交量 99 被排除；無合約回傳 `None`。
- [ ] **Step 2: 執行確認失敗**。
- [ ] **Step 3: 實作**，過濾順序：到期窗口 → 報價完整 → 價差 → 未平倉 → 成交量 → 最接近現價的履約價。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

## Task 4: 成本、成交價與張數

**Files:**
- Create: `services/gabfin/strategies/options_costs.py`
- Test: `tests/gabfin/strategies/test_options_costs.py`
- Modify: `services/gabfin/risk/sizing.py`（新增獨立函式 `size_option`，不改既有 `size`）

**Interfaces:**
- Produces:
  - `COMMISSION_PER_ORDER = Decimal("2")`
  - `fill_price(bid: Decimal, ask: Decimal, side: Literal["buy","sell"]) -> Decimal`，結果四捨五入到小數 2 位。
  - `size_option(equity: Decimal, premium: Decimal, *, multiplier=100, max_loss_ratio=Decimal("0.005")) -> int`，回傳 0 表示拒絕。張數 = max(0, ⌊（equity × 0.005 − 2）÷（premium × 100）⌋)，佣金按每筆訂單收一次。

- [ ] **Step 1: 寫失敗測試（定案數值）**：
  - `fill_price(bid=Decimal("1.00"), ask=Decimal("1.20"), side="buy") == Decimal("1.15")`。計算：中間價 = (1.00 + 1.20) ÷ 2 = 1.10；價差 = 1.20 − 1.00 = 0.20；25% × 0.20 = 0.05；1.10 + 0.05 = **1.15**。
  - `fill_price(bid=Decimal("1.00"), ask=Decimal("1.20"), side="sell") == Decimal("1.05")`。計算：1.10 − 0.05 = 1.05。
  - `size_option(Decimal("100000"), Decimal("1.00")) == 4`。計算：(500 − 2) ÷ 100 = 4.98 → 4。
  - `size_option(Decimal("10000"), Decimal("1.00")) == 0`。計算：(50 − 2) ÷ 100 < 1 → 0。
- [ ] **Step 2: 執行確認失敗**。
- [ ] **Step 3: 實作**，全部使用 `Decimal`。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

## Task 5 執行裁定（2026-12-01）

- Task 5 程式與聚焦驗證完成，20項新增測試 RED缺模組→GREEN；策略＋risk233 passed。保留混合工作樹，未提交、未獨立審查、未啟用。
- 原tuple僅含日期無法識別過期資料，改為不可變 `EventCalendar(coverage_start, coverage_end, events)`；覆蓋日期含頭尾。檔案必須包含 schema_version=1.0、status=verified、明確coverage與CPI/FOMC清單。拒絕未知欄位／種類、非法日期、重複JSON key；未知或unverified回傳None。
- `blocked_by_event` 必須傳入可信 XNYS CalendarSnapshot，從today到第N個未來regular session（含當日／中間休市日事件）；半日市計一日。缺交易日曆／事件覆蓋、不足N日／today休市均阻擋，撤回weekday fallback。
- 隨附 `config/options/event_calendar.json` 為unverified空設定，不填虛構事件日期；待operator實際核對CPI/FOMC與整段無遺漏覆蓋後才改verified。Task5程式完成不代表真實事件資料就緒。
- Task6須消費EventCalendar與必要CalendarSnapshot；Task2可用window_trading_days=1產生保守事件退出請求，未知資料同樣回傳True。實際執行／警示仍屬後續runtime。

## Task 5: 事件日曆

**Files:**
- Create: `services/gabfin/strategies/options_events.py`
- Create: `config/options/event_calendar.json`（owner 維護；格式見下）
- Test: `tests/gabfin/strategies/test_options_events.py`

**定案來源：** 事件日期由 owner 手動維護於 `config/options/event_calendar.json`，本計畫不接外部資料源。SPY 為 ETF，沒有財報，因此日曆只含 CPI 與 FOMC。檔案格式：

```json
{"schema_version": "1.0", "status": "unverified", "coverage_start": "2026-12-01", "coverage_end": "2026-12-01", "events": []}
```

**Interfaces:**
- Produces: `load_calendar(path: Path) -> EventCalendar | None`（不存在／格式錯誤／未核對回傳 `None`）；`blocked_by_event(today: date, events: EventCalendar | None, *, calendar: CalendarSnapshot | None, window_trading_days=2) -> bool`，`events is None` 回傳 `True`。

- [ ] **Step 1: 寫失敗測試**：未來 2 個交易日內有事件 → True；3 個交易日後 → False；`events=None` → True；檔案格式錯誤 → `load_calendar` 回傳 None。
- [ ] **Step 2: 執行確認失敗**。
- [x] **Step 3: 實作**。依執行裁定使用XNYS CalendarSnapshot，禁止weekday fallback。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

## Task 6／6b 執行裁定（2026-12-01）

- Task6本地回放kernel完成，Task6b純統計＋有界probe實作；全量2025–2026覆蓋未完成，不能以有限抽樣代替驗收。
- Task6新增必要start（至少273根暖身）、可信XNYS CalendarSnapshot／EventCalendar；chains改為DailyQuotes（分開opening_at/opening與closing_at/closing），限制精確session open/end時點。資料producer仍須證明quote/volume/OI在當時可見，時間標籤本身非provenance證明。
- 前收盤信號→次交易日開盤選約成交；daily stop/trend→次開盤退出，事件／到期可在當日開盤請求；不宣稱盤中50%止損精度。單一持倉、當日退出不重入，佣金逐order扣2美元。
- 缺held quote不估價成交；任何缺估值則strategy_return/max_drawdown=None且拒絕驗收；未結持倉、過期未退出、缺行情／事件證據亦不通過。hold_return為同區間開盤到末收盤SPY價格報酬，不含股息，不作正式total-return證明。
- 自查兩項缺陷已RED→GREEN：退出請求遇缺開盤價保留；合約到期後禁止以後來報價成交。14項replay tests含獲利且完整平倉的正向gate及>10%回撤負向gate。
- 6b以contract-session pairs統計，顯式傳sessions與sampling start（不假稱listing date）。CLI沿用既有MassiveRestClient與已知historical endpoints；原MassiveOptions僅snapshot，不新增虛假歷史能力。每次最多10合約，僅一catalog page、最後7日、每session前10 quotes，不能證明開收盤覆蓋。
- 安裝既有pyproject calendar optional版本exchange-calendars==4.13.3；非新增版本決策。真實probe與限制見 `docs/audit/options-coverage.md`；原始結果runtime。

## Task 6: 回放引擎與對照組

**Files:**
- Create: `services/gabfin/strategies/options_replay.py`
- Test: `tests/gabfin/strategies/test_options_replay.py`

**Interfaces:**
- Consumes: Task 1（進場、趨勢反轉）、Task 2（exit_reason）、Task 3（select_contract）、Task 4（fill_price、size_option）、Task 5（blocked_by_event）。
- Produces: `replay(bars: Sequence[Bar], chains: Mapping[date, Sequence[Contract]], events: tuple[date, ...] | None, *, equity0: Decimal) -> ReplayReport`；`ReplayReport` 欄位：`strategy_return, hold_return, cash_return, max_drawdown, trades, skipped_missing_quote_days, expiry_warnings, passes_gate`。

- [ ] **Step 1: 寫失敗測試**：
  - 某日 `chains` 缺失 → `skipped_missing_quote_days` 增加 1，且沒有以估價成交。
  - 持倉到期前 1 個交易日仍未平倉的情況 → `expiry_warnings` ≥ 1（Review Focus 5）。
  - 最大回撤 > 10% → `passes_gate == False`。
  - 策略報酬 < 持有 SPY 報酬 → `passes_gate == False`。
- [ ] **Step 2: 執行確認失敗**。
- [ ] **Step 3: 實作**。成交與成本全部來自 Task 3、Task 4。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

### Task 6b: 歷史覆蓋統計（獨立腳本，不進回放核心）

**Files:**
- Create: `scripts/options_coverage.py`
- Test: `tests/gabfin/strategies/test_options_coverage.py`
- Output: `docs/audit/options-coverage.md`（摘要，不含金鑰；原始逐合約結果寫入 `runtime/`，該目錄已被忽略）

**Interfaces:**
- Produces: `coverage(contracts, quotes_by_contract, *, start: date, end: date) -> CoverageSummary`，欄位含 `total_days, days_with_quote, missing_ratio`。

- [ ] **Step 1: 寫失敗測試**：兩張合約，一張全有報價、一張有缺口 → `missing_ratio` 與手算值一致。
- [ ] **Step 2: 執行確認失敗**。
- [ ] **Step 3: 實作**，腳本只讀 Massive REST，沿用 `MassiveOptions`，不新增端點。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 執行腳本一次（2025–2026 SPY 到期合約）**，把摘要寫入 `docs/audit/options-coverage.md`。未實際執行前不得宣稱覆蓋率。

## Task 7: OMS 期權下單（不在本計畫）

範圍較大，另開計畫。進入前必須完成：paper 帳戶 Level 2 確認（owner 在 Alpaca 後台查看，本機不讀取憑證）、`services/gabfin/oms/options_order.py` 的設計文件。

## Task 8: 執行器工廠（預設拒絕）

**Files:**
- Create: `services/gabfin/strategies/options_factory.py`
- Test: `tests/gabfin/strategies/test_options_factory.py`

**Interfaces:**
- Produces: `class OptionsDisabled(RuntimeError)`；`compose_options_paper(*, enabled: bool = False, **deps) -> object`。`enabled=False` 時拋出 `OptionsDisabled`。

- [ ] **Step 1: 寫失敗測試**：預設呼叫拋出 `OptionsDisabled`；`enabled=True` 且 deps 齊全時回傳非 None 物件。
- [ ] **Step 2: 執行確認失敗**。
- [ ] **Step 3: 實作**。
- [ ] **Step 4: 執行確認通過**。
- [ ] **Step 5: 提交**。

## 驗收順序

1. Task 1–6 與 6b、8 全部測試通過：`pytest tests/gabfin/strategies -q` 0 失敗。
2. 覆蓋統計已實際執行並寫入 `docs/audit/options-coverage.md`。
3. 回放 `passes_gate` 結果由 owner 審查，本計畫不自行放行。
4. Task 7 在 Level 2 確認後才開始。
5. Task 8 保持預設關閉，直到 owner 審查通過。

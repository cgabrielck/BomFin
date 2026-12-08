# Phase C／Layer 1-2 Playbooks 量化與程式審查

日期 2026-12-07。這是獨立的跨供應商審查，範圍為高風險的回測與財務完整性關卡，依據 `docs/agents/workflow.md`。工作目錄 `C:\Users\001\Downloads\GabFin-ai-trade`，`HEAD=11d6633`，工作樹有未提交修改。程式碼只讀不改，本文件是唯一寫入的檔案。

## 審查方法與已執行的驗證

- 逐行靜態閱讀以下檔案：`services/gabfin/indicators/swing.py`、`strategies/swing_replay.py`、`strategies/swing_strategies.py`、`scripts/run_swing_scoreboard.py`、`research/playbooks.py`、`research/harness.py`，以及規格 `docs/audit/2026-12-07-us-equity-oss-audit.md` 的 §5–§7。
- 執行 `pytest -p no:cacheprovider` 跑三個測試檔：`test_swing_indicators.py`、`test_swing_strategies.py`、`research/test_playbooks.py`。結果 **90 passed**，有 4 個與本案無關的 pandas deprecation 警告。
- 用真實 tape 做記憶體內探針，不寫任何檔案：
  - **前綴不變性**：抽 NVDA、AVGO、META、SPY 共 100 個隨機切點，比較「全量 seed」與「前段 seed 加逐根 update」的 `SwingPoint`，**0 筆不一致**。
  - **Holdout 邊界**：`2025-11.parquet` 的 `event_at` 是美東午夜（`05:00Z`），篩選條件 `<= 2025-11-18 00:00 ET` 剛好收進 11-18 這一根。
  - **旗形策略各條件的通過率**，以及已存 `replay-ledger.json` 裡的現金不足取消事件，結果見下文。

## 阻斷性缺陷（Phase D／G7 前必修）

**沒有發現阻斷性缺陷。**

逐項的結論與證據如下。

### 1. 無前視、因果性

| 項目 | 結論 | 證據 |
|---|---|---|
| Donchian／區間上下緣 `U_n/D_n` | 只看前 n 根，不含當根 | 先取 `channels`，之後才 `tracker.add` [swing.py:377-381](../../services/gabfin/indicators/swing.py#L377-L381) |
| `sma_200_slope` | 端點是 `SMA200[t-20]` | 先讀 `history[0]` 再 append [swing.py:366-368](../../services/gabfin/indicators/swing.py#L366-L368) |
| `week52_position` | 252 根含 t，符合 §5.2 | [swing.py:383-384](../../services/gabfin/indicators/swing.py#L383-L384) |
| `volume_ratio_50`／量縮比 | `B50` 先讀後寫，窗口有缺量時回 `None` | [swing.py:370-375](../../services/gabfin/indicators/swing.py#L370-L375) |
| `relative_strength_spy` | `_bars[-n]` 在 append 前讀取，SPY 缺值時回 `None` | [swing.py:316-323](../../services/gabfin/indicators/swing.py#L316-L323) |
| `k=2` VCP pivot | 只在 u=p+2 收盤確認，帶 `confirmed_day`。快照是不可變 tuple，之後的 bar 改寫不了已輸出的點。策略讀的是 `previous_vcp`，也就是 t−1 快照 | [swing.py:227-262](../../services/gabfin/indicators/swing.py#L227-L262)、[swing_strategies.py:60-65](../../services/gabfin/strategies/swing_strategies.py#L60-L65) |
| 旗形窗口 | 前腿取 `C[b-1]/C[b-64]`，前後段不重疊，貼線距離用 t−1 的 EMA | [swing.py:325-346](../../services/gabfin/indicators/swing.py#L325-L346) |
| 成交時點 | t 收盤產生 `Pending`，下一個 session 開盤才成交，資料尾端保留為 pending | [swing_replay.py:282-304](../../services/gabfin/strategies/swing_replay.py#L282-L304) |
| 保本／追蹤停損 | 收盤後才更新 `stop`，下一根開盤生效。只升不降 | [swing_replay.py:310-317](../../services/gabfin/strategies/swing_replay.py#L310-L317) |
| 雙動能月末 | 依 XNYS 日曆的 `month_ends[(y,m)]==day` 判斷，不偷看下一根。回看 6、12 月以年月鍵取值，缺值時回報 gap | [run_swing_scoreboard.py:304](../../scripts/run_swing_scoreboard.py#L304)、[swing_strategies.py:163-190](../../services/gabfin/strategies/swing_strategies.py#L163-L190) |

### 2. Decimal、部位大小與成本

- 停損驗證用的是 `0 < S < raw open`，所以 `S≥Oe` 或 `S≤0` 一律取消（[swing_replay.py:203](../../services/gabfin/strategies/swing_replay.py#L203)）。成本方向正確：買入乘 `1+a`、賣出乘 `1−a`，`a=10bps`（[swing_replay.py:28-35](../../services/gabfin/strategies/swing_replay.py#L28-L35)）。
- `size_shares` 符合 §6.1(3)：`r=E−S(1−a)+2c>0`，取整用 Decimal `//`（[swing_replay.py:163-172](../../services/gabfin/strategies/swing_replay.py#L163-L172)）。
- 同一日內的順序是：跳空停損／flat 先賣，再處理新倉，然後日內停損，最後收盤決策。先賣後買，所以新倉能用到已釋出的現金（[swing_replay.py:273-319](../../services/gabfin/strategies/swing_replay.py#L273-L319)）。
- 所有分母都有防護：`baseline`、`long.width`、`old_sma` 都會檢查 truthy，`d≥2`，價格恆正。
- 邏輯路徑上沒有 float。唯一的 float 入口是 parquet 的 `double`，經 `D(str(x))` 轉換，可確定重現（[run_swing_scoreboard.py:98-100](../../scripts/run_swing_scoreboard.py#L98-L100)）。

### 3. 最終 Holdout 防火牆

- 只列舉 `2021-01`–`2025-11` 的分區（[run_swing_scoreboard.py:54-56](../../scripts/run_swing_scoreboard.py#L54-L56)），磁碟上 `2025-12`–`2026-12` 共 13 個分區**從未打開**。
- pyarrow 篩選 `event_at <= 2025-11-18 00:00 ET`，加上「逐檔日期必須等於 XNYS 到 CUTOFF 的 1,226 個 session」的 `ValueError` 檢查（[run_swing_scoreboard.py:97-105](../../scripts/run_swing_scoreboard.py#L97-L105)）。進入 Python 的 holdout 列數是 **0**。`holdout_index_start=1236` 經核對確實是 2025-12-04。

### 4. 安全與權限邊界

- 四個模組加上評分腳本的直接 import，以及遞移依賴（`experiments.kernel`、`splits`、`contracts.research`；`research.wiki` 只在 `TYPE_CHECKING` 下載入），都**沒有 `gabfin.oms` 或 broker**。
- FTS5 查詢：上限 256 字，整段包成字面 phrase，雙引號以 `""` 跳脫，並以參數綁定（[playbooks.py:495-503](../../services/gabfin/research/playbooks.py#L495-L503)）。`AND/OR/NEAR/*/column:` 都無法成為運算子。欄位名稱取自固定 tuple。
- 數量與長度上限：搜尋結果最多 5 筆，summary 220 字，body 1,500 字，`doc_id` 1–150 字，路由最多 4 張卡且受 4,500 字 JSON 預算限制（[playbooks.py:300-310](../../services/gabfin/research/playbooks.py#L300-L310)、[playbooks.py:553-573](../../services/gabfin/research/playbooks.py#L553-L573)）。
- Harness：快照未註冊時回 `snapshot_unknown`，output 樹裡任何 `evidence_id` 不在快照中就回 `snapshot_reference_broken`（[harness.py:121-131](../../services/gabfin/research/harness.py#L121-L131)）。

## 非阻斷發現與策略校準

### N1　同日現金依 ticker 字母序分配，G7 證據因此依賴路徑（高優先）

[swing_replay.py:282](../../services/gabfin/strategies/swing_replay.py#L282) 用 `sorted(orders)`。行為確定、也有文件說明，但影響顯著。

已存 ledger 的連續回放裡，Donchian 成交 283 筆，**因現金不足取消 300 筆**；RSI(2) 成交 505 筆，取消 83 筆。取消集中在字母序後段：

| Ticker | Donchian 取消筆數 |
|---|---:|
| SPY | 57 |
| QQQ | 47 |
| MSFT | 22 |
| TSLA | 20 |
| AAPL | 2 |
| NVDA | 2 |

AVGO 排第 4，在主驗證貢獻 147.84%／97.98% 的淨獲利，這個集中度有一部分來自排序優勢。

這次 G7 全部拒絕，結論不受影響，所以不列為阻斷。**下次任何臂要提名 G7 之前**，必須先做優先序敏感度測試，例如 RS 排名、反字母序、16 組固定種子的排列，並報告 Sharpe、Calmar 與集中度的分布。

### N2　拆股調整尺度的整股與佣金

部位名目與 bps 成本不受調整尺度影響，但「每股 USD 0.005」佣金在拆股前會被高估一個拆股倍數。例如 NVDA 2024-06 和 AVGO 2024-07 都是 10:1，AMZN 2022 是 20:1，TSLA 2022 是 3:1。這屬於保守偏差，在 RSI(2) 這類高周轉臂上最明顯；整股取整的粒度也偏細。報告 v1 第 78 行已據實揭露。正式研究應改用 PIT 原始價加公司行動因子。

### N3　Holdout 的 `assert` 在 `python -O` 下會被移除

[run_swing_scoreboard.py:103](../../scripts/run_swing_scoreboard.py#L103) 有第 104–105 行的 `ValueError` 補位，所以現在仍安全，建議改成顯式 `raise`。另外 `2025-11.parquet` 裡 11-19 至 11-28 的列，會在 pyarrow 層讀進來再被篩掉。這些列不屬於 holdout，但屬於截止日之後的資料。

### N4　Harness 只認單數 key `evidence_id`

[harness.py:55-67](../../services/gabfin/research/harness.py#L55-L67)：如果輸出 schema 允許 `evidence_ids: [...]` 或 `supporting: [...]`（wiki page 用的正是 `supporting`），裡面的偽造 ID 不會被比對。目前前提是 output validator 強制單數形式，建議補上複數與陣列的遞迴比對，或在 schema 層禁止其他命名。

### N5　Playbook 工具型別健壯性

`youtuber` 或 `category` 傳入非字串時，`.casefold()` 會丟 `AttributeError`，不在 [playbooks.py:585-588](../../services/gabfin/research/playbooks.py#L585-L588) 的 `TypeError→ValueError` 映射範圍內。不構成安全問題，只是錯誤型別不一致。`RuleCard.summary`、`red_flags`、`trigger_tags` 在模型層沒有上限，靠截斷和預算兜底；超大卡片會被靜默略過。

### N6　其他小項

- 指標引擎遇到任何 session 缺口就重設 252 根狀態，屬保守做法。本 tape 完整，沒有影響。
- `pnl_by_symbol` 的期末估值沒有扣出場側的 spread，集中度會略為偏樂觀。
- 日曆用的是現行版 `exchange_calendars`，會隱含「事後才知道的臨時休市」；2021–2025 年間沒有這類休市落在月末。
- VCP 若剔除 `depth≤0` 的腿，會讓相鄰比較跳腿。這是極端邊界情況。

### 旗形策略為何 4 年只有 3 筆（§6.3）

在連續回放的 17,532 個「標的×日」中，滿足趨勢加上任一 n 價格突破的有 1,740 個。各條件在這群樣本中的邊際通過率：

| 條件 | 通過數 | 通過率 |
|---|---:|---:|
| `VR50≥1.5` | 259 | **14.9%**（最嚴） |
| 前腿 ≥20% | 574 | 33% |
| 整理區量 ≤0.80×B50 | 628 | 36% |
| 振幅收縮 | 1,082 | — |
| 貼線 | 1,160 | — |
| 寬度 ≤15% | 1,665 | 幾乎不設限 |

全部同時成立只剩 3 個訊號日：META 2023-07-05、AVGO 2024-03-01、AAPL 2025-10-20。這 3 天對應實際的 3 筆成交。「只差一項就成立」的近似日共 92 個，其中 **58 個只差 `VR50≥1.5`**，16 個只差整理區量縮，11 個只差前腿。

結構性原因有兩個：

- **量縮門檻自我收緊**：`B50(t)` 涵蓋整理區本身，所以 `mean(V_base)≤0.80×B50`，等價於整理區均量對非整理區只能 ≤0.762 倍（n=10）或 ≤0.706 倍（n=20）。這和突破日 ≥1.5 倍形成雙重夾擠。
- **母體不對口**：18 檔大型股很少出現 63 日 ≥20% 的前腿，Qullamaggie 原型針對的是高 ADR 的中小型股。

單一門檻放寬的反事實訊號數（只算訊號，不是交易）：

| 放寬方式 | 訊號數 |
|---|---:|
| VR 1.3 | 5 |
| VR 1.2 | 8 |
| 量縮 ≤1.0 | 10 |
| VR 1.3＋量縮 0.9＋貼線 0.05 | 11 |

即使放寬，樣本仍然太少，無法統計判別。

**建議**：**不要用驗證集調參**。3 筆交易提供不了任何可推論的訊號，看過驗證集後再調參也會污染驗證區。若要改，以 `qullamaggie_flag_breakout-v2` 預先登記，只在 walk-forward 的訓練窗內選參：

- 量縮基準改為不含整理區的 `B50(b)`
- 擴大到 PIT 中小型股母體

驗證集只跑一次，最終 holdout 仍然只能用一次。v1 維持凍結，作為對照。

## 規格與標準裁決

- **實作對 §5–§7 規格：符合。**
  - 指標公式、暖身、零值與缺值、`k=2` 確認時序、五套策略的進出場與停損公式，都與規格逐條相符。
  - 成交時序、停損優先、跳空用開盤價、`S≥Oe` 拒單、1%／20% sizing 公式也都相符。
  - 測試 90 項通過，真實資料前綴探針 0 筆不一致。
- **研究標準：可作為 Phase C 研究產物。** 沒有前視、沒有 holdout 洩漏、沒有 OMS 權限、FTS 注入安全，`G7_not_passed` 的裁決誠實。
- **進入 G7 提名前的條件**（目前不阻斷）：
  1. 完成 N1 的優先序敏感度測試；
  2. 用 PIT 原始價／公司行動因子，或 PIT 母體重跑；
  3. 補強 N4 的 Harness 複數 key 比對。

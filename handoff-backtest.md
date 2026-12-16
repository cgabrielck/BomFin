# 已完成改动

- **工作目錄與分支狀態**：
  - 專案根目錄：`C:\Users\001\Downloads\GabFin-ai-trade`（目前分支 `feat/stream-stability-upgrade`，`HEAD 0c9bb0c6`，未 commit／未 push；C 槽可用空間 `23.67 GB`）。
  - 安全與紅線狀態：所有新程式物理隔離於獨立命名空間 `services/gabfin/backtest_studio/`，零匯入 `gabfin.oms`／券商模組；未動既有 `massive/history.py`、`massive/reference.py`、`swing_replay.py`、`api/strategies.py`、`scoreboard-v1`；最終保留考卷（`2025-12-04`–`2026-12-04`）維持 **`0` 消耗**（`holdout_cutoff = 2025-11-18`、`holdout_consumed = false`、`execution_authority = "none"`、`g7_status = "G7_not_passed"`）。

- **藍圖審查定稿（Rev 2）**：
  - 更新 `docs/superpowers/plans/2026-12-09-institutional-backtest-studio-plan.md`：納入 Owner 拍板的 7 項架構補強（Massive Grouped Daily Bars 建庫、FRED `DTB3` 補登、`Delisting Haircut Policy`、因果向量化指標＋100% 純 `Decimal` 帳本、WSL2 `seccomp` 嚴禁 `open`/`openat` 採單一持久 NDJSON pipe、Mode 2 AI 四步人工確認護欄、前端 CodeMirror 6 與並存隔離）及「四關策略淘汰賽（Strategy Tournament Funnel）」。

- **Backtest Studio Phase 1 核心實作（全部完成並驗收）**：
  - `services/gabfin/providers/fred/series.py`：於 `BUILTIN` 白名單正式補登 `DTB3`（3M 美國國債利率，與既有 `SOFR` 互補）。
  - `services/gabfin/backtest_studio/__init__.py`：鎖定 `EXECUTION_AUTHORITY = 'none'`、`G7_STATUS = 'G7_not_passed'`、`DEFAULT_RESEARCH_CUTOFF = 2025-11-18`。
  - `services/gabfin/backtest_studio/models.py`：純 `Decimal`（`prec=28`）不可變契約模型（`CostProfile` 三檔、`SecurityRecord`、`CorporateAction`、`RawBar`、`AdjustedBar`、`IntradayBar5m`、`OrderRequest`、`StopUpdate`、`LedgerPosition`、`FillRecord`、`ClosedTrade`、`CashEvent`、`DailyPortfolioSnapshot`、`BacktestConfigV2`、`PrefixAuditResult`、`BacktestRunResult`）。
  - `services/gabfin/backtest_studio/pit_store.py`：可插拔 `SecurityMasterSource` Protocol、ZSTD 按年分區 Parquet 儲存層（支援 PyArrow `perm_id` 下推過濾）、嚴格 `as-of-t` 局部復權（物理隔離未來拆股）、動態流動性 PIT 宇宙建構與 Holdout 硬鎖。
  - `services/gabfin/backtest_studio/pit_ingest.py`：`MassiveFredPitSource`（Grouped Daily `/v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=false`、active/inactive tickers、`composite_figi`/`cik` 實體主鍵、splits/dividends、分頁循環防呆、FRED `DTB3`/`SOFR`）與 SQLite 斷點續抓管線 `PitIngestionPipeline`。
  - `services/gabfin/backtest_studio/indicators_cache.py`：嚴格因果 `ADV_20`/`sigma_20` 與 `numpy`/`pandas` 向量化指標快取。
  - `services/gabfin/backtest_studio/engine.py`：`DualTrackBacktestEngine` 雙軌純 `Decimal` 組合引擎（$O(1)$ 增量 `as-of-t` 快取、正／反向拆股含零股現金補差與隔夜掛單縮放、多單除息入帳／空單除息扣款、退市保守折價 `-30%`／歸零清算、動態流動性滑價＋單日 2% ADV 上限、T+1 結算現金、閒置現金 `DTB3 - 50bps` 計息、同根止損優先＋5m 盤中先後核對介面）與自動化 20 切點 `verify_prefix_invariance()`。
  - `services/gabfin/backtest_studio/legacy_adapters.py`：既有 6 套 SW-09 波段策略只讀適配器（$O(\text{gap})$ 增量 `SwingIndicatorEngine.update()`、僅拆股日重算，含 `StopUpdate` 追蹤停損與正確 `rotation_decision` 簽名）。
  - `scripts/run_backtest_studio_phase1.py`：支援 `--ingest-only` / `--compare-only` / `--skip-ref`、按年批次寫入 Parquet 與向量化 `US_LIQUID_TOP500` 建構之完整 Phase 1 CLI。

- **真實 PIT 資料庫落地與 6 策略真相對比（嚴守 `<= 2025-11-18`）**：
  - `runtime/pit-security-master/`（總磁碟僅 **`120.36 MB`** ZSTD Parquet）：涵蓋 `2022-01-03` – `2025-11-18` 共 **974 個 XNYS 交易日**、**`5,249,497` 根原始未復權日線**、**`35,772` 檔證券**（`12,531` 上市＋**`23,241` 已退市**）、**`5,025` 筆拆股**、**`40,000` 筆現金股息**、**`1,012` 個 FRED 利率日**；全量 `US_LIQUID_TOP500` 含 **`234` 檔退市股**。
  - 產出真相報告 `docs/audit/2026-12-11-backtest-studio-phase1-comparison.md` 與原始檔 `runtime/pit-security-master/phase1-comparison.json`：
    - `Stage 2/VCP`：舊 18 檔（MaxDD `6.96%`、PF `2.72`）→ PIT Top-100（337 檔含 35 退市）**回撤翻倍至 `17.21%`、PF 腰斬至 `1.32`**，證實原 18 檔倖存者偏差。
    - `Donchian/ATR`：`+54.82% / DD 10.36%` → PIT Top-100 **`+39.03% / DD 19.39%` / PF `1.23`**。
    - `Qullamaggie`：扣 FRED `DTB3` 後 **Excess Sharpe 為負（`-0.26`）**，破除空手生息假象。
    - `RSI(2)`：PIT Top-100 達 `909` 筆交易（`+61.94%`、DD `12.42%`、Excess Sharpe `0.82`），待 Phase 3 嚴審。

- **測試、驗證與記憶同步**：
  - 新增 `tests/gabfin/backtest_studio/test_engine_decimal_contracts.py`（15 組獨立手算 `Decimal` 契約測試＋前視抓漏＋零 OMS 匯入）與 `tests/gabfin/backtest_studio/test_pit_security_master.py`（5 組 PIT／Parquet／Holdout／續抓與分頁循環測試）。
  - 實際執行驗證：
    - 20 切點 Prefix-Invariance 前視驗證（`donchian_trend_atr`）：**`PASS`（`20/20`、`mismatch_count = 0`）**。
    - `pytest tests/gabfin/backtest_studio tests/providers/fred tests/gabfin/strategies tests/gabfin/experiments -q -p no:randomly -p no:cacheprovider`：**`465 passed in 46.25s`**（`PYTEST_EXIT=0`）。
    - `git diff --check`（Phase 1 變更範圍）：`DIFF_CHECK_EXIT=0`。
  - 已更新 `docs/memory/execution.md` 與 `docs/memory/tasks.md`。

# 踩过的坑

1. **逐檔拉取全美股會卡死，改用 Grouped Daily Bars 才可行**：
   - 全美股（含 `active=false` 退市股）達 `35,772` 檔，逐檔打 `/v2/aggs` 會發數萬次請求；實測改用 `/v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=false` 單次即回傳當天全市場 `~11,554` 檔未復權日線，4 年 974 天可於 10 分鐘內抓完且壓縮後僅 `120.36 MB`。
2. **Parquet 分批寫入不可每 24 天重寫全年檔案**：
   - 首批 250 天採 `chunk_size=24` 反覆 `merge_existing=True` 重寫 `2022.parquet` 耗時 284s；改為**按年份整批收集後每年寫一次**，剩餘 724 天（2023–2025）含 381 萬根 K 線僅 349s 完成。
3. **跨數百檔 PIT 宇宙的 $O(T^2)$ 效能陷阱（已修復）**：
   - 原本引擎每日對所有標的重建 `as_of_locally_adjusted_bars()` 及 `tuple(adj_cache[pid])`、且適配器遇到標的離開 Top-100 再重入就從第 0 根重跑 `SwingIndicatorEngine.seed()`，導致超過 5 分鐘卡死。
   - **解法**：引擎改為 $O(1)$ 增量 `adj_cache`（僅拆股 `ex_date` 重縮放並遞增 `split_epoch`、零 per-day `tuple` 複製）；適配器改為 $O(\text{gap})$ 增量 `eng.update()` 補齊漏掉的少數天數；`PitSecurityMasterStore.read_bars()` 加入 PyArrow `filters=[('perm_id', 'in', ...)]` 下推過濾。
4. **既有 `swing_strategies.py` 介面細節與 `eval_start` 暖機計息口徑**：
   - `decide_exit()` 無事件時回傳 `None`（不可直接取 `.reason`），且可能回傳追蹤停損更新（需透過 `StopUpdate` 寫回部位）；`rotation_decision` 參數順序為 `(day, bars_map, month_ends)`。
   - 本輪 Phase 1 對比期間 2022 暖機年的 100% 閒置現金亦計入了 `cash_interest_total`；**Phase 2 正式回測引擎應支援 `eval_start` 參數，使暖機期不計息、於 `eval_start` 乾淨歸零起算績效**。
5. **反向拆股零股精度避免重複小數漂移**：
   - 1 併 3 反向拆股若先算 `Decimal(1)/Decimal(3)` 再乘股數會產生小數截斷；應改用分子分母整除 `whole = int((abs_sh * split_to) // split_from)` 與 `cash_in_lieu = ((exact_num - whole * split_from) * open) / split_from`，達成精確無誤差。
6. **既有工具與環境限制（Phase 2–4 必記）**：
   - PowerShell 5.1 不可用 `&&`/`||` 且無 `rg`；`MassiveConfig` 須透過 `os.environ`＋`load_config()`、`collect_environment(...).for_component('api')`；`FredClient` 需顯式傳入 `transport`；`.venv` 無 `scipy`/`duckdb`（Phase 3 統計審計用 `numpy`＋`math.erf` 零依賴實作）；`isolation.py` 的 WSL2 `seccomp` **刻意封鎖 `open`/`openat`**，Phase 2 Mode 3 沙盒嚴禁讓子行程開檔，必須走單一持久 NDJSON `stdin`/`stdout` pipe。

# 待办清单

1. **啟動 Backtest Studio Phase 2（下一優先里程碑）**：
   - 參考藍圖：`docs/superpowers/plans/2026-12-09-institutional-backtest-studio-plan.md`（模組 C 與第 6–7 節）。
   - **2A — 引擎暖機口徑微調**：於 `DualTrackBacktestEngine` 加入原生 `eval_start` 支援（暖機期不累計 T-bill 利息與績效，於 `eval_start` 以 `initial_capital` 乾淨起算）。
   - **2B — Mode 1 宣告式 YAML/JSON 策略 DSL 編譯器**：於 `services/gabfin/backtest_studio/dsl.py` 實作嚴格 Schema 驗證與只開放因果指標白名單（SMA/EMA/ATR/RSI/橫截面 RS 排名/Breadth/Volume Profile/停損停利/倉位規則），物理杜絕前視。
   - **2C — Mode 3 升級版 WSL2 `seccomp` Python 策略沙盒**：於 `services/gabfin/backtest_studio/sandbox_v2.py` 實作 AST 靜態預檢 ＋ 單一持久 NDJSON `stdin`/`stdout` pipe 逐日串流 `<= t` 壓縮特徵快照（嚴守 `seccomp` 零 `open`/`openat`、零網路、零寫檔、零子程序），並附完整紅隊安全測試（偷看 `t+1`、讀 `.env`、`openat` 試探、開 socket、OOM/死迴圈 100% 攔截）。
   - **2D — 非同步任務佇列與獨立 API**：建立 `backtest_jobs.sqlite`（策略不可變版本快照＋SHA-256＋進度條＋取消）與獨立路由 `services/gabfin/api/backtests.py`（`/v1/backtests/*`，全數認證＋`Cache-Control: no-store`＋`execution_authority: "none"`＋零 OMS 匯入）。
   - **2E — Phase 2 驗收門檻**：確定性 `pytest` 全綠 ＋ 安全紅隊測試 100% 攔截 ＋ 20 切點 Prefix-Invariance 全過。
2. **Backtest Studio Phase 3（防偽審計＋四關淘汰賽＋LEAN 匯出）**：
   - 實作 `Trial Ledger`、Purged Walk-Forward / CPCV、零 `scipy` 依賴之 DSR / PBO / 1,000× Stationary Block Bootstrap、成本與退市折價（`-30%/-50%/-100%`）壓力矩陣、剔除前 2 名標的檢定、參數高原掃描、四關策略淘汰賽（含策略日報酬相關性矩陣與多策略組合評估）、互動式 Tearsheet 產出器與一鍵匯出 QuantConnect LEAN Python 腳本。
3. **Backtest Studio Phase 4（前端 Strategy Studio 全自助工作台）**：
   - 升級 `#strategies`：Mode 1 視覺化/YAML 編輯器、Mode 2 AI 自然語言轉策略（嚴守四步人工確認護欄＋`ModelBudget`）、Mode 3 **CodeMirror 6** Python 編輯器（拒裝 Monaco）、任務進度／版本與淘汰賽比較頁、點交易跳回 K 線圖複盤、單次 Holdout 保險庫，並以 Playwright E2E 驗證三模式零 T3 Code 全流程。
4. **Backtest Studio Phase 5（選配強化）**：
   - 按需 Massive 5m 盤中 K 線快取（設磁碟上限）接通 Engine v2 既有 `intraday_5m_provider` 核對模糊日，並提供只讀特徵匯出接口。
5. **非 Backtest Studio 既有系統待辦（另案追蹤）**：
   - Session 5B 美股正常盤 G2 串流探測、`LLY`/`MA` 手動持倉決策、`risk-basis.sqlite` 刷新與 20 天真實紙上觀察（目前 `0/20`）；SPY 期權覆蓋補抓（`run_options_coverage_v2.py`）；以及整理工作樹 Git commit 與合併策略（僅在 Owner 明確指示時執行）。
6. **新對話快速啟動指令**：
   > 請先閱讀 `AGENTS.md`、`handoff-backtest.md`、`docs/superpowers/plans/2026-12-09-institutional-backtest-studio-plan.md` 與 `docs/memory/execution.md`，確認現況後直接開始 **Backtest Studio Phase 2**。

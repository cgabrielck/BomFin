# Known issues

- 2026-12-13 **23H 圖表測試依執行時段變動**。[chart-drawings-sessions.spec.ts](../../tests/e2e/chart-drawings-sessions.spec.ts#L344) 固定斷言夜盤圖例，行情 fixture 卻以當下時間注入即時報價。本輪於美東盤前重現失敗。臨時以實際美東 K 棒時間判定時段後，23H 切換、HKT 顯示、圖例及 390px 補驗通過。原測試待以固定行情時間收穩。

- 2026-12-11 **`lanyiapi.cc` 61s 非串流斷線（`ModelProviderError`）與研究流程串行債（S06 `D2`）已修復（Plan B 已上線驗證）**：`gpt-6.2-sol` 在 `lanyiapi.cc` 預設非串流模式若單次推理超過 `~61s` 會被代理強制 `RemoteDisconnected`（且 `nodes.py` 原本隱藏 `reason`、`.env` `LLM_TIMEOUT_SECONDS=60` 亦在 60s 切斷），加上 `nodes.py` 原為串行執行導致整體等待過久且輸出易超過單角色預設限額。已於 [model.py](../../services/gabfin/research/model.py) 改為 SSE `stream: true`（`include_usage: true`）＋`response_format: {'type': 'json_object'}`＋按角色 `reasoning_effort`（`low`/`medium`）、[nodes.py](../../services/gabfin/research/nodes.py) 升級為原生 LangGraph Fan-Out / Fan-In＋Chief Trader `synthesizer`＋角色欄位裁剪＋`retry_hint`＋顯式 `ModelProviderError({reason})` 記錄、並調高各層逾時（`180s/240s/600s`）。驗證：Python 363 passed、Playwright 25 passed、實機 `AAPL` `gpt-6.2-sol` 4/4 角色首輪通過（`technical` `76.96s` 跨越 61s 無斷線，總 LLM `150.33s`）。

- 2026-12-11 **查詢助手工具參數 Schema 缺陷修復與個股快照／報告清單工具接入（已上線）**：`OpenAICompatibleModel._build_payload` 原將所有工具參數寫死為空物件（`properties: {}, additionalProperties: False`），致 `ChatModel` 呼叫 `resolve_symbols`/`read_report`/`start_research`/`draft_trade_plan` 皆缺參數觸發 `ChatToolDenied` 並統一回報 `forbidden`。已於 [model.py](../../services/gabfin/research/model.py) 新增可選 `tool_schemas`（保留背景研究 `ROLE_TOOLS` 零參數不變）、[capabilities.py](../../services/gabfin/api/capabilities.py) 將純唯讀 `READ_MARKET` 加入 `Role.CHAT` 天花板（8 項執行／寫入權限維持禁止）、[chat.py](../../services/gabfin/research/chat.py) 補齊 9 工具嚴格 `CHAT_TOOL_SCHEMAS`、拆清 `ChatToolInvalidArgs`（回 `invalid_arguments`）與 `ChatToolDenied`（回 `forbidden`）並新增 `list_reports` 與 `read_stock_snapshot`、新建 [chat_stock.py](../../services/gabfin/research/chat_stock.py) 整合即時報價／近 20 日 OHLCV／52 週高低／圖表 VCP・AVWAP・資金流・均線・VP POC・SPY 狀態（沿用 `holdout_reserved_from` 遮蔽）／財報與近 5 則新聞並由 [desk-server.py](../../scripts/desk-server.py) 接線；同步更新 [ChatDrawer.tsx](../../apps/desk-web/src/features/chat/ChatDrawer.tsx) 說明。驗證：[test_chat_stock_snapshot.py](../../tests/gabfin/test_chat_stock_snapshot.py) 等 8 套件 **`167 passed`**、`tsc --noEmit` + `vite build`（`index-Q6NViI6h.js`）、`GabFinDeskServer` 已重啟（PID `39924`，`https://desktop-btbr5sc.tail2a3fa4.ts.net/` `200 OK`）。

- 2026-12-11 **盤中 `account_unavailable` 閃斷修復（已上線驗證）**：`AlpacaAccountReader.capture_account` 原本要求前後兩次 `/v2/account` 的 `equity`／`buying_power` 完全相等，美股開盤時持股每跳動 $0.01 即觸發 `account_observation_invalid` → `account_read_failed`，且 `AccountPublisher` 擷取窗口僅 `5s`。已改為驗證結構與現金不變量（`id`/`currency`/`status`/`cash`）並將擷取上限放寬為 `15s`（`AccountObservationStore` 5s stale 門檻不動）；`test_account_reader.py` / `test_account_publisher.py` / `test_desk_research.py` 共 `95 passed`，重啟後盤中連續 4 次抽樣皆維持 `quality=fresh`。

- 2026-12-11 **研究報告 Token 解除、盤中擷取競態修復與 `gpt-6.2-sol` / `gpt-6.1-sol` 雙模型切換（已上線）**：依 owner 拍板，將 `config/research/lanyi-gpt61-budget.json` 月上限調高至 `HKD 5000.00` 並補入 `gpt-6.2-sol`（公開費率與 `gpt-6.1-sol` 相同）、`.env` `LLM_MODEL` 切為 `gpt-6.2-sol`、`config/agents/*.yaml` 上調至 `max_input_tokens=100000` / `max_output_tokens=8000` / `deadline_seconds=180`、`ResearchService._billing_model` 同步對齊角色預留上限；`DirectoryCapture` 改於歷史刷新前先行凍結 `quote`/`account` 並以 `live_clock` 吸收盤中即時 REST 擷取延遲（仍嚴拒未來時間戳）；前後端 Research（`/v1/research/{status,jobs}`、`ResearchCenter.tsx`）與 Chat（`/v1/chat`、`ChatDrawer.tsx`）皆已支援 `gpt-6.2-sol` / `gpt-6.1-sol` 切換與白名單驗證。驗證：`pytest` 12 套件 `287 passed`、`tsc --noEmit` + `vite build`（`index-DKZBA42g.js`）、`GabFinDeskServer` 已重啟（PID `44788`）、實機 AAPL Massive REST 報價 `$342.76`＋`gpt-6.2-sol` `discovery` 跑通 `ExecutionResult.success`。

- 2026-12-11 **查詢助手 `budget_exhausted` 錯誤碼碰撞（前端誤報月預算用盡）與單輪輸入上限調整**：`OpenAICompatibleModel.call_with_tools` 單次對話超額拋出 `ModelProviderError('budget_exhausted')`（`mode='model_failed'`），與 `ModelBudget` 月費不足（`mode='budget_refused'`）共用同一 `reason`；`apps/desk-web/src/features/chat/ChatDrawer.tsx` 未區分 `mode`，會把單次 token 超限誤顯示為「本月預算已用盡」（尚待前端／錯誤碼拆清）。依使用者要求已先將 `services/gabfin/research/chat.py`（`ChatService` 與 `build_chat`）預設 `max_input_tokens` 由 `12000` 調高至 `100000`（單次預留改為 HKD 4.18，結算仍按實際 usage；測試 `tests/gabfin/test_chat_production.py` 補顯式 `12000`，8 個相關測試套件共 `160 passed`，並已重啟 `GabFinDeskServer` 生效）。

- 2026-12-09 **Session 5A 盤前問題已修＋美股開市待決閘門（Session 5B）**：
  - **已修（Session 5A RED→GREEN＋Gate 5A `APPROVE`）**：(A) Massive `/v2/snapshot` `ticker.lastQuote` 奈秒報價與嵌套時間戳隔離；(B) `AlpacaPaperBroker.symbol_lookup` UUID→SPY 釘選與唯讀 `build_instrument_lookup`；(C) `desk-server.py` `doctor` `research=healthy` fallback；(D) Massive 共享代理 WS `"subscription accepted"` ACK、`auth_failed` 與 dead-session fail-closed；`orb_setup.py` WAL 零附檔唯讀 `_open_readonly_sqlite`、鎖定封存與嚴格政策/clean-OMS 預檢。
  - **開市待驗／已知殘餘**：(1) 離峰實測（`03:54Z`）Massive 股票串流延遲約 `13.2s`（REST `~10.8s`），`ORBMarketAdapter` 2 秒門檻與 G2 RTH 資格須於美股正常盤（`22:30 HKT` 後）實測確認；(2) Alpaca Paper 帳戶現有手動持倉（`LLY`、`MA`）在保持不動前，`AccountReconciler` 會持續誠實回報 `position_mismatch` 並維持 `entry_allowed=false`（不削弱風控）；(3) ~~`scripts/desk-server.py` 呼叫 `_budget_ready` 時 `ModelBudget` 仍以一般 SQLite 連線執行 `PRAGMA journal_mode=WAL`~~ → **已於 Session 6 修復並獲 Gate 6 `APPROVE`**（[budget.py](../../services/gabfin/research/budget.py) 改 `?mode=ro` ＋ `busy_timeout=5000` ＋ `query_only=ON` ＋ 雙表 fail-closed 與 `BEGIN IMMEDIATE` 原子狀態保護）。

- 2026-12-09 **研究模型多輪工具累加 Token 預算限制（Gate 2 非阻擋殘餘設計風險）**：`services/gabfin/research/model.py` 會將每輪 `prompt_tokens` 累加至 `total_input`，故 `technical`（`max_input_tokens=20000`）已針對「首輪（含 K 線 20 根明細＋40 根起迄錨點、25 指標、`quote`）＋單輪批次呼叫工具＋終輪回答」收斂至保守估算 `~18.7k < 20,000`（啟發式公式，`.venv` 未安裝 `tiktoken`）。若模型未依 prompt 指引將工具集中於同一輪而分多輪逐一呼叫（例如先呼 `read_bars` 下一輪再呼 `compute_indicators`），累計 `total_input` 可能觸發 `budget_exhausted`／`budget_exceeded`（fail-closed 判報告無效、不超支）。`discovery`／`portfolio` 亦採同一累加機制，現行壓測僅涵蓋單輪批次上限（`technical`）與單工具累積上限（`discovery`/`portfolio`）。

- 2026-12-05 **`/v1/account` 在 publisher 持寫鎖時回 500**（已修，RED→GREEN）。根因：`DeskBridge.snapshot` 每次 GET 都開 `BEGIN IMMEDIATE`、在 GET 內重建 `AccountObservationStore` DDL、再用 `BEGIN IMMEDIATE` 讀 observation，共搶三次寫鎖；publisher 持寫交易時讀取等 `timeout=5` 後拋 `database is locked` → 500。修法與證據見 [execution](execution.md) 與 [D016](decisions.md#d016--共享桌面庫的讀路徑不得取寫鎖)。實測：修前 5.48s 失敗、修後 0.03s 成功；端對端 20 次真實 GET 全部 200。

- 2026-12-06 研究中心預算啟用、production 快照及模型重複讀取超限已修；正式 AAPL 三角色完成，驗證與限制由 [execution](execution.md) 最新條目擁有。未配置部署仍保留拒絕消費及明確預算提示。

- 2026-12-04 統一 loader／bootstrap、唯讀 account publisher 與控制連線／期限已實作；現場 paper 設定可載入，`broker_observation.quality=fresh`，executor quality 仍 unavailable，控制不可因此獲授權。驗證進度見 execution。

- 2026-12-04 研究 production composition 兩項缺陷已修並有 RED→GREEN 證據：capture 注入可信來源、日曆增量刷新、portfolio 缺證據改為 gap 而不抹掉其他角色、指標改用 Massive vendor provenance（canonical `SourceCoverage` 新增 `massive`）。`scripts/desk-server.py` 已注入 calendar／account／limits／quote／observations；真實模型全流程已於 2026-12-06 驗證，見 execution。

- 2026-12-04 Task3 接線後再修兩項 production 缺陷（皆有 RED→GREEN 證據，範圍限 `services/gabfin/research/directory_capture.py`）：
  - **quote 來源簽章不符**：主代理的 `research_quote(identity)` 吃 instrument id，但 `SnapshotCapture._read_quote()` 以**零參數**呼叫 `self._quote()`，故直接 `TypeError` → `CaptureError('The quote source could not be read')`，整個 capture 失敗。已加 `_bind_quote(source, instrument_id)`：以 `inspect.signature` 判斷，剛好一個 positional 參數就綁成 `lambda: source(instrument_id)`，零參數原樣使用，其餘（多參數／keyword-only／非 callable）不猜。已驗邊界：1-arg、0-arg、default-arg、bound method（`self` 已綁）、2-arg、kwonly、None、非 callable。
  - **交易日曆在生產被整個丟掉**：`_calendar_from` 對 `sessions_in_range` 請求 `today ± 730 天`，但 `exchange_calendars` 的 XNYS 最後 session 是 **2027-12-03**，故 `end=2028-12-03` 觸發 `DateOutOfBounds`；被 `except Exception` 吞掉 → 回傳 `None` → 生產永遠報 `history_calendar_unavailable`、finalized-session 增量刷新從未執行。已修：優先讀日曆**自己發布**的 `sessions` 清單（XNYS 實測 5282 sessions／2006-12-04→2027-12-03／34.2ms）；沒有則改以 `first_session`／`last_session` 夾住視窗，視窗被拒則逐步收窄再逐步放寬以逼近日曆真實邊界（1 天步幅，避免跨過最後 session）。實測 2026-12-05(六)→2026-12-04、2026-12-07(一)→2026-12-07、2026-11-26(感恩節)→2026-11-25。
  - **注意**：`exchange_calendars` 的 `sessions_in_range` 回傳 pandas `DatetimeIndex`，其 truth value 未定義，舊式 `labels or ()` 會拋 `ValueError`；已改以 `_labels_of()` 轉 list。

- 2026-12-04 `tests/gabfin/test_chat_u13.py`、`test_research_budget_service.py`、`execution/test_desk_api.py` 曾有 flaky：同一份未變程式碼連跑三次失敗數為 2→1→1，且失敗的測試名稱每次不同（`/v1/controls` 回 503 而非 403、budget `budget_exhausted`、chat 回 `report='not-read'`）。症狀在 controls／executor／chat 範圍。2026-12-04 Task8 收尾時以 `-p no:randomly` 確定性順序跑完整 `tests/` 得 **2480 passed／0 失敗**；其後再跑完整套件則見 `test_massive_tape.py`（另一代理改 `analysis/sources.py`／`storage/tape.py`）、`research/test_directory_capture_production.py`（另一代理改 `research/capture.py`）、`execution/test_orb_setup.py` 與 `test_universe_composition.py`（另一代理新建的 `strategies/orb.py`／`universe/{composition,discovery,scheduler}.py`）失敗；**失敗數在 4→1 間漂移、且各檔單獨重跑即通過**；當時存在並行改檔，但這些症狀本身不足以證實所有失敗都由並行修改造成，也不足以排除產品缺陷。定位到根因前不宣稱已修；判讀全庫結果時須先確認失敗檔不屬自己範圍，並以自己範圍單獨重跑為準。

- 2026-11-29 完整回歸的 `test_feed_runner.py::test_timeout_kills_and_reaps` 曾於 Windows 清除 `gabfin-quote-*` temp 目錄拋 WinError 32。單獨重跑及最終完整 1953 項均通過；根因未確認，未改 runner，不視為已修復。證據數字由 execution 擁有。

- Static code findings and evidence are owned by the canonical
  [design](../superpowers/specs/2026-11-25-gabfin-system-design.md), section 3.
  They include polling, execution coupling, backtest timing/cost problems
  and a conditional proxy-auth risk. Do not duplicate findings here.
- Local baseline now ran; confirmed typecheck failures and journal test pollution
  are B01/B02 in [baseline](../audit/baseline-2026-11-25.md), which owns their
  evidence and next fixes. They were recorded, not fixed in 01b.
- Optional Postgres coverage and the pandas warning are B03/B04 there; skipped
  tests do not establish Postgres correctness. Earlier design findings still
  need their own reproduction/regression evidence.
- External feed, account, pricing and runtime-risk approval gaps are tracked as
  gates in the design and tasks in the plan, not confirmed application defects.
- A legacy JSONIntentStore concurrency test intermittently raised Windows
  PermissionError during 03g full regression; targeted and final full reruns
  passed, root cause unresolved. Preserve/reproduce in an isolated test directory;
  [03g report](../audit/s03-03g-stream-2026-11-26.md) owns failure and rerun evidence.
- Legacy shadow integration uses the current date for a fake bar; a holiday
    removes it and fails the fill assertion, then leaks SQLite cleanup. Reproduced
    in 04c and its unchanged base; [ticket](../tickets/test-determinism/issues/01-shadow-holiday-clock.md)
    owns evidence and repair criteria. 04c full regression is not fully green.
- 04e trace defect (found and fixed 2026-11-27): the browser quote trace counted
  one market event twice, because the HTTP and WebSocket snapshots describe the
  same quote `event_id` but produced separate trace objects, and the trace did
  not check the subscribed channel. Fixed by channel/instrument filtering and
  page-level dedupe; evidence and acceptance criteria are in the
  [04e trace defect note](../audit/artifacts/s04-04e/trace-defect-2026-11-27.md).
- The TLS e2e fixture serves the production build in `apps/desk-web/dist`.
  Frontend changes require `npm.cmd run build` before Playwright runs, or the
  test silently exercises the previous bundle. `npm run test:e2e` now builds
  first (fixed 2026-11-27).
- 04e independent review (2026-11-27) found three blocking defects, all fixed:
  a trace claim was taken before dispatch so a cancelled frame lost the event
  permanently; the event id alone was not a safe dedupe key because a provider
  may derive it deterministically and reuse it in a later epoch; and the
  recorded measurements did not match the artifacts and named the wrong
  environment. Evidence and the corrected figures are in the
  [04e acceptance report](../audit/s04-core-acceptance.md).
- BUG-011 logout WebSocket 1011 instead of 1008 was a session-store race:
  revocation between resolve and the second SELECT left a missing row indexed
  as a tuple. `remaining` and `check_csrf` now raise PermissionError on missing
  rows. Deterministic RED/GREEN tests, full pytest1212 and TLS4 passed;
  independent follow-up review passed (130 focused combination tests). [session05](../superpowers/logs/2026-11-27-session-05.md)
  owns evidence; earlier claims of a test-only flake are superseded.
- The Alpaca token bucket initially recomputed its wait inside a loop. After a
  sleep the refilled token count landed a rounding error short of the target,
  so the loop asked for more and never converged: one test ran for over eight
  minutes and died with MemoryError. Fixed by granting the tokens when the
  shortfall is below the rounding tolerance, and by counting the waits so a
  throttled read can be reported instead of looking complete.
- The weighted moving average gave the newest value the full weight while the
  window was still filling, so the first full window disagreed with a direct
  computation. The window shifts every survivor down one position when the
  oldest value leaves, which removes the window's plain total from the
  weighted sum.
- The FRED client puts its API key in the query string, as FRED requires. A
  transport that raised an exception quoting the request URL would have put
  the key into a log. The client now rebuilds such a message from the series
  id and the error type, and every error path redacts the key.
- The analysis route's timeframe parser stripped the digits off the end of
  the text and kept the unit in `unit`, so `1day` produced the unit `day`
  and the count `1` was never read: every valid timeframe was rejected with
  400. The digits are the leading run, not the trailing one.
- The macro route parsed `as_of` inside the plane's `try` block, so a
  malformed date surfaced as a 503 "plane unavailable" instead of a 400
  "invalid macro request". Parameter validation now happens before the plane
  is called, so an invalid request never looks like an outage.
- The analysis routes called `authorize` and `require_scope` without catching
  the `PermissionError` they raise, so a principal without `read_market`
  got a 500 instead of a 403. The market routes already caught it; the
  analysis routes now do too.
- Four test failures predate WU-9 and are not caused by it (confirmed by
  `git stash` and re-running against the untouched base on 2026-11-27):
  `tests/api/test_desk_zone.py::test_zone_sanitize_fail_closed_and_color_only_edits`
  (Chinese literal decoded as `鍓嶉珮` under the Windows GBK console),
  two cases in `tests/api/test_desk_zone_evidence.py`, and
  `tests/trading/engine/test_worker_integration.py::test_shadow_mode_buy_signal_to_fill`.
  The last one is the holiday-clock ticket below.
- The three analysis endpoints had no production path. `create_market_app`
  took `analysis=None` as a default and nothing ever passed it, so the
  routes were never mounted; and `IndicatorPlane` only accepted an abstract
  `BarSource` with no implementation anywhere. A browser would have seen
  404 on every analysis request. Fixed in `cd59fca1`: the tape-backed bar
  source, the runtime that wires it up, and a fixture that mounts
  deterministic planes. The indicator plane now refuses to compute when the
  stored venue is not one the contract accepts, because an indicator
  without a venue is not comparable with anything.
- The tape's `read_partitions` reports how many rows a series holds but not
  what they are, so a caller that computes on history had to re-implement
  the retention and ordering rules. `read_rows` now returns the rows.
- The e2e fixture wrote `backend/data/trade_journal.json` during the full
  Python suite, and it was not ignored, so it would have been committed as
  an execution artifact. It is ignored now.
- `validate_request` requires the request `Origin` to equal the allowed
  origin exactly, so an API call made outside a browser navigation (`page.request`
  in Playwright, `curl`) is refused with 401 unless it states the origin.
  This is the existing session policy, not a defect, but it surprised the
  e2e work and will surprise anything calling the API directly.
- `tests/gabfin/test_feed_runner.py::test_timeout_kills_and_reaps` intermittently
  fails on Windows with `PermissionError: [WinError 32]` from `shutil.rmtree` on a
  pytest temp directory. Observed once during the S5 research API work (2026-11-27);
  the same file passes in isolation and in repeated full runs. It is a temp-directory
  cleanup race between the killed child process and the fixture, not a product
  defect, and it is unrelated to the research routes.
- The research centre's DOM contract is not uniform across its two hosts, and a
  test that guesses it fails for reasons that are not defects (confirmed 2026-11-27
  during the S6 research acceptance run):
  `research-start` is rendered but `disabled` when the stack is unconfigured, not
  hidden; `research-raw` exists only in the full research tab because the stock
  detail entry mounts the centre with `compact`; `research-data-quality` renders
  only when `data_quality` is non-empty; and `research-report` also renders for a
  failed job, where the failure shows as the `research-failed` banner with no role
  result, snapshot, evidence or verdict. The assertions in
  `tests/e2e/research-flow.spec.ts` encode these facts.
- `App.tsx` switches to the stock workspace from a `useEffect` on the selected
  symbol, so a pick is not immediately visible in the DOM. An e2e test that clicks
  a candidate and then looks for the stock detail has to wait for the workspace
  to appear; asserting on the symbol alone races the tab swap.
- A `git stash` round trip on this checkout silently rewrote
  `apps/desk-web/src/app/styles.css` as UTF-16 (BOM `FF FE`). Vite then refused
  to build with `stream did not contain valid UTF-8`, and the restored file had
  lost the colleague's `@media (max-width: 760px)` rules, which left a 4px
  horizontal overflow at a 390px viewport. Fixed 2026-11-27 by decoding the file
  back to UTF-8 and re-applying the colleague's CSS exactly, with the research
  styles added on top as pure insertions. Verify the encoding of a file restored
  from a stash before trusting its content, and check `scrollWidth` against the
  viewport width at 390px after any stylesheet change.
- The Playwright `webServer` (a Vite dev server on port 19045) can die during a
  long combined run; the symptoms are `net::ERR_CONNECTION_REFUSED` on
  `page.goto` across several unrelated suites, not a real assertion failure. The
  same tests pass in isolation in seconds. Run the suites in smaller batches and
  kill any process still listening on 19045 before a rerun.


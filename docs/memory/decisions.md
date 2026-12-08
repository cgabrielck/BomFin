# Technical decisions

## D001 — Shared repository memory

- Status: accepted by user request.
- Choice: use root `AGENTS.md` as the entry point and five focused Markdown files
  under `docs/memory/` for both Codex CLI and the VS Code Extension.
- Rationale: one portable source of project context, selective reads, small
  updates, and no tool-specific duplicate memory.
- Consequence: memory must be maintained with significant work and verified
  against source. Separate checkouts require normal file synchronization or
  version control to share updates; this is not an automatic sync service.

## D002 — Confirmed product requirements and planning handoff

- Status: requirements confirmed in conversation; grill-me ended 2026-11-25.
- Canonical requirements: [system design](../superpowers/specs/2026-11-25-gabfin-system-design.md), U01–U21.
- Implementation sequencing: [upgrade plan](../superpowers/plans/2026-11-25-gabfin-upgrade-plan.md).
- These files distinguish user decisions from engineering proposals and gates.
  Do not treat proposed stack, risk thresholds or tool adoption as user-approved
  runtime settings. Legacy baseline and the first new contract slice now ran;
  the current implemented boundary is owned by execution and its linked reports.

## D003 — New design authority and local development reaffirmed

- User reaffirmed on 2026-11-25: do not follow ADR-003; the new confirmed design
  and main upgrade plan govern this work. Other legacy ADRs cannot constrain it.
- Use the existing local GabFin checkout. A sandbox/container is not a product
  requirement; keep environment isolation without claiming it is a separate host.
- Legacy UI typecheck failures and optional Postgres skips are recorded findings,
  not automatic prerequisites for the new frontend/SQLite architecture.
- The user approved and execution completed the authority cleanup; its scope,
  commits and verification are owned by the [cleanup report](../audit/legacy-authority-cleanup-2026-11-25.md).

## D004 — Technical dialogue and focused grilling

- The user welcomes engineering/financial depth and focused grilling whenever
  needed, including for blockers. This supersedes the earlier interview-reopening
  restriction; do not repeat settled requirements without a reason.
- Routine authorized work continues autonomously; ask for decisions when their
  answers materially affect requirements, architecture, risk or external actions.

## D005 — Strategy direction and position effect

- User selected `long/short` plus `position_effect=open/reduce/close` for new
  StrategyIntent. Executor conversion to broker buy/sell remains separate.
- The main plan field table is updated; implementation and its limits are owned
  by the [02a report](../audit/s02-02a-contracts-2026-11-25.md). This is not approval
  of any sizing, risk values or trade activation.

## D006 — Market observation boundaries

- Engineering choice within confirmed Task 2: quote events carry full snapshots;
  missing values and source provenance must stay explicit. Session/entitlement
  metadata does not confer trading authority. Exact rules, rationale and costs
  are owned by the [02b report](../audit/s02-02b-market-events-2026-11-25.md).

## D007 — Research citations and incomplete reports

- User accepts per-fact evidence links and explicit inference premises, subject
  to bounded workload; accepts visibly incomplete reports. Horizon reference
  research/selection is delegated to engineering, not a user-fixed preset.
- Sources, engineering horizon choice, validation/cost limits and implementation
  handoff: [02c notes](../superpowers/specs/2026-11-25-gabfin-research-contract-notes.md).

## D008 — Discovery-led research experience

- User accepted all four recommended product choices; canonical U22–U25 owns
  their wording. Architecture review, task mapping and acceptance are in the
  [research experience plan](../superpowers/plans/2026-11-25-gabfin-research-experience-plan.md).
- Existing budget, paper-only scope and strategy approval boundaries remain.

## D009 — Frontend direction and phased delivery

- User approved the hybrid UI direction and spreading frontend functions across Sections.
- Visual rationale and source references: [UI direction](../superpowers/specs/2026-11-26-gabfin-ui-references.md).
  Delivery scope/dependencies: [frontend plan](../superpowers/plans/2026-11-26-gabfin-frontend-delivery-plan.md).
- Slice completion is tracked in that frontend plan; UI authorization does not approve deployment or trading.

## D010 — Market event identity is epoch-scoped

- Choice: dedupe and trace identity use **epoch + event id**, never the event id
  alone. A trace claim is taken when the measurement is **dispatched**, not when
  it is scheduled.
- Rationale: a provider may derive the event id deterministically from the
  source facts, so the same id can legitimately reappear once the coordinator
  has evicted its dedup evidence and a new epoch is opened. Claiming early
  would also burn the id when a cleanup cancels the pending measurement, and
  the event would never be measured at all.
- Consequence: one market event yields one trace per page per epoch, a
  re-delivery inside one epoch collapses onto the first trace, and a
  legitimate reuse in a later epoch is still measured. The e2e fixture derives
  its quote identity the same way a real provider does, so the path is
  exercised rather than assumed.
- Evidence: [04e acceptance report](../audit/s04-core-acceptance.md).

## D012 — Massive 歷史用 vendor provenance，不用 venue

- Status: accepted 2026-12-04（Task3 研究 composition）。
- Choice: canonical `SourceCoverage` 新增 `massive`，代表「供應商彙總資料、無單一 venue」；
  Massive tape 以 `venue_coverage='massive'` 寫入，舊 `unknown` tape 下次寫入自動升級。
- Rationale: Massive 沒有可具名的 venue，冒稱 SIP／IEX 是偽造；`unknown` 則被
  契約硬拒（`IndicatorPoint` 拒絕 unnamed coverage），使整個研究快照的
  `indicators` 恆為空、只剩 `indicators_unavailable`。vendor 名稱是關於「這些
  bar 來自哪裡」的真話，且 tape manifest 已經記錄並驗證 `source='massive'`。
- Consequence: `massive` 是 provenance 不是 venue，所以 Massive 仍不得冒稱
  `KNOWN_VENUES`（`iex`／`sip`／`futu_*`）；UI 的 `venue_coverage` 與
  `source_coverage` 會出現新值 `massive`。量能指標（OBV／MFI／volume SMA）
  仍不可與 SIP／IEX 口徑並列比較。canonical schema 與
  `apps/desk-web/src/shared/contracts/generated.ts` 經 `npm run contracts` 同步。

## D013 — 研究快照缺證據記為 gap，不抹掉其他角色

- Status: accepted 2026-12-04（Task3 研究 composition）。
- Choice: 角色缺少必要來源時記錄 `gap`（snapshot `context.gaps` ＋ graph
  `gaps` ＋ job result `gaps`），該角色不執行也不失敗，整體狀態為
  `success`；只有執行了卻產不出可用輸出的角色才是 `invalid`。
- Rationale: 缺帳戶證據的 portfolio 角色過去讓整個「全流程」任務 failed，
  已完成的市場研究一併消失。gap 是可讀的誠實答案，不是失敗。
- Consequence: 缺口永不變成數字（不偽造 equity／持倉／集中度）；
  `SnapshotCapture` 不再因空帳戶丟棄整份快照。`ROLE_REQUIREMENTS` 是
  每個角色的必要來源清單，來源不需注入時該角色被 gap 記錄。

## D011 — 前後端由不同模型在同一 worktree 交接

- Status: accepted by user request（2026-11-27）。
- Choice: 後端（GPT-6.1 Sol High）負責 `services/**`、`schemas/**`、`tests/**`；
  前端（Gemini 4 Carbon，使用者手動切換）只動 `apps/desk-web/src/**`。
  交接點是 `docs/handover/HANDOVER.md`（唯一狀態檔）、
  `docs/handover/ui-contract.md`（前端可依賴的 API 契約）、
  `docs/handover/ui-tasks/WU-<n>-ui.md`（每個前端單位一張任務卡）。
- Rationale: 使用者在同一台機器、同一個 terminal 手動切換模型，交接必須是
  檔案而不是對話。`generated.ts` 只能由 `npm run contracts` 產生，前端不可手改。
- Consequence: 一次只有一個模型工作。前端單位進行中，後端不動
  `apps/desk-web/src/**`。前端若需要新欄位，登記在 HANDOVER 的 Backlog，
  交回後端補合約，不自行加。
- 使用者已明確決定 **BBO 暫緩**（Futu QUOTE 推送不含 bid/ask，SDK 原始碼已證實），
  實作時若恢復則用 quote 事件時間作 BBO 時間。

## D014 — U13 Chat 的邊界由可信 principal 與固定工具面承載

- Status: accepted 2026-12-04（Task8 U13 Chat）。
- Choice: `Role.CHAT` ceiling 為 `{READ_ACCOUNT, RESOLVE_SYMBOLS, READ_REPORT, START_RESEARCH, DRAFT_TRADE_PLAN}`；執行／控制類能力一律留在上限外。
  Chat 的 principal **由已認證 session 派生**（`chat_principal(owner_id)`），request body、model 輸出與 tool 參數都不能指定 actor／role／scope；body 以 `extra='forbid'` 解析，含企圖升權的 body 直接拒絕而非忽略。
  工具面寫死在程式碼（`CHAT_TOOLS`），每個 tool 呼叫在 dispatch 逐次重查 capability 與 resource owner；prompt 文字不是邊界。
- Rationale: prompt 與模型輸出都是不受信任輸入，只有程式碼裡的 dispatch 與已認證 session 才是可信的。
  若允許 body 宣告角色，client 就能自認擁有執行權限；若手動清單就能擴張，模型多寫一個字就變成下單路徑。
- Consequence: `draft_trade_plan` 產出的是**草稿**（剝除 `intent_id`、標 `status='draft'`），不是 `StrategyIntent`，觸不到 executor。
  模型聲稱引用的報告必須是本回合**實際讀過**的（`ChatTools.read_reports` 帳本），否則被濾掉——這是「不杜撰報告」的程式保證，不是提示詞要求。
  每次模型呼叫受注入的 `ModelBudget` 約束（呼叫前 reserve、之後 settle、失敗 retain hold 不寫 0）；無 budget 即拒絕呼叫。
  未注入 chat service 時 `/v1/chat` 維持原本唯讀三工具行為（向後相容）。
- 剩餘接線（`scripts/desk-server.py` 建 `ChatService`、`start_research` 走既有 `ResearchJobs` 佇列、UI 自然語言輸入）由主代理完成；本單位未動 `apps/desk-web/src/**`。

## D017 — AI 對照臂是完整策略，模型只能看因果前綴

- Status: accepted 2026-12-05（Task13／U25 AI 對照）。
- Choice: AI 臂是完整策略而非單向入場訊號。`flat` 是真正的出場決策，必須送進 kernel；宣告的持倉期限是硬上限，到期由 comparator 自己排程平倉並標記 `horizon_exit`，不冒充模型決策。持倉期間模型只能平倉，不能再開第二倉。模型輸入一律是 frozen dataset 的嚴格前綴（`causal_window`），未來 bar 在結構上不可達。
- Rationale: 丟棄 `flat` 會讓模型想平的倉位被擱到視窗結束，回測結果與模型決策不符；把期限只寫在 context 上等於宣告一個從未執行的限制。強制出場若不另記來源，證據就會把 owner 的期限誤記為模型判斷。
- Consequence: 模型永遠不會被直接呼叫——CLI 只重播 `recorded_ai` 的錄製決策（`--ai-log`），沒有 provider、沒有花費；真接 LLM 臂需要場外錄製步驟。比較結果仍固定 `deployment_gate='G7_not_passed'`、`execution_authority='none'`，holdout 只能消耗一次，ledger 記錄實際評分用的 horizon。
- Evidence: `tests/gabfin/experiments/test_comparison.py`（35 項，含 flat 出場、horizon 上限、ledger horizon、frozen rules spec）、`test_recorded_ai.py`（5 項）。

## D016 — 共享桌面庫的讀路徑不得取寫鎖

- Status: accepted 2026-12-05（DeskBridge 讀路徑修正）。
- Choice: `desktop.sqlite` 由 executor mailbox 與唯讀 broker publisher **共用**，因此讀取一律用 `file:...?mode=ro` 唯讀連線（WAL），**不開寫交易、不建 schema、不做 migration**；DDL 只在 writer 建立時跑一次（`ensure_schema`）。queue expiry 的**必要 mutation** 與**讀取**分離：到期判斷由 stored `at` 就地計算（TTL 10s 不變），durable ledger 的寫回是附帶且可失敗的。
- Rationale: publisher 行程持有寫交易時，`/v1/account` 的 `BEGIN IMMEDIATE` 會等 `timeout=5` 後拋 `database is locked` → 500。讀取只需要一致性視圖，不需要寫鎖；WAL 讓讀者與寫者並行。DDL 屬於 writer 的職責，reader 重建 schema 會讓「讀」變成「寫」。
- Consequence: 讀取不再阻塞 publisher，publisher 也不再阻塞讀取。owner 身分（`_owner`／`PermissionError`）、publisher 的 generation fencing／account pinning、控制 TTL 全部未放寬。broker observation 讀失敗**不等於** executor state 失敗：兩者分開報，broker 側標 `account_storage_unavailable`，executor 側原樣保留。無法讀取時 `/v1/account` 回**消毒過的 503**（`unavailable_account_view()`），不外洩 driver 訊息，且不宣稱任何 entry／protection 資格。
- Evidence: `tests/gabfin/execution/test_desk_account_storage.py`（16 項，RED→GREEN）。

## D015 — Epoch 當世代閘門，事件由生產端標記

- Status: accepted 2026-12-05（dynamic demand blockers 收尾）。
- Choice: 行情事件跨世代的隔離用 **epoch**，不用 key identity。`GenerationOwner._open` 每開一個世代就 `reconfigure()` 發新 epoch（即使 key 集合相同）；`MarketCoordinator.bind_producer(epoch)` 要求之後的 admission 指名 epoch，`apply(event, *, epoch=None)` 對 epoch 不符或未指名的事件直接拒收（不動 dedup／sequence／stream 狀態）。
- Rationale: 同一把訂閱 key 會跨世代保留，所以 identity 分不出兩個世代；`MarketEvent` 契約也不含 epoch 欄位，而三個報價的 `event_at`／`received_at`／`available_at`／`dedup_key` 全部相同，事件內容同樣分不出來。只有生產端知道事件是在哪個 epoch 捕獲的，所以閘門必須由生產端標記、由 coordinator 驗證。這也讓 D010 的「epoch-scoped identity」在 admission 端有實作對應。
- Consequence: `FeedSupervisor` 必須綁定所屬 epoch 並在 `apply` 傳入；`recover()` 以當前 epoch 補缺。未綁定 coordinator（純 unit test、e2e fixture 無 `GenerationOwner`）維持原行為不需改呼叫端。
- Evidence: `tests/gabfin/test_market_dynamic_blockers.py::test_a_late_event_from_an_old_generation_cannot_update_the_new_epoch`、`tests/gabfin/test_market_coordinator.py` 的 epoch-scoped admission 測試。


# V1 requirements and integration evidence — 2026-11-30

## 最新本機整合核對（2026-12-05 UTC+8）

- 正式入口 `https://127.0.0.1:19443/`：實際配對後 `/v1/account`、`/v1/research/status`、`/v1/options/SPY`、`/v1/capabilities`、`/market/subscriptions` 均回 200；帳戶 `broker_observation.quality=fresh`，`controls_connected=false`。研究為 `configured=false / budget_not_configured`，不能標完整模型驗收通過。
- ORB：以統一 loader 收集 `.env` 並只傳 executor 所需設定給 preflight，憑證、paper 模式、行情設定與 policy 批准檢查通過；治理 registry 的 `Owner mismatch`、artifact 無法核對與 `risk_basis_configuration_mismatch` 仍阻擋。未改 owner／歷史基準，未啟 executor。
- U15/U16：正式 desktop SQLite 已執行一致備份，再以 `gabfin restore` 還原到新檔；回報 integrity、audit 與來源未變更通過。這不是跨庫 OMS 災難復原驗收。
- U01：本機未安裝 Tailscale；私人遠端未部署／未驗。GitHub 登入可用，但 `gh run list` 回空清單，沒有遠端 CI 完成證據。
- 前端 typecheck/build 再驗通過；完整 Playwright 最新一輪全數通過（數字與範圍由 execution 擁有），包含研究稽核與未就緒文案。較早間歇失敗根因未確認，這次全綠不等於已修復該間歇問題。
- U04/U25：`strategies/baselines_{config,producer,factory,state,exit}.py` 新增明確參數、持久 claim、owner/artifact/風控綁定與有限持倉退出；目前可組裝範圍限 long／regular／trend，不是 Task12 全時段／做空／多策略部署完成。
- U20/U25：`experiments/comparison.py`、`experiments/recorded_ai.py` 與 CLI（`--compare/--ai-log/--ai-version/--comparison-holdout`）支援注入或重播已錄製的 AI 決策，兩臂共用同一 frozen data／切分／`BacktestConfig` 成本／SPY 基準，比較結果與每臂 trial 寫入 append-only 審計；holdout 只能消耗一次。兩項語意缺陷（`flat` 決策被丟棄、宣告持倉期限未落實到回測）已由獨立語意審查找出並以 RED→GREEN 回歸測試修正，強制平倉另記 `horizon_exit`，不冒充模型決策。此為研究介面，尚無真實 AI 樣本外結果或獲利證明，`deployment_gate='G7_not_passed'`、`execution_authority='none'`；不能以測試代替成效驗收。
- 三批仍須區分程式交付與現場驗收；Task12 的完整 short／借券／PRE／POST／多週部署，以及真實 AI 對照績效、模型成本批准與長時間故障觀察均不可由新增模組或 fixture 取代。

## 2026-12-04 App 設定續作

- U01/U02/U14：新版 TLS desk 已在 `https://127.0.0.1:19443/` 啟動；認證後帳戶／候選／研究狀態／動態訂閱均 200。券商 observation fresh 與 executor unavailable 分開呈現，沒有執行器時不授權控制；私人遠端仍待實測。
- U07/U22/U24：`universe/{discovery,scheduler,composition}.py` 已接週期來源匯入、候選排序及既有研究佇列；真實持續來源覆蓋與品質尚未驗收。
- U13/U17/U23：Chat 自然語言 UI、固定受限工具與研究共用持久預算已接；實際研究因 `budget_not_configured` 被拒。價格版本／cap／批准尚缺，不能標真實模型全流程通過。
- U08：動態行情單 owner、釋放確認、世代隔離及能力／配額週期刷新已接；重啟後 `/v1/capabilities` 觀察到更新時間、realtime、100 參數、無 permission_errors。這不是新鮮雙股票／期權 quote 的完整證明。
- U09/U10/U11/U25：`ops/orb_setup.py` 與本機 descriptor 已備；preflight 被既有 registry owner mismatch／risk basis configuration mismatch 阻擋，基準資料無帳戶紀錄。未啟 executor，未提交委託；策略 producer／factory 的可部署形狀仍限 long／regular／trend，AI 對照已有研究介面但無真實模型樣本外結果。
- 驗證數字由 `docs/memory/execution.md` 擁有；下列 2026-11-30 清單是較早基準，不是目前各程式單位都未實作。

## Task24 requirement check

Canonical requirements: [system design §2](../superpowers/specs/2026-11-25-gabfin-system-design.md). A source/test path establishes implementation evidence only. These entries do not certify runtime deployment or overall completion.

- U01 / Tasks14,18: personal authenticated desk and private-access procedure; `services/gabfin/api/sessions.py`, `tests/e2e/secure-market.spec.ts`, [private access](../runbooks/private-access.md). Actual private remote access remains unverified.
- U02 / Tasks7,14,17,18: rewritten desktop React desk; `apps/desk-web/src/app/App.tsx`, `tests/e2e/s10-desk.spec.ts`. Desktop is the requirement; phone emulation is additional evidence, not an acceptance prerequisite.
- U03 / Tasks12–14,17: equity long/short execution contracts plus research-only options; execution/closed-loop/options test paths below. Actual broker execution remains unverified.
- U04 / Tasks10,13: daily finite-horizon baselines and retained lots/protection; `services/gabfin/strategies/baselines.py`, `tests/gabfin/execution/test_exit_lifecycle.py`. Intraday and multiweek deployed strategy coverage not established.
- U05 / Tasks12,19: PRE/REGULAR/POST shapes in `tests/gabfin/integration/test_closed_loop.py`; simulated only. Actual extended-hours paper observation pending; overnight excluded.
- U06 / Tasks11,20: USD 100,000 paper capital confirmed; [paper acceptance](../runbooks/paper-acceptance.md). No account reset, funding or live trade performed.
- U07 / Tasks3,5,8: dynamic candidate persistence and list-to-research flow; `tests/e2e/candidates-ui.spec.ts`. Automated institution/event discovery and multi-source aggregation incomplete (see tasks).
- U08 / Tasks3,5: source selection remains incomplete; [feed register](feed-entitlements.md) records available evidence and rights gaps.
- U09 / Tasks8,11–13,15: research-to-intent and governed OMS synthetic integration; closed-loop tests below. Autonomous deployed producer/factory not installed.
- U10 / Tasks11,15: registry and owner-bound approval; `tests/gabfin/execution/test_governance.py`. Numeric approval received; execution strategy artifact approval pending. Live remains outside scope.
- U11 / Tasks11,13: stop-based sizing and protection; `tests/gabfin/risk/test_sizing.py`, `tests/gabfin/execution/test_protection.py`. Numeric bounds approved and recorded as non-activation draft; production registration pending.
- U12 / Tasks10,20: 40% acceptance ceiling stays separate from approved 5% runtime halt; [paper acceptance](../runbooks/paper-acceptance.md). No measured broker acceptance drawdown series.
- U13 / Tasks16,23: chat tool ceiling; `apps/desk-web/src/features/chat/ChatDrawer.tsx`, `tests/gabfin/security/test_boundaries.py`. Real configured-model conversation remains unverified.
- U14 / Tasks14,18: dedicated controls/mailbox; `tests/gabfin/execution/test_desk_bridge.py`, `tests/e2e/s10-desk.spec.ts`. Real approved executor/API deployment pending.
- U15 / Tasks4,13,20: stale quotes block entries, research failures independent of protection; `tests/gabfin/fault/test_runtime_failures.py`, runtime/protection tests. Physical provider-outage drills pending.
- U16 / Tasks18,23: local console lifecycle and wake handling; `tests/gabfin/execution/test_ops_process.py`, [operator guide](../runbooks/operator-guide.md). Operator must keep host awake; SCM wrapper not installed.
- U17 / Tasks2,8,23: budget authority is required by readiness; no paid provider purchase or verified monthly end-to-end cost established. Missing authority remains unknown.
- U18 / Tasks1,21: redesign source and legacy history retained; [legacy cleanup evidence](legacy-authority-cleanup-2026-11-25.md), [cutover](../runbooks/cutover.md). Actual legacy import/cutover not performed.
- U19 / Task22: optional tooling candidates preserved by plan; bounded comparative bakeoff not executed and does not block runtime implementation.
- U20 / Tasks10,15,20: research baselines/holdout evidence in [engine bakeoff](engine-bakeoff.md); deployment acceptance by cost-adjusted out-of-sample/benchmark/stability remains pending. Tests are not efficacy proof.
- U21 / Tasks7,14,24: Traditional Chinese reporting and desk UI; `apps/desk-web/src/app/App.tsx`. No claim of exhaustive UI language audit.
- U22 / Tasks5,7,14: candidate desk exists; automated active opportunity discovery and position-prioritized material-change surfacing are incomplete.
- U23 / Tasks6,8: report schema/harness and snapshot evidence; `schemas/research/`, `tests/gabfin/test_research_service.py`. Fixture model coverage only; real model/content quality not accepted.
- U24 / Tasks8,23: persisted jobs and bounded concurrency/readiness; `services/gabfin/research/jobs.py`, research API tests. Broad screening/deep-research budget allocation and priority policy not fully delivered.
- U25 / Tasks10,15: deterministic daily baselines and governed sandbox experiments; `services/gabfin/strategies/baselines.py`, governance/sandbox tests. No execution-ready approved baseline; the AI-versus-rules comparator is a research interface with no real out-of-sample AI result or deployment evidence.

## S11 integration evidence

- Synthetic causal chain: `tests/gabfin/integration/test_closed_loop.py` runs CandidateStore evidence/observation -> immutable research snapshot -> real ResearchService with injected model -> independent strategy intent -> RiskService -> SQLite OMS -> paper ACK/partial/fill -> attributed lot -> authenticated account route. Snapshot, evidence, intent and order identities are checked. Six combinations: long/short × PRE/REGULAR/POST. Fixtures are not broker execution evidence or strategy performance.
- Owner controls and reconnect/expiry: `tests/e2e/s10-desk.spec.ts`; candidate/research transitions: `candidates-ui.spec.ts` and `research-ui.spec.ts`. Combined 15 passed in 3.6 minutes on Edge desktop; subsequent S10 suite with content-ready timing: 3 passed, p95 377ms.
- Options research/model: `tests/gabfin/execution/test_options_{api,model,workspace}.py`; no options order route.
- UNKNOWN, partial, cancel, restart, overnight protection and conflicting strategies: existing execution recovery/runtime/protection/allocator tests. A closed market does not fabricate an executable exit.
- Slow research independence: `tests/gabfin/execution/test_worker.py::test_research_wait_does_not_block_worker_scheduler`; simultaneous burst plus slow research is also covered by `integration/test_performance_gates.py` (local p95 reported in performance evidence).
- Security/dependency evidence: `security.md`; quantitative scope/limitations: `performance.md`.
- Blocked/unverified: real entitled PRE/POST/short broker execution; overnight live account protection; real executor/API process integration with approved operator factory; phone controls; private tailnet and Telegram delivery. No production policy or numerical approval granted.
- Launcher crash budget/backoff and stop-during-backoff tests pass; real Windows spawned-child cooperative stop/flush passes. The host now latches shutdown before awaiting flush to prevent replacement during teardown. Native Windows service-stop/signal delivery remains unverified.
- Synthetic mixed 50 equities/100 options replay, 100-contract HTTP first/warm/slow-source runs and research HTTP submit/persisted-result/slow-service timing are measured; detailed scope is owned by `performance.md`.
- Windows CTRL_BREAK_EVENT now verifies real Uvicorn signal capture plus launcher/spawned executor flush and exit 0; child SIGBREAK support and parent replay handling were both fixed after failing tests. The host in this test is a local FastAPI harness without TLS/provider wiring; SCM service-stop is outside the installed console launcher.
- TLS host readiness binds actual market/jobs to trusted policy/calendar/budget authorities. Missing authorities remain unknown; stale/gapped quotes, overdue persisted jobs and denied budget fail readiness. Synthetic tests cover these decisions; no actual numeric policy or budget authority has been approved.
- Desktop and 390×844 phone viewport E2E pass after fixing hidden mobile navigation. This is Edge emulation, not iPhone Safari.
- S11 is not fully accepted until remaining cold-process/device/comparison measurements and independent review are complete. CI workflow exists but has not run remotely.

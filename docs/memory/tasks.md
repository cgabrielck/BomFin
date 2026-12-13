# Pending tasks

## 統一工程升級（2026-12-13 — 單一真相來源：[2026-12-13-bomfin-unified-upgrade-plan.md](../superpowers/plans/2026-12-13-bomfin-unified-upgrade-plan.md)）

- **Wave 0（延後至明日由 owner 處理）**：Alpaca Paper 手動持倉 `LLY × 8`／`MA × 16` 平倉對齊 `runtime/swing-oms.sqlite`（`LLY × 2`）後重啟 `GabFinDeskServer` 恢復 `controls_connected=true`；工作樹備份 tag／分批 commit 待 owner 指示。
- **Wave 4 待啟動**。Wave 3 工程交付見 [execution](execution.md)。依統一藍圖，待 Wave 0 持倉對齊及 Wave 1–3 實盤穩定後啟動 `B5-1` 持倉哨兵與 `B5-2` 週度覆盤。
- **Wave 3B 待驗與待定**。Canary 等待確認 Paper／真倉成交口徑、倉位規則與滑點上限，再接執行器及驗證實際成交。Holdout 維持封存，解鎖與查閱計數語意待定。工作室的逐條篩除數在回測完成後更新，編輯時的即時樣本統計尚未提供。

## 24/7 AI 模擬波段交易（Alpaca Paper）與 Telegram / Web 控制台（2026-12-11 — 全棧實作並已實機掛載波段執行器上線）

- **使用者拍板規格（詳見 [decisions D020](decisions.md)）**：本機 Windows 常駐；僅保留原本 6 套內建策略（不新增日內策略）＋ 通過 `InternalBacktestGate` 的自訂 YAML 策略；取消單一板塊硬擋單（僅純風險顯示）並保留跨策略同標的去重與組合總止損風險上限；採 0–10 分項證據評分卡（7.0 客觀＋3.0 AI 盤前排雷＋HARD VETO）與白話買賣裁決（`買入 · 標準倉`／`半倉` 等，消除 `1.0x/0.5x` 術語）；執行模式命名為 `全自動交易`／`半人工操作`；四段式全市場掃描管線（流動性 Top 200 → 策略命中＋Layer-0 → 動態配額 `K` AI 審查 → 盤中零 LLM 延遲觸價執行＋券商端 GTC 硬停損）；2 步驟 `FLAT` 緊急全平。
- **已完成並實機上線（證據見 [execution](execution.md) 最新條目）**：`GabFinDeskServer`（`127.0.0.1:19443` PID `42888`）已掛載 `-ExecutorFactory gabfin.ops.swing_setup:swing_executor_factory` 上線，`controls_connected=true`、`entry_ready=true`、`protection_authorized=true`、`mismatches=[]`（既有 2 檔外部手動持倉 `LLY`/`MA` 自動隔離）、`telegram=ready`、`desk-daemon-err.log` `0` bytes。
- **後續操作**：登入 `https://desktop-btbr5sc.tail2a3fa4.ts.net/#swing` 後可掃描、切換 AI 風格、策略和執行模式。自訂策略編輯和研究回測入口見 [Wave 3 工作室](execution.md)。

## Session 6–8（Phase F-1 / F-2 / F-3）工程交付已完成 ＋ 剩餘實盤與真實世界閘門

- **Session 7 & 8（Phase F-2 / F-3）已完成並獲 Gate 7/8 Round 11 `APPROVE`（證據見 [decisions D019](decisions.md) 與 [execution](execution.md) 最新條目）**：完成官方核對 2025–2026 CPI/FOMC 日曆、零前視期權歷史採集／自癒 checkpoint／`v1_exact` vs `v2_adaptive_research` 雙軌研究、Task 7 孤立期權 OMS 與跨袖口組合風控預算、20 日券商紙上觀察帳本、本機 5 庫備份／還原演練與 Sentinel、盤前雷達／Payoff／觀察期 Cockpit API & UI，並已重啟 `GabFinDeskServer`（`19443` PID `37040`；全量確定性 Python `3401 passed, 2 skipped`）。
- **Session 6（Phase F-1）已完成並獲 Gate 6 `APPROVE`**：`D018` 護欄永久固化、[budget.py](../../services/gabfin/research/budget.py) 活體嚴格唯讀＋原子轉換與 [options_factory.py](../../services/gabfin/strategies/options_factory.py) 預設拒絕工廠。
- **Session 5A 盤前已備妥（Gate 5A `APPROVE`）**：真實 owner 治理與 `$100,339.17` 風控基準已安裝，`orb_setup.preflight()` `12/12` `ready`、`oms_orders=0`。
- **Session 5B（股票 ORB 核心主線實盤驗收 — 美股正常開市 `22:30+ HKT` 執行）**：
  1. 於美股正常盤執行 `.\.venv\Scripts\python.exe -B scripts\probe_g2_live_stream.py --seconds 12 --output docs\audit\artifacts\s05-g2\rth-probe-2026-12-09.json`，驗證雙股票＋現役 `SPY` 期權即時跳動（`<2s`、`missing_ts=0`）與 `g2_rth_qualified`。
  2. 確認 Alpaca Paper 手動持倉（`LLY`、`MA`）處置決策（保留期間 `position_mismatch` 會安全阻擋新單）並於必要時更新開盤風控基準（`risk-basis.sqlite`）。
  3. 依 [paper acceptance](../runbooks/paper-acceptance.md) 驗證 `-ExecutorFactory gabfin.ops.orb_setup:orb_executor_factory`、`controls_connected=true` 與全閉環驗收。
- **機構級回測工作室 Phase 1 已完成並驗收（[真相對比報告](../audit/2026-12-11-backtest-studio-phase1-comparison.md)）**。完成 `services/gabfin/backtest_studio/`（Massive Grouped Daily 974 日／525 萬根原始日線／35,772 檔含 23,241 退市股、`120.36 MB` ZSTD Parquet、FRED `DTB3`、純 `Decimal` 雙軌引擎 v2、15 組手算契約測試、20/20 Prefix-Invariance `PASS`、`465 passed`、`holdout_consumed=false`、`G7_not_passed`）。
- **Phase F 真實世界剩餘門檻（Session 7 & 8 尚未自動解鎖項）**：
  1. **多批次歷史期權覆蓋**：續跑 `run_options_coverage_v2.py` 補齊 2022–2025 交易日覆蓋，確認達 `trades>=30` 後方能重新評估 G7（目前 `G7_not_passed`、`holdout_consumed=false`；Massive 歷史 REST 亦不提供歷史 OI）。
  2. **20 日真實券商紙上觀察**：依序累積 20 個完整 XNYS 正常盤真實 `oms.sqlite`＋收盤快照證據日（目前 `0/20`，`simulated_drill` 嚴格排除）與 owner 人工簽核。
  3. **Task 7 期權 Level 2 資格核實**：維持 `spy_options_paper` 預設停用（`0/10%`），待 Alpaca Options Level 2 核實與 G7 通過後再另案評估啟用。
  4. **私有遠端存取（已完成）**：已透過 [setup-local-tailscale.ps1](../../scripts/setup-local-tailscale.ps1) 完成本機 Tailscale Serve 私人 HTTPS（`https://desktop-btbr5sc.tail2a3fa4.ts.net`，Zero Funnel、上游僅監聽 `127.0.0.1:19443`）；手機／他機跨網實機瀏覽器登入與重連驗證待由 owner 操作確認。

## 美股波段副駕駛、策略回測與 YouTube 知識庫（2026-12-07 — Phase A–D ＋ Rev 3.1 Wave 1A–2C 全部完成）

- **已完成（證據見 `execution.md` 最新條目，全程零消耗 `claudeAgent` CLI）**：Phase A（18 檔 2021–2026 日線與 Baseline 0）、Phase B（5 大頻道 **2,301** 支目錄、**50 篇結構化筆記**、**36 張原子規則卡**［含 16 張 JLaw VCP、4 張 IG/價格行為／AVWAP、16 張 JLaw M.E.T.A./Minervini/Qullamaggie/TraderLion/Quantified Strategies］、`RuleCard.source_urls` 與 `PlaybookIndex` FTS5）、Phase C & Wave 2B（SW-08 含 AVWAP／資金流代理／U&R／冷卻 RS 藍點、SW-09 六套策略含 `avwap_bear_trap_swing`、RS 排序現金分配、Qullamaggie 50 日前序分母修正與 [v2 評分板](../audit/2026-12-07-swing-scoreboard-v2.md)）、Phase D & Rev 3.1 Wave 1A–2C（[chart_annotations.py](../../services/gabfin/strategies/chart_annotations.py)＋`/v1/strategies/{chart-annotations,triage,pinescript}`、`lightweight-charts 5.3.0` 原生 `ISeriesPrimitive` 日／週 K 疊圖、可收合 `ChartInspector`、What-If 部位試算與鍵盤 Triage；Wave 2A 獨立審查 0 P0 / 4 P1 已修復；Wave 2C Python 232 passed + Playwright 42/42 passed）。最終保留集（`2025-12-04`–`2026-12-04`）維持 **0 消耗**，所有策略維持 `G7_not_passed`／`execution_authority='none'`。
- **待續項目**：
  1. **Phase E（美股開市時段配合）**：香港時間 21:30–04:00 驗收 Massive 雙股票＋期權即時報價（G2），對齊治理 owner／artifact／risk basis 並啟動 Paper Executor 實測半自動下單閉環；之後評估 P2 盤中 ORB PMH/PML 流動性掃蕩過濾層。
  2. **Phase F（長線部署）**：SPY 期權 Task 6b 覆蓋驗證、20 天紙上觀察期、GCP VM ＋ Tailscale ＋ Telegram 整合。
- 計畫入口：[多代理總計劃](../superpowers/plans/2026-12-07-orchestrator-master-build-plan.md) · [總藍圖](../superpowers/plans/2026-12-07-swing-copilot-master-plan.md) · [圖表視覺標註 Rev 3.1](../superpowers/plans/2026-12-07-chart-jlaw-visual-overlays-plan.md) · [價格行為與 AVWAP](../superpowers/plans/2026-12-07-us-price-action-avwap-orderflow-plan.md)

## 完成 App 設定功能（最新接續）

- 使用者已多次明確授權完成三批及本機設定；下方「待接受／尚未接線」是早期交接紀錄，不能再視為最新狀態。
- 已接統一 bootstrap／唯讀真實 paper account／每倉估值／控制 TTL／研究來源與指標／Chat 自然語言 UI／共用預算／動態訂閱／主動發現。最新驗證與現場狀態由 execution 擁有。
- 待交付：Task7 真實雙股票與期權行情研究驗收；AAPL 正式 TLS 三角色研究已完成，預算阻擋已解除，證據見 execution 最新條目。本機帳戶／期權 API 及 desktop SQLite 還原已驗；AI 對照器仍缺真實模型錄製樣本外結果。
- ORB 描述檔已建立，但既有治理及風險資料 owner 與桌面 owner 不同，且風險基準無帳戶紀錄；不得改 owner／重設基準以通過。Task12/13 尚需完整策略與 AI 對照、遠端 CI／private access／通知與故障觀察證據，不能宣稱全 V1 完成。

## 完成 App 設定功能（早期單位交接，非最新狀態）（2026-12-04）
- Task8 U13 Chat（子代理已完成）：`services/gabfin/research/chat.py`（新）＋ `api/{capabilities,desk,app}.py` ＋ `tests/gabfin/test_chat_u13.py`（新，34 passed）＋ `execution/test_desk_api.py` 一項斷言更新；完整 `tests/` 2480 passed／0 失敗。CHAT ceiling 擴為 `READ_ACCOUNT`／`RESOLVE_SYMBOLS`／`READ_REPORT`／`START_RESEARCH`／`DRAFT_TRADE_PLAN`（執行／控制類仍禁）；principal 由已認證 session 派生、body `extra='forbid'`；工具面寫死、dispatch 逐次重查 capability 與 owner；模型呼叫受注入 `ModelBudget` reserve→settle 約束（失敗 hold 不寫 0）；草稿剝 `intent_id` 不是 `StrategyIntent`；未注入 chat 時維持唯讀 chat 向後相容。**剩餘接線待主代理**：`scripts/desk-server.py` 建 `ChatService`（共用同一 `ModelBudget` 與 budgeted model、注入 `ChatTools` 的 readers/starter/planner/resolver）並傳入 `create_market_app(..., chat=...)`；`start_research` 走既有 `ResearchJobs` 佇列。UI 自然語言輸入未做（前端由主代理整合）。
- Task10a 模型預算權威（子代理已完成）：`services/gabfin/research/budget.py` 持久共用 SQLite 預算帳本＋`BudgetedModel` seam；`config/research/budget.json` 為 `unapproved` 範本（無 cap 無價格，開箱即拒絕消費）；三份測試 54 passed。**剩餘接線待主代理**：`scripts/desk-server.py` 注入 `ModelBudget`（`LLM_BUDGET_CONFIG`／`LLM_BUDGET_LEDGER` 已在 `ops/configuration.py` allowlist），並讓研究與未來 chat 共用同一 authority。啟用研究花費須 owner 先填真實供應商價格＋`price_version`＋`status:"approved"`（repo 內無確認價格，§12／U17 的 HK$200 只是分配提案）。

## 完成 App 設定與功能驗收規劃（2026-12-04）

- 使用者指定 `plan:plan`，已選完成既定 V1 全部功能並分階段開放；[app setup brief](../superpowers/plans/2026-12-04-app-setup-brief.md) 仍為本聊天整體計畫，尚未整體接受或要求開始實作。
- 使用者要求核對另一 AI 的 [技術審閱與工作單位附件](../superpowers/plans/2026-12-04-app-setup-brief-review-and-revision.md)，本輪已修訂並回填主 brief；附件擁有設定分層、publisher／executor 狀態隔離、動態訂閱／第一批依賴、估值、Chat／預算及離線重現。不是已批准票據或完成聲明。
- 2026-12-04 20:06 使用者明確授權接續另一 agent 的 Batch 1 實作，以上待接受敘述為先前狀態。已新增唯讀 account reader／隔離 publisher／獨立 broker_observation／UI 及 `serve --account-id`，每倉估值補持久化；驗證由 execution 最新條目擁有。
- 待續：Task 2 真實帳戶／API／UI 驗收（目前只 fixture）；Task 5 控制連線及回條過期；Task 6、10a、11。Task 3 的研究 production composition 已由子代理完成程式面（注入來源、日曆刷新、gap 語意、指標 vendor provenance），**剩餘 production 接线由主代理在 `scripts/desk-server.py` 完成**：把真實 `calendar`（交易日曆）、`account`／`limits`（Task 4 每倉市值）、`quote`、`observations`（FRED）注入 `DirectoryCapture`，並確認前端 research-flow E2E。保持原混合工作樹，尚未獨立審查／提交或啟用交易。

## 最新整體檢查（2026-12-04）

- 使用者要求檢查程式／workflow／已填 LLM API 與下一步；已完成現態自查及有界供應商驗證，結果與建議順序由 [readiness 檢查](../audit/2026-12-04-project-readiness.md) 擁有。LLM／FRED 不再是未設定；不等於真實資料完整研究或 paper 已驗收。
- 建議下一單位先修 production 研究的全部角色失敗、歷史補新及來源接線，再接動態行情／主動來源、既定 ORB paper 組裝，續做期權 coverage；尚未實作本輪建議。

## SPY 期權買方（2026-12-01）

- 使用者授權續作；Task1–6本地kernel已實作，6b純統計與有限真實抽樣已跑；規則裁定及進度由 [期權計畫](../superpowers/plans/2026-12-01-options-long-premium.md) 擁有，驗證由 execution 擁有。
- 6b全量ATM/call/put／成交時點覆蓋尚未完成，抽樣限制見 [coverage](../audit/options-coverage.md)；沒有真實策略回放績效。下一步歷史資料producer／checkpoint與Task8預設拒絕factory；RiskService期權接線與OMS仍待另計畫。事件unverified，真實CPI/FOMC待核對。未獨立審查、未提交、未啟用交易。

## PIN 登入部署修正（2026-12-01）

- PIN 原始碼已改，但 `dist` 未重建，使用者瀏覽器仍向 `/pair` 提交 PIN 並遭 401；不能以後端 `/login` 成功當作網頁驗收。
- 已執行 `npm.cmd run build`；Chromium 載入現場 `https://127.0.0.1:19443/`，以攔截請求確認 4 位數送往 `/login`，未增加登入失敗計數。使用者須重新載入；真實瀏覽器登入成功仍待確認。
- 後續依使用者授權移除 `--offline` 重啟 19443（明確將 `.env` 的 Massive／LLM／FRED 設定載入 child，不輸出值）；真實 API 登入→session→resolve NVDA／MUU／AAPL→logout 均 200，三標的 resolved。Massive capabilities 無 permission_errors，但 entitlement unverified，尚無本次新行情事件；不能宣稱即時行情就緒。LLM 三項與 FRED key 缺失；未啟動 executor，動態全標的行情仍未接通。

## Massive＋交易知識：三個 session（2026-12-01）

- 使用者已授權執行；規格與任務由 [三階段計劃](../superpowers/plans/2026-12-01-live-ingress-and-knowledge-loop.md) 擁有。
- Session 1–3 離線實作已接通：catalog／雙資產授權／REST 限流、混合股票期權 owner／每合約配額／快取／tape、版本 Wiki／凍結檢索／LangGraph postmortem／owner 治理；離線交付驗證完成，結果由 execution 擁有（Python 2195；Playwright 分批80）。
- 待辦：按使用者順序下一階段進行獨立審查；本輪不派 reviewer、不 stage／commit。
- Outcome 未附 ORB claim／歷史 risk basis，保留 limitation；來源時間證據及跨庫歷史附加仍待，不視為完整策略根因復盤。真實雙資產行情／模型與 paper 驗收另計；舊 standalone host 仍為單股票，同 Key 不得與 desk 混用。

## S06 — 結果鍵接線完成，快取讀取尚待設計（2026-11-28）

- D1 結果鍵版本接線與整合驗證已完成；結果及限制由 [架構補充第 11 節](../superpowers/specs/2026-11-28-s06-s07-architecture-addendum.md#11-验证状态) 擁有。
- 未來若實作快取讀取，需先定義呼叫前查找鍵與模型 alias 失效規則；工具語意變更須更新 `SnapshotTools.VERSION`。

## S08 — 風控、OMS 與 Alpaca paper adapter 已實作，現場驗收待續（2026-11-29）

**S08.1 風控服務**（已完成）：
- `risk/{policy,sizing,context,service}.py` 已實作；1722 pytest 通過
- `RiskContext` 擴充原契約，明確 entry／stop、USD 帳戶與總預留、日初／高水位本金、持倉、借券／margin 及可信驗證旗標
- 服務檢查時效／身份／政策／session、報價品質／權益、日虧／回撤、方向衝突、short ETB／可借數量
- 已自查並執行 RED→GREEN；未派 reviewer，未獨立審查

**S08.2 本地紙上 OMS**（T1–T13 已交付）：
- 實作、裁定與操作由[OMS 交付計劃](../superpowers/plans/2026-11-29-s08-oms-execution-plan.md)擁有；撤回原先數千項測試承諾，改按關鍵風險驗證。
- `oms/{store,engine,paper,__main__}.py`：原子意圖／預留／outbox／審計、可信批准重查、lease fencing、UNKNOWN lookup、部分成交與 session 恢復、唯讀 CLI。
- 續作新增 `oms/alpaca.py` paper-only REST adapter 與 OMS cancel；502 接單／lookup／DELETE／終態回收已透過注入 HTTP 整合驗證。無真實帳戶呼叫、無 G4 批准；UNKNOWN 不釋放，成交曝險保留。
- 使用者已選 Alpaca paper；`oms/account.py` 新增不可變帳戶快照與帳本比對；env loader 強制 APP_ENV=paper／APCA_PAPER=true，沿用 APCA 憑證名稱。驗證由 execution 擁有。
- S08 待現場 paper 驗收／數值批准，未獨立審查；不得把受控 HTTP 測試當作啟用。按 plus-sections，持倉結算／保護／啟動對帳與 runtime 屬 S09，帳戶／委託 UI 屬 S10，依章節續作。

## S09 — 程式實作、OS 隔離與獨立審查完成（2026-11-29）

- Task 13：`oms/{book,runtime,composition}.py` 接通批次歸因、reduce-only outbox、啟動對帳、唯一 lease、bid/ask 保護與原子退出數量鎖；UNKNOWN 不重送。成交按入場批次沖減，晚到取消不恢復已平曝險。
- Task 15：`experiments/governance.py` 不可變提案／artifact、owner hash＋期限＋基線世代批准、暫停→對帳→切版／回退；重啟恢復版本但保持暫停。`api/proposals.py` 獨立 owner／session／CSRF 路由，可選注入既有 app；聊天無批准能力。
- `experiments/{sandbox,isolation}.py`：Windows 經 WSL2／Linux Python＋libseccomp，seccomp allowlist 拒絕開檔／網絡／程序建立，RLIMIT CPU／記憶體／檔案／FD、清空環境、timeout；後端缺失即拒絕，無降級。固定宣告式算術／daily kernel 可執行，上傳 code artifact 保持靜態；不是核心漏洞的 VM 防線。
- 結果目錄須在可信 artifact_root（預設 OS temp）內且禁止 repository 路徑；`initial` 回退代表無策略但保留 policy 釘選。兩項由獨立審查重現後 RED→GREEN，複查無剩餘程式阻擋。
- Runtime composition 需注入可信 quote／session／context producer 與 broker；producer 不得執行模型或下載研究，callbacks 須有界。沒有讀憑證、啟用交易、重啟現場服務；G2／數值批准及 paper 現場驗收仍保留。
- 測試與獨立審查證據由 execution 擁有；S09 程式驗收完成，未 commit／push。現場 paper／G2／數值批准是後續啟用門檻，非本節程式缺項。下一節 S10 接既有服務的帳戶／獨立 controls UI；不需任意上傳程式執行能力。

## S12 — 故障演練與隔離遷移準備，現場驗收未開始（2026-11-30）

- Task20 本地 fault suite 已加：真 SQLite writer lock、注入 disk/network/rate-limit、UNKNOWN 保留、clock skew／borrow、研究 timeout／quota；worker 故障後自行恢復缺口已 RED→GREEN，改鎖定暫停並保留可授權保護／對帳。
- Task21 `storage/import_legacy.py` 預設 dry-run，僅接受明確 normalized export；寫獨立 evidence archive，保留 source ID／UNKNOWN／時間幣別／數量，冪等與衝突整筆 rollback，不寫 OMS。長 Decimal 總量捨入已 RED→GREEN。未提供實際舊格式，尚無真資料 mapping／dry-run。
- paper acceptance、cutover、rollback 與 evidence index 已新增；現場前置與限制由 [paper evidence index](../audit/paper-evidence-index.md) 擁有。驗證由 execution 擁有；本輪自查，未獨立審查。
- 使用者已批准 `spy-orb-paper-v1`（SPY long／full regular session）；[ORB 計劃](../superpowers/plans/2026-11-30-spy-orb-paper-plan.md) 擁有規則及進度。純 evaluator、持久每日 claim、canonical producer 與 runtime target/time reduce-only seam 已測；版本／原入場 context／full-day calendar 綁定的 ORBExitSignal 已實作並經聚焦回歸；原入場 runtime readers 安裝介面、整股風控整合與持久日初／高水位／halt 基準已新增並驗證；canonical 市場證據驗證與受批准 artifact 釘選的 ORB composition API 已完成本地接線；實際 provider ingress／零參數 launcher factory／現場 registry 及基準證據尚未安裝，不能宣稱已啟用。
- 使用者 2026-11-30 明確授權 Alpaca paper 啟用並批准數值；[paper acceptance](../runbooks/paper-acceptance.md) 擁有詳情。`config/paper-policy.json` 已記 bounds，但策略/session 未選與 registry 未批准，保持 draft；schema 已驗且 activation 拒絕。當前程序 APCA 憑證及 paper flags 不存在，專案只見 `.env.example`；未交易／切換／提交。
- Task24 U01–U25 已逐項核對到 [feature matrix](../audit/v1-feature-matrix.md)，明列 source/test/evidence 與缺項；不代表全功能完成。主動來源、研究優先排序／預算、execution-ready baseline 及現場驗收仍缺。正式 S12 完成待這些交付及紙上觀察／切換證據。

## S11 — 本地硬化與六組合成閉環已驗，驗收缺項待續（2026-11-30）

- `doctor/backup/serve --mode paper`、TLS desk 健康報告、獨立 spawn executor／批准與對帳／wake pause／有界重啟／flush 已接；operator factory 為可信本機程式，未安裝實際批准 factory。實機 signal／停服次序仍待驗。
- 依賴版本鎖定、三類掃描、CI 配置、候選→研究→意圖→風控→partial/fill→帳本→登入桌面六組 PRE/REGULAR/POST long/short，以及本地效能測試已加入；證據與限制由 `docs/audit/{security,performance,v1-feature-matrix}.md` 擁有。
- 續作已驗：50 equities＋100 options metadata 混合快取 replay、100 合約 HTTP 首次／暖程序／200ms 慢源、研究 HTTP 提交／持久結果及慢模型不阻塞；量測由 performance 擁有。launcher 五次 crash/backoff、取消待重啟、Windows spawn cooperative stop/flush 已驗；停服等待 flush 期間可能重啟的競態已 RED→GREEN 修正。
- 再續已接 host 實際 market／ResearchJobs readiness：行情沿 entry_eligible 檢查、研究讀持久 active job 期限及可信 budget；缺 policy/calendar/budget 保持 unknown。Windows CTRL_BREAK 對 child 與 Uvicorn＋launcher＋spawned executor 的 flush/exit 0 聯調已驗；未安裝 SCM service wrapper。手機尺寸測試重現 sidebar 被藏而無導覽，修正 CSS 後五項 e2e 通過（桌面／手機尺寸數值由 performance 擁有）。
- 剩餘：獨立冷程序分布／真 iPhone／舊新版比較；獨立審查與遠端 CI。未提供現場批准 policy/calendar/budget authority，維持 unknown；真實行情權益／模型與 paper 現場另驗。未啟用交易、未 commit/push；不標 S11 完成。

## S10 — 桌面程式與獨立審查完成，實機啟用待驗（2026-11-29）

- 帳戶／委託與獨立 paper controls、三工具唯讀 Chat、期權研究／European model、通知佇列與安全重連已接入既有桌面；API 透過持久 mailbox 連唯一 executor，不啟動 broker。
- 獨立審查缺陷已 RED→GREEN 修正並複查無剩餘程式阻擋；驗證數字由 execution 擁有。
- 真實 Tailscale HTTPS、Telegram 實送、executor／API 實機跨程序聯調尚未驗證；操作及故障暫停語意由 [private-access runbook](../runbooks/private-access.md) 擁有。未啟用交易、未 commit／push。

## S07 — 日線回測研究實作與選型完成，G7 仍不放行（2026-11-28）

- 日線 kernel、offline runner、三個 baseline、manifest 驗證、holdout 審計與 Nautilus/LEAN 選型已實作；證據及剩餘界線由架構補充 §12–14 與 `docs/audit/engine-bakeoff.md` 擁有。
- 最後聚焦獨立審查發現兩項 Important：正式區間忽略 embargo、官方切分僅一個 walk-forward fold。已 RED→GREEN 修正；其餘三項 Minor 列為延後，不阻擋日線研究交付。
- 程式提交 `e930b20`；最新完整驗證 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1640 passed（65.04 秒）；experiments 104 passed；lint 與 staged whitespace 檢查通過。S07 有限範圍審查完成，LEAN 未實跑、盤中／extended-hours／margin／locate／dividends 缺失；不代表策略獲利證明或 paper/live/G7 核准。未 push。

- 修正後加強公開 runner 的多 fold 驗證，並拒絕不足兩根 bar 的區間；2026-11-29 已以既有 SPY 真實封存完成新版 3-fold validation，結果由架構補充 §14 擁有。舊報告保持歷史標示，不重開已消耗 final。
- 延後 Minor：final 失敗時 trial JSON 保存、舊內容鍵 helper 的 OHLC 完整度差異、短樣本風險指標狀態。正式 runner 已有日期區間鎖，helper 不作正式 holdout 入口。

## 桌面候选与清单（用户选择的下一阶段，2026-11-27）

- 首个切片已实现：有来源候选SQLite、UTC as-of/到期/排除、原子导入、会话/CSRF解析API、server首页真实空态与逐项解析→研究入口。
- Massive reference验证active US USD股票后持久注册；非预设标的动态进入研究队列，缺本地日线时按需导入370日窗口；离线只读目录。供应商未知/故障/限流逐项区分。
- 机构自动feed/来源研究登记、多来源聚合仍待；候选已可映射ticker/公司名并进入研究；手动导入使用EvidenceItem/CandidateObservation。
- 验证：完整Python1520 passed；清单与TLS研究闭环11 passed；名称补充后聚焦测试/build通过。真实reference与WS于13:50 UTC实测通过，细节见execution；LLM仍未配置。
- 真实LLM仍按用户决定明日验证；未迁移到总计划S07回测。

## S5/S6 — 本地桌面已交付，真实模型后续验收

- 研究API、任务持久化、桌面研究中心及启动器已实现；pytest1500通过，浏览器全套74通过后唯一旧断言修正复跑1通过。
  验收证据、审查状态与启动方式由[session10](../superpowers/logs/2026-11-27-session-10.md)拥有。
- 真实LLM供应商/token成本按用户决定延至明日配置后验证；本轮fixture不代表真实模型通过。
- 当前可访问 `https://127.0.0.1:19444/`，离线行情；19443既有服务保留。
- 下单/paper执行、外部部署与G2不在本轮交付放行范围。

## T019 — S04 新前端殼與圖表（04d 已完成）

- S03 工程已完成；最新提交／驗證由 [execution](execution.md) 與
  [完成報告](../audit/s03-completion-2026-11-26.md) 擁有。
- 執行方式：[精簡工作流](../agents/workflow.md)，優先規劃／小步實作，按風險審查。
- 使用者已同意混合布局及跨 Section 漸進交付；
  [實施計劃](../superpowers/plans/2026-11-26-gabfin-frontend-delivery-plan.md) 擁有檔案、接口、依賴及驗收。
- 04a 線框與 04b 正式 React demo 已交付；[04b 報告](../audit/s04-04b-desk-2026-11-26.md)
  擁有實際驗證／截圖。使用者 remote 不能親試，已授權沿目前方向繼續。
- 04c 安全行情切片已驗證／獨立審查；[04c 報告](../audit/s04-04c-market-2026-11-26.md) 擁有結果與界線。
- 04d 增量圖表已交付；[04d 報告](../audit/s04-04d-chart-2026-11-26.md) 擁有驗證／截圖及一般斷線 expiry 修正。
- 下一步 04e 核心工作台整合／tracing；不等待本機網站視覺確認。
  04e 已於 2026-11-27 完成實作與實測（未提交、未審查）；
  驗收報告見 [s04-core-acceptance](../audit/s04-core-acceptance.md)。
- 真實機會池／研究隨 S05–06，完整聊天／帳戶／期權／PWA 隨 S10 接入；
  不將整個前端集中在 S04，也不為每節另建一套 app。
- [UI 參考](../superpowers/specs/2026-11-26-gabfin-ui-references.md) 初篩已完成，不重複搜尋；
  示範資料必須標明，G2 不阻塞 UI 建置。auth／行情已接通並驗證；長駐入口／遠端部署未交付。

## T021 — 前後端交接的 WU-9-ui 前端單位

- 任務卡：[docs/handover/ui-tasks/WU-9-ui.md](../handover/ui-tasks/WU-9-ui.md)
  （在 app worktree 內）。狀態：`ready-for-ui`，base commit `cd59fca1`。
- 範圍：圖表指標疊圖、宏觀面板、來源能力標示，全部在 `apps/desk-web/src/**`。
- 前端不可改 `services/**`、`schemas/**`、`generated.ts`；需要新欄位就登記在
  HANDOVER 的 Backlog。
- 前端完成後後端做 diff 審查、整合、跑 pytest 與 Playwright（`npm.cmd run build`
  必須在 Playwright 之前）、commit。
- Part 2 剩餘 WU-4 Futu bid/ask 與 WU-5 order book：**BBO 暫緩**（使用者 2026-11-27 決定）。
- 後端已備妥：三個端點在生產路徑可用，e2e fixture 提供確定性分析平面，
  `tests/e2e/analysis.spec.ts` 6 項斷言全過。任務卡含錯誤形狀對照表與已知限制。

## T020 — G2 行情權益／provider channel 證據

- [G2 票](../tickets/s03-stream/issues/03-feed-evidence-g2.md) 未完成；實際證據、
  解除路線與成本候選由 [feed register](../audit/feed-entitlements.md) 擁有。
- 不因 closed-market 舊價、quote login 或 quota 放行自動入場。
- 舊 Windows 間歇性問題及新發現的 shadow 假期 fixture 問題由 [issues](issues.md) 分別追蹤。
- 保留原檔及證據；不購買、不交易、不 push/deploy，不隨意重啟 OpenD。

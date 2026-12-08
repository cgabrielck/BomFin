# App 設定與功能驗收：審查與修訂版計劃

日期：2026-12-04
狀態：使用者已明確授權完成三批與本機設定，現正實作及驗收。下文審查描述保留 2026-12-04 初稿核對當時的事實；最新進度與現場阻擋由 [execution](../../memory/execution.md) 及 [功能矩陣](../../audit/v1-feature-matrix.md) 擁有，不能將歷史「未開工」描述視為目前狀態。
主計畫：[2026-12-04-app-setup-brief.md](2026-12-04-app-setup-brief.md)。本文件是其技術審閱與候選工作單位附件，兩者不競爭需求或批准權威。
需求權威：[系統設計 §2 U01–U25](../specs/2026-11-25-gabfin-system-design.md#2-使用者確認需求-u)。
現態證據：[readiness 檢查](../../audit/2026-12-04-project-readiness.md)。

## 1. 審查結論

原 brief 的三批切分、分階段開放與「不以 fixture 代替實際驗收」的原則是對的，保留作為總體框架。

原 brief 是範圍與批次規劃；下列內容補成實作前需核對的工作單位：

1. **五項事實與現況不符或不足**（第 2 節）。其中兩項會讓第一批的驗收直接失敗。
2. **四項設計議題**（第 3 節），涉及憑證持有者、帳戶／執行狀態分離、動態訂閱與 Chat 權限。
3. 派工前仍須為選定工作單位補實際驗收指令、失敗情境及依賴；附件中的新測試路徑是待建立項目，不代表已存在或已執行。

保留單一 brief 與三批骨架。以下為候選工作單位，獲確認後依 [issue tracker](../../agents/issue-tracker.md) 建立本地票據；不因文件標記即視為可開工或已批准。

本輪採用 loader 收斂、唯讀帳戶發布、額外市值證據、控制連線判定及 U13 權限測試；另修正單一 view 互覆、訂閱子集判定、曝險比值、預算／任務依賴、第一批驗收縮減及未核實的歷史敘述。

## 2. 事實補充與核對（2026-12-04）

本輪用合成 `.env` 重跑 parser／paper config、以暫存 SQLite 重現無 executor 的 queued 控制；其餘為列明的 source 核對。沒有重跑整套應用測試、連線供應商，或輸出真實 `.env` 值。

### F1：分開處理 dotenv 語法拒絕與 paper 設定拒絕

原 brief 已記錄缺 APP_ENV 與 APCA_PAPER 大小寫；另確認有未使用的混合大小寫設定名稱 APCA_End_point。現有 parser 先驗證名稱語法，再依 allowlist 篩選。

| 合成條件 | load_environment | load_paper_config |
| --- | --- | --- |
| 混合大小寫鍵＋缺 APP_ENV＋非精確 true | 拒絕，無部分寫入 | 不可用 |
| 只移除混合大小寫鍵 | loaded | 仍拒絕 |
| 補齊 flags，但保留混合大小寫鍵 | 拒絕，無部分寫入 | 不可用 |
| 移除該鍵，補 APP_ENV=paper 與精確 APCA_PAPER=true | loaded | valid |

語法阻塞出自 `paper_preflight.py` 的 `[A-Z][A-Z0-9_]*`；另兩項由 `oms/alpaca.py` 的 load_paper_config 檢查。不能把 parser 的 loaded 當成 paper 設定已可用。

**處理**：刪除 `APCA_End_point`（`AlpacaPaperBroker` 已把 origin 釘死為 `https://paper-api.alpaca.markets`，此設定無讀取者且具誤導性）、新增 `APP_ENV=paper`、`APCA_PAPER` 改為小寫 `true`。

### F2：現有 loader 載不到 LLM／FRED，所以「明確載入模型設定」是實作工作

`paper_preflight.py:9` 的 `SUPPORTED` 只有 `APP_ENV`、`APCA_*`、`MASSIVE_*`。實測把 `LLM_MODEL` 放進檔案，`loaded_count` 不變，即被靜默跳過。

同時 `scripts/start-desk.ps1:18` 的正則只載入 `MASSIVE_*`、`LLM_*`、`FRED_API_KEY`，**不含 APCA／APP_ENV**。

結果是兩份互相不足的清單：一個載得到模型但載不到券商，另一個相反。

**處理**：合併為單一明確 allowlist loader，並列為第一張票（見 Task 1）。

### F3：目前有兩條啟動路徑，只有一條能啟執行器

- `scripts/start-desk.ps1` → `scripts/desk-server.py`。該檔的 `add_argument` 清單**沒有** `--mode` 與 `--executor-factory`。
- `python -m gabfin serve --mode paper --executor-factory module:fn` → `ops/launcher.py`，含 supervisor、wake 對帳、cooperative stop。

此處需要收斂入口：目前 -m gabfin serve 不自動載入 .env，PowerShell 使用自己的 parser，而 paper_preflight loader 也未接入 serve。若只換啟動命令而未處理設定傳遞，就會缺少必要憑證。

**處理**：Task 1 同時定義唯一入口與其餘旗標的對應關係。

### F4：`Position` 契約沒有每倉市值，`max_weight` 不是補欄位

`contracts/support.py:68-70` 的 `Position` 只有 `instrument_id` 與 `quantity`。`oms/alpaca.py:201` 用 `market_value` 累加總曝險後即丟棄。

研究 portfolio 角色需要 `max_weight`（`schemas/research/portfolio_input.json` 要求 `equity`、`evidence_id`、`position_count`、`max_weight` 皆為必要）。因此需要「每倉可信市值」的來源。

**處理**：不改 `Position` 契約（會波及 OMS、reconcile 與大量測試），改為在帳戶 capture 另存一份不可變的每倉市值證據，由研究 capture 以 `evidence_id` 引用。列為 Task 4。

### F5：沒有執行器 poll 時，控制回條不會自行到期

- `oms/bridge.py:37` 無資料時回 `source='executor_mailbox'`、`quality='unavailable'`。
- `AccountWorkspace.tsx:56` 只在 `source === 'not_configured'` 時禁用按鈕。
- `DeskBridge.command` 會把命令寫入 `desktop_queue` 並回 `status='queued'`；只有 `DeskBridge.poll` 會推進它，而 `poll` 只在 `oms/runtime.py:135,163` 由 runtime 呼叫。
- 合成時鐘前進 60 秒且不呼叫 poll，receipt 仍 queued；executor 回來後 poll 才會依既有 TTL 處理，不能描述成所有情況都永久 queued。

**處理**：Task 5 同時提供後端連線檢查、可終結的回條期限與 UI 禁用；不可只顯示「可能不完成」或只依 source／entry_ready 判斷控制連線。

### 順帶更正

`scripts/desk-server.py:342` 把 console 輸出的 `entitlement` 硬寫成 `'unverified'`，即使 license probe 已回報 realtime；同一檔的 host 版本 `market/host.py:81` 亦然。應改為輸出實測值，與「斷源明示原因」原則一致。列入 Task 6。

## 3. 已確認範圍與設計建議

### R1：完成全部 V1，分階段開放

**本次完成既定 V1 全部功能，不承諾固定日期。** 分階段開放的機制保留：每批通過實際驗收即可使用，不等待全部完成。

使用者已確認上述範圍及分階段方式；目前主 brief 沒有 12 月 8 日期限，刪除初稿對該期限的錯誤歸因。整體實作計畫仍待審閱接受。

### R2：唯讀帳戶要有獨立持有者，不寄生於 executor

`ops/launcher.py` 首行即宣告「API hosting never imports broker secrets」，因此原 brief 第 2 項「沒有 executor 也要顯示帳戶」必須先回答誰持有憑證。

**採用方向**：新增唯讀 account publisher，憑證只交予可信 reader 程序；API／Chat 不接收 APCA 秘密。它不建立 OMS、不持有 executor lease、不提交委託，但必須有自己的單一發布者識別與生命週期。

**必須修正**：現有 desktop_view 只有 id=1，DeskBridge.poll 亦會覆寫；唯讀 publisher 不得直接與 executor 寫同一筆。帳戶 observation 與 executor／controls state 分開存、分開來源／時間／freshness，再由 snapshot 顯式合成。只有 executor 能發布 paused、entry_ready、protection_authorized、OMS 委託／lot 及控制連線狀態；broker 外部持倉／委託另外呈現。

現有 capture_account 對未知 instrument 的任何持倉／委託整筆拒絕；唯讀 reader 必須保留 broker symbol 與 unmapped 狀態，不能因此隱藏整個帳戶。交易對帳仍要求完整映射並拒絕新增，不能為 UI 放寬執行證據。

### R3：動態訂閱是模型改動，不是接線

- `market/supervisor.py` 建構時固定 self._keys；run_plan 核對 planner 的 accepted 與 schedule.subscribe 完全等於該集合，並非把 planner target 當 broker ACK。
- `market/coordinator.py:46-65` 的 `required_keys` 同樣在建構時固定。

因此「輸入任意 ticker 即取得即時行情」需要可增減、可釋放、受配額約束的訂閱管理。Task 11 移入第一批，作 Task 7 的必要依賴；未完成時可提前開放已驗收部分，第一批仍標未完成。

run_plan.accepted 是 planner 接受的目標，不是 broker ACK；不能只改成 requested 子集。保留本世代安裝目標與確認訂閱集合的精確核對，區分 desired／admitted／installed／fresh 狀態及版本；缺必要 key、未 ACK 或未取得新鮮快照不得宣稱就緒。

Massive adapter 是 single-use，unsubscribe 會關閉整條連線。第一個方案可由唯一 owner 有界停止、驗證 release、依新世代重建 adapter 及 coordinator／gateway／註冊集合，再完成 recovery／freshness；不必先承諾原地熱增減。交易保護／持倉訂閱不可被 UI 或研究請求踢出，舊世代事件不得使新世代就緒。

### R4：Chat 依已確認 U13 實作，權限變更另驗收

現況 `api/capabilities.py:3` 的 CHAT ceiling 只有 `READ_ACCOUNT`、`RESOLVE_SYMBOLS`、`READ_REPORT`；`api/desk.py` 的 `ChatInput.tool` 也只允許這三項，回應是一段固定字串。

依 U13 擴張至「查帳戶、分析股票清單、啟動研究、產生交易方案」，同時**仍然禁止**下單、取消、啟停交易、改風控。

這是權限變更，不是文案對齊，因此需要：

- `api/capabilities.py` 的 `CEILINGS[Role.CHAT]` 加入 `START_RESEARCH`、`DRAFT_TRADE_PLAN`；
- `tests/gabfin/security/test_boundaries.py` 既有的禁止集合**保持不變**（`SUBMIT_ORDER`、`CANCEL_ORDER`、`START_WORKER`、`PAUSE_WORKER`、`RESUME_WORKER`、`WRITE_POLICY`、`APPROVE_PROPOSAL`、`EMIT_STRATEGY_INTENT` 仍須被拒）；
- 不能只改 CEILINGS：目前 /v1/chat 由 owner session 通過 guard；內部工具須從可信 session 綁定受限 chat principal，逐次核對 scope／owner／資源，拒絕模型或 body 指定 actor／role／scope。測試真正的 HTTP／工具執行路徑，而非只測 enum 集合。
- 同步 ChatInput、server tool registry、自然語言模型流程與 ChatDrawer；以「分析這份清單／啟動研究」驗收，不能只新增手動選單。產生方案不等於產生 StrategyIntent，也不能經其他研究 job 間接送到 executor。

**保留風險**：`START_RESEARCH` 會消耗模型預算。Chat 觸發的研究必須受既有月預算與佇列上限約束，並在 UI 明示是由聊天發起。

## 4. 修訂後交付計劃

保留 Task ID 便於對照初稿，並按下列依賴實作；新測試／介面均屬規劃。Task 14 是範圍說明，不是本輪實作票。Batch 1 的預算基礎先由 Task 10a 交付，動態訂閱 Task 11 亦屬 Batch 1。

### Batch 1：日常可用（登入、帳戶、行情、研究）

#### Task 1：統一啟動與設定

- **Files**：Modify `services/gabfin/ops/{paper_preflight,launcher}.py`、`scripts/start-desk.ps1`、`services/gabfin/__main__.py`、`.env.example`；Create `tests/gabfin/ops/test_env_loader.py`（或併入既有 `tests/gabfin/execution/test_paper_preflight.py`）。
- **Interface**：保留明確、列舉的設定 allowlist／原子解析與 process 優先；支援實際用到的 APP_ENV、兩項 APCA key、APCA_PAPER、Massive／LLM 設定與 FRED_API_KEY，不用任意前綴擴權。解析與各服務必填／值驗證分開；未知但合法名稱忽略，非法格式原子拒絕。
- **RED 測試**：
  - 含小寫鍵名（如 `APCA_End_point`）→ 拋 `paper_environment_invalid`，且 `environ` 不被部分寫入。
  - 含 `LLM_MODEL=...` 與 `FRED_API_KEY=...` → 確實進入 `environ`，`loaded_count` 遞增。
  - 已存在的 process 環境值不被覆寫。
  - 錯誤訊息與 repr 不含任何值。
- **實作要點**：實作獲授權後修三個設定阻塞；PowerShell 只作 build／TLS／啟動包裝，日常 runtime 收斂至 -m gabfin serve；保留或明確映射 market-instrument、learning-account／learning-oms、origin 等現有參數。可信 bootstrap 與服務程序分工，解析一次並依程序提供所需設定，API 子程序不繼承 APCA 憑證；不能只是讓現有 API host 把所有秘密載入 os.environ。離線／單純 doctor 不因缺外部憑證而不能工作。
- **驗收**：
  - `pytest tests/gabfin/execution/test_paper_preflight.py -q` 全通過。
  - `python -c` 以真實 `.env` 呼叫 loader，回 `status=loaded`，且輸出不含任何值。
  - doctor 仍只讀健康報告，不作設定 loader 驗收或隱式讀秘密；用啟動入口整合測試核對各子程序所收到的設定名稱與紙上模式，不輸出值。
- **Blocked by**：無。

#### Task 2：真實 paper 帳戶（唯讀）

- **Files**：Create `services/gabfin/ops/account_publisher.py`；Modify `services/gabfin/oms/bridge.py`（新增唯讀寫入方法）、`scripts/desk-server.py`、`services/gabfin/__main__.py`；Create `tests/gabfin/ops/test_account_publisher.py`。
- **Interface**：可信唯讀 reader／publisher 產生 immutable broker observation，含 account／capture ID、來源、來源時間／取得時間、持倉／open orders、mapping／完整度；broker 觀察與 executor 狀態分開存。DeskBridge.snapshot 明確合成，不用 source 字串代替 controls readiness。
- **紅線**：對 publisher 暴露的 reader 只有讀取能力，無 submit／cancel；不得建立 OMSEngine 或取得 executor lease，APCA 憑證只在可信 reader 程序建構。服務啟停與單一 publisher 身份須有界，不能讓同帳戶的舊 publisher 覆蓋新觀察。
- **RED 測試**：
  - broker 僅實作 `capture_account` 時可成功發布。
  - 帳戶 id 不符 → 拒絕新觀察並標 mismatch；不得繼續把上一份成功資料標 fresh。
  - 帳戶觀察過期與 executor heartbeat 分別判斷；唯讀 publisher 永不寫入 execution readiness。
  - broker 拋例外 → view 標記不可用且不洩漏例外訊息或憑證。
  - broker 有未映射的外部部位／委託 → 顯示其原始 symbol、數量／估值與 unmapped；交易對帳仍拒絕入場。publisher／executor 交錯發布、重啟及時間倒退不會互覆或恢復舊 readiness。
- **驗收**：目標測試 `.venv/Scripts/python.exe -m pytest tests/gabfin/ops/test_account_publisher.py tests/gabfin/execution/test_desk_bridge.py -q`。登入後 /v1/account 與 UI 能核對同一 capture 的資金／broker 持倉／外部委託及各自時間，executor 狀態不被覆蓋；不重設、不清倉。
- **Blocked by**：Task 1。

#### Task 3：修復研究 production composition

- **Files**：Modify `services/gabfin/research/{directory_capture,capture,nodes,jobs,tools}.py`、`scripts/desk-server.py`、必要 research schemas／UI transport；Create `tests/gabfin/research/test_directory_capture_production.py`。若改 canonical 指標 coverage，另同步 schemas／codegen 與契約測試。
- **兩項缺陷**（已於 readiness 重現）：
  1. `directory_capture.py:34` 只向 `SnapshotCapture` 傳 `bars`，account／limits 為 null，導致 portfolio 角色驗證失敗，整個「全流程」任務變 failed。
  2. `directory_capture.py:30` 只在 `not bars` 時補歷史，既有舊 tape 不刷新且無過期標記。
- **Interface**：capture 注入可信 calendar／account／limits／quote／observations 與 history，依交易日曆補最近 finalized session；使用統一 tape 位置與動態 resolver。維持 callable／snapshot immutable 語意；回報角色成功／缺口及一致 job 狀態，不讓 portfolio 缺資料抹掉其他角色報告。帳戶各部位估值與 evidence 由 Task 4 供應。
- **指標必交付**：現有 Massive unknown coverage 使 indicators 為空；須定義可保留 vendor provenance 的研究指標語意並接現有純計算引擎。不能冒稱 SIP、放行任意 unknown，或只把 indicators_unavailable 留在報告就算本項成功。quote／FRED observations／候選來源亦須實際注入，不只補 account／limits。
- **RED 測試**：
  - 舊 tape → 增量 refresh；補齊成功後不可仍標過期，失敗／不足則保留缺口與原因，歷史修訂衝突不被靜默覆寫。
  - 無帳戶來源 → portfolio 角色收到明確缺口，市場研究（discovery／technical）仍完成，任務不整體失敗。
  - 有帳戶來源 → `max_weight` 由可信每倉市值計算（見 Task 4），不得編造。
  - 週末與假日不被誤判為「缺一個交易日」。
  - 已配置的 quote／宏觀／候選 evidence 能進凍結快照，無未來資訊；空帳戶與未知估值不同處理，partial 仍可供 UI 讀取；指標有數值與可信來源。
- **驗收**：目標 pytest 新 production capture 測試與既有 test_research_service／test_research_capture；前端 build→research-flow E2E。實際 build_research→DirectoryCapture→模型→audit→UI 成功；缺資料／失敗案例另驗，不能只取得缺口說明便宣稱完整研究驗收。
- **Blocked by**：Task 1、Task 2、Task 4；真實模型驗收另需 Task 10a。

#### Task 4：每倉市值證據

- **Files**：Create `services/gabfin/oms/position_value.py`；Modify `services/gabfin/oms/alpaca.py`（capture 時保留每倉市值）、`services/gabfin/oms/account.py`；Create `tests/gabfin/execution/test_position_value.py`。
- **Interface**：`PositionValue(account_id, instrument_symbol, quantity, market_value, as_of, evidence_id)`；`account_positions(capture) -> tuple[PositionValue, ...]`；`max_weight(positions, equity) -> Decimal | None`。
- **RED 測試**：完整多倉時 max_weight=max(abs(market_value))/positive equity；已確認完整空倉才回 0。缺估值、非有限數、equity<=0 或來源／時間不可信回 None＋原因；短倉取絕對值。有效市值超過 equity 時保留 >1 的精確比例並標超限，不能把超限藏成未知。例：150／100 應為 1.5。
- **完整度**：同 account／capture 身份、估值時間及幣別，並與 gross exposure／持倉集合核對；不能把漏掉未知部位的清單當成完整帳戶。Position 契約維持不變，額外估值證據須跨重啟可追溯。
- **驗收**：`pytest tests/gabfin/execution/test_position_value.py tests/gabfin/execution/test_account.py -q` 全通過，`Position` 契約不變。
- **Blocked by**：無。

#### Task 5：控制區在無執行器時的行為

- **Files**：Modify `apps/desk-web/src/features/portfolio/AccountWorkspace.tsx`、`services/gabfin/oms/bridge.py`（如需回傳 `pending_executor`）、`services/gabfin/api/desk.py`；Modify `tests/e2e/s10-desk.spec.ts`。
- **RED 測試**：以 executor 身份／heartbeat／可收件狀態判斷連線，無 executor 時 UI 禁用且 API 拒絕；排隊後 executor 故障則回條有明確 expires_at 與終態，不需等 executor 回來才結束。保持 request_id 冪等與不重播過期控制。
- **控制分離**：entry_ready=false 不代表所有 controls 都不可用；停止新入場期間仍按權限及既有保護規則處理 pause／cancel／減倉。唯讀帳戶 fresh 不得使 resume 可用；後端需同樣核對，不能只禁前端按鈕。
- **驗收**：Playwright 在無執行器的 desk 上驗證按鈕不可按、無 queued 卡住；有執行器時既有 S10 測試仍通過。
- **Blocked by**：Task 2（需真實 view 形狀）。

#### Task 6：來源與時效標籤一致性

- **Files**：Modify `scripts/desk-server.py`、`services/gabfin/market/host.py`；Modify `apps/desk-web/src/features/market/StockDetail.tsx`（如需）。
- **內容**：console、capabilities 與 UI 使用同一份有時間的 per-product 授權觀察；未訂閱 ticker 明示未訂閱。license active／無 permission_errors 不等於有新 quote、時段可交易或 entry_ready，禁止由診斷標籤升級執行權限。
- **RED 測試**：license 回 realtime 時輸出 realtime；probe 失敗時輸出原因碼。
- **驗收**：啟動 desk 觀察 console 與 `/v1/capabilities` 一致。
- **Blocked by**：Task 1。

#### Task 10a：第一批的模型預算與成本證據前置

- **內容**：重用既有 budget／reservation，補可信價格版本、provider usage 與費用／預留對帳；釐清短請求曾回報 18,322 input tokens 的差異。沒有價格時只允許具明確上限的已授權診斷額度，不能宣稱一般研究成本已受控。
- **驗收**：Task 3／7／8 透過同一 budget authority；限額／未知花費／並發預留／模型 timeout 後不重當零費用、重啟與價格版本切換有公開行為測試，UI 明示拒絕／延後。實作票需列出預算相關 pytest 路徑及受控真實請求證據。
- **Blocked by**：Task 1。

#### Task 11：動態訂閱（R3，第一批必要功能）

- **Files**：Modify `market/{supervisor,coordinator,subscriptions}.py`、Massive adapter／host factory、gateway／註冊身份路徑與必要 API／UI transport；不能只改 planner 的集合比較。
- **Interface**：唯一 owner 持有版本化 desired／admitted／installed／fresh 狀態、配額與引用需求；具體型別由實作票定義。更新可採 R3 的有界 cleanup→重建→ACK／recovery；目標與 ACK 精確核對，未知 accepted 不視為成功。
- **RED 測試**：新增／移除／超配額；保護／持倉需求不可被移除；部分 ACK 與未請求 key；舊世代晚到事件；失敗 cleanup 不建立第二 owner；新 coordinator／gateway 接受已註冊事件且不跨世代錯用快照。新增／移除後不得遺留永久 gap 或把缺資料標 fresh。
- **驗收**：聚焦既有 feed supervisor／coordinator／Massive runtime 測試與新增世代測試，build→候選／行情 E2E；非預設股票新增後真實收到 quote，來源／event_at／instrument 一致，移除及配額拒絕有證據。
- **Blocked by**：Task 1、Task 6。

#### Task 7：第一批實際入口整合驗收

- **內容**：AAPL 與另一個非預設標的均須從輸入→真實 quote→finalized history／指標→模型工具→持久 snapshot／audit→UI 通過；並驗真實 paper 帳戶、期權行情／鏈／研究路徑、來源標籤、斷源／恢復、重啟及 controls 不越權。期權歷史回放／交易不在此驗收。
- **門檻**：第二標的未訂閱、指標仍全空或期權仍為 fixture，只能記部分可用／阻擋原因，不可把第一批標完成。按功能保留提前開放與整批完成的差異。
- **驗收**：目標 pytest production capture／account publisher／feed 整合組合；`npm.cmd run typecheck`、`npm.cmd run build` 後執行 research-flow／candidates-ui／s10-desk E2E，再附真實 provider 與 UI 證據。新測試檔建立後才執行；fixture 與真實證據分列。
- **Blocked by**：Task 3、Task 5、Task 6、Task 10a、Task 11。

### Batch 2：主動發現、Chat 與首個股票 paper 閉環

#### Task 8：Chat 依 U13 擴張

- **Files**：Modify capabilities／desk router、可信 session/service-principal 邊界、ChatInput／tool registry／模型調度、ChatDrawer／transport；Modify security/test_boundaries.py；Create test_chat_u13.py。
- **RED 測試**：
  - `Role.CHAT` 持有 `START_RESEARCH`、`DRAFT_TRADE_PLAN` 時 `require_scope` 通過。
  - 既有的八項禁止能力**仍然**被拒（不得因擴張而放行）。
  - chat 路徑無法觸達 `/v1/controls` 與任何 executor。
  - `START_RESEARCH` 受月預算與佇列上限約束，超額時回明確拒絕。
- **驗收**：`pytest tests/gabfin/security tests/gabfin/test_chat_u13.py -q` 全通過；UI 明示研究由聊天發起。
- **Blocked by**：Task 3、Task 10a；不得等待整個主動發現排程才有預算防線。

#### Task 9：安裝已批准 ORB

- **內容**：沿用既有批准 artifact／數值，補 provider ingress、可信 calendar／budget／risk basis、registry 安裝、`orb_factory` 的零參數 factory、唯一 executor 與 DeskBridge。
- **前置條件清單**（全部成立才可 resume）：
  - approved policy 的策略／session／asset 限定為已批准 ORB；數值沿用。須通過 validate_policy 與可信 registry lookup，不可只改 JSON 的 status 或把自行算出的 digest 當 owner 批准。
  - governance registry 安裝 `strategy_artifact()` 對應的 config／module hash。
  - `RiskBasisStore` 已建立且日初／高水位有可信觀測。
  - 交易日曆覆蓋當前日期（`providers/exchange_calendar.py`）。
  - 股票 license realtime、quote 身份／時效／品質、finalized bars／完整 session／缺口、broker 帳戶與預留對帳及唯一 lease 均通過實際 ORB market/context 檢查；capabilities 無錯不是充分條件。程序重啟保持暫停，依既有 resume 語意核對證據。
- **驗收**：intent → 風控／預留 → broker → fill → 帳本／保護 全鏈；獨立 pause／resume／cancel；partial／UNKNOWN／重啟對帳。實際與 replay 證據分開記錄。
- **Blocked by**：Task 1、Task 5、Task 6、Task 10a、Task 11，以及既有 S11／paper acceptance 現場門檻。artifact 版本綁定仍依既有治理處理，不重問已定數值。

#### Task 10：主動來源與有預算的研究

- **內容**：候選自動匯入／更新、來源時間／TTL／去重、why-now、初篩／深研與優先序；核對供應商 usage 與月預算、超額顯示延後。
- **Blocked by**：Task 3、Task 10a；候選 scheduler 的預算基礎已在第一批建立，這裡補優先／廣泛初篩及深研分配。

### Batch 3：完成其餘 V1

#### Task 12：補齊股票策略與時段

- 以既有日線基線產生明確版本、接 producer／factory；覆蓋做空／借券／margin、PRE／REGULAR／POST、日內與數週持倉、跨日保護、相反意圖仲裁。新版本依 U10／U20 帶證據供 owner 批准。
- **Blocked by**：Task 9。

#### Task 13：AI 對照、可靠性與完整性

- 同資料／切分／成本下比較規則與 AI；保存 trials、樣本外與風險結果；完成私人遠端存取、Wiki／復盤／治理、通知、備份／恢復與操作文件；遠端 CI 與必要故障演練。
- **Blocked by**：Task 8、Task 10、Task 12。這是後續展開的里程碑，不是已可直接派工的單一大票；逐項補必要驗收指令及 U01–U25 證據。

#### Task 14：期權（保持獨立）

期權自動 paper 留在原 [期權計劃](2026-12-01-options-long-premium.md) 與其規格，不列為本次 V1 完成條件。期權行情／鏈／研究列入 Batch 1 實際驗收，通過後才標可用。

## 5. 驗收與紀錄規則

- 每批維護 U01–U25 功能矩陣（[v1-feature-matrix](../../audit/v1-feature-matrix.md)），區分已可用、待驗證、受 provider／批准阻擋。
- 每個 Task 的驗收指令與預期輸出必須寫進票據；不得以「測試通過」代替實際入口驗收。
- 交易、金額、權限、資料完整性變更保留 TDD 與一次聚焦獨立審查。
- 前端 build 先於 E2E。
- 長時間觀察與績效不能由一次啟動或 fixture 測試代替；既有 20 個交易日只是工程提案。

## 6. 限制與另案事項

1. **先前工具自報憑證曝光**：初稿作者聲稱曾把 `.env` 全文輸出到另一段對話。此為該工具自報，本輪未存取該對話核實；本輪只輸出設定名稱／boolean 與合成測試結果。若該紀錄確有秘密值，應依曝光的憑證輪替，不能把「已輪替」或「本輪又洩漏」寫成事實。
2. **期權交易條件另案**：期權交易級別與 unverified event calendar 的開倉限制，交原期權自動交易計畫處理，不列為 V1 股票 paper 或期權行情／鏈／研究的先決條件。本輪不對帳戶期權交易資格作完成聲明。
3. **驗證範圍**：這次是 source 核對與兩組離線重現，沒有跑新測試檔、沒有重新執行完整 pytest／E2E，也沒有呼叫 broker／模型／行情；既有完整測試數字仍由 readiness 報告擁有。

## 7. 本文件效力

主 brief 記錄本聊天的範圍與三批交付；本附件擁有初稿核對結果、設計約束與工作單位。使用者其後已明確授權完成並設定，無需重問整體計畫是否接受。需求以系統設計已確認的 U01–U25 為權威，既有批准數值由 paper acceptance 擁有；新增策略批准、可信模型價格與現場驗收仍須各自具備證據。最新實作／測試／限制以 execution 與功能矩陣為準。

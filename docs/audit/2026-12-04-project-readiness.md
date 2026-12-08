# GabFin 程式、工作流程與外部整合檢查 — 2026-12-04

## 範圍與結論

本次檢查目前工作樹的啟動、研究資料、模型、行情、桌面與 paper 接線，並重新執行測試。
這是現態自查，並非完整 diff 或獨立安全／交易審查。沒有修改應用邏輯、提交、部署或啟用交易。

- 基準：`11d663397d2d063403cd3c0f2e02ec4f0a5f33dd`，分支 `feat/research-harness-langgraph`。
- 在新增本報告前盤點：42 個 tracked 修改／刪除、181 個 untracked 檔案；既有內容保留。
- 判斷：模組已相當完整；主要阻塞在 production composition、資料新鮮度與實際驗收。
  下一個交付宜集中於「一檔股票由可信資料產生可讀、可追溯的研究報告」。

## 程式檢查：已重現缺陷

### P1：桌面預設「全部角色」會在 portfolio 階段失敗

- 入口：`apps/desk-web/src/features/research/ResearchCenter.tsx:65`，初始角色為 `null`。
- `services/gabfin/research/directory_capture.py:34` 只向 `SnapshotCapture` 傳入 bars。
  `scripts/desk-server.py:203` 的另一 capture 路徑也只傳 bars。
- 因此快照的 account／limits 為 null；`schemas/research/portfolio_input.json` 要求兩者為 object，
  account 並須包含 equity、evidence_id、position_count、max_weight。
- `services/gabfin/research/nodes.py` 的預設 graph 依序跑 discovery → technical → portfolio；
  portfolio 的輸入驗證例外會沿 `ResearchJobs` 成為失敗任務，並非完整的可讀部分報告。
- 重現：使用暫存真實 tape／ResearchStore／DirectoryCapture，注入可通過前兩角色的 fixture model；
  `ResearchService.run(snapshot)` 拋 `ValueError`，model 只收到 discovery、technical，留下兩筆 checks。
- 修復方向：按角色提供可信 sources／readiness；缺帳戶時仍能交付有明確缺口的市場研究。
  portfolio 需要的可信帳戶與 policy 應另行注入，不得編造帳戶數字或放寬身份隔離。

### P1：已有歷史快取後不會補新資料，也沒有歷史過期標記

- `services/gabfin/research/directory_capture.py:30` 只在 `not bars` 時呼叫 history.store。
- 重現：以既有測試 helper 寫入 source=massive、coverage=unknown 的 60 根合成日線，
  最後一根時間為 2026-11-29；以 2026-12-04T09:00Z 呼叫 capture。
  快照成功建立、history refresh 次數為 0，data_quality 沒有歷史過期標記。
- 資料仍攜帶原本 event_at，沒有偽造新的 K 線時間；問題是新快照沿用舊歷史且缺乏新鮮度判斷。
- 修復方向：以交易日曆判定應有的最近 finalized session，增量補資料；補缺失敗時明示過期／缺口，
  保留 immutable snapshot 與歷史修訂衝突檢查。不能用單純曆日差誤判週末及假日。

## 程式檢查：接線缺口及限制

| 項目 | 目前程式行為 | 對使用者的影響／下一步 |
|---|---|---|
| 研究 observations／quote／account／limits | production DirectoryCapture 沒有注入；有獨立 FRED plane 與 DeskBridge 也不會自動進快照 | LLM 目前無法從此入口取得完整宏觀、候選來源、當時報價及帳戶風險依據 |
| Massive 歷史指標 | history 儲存 unknown coverage；TapeBarSource 不允許冒稱 SIP，SnapshotCapture 因 unknown 不計算指標 | 屬既有保守規則；真實 Massive 研究仍會缺 indicators。需設計可保留 vendor provenance 的計算／品質語意，不可直接改標 SIP |
| 預設 analysis tape | `build_analysis` 未收到 tape 時裝 `_NoHistory`；DirectoryCapture 則可寫入 runtime/research-tape | 應統一可信資料位置與動態 instrument resolver，驗證研究匯入後桌面也能讀取相同資料 |
| 動態股票池與即時訂閱 | serve 啟動時由 instrument／market-instrument 建立固定 keys；directory.resolve 可增加研究標的 | 解析任意 ticker 成功不等於已取得其即時行情；按需訂閱仍需接到唯一 owner／配額管理 |
| 桌面 Chat | `services/gabfin/api/desk.py` 回固定說明與三種唯讀查詢；沒有呼叫 LLM | 現在是工具面板；尚未實現自然語言股票分析、研究啟動與方案整理等完整 U13 體驗 |
| 多模型／開發工具 | configured_service 只用 LLM_MODEL；角色有四種固定 allowlist | 多角色不等於多模型路由；安裝的 Codex skills／plugins 不會自動成為 GabFin runtime 工具 |
| 主動來源與排程 | CandidateStore、手動 bundle import 與 list-to-research 已有；主動機構／新聞／事件匯入及研究優先／月預算分配未完整交付 | 應在單標的研究驗收後，再交付具來源、first_seen、TTL、去重及限額的發現流程 |
| Paper runtime | ORB composition API 已有；實際 ingress、零參數 launcher factory、registry／basis 證據仍待 | 仍不能把已有 OMS／風控測試視為已部署交易系統 |
| 期權 | Task1–6 kernel 已有；6b 全量時點資料、事件核對、factory、RiskService／OMS 接線未完成 | 繼續研究／coverage；沒有真實策略回放績效或期權下單交付 |

## LLM API 檢查

- `.env` 的 LLM_BASE_URL／LLM_API_KEY／LLM_MODEL 存在；未顯示或保存秘密值。
  `scripts/start-desk.ps1` 會明確載入 Massive／LLM／FRED；直接執行 Python 入口仍需自行 export。
- 真實 production `OpenAICompatibleModel` 可取得 HTTP 200 與有效 JSON。
- 以合成空資料快照驗證真實 technical 角色：模型第一輪提出三項唯讀工具呼叫，
  第二輪回報缺資料；production schema、Harness 與 ResearchStore 持久 audit 均成功。
  兩次 HTTP 使用量分別為 706／57、798／269 input／output tokens，約 10.22 秒。
- 先前一次將遠端呼叫人為限制為一次的 probe，因模型需要工具回合而 invalid；放寬至最多三次後實際兩次完成。
  這是診斷限制，不是模型或應用缺陷；沒有因此改動 production budget。
- 最初極短 JSON 連線 probe 的供應商 usage 回報 18,322 input／9 output tokens；其他請求為 708、706、798 input。
  尚未解釋差異，亦未核對帳單／價格；不能據此宣稱月成本受控。
- 本輪合共四次 LLM HTTP 呼叫，供應商回報合計 20,534 input／392 output tokens；未量得實際貨幣費用。
- 通過範圍為連線、工具協議、單一角色與缺資料處理；不是實際行情研究品質、全部角色或桌面真實模型驗收。

## 輸入來源檢查

- FRED：真實 DGS10 讀取 HTTP 200，取得 observations。尚未驗證其經 production capture 進入研究證據。
- Massive：production `/my-license` parser 回 active，stocks／options realtime 授權判斷皆 true；AAPL reference 成功。
- 在確認本機沒有 desk／market host 程序後，使用獨立短期 Q.AAPL 診斷：連線、訂閱 ACK 成功，
  20 秒觀察窗取得一筆有效 quote，event_at=2026-12-04T10:00:19.485Z，收到時約晚 2.31 秒，socket 已關閉。
- 此為單股票單筆證據；未驗混合雙資產串流、長時間 freshness／gap／重連、交易時效條件或桌面端到端。
  不因 license active 或 subscription ACK 即宣稱交易行情就緒。

## 工作流程檢查

- 本地 Python 與前端已可驗證，但 OMS／risk／ops／Wiki 等大量工作仍在未提交工作樹；CI workflow 也尚為 untracked。
  下一輪宜按可驗收切片整理提交／聚焦審查，保留混合修改，不做整庫直接 stage。
- 缺 production 接線的測試應從實際 `build_research`／DirectoryCapture／預設全部角色入口開始，
  而非只替測試另外注入完整 account、limits 或已知 coverage。
- 記憶與 routing 文件有舊狀態：`architecture.md` 的 module inventory 指向 legacy 範圍，
  execution 尾部保留舊 WU-9 next action，issue-tracker 還指向 Desktop 外層路徑；應另行小範圍整理。
  本報告沒有重寫歷史紀錄或既有批准。
- 本次 `doctor --runtime runtime` 回 unavailable／entry_allowed=false，heartbeat 過期且 executor／reconciliation 缺報告；
  未發現本機長駐 desk／market host。這說明當次沒有可驗收執行服務，不作程式故障判定。
- 有效設定來源中未發現 APCA_API_KEY_ID／APCA_API_SECRET_KEY／APP_ENV／APCA_PAPER；
  `config/paper-policy.json` 仍 draft，策略／session allowlists 為空。既有數值批准不等於 registry 安裝完成。

## 本次驗證

| 檢查 | 實際結果 | 界線 |
|---|---|---|
| `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q` | 2,315 passed，143.99 秒 | 本地單元／整合，含 fixture；不是 broker 或策略績效 |
| `npm.cmd run typecheck` | exit 0 | TypeScript／契約生成 |
| `npm.cmd run build` | exit 0 | 重新產生 dist；沒有啟動或重啟服務 |
| `npx.cmd playwright test tests/e2e/research-ui.spec.ts tests/e2e/candidates-ui.spec.ts tests/e2e/s10-desk.spec.ts` | 18 passed，2.5 分鐘 | Edge／TLS fixture；未跑本次全套瀏覽器測試 |
| 上述兩個缺陷的暫存資料重現 | 均重現 | 尚未修復、沒有新增永久 regression tests |
| 外部供應商 | LLM／FRED／Massive 如上述 | 沒有呼叫 broker、發通知、購買或部署 |

## 建議下一步與驗收順序

1. **先修研究 production composition。** 解決上述兩項 P1、按角色注入來源及缺資料處理，
   加上真實入口的回歸保護；驗收一檔股票由 resolve → 最新 finalized history → snapshot → LLM／tools → audit → 桌面報告。
   斷源時須顯示實際缺口；先核對 token usage 與供應商帳單，再擴大研究量。
2. **接通動態行情與一個主動來源。** 使用既有 sole owner、訂閱 quota、來源時間與 TTL，
   證明新增 ticker 確實收到行情，以及候選可追溯地進入研究；此後再擴展來源數量與 Chat 能力。
3. **完成既定 ORB paper 現場組裝與驗收。** 沿用已批准規則／數值，補 provider ingress、可信 calendar／budget／basis、
   factory、registry、paper 憑證與對帳證據，再按既有 runbook 觀察 partial／UNKNOWN／重啟／暫停；不直接切真倉。
4. **續做期權資料與策略實證。** 完成 6b coverage、核對事件與歷史可見時間、成本後回放，
   然後處理預設拒絕 factory 及獨立的風控／OMS 計畫。

以上是依本輪證據提出的交付建議，並非已批准的新實作計畫或已完成項目。

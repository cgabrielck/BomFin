# Pending tasks

## S06 — 結果鍵接線完成，快取讀取尚待設計（2026-11-28）

- D1 結果鍵版本接線與整合驗證已完成；結果及限制由 [架構補充第 11 節](../superpowers/specs/2026-11-28-s06-s07-architecture-addendum.md#11-验证状态) 擁有。
- 未來若實作快取讀取，需先定義呼叫前查找鍵與模型 alias 失效規則；工具語意變更須更新 `SnapshotTools.VERSION`。

## S07 — 日線回測研究實作與選型完成，G7 仍不放行（2026-11-28）

- 日線 kernel、offline runner、三個 baseline、manifest 驗證、holdout 審計與 Nautilus/LEAN 選型已實作；證據及剩餘界線由架構補充 §12–14 與 `docs/audit/engine-bakeoff.md` 擁有。
- 最後聚焦獨立審查發現兩項 Important：正式區間忽略 embargo、官方切分僅一個 walk-forward fold。已 RED→GREEN 修正；其餘三項 Minor 列為延後，不阻擋日線研究交付。
- 程式提交 `e930b20`；最新完整驗證 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1640 passed（65.04 秒）；experiments 104 passed；lint 與 staged whitespace 檢查通過。S07 有限範圍審查完成，LEAN 未實跑、盤中／extended-hours／margin／locate／dividends 缺失；不代表策略獲利證明或 paper/live/G7 核准。未 push。

- 修正後加強公開 runner 的多 fold 驗證，並拒絕 embargo 導致不足兩根 bar 的 validation／holdout。舊真實報告採修正前切分，僅作歷史管線證據；不得當作新版 runner 的真實多 fold 驗收，不重開已消耗 final。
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

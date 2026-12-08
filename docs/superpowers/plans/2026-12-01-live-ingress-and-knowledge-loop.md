# Live Ingress and Knowledge Loop Implementation Plan

> **For agentic workers:** Use executing-plans inline. 使用者已於 2026-12-01 回覆 do it；沿用原混合工作樹，不自動派 subagent、不 stage／commit。

**Goal:** 三個 session 完成股票及期權資料整合與既有研究框架下的 Wiki 學習。
**Architecture:** 重用 Massive client／market owner／tape 與 LangGraph／Harness。Wiki 為獨立投影，交易 authority 不變。
**Tech Stack:** Python、Pydantic、SQLite、LangGraph、React，優先不新增依賴。
**Spec:** ../specs/2026-12-01-massive-provider-catalog.md；../specs/2026-12-01-trade-knowledge-wiki.md。

## Global Constraints

- 工作基準 11d663397d2d063403cd3c0f2e02ec4f0a5f33dd，feat/research-harness-langgraph；保留原修改。
- Session 1 全離線，不讀 .env 值、不網絡、不啟用 broker。
- 正確期權 WS 為 Q.O:...／T.O:...；共用參數池每合約每頻道計數。
- 自查不冒充獨立審查；未授權不派 subagent；現場證據另驗。

## Review Focus

- 舊單股票權益 caller 與 options-only Key 相容：Task 2 驗不授予 stocks。
- 503 等待期間不占產品 semaphore：Task 3 驗重試與釋放。
- 混合產品请求兩池取得順序：Task 3 並行測試。
- cutoff 之前卻引用之後修訂的 OMS 累積列：Task 4 排除晚 audit 批次。
- 研究角色硬編碼與模型 schema 不一致：Task 7 驗真 service→model fixture→audit。

## Session 1：離線地基

### Task 1: Provider catalog

Files: Create config/providers/massive/catalog.json、catalog.sha256；services/gabfin/providers/massive/catalog.py；tests/gabfin/test_massive_catalog.py。
Interface: load_catalog(path: Path) -> MassiveCatalog；check_source(catalog, source: Path) -> bool。SHA 文件校驗 catalog bytes；catalog 內 source_sha256 校驗來源 bytes，runtime 不讀整份 MD。
- [x] 先測有效頻道／來源變更／JSON 篡改拒絕，觀察 RED。
- [x] 實作 strict schema 與載入／同步檢查，人工核對端點與來源行號。
- [x] 執行 `.venv/Scripts/python.exe -m pytest tests/gabfin/test_massive_catalog.py -q`，預期全通過。

### Task 2: 雙資產授權

Files: Modify providers/massive/license.py；Test tests/gabfin/test_massive_license.py。
Interface: LicenseObservation.product_realtime(product, now)、options_realtime(now)；LicenseCache.entitlements(product='stocks')，保留原 caller。
- [x] stocks-only、options-only、雙產品、期限／未知／非有限流量測試先 RED。
- [x] 實作產品隔離與 FeedCapabilities 雙資產；不從 options entitlement 推定股票資格。
- [x] `.venv/Scripts/python.exe -m pytest tests/gabfin/test_massive_license.py -q` 全通過。

### Task 3: REST 產品併發與暫時故障

Files: Modify providers/massive/rest.py；Create providers/massive/limits.py；Test tests/gabfin/test_massive_rest_limits.py。
Interface: get(path, *, products=None)；Response 新增預設 headers；client 注入 sleeper，最多三次 503 嘗試。既有 callers 依已知端點／ticker 自動分類，未知路徑保守兩池。
- [x] 先測每類 10、混合占兩池、exception 釋放、Retry-After、429 不重試、每嘗試 QPM 計數 RED。
- [x] 加共享 bounded semaphore 與 retry policy，等待時不持有產品槽位；headers 不輸出秘密。
- [x] `.venv/Scripts/python.exe -m pytest tests/gabfin/test_massive_rest.py tests/gabfin/test_massive_rest_limits.py -q` 全通過。

### Task 4: Outcome 投影

Files: Create services/gabfin/research/outcomes.py；tests/gabfin/test_trade_outcomes.py。
Interface: extract_outcomes(path: Path, *, account_id: str, as_of: datetime) -> tuple[TradeOutcome, ...]，唯讀 snapshot，Decimal gross P&L，net 為 null。
- [x] 真 SQLite 入場／部分退出／short／UNKNOWN／缺均價／cutoff／不存在庫測試 RED。
- [x] 實作有界投影與來源 digest／audit references；不把 ORM／可變列當 immutable evidence。
- [x] `.venv/Scripts/python.exe -m pytest tests/gabfin/test_trade_outcomes.py -q` 全通過。

## Session 2：股票與期權接線

### Task 5: 單一 market owner 與配額

Files: registry.py、market/subscriptions.py、providers/massive/{adapter,ws,config,license}.py；對應 test_massive_*／test_subscriptions.py。
- [x] fixture 先驗同 expiry 多合約每頻道各一參數、不同產品權益、重連與 ACK timeout；RED→GREEN。
- [x] profile 使用共用 quota pool，修正 planner 既有 underlying／expiry 計價；本機上限與權益上限取 min。
- [x] 單 owner 分派股票及期權 canonical events，回放驗 gap／overflow／保護優先；不得開第二條 WS 搶 Key。

### Task 6: 快取、tape、桌面

Files: providers/massive/{options,history,reference,rest}.py、scripts/desk-server.py、market/host.py、現有 options API／workspace；tests/gabfin/test_massive_*、tests/e2e/s10-desk.spec.ts。
- [x] 先測 chain filter／TTL／partial、具體合約選擇、gzip 解壓上限、期權 tape、桌面 unavailable，RED→GREEN。
- [x] 實作獨立 source/filter/time 快取鍵、有限確定性選擇、共同 client；沿既有桌面接入。
- [x] pytest affected suite；`npm.cmd run typecheck`、`npm.cmd run build` 後 Playwright。
- [ ] 有界現場驗證另記權益／ACK／實際事件，不重啟不明現場程序。離線實作不以 Key 為 blocker（獨立現場階段，尚未執行）。

## Session 3：Wiki 與研究閉環

### Task 7: 版本庫、凍結檢索及復盤

Files: research/wiki.py、research/{capture,tools,roles,nodes,model,jobs,service}.py；config/agents/postmortem.yaml；schemas/research/postmortem_*；research/prompts/postmortem/*；對應 test_research_*。
- [x] 先測 immutable version／hash／owner／cutoff／有界索引／數字捏造拒絕，RED→GREEN。
- [x] outcome 轉已註冊 EvidenceItem，Wiki 檢索凍結至 snapshot；新增可選 postmortem graph，原三角色圖維持。
- [x] 驗真 service→注入 model→Harness→SQLite audit→wiki sink，崩潰重試冪等；無真 LLM 成本。

### Task 8: 治理及交付

Files: research/wiki.py、experiments/governance.py／既有 proposals API（僅必要相容修改）；tests/gabfin/integration/test_knowledge_loop.py；受影響 memory。
- [x] 假說草稿→owner 提交→experiment evidence→既有批准／部署關卡，先測無批准／不支援 intraday 拒絕。
- [x] 全 Python 回歸與必要 UI 回歸、自查；Python 2195 passed，Playwright 分批80項通過。獨立審查依使用者要求延後；真實行情／LLM／paper 未驗。
- [x] 更新 execution／tasks，只記結果與指向，不重複規格。

## 執行紀錄

- 2026-12-01 Session 1–3 離線實作與交付驗證完成（限制見下列裁定）；使用者要求獨立審查延後，不派 reviewer、不 stage／commit。最終驗證由 execution 擁有。
- Ruling：ORB claim 表沒有可信 available_at，risk basis 表只有可變現值；本輪保留 `orb_basis_not_attached`，不以跨庫當前值拼出歷史根因。Wiki 已可保存 OMS 結果與限制；完整 ORB 原因分類待來源具備不可變時間證據。這是已知功能限制，不視為已交付跨庫證據。
- 驗收補強：`tests/gabfin/integration/test_knowledge_loop.py` 驗真 OMS→LearningBinding→LangGraph／Harness→持久 Wiki／重啟冪等，OMS bytes 不變；Wiki sink failure／hash 損壞／SQLite 禁覆寫／凍結檢索以真 SQLite 驗證。82 項集中測試通過，最終全庫及 UI 數字由 execution 擁有。
- Ruling：混合行情由既有 `desk-server.py --market-instrument` 路徑提供；舊 standalone 單股票 CLI 保持相容。兩個入口不可同時使用同一 Key；單 owner 是單一啟動組裝內的保證，沒有跨程序 Key 鎖。

- Session 1 Task 1–4 已實作，測試與最終狀態由 docs/memory/execution.md 擁有。catalog 為人工審核索引，不生成不可靠 Markdown parser；runtime 只讀 JSON。觀測 limits 已有 effective_limits，host／WS 套用歸 Task 5。
- Outcome v1 限 OMS 批次唯讀投影，ORB／risk basis 跨庫 join 延至 Task 7，以明示 orb_basis_not_attached 避免把非原子當作原子 snapshot。此範圍不足以分類完整策略根因。
- 執行採原工作樹，無 stage／commit；作者自查，未獨立 reviewer。產品 semaphore 限單一 shared client，不宣稱跨裝置限流。

- 2026-12-01：規格與計劃已落檔，Session 1 開始。自查修正先前敘述：方案三 1500 QPM，1000 只是本機保守預設；期權 WS 前綴為 Q.O:；不能以權益未現場確認阻止離線 Session 2。既有 rest.py 及 license.py 有未提交修改，採原位小步編輯，無提交。

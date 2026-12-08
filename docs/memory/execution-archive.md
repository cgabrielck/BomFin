# Execution log archive (2026-11-27 to 2026-11-29)

Earlier execution checkpoints, kept out of `execution.md` so that file stays
close to its size guideline. The per-session evidence for these entries lives
under `docs/superpowers/logs/`; this archive is the index of what happened and
where the detail lives.

- 2026-11-30 晚間 ORB 續作，base `11d6633` 原混合工作樹：RED→GREEN 新增 `strategies/{orb_data,orb_context,orb_factory}.py` 與 `ops/paper_preflight.py`；可信 canonical market 證據／權益 lookup／完整 finalized bars、精確持久對帳＋flat account、artifact/config/module hash 與 owner/bounds/lease/paused resume 接通。ORB broker cancel/reject/UNKNOWN claim retention 已驗；歷史 fully-closed lots 不阻下一日、舊 account basis 不可 resume、持倉對帳不符仍記可信 equity loss 三項 RED→GREEN。全庫 2127 passed／130.93s（最後 preflight／loss-mismatch 修正前）；最終 execution/risk/strategies/fault 445 passed／42.07s。ReadLints 0、diff check 0；`.env` ignored 已核，不讀秘密／不網絡／不啟用／不提交／無獨立 reviewer。T3 組裝 API 已有，現場 provider ingress／零參數 launcher factory／registry／歷史基準證據與 T4 recorded replay／觀察仍待，細節由 ORB plan 擁有。

- 2026-11-30 08:41 ORB 續作：RED→GREEN 新增 `risk/basis.py`（SQLite 原子持久日初／高水位、單調 observation、owner resume、虧損鎖／跨日缺基準拒絕、配置釘選），原入場 reader `OMSEngine.entry_context` 與 `PaperRuntime.bind_orb_exits`；producer 可選 bind 持久基準，缺失／halt 不消耗 claim。真 RiskService→OMS 驗 0.25% risk／1x／整股、保守 reject／partial restart claim、原批次 target reduce-only。全庫 2085 passed／125.63s（最後 producer 基準 gate 前）；最終 affected pipeline/binding/risk/strategies 123 passed／1.77s。ReadLints 0。未讀秘密／外部 broker 呼叫／啟用／提交；T3 authoritative adapters/factory/registry、現場基準證據與正式 paper 觀察仍未完成，不標全計劃完成；未獨立審查。初始化與日初補證只供可信 operator，未從現值自建歷史高水位。

- 2026-11-30 08:36 續作，base `11d6633`／原混合 working tree，不 stage/commit。沿既有批准 ORB 計劃新增 ORBExitSignal：限定原 instrument／long／strategy／policy／stop，從注入原入場 authorization 與可信 full-day calendar 決定 target/time exit；缺 context、異版本、半日市／錯日拒絕，不影響既有 stop path。9 tests 先 ImportError RED，再 GREEN；affected strategies/runtime/exit/risk 122 passed／4.52s。未安裝實際 readers/factory、未讀 `.env` 值、未網絡／broker 呼叫或交易。核對 RiskService 已整股 sizing，不重造；後續整合、高水位持久化、資料 adapters、秘密不輸出的 preflight 與驗收順序由 ORB plan 擁有。未獨立審查。

- 2026-11-30 紙上啟用續作：使用者選本機自行設憑證並批准具體 SPY ORB 設計；規則與進度由 `2026-11-30-spy-orb-paper-plan.md` 擁有。RED→GREEN 新增 `strategies/{orb,orb_state,orb_producer}.py`（18 tests），含 DST/half-day/缺 bars/quote gates、canonical intent/context、跨實例原子每日 claim。保守裁定 claim 後 reject/cancel/crash 不釋放，可能跳過當日機會以避免雙入場。`config/spy-orb-paper.json` 記批准參數。
  `PaperRuntime.protect` optional trusted exit_signal 只有 stop gate 已證 quote 可用且無 stop 時才評估 target/session_exit，再走既有批次 reduce-only path。先 RED 無非-stop 退出，後 GREEN；真 OMS 四案例含 duplicate/missing/stale quote。完整 Python 2059 passed／121.17s（退出 seam 前）；最終受影響 strategy/runtime/exit suite 31 passed／2.56s，git diff check 0。新策略 lint 無錯誤。無 broker 呼叫／啟用／提交；factory、authoritative producers、整股 sizing、ORB exit callback、registry/風險高水位持久化仍待。未派獨立 reviewer。

- 2026-11-30 使用者要求啟用交易／完成 S12，明確批准 paper 數值提案。批准內容由 paper-acceptance runbook 擁有；新增 `config/paper-policy.json` 數值但保持 draft（策略/session 無已選 artifact、registry 未批准）。以真 PolicyVersion/validate_policy 驗 schema 正確且 activation 拒絕，沒有生成假批准 hash。只檢查程序 env 存在性：APP_ENV/APCA_PAPER/APCA_API_KEY_ID/APCA_API_SECRET_KEY/MASSIVE_API_KEY 均不存在；project 僅 `.env.example`，未讀出秘密、未呼叫 broker。factory 未安裝；baseline 現為日線研究 kernel，不能冒稱可部署 producer。
  Task24 U01–U25 逐項 source/test/artifact＋缺項核對寫入 v1-feature-matrix；修正 desktop-only U02 為驗收權威，phone 非必要關卡。政策 schema／拒絕啟用與新文件本地連結檢查通過。未啟用交易／切換／提交；仍需 execution strategy/session 具體選擇、可信 factory/registry、憑證、G2/預算與 S11 完整驗收、真 paper 觀察及來源發現/優先研究等缺項。

- 2026-11-30 S12 本地準備，base `11d6633`／`feat/research-harness-langgraph`，保留混合修改。沿 Task20/21/24；裁定：S11 未正式驗收時先做本地演練／遷移準備，不啟 paper 觀察或切換；無已確認舊格式時僅做 normalized evidence archive，不轉 OMS 成交（實際 mapping 保留待辦）。
  fault suite 先 RED 揭露 worker 故障後未鎖 pause；修正 heartbeat/protect/reconcile/entry 失敗與 unmatched 均鎖暫停。含真 SQLite writer lock、模擬 disk/network/rate-limit、UNKNOWN、clock skew/borrow、研究 timeout/quota。importer 預設 dry-run、dedicated archive、source ID 冪等與交易 rollback、未知狀態/時間/幣別保留、非法輸入拒絕；長 Decimal 加總先 RED 後提高有界精度 GREEN。
  完整 Python 2032 passed／121.76s（最後 lock／非法輸入／精度案例前）；最終 fault＋import＋worker 34 passed／8.42s，涵蓋其後新增案例。paper-acceptance／cutover／rollback／paper-evidence-index 已新增。未進行真 legacy mapping／資料匯入、broker paper 觀察、切換、數值批准或 commit/push；本輪作者自查，無獨立審查。S11 剩餘與 Task24 全需求核對待續。

- 2026-11-30 S11 console/readiness/mobile 續作，沿用 base `11d6633` 混合工作樹。真 Windows CTRL_BREAK 子程序先重現未 flush 非零退出；補 executor SIGBREAK 與 launcher Uvicorn signal replay 處理、還原 handler，child／parent＋spawned child 聯調 GREEN。host 是真 Uvicorn＋測試 app，未含 TLS／provider；不等同 SCM service wrapper。
  `ops/health.dependency_probes` 接 host 實際 MarketCoordinator／ResearchJobs，驗 quote freshness/rights/calendar、持久 active job deadline、可信 budget；缺現場 authority 維持 unknown，不生成批准。29 項 signal/readiness/host 聚焦回歸通過。
  手機尺寸測試 RED 重現 <760px sidebar 隱藏且無替代導覽；CSS 改可換行工作區導覽後 S10 e2e 5 passed，typecheck/build通過；數值由 performance 擁有。全庫初跑2012 passed／1效能測試錯把 running 當 completed，已改有界 readiness 輪詢後才開始量測，最終完整 Python 2014 passed／121.15s。ReadLints無錯誤、diff check退出0。未提交／push／交易；剩餘驗收由 tasks 擁有。

- 2026-11-30 S11 再續，base `11d6633`／`feat/research-harness-langgraph`，保留混合修改。抽出 launcher 監督 loop；五次 crash/backoff、取消 pending restart 及停服等待 flush 時禁止重啟均先 RED 後 GREEN。Windows 真實 spawn cooperative stop/flush 再驗通過；非 native service-stop 證據。
  新增研究 HTTP 提交／持久結果／60s 慢 service、100 option chain 首次／暖程序／200ms 慢源；replay 增加 canonical 50 equities＋100 options metadata（單一 underlying）。數值及限制由 performance 擁有，不當權益或現場 paper 證據。
  完整 Python 2007 passed／120.18s（最後慢 service 與 mixed replay 測試前）；最終受影響 ops＋integration 33 passed／31.32s，含這兩項。ReadLints 0 errors、git diff --check 退出0。尚缺現場 readiness／native stop／冷程序與手機等量測及獨立審查／遠端 CI，見 tasks S11；未提交／push／啟用交易。

- 2026-11-30 S11 續作，沿用 base `11d6633` 混合工作樹；本輪不提交／不啟用交易。新增 `ops/launcher.py`、paper-only serve、健康 publisher、獨立 spawn factory、SIGINT/SIGTERM cooperative stop、wake pause／reconcile、五次有界重啟與 flush；可信 factory 不接受 HTTP／proposal 輸入，offline 禁止 executor。健康寫入失敗不殺保護、錯誤 tick 不報 healthy 均 RED→GREEN。
  Python 鎖與 JS engines、CI（Linux seccomp Python＋Windows Edge）、三類掃描及 operator-guide 已加入；掃描範圍／假陽性／授權限制由 `docs/audit/security.md` 擁有。Task19 六組候選證據→真 ResearchService＋注入 model→獨立策略→風控→paper partial/fill→登入帳戶 API 通過；限制由 feature matrix 擁有。
  全庫序列回歸 1995 passed／155.10s（最後新增量測與 spawn 測試前）；第一輪 1986 passed／3 fail（WSL sandbox＋Windows temp locks），單獨31 passed後全庫通過，不宣稱已修環境根因。後續 launcher＋整合19 passed、spawn5 passed、效能3 passed；前端 typecheck/build通過，e2e15 passed，再加桌面切頁測試3 passed。ReadLints無錯誤、diff check退出0。
  效能與剩餘驗收項目由 `docs/audit/performance.md`、tasks S11 擁有；未獨立審查／遠端CI／真實批准 factory 聯調，S11仍未全部完成。最後健康probe＋launcher＋既有host＋integration回歸31 passed／11.93s；launcher子程序異常退出／未確認停止回傳非零。可信行情／研究probe介面已驗，缺失仍unknown；數值閾值／權益／budget不由CLI自批。追加合成TLS quote接收→UI 10筆p95 65.90ms測試1 passed；150 generic streams快取p95 23.26ms，不代表100真options權益。

- 2026-11-29 S11 運維基礎首切片，base `11d6633`，沿用混合工作樹；使用者要求 keep going，續 Task23→19。
  新增 `ops/{health,supervisor,metrics}.py`、根 CLI `__main__.py` 與三份 ops 測試。health 沿用 canonical HealthReport，失聯／過期／未來／身分不符拒絕；research/API 不作執行依賴，完整健康仍含全部元件。doctor 不建立 runtime；backup 走 SQLite backup＋integrity check 且禁止覆寫。
  Supervisor 為可信 callbacks 基礎：DB→market→API→reconciliation→executor→research；executor 須批准及對帳，wake 鎖存暫停，restart 有退避且替換先 stop，反序 shutdown 等待 callbacks；尚未接真實 launcher／OS signal。metrics 有界記憶體、固定 labels 與 nearest-rank p95，尚未量測實際延遲。
  RED→GREEN 已驗 health／doctor／backup／supervisor／metrics；execution 241 passed／28.05 秒（metrics 前），最新 ops 三組 11 passed／1.77 秒；ReadLints 無錯誤（metrics 前），diff check 退出0。未全庫回歸／獨立審查、未提交或啟用交易；下一步由 tasks 的 S11 擁有。

- 2026-11-29 S10 程式收尾，base `11d6633`，沿用混合工作樹，使用者授權本模型前後端及一位平行 reviewer。
  帳戶／委託、獨立 paper controls、三工具唯讀 Chat、期權 chain／payoff／European Greeks、安全重連、持久通知佇列與私人 HTTPS runbook 已交付；範圍見 S10 plan，實機啟用事項見 tasks／runbook。
  獨立審查與複查 `36214d9c-8a8d-44e8-ba01-073125b4a215` 無剩餘程式阻擋；NaN／壞報價／無效合約逐列降級、拒絕 resume 保留狀態、通知例外不殺保護迴圈、過期命令 executor tombstone 已修。四項新增失敗先 RED，修正後 execution＋Massive 238 passed。
  最終 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1953 passed／116.86 秒；先前完整輪 1947 passed／1 Windows temp 清理失敗，單測及最終完整輪均通過，不宣稱已修根因。
  typecheck／build 退出 0，ReadLints 無錯誤，git diff --check 退出 0。Playwright S10＋research-ui＋candidates-ui 15 passed／2.2 分鐘（正式 build 後執行）。
  未 stage／commit／push、未讀 broker 憑證或啟用交易；真實 tailnet／Telegram／executor 與 API 現場聯調未驗證。下一節 S11 安全、效能與閉環整合。

- 2026-11-29 S09 收尾：新增 `experiments/isolation.py` Linux seccomp＋RLIMIT，Windows WSL2 實測；固定 kernel 在限制生效後無開檔／網絡／fork／exec，清空環境，CPU／記憶體／時間超限拒絕，後端缺失不降級。
  使用者明確授權一位唯讀 reviewer；獨立審查及修正複查 `32c39d20-6158-4a88-956e-71491576e6c2`：F1 initial 回退解除 policy 釘選、F2 artifact 可寫主服務目錄，均先重現 RED 後修正 GREEN，複查無剩餘程式阻擋。
  裁定：initial 無部署但保留已釘選 policy；artifact 路徑須在可信根內且禁止 repository；任意上傳 code 維持 inert，固定程式的 OS 行程限制滿足 Task15，不宣稱核心漏洞 VM 防線。
  修正聚焦 12 passed／5.59 秒；reviewer execution 193 passed，experiments＋risk 186 passed。最終 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1915 passed／110.00 秒，無 warning。ReadLints 無錯誤，git diff --check 退出 0。
  未 stage／commit／push、未啟用交易或讀 broker 憑證；S09 程式驗收已收斂，G2／數值／現場 paper 為獨立啟用門檻。下一節 S10；目前混合工作區保留。

- 2026-11-29 S09 Task 13／15 服務與受控整合交付，base `11d6633`；未 stage／commit／push，保留原 research／前端／S08 混合修改。
  新增 `oms/{book,runtime,composition}.py`、`experiments/{governance,sandbox}.py`、`api/proposals.py` 及聚焦生命週期／治理／恢復／API／回測子程序測試；擴充 engine/store/account，app 可選掛載 proposals。
  經 RED→GREEN：退出原子鎖、long/short 歸因、UNKNOWN 不重送、晚到取消不加回已平曝險、closed entry session 仍保護、快照暫失不關既有保護、錯帳戶撤銷資格、基線世代批准失效、artifact／policy 一起切版與回退、重啟保持暫停、broker ID 核對、未送退出 expiry。
  裁定：入場批次須先有取消／成交終態才可退出，避免餘單再成交；版本切換只選可信 producer 與批准 artifact，禁止執行提案程式；宣告式子程序固定 daily kernel、清空憑證環境及 timeout，不宣稱任意程式 OS 隔離。能力與剩餘界線由 tasks 的 S09 擁有。
  最終 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1901 passed／103.49 秒，無 warning；ReadLints 無錯誤；git diff --check 退出 0（tracked whitespace，含 Windows CRLF 提醒）。
  已自查，未派子 Agent／未獨立審查，未讀憑證、未真實 broker 呼叫、未啟用交易／重啟服務。任意程式 CPU／檔案／網絡硬隔離與必要獨立審查尚未通過，不能宣稱整節驗收完成；保留數值／G2／現場 paper 關卡。

- 2026-11-29 S08 broker/cancel 續作，base `11d6633`；保留既有混合修改，未 stage／commit／push。
  新增 `oms/alpaca.py` 與 cancel／wire／整合測試；paper-only origin、無 redirect／blind retry、client-key lookup、DELETE 不假定終態。OMS cancel 先持久 UNKNOWN，再依證據釋放；本地 adapter 支援持久取消。
  RED→GREEN 修正 REST 事件本地接收時間與重複觀測冪等；受控 HTTP 502-after-acceptance 完整串接僅一次 POST，取消後 lookup 才釋放。詳細裁定由 OMS 交付計劃擁有。
  使用者明確選擇 Alpaca paper；新增 `oms/account.py` 帳戶快照不可變保存與 signed position／open order 比對；拒收錯帳戶／blocked／未知標的／截斷／超時與擷取中變動，保留非原子 REST 限制，不自動釋放預留。
  完整 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1826 passed／73.56 秒；隨後新增 env loader（APP_ENV=paper 與 APCA_PAPER=true、既有 APCA 憑證名稱），risk＋OMS 187 passed／4.26 秒。ReadLints 無錯誤（env loader 前）；git diff --check 通過（帳戶延伸前）。
  僅自查、未獨立審查；無真實網路／帳戶呼叫、未讀憑證、未啟用交易。對照 plus-sections：持倉結算／保護／啟動對帳與 runtime 接線屬 S09，帳戶 UI 屬 S10；S08 尚待現場 paper 驗收與數值批准，不把後續章節列為 S08 編碼缺項。

- 2026-11-29 S08.2 本地 OMS 交付，base `11d6633`、`feat/research-harness-langgraph`；保留原有 research／前端／risk 修改，未 stage／commit／push。
  新增 `oms/{store,engine,paper,__main__}.py` 與 `tests/gabfin/execution/`；T1–T13 實作裁定及限制由 OMS 執行計劃擁有。
  使用者授權縮減測試；聚焦 RED→GREEN 驗原子預留／並行／UNKNOWN／部分成交／授權撤銷／恢復／身份誤配。最後身份修正後 risk＋OMS 118 passed／2.90 秒；最終完整 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1758 passed／69.19 秒（新增 OMS 36 項）。
  ReadLints 無錯誤、CLI help 與唯讀查詢整合測試通過；僅自查，未派子 Agent／未獨立審查。未外接 broker、未啟用交易、未動長駐服務。
  S07 新版真實 SPY 477 bars trial 成功：3 folds、對帳零差、負 validation 保存；沿用 baselines.sqlite，不消耗或重開 final。細節由架構補充 §14 擁有。

- 2026-11-29 S08 風控服務切片，base `dc65ff2`、`feat/research-harness-langgraph`；保留既有 S06 與 risk 首切片，未 stage／commit／push。
  新增 risk/context.py、risk/service.py 與兩份 service 測試；沿用 system design §9／Task 11。已實作能力與剩餘接線由 tasks 的 S08 項擁有。
  新測試先因缺 context 模組 RED；行為邊界測試重現過期權益與重複持倉錯誤放行，修正 GREEN。舊報價 fixture 初次因權益 checked_at 晚於 snapshot 被契約拒絕，修正 fixture。
  完整 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1722 passed／106.30 秒；最終 risk＋政策契約 150 passed／0.45 秒；ReadLints 無錯誤，git diff --check 退出 0。
  僅自查、未派子 Agent／未獨立審查；未接 OMS、runtime 或 broker，未啟用交易。不把測試 fixture 政策視為批准；下一步原子預留／intent 消費／outbox。

- 2026-11-28 S08 首切片，base `dc65ff2`，保留原有 S06 research 修改，未 stage／commit／push。
  沿用 system design §9、upgrade Tasks 11–12；新增 risk/policy.py、risk/sizing.py、config/policy.example.json 及兩份 risk 測試。
  政策啟用 fail-closed／內容 digest／外部 trusted hash；整股 Decimal sizing 分開 stop 距離與帳戶風險並扣 pending reservations。數值範本均 null。
  兩次缺模組 RED 後實作 GREEN：risk 與原政策契約合計 100 passed／0.22 秒，ReadLints 無錯誤、git diff --check 退出 0。未全套回歸、未獨立審查；尚無 runtime 接線／批准 registry，不是 paper 啟用證明。
  下一步與剩餘關卡由 tasks 的 S08 項擁有；19444 離線 HTTPS 本輪前已重啟，首頁 HTTP 200。

- 2026-11-28 S07 本地提交收尾：保留 S06 未提交修改，僅 stage experiments/strategies、對應測試與三支 S07 腳本、engine-bakeoff；索引起始為空，無需因不同檔案的混合修改另開 checkout。
  修正 embargo 後的最小區間檢查（3 項 RED→GREEN），公開 runner 以 477 根資料直接驗證多 fold；聚焦 experiments 104 passed。修正一個測試邊界誤算（2 根誤當 1 根）。
  清除 tasks 與架構補充的過時待審狀態；舊真實報告明示為時間切分修正前歷史證據，不重開已消耗 final。
  完整 GabFin/providers 1640 passed／65.04 秒、lint 與 staged diff check 通過；程式提交 `e930b20`（26 檔）。文件與 checkpoint 另行提交，未 push；工作樹剩 S06 research 修改及其測試。下一單位 S08 動態風控／paper OMS，先依既有規格定義未批准數值的 fail-closed 行為。

- 2026-11-28 S07 收尾，base `d529420`、既有 feature branch 混合修改保留，未提交／推送。
  新增 `scripts/compare-nautilus-fixtures.py` 與 `docs/audit/engine-bakeoff.md`；原生 Nautilus 1.231.0 五案例差異已量測，LEAN runtime 缺失依可操作性拒採。引擎裁定見架構補充 §14。
  bracket 與 written_at 防護、embargo 正式區間、至少 3 個 rolling folds 均以 RED→GREEN 補測。SPY 兩 baseline validation 保存含負結果，未重跑已消耗的 AAPL final。
  獨立唯讀審查以 `d529420` 為基準；兩項 Important 已修，三項 Minor 延後。完整 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1637 passed／65.84 秒；experiments 101 passed；ReadLints 無錯誤、git diff --check 退出 0。
  日線研究交付證據齊備但不代表全 S07 session 能力；盤中／extended-hours／margin／locate／dividends 缺失，不做 paper/live/G7 放行。尚未建立 commit。

- 2026-11-28 S07 真實封存驗收續作：新增 `scripts/archive-s07-live.py` 及 5 項離線測試；兩個明確 REST 請求封存 AAPL/SPY 各 477 根至 `runtime/s07-20261128/tape`，未購買／交易／碰 WS。
  固定 trend(20)/hold5 經正式 CLI 完成一次 final，報告 `runtime/s07-20261128/report.json`、審計 `experiments.sqlite`；第二次同指令退出 1，拒絕 consumed holdout。詳細數值及限制由架構補充 §13 擁有。
  驗證 experiments 94 passed（7.01 秒）、git diff --check 退出 0；本輪未重跑全庫（既有 1625 passed 非本輪結果）。未提交／推送，未派子 Agent／未獨立審查；下一單位為外部引擎 parity。

- 2026-11-28 S07 日線研究流程續作，base `d529420`，分支 `feat/research-harness-langgraph`，保留既有混合修改，未提交／推送。
  新增 datasets/runner/metrics/engine_protocol/fixtures/temporal 與 experiments CLI、strategies baselines；kernel 補曝險／成本／R 所需 ledger，拒絕無效價格／費率。
  實作範圍、裁定及限制由[架構補充 §12](../superpowers/specs/2026-11-28-s06-s07-architecture-addendum.md#12-s07-日線研究流程與引擎決策2026-11-28)擁有；原計畫檔未改。
  TDD 抓到並修正：初始本金 DD、隔夜基準歸因、既有 holdout 移入訓練、validation 改作 holdout、trial 寫入競態、凍結競態、失敗 attempt 遺漏。
  驗證 `.venv/Scripts/python.exe -m pytest tests/gabfin tests/providers -q`：1625 passed，64.81 秒；最後聚焦 experiments：89 passed；CLI help/lint/diff check 通過。
  日線 adapter 五手算零差異；Nautilus 1.231.0 原生 next-open probe 仍失敗；Windows/WSL 缺 LEAN runtime，未跑完整外部比較。
  僅自查，未獨立審查；本機 tape 僅 3 根 AAPL、無 SPY；仍缺真實封存策略驗收／盤中模型，S07 全範圍不標完成，G7 不放行。

- 2026-11-28 S07 续作（未推送）：新增 `services/gabfin/experiments/splits.py`（walk-forward，含 purge horizon 与 embargo）。
  kernel 仓位改为 floor(cash/(成交价+佣金))，避免超买导致现金为负；新增 `buy_and_hold_return`，scorecard 基准与策略同一套成交与成本规则，修正除零。
  独立只读审查两轮：第一轮两项阻断已修，第二轮无阻断。`pytest tests/gabfin tests/providers` 1543 passed。
  仍未完成：止损/目标同根 K 线保守解析、做空与借券成本、LEAN/NautilusTrader 引擎决定、holdout 与 scorecard 的正式流程接线。

- 2026-11-28 未提交改动整理：基准 `96780b0`，提交 `2e40d7a`、`ed667ee`、`f3aa6ef`、`688bb44`。S07 回测 bootstrap（`services/gabfin/experiments/{kernel,scorecard}.py`）与测试、Massive 诊断脚本、research counter_evidence schema 与 harness 越权测试已分组提交。
  验证：`pytest tests/gabfin tests/providers` 1535 passed；`npm run typecheck` 与 `npm run build` exit 0。
  误删的 `docs/demo/strategy-layer/*` 已从 HEAD 恢复，未删除。S07 仅为 bootstrap：未做 LEAN/Nautilus spike 决定、时间切分 holdout 与成本后基准的完整验收。

- 2026-11-27 13:50 UTC 用户授权真实Massive现场验证：`scripts/verify-massive-live.py`仅输出白名单诊断。
  reference AAPL/MSFT均ticker匹配、stocks/us/active/USD，ZZZZZZ不存在；3请求、0限流。
  单连接WS Q.AAPL握手/订阅ACK通过，24.58秒收到3帧且3条通过现有QuoteMarketEvent解析，最后event_at=13:50:27.998 UTC；closed=true。
  暂停原19443 live进程后探测，结束后恢复19443；19444/19445离线实例保留。本次证明reference及股票报价传输可用，不代表期权/全部频道权益或G2完整验收。
  13:55 UTC扩展探测：SPY期权snapshot单页20个有效合约、有next_page；2个有Greeks及IV，未抓全链。
  股票T/A/AM与期权Q/T/AM共6参数均ACK；45秒观察T.AAPL=73、A.AAPL=6、AM.AAPL=1、Q.O:SPY261127C00595000=316。
  期权T/AM未见推送，仅确认ACK，不能宣称实际数据通过；4次REST、0限流、WS closed=true，恢复19443。
  诊断脚本语法/lint/秘密扫描通过；真实LLM仍按用户决定后续验证。

- 2026-11-27 桌面续建：`universe/directory.py`持久化验证标的；Massive reference核对ticker/us/stocks/active/USD，404与供应商故障/限流分开。
  launcher共享reference/history REST client；目录seed保留既有UUID。ResearchJobs动态读取目录，新标的不需重建队列。
  `research/directory_capture.py`先读本地tape，缺失按需导入370日窗口到昨日；unknown coverage保留，无自动WS订阅。
  同步capture与清单解析移到线程以免阻塞HTTP；超时可停止等待，但正在运行的同步线程无法强制取消，导入锁避免并发半写。
  候选显示目录ticker/公司名及研究入口；解析逐项未知/非法/不可用。完整pytest1520 passed；TLS/清单11 passed；最后名称补充聚焦通过，typecheck/build/lint通过。
  本轮未真实调用reference/LLM，未独立审查；机构来源登记/多来源聚合待办，历史缓存目前已有即复用（未自动刷新）。离线19445重载首轮因旧Python子进程占端口10048失败；确认完整命令后结束旧子进程，新实例已输出ready，原19443/19444保留。


- 2026-11-27 桌面候选首切片；用户从next-stage选项选择desk，基准582c0cb，保留混合未提交。
  `universe/store.py/resolve.py/__main__.py`：不可变证据/观测、UTC时点/到期/排除、1MiB原子导入、50项解析。
  `api/universe.py`与app/launcher接线：会话/Origin/CSRF/START_RESEARCH；读取来源及解析清单。
  `CandidateWorkspace.tsx`替换server首页示例，demo保持原页；逐项未知/非法/已注册→研究中心。
  验证：候选/研究API/launcher 56 passed，补CSRF/回滚2 passed；新Playwright1 passed，typecheck/build/lint及秘密扫描通过。
  既有research-ui/acceptance回归17 passed（2.3m）；未独立审查。新增离线TLS实例19445，/v1/universe未认证401确认挂载；原19443/19444保留。
  未完成：全市场resolver/池外capture、机构自动来源登记、ticker显示/聚合；不声称任意美股研究或完整Task8交付。
  真实LLM明日再验；G2/交易/外部部署不放行。下一步继续候选供应商解析与历史接线。

- 2026-11-27 S5 桌面研究中心前端（本次；分支 feat/research-harness-langgraph，混合脏树未提交）：
  只改 `apps/desk-web/src/**`（不含 generated/schema），新增 `tests/e2e/research-ui.spec.ts`；
  未改后端／scripts／docs／他人 fixture，未提交。
  新增 `apps/desk-web/src/shared/transport/research.ts`（全部业务请求集中于此，本地 wire types，
  不动 canonical schema）、`apps/desk-web/src/features/research/useResearchView.ts`（轮询 hook）、
  `apps/desk-web/src/features/research/ResearchCenter.tsx`（共享组件，full-tab 与 compact 两种形态）。
  `App.tsx` 用局部 `tab` 状态（'overview'|'research'|'stock'）新增 `◎　研究中心` 导航，
  不改 `useRoute` 的 hash 契约，既有指标／宏观／能力 UI 与回归断言全部保留；
  `StockDetail.tsx` 用 `<details data-testid="research-entry">` 挂同一个 `ResearchCenter`（compact）。
  API 消费假设（已与同事后端 `services/gabfin/api/research.py` 逐字段核对一致）：
  `GET /v1/research/status` → `{configured, reason}`；
  `POST /v1/research/jobs` → 202 `{job_id,status:'queued',snapshot_id,instrument_id,role,result,reason,error,checks,snapshot}`；
  `GET /v1/research/jobs` → `{jobs:[...]}`；`GET /v1/research/jobs/{id}` → 同形加 `result/checks/snapshot`。
  写请求 `credentials:'same-origin'`、`cache:'no-store'`、CSRF nonce 取 `__Host-gabfin_csrf` cookie
  送 `X-CSRF-Token`；body 只送 `{instrument_id: UUID, role}`（后端 `extra='forbid'`）。
  轮询在卸载／换 instrument／登出时 abort（含 generation 计数防竞态），401 走既有 `session.expire()`。
  界面诚实性：未配置 → 显示「明日可接入」且 `research-start` 仍渲染但 disabled；任务失败 → 失败横幅且无结论；
  审查拒收 → 明示「被拒收的结果不会当成结论显示」；缺快照／缺证据 → 明说无可引用证据；
  503 → 显示后端 reason 而非报告；demo → 明示未接 AI 且不造数字；旁注「研究只产生分析结论，不会下单」。
  展示 role 结论 + evidence ids + snapshot_id/as_of/data_quality + 审查校验（结构化，
  原始报告折叠在 `research-raw`）。`ExecutionResult` 六个取值中 5 个非 success 判为拒收，与后端一致。
  TDD：先写 12 个 Playwright mock fixture 测试取得 RED，再实现转 GREEN。
  验证：`npm.cmd run build` 干净、`tsc --noEmit` 干净；
  `research-ui.spec.ts` **12 passed**；回归 `secure-market`＋`analysis-ui` **23 passed**、
  `chart` **10 passed**、`market` **7 passed**；同事的 `research-flow.spec.ts` **11 passed**。
  截图：`docs/superpowers/logs/research-ui-shot.png`。
  过程中发现并修复：stash 往返把同事 `styles.css` 压成 UTF-16 导致 vite 报
  「stream did not contain valid UTF-8」，且丢失同事 760px 断点规则造成 390px 窄屏横向溢出 4px；
  已转回 UTF-8 并完整还原同事 CSS（我的样式为纯追加 184 行），溢出复测 `scrollWidth == 390` 已消除。
  未改后端；真实 LLM 仍未验证。

- 2026-11-27 S5/S6 本地交付（同分支/基准，混合未提交）：
  [session10](../superpowers/logs/2026-11-27-session-10.md)拥有最终证据、审查、启动和验收边界。
  研究任务API/SQLite有界队列、服务端UTC快照、Origin/session/CSRF/owner/能力检查已接通；
  桌面研究中心展示状态/角色结论/证据/快照/审计，退出/切标的终止轮询。
  launcher接实际tape与配置服务，runtime持久owner；`scripts/start-desk.ps1`一键构建/TLS/启动。
  完整pytest1500通过；typecheck/build、pip check、秘密扫描1012路径0命中、diff-check通过。
  独立审查所列权限/截止/错误字段/整图形状均已修；全套浏览器74通过，唯一旧占位断言修正复跑1通过。
  三角色真实TLS闭环通过；最终独立复查状态见session10，真实LLM仍未验证。
  新版已在https://127.0.0.1:19444/离线运行并返回200，不占第二条Massive连接；原19443保留。
  真实LLM/成本按用户决定明日配置后验证，G2未放行，无下单/paper执行/外部部署。

- 2026-11-27 S5/S6 研究端到端驗收（本次；分支 feat/research-harness-langgraph，混合脏树未提交）：
  新增 4 个文件，未改任何既有 fixture（`market-server.py`／`secure-market.ts` 保持原样）：
  `tests/e2e/fixtures/research-server.py`、`tests/e2e/fixtures/research.ts`、
  `tests/e2e/research-flow.spec.ts`、`playwright.research.config.ts`。
  fixture 用真实 TLS（OpenSSL 自签）、真实 `create_market_app(..., research={'jobs': jobs})`、
  真实 `ResearchStore`／`SnapshotCapture`／`ResearchService`／LangGraph runtime／harness；
  唯一替换件是 model adapter（本地 `FixtureModel`，从渲染 prompt 里读真实 evidence_id，无网络、无 .env）。
  时钟钉在 `FIXTURE_AS_OF=2026-11-27T21:00:00Z`，否则快照前视检查会拒。
  三个 fixture profile：`configured`（全链路成功）／`unconfigured`（无 model 无 capture，status `configured:false`，
  POST 503 `Research model not configured`）／`no-history`（tape 未写过该序列，capture 拒绝，job 真实 failed、
  `error=CaptureError`、snapshot_id/result 皆 null）。配对码只走 stdio 管道，无测试后门 HTTP 路由。
  端口由 OS 分配（`bind(('127.0.0.1', 0))`），不占 19045，故与并行 UI 同事的 dev server 无冲突；
  `playwright.research.config.ts` 不启动 vite dev server，只跑 `research-flow.spec.ts`。
  验证：`npx.cmd playwright test --config=playwright.research.config.ts` **10 passed**（连续三轮全绿）。
  覆盖：technical 报告绑定真实 snapshot UUID + `as_of` + evidence_id + harness verdict `success`/
  `fixture-model-v1`；完整研究页与个股详情 compact 页的报告一致性；SQLite 持久审计与浏览器显示一致；
  缺 CSRF → 403；未知 instrument → 404；未知 role → 422；他人 job → 404；登出清空面板且 session 变 401；
  unconfigured 不产生任何 fake 报告；no-history 真实失败且无结论。
  截图：`runtime/research-acceptance.png`（无配对码）、`runtime/research-acceptance-tab.png`。
  发现的真实 UI 契约（供前端同事对齐）：`research-start` 在 unconfigured 时**仍渲染但 disabled**
  （不是隐藏）；`research-raw` 只在完整研究页出现，个股详情 compact 模式刻意不含原始 JSON；
  `research-data-quality` 仅在 `data_quality` 非空时渲染；`research-report` 卡片在失败 job 时也存在，
  失败表现为 `research-failed` 横幅 + 无 role 结果/快照/证据/verdict。
  已知竞态：`App.tsx` 用 effect 切 tab，pick 股票后需等 `research-entry` 出现才稳定（已用 waitFor 修正）。
  未做：真实 LLM 供应商未验证（既定范围）；未提交、未推送。

- 2026-11-27 S5 研究 API（本次；分支 feat/research-harness-langgraph，基准 582c0cb，混合脏树未提交）：
  新增 `services/gabfin/api/research.py`、`services/gabfin/research/jobs.py`、
  `tests/gabfin/test_research_api.py`；`api/app.py` 最小接入（`create_market_app(..., research=None)`）。
  注入形状固定为 `research={'jobs': ResearchJobs(...)}`；`scripts/desk-server.py` 由并行单位自行接线，
  本单位未改前端／launcher／docs／S4 源码。
  路由：`GET /v1/research/status` → `{configured, reason}`（未配置仍存在）；
  `POST /v1/research/jobs` → 202 `{job_id,status:'queued',snapshot_id:null,instrument_id,role}`；
  `GET /v1/research/jobs/{id}` → 同形加 `result/checks/snapshot`；
  `GET /v1/research/jobs` → `{jobs:[最近20本人]}`。
  安全：服务端注入 capture(instrument_id, as_of=UTC)，客户端不得传 snapshot/context/as_of（extra=forbid → 422）；
  快照只报身份／截止／data_quality／evidence 数／content hash，不泄账户原文；
  权限 START_RESEARCH（建）与 READ_REPORT（读）+ owner 校验；写需 CSRF（403），无会话／错 origin／凭证 query → 401；
  未配置 → 503 `Research model not configured`；未知 instrument/job → 404。
  队列有界（原子检查＋写，默认 max_queue=8／max_concurrency=2），单 job 有截止（默认 300s，**capture 与
  service.run 同受截止约束**），shutdown 经 app lifespan（`app.router.lifespan_context` 扩展，非 deprecated
  `on_event`）取消后台任务；进程重启时 queued/running 在下次打开被标 failed。
  错误只存异常类型名，不存 provider URL／key／traceback；响应同时给 `reason` 与 `error`（前端读 `reason`）。
  **并行 reviewer 的三处 repro 已修**：list 路由原本回传 report body，绕过单 job 路由的
  `authorize(READ_REPORT)`——现无该能力者只看得到自己的 job 身份与状态；
  capture 原本不受截止约束，可能永久占用并发槽；`reason` 字段名原本只有 `error`。
  验证：新增测试 46 passed（先 RED）；完整 pytest 1499 passed；pip check／py_compile／
  秘密扫描 1004 路径 0 命中；`-W error::DeprecationWarning` 干净。未执行独立 review；真实 LLM 未验证。

- 2026-11-27 S4整合：[session09](../superpowers/logs/2026-11-27-session-09.md)拥有最终接口与验证；以下模块自查记录不是最终整合结论。
  CLI capture/run/checks、本地冻结工具、SQLite快照/审计、LLM_*可替换adapter已接线；未提交。
  真实Massive tape3 bars→technical离线注入模型→SQLite重开1条audit通过；三角色/HTTP工具往返fixture通过。
  BUG-020至024及future quote时间键已修；最终独立复查tests全套1446 passed，功能审查通过。
  最终接口/审查裁定由session09拥有；真实供应商现场验收待LLM配置，不声明生产全门放行。
  LLM_*实际配置缺失，真实模型未验证；unknown coverage拒指标，缺账户不伪造portfolio；S5未开始。

- 2026-11-27 S3/S4 独立只读复查（基准582c0cb，未提交）：B1（窗口外修订）、BLOCK01（跨月中断）、
  B2（Massive伪SIP）三项经代码与测试双重确认已关闭；S4 FRED接线经`to_point`/`as_of`规范转换后
  capture显式`release_date`已就绪。独立复核：`tests`全套 **1446 passed**（含tests/gabfin 1331）。
  B3结论：账本同timestamp多报价属独立观测，`source_seq`为供应商毫秒时间戳
  （契约 `OpaqueKey | None`，非唯一交易序号），原"一刀切拒绝"不成立，改为如实记录
  "同源时间多事实"限制即可。剩余阻塞：LLM_*实际配置缺失致真实模型未验证（既定范围，非新需求）。
  未修改文件、未发网络、未读.env。

- 2026-11-27 S4 研究存储：`services/gabfin/research/store.py` + `tests/gabfin/test_research_store.py`，
  仅这两个文件，未动其他文件、未提交。`ResearchStore(path)` 自建 `research_snapshots`/`research_checks` 两表，
  不写 `schema_migrations`，不改现有 schema 版本迁移。
  接口：`create_snapshot(*, as_of, context, data_quality, evidence_ids) -> UUID`；
  `get_snapshot(UUID) -> dict`（snapshot_id/as_of/context/data_quality，未知抛 KeyError）；
  `evidence_ids(UUID) -> frozenset[str]`；`append_check(CheckResult) -> None`；
  `checks(UUID) -> tuple[CheckResult, ...]`（按插入顺序）。
  快照不可改：同 id 同内容幂等、不同内容拒绝（conflict），读取回传深拷贝。
  证据：注册集必须是 UUID；context 内 evidence_id 必须在注册集内，否则拒绝。
  前视：as_of 必须 aware UTC（naive、非零 offset 拒绝，零 offset 归一）；
  context 内 event_at/available_at/published_at/first_seen_at 不得晚于 as_of，
  release_date 以日期比较（当日不算前视）；无法解析的文本不推断、不拒绝。
  审计 FK 指向快照，缺快照拒绝；内容 SHA256 写入，读取时校验，篡改 context/as_of/evidence 均报错。
  上下文有界：MAX_CONTEXT_BYTES 1MiB、MAX_CONTEXT_ITEMS 10000、MAX_QUALITY_BYTES 64KiB；
  非 JSON 值（任意对象）拒绝而非 default=str 落库；错误讯息只述限制不回显 payload，
  provider URL/token 不外泄。
  验证：新增测试 52 passed（先 RED 后 GREEN）；完整 pytest 1395 passed；
  pip check 干净、py_compile 干净、diff-check 通过、秘密扫描 990 路径 0 命中。
  仅自查，未执行独立 review；未发网络、未读 .env、未提交。

- 2026-11-27 S4 模型适配器：`services/gabfin/research/model.py` + `tests/gabfin/test_research_model.py`，
  仅新增这两个文件，未改 `research/nodes.py`（`ModelRequest`/`ModelReply`/`async model(request, dispatch)` 保持不变）。
  `ModelConfig` + `OpenAICompatibleModel(config, transport=None)`；`load_model_config()` 仅读
  `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`/`LLM_TIMEOUT_SECONDS`，不自动载 dotenv，缺值即明确失败，不 fallback 假模型。
  固定 role→tool 映射（仅白名单工具）；工具参数只允许空对象；工具往返上限 8 轮。
  累计 input/output tokens，每轮 `max_tokens` 递减；usage 缺失或非法即拒绝。
  回应 model_version 取供应商实际回传的 model（缺则退回设定值）。
  最终 content 必须是 JSON 对象；JSON fence／非对象文字一律拒绝。
  所有例外只输出固定 reason（`ModelProviderError.reason`），不外泄 url／payload／header／key；
  HTTPS only、拒绝 redirect、URL 不得带 credential；pydantic SecretStr 隐藏 base_url 与 key。
  transport 为可注入的同步 callable（`ModelHttpRequest`→`ModelHttpResponse`），在 `asyncio.to_thread` 中执行；
  测试全程注入，不发网络、不读 .env、未新增依赖、未提交。
  验证：新增测试 52 passed；research 子系统 86 passed；完整 pytest 1383 passed
  （余 1 失败在并发中的 `test_research_capture.py`，与本单位无关）；pip check 干净；秘密扫描 990 路径 0 命中。
  仅自查，未执行独立 review；真实 LLM 调用未验证，无供应商成本证据。

- 2026-11-27 S3收尾：[session08](../superpowers/logs/2026-11-27-session-08.md)拥有验收证据；同基准/分支，未提交。
  真实AAPL历史3 bars重复导入/读回一致（2 REST请求），unknown coverage仍拒绝指标决策。
  合成2000事件重开逐条相等、SQLite integrity_check=ok；19.263s，非长时性能证明。
  BUG-019同时间戳OHLCV冲突写前拒绝（RED→GREEN）；中断manifest与阻塞sink停止测试通过。
  完整pytest1240通过；聚焦81通过；pip check/lint/diff-check通过，秘密扫描978路径0命中。
  S3功能验收已补齐，独立数据完整性审查仍待授权reviewer；保持S3，不进入S4。
  跨partition/manifest提交非事务，失败后拒读并需新目录重建；缓存/长时性能与G2限制见session08。

- 2026-11-27 S3续接：见[session07](../superpowers/logs/2026-11-27-session-07.md)，同分支/基准、未提交。
  desk/standalone host将quote先经线程写market-events.sqlite再发布；写盘失败保持gap并关闭feed。
  账本重捕获按source事实去重，保留首条；IndicatorPlane由tape续算新增bars，修订/截短重建，16系列缓存加锁。
  完整pytest1237通过，最后host注入后host/runtime14通过；pip check/lint/diff-check通过，秘密扫描977路径0命中。
  S3基础接线完成，仅自查，无真实网络/长时压测；未知Massive coverage仍拒绝决策，G2未放行。
  下一步S4本地工具白名单/快照/SQLite研究审计；LLM供应商与预算尚未决定。

- 2026-11-27 S3基础切片：同分支/基准582c0cb、未提交；见[session06](../superpowers/logs/2026-11-27-session-06.md)。
  Massive历史store/CLI→Parquet/manifest；保留massive/adjusted/unknown coverage，禁止伪装SIP。
  TapeBarSource验证来源和SHA256；导入前验证旧分区。EventLedger复用SQLite事件表，幂等/冲突拒绝。
  录制bars落盘读回与synthetic SIP 65 bars/7切分点指标一致性已验；未知coverage拒入指标决策。
  完整回归1231通过；最后完整性修正后受影响54通过。pip check/lint/diff-check通过，秘密扫描976路径0命中。
  仅自查；S3尚未完整：常驻feed账本与增量指标接线仍缺；无真实REST导入。本轮无前端修改。

- 2026-11-27 S2：同分支、基准 `582c0cb`，未提交。REST/历史/期权基础见
  [初轮日志](../superpowers/logs/2026-11-27-session-02.md)；运行接线见
  [续作日志](../superpowers/logs/2026-11-27-session-03.md)。
  WS 独立读循环与确认分发，adapter 满足 ManagedFeedAdapter 并接入 supervisor；
  desk-server/market host 行情入口已迁移 Massive，不再要求 SDK/OpenD。
  真实服务验证：授权 active/未过期，股票+期权、1连接/100参数；历史3 bars、期权第二页、
  单连接 receive 期间追加订阅与 quote、关闭均成功；白名单录制 fixture 已入测试。
  录制证据见 [真实验收日志](../superpowers/logs/2026-11-27-session-04.md)。
  最新TLS验收：[session05](../superpowers/logs/2026-11-27-session-05.md)；真实Massive→TLS snapshot到达，
  配对/刷新/登出撤销正常。BBO展示现已实现：买卖价各自时间/年龄、last独立；
  BBO-only及会话清空TLS5项通过；真实Massive UI复验显示BBO与登出清空正常。
  build/typecheck通过；Playwright49通过/2窄屏失败（规格仅桌面）。续作修复BUG-011
  （session两读间撤销导致None索引；CSRF同窗口）及审查BUG-014/015/016（仅https/wss、
  mint按模式校验TLS、缺现有数据库安全报错）；均先RED后GREEN，独立聚焦复查通过（130组合测试通过）。
  最新完整pytest1212通过、TLS撤销/过期/刷新4通过、秘密扫描972路径0命中；详情由session05拥有。
  BUG-012/013已修。ACK已录制并重放；ready改为绑定后输出，真实立即TLS200；
  正常运行后5468ms退出0、1连接开/关确认。相关58测试通过，秘密扫描973路径0命中。
  BUG-017已确定性修复，真实早停1249ms、exit0、1开1关；本轮仅自查，未独立审查。
  最终60项受影响测试通过；真实最终轮ACK成功但有界观察无报价、1次重连，2开2关、5389ms退出0。
  Windows实际Ctrl+C未验；仍单equity host，行情稳定性/gap及G2未放行。不推送、部署或交易。

- 2026-11-27 S1 清理与地基：分支 `feat/research-harness-langgraph`，实际基准
  `582c0cbce545c02ab18f1696a5138526f3aa5322`；保留既有修改，未提交。
  默认 registry 以 Massive 替换 Alpaca，Alpaca 查询明确拒绝；旧离线工具保留。
  `providers/massive/config.py` 显式读取环境，SecretStr、隐藏端点输出、无凭证 ws_url；
  `scripts/check-massive-secrets.py` 检查当前真实配置值，不输出值本身。
  最终验证：完整 pytest **1171 passed**；typecheck、pip check、编辑器 lint 通过；
  秘密扫描 0 命中。RED/GREEN、迁移裁决及边界见
  [S1 日志](../superpowers/logs/2026-11-27-session-01.md)。
  仅自查，独立安全审查及 BUG-008 漏洞数据库审计未执行；G2 未放行。
  S1 后续接线进度由上方 S2 checkpoint 拥有。

- 2026-11-27 research 單位：在 `feat/research-harness-langgraph` 延續既有未提交角色卡，
  基準 `b435abe92f17da33dcb859fe62f7f127aedbd1cb`；保留其他既有修改。
  `research/nodes.py` 實作 discovery → technical → portfolio 的 LangGraph，
  各節點獨立 prompt、輸出 schema 必驗、執行前工具拒絕、總時限與累計 token 檢查。
  `schemas/research/` 為節點 DTO；不是既有 canonical `ResearchReport` 的替代。
  已宣告 research extra 並安裝 LangGraph；真實 LLM/provider 工具、數值來源比對、
  持久化審計及快照儲存接線仍待後續，現時只以注入 adapter 驗證。
  驗證：`tests/gabfin + tests/providers` 1151 passed；最後超時終止修正後
  research 聚焦測試 33 passed；`pip check` 與編輯器 lint 無錯誤。
  本輪自查；未執行獨立 reviewer，不視為 production 安全放行。

- Section / unit: **Part 2 即時主線進行中**。WU-7（provider routing）與
  WU-9（分析平面 + 三個端點 + 合約擴充）已提交並交接前端。分析平面的生產接線
  已於 `cd59fca1` 補上。G2 仍未放行。
- Checkout: `C:/Users/001/Downloads/GabFin-ai-trade`（repo 根目錄）。
  2026-11-27 起使用者指定只改 Downloads 內；舊 Desktop checkout 不再作工作位置。
  同日起原始碼由 `.worktrees/gabfin-s01` 提升至 repo 根目錄，路徑引用已改為根層相對路徑。
- Branch: `codex/s01-source-baseline`（GitHub 對應 `cgabrielck/BomFin` 的 `gabriel-dev`）。
- Current HEAD: `8cd7449`（`Rebase the repository on the current architecture`）。
  2026-11-27 原始碼由 `.worktrees/gabfin-s01` 提升至 repo 根目錄；legacy
  `backend/`、`web/` 舊前端、30 個 legacy 文件與 139 個 legacy 測試已移除，
  歷史保留在 BomFin 的 `legacy-full` 分支。根層重建後驗證：
  **1099 pytest passed**（tests/gabfin + tests/providers）、`npm run typecheck`
  與 `npm run build` 乾淨、**50 Playwright passed**。
  新增依賴宣告：`pyarrow`（tape）與 `jsonschema`（schema artifact 測試）。
- 前端交接狀態：`docs/handover/HANDOVER.md` 的 `stage: ready-for-ui`，
  任務卡 `docs/handover/ui-tasks/WU-9-ui.md`。Gemini 4 Carbon 可開始。
  **後端此時不可動 `apps/desk-web/src/**`。**
- 驗證：**2388 pytest passed / 4 skipped**（另有 4 個本輪之前即失敗的既有失敗，
  見 [issues](issues.md)）、**39 Playwright passed**、tsc --noEmit 乾淨。
- 詳細見 [progress](progress.md) 與
  [供應商執行計劃](../superpowers/plans/2026-11-27-massive-first-architecture.md)。
- WU-9 修正三個真實缺陷：
  1. `_timeframe` 用 `rstrip` 去掉數字、把單位留在 `unit`，導致 `1day` 完全無法解析。
  2. `_date` 在 macro 的 `try` 內被呼叫，日期格式錯誤被吞成 503 而非 400。
  3. `authorize`／`require_scope` 丟出的 `PermissionError` 未被捕捉，會變成 500。
- `cd59fca1` 修正第四個更根本的缺口：三個分析端點沒有任何生產路徑掛載
  （`analysis=None` 預設），且 `IndicatorPlane` 沒有任何 `BarSource` 實作。
  已補 `analysis/sources.py`、`analysis/runtime.py`、`tape.read_rows`，
  並讓指標平面在 venue 未知時拒絕計算。
- 前端交接機制（`docs/handover/`）與多模型分工邊界見 [decisions](decisions.md) D011。
- 04e 交付、量測與界線：[s04-core-acceptance](../audit/s04-core-acceptance.md)；
  evidence 在 [artifacts/s04-04e](../audit/artifacts/s04-04e)。
- 本機實測（04e）：**925 core／33 Playwright passed**。量測分兩個環境：
  API 與 quote trace 量自合成 TLS fixture；首屏與快取切頁量自 Vite dev server。
- 使用者已授權並上傳 source 至 `cgabrielck/BomFin` 的 `gabfin-s04d` 分支；原 main 保留。
- Freshness、trade bars、coordinator/recovery/replay、managed lifecycle、
  authenticated loopback stream 及 quote-only host 已交付。
- [工程票](../tickets/s03-stream/issues/02-market-state-recovery.md) 已完成；
  [G2 票](../tickets/s03-stream/issues/03-feed-evidence-g2.md) 保持未完成。
- 04b／04c／04d 交付報告見 [audit](../audit) 目錄。
- Next exact action: **等待 Carbon 完成 WU-9-ui**，之後後端做 diff 審查、整合、
  跑 pytest 與 Playwright、commit。Part 2 剩餘 WU-4 Futu bid/ask、WU-5 order book
  （**BBO 暫緩**，使用者 2026-11-27 決定）。`npm.cmd run build` 必須在 Playwright 之前。
  長駐 operator 入口與遠端部署仍待交付。
- G2 可以另作有界驗證；缺 channel／權益證據及未批准政策維持拒絕新入場。
- 不購買、不啟動交易、不部署；不重啟既有 OpenD。
- 實作／審查路由：[workflow](../agents/workflow.md)。

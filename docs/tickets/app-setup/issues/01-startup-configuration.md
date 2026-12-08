# 01：統一啟動與程序設定

Status: in-progress
Blocked by: None

交付：一個明確的 paper desk 啟動入口，使用共同的設定 parser；可信 bootstrap 將 broker 憑證只交 reader／executor 子程序，API 不繼承 APCA 設定。PowerShell 保留 build／TLS 包裝，doctor 保持唯讀。

規格：[主計畫第一批](../../../superpowers/plans/2026-12-04-app-setup-brief.md#第一批可日常使用的帳戶行情與研究)、[附件 Task 1](../../../superpowers/plans/2026-12-04-app-setup-brief-review-and-revision.md#task-1統一啟動與設定)。

- [ ] parser 明確列舉 Massive／LLM／FRED／paper 設定，原子拒絕格式錯誤、process 優先，錯誤不含值。
- [ ] 啟動入口保留 market-instrument、learning、origin、runtime／tape／TLS 等參數；缺外部設定不妨礙 offline／doctor。
- [ ] 以真實 spawn 證明 API 不見 APCA 憑證，executor 僅由可信 bootstrap 接收；錯誤、停止與重啟有界。
- [ ] 修正本機既有 .env 的三項阻塞，不輸出值；僅驗設定與唯讀資料，不重設帳戶。
- [ ] pytest 聚焦回歸、啟動入口驗證與必要獨立審查通過。

Base: 11d663397d2d063403cd3c0f2e02ec4f0a5f33dd；feat/research-harness-langgraph，原有 42 tracked／184 untracked，index 空。未將既有修改視作本票成果。

驗證命令：`.venv/Scripts/python.exe -m pytest tests/gabfin/execution/test_paper_preflight.py tests/gabfin/execution/test_ops_launcher.py tests/gabfin/execution/test_ops_process.py tests/gabfin/ops/test_env_loader.py tests/gabfin/ops/test_bootstrap.py -q`；新檔建立後執行。

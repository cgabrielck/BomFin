# S08 本地紙上 OMS 執行與交付（2026-11-29）

## 範圍與權威

沿用 system design §9、upgrade Tasks 11–12。使用者授權完成 S08.2，並縮減到有實質意義的關鍵行為驗證；撤回原計劃 3200+／600+ 測試數量及 21–30 小時估算。測試數量不是驗收目標。

本次已交付紙上 OMS、Alpaca paper REST adapter 及受控 HTTP 整合；使用者於 2026-11-29 明確選擇 Alpaca paper。沒有現場 broker 驗收、交易啟用或 G4 批准，不能稱作正式 paper trading 已啟動。按 plus-sections：持倉保護／啟動對帳／仲裁屬 S09，桌面帳戶及委託頁屬 S10，不列為 S08 編碼缺項。

## 實作裁定

- 正式規格優先：UNKNOWN 必須 lookup，不能因逾時、session 結束或查無資料而釋放預留。
- 訂單確認不是實現虧損；不直接扣帳戶 equity。保留已成交部位的資金／風險，直到未來持倉帳本有可信對帳。
- 意圖消費、outbox、預留、授權快照與審計同一 SQLite transaction；不使用獨立記憶體簿作權威。
- 同一 intent 全域唯一；同一內容及 decision 重試返回原記錄，任何內容變更拒絕。
- 客戶端不能以 approved=true 取得權限；OMS 重新呼叫 RiskService，消費與送出都核對 trusted policy／strategy approval。
- 關閉 session 只釋放從未送出的 reserved；UNKNOWN／已確認／部分成交持續對帳。
- 重啟回收從未送出的 reserved，send_pending 轉 UNKNOWN，維持穩定 client_order_id。
- 紙上 adapter 只持久化 acknowledgement，不捏造成交；無網路端點、無 live 模式。
- 不新增數值預設或繞過政策；既有 `config/policy.example.json` 維持 draft／null。

## T1–T13 對應交付

- T1–T3：`oms/store.py` 的 frozen OutboxRecord、SQLite additive schema、持久化預留與不可變 history/events/authorization。由首次開庫建表，不改既有共用 migration 版本。
- T4–T6：`oms/engine.py` 的 consume_intent、trusted approval、account-wide risk 重估、唯一意圖與 transaction 回滾。
- T7–T9：dispatch、record_event、reconcile/reconcile_all、expire、close；account/session 與 token fencing、lease heartbeat。
- T10–T11：`tests/gabfin/execution/` 真實 RiskService／SQLite／本地 PaperBroker 整合，包含並行、崩潰、回覆遺失、部分成交、重複事件、失敗回滾。
- T12：缺 strategy approval 預設拒絕；PolicyVersion／trusted hash 沿用 risk/policy.py，不另建不相容政策 schema。
- T13：本文件記錄操作與限制；最新驗證由 `docs/memory/execution.md` 擁有。

## 狀態與帳本

`reserved → send_pending → acknowledged / partial / filled / canceled / rejected / unknown`。
UNKNOWN 依原 client_order_id 查詢恢復，不建立新 key；沒有證據時維持預留並阻止新入場及尚未送出的訂單。

filled quantity 單調、不得超量；terminal 不倒退；拒單不能攜帶成交量。取消部分成交只釋放餘量。缺成交價不借用委託 limit price；同一 cumulative quantity 可保留既有可信價格。

預留計算採 Decimal；SQL 不使用 SUM(text) 轉浮點。account-wide 自有預留與外部 context 預留相加，可能保守重複計入；composition root 必須明確管理來源，尚未實作持倉重估／資金結算。

## 操作入口

- composition root 顯式建立 `OutboxStore(path)`、`OMSEngine(store=..., risk=..., clock=..., strategy_approval=...)`；`start(account_id=..., session_id=..., owner=...)` 取得 lease。
- consume_intent 只接受 server-assembled intent/decision/context。dispatch 需顯式注入 adapter；對帳與 heartbeat 由持有 lease 的執行程序呼叫。
- `PaperBroker(path, clock=..., environment='paper')` 為本地模擬接單，不接外部 broker。外部 timeout-after-acceptance 以受控故障驗證。
- 唯讀查詢：`.venv/Scripts/python.exe -m gabfin.oms --database runtime/oms.sqlite --account ACCOUNT_ID`；不存在的 DB 拒絕，查詢不建表／不啟動 executor。
- 執行與 paper DB 路徑由呼叫端明確提供；未自動掛載桌面 API、未修改長駐服務。

## 驗證與剩餘界線

聚焦 RED→GREEN：原子預留、並行同意圖／不同意圖、授權撤銷、UNKNOWN 保留、恢復 fencing、部分成交、terminal、對帳、唯讀 CLI。
完整 Python 回歸與自查結果見 execution checkpoint；未派子 Agent，未執行獨立審查，不將自查改稱獨立審查。

2026-11-29 續作已新增 `oms/alpaca.py`：顯式 PaperConfig 與固定 `https://paper-api.alpaca.markets`、禁止 redirect／live、單次 HTTP request 不盲重試；submit／client-key lookup／broker-id DELETE 由測試 transport 驗證。HTTP 204 不算取消證據，502／429／422 等回應保留 UNKNOWN；沒有真實 broker 現場驗收。

OMS cancel 已接本地與 Alpaca adapter；從未送出的單本地釋放，其他單先持久化 UNKNOWN，只有終態證據釋放餘量。推播成交早於取消回覆時保留成交終態。REST 事件保留真實本地 received_at／available_at；相同 dedup key 只允許本地接收時間不同，券商事實不同仍拒絕。

帳戶延伸：`capture_account(expected_account_id=..., instrument_lookup=...)` 讀 account／positions／open orders，再重讀 account 核對；限制擷取時間，拒絕不完整 500 單頁、未知／重複持倉、非 USD／blocked／錯帳戶。`oms/account.py` 保存不可變快照並比對本地 cumulative fills、pending orders 與 signed positions；UNKNOWN／外部手動單／缺單／持倉不符皆不放行。非原子 REST 觀測不能保證跨端點瞬間一致，不會因比對成功而釋放預留或自動啟用 runtime。

真實 paper 帳戶驗收仍未進行；持倉結算、停損保護與 runtime 接線按 S09 接續，UI 按 S10。多主機／網路分割下的嚴格單執行者保證未提供；本地 lease 只能 fencing DB 操作，不能撤回已在外部執行的請求。所有 UNKNOWN 仍需穩定 key 對帳，不能宣稱分散式 exactly-once。

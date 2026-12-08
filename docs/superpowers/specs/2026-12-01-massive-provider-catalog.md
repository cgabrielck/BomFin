# Massive 股票與期權資料規格

日期：2026-12-01。使用者已同意三個 session 分段實作；本規格記錄該設計。

## 權威與範圍

`massive_WebSocket_plug_in_guide.md` 是代理協定權威；既有 provider、MarketCoordinator、tape、訂閱 planner 與桌面是整合基礎。股票及期權同一輪交付資料與研究；期權交易不在範圍內。文件所述支援、Key 授權、頻道實際資料及交易資格是不同證據，不互相推定。

## 規格索引

採人工核對的結構化 catalog 加文件 SHA-256，不以任意 Markdown 自動推導 API 語意。catalog 記錄來源行區段、已明示端點、限制與驗證狀態；日常載入只讀小型 JSON。離線 check 比對來源 hash，變更必須重新核對，不能只更新 hash 就宣稱協定相容。來源 hash 與 catalog 內容 hash 分開。catalog 不含主機憑證或 Key，不授予 entitlement。

股票格式為 `Q.AAPL`／`T.AAPL`／`A.AAPL`／`AM.AAPL`；期權格式為 `Q.O:SPY261218C00650000`／`T.O:...`。不得使用先前摘要錯寫的 `O:Q.`。期權 A／AM 的具體支援以來源及現場證據分開記錄，不因股票支援就宣告已驗。

## 授權及資源

每 Key／節點由單一 market owner 管理 WS，股票期權共用參數額度；每合約每頻道各一份，不能沿用按 underlying＋expiry 去重計費。planner 修正在 Session 2。`/my-license` 決定 products、期限、流量、參數、連線與 REST QPM；本機設限與授權取較小值，不假設雙訂閱。未知授權不得當作拒絕或有效；失敗不得沿用舊成功。

REST 共用每分鐘額度，股票與期權各最多 10 個同時執行；混合請求同時占兩池，固定順序取得以免 deadlock。Session 1 在單一 shared client 內保證；其他程序／裝置仍受供應商合計限制，Session 2 組裝不得另建獨立 limiter 冒充共享。重試僅限 GET 暫時性 503，最多三次總嘗試，尊重有界 Retry-After，過大等待直接拒絕；每次重試計入 QPM，等待時釋放 semaphore。429 不盲重試，401／403 不重試。

## 資料及使用者功能

期權 REST 分頁固定原節點並移除所有 Key 參數，gzip 正確解碼且有解壓大小上限。當前快照 Greeks 不是歷史 Greeks；缺欄位保留 unavailable；OI 保留上一交易日語意。snapshot 不冒充完整歷史分鐘線。來源與 available_at 必須留存。

Session 2：reference／chain 快取依 source、symbol、filters、時點隔離，chain 截斷明示；持倉及保護優先，有限合約選擇具確定性；行情先持久記錄再發布，缺口阻止新入場，保護不依賴研究或 LLM。股票及期權顯示既有桌面，空資料、未授權、stale、partial 各自明示。

## 驗收

離線檢查 catalog 與文件同步、正確頻道格式、雙資產授權隔離、共用 quota、各產品併發、503 Retry-After、憑證不外流。混合 WS replay、去訂閱／重連／gap、期權 tape 與桌面端到端由 Session 2 驗收。真實 ACK 不代表收到事件，歷史錄製不代表目前權益。離線工作不依賴真實 Key；只在現場驗證時需要。

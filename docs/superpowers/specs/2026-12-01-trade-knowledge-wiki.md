# 交易知識 Wiki 規格

日期：2026-12-01。沿用現有 ResearchRuntime、LangGraph、Harness、ResearchStore、EvidenceItem 與治理流程。

## 目的與選擇

從成功、虧損、拒單與資料故障保存可追溯經驗，減少模型反覆讀整份文件。使用獨立 `runtime/wiki.sqlite`、append-only 版本與內容雜湊；先採確定性索引與有界查詢，不新增向量服務或另一套 agent framework。Wiki 可從來源重建，但原始交易／研究證據必須另外保留，不能因刪 Wiki 丟失唯一證據。

## 確定性 outcome

Session 1 產生 frozen TradeOutcome DTO；這是內部投影，不取代 canonical ResearchReport。從單一唯讀 OMS SQLite snapshot，依 account 與 cutoff 萃取入場批次、退出、原始 authorization 與 history 引用。來源不存在不得建立空 OMS 庫，不寫入 OMS，不取得 executor lease。

累積成交量與均價使用 Decimal，先按批次計算 gross realized P&L；沒有可靠費用則 net P&L 為 null，沒有可信行情路徑則 MAE／MFE 為 null。不能用委託限價代成交價。UNKNOWN、未終結入場、缺退出均價及對帳不明確必須保留限制，不當成虧損或已平倉。每筆同時記錄 source digest 與 available_at；當前可變累積列不能重建歷史 cutoff，cutoff 早於批次最新 audit 的批次先排除，Session 3 如需精確歷史重建再以 immutable events 實作。

ORB claim、risk basis 與行情附加證據各自有來源與時間；缺失明示，不從別的資料庫名稱猜測或把目前基準當歷史基準。部分 exit 與 short 歸因依既有 oms_exits 綁定，禁止 SQL SUM(text) 浮點運算。

## 研究整合

現有 discovery→technical→portfolio 圖保留。新增可選 postmortem job／圖，沿用同一 ResearchRuntime、角色卡、schema 驗證、預算、工具白名單及 Harness，不強迫每次一般研究都做復盤。現有 runtime、model、jobs 角色限制須一起核對；不是只新增 YAML 就能執行。

所有 Wiki 檢索先在 server cutoff 凍結至 ResearchStore，模型工具仍只接受空物件，不能任意指定路徑或即時讀最新 Wiki。TradeOutcome 引用映射成快照 EvidenceItem ID，不能拿 order UUID 直接冒充已註冊 evidence。Harness success 代表結構、引用、預算通過；數字另由確定性 validator 核對，不宣稱已證因果。

## 儲存與推論

頁面包含版本、topic、claim、supporting／counter evidence、生成與可用時間、prompt／model／schema／tool 版本。新版本不得覆寫舊版本，矛盾、負結果與樣本數均保留。分類碼可版本化擴充；假突破／停損過緊是待驗假說，不能僅由虧損自動當成根因。

只存必要去識別資料；owner／account 隔離。索引及頁面有 byte／筆數／token 上限，禁止整庫塞 prompt。成功模型輸出經應用層寫入，模型沒有寫庫工具。

## 治理及驗收

Wiki 假說是草稿；獨立的人為提交／批准走既有 HarnessProposal／Governance。驗證引用不可變 experiment artifact、版本、baseline、walk-forward 與成本假設。批准與離線驗證都完成後才可依既有部署關卡切版。現有 daily kernel 不足以證明 ORB 分鐘或期權策略有效，這些假說保持 unsupported，不造測試通過。

驗收包含 partial／UNKNOWN／重啟／費用缺失、source hash 衝突、未來引用、owner 隔離、模型捏造數字、提示注入、跨庫寫入失敗後冪等恢復。Wiki 或 LLM 故障不能阻塞持倉保護，不能寫 policy 或送單。

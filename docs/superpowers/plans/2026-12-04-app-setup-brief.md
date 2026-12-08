# GabFin 完成設定與功能驗收

目標是完成 GabFin 的實際接線與設定，讓使用者能啟動 App，日常使用已確認的功能，並使用 Alpaca paper 帳戶驗證既定交易流程。使用者已接受本計畫並授權開始，現由第一批依序實作。

[技術審閱與工作單位附件](2026-12-04-app-setup-brief-review-and-revision.md) 擁有 loader／publisher／訂閱／成本等約束與依賴；實作狀態由 [execution](../../memory/execution.md) 與工作單位票據記錄。

## 範圍

- 完成既有系統的設定、接線與實際功能驗收；以 [已確認需求 U01–U25](../specs/2026-11-25-gabfin-system-design.md#2-使用者確認需求-u) 為基礎，逐項核對可用程度。
- 涵蓋登入、股票／期權行情與鏈、宏觀資料、動態候選、LLM 研究、聊天、帳戶／委託畫面與獨立 paper 控制；各項的完成條件在規劃中補齊。
- 將 Alpaca paper 的可信資金、持倉、未成交委託與資料時間，接到帳戶畫面、研究快照、風控與執行對帳。研究只取得必要的唯讀資料；交易流程使用已批准 policy 與獨立控制。
- 沿用已有股票策略與數值批准，並查清執行所需的 factory、registry、market／calendar／risk basis／budget 接線；已批准不等於已安裝或已驗收。
- 保留資料來源與時效標籤、缺資料處理、重啟恢復及委託 UNKNOWN 語意；以實際操作路徑驗收，不能只用 fixture 測試代替。
- **本次完成既定 V1 全部功能。** 使用者已於本輪選定：股票自動 paper，加上期權行情／期權鏈／研究；股票做空、PRE／REGULAR／POST 及日內／數週持倉均保留。

## 本輪範圍之外

- 新增 SPY 期權自動 paper 下單留在原期權計畫，不作本輪 V1 完成條件；真實資金交易維持既有未啟用邊界。

## 帳戶／風控資料的意思

`.env` 憑證 → Alpaca paper API → 有來源與時間的帳戶快照 → 帳戶畫面／唯讀研究／獨立風控與 OMS。

帳戶快照包含資金、持倉及未成交委託。風控還要讀取已批准的單筆風險、當日虧損／回撤上限、既有曝險與預留；API key 本身不包含這些事實。

## 已知狀態

- 2026-12-04 唯讀檢查：兩項 APCA 憑證已填；缺 APP_ENV、APCA_PAPER 非精確小寫 true，另外存在未使用的 APCA_End_point 混合大小寫鍵。後者使 dotenv parser 原子拒絕，前兩者使 paper config 驗證失敗；修 parser 不等於帳戶可用。離線重現由附件 F1 擁有；未輸出秘密值，尚未連線驗證帳戶。
- `scripts/start-desk.ps1` 的 `.env` 載入清單目前只有 Massive／LLM／FRED，沒有 APCA／APP_ENV。另有 paper_preflight loader，但需查清實際啟動器如何使用。
- 已有批准的首個部署策略為 ORB SPY long／regular；既定 V1 還包含 long／short、其他時段及波段能力，不能用單一 ORB 的驗收代替所有功能。既有數值／paper 批准由 [paper acceptance](../../runbooks/paper-acceptance.md) 擁有。
- 研究 portfolio 所需的單一標的最大權重，還需每倉可信市值／集中度映射；現有 AccountCapture 並未保留每倉 market_value。policy limits 由批准設定提供，並非向 Alpaca 讀取。
- 先前現態自查的測試、供應商驗證、兩項研究缺陷及尚缺接線見 [readiness 檢查](../../audit/2026-12-04-project-readiness.md)。該報告中的 Alpaca 設定缺失為較早的檢查結果，現況以上述本輪 presence check 為準。
- 已完成啟動、帳戶 reader、研究 capture 與 paper composition 的首輪唯讀依賴調查；計畫期間不修改應用或 `.env`，不啟動服務／交易。

## 交付方式

**分階段開放使用。** 使用者已選定：每批功能通過實際驗收後即可使用，並持續補齊整個 V1；不等待全部功能完成才開放。首個 ORB paper 閉環通過既有啟用條件後可開始累積觀察，同時完成其餘功能。

## 技術路徑

以使用者輸入 AAPL 並發起研究為例：啟動器明確讀取設定 → 唯一行情 owner 訂閱 → 歷史補至最近 finalized session → 凍結行情／指標／宏觀／必要帳戶與 policy 證據 → LLM 透過唯讀工具產出報告 → audit 與桌面呈現。帳戶缺失時保留可完成的市場研究，並明示 portfolio 缺口。

股票 paper 使用獨立執行器：讀取 broker 帳戶／持倉／委託 → 與 OMS／預留對帳 → 核對策略批准、行情、日曆及風險基準 → 策略 intent → 確定性風控 → broker → 帳本、持倉保護與帳戶畫面。Chat 可以發起研究及整理方案，交易控制保留在獨立控制區。

帳戶唯讀 observation 與 executor／controls state 分開保存並明確合成，不共寫一筆 desktop_view；各有來源、身份及時效。唯讀來源保留未映射的外部部位，執行對帳仍要求完整映射。APCA 秘密只交可信 reader／executor，API 與 Chat 不繼承。

動態行情需更新 adapter、coordinator／gateway 註冊及恢復流程；保留單一 owner、版本化目標／ACK／freshness 與配額，不能以部分訂閱成功作整體就緒。UI／研究不得踢掉保護／持倉訂閱，動態訂閱屬第一批必要工作。

| 交付單位 | 使用者能做甚麼 | 驗收重點 |
|---|---|---|
| 設定與帳戶 | 登入，查看真實 paper 資金／持倉／委託 | 設定確實進入服務、帳戶身份與資料時間一致；保留既有部位，不預設重設帳戶 |
| 完整研究與行情 | 分析任意清單，查看股票／期權行情與有證據的報告 | 修兩項 P1、歷史補新、動態訂閱、可信指標與資料來源；斷源明示缺口 |
| 主動候選與 Chat | 自動發現候選、持倉風險置頂、以自然語言發起研究 | 來源／TTL、初篩與深研、優先與預算、Chat 工具權限 |
| 首個股票 paper 閉環 | 使用已批准 ORB SPY long regular 並操作獨立 controls | factory／registry／唯一 executor、風控／對帳／partial／UNKNOWN／重啟與保護 |
| 補齊 V1 股票交易覆蓋 | 使用已驗證及批准的多空、三時段、日內與數週策略 | 既有日線 signals 接到 producer；short／margin、延長時段與跨日保護分別驗收；新版本沿既有批准流程 |
| 試驗與持續觀察 | 比較規則基準與 AI，檢查長期運作和成本 | 同資料／切分／成本、完整 trials、樣本外與回撤、現場觀察；區分實際與 replay 證據 |

交付單位組成下述三批；未通過的能力須明示狀態及原因，已驗收能力可以使用。長時間觀察與績效不能由一次啟動或 fixture 測試代替。

## 實作與驗收安排

### 第一批：可日常使用的帳戶、行情與研究

1. **統一啟動與設定。** 修三個設定阻塞，收斂 runtime 入口，列舉 allowlist 並依程序分派 APCA／行情／模型設定，保留現有參數。模型一般使用前接可信月預算／預留與價格 authority，價格未知只准明確有界的已授權診斷額度。驗收一次啟動可登入，重啟可恢復；doctor 仍只讀健康報告，秘密不進 UI／日誌或 API 環境。
2. **接通真實 paper 帳戶。** 可信唯讀 reader 釘選帳戶，發布 immutable 資金／broker 持倉／委託及額外估值證據，透過 DeskBridge 合成顯示；與 executor 狀態分開，不隱藏未映射外部部位。集中度以精確絕對市值／正 equity 計，>1 顯示實際超限而非缺資料。controls 另依 executor heartbeat／能力判斷，後端同步拒絕離線控制且回條有到期終態。驗收同次 capture 與畫面一致，斷線 stale，不重設／清倉。
3. **修復並補齊研究資料。** 從實際 build_research／DirectoryCapture 入口補最近 finalized 歷史、角色來源與 account／policy 映射，修復全部角色失敗與舊 tape 不補新；在保留 Massive provenance 下定義指標可計算語意。缺帳戶／資料仍可呈現已完成的市場研究及缺口。
4. **接通動態行情與報告畫面。** 由唯一 owner 完成版本化訂閱／配額及 recovery，股票／期權鏈與研究使用一致身份、資料位置及時間。Task 11 在第一批完成後，才驗 AAPL 與另一非預設股票的真實 quote、finalized history／指標、模型工具、snapshot／audit 及 UI，並驗期權行情／鏈／研究。第二標的未訂閱或指標仍全空只能記部分可用，不能把第一批標完成；故障案例另驗。

### 第二批：主動發現、Chat 與首個股票 paper 閉環

5. **主動來源及有預算的研究。** 在第一批預算 authority 上補來源自動匯入／更新、時間／TTL／去重、why-now、初篩／深研及持倉／使用者請求優先，核對 usage／價格版本／實際費用；超額延後。Chat 的月預算依賴不等待整個候選排程完工。
6. **自然語言研究。** 沿用 U13；同步受限 principal、server tool registry／ChatInput、自然語言模型流程及 UI，逐次核對 owner／scope／資源，保留八項交易／治理禁止能力。不能只加 capability enum，或沿用 owner principal 直接執行模型工具；研究 job 亦不得繞路輸出可執行意圖。§10.1 舊文字依已確認 U13 對齊，新增權限與模型成本均須驗收。
7. **安裝已批准 ORB。** 接實際 market ingress、可信 calendar／budget／risk basis、批准 artifact／registry、factory、唯一 executor／DeskBridge。先對帳，通過既有啟用條件後沿既有授權執行 SPY long regular；驗收 intent→風控／預留→broker→fill／帳本／保護，以及獨立 pause／resume／cancel 等控制。實際與 replay 證據分開記錄。

### 第三批：完成其餘 V1 交易與持續驗證

8. **補齊股票策略與時段。** 以既有日線基線及研究流程產生明確版本，接到 producer／factory；覆蓋做空／借券／margin、PRE／REGULAR／POST、日內與數週持倉、跨日保護／恢復及相反意圖仲裁。新版本依既有 U10／U20 帶具體證據供使用者批准；不把設定完成當成新策略已批准。
9. **AI 對照、可靠性與完整性。** 在相同資料／切分／成本下比較規則與 AI，保存 trials、樣本外與風險結果；完成私人遠端存取、Wiki／復盤／治理、通知、備份／恢復與操作文件等剩餘 U01–U25 追溯，遠端 CI 與必要故障演練。各功能留 source／test／實際操作證據及限制。

## 完成與審查標準

- 每批維護 U01–U25 功能矩陣，區分已可用、待驗證與受 provider／批准阻擋；整個 V1 完成時不得隱藏仍未交付的必要能力。
- 依專案 workflow，小步測試、整合里程碑檢查；金額／權限／交易／資料完整性變更保留 TDD 與一次聚焦獨立審查。前端 build 先於 E2E；實際入口測試避免只替 fixture 注入理想資料。
- 每批更新 checkpoint／操作方式／受影響記憶。保留混合工作樹，按工作單位整理與審查；不整庫直接 stage。本文沒有授權任意 push／外部部署。

## 後續關卡與尚未量得的資訊

- 具體新策略版本及績效部署選擇，放在第三批研究／提案關卡處理；原數值批准沿用。
- 真實帳戶身份、既有部位／委託與權益狀態在第一批唯讀驗證；若阻擋 ORB flat-account 前提，先報對帳原因與處理選項，不預設代為清倉。
- 行情／模型的持續時效、實際帳單及月預算餘額仍待量測；provider 限制若影響必要範圍，提出具體成本／功能取捨。
- 觀察窗口及策略績效驗收沿實際樣本與覆蓋制定；既有 20 個交易日是工程提案，尚未承諾固定天數。日常使用可先開放，長期觀察不冒稱已完成。
- 使用者已接受整體計畫並要求開始；各功能仍須依序實作及實際驗收，未通過的功能不標可用。

# 私人 HTTPS 與安全重連

S10 使用桌面瀏覽器、既有應用 session 與同源 HTTPS。不啟用 PWA／離線操作佇列。本機目前找不到 Tailscale CLI，未完成真實 tailnet 存取；以下為待操作驗證流程，不是已部署證據。

## 主機設定

1. 由 owner 安裝官方 Tailscale Windows 客戶端並登入私人 tailnet。只將工作台開放給自己的裝置／明確 ACL；不要用 Funnel 公開。
2. 統一 bootstrap 只監聽 `127.0.0.1:19443`，以 `.venv/Scripts/python.exe -m gabfin serve --mode paper --cert <cert> --key <key> --host 127.0.0.1 --port 19443 --origin https://<device>.<tailnet>.ts.net` 啟動。它依明確 allowlist 分配設定，API child 不接收 broker 憑證。憑證／私鑰不放 Git。
3. 私人 Serve 範例：`tailscale serve --bg https+insecure://127.0.0.1:19443`。只有 loopback 上游使用自簽憑證例外；瀏覽器必須驗證 Tailscale HTTPS。先以安裝版本的 `tailscale serve --help` 核對語法。
4. 應用 `allowed_origin` 與 Host 必須等於實際 `https://<device>.<tailnet>.ts.net`；不得接受代理 header 自動授權。現有 launcher 需要以 `--origin` 明確設定（見命令 help）。若 Serve 不保留期望 Host，先核對代理設定；不要關閉 ExactTlsOrigin。
5. 仍需短效單次配對碼；Tailscale 身分不取代應用 session。不要開 broker、行情內部 stream、OpenD 或 executor 端口。
6. 停用 Serve 用 `tailscale serve reset`，並核對 `tailscale serve status`。不使用 `tailscale funnel`。

## 帳戶與控制跨程序連線

- 桌面 launcher 讀取 `<runtime>/desktop.sqlite`；原有唯一 executor 以相同 DB 路徑、相同 owner UUID 建立 `DeskBridge`，傳入 `compose_paper_runtime(..., desk_bridge=bridge, desk_owner_id=owner)`。
- API 不啟動 broker 或 executor；沒有 publisher 時顯示 `executor_not_connected`。不得為展示數字而啟用交易。
- executor 在入場前消費控制；保護／對帳維持原路徑。命令有效期自 API 發出起算 10 秒，慢對帳也可能使其失效；操作者確認狀態後須以新命令重試，失效不重播。過期記錄同時寫入 executor 冪等帳本；重啟遇未確認命令保留 unknown。
- 信箱／通知寫入失敗會鎖存新入場暫停，保護仍執行；故障解除後須由 owner 明確 resume 並重新對帳。通知 enqueue 的資料庫鎖等待上限為 20ms，網絡送訊不在 executor 執行。
- 控制回覆 queued 表示等待 executor，不代表已暫停、恢復或取消；看重新讀取的伺服器狀態。取消後仍須券商終態證據。

## 告警

- executor 注入 `Notifier`（send 不在 executor 呼叫），僅 `enqueue`；獨立程序 `python -m gabfin.ops --database <alerts.sqlite>` 執行 drain。
- 獨立通知程序只讀 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`，不讀 broker 憑證；不要將值寫入檔案、log 或 URL 輸出。
- 每則告警附事件代碼、來源與觀測時間／age；不傳帳戶金額或模型文字。網絡結果不明不盲目重送。
- 本輪未向 Telegram 發送；真實收件驗證需 owner 配置與明確送訊授權。

## 桌面實機驗收（仍待操作）

- 私人 tailnet 裝置開啟 HTTPS，核對瀏覽器憑證與配對；不在 ACL 內的裝置不可訪問。
- 切換網絡、離線、回前景：控制停用，先 `/session` 再完整 `/v1/account`，不重播離線 POST。
- 使 session 過期：私人資料清除，重新配對後重讀狀態；舊 key 的未知命令不重送。
- 核對 API `Cache-Control: no-store`，browser bundle 無 broker／模型／Telegram secrets。
- G2／數值批准與現場 paper 未過前保留禁止交易。記錄實機結果，不以 Playwright 或模擬送訊代替。

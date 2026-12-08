# 桌面 4 位數 PIN 登入計劃（2026-12-01）

使用者已接受 4 位數 PIN 的風險，並要求直接實作。本計劃只覆蓋登入與本機設定，不改交易、行情或研究邏輯。

## 範圍

1. 後端
   - `SessionStore` 在既有 `sessions.sqlite` 新增 `pin` 表，只存 16 bytes salt 與 scrypt 摘要，不存明文。
   - `set_pin(pin)`：僅接受 4 位 ASCII 數字；改 PIN 後撤銷所有既有 session。
   - `issue_session_with_pin(pin)`：與 `/pair` 共用同一個失敗計數與鎖定視窗。鎖定中即使 PIN 正確也拒絕（已接受的風險）。
   - `POST /login`：沿用 `/pair` 的 Origin 完全匹配、無 query、同一組 HttpOnly／CSRF cookie。
   - `/login` 納入 `no-store` 私有路由。
2. 本機設定
   - `scripts/desk-server.py --set-pin`：互動輸入兩次，不走命令列參數，避免留在 shell 歷史。
3. 前端
   - 登入欄位仍標示「配對碼」（既有 e2e 依賴此 label）。輸入剛好 4 位數字時呼叫 `/login`，否則呼叫既有 `/pair`。
4. 驗收
   - pytest：正確／錯誤 PIN、格式錯誤、未設定 PIN、鎖定、改 PIN 撤銷 session、Origin／query 拒絕、PIN 不以明文落地。
   - 既有 `tests/gabfin/test_session_auth.py` 與相關 API 測試不得回歸。
   - 現場：本機 `--offline` 伺服器以 curl 實測 `/login`。

## 不在本次範圍

- 多 Origin 允許清單（目前 `--origin` 仍為單一值；Tailscale 或 LAN 各用一個 origin 啟動）。
- 依來源裝置分開計數（與「不以 IP 做身分」規定衝突，未實作）。
- 真實 Tailscale／LAN 裝置測試需要你的裝置，尚未完成。

## 風險紀錄

- 4 位數 PIN 只有 10,000 種組合。全域鎖定 15 分鐘、10 次失敗後，正確的人也會被擋。
- 此風險由使用者於 2026-12-01 接受。

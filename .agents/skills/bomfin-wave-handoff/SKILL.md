---
name: bomfin-wave-handoff
description: Post-wave verification, zero-hallucination audit, memory synchronization, and next-agent handoff generator for BomFin/GabFin. Trigger when finishing a wave/ticket or before switching chat sessions or coding agents.
---

# BomFin Wave Handoff（收工驗收與記憶同步技能）

當一個 Wave 或工單實作完成、準備向 Owner 匯報或移交給下一個 Agent 前，必須按順序完成以下 4 個步驟。

## 強制執行步驟

### Step 1：零幻覺實跑驗收（沒跑完嚴禁報 Pass）
依本輪修改範圍，在 Windows PowerShell 5.1 實際執行對應指令並記錄真實 Exit Code 與通過數（指令分隔一律用 `;`，禁止 `&&`）：

- **後端 Swing（Wave 1 / Wave 4）**：
  ```powershell
  $env:PYTHONPATH = 'services'; .\.venv\Scripts\python.exe -m pytest tests/gabfin/swing tests/gabfin/ops tests/gabfin/execution -q; git diff --check
  ```
- **前端 Desk-Web（Wave 2）**：
  ```powershell
  npm.cmd run typecheck; npm.cmd run build; $env:CI = '1'; npx.cmd playwright test tests/e2e/swing-auto-desk.spec.ts tests/e2e/secure-market.spec.ts tests/e2e/chart.spec.ts; git diff --check
  ```
  並以 Python 一行驗證 `apps/desk-web/src/app/styles.css` 無 UTF-16 BOM 且 `linear-gradient`/`radial-gradient` 出現次數為 `0`。
- **回測工作室（Wave 3）**：
  ```powershell
  $env:PYTHONPATH = 'services'; .\.venv\Scripts\python.exe -m pytest tests/gabfin/backtest_studio tests/gabfin/strategies -q -p no:randomly -p no:cacheprovider; git diff --check
  ```
  必須額外確認：零 `gabfin.oms` 匯入契約測試通過、20 切點 Prefix-Invariance 通過、Holdout 考卷消耗狀態正確。
- **若重啟過本機服務**：驗證 `runtime/logs/desk-daemon-err.log` 為 `0 bytes` 及 `gabfin doctor --runtime runtime` 結果。

### Step 2：同步專案記憶檔（嚴守 `AGENTS.md` 紀律）
1. 編輯前**必須重新讀取**目標記憶檔，避免覆蓋其他執行緒改動。
2. 僅更新受影響的檔案：`docs/memory/execution.md`、`docs/memory/tasks.md`、`docs/memory/decisions.md`、`docs/memory/issues.md`。
3. 每個記憶檔維持 **80 行以內**；只寫已驗證事實與具體路徑，**禁止貼原始日誌、程式碼、憑證、API Key、Telegram Token 或 Pairing Code**。
4. 嚴格區分「已實測驗證」與「未實測假設」。

### Step 3：Git 安全紅線確認
- 執行 `git status --short` 列出本輪實際更動檔案。
- **未獲 Owner 在當前對話明確指示前，嚴禁執行 `git commit` 或 `git push`**。

### Step 4：輸出精煉收工報告 ＋ 下一手 5 行啟動指令
以繁體中文輸出：
1. **本輪完成項目**（具體檔案路徑與行為改變）。
2. **實測驗證證據**（指令、真實通過數、Exit Code）。
3. **踩過的坑與遺留風險**（若有）。
4. **下一手 Agent 啟動指令**（5 行內可複製 Prompt，指名下一個 Wave／工單與必讀檔案）。

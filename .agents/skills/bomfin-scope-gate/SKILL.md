---
name: bomfin-scope-gate
description: Pre-work scope auditing and conflict prevention gate for the BomFin/GabFin trading platform. Trigger before planning, editing, or refactoring any code in C:\Users\001\Downloads\GabFin-ai-trade to enforce single-wave focus, shared-file write locks, architecture boundaries, and hard engineering guardrails.
---

# BomFin Scope Gate（開工前範圍審核技能）

在修改 BomFin / GabFin 倉庫任何程式碼之前，必須先執行本技能，禁止直接動手寫 Code。

## 強制執行步驟

### Step 1：讀取單一真相來源（僅讀相關檔，勿整倉亂讀）
1. 閱讀根目錄 `AGENTS.md`。
2. 閱讀 `docs/memory/tasks.md` 與 `docs/memory/execution.md`。
3. 閱讀統一升級藍圖 `docs/superpowers/plans/2026-12-13-bomfin-unified-upgrade-plan.md`（優先核對第 1 節「覆蓋舊決定清單」與第 2 節「硬紅線」）。
4. 若任務涉及回測工作室（Wave 3），加讀 `handoff-backtest.md` 與 `docs/superpowers/plans/2026-12-09-institutional-backtest-studio-plan.md`。

### Step 2：現場工作樹與共享鎖檢查
使用 Windows PowerShell 5.1（指令分隔用 `;`，禁止 `&&`）檢查現場：
```powershell
git status --short; git branch --show-current
```
核對以下 **共享紅區鎖定檔** 是否有未提交之並行改動，若有則必須明示不得覆蓋：
- `apps/desk-web/src/app/App.tsx`
- `apps/desk-web/src/app/styles.css`
- `services/gabfin/api/strategies.py`
- `services/gabfin/swing/swing_executor.py`

### Step 3：單波次範圍裁剪（防範過度工程）
- 每次僅允許執行 **單一 Wave 內的 1–2 個明確工單**，禁止跨 Wave 順手重構。
- 若任務涉及自訂策略、DSL、新增指標或防過擬合審計，**必須歸口 `services/gabfin/backtest_studio/`**，嚴禁魔改 `services/gabfin/swing/backtest_gate.py` 另起爐灶。
- 確認是否觸犯明確排除清單（獨立影子撮合、商業化、日內當沖、期權／槓桿／做空、盤中 LLM 下單、新開第二條 Massive WebSocket）。

### Step 4：輸出「開工確認卡」並硬停止
以繁體中文輸出精簡確認卡（不超過 25 行），包含以下 5 欄：
1. **目標 Wave 與工單**：具體要做哪 1–2 項。
2. **檔案寫入白名單**：本輪唯一允許新增或修改的檔案路徑。
3. **明確不碰範圍（Out of Scope）**：本輪絕不改動的模組與共享檔。
4. **命中之專案紅線**：勾選本輪相關紅線（如 D016/D018 SQLite `?mode=ro`、零 OMS 匯入、`secure-market` 零 `localStorage` 行情快取、Massive 單 WS、`daily_bar_session_date()`、`styles.css` 零 BOM/零漸層/字體 `>=12px`、UI 禁用 `1.0x/0.5x`/Token/Plan B 字眼）。
5. **預計驗收指令**：實跑的 PowerShell 5.1 測試指令清單。

**硬性停止規則**：輸出「開工確認卡」後立即停下，**等待 Owner 回覆 `GO`** 才可修改任何檔案或執行寫入操作。

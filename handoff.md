# 已完成改动

- **分支、Worktree 與安全備份基線**
  - 建立本地安全備份分支 `backup/pre-stream-upgrade-20261211`（commit `bd5457b0`、tag `safe-baseline-20261211`，未 push）與升級分支 `feat/stream-stability-upgrade`。
  - 刪除 4 條舊本地分支（`feat/current-app-snapshot-20261209`、`t3/review-app-ui`、`t3/pull-rebase-npm-check`、`t3/pull-rebase-npm-check-1`）並清除 3 個舊 T3 worktree（`git worktree list` 僅保留主工作樹；本地保留 `feat/stream-stability-upgrade`、`backup/pre-stream-upgrade-20261211`、`feat/research-harness-langgraph`、`main`）。

- **實時行情長效穩定性四支柱升級（Plan A，已提交於 `feat/stream-stability-upgrade`：`3ea17a78`、`5a4cb883`、`0c9bb0c6`）**
  - **效能與熱路徑**：移除 `frozen=True` 模型冗餘 `.model_copy(deep=True)`、`_market_facts()` 改 $O(1)$ tuple、`internal_stream.py` 64KB `_send_batch()`、`desk-server.py` `health_loop` 移至 `asyncio.to_thread()`。
  - **斷線自癒與無限重連**：`MassiveWebSocket.__aexit__` 捕獲 `BaseException`＋`force_abort()`、`ping_interval=30, ping_timeout=60`、`16384` 佇列與 `_exiting_session` 溫和等待；前端 `live.ts`／`useMarketSubscription.ts` 改為無限有上限退避重連（最高 10s＋抖動）＋`online`/`visibilitychange` 喚醒＋30s 非破壞式游標靜默探針＋斷線期間 10s 背景快照保底。
  - **開機預載＋零斷線熱增量 `extend()`**：`desk-server.py` 開機合併 `candidates.sqlite` 與 `InstrumentDirectory.instrument_ids` 預載最多 20 檔已註冊美股；`adapter.py`／`coordinator.py`／`supervisor.py`／`generations.py`／`dynamic.py` 實作零斷線熱增量 `extend()` 與失敗自動回滾安全網。
  - **已驗證**：Python 22 組市場／串流＋全套 `tests/providers/` **`442 passed`**；實機開機預載 17 檔、熱增量 `NFLX` 僅 `528.3ms`（`gen=2 → gen=2`、`epoch_unchanged=True`）。

- **切換股票零卸載 ＋ 有界純記憶體前端快取架構（已建置上線，尚未 commit）**
  - 新建 `apps/desk-web/src/shared/cache/deskCache.ts`：嚴格零 `localStorage`/`sessionStorage` 寫入，統一管理 `deskQueryClient`、單調遞增 `sessionCacheEpoch`、15 分鐘快照 TTL、各項 LRU 上限（24 檔 K 線／新聞、30 筆快照、36 筆分析、60 檔代號解析、200 筆新聞翻譯、40 筆研究詳情），並於 `providers.tsx` 與 `ServerSession.tsx` 綁定登出／逾時／模式切換同步清倉。
  - `App.tsx` 將 `<StockDetail>` 改為 `key={sessionKey}`（切股零卸載 Lightweight Charts 畫布、換工作階段徹底重置，並於 `sessionKey` 變動清除 `aiDrawingsBySymbol`／`chartCommands`）；`StockDetail.tsx` 為 `<ChartInspector>` 掛 `key={symbol}`，並將 `/v1/account`、`/v1/strategies/breadth`、`/v1/options/analytics` 與共用 `chartAnnotationsQueryKey`（`ChartPanel.tsx`）接入 TanStack Query 去重。
  - `useCandidatesList.ts`、`useResolvedInstrument.ts`、`useMarketSubscription.ts`、`useAnalysis.ts`、`useResearchView.ts`、`StockNewsTab.tsx`、`SwingChartCanvas.tsx`、`IndicatorOverlay.tsx`、`backendText.ts`、`strategies.ts`、`universe.ts` 完成預熱解析、重返舊股 0ms 呈現、`useLayoutEffect` 同步畫布防閃影、單一狀態指標隔離、翻譯快取登出清倉與 `401` 統一過期廣播。

- **移除黃色「即時權益未驗證」標籤（做法二，已建置上線，尚未 commit）**
  - `apps/desk-web/src/features/market/StockDetail.tsx` 移除 `.quote-head-badges` 內琥珀色 `stock.unverifiedEquity` 膠囊（保留總經事件紅標），並讓 `market-source` 註腳依 `quote.entitlements.status === 'realtime'` 動態省略未驗證警示。

- **最新驗證與線上狀態**
  - `tsc --noEmit` Exit `0`、`npm.cmd run build --workspace @gabfin/desk-web` **`375ms`**（`dist/assets/index-z-14erV7.js`）。
  - Playwright 6 組 E2E（`secure-market.spec.ts` 含新增切股去重＋無黃標＋登出清倉測試、`market.spec.ts`、`cockpit-v34.spec.ts`、`bilingual_checkup_news.spec.ts`、`chart-overlays.spec.ts`、`chart.spec.ts`）：**`41 passed (5.4m)`**。
  - 線上站點 `https://desktop-btbr5sc.tail2a3fa4.ts.net/`（`127.0.0.1:19443` PID `38596`）`GET /` 回應 `200 OK` 並已載入新版 `index-z-14erV7.js`；記憶檔 `docs/memory/execution.md` 已更新。

# 踩过的坑

- **共享工作樹並行修改衝突（關鍵）**：另一個並行 T3 Code 執行緒同時在主工作樹修改了 `App.tsx`、`StockDetail.tsx`、`StockTabBar.tsx`、`ChatDrawer.tsx`、`styles.css`、`services/gabfin/api/strategies.py` 等檔案（例如將 `StockTabBar` 移至 topbar 並改為緊湊代號按鈕 `data-testid="stock-tab-${symbol}"`）。切勿覆蓋或回退這些並行變更，也不可單獨提交 `App.tsx`/`StockDetail.tsx` 造成跨檔案斷裂 commit。
- **`SwingChartCanvas` `useLayoutEffect` 執行順序**：將 `candles.setData`／`volumes.setData`／`extraSeriesRef` 改為 `useLayoutEffect` 防切股閃影時，建圖的 `createChart` 必須同步改為 `useLayoutEffect`，否則初次掛載時 `chartRef.current` 尚為 `null` 會導致畫布空白。
- **零卸載下父子 `useEffect` 競態**：`ChartPanel` 原本在父元件 `useEffect([instrumentId])` 清空 `indicators`，會晚於子元件 `IndicatorOverlay` 的 `useEffect` 執行，導致 `1m` 重訪舊股時把剛回傳的指標覆蓋清空；已透過合併 `{ instrumentId, lines }` 單一狀態＋非破壞式更新解決。
- **空 `keys` 漏清 `live` 狀態與登出前 Promise 寫回**：`useMarketSubscription` 切到 `1day`/`1week` 時 `keys=[]` 提早 return，曾導致殘留 `live.snapshot` 且退訂清倉監聽；另非同步翻譯／研究回傳若落於登出後會污染新工作階段，已改由獨立 `useEffect` 監聽清倉＋單調遞增 `sessionCacheEpoch` 防護。
- **Windows Worktree 目錄鎖定**：刪除舊 worktree `t3-36cd504d-2a4df80376154744` 時遭遇 Windows `Permission denied`，`git worktree prune` 已成功從 Git 解除追蹤，但磁碟殘留空夾需於鎖定釋放後手動刪除。
- **安全紅線**：`secure-market.spec.ts` 嚴格檢查零 `localStorage`/`sessionStorage` 認證／行情快取寫入，任何新快取都必須維持純記憶體且於登出／逾時瞬間同步清空。

# 待办清单

- [ ] **合併確認與原子化 Commit**：待並行 T3 Code 執行緒完成其 UI 重構與後端修改後，檢視 `git status`／`git diff`，將本輪前端快取＋去黃標變更與並行執行緒變更安全整併提交至 `feat/stream-stability-upgrade`（未經使用者指示前不執行 `git push`）。
- [ ] **視需要執行全量回歸**：若並行執行緒改動了後端 `services/gabfin/api/strategies.py` 或 `chat.py`，提交前補跑對應 `pytest` 與 `tsc --noEmit` / `vite build` 確認零回歸。
- [ ] **清理殘留舊 Worktree 空夾（可選）**：Windows 檔案鎖定釋放後，手動移除 `C:\Users\001\.t3\worktrees\GabFin-ai-trade\t3-36cd504d-2a4df80376154744`。
- [ ] **確認是否合併回主線或保留備份**：待實盤觀察 `feat/stream-stability-upgrade` 穩定後，決定是否合併至 `main`／`feat/research-harness-langgraph` 及是否移除本地備份分支 `backup/pre-stream-upgrade-20261211`。

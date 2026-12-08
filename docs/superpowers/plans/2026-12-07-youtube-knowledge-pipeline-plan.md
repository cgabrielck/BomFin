# 子計畫 1：YouTube 交易員零遺漏語音轉錄與本機分類知識庫

- **隸屬總計劃**：[2026-12-07-swing-copilot-master-plan.md](./2026-12-07-swing-copilot-master-plan.md)
- **涵蓋工單**：`SW-04`、`SW-05`、`SW-06`
- **日期**：2026-12-07
- **狀態**：`plan-ready`

---

## 1. 核心問題與使用者硬性要求

1. **禁止只靠 YouTube 內建字幕**：許多高價值實戰交易影片（特別是香港廣東話頻道如 JLaw）沒有人工字幕，或 YouTube 自動字幕對廣東話＋英文財經術語（如 `VCP`、`Pivot`、`Stage 2`、`RS`、`Stop Loss`、`EPS`）辨識極差，只靠 CC 字幕一定會漏集且內容殘缺。
2. **自動調用已安裝 Skill ＋ 本機 GPU 零成本補底**：
   - 本機已實測確認安裝 **`agent-reach` 1.6.1**（`C:\Users\001\.agents\skills\agent-reach\SKILL.md`，內建 `youtube` 渠道 `read / search / subtitle / transcribe` 及私有 `ffmpeg 0.8.1`）。
   - 本機已實測確認配備 **`NVIDIA GeForce RTX 4060 Laptop GPU`（8,188 MiB VRAM）**，完全足夠在本地以 CUDA 加速運行 **`faster-whisper large-v3`**，轉錄速度可達即時播放的 10–20 倍，且 **$0 API 費用、零配額限制**。
3. **逐集分類儲存於本機檔案**：每一集按「YouTuber ＋ 主題類別」存成標準化 Markdown 檔案與總索引，方便使用者親自閱讀，也方便任何本機 AI Agent（Codex / Claude / Antigravity）與 GabFin 內建研究員隨時檢索。
4. **由獨立 Sub-agent 負責處理**：抓取、轉錄、清洗、分類與筆記蒸餾交由專責 Sub-agent 分批執行，不阻塞主線程式開發。

---

## 2. 三層零遺漏轉錄架構（3-Tier Zero-Miss Transcription Pipeline）

每支目標公開影片一律依序通過以下品質閘門，確保 **100% 有完整可用逐字稿**（除非影片本身為私人/會員限定/已刪除）：

```
公開影片 URL
   │
   ▼
[Tier 1] agent-reach youtube read + subtitle（快速檢查人工字幕）
   ├─ 有「非自動生成」的高完整度人工字幕，且語言正確、文字密度正常 ──▶ 直接採納 (source: yt_manual_cc)
   │
   ▼（無字幕 / 僅有自動字幕 / 廣東話自動字幕亂碼或殘缺）
[Tier 2] 本機 RTX 4060 GPU 語音轉文字（主力保底，$0 成本）
   ├─ yt-dlp 只抓純音軌（bestaudio，不下載大影片檔）→ ffmpeg 轉標準 16kHz mono wav/m4a
   ├─ faster-whisper (model="large-v3", device="cuda", compute_type="float16" 或 "int8_float16")
   ├─ 關鍵防錯設定：
   │    • 廣東話頻道（JLaw）：強制 language="yue"（防誤判為國語），
   │      搭配繁體財經術語 initial_prompt（含 VCP、突破、均線、停損、樞軸點、相對強度 RS、Stage 2、量縮）
   │      ＋ OpenCC (s2hk / s2t) 統一轉標準繁體中文
   │    • 英文頻道（Minervini / Qullamaggie）：強制 language="en"
   │    • 一律啟用 vad_filter=True（濾除片頭音樂與靜音，防止 Whisper 重複幻覺）
   ├─ 寫入含時間戳逐字稿後，自動刪除暫存音檔節省硬碟空間 (source: local_faster_whisper_large_v3)
   │
   ▼（僅當本機 GPU/Whisper 例外失敗時）
[Tier 3] agent-reach youtube transcribe（雲端 Whisper 備援，需使用者另行配置 Groq/OpenAI Key）
```

### 合規與禮貌存取紅線
- **只抓公開影片**：絕不嘗試繞過付費會員牆、登入驗證、CAPTCHA 或平台反爬封鎖（亦遵守 `agent-reach` 紅線）。
- **節流與斷點續傳**：每支影片下載間隔隨機 2–5 秒，並透過本機 JSON/SQLite manifest 記錄已完成的 `video_id`（支援中斷後無縫續跑，絕不重複下載或重轉）。
- **獨立虛擬環境**：`yt-dlp`、`faster-whisper`、`opencc-python-reimplemented` 安裝在專案獨立工具環境（如 `.tools/yt-asr-venv`），**不污染** GabFin 交易主程式的 `.venv` 與鎖定依賴清單！

---

## 3. 目標 YouTuber 名單與抓取優先順序

| 優先級 | YouTuber / 來源 | 語言 | 核心流派與學習重點 | 首波範圍策略 |
|---|---|---|---|---|
| **P0（最優先）** | **JLaw（超績投資客 `@jlawstock`）** | 廣東話 / 繁中 | USIC 美國投資錦標賽冠軍；Minervini VCP、Stage 2 選股、量縮緊縮突破、嚴格停損與盈虧比、18 條贏家心法 | 先拉取**全部公開影片清單**並做主題分級，優先轉錄所有「策略／VCP／選股／停損風控／心態教學」正片，再視需要補齊市場週報與訪談 |
| **P1（同門原創）** | **Mark Minervini**（公開訪談 / 教學精選） | 英文 | SEPA 系統與 VCP 原創者、漸進式曝險（Progressive Exposure）、大盤轉折風控 | 精選 15–25 支高密度深度教學與訪談（避開重複短片） |
| **P1（高動能互補）** | **Kristjan Kullamägi（Qullamaggie）** | 英文 | 公開實盤紀錄；高動能旗形突破（Breakout）、財報跳空（Episodic Pivot, EP）、10/20 日均線追蹤停利 | 精選核心教學播放清單（Swing Trading School 系列與代表性復盤） |
| **P2（防禦／量化平衡）** | **美股量化波段與均值回歸代表公開課**（如 Larry Connors RSI(2)、Gary Antonacci 雙動能訪談） | 英文 | 彌補動能突破派在「震盪市 / 熊市」容易反覆停損的盲點，建立多環境互補認知 | 精選 10–15 支核心方法論影片 |

---

## 4. 本機檔案分類與儲存架構（供使用者與 AI Agent 共同讀取）

為了兼顧「Git 倉庫乾淨」與「本機檔案易讀易檢索」，採**雙層存放**：

```text
C:\Users\001\Downloads\GabFin-ai-trade\
├── docs/knowledge/traders/                      # ★ 人類與 AI 共同讀取的分類筆記與索引（乾淨 Markdown + JSON）
│   ├── README.md                                # 總導覽：怎麼查、所有 YouTuber 狀態表
│   ├── catalog.json                             # 全頻道影片主目錄與處理狀態（video_id / 類別 / 轉錄來源）
│   ├── jlaw/
│   │   ├── PLAYBOOK.md                          # JLaw 跨集蒸餾總手冊（選股/VCP/進出場/風控/心態）
│   │   ├── strategy-rules.json                  # 機器可讀規則卡（對接 Sub-Plan 2 回測引擎）
│   │   ├── 01-stock-selection/                  # 主題 1：選股條件、Stage 2、基本面與 RS
│   │   │   └── 2024-xx-xx_<video_id>_<slug>.md
│   │   ├── 02-chart-patterns-vcp/               # 主題 2：VCP 形態、緊縮、量能枯竭、樞軸點
│   │   ├── 03-entry-exit-execution/             # 主題 3：買點、分批止盈、均線追蹤出場
│   │   ├── 04-risk-position-sizing/             # 主題 4：停損設定、倉位反推、盈虧比與漸進式曝險
│   │   ├── 05-market-regime-breadth/            # 主題 5：大盤多空判斷、板塊輪動、何時空手
│   │   ├── 06-mindset-postmortem/               # 主題 6：交易員心態、紀律、常見初學者錯誤與復盤
│   │   └── 99-market-commentary-misc/           # 單期盤勢評論 / 雜談（低權重，不混入永久規則）
│   ├── mark-minervini/                          # 同上 6 大分類 + PLAYBOOK.md
│   ├── qullamaggie/                             # 同上 6 大分類 + PLAYBOOK.md
│   └── quant-swing-balance/                     # 均值回歸與雙動能參考筆記
│
└── runtime/youtube-transcripts/                 # ★ 原始逐集完整時間戳逐字稿（大檔放 runtime，不灌爆 Git）
    └── <youtuber>/
        ├── raw/<video_id>.srt.json              # 帶秒數時間戳的完整原始轉錄
        └── clean/<video_id>.txt                 # 清洗標點後的純文字全文（供精讀與引用核對）
```

### 每一集分類筆記檔案的標準格式（Frontmatter + 結構化內容）

每一集 `docs/knowledge/traders/<youtuber>/<category>/<date>_<video_id>_<slug>.md` 統一包含：
```markdown
---
video_id: "XXXXXXXXXXX"
youtuber: "jlaw"
channel: "@jlawstock"
title: "原始影片標題"
url: "https://www.youtube.com/watch?v=XXXXXXXXXXX"
published_at: "YYYY-MM-DD"
duration_seconds: 1234
language: "yue"
transcript_source: "local_faster_whisper_large_v3"   # 或 yt_manual_cc
category: "02-chart-patterns-vcp"
tags: ["VCP", "Stage2", "VolumeDryUp", "StopLoss"]
raw_transcript_path: "runtime/youtube-transcripts/jlaw/clean/XXXXXXXXXXX.txt"
verification_status: "extracted_unverified"          # 尚未經過 GabFin 回測前皆為 unverified
---

## 核心重點摘要（3–5 條白話版）
## 可量化交易規則（進場 / 濾網 / 停損 / 出場）
## 交易心態與初學者避坑提醒
## 關鍵時間戳引文（[MM:SS] 原話重點）
```

---

## 5. 接入 GabFin Harness ＋ LangGraph 的四層知識執行架構（Context Engineering）

> **核心問題**：數百集 YouTube 筆記與上百條交易規則絕對不能整包塞進 LLM Context——除了立刻爆掉 `Harness` 的 `max_input_tokens=20,000`（[harness.py](../../../services/gabfin/research/harness.py)）與每月研究預算外，還會引發「中間遺忘（Lost in the Middle）」與規則幻覺。
> 本架構結合 2025–2026 業界主流的 **Progressive Disclosure（漸進式揭露）＋ Hybrid Neuro-Symbolic（確定性規則下沉）＋ Node-Local Isolation（節點隔離檢索）**，直接對應 GabFin 現有的 `ResearchRuntime`（[nodes.py](../../../services/gabfin/research/nodes.py)）與 `WikiStore`（[wiki.py](../../../services/gabfin/research/wiki.py)）：

### Layer 0：確定性規則下沉到 Python（0 LLM Tokens，零計算幻覺）
- 所有能寫成數學公式的規則（JLaw / Minervini Stage 2 8 項樣板、VCP 振幅收縮比、量能枯竭倍數、52 週位置、RS vs SPY、硬停損與 1% 風險建議股數）**完全不由 LLM 計算**。
- 進入 LangGraph 之前，先由 Python 確定性引擎對凍結快照跑完一份輕量 **`ChecklistEvaluation` JSON 體檢表（約 250–350 tokens）**，清楚標明每一條規則 `pass / fail / missing` 與實測數值。LLM 只負責解讀語意、權衡脈絡與發現紅旗，不當計算機。

### Layer 1：模組化原子規則卡 ＋ 情境路由（Progressive Disclosure，每次僅注入 ~600–1,000 tokens）
- 把每位交易員的 `PLAYBOOK.md` 拆解為小顆粒的**原子規則卡（Rule Cards，每張 150–300 字）**，每張卡帶明確的 `card_id`、`category`（`01`–`06`）、`trigger_conditions`（觸發條件，例如 `stage2_pass AND volume_not_dry` 或 `spy_below_sma200`）與 `red_flags`。
- **條件式精準注入**：LangGraph 在進入節點前，根據 Layer 0 體檢結果和大盤狀態，**只自動帶入最相關的 2–4 張規則卡**（例如大盤走弱只帶「漸進式曝險 / 空手紀律卡」，不把多頭追擊卡塞進來干擾模型）。

### Layer 2：Harness 白名單唯讀檢索工具（本機 SQLite FTS5 ＋ `WikiStore`，按需展開）
- 在本機建立零外部依賴的 **SQLite FTS5 全文＋標籤索引**（索引所有逐集筆記與原子規則卡，不需重型向量資料庫即可做精準中英術語與概念查詢）。
- 透過 `Harness` 權限白名單開放兩個帶硬體積上限的唯讀工具給研究角色／Chat：
  1. `search_playbooks(query, youtuber?, category?, limit=5)`：只回傳命中的 `card_id`、標題、1 句摘要與 `evidence_id`（不回全文）。
  2. `read_playbook_card(card_id)`：模型需要深入核對某條特殊案例（例如「財報跳空處理」）時才按需調取單張卡片全文（硬限制 ≤ 1,500 字元），並強制經 `Harness.register_snapshot` 驗證 `evidence_id`，確保模型**絕不捏造沒讀過的交易員名言或規則**。

### Layer 3：LangGraph 角色微上下文隔離（完全沿用 `nodes.py` 設計）
- 每個節點只看自己領域的規則子集，不跨節點傳遞長對話歷史：
  - `discovery` 節點：大盤宏觀 ＋ `05-market-regime-breadth` 卡片（判斷現在適合進攻還是保守）。
  - `technical` 節點：Layer 0 `ChecklistEvaluation` ＋ 命中的 `01/02/03` 形態與買賣點卡片。
  - `portfolio` 節點：帳戶/風險基準 ＋ `04-risk-position-sizing` 停損與曝險卡片。
  - `postmortem` 節點：歷史 OMS 損益結算 ＋ `06-mindset-postmortem` 檢討卡片與 `WikiStore`。
- **Token 效果**：無論本機累積了 50 集還是 500 集 YouTube 知識，單次研究呼叫新增的規則上下文始終鎖死在 **~1,000–2,000 tokens** 內，既守住 HK$100/月研究預算，又大幅提升規則遵循精準度。

### 執行權限硬護欄
- **Wiki 與 Playbook 永遠只有研究與草稿權限（`execution_authority: none`）**；真正要自動化執行的規則必須輸出成 `strategy-rules.json`，交棒給 Sub-Plan 2 寫成純 Python 策略並通過 `daily-kernel-v1` 回測。

---

## 6. Sub-agent 派工與模型分工流程（嚴格避開 `claudeAgent` CLI $20 額度）

| 步驟 | 工單 | Sub-agent 角色 | 實際端點與模型檔次 | 交付物與驗收標準 |
|---|---|---|---|---|
| 1 | `SW-04` | ASR 工具建置工程師 | `codex / gpt-6.2-sol (high)` | 建立 `.tools/yt-asr-venv`（`yt-dlp` + `faster-whisper` CUDA + `opencc`），撰寫斷點續傳抓取/轉錄腳本 `scripts/yt_knowledge_pipeline.py`；對 JLaw 廣東話影片實測確認輸出繁中準確率與 VRAM 正常釋放 |
| 2 | `SW-05a` | YouTube 清單與批次轉錄員 | 腳本自動化 + `codex / gpt-6.2-sol` | 取得 JLaw 完整公開清單 `catalog.json`，篩選並批次完成所有教學類影片轉錄（3 層零遺漏），落盤至 `runtime/youtube-transcripts/jlaw/` |
| 3 | `SW-05b` | 逐集分類與結構化筆記員 | `antigravity / gemini-4-carbon (high)` | 逐集清洗術語、分類至 `01`–`06` / `99` 目錄並生成標準 Frontmatter Markdown 與 SQLite FTS5 索引；`catalog.json` 覆蓋率 100% 且無空白/亂碼檔 |
| 4 | `SW-06` | 量化策略蒸餾專家 | `antigravity / claude-opus-5-5`（走 AGY） | 跨集整合 JLaw + Minervini + Qullamaggie 核心筆記 → 產出 `PLAYBOOK.md`、原子規則卡（`cards/*.json`）、`strategy-rules.json` 並寫入 `WikiStore` 通過 schema/hash 驗證 |

---

## 7. 風險與防呆控制

- **Whisper 財經專有名詞誤認**：透過固定 `initial_prompt`（中英夾雜常用美股詞彙表）＋ Sub-agent 清洗階段對照上下文還原術語（例如「微CP」→「VCP」、「派位點」→「Pivot Point」），並在檔案中保留 `raw_transcript_path` 供隨時查核原句。
- **片數過多導致耗時失控**：先跑一次零下載的「全頻道元資料掃描（約 1 分鐘）」，依標題/長度/播放清單把影片分成「高含金量教學（先轉）」與「過期週報/新聞（排後或跳過）」，讓使用者在第一批 30–60 分鐘內就先拿到最核心的策略筆記。
- **防止盲信 YouTube 說法**：每份筆記 Frontmatter 強制標註 `verification_status: extracted_unverified`，唯有對應策略在 Sub-Plan 2 通過 `daily-kernel-v1` Walk-Forward 回測後，才會在策略實驗室升級標記。

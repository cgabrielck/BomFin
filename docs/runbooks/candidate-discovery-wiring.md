# 候選主動發現：整合接線說明

本文件說明 `services/gabfin/universe/{discovery,scheduler,composition}.py` 要怎麼接進
`services/gabfin/__main__.py`。這些模組是新的，未修改任何既有檔案（`git diff
services/gabfin/universe/` 為空）。所有改動都是新增檔。

## 1. 三個模組各做什麼

| 模組 | 職責 | 對外主要符號 |
|---|---|---|
| `universe/discovery.py` | 讀 Massive snapshot（唯讀），把 movers 轉成 `EvidenceItem` + `CandidateObservation` | `MassiveMoverSource`、`CandidateDiscovery`、`evidence_identity`、`observation_identity`、`why_now` |
| `universe/scheduler.py` | 排序、預算預檢、排入既有 research queue | `CandidatePriority`、`ResearchScheduler`、`rank_candidates`、`research_tier` |
| `universe/composition.py` | 串起上面兩者；提供給 `main` 呼叫的可組合 callable | `DiscoveryComposition`、`build_discovery_composition` |

## 2. 邊界（重要）

- **不開 socket、不讀憑證、不開 thread、不設 timer。** 整個模組沒有背景執行緒，
  呼叫端決定何時跑、跑幾次。
- **不自己持有錢。** 預算一律問既有的 `ModelBudget.check()`，不另建帳本、不自訂月
  上限、不自己定價格。
- **不自己跑研究。** 只呼叫既有 `ResearchJobs.enqueue(owner, instrument_id, role)`，
  不改其簽章。
- **不碰未來資訊。** 所有時間戳（`event_at`/`published_at`/`first_seen_at`/
  `available_at`/`observed_at`）都不得晚於呼叫端給的 `as_of`；naive datetime 一律拒收。
- **不改 `CandidateStore`、`EvidenceItem`、`CandidateObservation` 的既有契約。**

## 3. 接線（`services/gabfin/__main__.py`）

```python
from gabfin.universe.composition import build_discovery_composition
from gabfin.universe.discovery import MassiveMoverSource
from gabfin.universe.store import CandidateStore

# 這些物件在 desk 啟動時已經存在，不要另外建立
composition = build_discovery_composition(
    client=MassiveMoverSource(rest_get),        # 既有 Massive REST 讀取器
    store=existing_candidate_store,             # 既有 CandidateStore
    directory=existing_instrument_directory,    # 既有 instrument directory
    budget=existing_model_budget,               # 既有 ModelBudget（Task 10a）
    jobs=existing_research_jobs,                # 既有 ResearchJobs
    owner='system-discovery',
    holdings=lambda: current_holding_instrument_ids(),
    requests=lambda: current_user_request_instrument_ids(),
    model=budget_model_name,
)
```

`build_discovery_composition` 會：

- 用 `directory.resolve(symbol)` 取得 server-owned instrument identity（目錄不知道的
  symbol 會被略過，不會捏造身份）。
- 缺 `budget` 或缺 `jobs` 時**不會**報錯，composition 仍可發現候選，只是不排程，
  並在 `status()` 回報 `reason='not_configured'`、`schedulable=False`。

## 4. 怎麼在 async lifecycle 底下呼叫

兩種形式，都不會自己開 thread：

```python
# 已經在 event loop 裡
outcome = await composition.run_once(as_of=now_utc())

# 沒有 event loop
outcome = composition.run(as_of=now_utc())
```

`as_of` 必須是 aware UTC。建議由呼叫端在每輪開始時取一次
`datetime.now(timezone.utc)`，並且**同一輪內所有候選共用這個 cutoff**。

想讓它在既有背景迴圈裡跑，請由呼叫端排程，例如：

```python
# 呼叫端自己的排程；composition 本身不排程
while True:
    await composition.run_once(as_of=datetime.now(timezone.utc))
    await asyncio.sleep(interval)
```

## 5. 優先序與 tier

排序分三類：

1. 使用者明確要求（`requests`）→ class 0
2. 持有部位（`holdings`）→ class 1
3. 一般 movers → class 2

同類內依 score／change、再依 symbol 排序，結果穩定。

Tier：

- 使用者要求的候選 → `deep`（深研）
- 其他候選 → `screen`（初篩）

`outcome.scheduled.tiers` 會依 enqueue 順序給出每筆的 tier，UI／稽核可以用它確認
「使用者的要求沒有被當成一般 mover 靜靜處理掉」。

## 6. 預算與佇列怎麼被遵守

排程前先問既有預算：`ModelBudget.check(model=..., input_tokens=..., output_tokens=...)`。

- 預算不足 → 該筆不排程，記 `reasons` 裡的 `budget_exhausted`。
- 沒有月上限 → `cap_not_configured`，不排程。
- 價格未知 → `price_unknown`，不排程。
- 佇列拒收 → `queue_full`，不排程。

`input_tokens`/`output_tokens` 預設與 runtime 的 `BudgetedModel` 保留量一致
（20,000／4,000）。若部署端保留量不同，用 `ResearchScheduler(input_tokens=...,
output_tokens=...)` 明確指定——問錯的問題會讓預檢變成謊話。

排程用的是既有佇列自己的 `enqueue`，因此 queue 上限、owner、role 都照既有規則走。

## 7. 結果長相

```python
outcome.discovered          # 本輪發現的 evidence 數
outcome.skipped             # 被略過的列
outcome.scheduled.enqueued  # 排進既有 queue 的 job id
outcome.scheduled.tiers     # 對應的 tier: 'deep' / 'screen'
outcome.scheduled.deferred  # 被延後的筆數
outcome.scheduled.reasons   # 延後原因 token
outcome.reason              # 'completed' / 'no_candidates' / 'provider_unavailable' / 'not_configured'

composition.status()
# {'discovered': .., 'skipped': .., 'scheduled': .., 'deferred': ..,
#  'defer_reasons': (..), 'tiers': (..), 'reason': ..,
#  'schedulable': True, 'budget_known': .., 'budget': {...}}
```

## 8. 驗證指令

```powershell
.venv\Scripts\python.exe -m pytest `
  tests/gabfin/test_universe_discovery.py `
  tests/gabfin/test_universe_composition.py `
  tests/gabfin/test_universe_wiring.py `
  tests/gabfin/test_universe_scheduler_budget.py `
  tests/gabfin/test_candidate_universe.py `
  tests/gabfin/test_universe_api.py `
  tests/gabfin/test_universe_import.py `
  tests/gabfin/test_universe_directory.py -q
```

實測結果：**60 passed**（本模組 38 支 + 既有 universe 回歸 22 支）。
`test_universe_scheduler_budget.py` 用的是真的 `ModelBudget` 與真的
`ResearchJobs`，不碰網路。

## 9. 已知限制

- **只讀 snapshot，不是 tick 串流。** 來源是 Massive 的 snapshot movers 端點，
  每次呼叫取當下 movers 視窗；不是訂閱式增量更新。若要真正的推動式更新，需要
  `market/subscriptions.py` 那條線（Task 11），本模組不重複造。
- **快照的 `day.change` 單位由供應商決定。** 本模組記錄原值，不自行換算百分比；
  UI 要顯示時需先確認供應商語意。
- **沒有 provider usage 對帳。** 本模組只問預算「能不能付」，不記錄實際花費。
  供應商 usage 與費用對帳屬 Task 10a 的範圍。
- **研究角色的深度只表現在 tier。** `deep` 與 `screen` 目前都排 `discovery` 角色，
  因為既有 role 白名單只有 discovery／technical／portfolio，而 depth 參數不在
  `ResearchJobs.enqueue` 簽章裡。要真正分流到不同角色，需要先擴充既有 queue 契約。
- **冪等性靠 identity。** 同一個 provider minute 事實重複匯入會得到同一個
  evidence id 與 observation id，`CandidateStore` 因此不重複寫入。

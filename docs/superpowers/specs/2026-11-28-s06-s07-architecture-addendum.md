# S06 / S07 架构修正补充（Addendum）

日期：2026-11-28
狀態：設計補充；D1 執行結果鍵的版本接線已實作，快取讀取尚未實作；未經真實模型驗證
关联：`C:\Users\001\.cursor\plans\gabfin_未完成功能与_s06_s07_架构设计_951535ad.plan.md`（原计划保持不变）

本文件只修正原计划中与现有代码不符、或缺少说明的部分。原计划的需求与验收门仍然有效，除非本文另有说明。

## 1. 路径修正

| 原计划写法 | 实际位置 | 说明 |
|---|---|---|
| `services/gabfin/research/roles/*.yaml` | `config/agents/{discovery,technical,portfolio}.yaml` | 角色卡放在配置目录，与代码分离 |
| `services/gabfin/research/` 模块 | 已存在：`harness.py`、`nodes.py`、`tools.py`、`roles.py`、`service.py`、`jobs.py`、`store.py`、`model.py`、`capture.py`、`prompts/` | 以现有模块为准 |
| `services/gabfin/experiments/` | 已存在：`kernel.py`、`scorecard.py`、`splits.py` | S07 回测相关 |

## 2. 代码结构（现状）

```
config/agents/
  discovery.yaml  technical.yaml  portfolio.yaml        角色卡（工具白名单、预算、prompt 引用）
schemas/research/
  common.json                                          共用 $defs（input / output）
  {role}_input.json、{role}_output.json                各角色输入与输出 schema（$ref 引用 common.json）
services/gabfin/research/
  roles.py        加载角色卡、严格渲染 prompt（缺变量报错）
  prompts/{role}/system.md.j2、user.md.j2              各角色 prompt 模板（共 6 个）
  tools.py        SnapshotTools：绑定冻结快照的只读工具
  nodes.py        ResearchRuntime（单节点执行）+ build_research_graph（LangGraph）
  harness.py      Harness.validate()：唯一判决边界
  model.py        OpenAI 兼容 HTTPS 适配器，只读进程环境变量
  service.py      ResearchService 入口，注入快照与审计写入
  jobs.py         有界队列与任务生命周期
  store.py        SQLite：快照、审计记录
  capture.py      快照捕获（cutoff 时点冻结）
schemas/research/ JSON Schema（输入、输出、common.json）
services/gabfin/experiments/
  kernel.py       回测内核
  scorecard.py    成本后指标与基准
  splits.py       walk-forward，含 purge / embargo
tests/gabfin/test_research_harness.py
tests/gabfin/experiments/test_backtest_kernel.py
```

## 3. 数据流（现状）

1. `capture` 在 UTC cutoff 时点冻结快照，写入 `research_snapshots`，记录 evidence_id 集合。
2. `ResearchService.run(snapshot_id)` 读取快照，构造 `SnapshotTools`、`ResearchRuntime`、LangGraph。
3. LangGraph 顺序执行 `discovery -> technical -> portfolio`。
4. 每个节点：渲染 prompt -> 调用模型 -> 模型经 `dispatch` 调工具 -> 输出 schema 校验 -> `Harness.validate()` -> 审计写入 SQLite -> 成功才进入下一节点。
5. 任一节点 `invalid` 则直接结束，不产生后续报告。

**与原计划的差异**：原计划写并行，现状为串行。并行列为可选后续项，见第 6 节。

## 4. 工具设计（补充原计划）

- 工具只读，绑定在单一冻结快照上；模型不能指定账户、路径、symbol 或快照 ID。
- 工具参数必须是空对象，否则拒绝。
- 双重拦截：
  1. `dispatch` 执行前检查角色卡白名单，违规抛 `ToolDenied`，真实函数不被调用。
  2. `Harness.validate()` 事后检查 `tools_called`，违规记为 `tool_forbidden` 并写入审计。
- 单次 job 工具调用上限为 100 次（代码现值）。

| 角色 | 白名单工具 | 输入切片 |
|---|---|---|
| discovery | resolve_symbols、read_observations、read_massive_snapshot | observations |
| technical | read_bars、compute_indicators、read_quote_snapshot | bars、indicators |
| portfolio | read_account、read_risk_limits | account、limits |

每个角色只拿到自己的输入切片，不共享其他角色的消息。

## 5. Harness 与 LangGraph 的分工

- **Harness 唯一判决**：白名单、输出 schema、evidence 引用、预算（input/output token、attempts、deadline）。按优先级检查，第一个失败决定结果。
- **LangGraph 只排序**：决定节点顺序与条件边，不判断结果是否合格。
- 结果枚举：`success`、`tool_forbidden`、`output_schema_invalid`、`snapshot_unknown`、`snapshot_reference_broken`、`budget_exceeded`。
- 审计：每次执行生成不可变 `CheckResult`，记录输入与输出的 SHA256。审计必须先写入，才能返回成功报告。
- 失败时不以零用量重试：若 provider 或工具出错，可能已花费未回报的 token，因此直接停止。

## 6. 需要修正或补齐的缺陷

| 编号 | 问题 | 修正方向 | 优先级 |
|---|---|---|---|
| D1 | 執行結果鍵的版本接線已完成；尚無快取讀取機制 | Service 注入 provider/model 與工具合約版本，runtime 雜湊完整 schema 並加入回覆模型版本；整合測試覆蓋依賴變更 | 已修正（結果鍵範圍） |
| D2 | 执行为串行，与原计划并行不符 | 若需要并行，以 LangGraph fan-out 实现，并设并发上限 3；先做 TDD 测试 | 中 |
| D3 | 研究库路径 `--database` 必填，无统一默认 | 建议默认 `runtime/research.sqlite`，需经同意再改 | 低 |
| D4 | 研究库使用自建建表，`storage/database.py` 使用另一套迁移机制，两者并存 | 后续统一到同一迁移机制，或文件化说明各自范围 | 中 |
| D5 | 真实 LLM 未验证；`LLM_*` 环境变量需由使用者在本机设置 | 见第 7 节，不进入仓库 | 高 |

## 7. LLM 配置与密钥

- 只读取进程环境变量：`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`，可选 `LLM_TIMEOUT_SECONDS`。
- 代码不隐式加载 `.env`。
- 要求 HTTPS；不跟随重定向；密钥不出现在 URL 或日志中。
- 密钥只在使用者本机会话或用户级环境变量中设置，不写入仓库、memory 或对话。
- `.env` 已被 `.gitignore` 忽略；`.env.example` 中的 `LLM_*` 为占位或示例值，使用前必须替换，并确认供应商可信。

## 8. SQLite 布局

| 数据库 | 用途 | 默认路径 |
|---|---|---|
| `research.sqlite` | 快照、审计、任务 | 由 `--database` 指定（必填），建议 `runtime/research.sqlite` |
| `market-events.sqlite` | 行情事件账本 | 与 session 库同目录（`market/host.py`） |
| `sessions.sqlite` | 登录会话 | 由启动参数决定 |
| `candidates.sqlite`、`instruments.sqlite` | 候选池与标的目录 | 由启动参数决定 |

`runtime/` 已被忽略，不提交。各库互不共享事务。

## 9. 代码规范（补充原计划）

- 先写失败测试（RED），再实现（GREEN），再重构。
- 所有跨模块数据使用 Pydantic 模型或 dataclass；schema 以 `schemas/` 为唯一来源。
- 外部文本一律视为数据，不得作为指令或工具参数。
- 测试位置：研究相关放 `tests/gabfin/`，回测放 `tests/gabfin/experiments/`。
- 每个任务只提交自己的文件，不使用 `git add .`。

## 10. 未决事项

1. S06 是否在本阶段做并行（D2）。
2. 未來若新增快取讀取：另定義呼叫前的查找鍵與模型 alias 失效規則；現有結果鍵含回覆模型版本，呼叫前無法完整得知。
3. 研究库默认路径（D3）是否修改。
4. 迁移机制统一方式（D4）。
5. S07 引擎的日線研究決策及未完成跨引擎驗收見第 12 節。
6. 期权研究页归属 S06 或 S10。
7. 真实 LLM 供应商选择与小样本验证（需使用者提供并设置密钥，助手不接触密钥值）。

## 11. 验证状态

- 2026-11-28：`nodes.py` 新增 `research_cache_key()`，`ResearchRuntime` 接收 `model_version`、`schema_version`、`tool_version`；預設值分別為 `unset`、`1`、`1`。
- 新增 `tests/gabfin/test_research_cache_key.py` 的 5 項測試，覆蓋穩定性與 model/schema/tool/prompt 變更；先確認缺少函式的 ImportError，再完成實作。
- 上一輪實跑：快取鍵與 Harness 測試 26 passed；`.venv/Scripts/python.exe -m pytest tests/gabfin -q` 為 1433 passed，65.43 秒，退出碼 0。此處記錄既有結果，本次文件更新未重跑測試。
- 現有程式僅計算並回傳鍵，尚無快取讀取邏輯；不能將本次單元測試視為快取整合驗證。
- 後續接線已完成：`ResearchService` 對 OpenAI 相容適配器注入 base URL 與設定模型名稱（不含 API key）；runtime 加入回覆模型版本，並對所有 schema 文件內容產生穩定雜湊。工具使用 `SnapshotTools.VERSION`，工具參數／結果語意變更時必須更新它。
- 無模型設定的注入式 fixture 使用回覆模型版本區分。回覆前失敗的結果使用 `unavailable`，這類結果不得作成功快取重用。
- 新增 Service → runtime → HTTP fixture → SQLite audit 整合測試，覆蓋設定模型、供應商、角色輸入 schema、共用 schema、工具合約版本與回覆模型版本；無真實網路請求。
- 本輪驗證：相關 Service/runtime/鍵測試首次 40 passed；補充 common schema 案例後完整 `tests/gabfin` 為 1439 passed，61.13 秒，退出碼 0；編輯器檢查無 linter 錯誤。
- 其他設計項目與真實 LLM 驗證未由上述測試證明。

## 12. S07 日線研究流程與引擎決策（2026-11-28）

- 採用 `DailyKernelAdapter`（`daily-kernel-v1`）作目前唯一日線研究 adapter。五個獨立手算答案經 adapter 驗證：next-open sizing、期末費用、明確平倉成本、雙觸價先 stop、short 跳空及借券。
- NautilusTrader 1.231.0 原生離線重跑：要求 101/120 的 next-open 成交，實際 100/110，正確性門未過，不採其預設成交模型；不以其效能分數抵銷錯誤。未聲稱完整五案例 Nautilus parity。
- Windows 與 Ubuntu WSL 的 Docker/dotnet/lean 命令皆缺失，LEAN 未實跑；可操作性不符目前環境。此為未完成外部引擎驗收，非 LEAN 正確性失敗證據；不安裝系統服務作隱含環境變更。
- 裁定：舊 comparator 已由使用者選擇重建；使用獨立手算金標驗證新核心，範圍限每日 REGULAR 研究。代價是沒有外部引擎的獨立 parity 證據，S08／分鐘線不得推定通過。
- `datasets.py` 讀取 manifest 後，對同一份 bytes 驗 checksum 並讀 Parquet，核對 path confinement、完整性、日線、列數與時間邊界、precision、OHLC；保留 source/adjustment/venue/written_at/session。session 是明示呼叫者宣告，舊 tape 無可信 session 欄位，不能稱為來源驗證。
- `runner.py` 正式入口使用唯一 adapter；`TemporalPlan` 含 train/validation/final 與 horizon purge；walk-forward 使用 horizon/embargo。策略 trend／mean_reversion／long_short 僅讀當前及過去 closes，持有上限明示。
- 凍結綁定策略實作版本、參數、archive、成本、split 與 SPY archive hash；SQLite freeze 不可變，凍結後禁調參；未結束／中斷試驗拒凍結。
- 試驗在運算前登記 attempt；失敗亦保留，程序崩潰留下 running_or_interrupted。成本壓力 1/2/3 倍與 window 鄰域逐項入帳。
- holdout 在運算前原子保留，失敗亦消耗；同 asset/session 的跨來源／調整／archive 版本日期重疊拒絕，先前 holdout 不能移入訓練，先前調參區間亦不能改作 holdout。這是官方入口內的程序約束，不限制擁有本機檔案權限者直接讀取或刪庫。
- scorecard 加入 CAGR（ACT/365.25）、Sharpe/Sortino（252、rf=0）、DD（含初始本金）、日末曝險、雙邊成交名義周轉、成本、closed P&L／equity reconciliation、profit factor、R、月報酬。無 losses／初始風險等不可定義值回 null 或明示 unavailable。
- SPY 必須封存且日期完全對齊；曝險匹配採前一日 signed exposure 的 fractional close-to-close 指數及同成本設定，僅作歸因比較，非可成交績效。缺 SPY 明示 unavailable，不捏造結果。
- CLI：`.venv/Scripts/python.exe -m gabfin.experiments --help`。必要輸入 root/manifest/database/output/session/train-end/validation-end/horizon/embargo/window/holding-bars；`--spy-manifest` 可選；`--final` 消耗 holdout。範例與預設成本僅為研究假設，不代表 paper 風控批准。
- 新聞／財報修訂／universe 的 `temporal.as_of` 同時檢查 effective/available aware timestamp，保留舊 revision；尚無真實歷史來源與價格策略接線，不宣稱已回測機構、新聞或 AI alpha。
- 日線實作、引擎選型與獨立審查結果見 §14。盤中及 extended-hours、margin/locate/dividends 尚未實作，不得把日線結果外推。真實封存實驗見 §13（修正前版本的歷史證據）。保留 G7_not_passed；原計畫不修改。

## 13. 真實封存資料端到端驗收（2026-11-28）

- 明確執行 `scripts/archive-s07-live.py --env-file .env --root runtime/s07-20261128/tape --start 2025-01-02 --end 2026-11-25`，僅讀 MASSIVE_*，共用單一 REST client，固定 AAPL/SPY、限制最多 720 天，拒絕覆寫既有 archive。輸出無憑證，2 次請求、0 限流，各 477 根；source massive、adjusted、venue unknown。
- 研究與網路擷取分離；正式離線 CLI 驗 manifest/checksum 後讀取兩個 archive，日期完全對齊。固定 trend window=20、holding=5；train_end=286、validation_end=381、horizon/embargo=5；未依 final 調參。本金 100000、佣金每股 .005、spread 10bps、slippage 5bps、borrow .03 為研究假設。
- `runtime/s07-20261128/report.json` 保存 train/validation、walk-forward、成本壓力、參數鄰域及 final；`experiments.sqlite` 保存 attempts/trials/freeze/tuning/holdout。Final 範圍 2026-07-21 至 2026-11-25，91 根／12 筆，成本後回報 .13388244285、DD .06217899562094652436586847246、closed P&L 13388.244285、ledger error .000000。
- 同期間 AAPL buy-and-hold .082130312，SPY buy-and-hold -.0417531156；曝險匹配 SPY -.0652277007878458230075566522（僅歸因指數）。只有 12 筆交易，短期 CAGR/Sharpe 不可當長期估計；未知 venue、adjusted bars、日線成交假設與未含股息限制保留。
- 第二次同指令在 ResearchRunner 初始化即 PermissionError（consumed holdout），退出碼 1，未覆寫 report。單次實驗僅證明管線可執行與審計鎖生效，不代表 alpha、資料供應商準確性或 G7 放行。
- archive 工具離線測試 5 passed：單 client／固定兩標的、無效時間範圍不讀 provider、既有 archive 不覆寫；沒有重新對真實 holdout 調參。

## 14. S07 引擎比較收尾與驗收邊界（2026-11-28）

- 基準 `d5294200178f9ec01576e93fe74f833f5176865c`；沿用 `feat/research-harness-langgraph` 的既有混合修改，不修改原計畫。使用者後續明確授權一位唯讀 reviewer，獨立審查完成；兩項 Important 為 embargo 未作用於正式邊界、官方切分只有一個 fold。修正後以測試驗證，未宣稱第二輪獨立複查。
- Ruling：S07 按 plus-sections 的日線可信回測／策略研究驗收；S08 的 broker/session 執行及後續盤中研究仍未實作。此裁定不把 Task 16 的分鐘／session 能力當作已完成，日線結論僅限 REGULAR。新聞／AI/舊策略無可信資料或原始碼，保留 unavailable，不虛造比較。
- LEAN：Windows `Get-Command docker,dotnet,lean` 與 WSL `command -v` 均無可用 runtime（退出 127）。依 Task 10 可操作性門拒採，未下載／執行任何 LEAN source tag，未測其正確性；不為填比較表而安裝系統服務。
- `scripts/compare-nautilus-fixtures.py` 使用隔離 NautilusTrader 1.231.0，原生成交事件逐一比較全部五個手算案例。佣金以原生 FeeModel 注入每股費率；保留原生 bar callback、O/H/L/C 路徑，不偷用次日價格或調平結果。未加入 spread/slippage/borrow adapter，缺項明列。
- 結果：next-open 手算 equity 1171（9 股，101/120），原生 2000（10 股，100/200）；terminal/explicit 手算 987.4，原生各 991（佣金各 9，一次扣除；差額 3.6 為未注入價差／滑點）；雙觸價手算 950、原生 1100（先 high/target）；short gap 手算 808.3、原生 811（100/120、9 股，差額 2.7 為未注入借券）。五案例未達本專案完整口徑，屬 adapter 不相容證據，非外部引擎品質評斷。
- 冷啟首案例 .103 秒、其餘約 .008–.011 秒，僅單次五案例 wall time，沒有可比較的效能評分。正確性 40% 為先決門，候選未過故不進策略/broker25%、可操作性20%、效能15% 加權總分。唯一 authoritative adapter 維持 daily-kernel-v1；五手算由 `test_engine_parity.py` 驗證，無外部引擎等價背書。
- 自查 TDD：4 個無效 bracket 值先失敗（NaN/Infinity/非正數），kernel 現在運算前拒絕；封存 bar 晚於 written_at 的測試先失敗，loader 現在拒絕。以上不改既有有效策略輸出，不重跑已消耗 AAPL final。
- 補充真實 SPY validation（非 final）固定 window20/hold5、相同 split/cost：mean_reversion 4 筆、回報 .02812818185、DD .02768519907955725426230275442、對帳零差；long_short 12 筆、回報 -.012594815992465753424657534、DD .05297316196111515684038839673、borrow 255.3285542465753424657534245、Decimal 對帳殘差 2.5E-23（精度捨入）。兩次成功 attempts 與 12 筆 trial 存於 `runtime/s07-20261128/baselines.sqlite`；各自 JSON 報告僅含 trial，不消耗 SPY final，未用這些報告調參。
- 審查修正：正式 validation／holdout 邊界使用 horizon+embargo，並拒絕不足兩根 bar 的區間；fold sizing 以可用歷史規劃三個互隔窗口。公開 runner 測試直接以 477 根、286/381/5/5 驗證至少三個 folds，不再只測固定 splitter 參數。小資料未必支援三 fold，不宣稱所有輸入均有三個。
- §13 與本節 SPY validation 數值是修正前版本的歷史證據：當時 final 起點為 index386，walk_forward 僅一個 fold；新版相同參數 final 起點 index391。因此舊收益不得聲稱為新版切分的績效。已消耗 final 不重開；新版三 fold 由合成公開 runner 測試驗證。
- 延後 Minor：CLI final 失敗時先保存 trial JSON、舊內容鍵 helper 不同 OHLC 完整度的保護、機器可讀短樣本風險標示。日期區間鎖已保護正式 runner；不因 helper 建議移除 high/low 指紋，因 bracket 結果依賴 high/low。
- 2026-11-29 新版 runner 真實封存補驗：沿用既有 SPY 477 bars／baselines.sqlite，mean_reversion window20/hold5、286/381/5/5；`runtime/s07-20261128/revised-runner-validation.json` 保存 3 folds（test [102,123)、[230,251)、[358,379)），validation return -0.00162098695、ledger error 0.000000。僅 trial，final_consumed=false；未重開 AAPL final、未換新 DB 繞過鎖，未調參。
- S07 日線實作、選型及一次獨立審查已完成；修正以測試驗證。全 session 能力仍缺、G7_not_passed 維持，無 paper/live 放行。

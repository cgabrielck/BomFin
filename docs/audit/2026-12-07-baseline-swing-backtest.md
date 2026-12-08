# Baseline 0 美股波段回測

2026-12-07 · `SW-02` / `SW-03` 規則基準 · **G7_not_passed**。最終保留集未進入策略、SPY 或成本敏感度評分，SQLite 的保留集、區間與結果各為 0 筆。

## 資料集

Massive 請求範圍為 2021-01-01 至 2026-12-06。18 檔實際均為 **2021-01-04 至 2026-12-04**，共 **26,784 根**，按 XNYS 交易日核對的缺漏為 0 日。2026-12-06 為星期日，最後一根為 12 月 4 日。這次帳戶涵蓋整個目標範圍，實測界線以各檔 manifest 為準。 [抓取記錄](../../runtime/swing-dataset-v1/acquisition.json)

- OHLC 採 Massive 拆股調整的常規時段日線。成交量加總從排定開市到收市前的 30 分鐘 aggregates，含半日市規則。18 檔均無缺漏的 30 分鐘視窗。成交量採可取得的彙總，收市時間戳及其後的成交不列入加總。三個策略和 SPY 基準均只使用價格。 [Massive 的日線與成交量口徑](https://massive.com/blog/us-equities-move-to-23-5-trading)
- `META` 使用 Meta Platforms 的 `FB`（截至 2022-06-08，361 根）和 `META`（自 2022-06-09，1,127 根）。更名前同代碼的 Roundhill ETF 資料已排除。 [Meta Platforms 公告](https://investor.atmeta.com/investor-news/press-release-details/2022/Meta-Platforms-Inc.-to-Change-Ticker-Symbol-to-META-on-June-9/default.aspx) · [Roundhill SEC 文件](https://www.sec.gov/Archives/edgar/data/1683471/000089418922000256/meta497etickerchange.htm)
- 18 份原生格式 manifest 和按月 Parquet 全部通過 SHA-256、欄位結構、日序與 `load_dataset(..., session='REGULAR')` 檢查。資料集採 `full_history` 保留策略。 [抓取腳本](../../scripts/fetch_swing_dataset.py)

## 驗證設計

`ResearchRunner.trial` 使用 `daily-kernel-v1`。每折獨立重設 USD 100,000，以整股交易，佣金每股 USD 0.005，價差 10 bps、每次成交滑價 5 bps，做空借券年率 3%，到期收盤平倉。策略採預設 `window=20`、`max_holding_bars=5`，收盤訊號於下一交易日開盤成交。固定規則在測試窗內以 20 日資料暖機。SPY 在同折第二根開盤買入、末根收盤賣出，承擔相同成交成本。

主訓練窗為 2021-01-04 至 2024-10-31（964 日），主驗證窗為 2024-11-15 至 2025-11-18（252 日）。`horizon=5`、`embargo=5`。最終保留窗為 2025-12-04 至 2026-12-04（252 日），與主驗證窗相隔 10 個交易日，保留窗只核對資料完整性和日期。

| 折 | 訓練窗 | 折驗證窗 |
|---:|---|---|
| 1 | 2021-01-04 至 2022-05-04（337 日） | 2022-05-12 至 2022-08-11（63 日） |
| 2 | 2022-08-19 至 2023-12-20（337 日） | 2023-12-29 至 2024-04-01（63 日） |
| 3 | 2024-04-09 至 2025-08-12（337 日） | 2025-08-20 至 2025-11-17（63 日） |

## 3 折驗證結果

每檔淨報酬為 3 個離散測試窗的扣成本報酬複利，策略總表對 18 檔等權平均。CAGR 與 Sharpe 為折平均（CAGR 依實際天數、Sharpe 以 252 日年化及無風險利率 0 計算）。最大回撤取最差單折。Profit factor 用全部折的獲利交易淨 P&L 除以虧損交易淨 P&L 的絕對值，勝率依交易數計算。SPY 基準每折只計一次。三折均為獲利交易，Profit factor 無虧損分母。

| 策略 | 折複利淨報酬 | 折均 CAGR | 折均 Sharpe | 最差折最大回撤 | 交易數 | Profit factor | 勝率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `trend` | +6.81% | +18.09% | 0.21 | 21.73% | 322 | 1.26 | 51.86% |
| `mean_reversion` | +4.20% | +10.10% | 0.30 | 18.04% | 188 | 1.28 | 55.32% |
| `long_short` | +0.46% | +7.85% | 0.03 | 31.79% | 432 | 1.03 | 47.92% |
| SPY 買入持有 | +21.69% | +30.18% | 2.10 | 12.31% | 3 | — | 100.00% |

主驗證窗的扣成本淨報酬，按 18 檔平均為 `trend` +0.92%、`mean_reversion` +1.01%、`long_short` -2.02%。同窗 SPY 買入持有為 +12.34%。

| 標的 | 日線根數 | `trend` | `mean_reversion` | `long_short` | 同窗 SPY 買入持有 |
|---|---:|---:|---:|---:|---:|
| SPY | 1,488 | +2.65% | +2.10% | +4.76% | +21.69% |
| QQQ | 1,488 | +2.80% | +0.93% | +11.88% | +21.69% |
| IWM | 1,488 | -1.70% | +8.38% | -10.15% | +21.69% |
| AAPL | 1,488 | +7.59% | -1.32% | -7.05% | +21.69% |
| MSFT | 1,488 | -14.68% | +19.67% | -26.65% | +21.69% |
| NVDA | 1,488 | +29.88% | +22.31% | +5.37% | +21.69% |
| META | 1,488 | +3.89% | -20.41% | +3.08% | +21.69% |
| AMD | 1,488 | +47.43% | -1.40% | +15.65% | +21.69% |
| AVGO | 1,488 | +12.94% | +16.86% | +6.99% | +21.69% |
| AMZN | 1,488 | +6.31% | +22.84% | +7.11% | +21.69% |
| TSLA | 1,488 | -24.72% | -12.01% | -2.47% | +21.69% |
| COST | 1,488 | +5.20% | -0.70% | -2.61% | +21.69% |
| NFLX | 1,488 | -15.75% | +12.65% | -9.66% | +21.69% |
| LLY | 1,488 | +42.22% | +31.61% | -16.15% | +21.69% |
| JPM | 1,488 | +1.29% | -12.05% | +10.41% | +21.69% |
| XOM | 1,488 | -7.76% | +1.28% | -10.89% | +21.69% |
| CAT | 1,488 | +24.62% | -13.83% | +36.67% | +21.69% |
| UNH | 1,488 | +0.39% | -1.35% | -7.95% | +21.69% |

固定標的池有倖存者偏差。內核未模擬股息、借券可得性或盤中成交，這批結果只反映日線規則與指定成本假設。AI 對照屬後續工作。

## 可重現證據

- 54 份逐標的策略 JSON 及彙總保留引擎版本、manifest 雜湊、索引、各折 scorecard、成本敏感度和鄰近參數結果。SQLite 核對 54 次成功試驗、324 筆 trial scorecard、0 筆策略凍結，`PRAGMA quick_check` 回傳 `ok`。 [逐標的 JSON](../../runtime/swing-dataset-v1/baseline0/) · [完整彙總](../../runtime/swing-dataset-v1/baseline0/summary.json) · [審計 SQLite](../../runtime/swing-dataset-v1/baseline0.sqlite)
- 90 個既有聚焦測試通過。另驗證半日市成交量邊界、雜湊驗證、跳過已完成標的、`--force`、損壞檔案重建及 `FB`／`META` 的日期交界。

從專案根目錄可用以下參數重跑任一標的策略。範例的 SQLite 與輸出使用獨立檔名。

```powershell
$env:PYTHONPATH = 'services'
& '.venv/Scripts/python.exe' -B -m gabfin.experiments `
    --root runtime/swing-dataset-v1/tape `
    --manifest runtime/swing-dataset-v1/tape/equity/AAPL/1day/manifest.json `
    --spy-manifest runtime/swing-dataset-v1/tape/equity/SPY/1day/manifest.json `
    --database runtime/swing-dataset-v1/replay.sqlite `
    --output runtime/swing-dataset-v1/replay-AAPL-trend.json `
    --session REGULAR --strategy trend --window 20 --holding-bars 5 `
    --train-end 964 --validation-end 1226 --horizon 5 --embargo 5
```

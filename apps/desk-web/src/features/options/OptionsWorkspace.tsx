import { useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { deskRequest } from '../../shared/transport/desk';

interface Contract {
  spread: string | null;
  underlying: Record<string, unknown> | null;
  symbol: string;
  right: string;
  expiry: string;
  strike: string;
  multiplier: number;
  bid: string | null;
  ask: string | null;
  quality: string;
  source: string;
  as_of: string | null;
  iv: number | null;
  greeks: Record<string, number> | null;
  model: string;
}

interface Chain {
  source: string;
  quality: string;
  reason: string;
  contracts: Contract[];
}

function formatErr(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error).replace(/^Error:\s*/, '');
}

export default function OptionsWorkspace() {
  const session = useServerSession();
  const [symbol, setSymbol] = useState('SPY');
  const [expiry, setExpiry] = useState('');
  const [chain, setChain] = useState<Chain | null>(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const [right, setRight] = useState<'call' | 'put'>('call');
  const [strike, setStrike] = useState('100');
  const [premium, setPremium] = useState('3');
  const [spot, setSpot] = useState('110');
  const [multiplier, setMultiplier] = useState('100');
  const [contracts, setContracts] = useState('1');
  const [result, setResult] = useState<string | null>(null);

  const [years, setYears] = useState('1');
  const [rate, setRate] = useState('0.05');
  const [dividend, setDividend] = useState('0');
  const [volatility, setVolatility] = useState('0.2');
  const [model, setModel] = useState<Record<string, unknown> | null>(null);

  const paired = session.mode === 'server' && session.status === 'paired';

  async function load() {
    setBusy(true);
    setProblem('');
    setChain(null);
    try {
      const query = expiry ? `?expiry=${expiry}` : '';
      const next = await deskRequest<Chain>(
        `/v1/options/${encodeURIComponent(symbol.toUpperCase())}${query}`,
      );
      setChain(next);
    } catch (error) {
      setProblem(formatErr(error));
    } finally {
      setBusy(false);
    }
  }

  async function calculate() {
    setProblem('');
    setResult(null);
    try {
      const response = await deskRequest<{ expiry_pnl: string }>('/v1/options/scenario', {
        right,
        strike,
        premium,
        expiry_spot: spot,
        multiplier: Number(multiplier),
        contracts: Number(contracts),
      });
      setResult(response.expiry_pnl);
    } catch (error) {
      setProblem(formatErr(error));
    }
  }

  async function calculateModel() {
    setModel(null);
    setProblem('');
    try {
      const response = await deskRequest<Record<string, unknown>>('/v1/options/model', {
        right,
        spot: Number(spot),
        strike: Number(strike),
        years: Number(years),
        rate: Number(rate),
        dividend: Number(dividend),
        volatility: Number(volatility),
      });
      setModel(response);
    } catch (error) {
      setProblem(formatErr(error));
    }
  }

  const scenarioFields: [string, string, (value: string) => void][] = [
    ['履約價', strike, setStrike],
    ['權利金', premium, setPremium],
    ['到期標的價格', spot, setSpot],
    ['合約乘數', multiplier, setMultiplier],
    ['張數', contracts, setContracts],
  ];

  const modelFields: [string, string, (value: string) => void][] = [
    ['剩餘年數', years, setYears],
    ['無風險利率', rate, setRate],
    ['連續股息率', dividend, setDividend],
    ['年化波動率', volatility, setVolatility],
  ];

  return (
    <section className="desk-section" aria-label="期權研究">
      <div className="section-heading">
        <div>
          <h1>期權研究</h1>
          <p className="tiny muted-copy">
            檢視期權鏈快照、試算到期損益與 European 模型敏感度。
          </p>
        </div>
        <span className="pill gray">僅供研究</span>
      </div>

      <p className="state-banner">
        僅供研究，沒有期權下單能力。Greeks／IV 為來源快照，缺少資料時顯示無資料。
      </p>

      {!paired && (
        <p role="status" className="notice">
          請先以同源 HTTPS 配對登入；示範模式不提供期權報價。
        </p>
      )}

      {problem && (
        <p role="alert" className="state-banner">
          {problem}
        </p>
      )}

      <section className="aside-panel">
        <h2>期權鏈快照</h2>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void load();
          }}
        >
          <label>
            標的
            <input
              className="input"
              aria-label="期權標的"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              maxLength={8}
            />
          </label>
          <label>
            到期日篩選
            <input
              className="input"
              aria-label="期權到期日"
              type="date"
              value={expiry}
              onChange={(event) => setExpiry(event.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={!paired || busy}>
            讀取期權鏈
          </button>
        </form>

        {chain && (
          <>
            <p className="tiny">
              <span className="pill gray">來源：{chain.source}</span>{' '}
              <span className={`pill ${chain.quality === 'fresh' ? 'up' : 'amber'}`}>
                品質／權益：{chain.quality}
              </span>{' '}
              {chain.reason && <span>{chain.reason}</span>}
            </p>
            {chain.contracts.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>合約</th>
                      <th>到期／履約價／乘數</th>
                      <th>bid／ask</th>
                      <th>IV／Greeks</th>
                      <th>來源／時間／品質</th>
                    </tr>
                  </thead>
                  <tbody>
                    {chain.contracts.map((contract) => (
                      <tr key={contract.symbol}>
                        <td>
                          <strong>{contract.symbol}</strong>
                          <br />
                          <span className="tiny">{contract.right}</span>
                        </td>
                        <td>
                          {contract.expiry}
                          <br />
                          {contract.strike} / {contract.multiplier}
                        </td>
                        <td>
                          {contract.bid ?? '無資料'} / {contract.ask ?? '無資料'}
                          <br />
                          <span className="tiny">spread: {contract.spread ?? '無資料'}</span>
                          <br />
                          <span className="tiny">
                            標的來源快照：
                            {contract.underlying ? JSON.stringify(contract.underlying) : '無資料'}
                          </span>
                        </td>
                        <td>
                          {contract.iv ?? '無資料'}
                          <br />
                          {contract.greeks
                            ? Object.entries(contract.greeks)
                                .map(([key, value]) => `${key}: ${value}`)
                                .join(' · ')
                            : '無資料'}
                          <br />
                          <span className="tiny">{contract.model}</span>
                        </td>
                        <td>
                          {contract.source}
                          <br />
                          <span className="tiny">{contract.as_of ?? '未知'}</span>
                          <br />
                          <span className="pill gray">{contract.quality}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="tiny muted-copy">
                沒有可用期權快照；請核對資料源與權益設定。
              </p>
            )}
          </>
        )}
      </section>

      <section className="aside-panel">
        <h2>到期損益情境</h2>
        <p className="tiny muted-copy">
          本地算術；到期內含價值減權利金，未含費用、提前行權／指派、股息與融資。正張數為 long，負張數為 short。European 模型不能當成 American option 的精確價值。
        </p>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void calculate();
          }}
        >
          <label>
            Right
            <select
              className="select"
              value={right}
              onChange={(event) => setRight(event.target.value as 'call' | 'put')}
            >
              <option value="call">call</option>
              <option value="put">put</option>
            </select>
          </label>
          {scenarioFields.map(([label, value, setter]) => (
            <label key={label}>
              {label}
              <input
                className="input"
                type="number"
                step="any"
                aria-label={label}
                value={value}
                onChange={(event) => setter(event.target.value)}
              />
            </label>
          ))}
          <button type="submit" className="btn btn-primary" disabled={!paired}>
            計算到期損益
          </button>
        </form>
        {result !== null && (
          <p role="status" className="notice">
            到期損益：{result} USD · 來源：local_expiry_payoff
          </p>
        )}
      </section>

      <section className="aside-panel">
        <h2>European 模型假設與 Greeks</h2>
        <p className="tiny muted-copy">
          沿用上方標的情境價、履約價與 right；以下數值為手動輸入假設，非即時市場參數。年化利率、股息與波動率以小數表示（0.2 代表 20%）。
        </p>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void calculateModel();
          }}
        >
          {modelFields.map(([label, value, setter]) => (
            <label key={label}>
              {label}
              <input
                className="input"
                aria-label={label}
                type="number"
                step="any"
                value={value}
                onChange={(event) => setter(event.target.value)}
              />
            </label>
          ))}
          <button type="submit" className="btn btn-primary" disabled={!paired}>
            計算 European 近似
          </button>
        </form>
        {model && (
          <pre className="chat-answer" role="status">
            {JSON.stringify(model, null, 2)}
          </pre>
        )}
      </section>
    </section>
  );
}

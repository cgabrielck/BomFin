import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { PropsWithChildren } from 'react';
import { useI18n } from '../shared/i18n/I18nContext';

type Status = 'checking' | 'paired' | 'needs_pair';
interface Session {
  mode: 'demo' | 'server';
  status: Status;
  problem: string;
  setMode: (mode: 'demo' | 'server') => void;
  pair: (code: string) => Promise<void>;
  logout: () => Promise<void>;
  expire: () => void;
}
const Context = createContext<Session | null>(null);
function noncePresent() {
  return document.cookie
    .split('; ')
    .some((value) => value.startsWith('__Host-gabfin_csrf='));
}

export function ServerSession({ children }: PropsWithChildren) {
  const [mode, setModeState] = useState<'demo' | 'server'>(() =>
    location.protocol === 'https:' ? 'server' : 'demo'
  );
  const [status, setStatusState] = useState<Status>('checking');
  const statusRef = useRef<Status>(status);
  const setStatus = useCallback((value: Status) => {
    statusRef.current = value;
    setStatusState(value);
  }, []);
  const [problem, setProblem] = useState('');
  const generation = useRef(0);
  const [verification, setVerification] = useState(0);
  useEffect(() => {
    if (mode !== 'server') return;
    const online = () => {
      generation.current++;
      setStatus('checking');
      setProblem('');
      setVerification((value) => value + 1);
    };
    const offline = () => {
      generation.current++;
      setStatus('checking');
      setProblem('連線中斷，操作已停用。');
    };
    const expired = () => {
      generation.current++;
      setStatus('needs_pair');
      setProblem('登入失效，請重新配對。');
    };
    const recheckOnVisibility = async () => {
      if (document.visibilityState !== 'visible' || statusRef.current !== 'paired') return;
      const current = generation.current;
      try {
        const response = await fetch('/session', {
          credentials: 'same-origin',
          cache: 'no-store',
        });
        if (
          current === generation.current &&
          statusRef.current === 'paired' &&
          (!response.ok || !noncePresent())
        ) {
          expired();
        }
      } catch {
        // The offline handler manages connectivity changes.
      }
    };
    window.addEventListener('online', online);
    window.addEventListener('offline', offline);
    document.addEventListener('visibilitychange', recheckOnVisibility);
    window.addEventListener('gabfin-session-expired', expired);
    return () => {
      window.removeEventListener('online', online);
      window.removeEventListener('offline', offline);
      document.removeEventListener('visibilitychange', recheckOnVisibility);
      window.removeEventListener('gabfin-session-expired', expired);
    };
  }, [mode, setStatus]);
  const setMode = (value: 'demo' | 'server') => {
    // Re-selecting the current mode must not reset status: the verification
    // effect keys on mode, so it would not run again and status would hang.
    if (value === mode) return;
    if (value === 'server' && location.protocol !== 'https:') {
      setProblem('伺服器行情需要同源 HTTPS；目前保留示範模式。');
      return;
    }
    generation.current++;
    setProblem('');
    setModeState(value);
    setStatus(value === 'server' ? 'checking' : 'needs_pair');
  };
  useEffect(() => {
    if (mode !== 'server') return;
    const controller = new AbortController(),
      current = ++generation.current;
    fetch('/session', {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: controller.signal,
    })
      .then((response) => {
        if (current === generation.current)
          setStatus(response.ok && noncePresent() ? 'paired' : 'needs_pair');
      })
      .catch(() => {
        if (!controller.signal.aborted && current === generation.current) {
          setProblem('無法核對登入狀態');
          setStatus('needs_pair');
        }
      });
    return () => {
      generation.current++;
      controller.abort();
    };
  }, [mode, verification, setStatus]);
  const pair = async (code: string) => {
    const current = ++generation.current;
    setStatus('checking');
    setProblem('');
    try {
      const isPin = /^[0-9]{4}$/.test(code);
      const response = await fetch(isPin ? '/login' : '/pair', {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(isPin ? { pin: code } : { code }),
      });
      if (!response.ok || !noncePresent())
        throw new Error('配對碼無效、過期或伺服器未就緒');
      if (current === generation.current) setStatus('paired');
    } catch (error) {
      if (current === generation.current) {
        setStatus('needs_pair');
        setProblem(error instanceof Error ? error.message : '配對失敗');
      }
    }
  };
  const expire = () => {
    generation.current++;
    setStatus('needs_pair');
    setProblem('登入已失效，行情畫面已清除，請重新配對。');
  };
  const logout = async () => {
    const current = ++generation.current;
    setStatus('needs_pair');
    setProblem('正在向伺服器確認登出…');
    try {
      const nonce = document.cookie
        .split('; ')
        .find((value) => value.startsWith('__Host-gabfin_csrf='))
        ?.split('=')
        .slice(1)
        .join('=');
      const response = await fetch('/logout', {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { 'X-CSRF-Token': nonce ? decodeURIComponent(nonce) : '' },
      });
      if (current === generation.current)
        setProblem(
          response.ok || response.status === 401
            ? ''
            : '伺服器登出未確認；已清除畫面，請稍後重試。',
        );
    } catch {
      if (current === generation.current)
        setProblem('伺服器登出未確認；已清除畫面，請稍後重試。');
    }
  };
  return (
    <Context.Provider
      value={{ mode, status, problem, setMode, pair, logout, expire }}
    >
      {children}
    </Context.Provider>
  );
}

export function useServerSession() {
  const value = useContext(Context);
  if (!value) throw new Error('Session provider required');
  return value;
}

export function SourceControl() {
  const session = useServerSession();
  const { msg } = useI18n();
  return (
    <>
      <label htmlFor="source-mode" className="sr-only">{msg('資料模式', 'Data mode')}</label>
      <select
        id="source-mode"
        className="ctrl-select"
        aria-label={msg('資料模式', 'Data mode')}
        value={session.mode}
        onChange={(event) =>
          session.setMode(event.target.value as 'demo' | 'server')
        }
      >
        <option value="demo">{msg('示範資料', 'Demo data')}</option>
        <option value="server">{msg('伺服器行情', 'Server feed')}</option>
      </select>
      {session.mode === 'server' && session.status === 'paired' && (
        <button type="button" className="btn btn-sm" onClick={() => void session.logout()}>
          {msg('登出', 'Sign out')}
        </button>
      )}
    </>
  );
}

export function PairingPanel() {
  const session = useServerSession();
  const { msg } = useI18n();
  const [code, setCode] = useState('');
  if (session.mode !== 'server')
    return session.problem ? (
      <div role="status" className="state-banner">
        {session.problem}
      </div>
    ) : null;
  if (session.status === 'paired') return null;
  return (
    <section className="card pairing-panel" aria-label={msg('配對登入', 'Pair login')}>
      <h2>{msg('登入行情工作台', 'Sign in to market desk')}</h2>
      <p className="muted-copy">
        {msg(
          '輸入 4 位數 PIN 或本機提供的單次配對碼以連接行情與研究服務，無須輸入券商帳號密碼。',
          'Enter your 4-digit PIN or local one-time pairing code to connect quotes and research without broker credentials.',
        )}
      </p>
      <form
        className="pairing-form"
        onSubmit={(event) => {
          event.preventDefault();
          const value = code;
          setCode('');
          void session.pair(value);
        }}
      >
        <label htmlFor="pair-code">{msg('配對碼', 'Pairing code')}</label>
        <input
          id="pair-code"
          className="input"
          type="password"
          autoComplete="off"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          disabled={session.status === 'checking'}
        />
        <button
          type="submit"
          className="btn btn-primary"
          disabled={!code || session.status === 'checking'}
        >
          {msg('配對登入', 'Pair & sign in')}
        </button>
      </form>
      {session.status === 'checking' && <p role="status">{msg('核對登入狀態…', 'Checking session status…')}</p>}
      {session.problem && <p role="alert">{session.problem}</p>}
    </section>
  );
}

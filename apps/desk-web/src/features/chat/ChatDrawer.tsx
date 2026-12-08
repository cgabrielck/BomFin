import { useCallback, useEffect, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { deskRequest } from '../../shared/transport/desk';
import { CloseIcon } from '../../shared/ui/Icons';
import {
  CHAT_PLAYBOOK_LENSES,
  originLabel,
  startedJobs,
  type ChatPlaybookLens,
  type ChatReply,
  type ChatStatus,
} from '../../shared/transport/chat';

/**
 * The reply shape the chat route returns.
 *
 * `mode` says which path answered: `model` is a real inference turn,
 * `read_only` is the old menu path, and the rest are refusals with a
 * stable reason. The drawer never invents an answer for a refusal.
 *
 * The shape itself lives in the transport module, so the drawer and
 * the transport cannot drift apart.
 */

/**
 * Why a refusal is shown, in the user's language.
 *
 * A refusal is a fact about the deployment, not an error to hide: the
 * budget may be exhausted, the model may not be configured, or the
 * price table may not know this model. Each of those has a different
 * next step, so the drawer says which one it is.
 */
const REFUSAL_TEXT: Record<string, string> = {
  chat_not_configured:
    '此部署尚未設定對話服務，目前僅可使用唯讀查詢工具。',
  budget_not_configured:
    '尚未設定模型預算授權，對話暫不呼叫模型。請完成預算設定後再試。',
  cap_not_configured:
    '尚未批准每月預算上限，對話暫不呼叫模型。請批准預算上限後再試。',
  price_unknown:
    '價格表未涵蓋這個模型，對話暫不呼叫模型。請補齊價格設定後再試。',
  budget_exhausted: '本月預算已用盡，對話暫時不會呼叫模型。',
  diagnostic_exhausted: '診斷額度已用盡，對話暫時不會呼叫模型。',
  model_not_configured: '尚未設定對話模型，對話功能暫時不可用。',
  principal_not_permitted: '目前身分無權使用對話功能。',
  request_failed: '無法連到模型服務，請稍後再試。',
  http_error: '模型服務回報錯誤，請稍後再試。',
  invalid_response: '模型回應格式無法解析，請稍後再試。',
  output_not_json: '模型回應不是有效 JSON，請稍後再試。',
  output_not_object: '模型回應不是有效物件，請稍後再試。',
  tool_not_allowed: '模型嘗試呼叫未授權的工具，該要求已被拒絕。',
  tool_loop_exhausted: '工具往返次數已達上限，本次查詢中止。',
};

/**
 * The read-only tools the old menu path offers.
 *
 * This path stays available when no model is configured. It is also the
 * only path that can exist without a model at all, which is why it is
 * kept rather than replaced.
 */
const READ_ONLY_TOOLS = ['read_account', 'resolve_symbols', 'read_report'] as const;
type ReadOnlyTool = (typeof READ_ONLY_TOOLS)[number];

const TOOL_LABEL: Record<ReadOnlyTool, string> = {
  read_account: '查看帳戶',
  resolve_symbols: '解析股票代號',
  read_report: '讀取研究報告',
};

/**
 * The chat drawer.
 *
 * Two modes share one route. The natural-language box asks the model
 * to work out which tool to use; the tool menu asks for one tool
 * directly. The model path needs a configured model and a budget
 * authority; the tool path needs neither, so the drawer keeps working
 * when the model is not there.
 *
 * The drawer states what it can and cannot do. It never claims a
 * report it was not given, and it never implies that a chat turn can
 * place, cancel or approve anything.
 */
export interface ChatInitialContext {
  nonce: number;
  lens: ChatPlaybookLens;
  message: string;
}

export default function ChatDrawer({
  onClose,
  initialContext,
}: {
  onClose: () => void;
  initialContext?: ChatInitialContext | null;
}) {
  const session = useServerSession();
  const [message, setMessage] = useState(() => initialContext?.message ?? '');
  const [playbookLens, setPlaybookLens] = useState<ChatPlaybookLens>(
    () => initialContext?.lens ?? 'standard',
  );
  const [tool, setTool] = useState<ReadOnlyTool>('read_account');
  const [report, setReport] = useState('');
  const [reply, setReply] = useState<ChatReply | null>(null);
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const generation = useRef(0);
  const paired = session.mode === 'server' && session.status === 'paired';

  useEffect(() => {
    if (!initialContext) return;
    setPlaybookLens(initialContext.lens);
    if (initialContext.message) {
      setMessage(initialContext.message);
    }
  }, [initialContext?.nonce]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  // The drawer asks whether the model path exists before it offers it.
  // A deployment without a model says so here rather than letting the
  // user type a question that cannot be answered.
  useEffect(() => {
    if (!paired) {
      generation.current++;
      setReply(null);
      setFailure('');
      setStatus(null);
      return;
    }
    const current = ++generation.current;
    const controller = new AbortController();
    deskRequest<ChatStatus>('/v1/chat', undefined, controller.signal)
      .then((result) => {
        if (current === generation.current) setStatus(result);
      })
      .catch(() => {
        // A status that cannot be read is not a reason to hide the
        // drawer: the read-only path still works.
        if (current === generation.current) setStatus(null);
      });
    return () => {
      generation.current++;
      controller.abort();
    };
  }, [paired]);

  const send = useCallback(
    async (kind: 'model' | 'tool') => {
      const current = ++generation.current;
      setBusy(true);
      setFailure('');
      try {
        const body: Record<string, unknown> = { message };
        if (kind === 'tool') {
          body.tool = tool;
          if (tool === 'read_report') body.report_id = report;
        } else if (playbookLens !== 'standard') {
          body.playbook_lens = playbookLens;
        }
        const result = await deskRequest<ChatReply>('/v1/chat', body);
        if (current !== generation.current) return;
        setReply(result);
      } catch (error) {
        if (current !== generation.current) return;
        setReply(null);
        setFailure(error instanceof Error ? error.message : '請求失敗');
      } finally {
        if (current === generation.current) setBusy(false);
      }
    },
    [message, playbookLens, report, tool],
  );

  const refusal =
    reply && reply.ok === false && reply.reason
      ? (REFUSAL_TEXT[reply.reason] ?? `請求未完成（${reply.reason}）。`)
      : '';
  const cited = reply?.reports ?? [];
  const answered = reply?.answer ?? '';
  // The research jobs this turn actually started. The list comes from
  // the server's structured payload, so the drawer shows a job only
  // when the server says it started one.
  const jobs = startedJobs(reply);
  // The model path needs a configured stack. Until then only the
  // single-tool path is offered, and the drawer says why.
  const modelReady = status?.configured === true;

  return (
    <>
      <div className="chat-backdrop" onClick={onClose} aria-hidden="true" />
      <aside className="chat-drawer" aria-label="聊天助手">
        <div className="section-heading">
          <h2>查詢助手</h2>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onClose}
            aria-label="關閉聊天"
          >
            <CloseIcon />
            關閉
          </button>
        </div>
        <p className="tiny muted-copy">
          可協助查詢帳戶持倉、讀取研究報告、確認股票代號、發起研究，以及整理方案草稿；無法下單、撤單、啟停交易或修改風控上限。
        </p>
        {!paired && (
          <p role="alert" className="state-banner">
            請先配對登入。
          </p>
        )}
        {paired && status && !modelReady && (
          <p role="status" className="state-banner" data-testid="chat-unavailable">
            {REFUSAL_TEXT[status.reason ?? ''] ??
              '此部署未啟用對話模型，目前僅能使用單一唯讀工具。'}
          </p>
        )}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send('model');
          }}
        >
          <div className="chat-lens-row">
            <label htmlFor="chat-playbook-lens">分析視角</label>
            <select
              id="chat-playbook-lens"
              className="select"
              aria-label="分析視角"
              data-testid="chat-playbook-lens"
              value={playbookLens}
              onChange={(event) =>
                setPlaybookLens(event.target.value as ChatPlaybookLens)
              }
            >
              {CHAT_PLAYBOOK_LENSES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <label htmlFor="chat-message">想查什麼</label>
          <textarea
            id="chat-message"
            className="textarea"
            aria-label="聊天訊息"
            maxLength={2000}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder="例如：幫我查看 AAPL 與 MSFT 的持倉與最新研究"
          />
          <button
            type="submit"
            className="btn btn-primary"
            disabled={!paired || busy || !message.trim() || !modelReady}
          >
            {busy ? '思考中…' : '送出問題'}
          </button>
        </form>
        <details className="chat-tools">
          <summary>改用單一唯讀工具</summary>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send('tool');
            }}
          >
            <label htmlFor="chat-tool">唯讀工具</label>
            <select
              id="chat-tool"
              className="select"
              aria-label="聊天工具"
              value={tool}
              onChange={(event) => setTool(event.target.value as ReadOnlyTool)}
            >
              {READ_ONLY_TOOLS.map((name) => (
                <option key={name} value={name}>
                  {TOOL_LABEL[name]}
                </option>
              ))}
            </select>
            {tool === 'read_report' && (
              <label htmlFor="chat-report">報告編號</label>
            )}
            {tool === 'read_report' && (
              <input
                id="chat-report"
                className="input"
                aria-label="報告 job ID"
                value={report}
                onChange={(event) => setReport(event.target.value)}
              />
            )}
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!paired || busy || !message.trim()}
            >
              送出唯讀查詢
            </button>
          </form>
        </details>
        {failure && (
          <p role="alert" className="state-banner">
            {failure}
          </p>
        )}
        {refusal && (
          <p role="status" className="state-banner">
            {refusal}
          </p>
        )}
        {answered && (
          <pre className="chat-answer" role="status">
            {answered}
          </pre>
        )}
        {jobs.length > 0 && (
          <div className="chat-started" data-testid="chat-started-jobs">
            <p className="tiny">本回合啟動的研究：</p>
            <ul>
              {jobs.map((job) => (
                <li key={job.job_id}>
                  <span className="pill amber" data-testid="chat-started-origin">
                    {originLabel(job.origin)}
                  </span>{' '}
                  <code data-testid="chat-started-job-id">{job.job_id.slice(0, 8)}</code>
                  {job.role ? ` · ${job.role}` : ''}
                </li>
              ))}
            </ul>
            <p className="tiny muted-copy">
              研究工作會同步顯示於研究報告頁面，並受同一份月預算與佇列上限約束。
            </p>
          </div>
        )}
        {reply?.mode === 'read_only' && reply.data != null && (
          <details className="chat-raw">
            <summary>原始資料</summary>
            <pre className="chat-raw-data" data-testid="chat-raw-data">
              {JSON.stringify(reply.data, null, 2)}
            </pre>
          </details>
        )}
        {cited.length > 0 && (
          <p className="tiny muted-copy" data-testid="chat-cited">
            引用報告：{cited.join('、')}
          </p>
        )}
      </aside>
    </>
  );
}

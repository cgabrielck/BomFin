import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { containsCjk, localizeChatReadOnlyAnswer } from '../../shared/i18n/backendText';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import { deskRequest } from '../../shared/transport/desk';
import { CloseIcon } from '../../shared/ui/Icons';
import {
  buildChatPostBody,
  CHAT_PLAYBOOK_LENSES,
  parseChartActions,
  sanitizeChatChartContext,
  startedJobs,
  type ChatChartAction,
  type ChatChartContext,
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
const REFUSAL_TEXT: Record<string, readonly [string, string]> = {
  chat_not_configured: [
    '此部署尚未設定對話服務，目前僅可使用唯讀查詢工具。',
    'Chat service is unconfigured on this deployment. Only read-only tools are available.',
  ],
  budget_not_configured: [
    '尚未設定模型預算授權，對話暫不呼叫模型。請完成預算設定後再試。',
    'Model budget authorization is not configured. Please finish budget setup before retrying.',
  ],
  cap_not_configured: [
    '尚未批准每月預算上限，對話暫不呼叫模型。請批准預算上限後再試。',
    'Monthly budget cap is not approved yet. Please approve the cap before retrying.',
  ],
  price_unknown: [
    '價格表未涵蓋這個模型，對話暫不呼叫模型。請補齊價格設定後再試。',
    'Pricing is missing for this model. Add pricing entries before retrying.',
  ],
  budget_exhausted: [
    '本月預算已用盡，對話暫時不會呼叫模型。',
    'Monthly budget is exhausted. Model calls are paused.',
  ],
  diagnostic_exhausted: [
    '診斷額度已用盡，對話暫時不會呼叫模型。',
    'Diagnostic allowance is exhausted. Model calls are paused.',
  ],
  model_not_configured: [
    '尚未設定對話模型，對話功能暫時不可用。',
    'Chat model is not configured and is currently unavailable.',
  ],
  model_not_allowed: [
    '所選模型不在目前允許清單內，請重新選擇模型。',
    'The selected model is not in the allowed list. Please choose another model.',
  ],
  principal_not_permitted: [
    '目前身分無權使用對話功能。',
    'Your current identity is not permitted to use chat.',
  ],
  chat_vision_disabled: [
    '此部署尚未啟用圖表視覺附件，請改以文字詢問。',
    'Chart image attachments are disabled on this deployment. Send a text question instead.',
  ],
  invalid_chart_image: [
    '圖表截圖格式或大小不符合限制，未送出模型分析。',
    'Chart screenshot format or size failed validation.',
  ],
  request_failed: [
    '無法連到模型服務，請稍後再試。',
    'Unable to reach the model service. Please try again shortly.',
  ],
  request_timeout: [
    '模型推理回應逾時，請稍後重試或切換較精簡的問題。',
    'The model request timed out. Please retry shortly.',
  ],
  http_error: [
    '模型服務回報錯誤，請稍後再試。',
    'The model service returned an error. Please try again shortly.',
  ],
  invalid_response: [
    '模型回應格式無法解析，請稍後再試。',
    'The model response could not be parsed. Please try again.',
  ],
  output_not_json: [
    '模型回應不是有效 JSON，請稍後再試。',
    'The model response was not valid JSON.',
  ],
  output_not_object: [
    '模型回應不是有效物件，請稍後再試。',
    'The model response was not a JSON object.',
  ],
  tool_not_allowed: [
    '模型嘗試呼叫未授權的工具，該要求已被拒絕。',
    'The model attempted an unauthorized tool call, which was refused.',
  ],
  tool_loop_exhausted: [
    '工具往返次數已達上限，本次查詢中止。',
    'Maximum tool round-trips reached; this query stopped.',
  ],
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

const TOOL_LABEL: Record<ReadOnlyTool, readonly [string, string]> = {
  read_account: ['查看帳戶', 'View account'],
  resolve_symbols: ['解析股票代號', 'Resolve symbols'],
  read_report: ['讀取研究報告', 'Read research report'],
};

const LENS_LABEL_ZH: Record<ChatPlaybookLens, string> = {
  standard: '標準綜合',
  jlaw_vcp: 'JLaw VCP',
  qullamaggie: 'Qullamaggie 動能',
  defensive: '穩健防禦',
};

const LENS_LABEL_EN: Record<ChatPlaybookLens, string> = {
  standard: 'Standard Overview',
  jlaw_vcp: 'JLaw VCP',
  qullamaggie: 'Qullamaggie Momentum',
  defensive: 'Defensive Risk',
};

function refusalCopy(reason: string, msg: I18nContextValue['msg']): string {
  const pair = Object.hasOwn(REFUSAL_TEXT, reason) ? REFUSAL_TEXT[reason] : undefined;
  return pair
    ? msg(pair[0], pair[1])
    : msg(`請求未完成（${reason}）。`, `Request incomplete (${reason}).`);
}

const OVERLAY_LAYER_LABELS: Record<string, readonly [string, string]> = {
  ma: ['均線', 'MA'],
  zones: ['支撐阻力帶', 'Zones'],
  patterns: ['VCP／RS 形態', 'Patterns'],
  rr: ['盈虧比框', 'R:R Box'],
  avwap: ['錨定 VWAP', 'AVWAP'],
  vpfr: ['籌碼分佈', 'VPFR'],
  flow: ['資金流代理', 'Order Flow'],
  dtl: ['下降趨勢線', 'DTL'],
};

const RESEARCH_ROLE_LABELS: Record<string, readonly [string, string]> = {
  technical: ['技術面', 'Technical'],
  portfolio: ['組合風險', 'Portfolio'],
  discovery: ['背景與來源', 'Discovery'],
};

function describeChartAction(
  action: ChatChartAction,
  msg: I18nContextValue['msg'],
): string {
  switch (action.kind) {
    case 'set_timeframe':
      return msg(
        `切換圖表時框：${action.timeframe}${action.session_mode ? `（${action.session_mode.toUpperCase()}）` : ''}`,
        `Switch chart timeframe: ${action.timeframe}${action.session_mode ? ` (${action.session_mode.toUpperCase()})` : ''}`,
      );
    case 'toggle_overlays': {
      const items = Object.entries(action.layers)
        .map(([key, enabled]) => {
          const lbl = OVERLAY_LAYER_LABELS[key];
          const name = lbl ? msg(lbl[0], lbl[1]) : key;
          return `${name}=${enabled ? msg('開', 'ON') : msg('關', 'OFF')}`;
        })
        .join(', ');
      return msg(`調整系統圖層：${items}`, `Adjust chart layers: ${items}`);
    }
    case 'draw_batch':
      return msg(
        `加入 AI 參考標註（${action.drawings.length} 項：水平線／區間／趨勢線）`,
        `Plot AI reference drawings (${action.drawings.length} items: hlines/zones/trendlines)`,
      );
    case 'focus_date':
      return msg(
        `在圖上標註日期：${action.date}${action.label ? ` · ${action.label}` : ''}`,
        `Focus date on chart: ${action.date}${action.label ? ` · ${action.label}` : ''}`,
      );
    case 'clear_ai_drawings':
      return msg(
        '清除 AI 參考繪圖（需確認）',
        'Clear AI reference drawings (confirmation required)',
      );
  }
}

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

export interface ChatDrawerProps {
  onClose: () => void;
  initialContext?: ChatInitialContext | null;
  chartContext?: ChatChartContext | null;
  captureChartScreenshot?: () => string | null;
  aiDrawingCount?: number;
  onApplyChartAction?: (action: ChatChartAction, targetSymbol: string) => boolean;
}

export default function ChatDrawer({
  onClose,
  initialContext,
  chartContext,
  captureChartScreenshot,
  aiDrawingCount = 0,
  onApplyChartAction,
}: ChatDrawerProps) {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const [message, setMessage] = useState(() => initialContext?.message ?? '');
  const [playbookLens, setPlaybookLens] = useState<ChatPlaybookLens>(
    () => initialContext?.lens ?? 'standard',
  );
  const [selectedModel, setSelectedModel] = useState('');
  const [tool, setTool] = useState<ReadOnlyTool>('read_account');
  const [report, setReport] = useState('');
  const [attachChart, setAttachChart] = useState(false);
  const [visionNote, setVisionNote] = useState('');
  const [reply, setReply] = useState<ChatReply | null>(null);
  const [replySymbol, setReplySymbol] = useState<string | null>(null);
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const [actionStates, setActionStates] = useState<Record<number, 'applied' | 'dismissed'>>({});
  const generation = useRef(0);
  const paired = session.mode === 'server' && session.status === 'paired';
  const modelReady = status?.configured === true;
  const availableModels = status?.available_models ?? [];
  const defaultModel = status?.default_model ?? availableModels[0] ?? '';
  const effectiveModel =
    selectedModel && availableModels.includes(selectedModel)
      ? selectedModel
      : defaultModel;
  const visionReady =
    modelReady &&
    status?.vision_enabled === true &&
    Boolean(captureChartScreenshot && chartContext?.symbol);

  useEffect(() => {
    setActionStates({});
  }, [reply]);

  useEffect(() => {
    if (!visionReady) setAttachChart(false);
  }, [visionReady]);

  useEffect(() => {
    if (!initialContext) return;
    setPlaybookLens(initialContext.lens);
    if (initialContext.message) {
      setMessage(initialContext.message);
    }
  }, [initialContext?.nonce]);

  // The drawer asks whether the model path exists before it offers it.
  // A deployment without a model says so here rather than letting the
  // user type a question that cannot be answered.
  useEffect(() => {
    if (!paired) {
      generation.current++;
      setReply(null);
      setReplySymbol(null);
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
      setVisionNote('');
      const cleanContext = kind === 'model' ? sanitizeChatChartContext(chartContext) : null;
      try {
        let shot: string | undefined;
        if (kind === 'model' && attachChart && visionReady && captureChartScreenshot) {
          const captured = captureChartScreenshot();
          if (captured) {
            shot = captured;
          } else {
            setVisionNote(
              msg(
                '無法擷取目前 K 線截圖（請確認圖表已載入），本次僅以文字與圖表上下文送出。',
                'Could not capture a valid chart screenshot; sent text and chart context only.',
              ),
            );
          }
        }
        const body = buildChatPostBody({
          message,
          tool: kind === 'tool' ? tool : undefined,
          report_id: kind === 'tool' && tool === 'read_report' ? report : undefined,
          playbook_lens: kind === 'model' ? playbookLens : undefined,
          chart_context: cleanContext ?? undefined,
          image_data_url: shot,
          language: lang,
          model:
            kind === 'model' && availableModels.length > 0 && effectiveModel
              ? effectiveModel
              : undefined,
        });
        const result = await deskRequest<ChatReply>('/v1/chat', body);
        if (current !== generation.current) return;
        setReply(result);
        setReplySymbol(cleanContext?.symbol ?? null);
      } catch (error) {
        if (current !== generation.current) return;
        setReply(null);
        setReplySymbol(null);
        setFailure(error instanceof Error ? error.message : msg('請求失敗', 'Request failed'));
      } finally {
        if (current === generation.current) setBusy(false);
      }
    },
    [message, playbookLens, report, tool, chartContext, attachChart, visionReady, captureChartScreenshot, lang, msg, availableModels.length, effectiveModel],
  );

  const refusal =
    reply && reply.ok === false && reply.reason
      ? refusalCopy(reply.reason, msg)
      : '';
  const cited = reply?.reports ?? [];
  const answered = reply?.answer ? localizeChatReadOnlyAnswer(reply.answer, lang) : '';
  // The research jobs this turn actually started. The list comes from
  // the server's structured payload, so the drawer shows a job only
  // when the server says it started one.
  const jobs = startedJobs(reply);
  const chartActions = useMemo(() => parseChartActions(reply), [reply]);
  const safeActionIndices = useMemo(
    () =>
      chartActions.flatMap((action, index) =>
        action.kind !== 'clear_ai_drawings' ? [index] : [],
      ),
    [chartActions],
  );
  const pendingSafeActionIndices = useMemo(
    () => safeActionIndices.filter((index) => actionStates[index] !== 'applied'),
    [safeActionIndices, actionStates],
  );
  const currentSymbol = chartContext?.symbol?.trim().toUpperCase() || null;
  const symbolMismatch = Boolean(replySymbol && currentSymbol !== replySymbol);
  const canApplyActions = Boolean(onApplyChartAction && replySymbol && !symbolMismatch);

  const applyOneAction = useCallback(
    (index: number, action: ChatChartAction) => {
      if (!canApplyActions || !onApplyChartAction || !replySymbol) return;
      if (actionStates[index] === 'applied') return;
      const applied = onApplyChartAction(action, replySymbol);
      if (applied) {
        setActionStates((prev) => ({ ...prev, [index]: 'applied' }));
      }
    },
    [actionStates, canApplyActions, onApplyChartAction, replySymbol],
  );

  const applyAllSafeActions = useCallback(() => {
    if (!canApplyActions || !onApplyChartAction || !replySymbol) return;
    if (pendingSafeActionIndices.length === 0) return;
    const appliedIndices: number[] = [];
    for (const index of pendingSafeActionIndices) {
      const action = chartActions[index];
      if (!action || action.kind === 'clear_ai_drawings') continue;
      if (onApplyChartAction(action, replySymbol)) appliedIndices.push(index);
    }
    if (appliedIndices.length > 0) {
      setActionStates((prev) => {
        const next = { ...prev };
        for (const index of appliedIndices) next[index] = 'applied';
        return next;
      });
    }
  }, [canApplyActions, chartActions, onApplyChartAction, pendingSafeActionIndices, replySymbol]);

  return (
    <section
      role="complementary"
      className="chat-drawer chat-drawer-docked"
      aria-label={msg('聊天助手', 'Chat Assistant')}
      data-testid="chat-drawer"
    >
      <div className="section-heading">
          <h2>{msg('查詢助手', 'Research Assistant')}</h2>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onClose}
            aria-label={msg('關閉聊天', 'Close chat')}
          >
            <CloseIcon />
            {msg('關閉', 'Close')}
          </button>
        </div>
        <p className="tiny muted-copy">
          {msg(
            '可查詢個股近期行情、圖表技術結構（VCP／均線／AVWAP／資金流）、財報與新聞、帳戶持倉與研究報告，並可發起研究與整理圖表建議或方案草稿；無法下單、撤單、啟停交易或修改風控上限。',
            'Reads recent stock quotes, chart overlays (VCP/MA/AVWAP/flow), earnings & news, holdings, and research reports; can start research and draft plans, but cannot place/cancel orders or alter risk limits.',
          )}
        </p>
        {!paired && (
          <p role="alert" className="state-banner">
            {msg('請先配對登入。', 'Please pair and sign in first.')}
          </p>
        )}
        {paired && status && !modelReady && (
          <p role="status" className="state-banner" data-testid="chat-unavailable">
            {status.reason
              ? refusalCopy(status.reason, msg)
              : msg(
                  '此部署未啟用對話模型，目前僅能使用單一唯讀工具。',
                  'Chat model is disabled on this deployment; only single read-only tools are available.',
                )}
          </p>
        )}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send('model');
          }}
        >
          <div className="chat-lens-row">
            <label htmlFor="chat-playbook-lens">{msg('分析視角', 'Analysis lens')}</label>
            <select
              id="chat-playbook-lens"
              className="select"
              aria-label={msg('分析視角', 'Analysis lens')}
              data-testid="chat-playbook-lens"
              value={playbookLens}
              onChange={(event) =>
                setPlaybookLens(event.target.value as ChatPlaybookLens)
              }
            >
              {CHAT_PLAYBOOK_LENSES.map((option) => (
                <option key={option.value} value={option.value}>
                  {msg(LENS_LABEL_ZH[option.value], LENS_LABEL_EN[option.value])}
                </option>
              ))}
            </select>
          </div>
          {modelReady && availableModels.length > 0 && (
            <div className="chat-lens-row">
              <label htmlFor="chat-model">{msg('模型', 'Model')}</label>
              <select
                id="chat-model"
                className="select"
                aria-label={msg('對話模型', 'Chat model')}
                data-testid="chat-model"
                value={effectiveModel}
                onChange={(event) => setSelectedModel(event.target.value)}
              >
                {availableModels.map((modelName) => (
                  <option key={modelName} value={modelName}>
                    {modelName}
                  </option>
                ))}
              </select>
            </div>
          )}
          {visionReady && (
            <label className="chat-attach-row" htmlFor="chat-attach-chart">
              <input
                id="chat-attach-chart"
                type="checkbox"
                data-testid="chat-attach-chart"
                checked={attachChart}
                onChange={(event) => setAttachChart(event.target.checked)}
              />
              <span>
                {msg(
                  `附帶目前 ${chartContext?.symbol ?? ''} K 線截圖（唯讀視覺）`,
                  `Attach current ${chartContext?.symbol ?? ''} chart screenshot (read-only)`,
                )}
              </span>
            </label>
          )}
          <label htmlFor="chat-message">{msg('想查什麼', 'What would you like to inspect')}</label>
          <textarea
            id="chat-message"
            className="textarea"
            aria-label={msg('聊天訊息', 'Chat message')}
            maxLength={2000}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder={msg(
              '例如：幫我查看 AAPL 與 MSFT 的持倉與最新研究',
              'e.g. Check AAPL & MSFT holdings and latest research',
            )}
          />
          <button
            type="submit"
            className="btn btn-primary"
            disabled={!paired || busy || !message.trim() || !modelReady}
          >
            {busy ? msg('思考中…', 'Thinking…') : msg('送出問題', 'Send question')}
          </button>
        </form>
        {visionNote && (
          <p role="status" className="tiny muted-copy" data-testid="chat-vision-note">
            {visionNote}
          </p>
        )}
        <details className="chat-tools">
          <summary>{msg('改用單一唯讀工具', 'Use a single read-only tool')}</summary>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send('tool');
            }}
          >
            <label htmlFor="chat-tool">{msg('唯讀工具', 'Read-only tool')}</label>
            <select
              id="chat-tool"
              className="select"
              aria-label={msg('聊天工具', 'Chat tool')}
              value={tool}
              onChange={(event) => setTool(event.target.value as ReadOnlyTool)}
            >
              {READ_ONLY_TOOLS.map((name) => (
                <option key={name} value={name}>
                  {msg(TOOL_LABEL[name][0], TOOL_LABEL[name][1])}
                </option>
              ))}
            </select>
            {tool === 'read_report' && (
              <label htmlFor="chat-report">{msg('報告編號', 'Report ID')}</label>
            )}
            {tool === 'read_report' && (
              <input
                id="chat-report"
                className="input"
                aria-label={msg('報告 job ID', 'Report job ID')}
                value={report}
                onChange={(event) => setReport(event.target.value)}
              />
            )}
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!paired || busy || !message.trim()}
            >
              {msg('送出唯讀查詢', 'Run read-only tool')}
            </button>
          </form>
        </details>
        {failure && (
          <p role="alert" className="state-banner">
            {lang === 'en' && containsCjk(failure) ? 'Request failed; please try again.' : failure}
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
        {chartActions.length > 0 && (
          <section
            className="chat-chart-actions"
            data-testid="chat-chart-actions"
            data-execution-authority="none"
            aria-label={msg('AI 圖表顯示建議', 'AI chart display suggestions')}
          >
            <div className="inspector-card-head">
              <strong>
                {msg('圖表顯示建議', 'Chart display suggestions')}
                {replySymbol ? ` · ${replySymbol}` : ''}
              </strong>
              {safeActionIndices.length > 0 && onApplyChartAction && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  data-testid="chat-actions-apply-all"
                  disabled={!canApplyActions || pendingSafeActionIndices.length === 0}
                  onClick={applyAllSafeActions}
                >
                  {pendingSafeActionIndices.length === 0
                    ? msg('已套用全部顯示建議', 'All display suggestions applied')
                    : msg('套用全部顯示建議', 'Apply all display suggestions')}
                </button>
              )}
            </div>
            <p className="tiny muted-copy">
              {msg(
                '唯讀圖表顯示建議 · 不具下單或委託權限',
                'Read-only chart display suggestions · No order authority',
              )}
            </p>
            {symbolMismatch && (
              <p className="tiny muted-copy" role="status" data-testid="chat-action-symbol-mismatch">
                {msg(
                  `此批建議屬於 ${replySymbol}，目前檢視的是 ${currentSymbol ?? '非個股圖表'}；請切換回 ${replySymbol} 後再套用或清除。`,
                  `These suggestions belong to ${replySymbol}, while you are viewing ${currentSymbol ?? 'another view'}; switch back to ${replySymbol} before applying or clearing.`,
                )}
              </p>
            )}
            <ul className="chat-action-list">
              {chartActions.map((action, index) => {
                const state = actionStates[index];
                if (action.kind === 'clear_ai_drawings') {
                  return (
                    <li
                      key={`clear-${index}`}
                      className="chat-action-card chat-action-confirm"
                      data-testid="chat-action-confirm-clear"
                    >
                      <p>
                        {symbolMismatch
                          ? msg(
                              `確認清除 ${replySymbol} 的 AI 參考繪圖？（僅清除該標的之 AI 繪圖，保留自訂水平線）`,
                              `Confirm clearing AI reference drawings for ${replySymbol}? (Removes AI drawings only and preserves your custom lines)`,
                            )
                          : msg(
                              `確認清除${replySymbol ? ` ${replySymbol} 的` : ''} AI 參考繪圖？（目前共 ${aiDrawingCount} 項；僅清除 AI 繪圖，保留您的自訂水平線）`,
                              `Confirm clearing AI reference drawings${replySymbol ? ` for ${replySymbol}` : ''}? (${aiDrawingCount} active; removes AI drawings only and preserves your custom lines)`,
                            )}
                      </p>
                      {state === 'applied' ? (
                        <span className="pill up" data-testid={`chat-action-status-${index}`}>
                          {msg('已清除 AI 繪圖', 'AI drawings cleared')}
                        </span>
                      ) : state === 'dismissed' ? (
                        <span className="pill gray" data-testid={`chat-action-status-${index}`}>
                          {msg('已取消清除', 'Clear cancelled')}
                        </span>
                      ) : (
                        <div className="inspector-action-buttons">
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            data-testid="chat-confirm-clear-btn"
                            disabled={!canApplyActions}
                            onClick={() => applyOneAction(index, action)}
                          >
                            {msg('確認清除 AI 繪圖', 'Confirm clear AI drawings')}
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            data-testid="chat-cancel-clear-btn"
                            onClick={() =>
                              setActionStates((prev) => ({ ...prev, [index]: 'dismissed' }))
                            }
                          >
                            {msg('取消', 'Cancel')}
                          </button>
                        </div>
                      )}
                    </li>
                  );
                }
                return (
                  <li key={`${action.kind}-${index}`} className="chat-action-card">
                    <span>{describeChartAction(action, msg)}</span>
                    <div className="inspector-action-buttons">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        data-testid={`chat-action-apply-${index}`}
                        disabled={!canApplyActions || state === 'applied'}
                        onClick={() => applyOneAction(index, action)}
                      >
                        {state === 'applied'
                          ? msg('已套用', 'Applied')
                          : msg('套用到圖表', 'Apply to chart')}
                      </button>
                      {state === 'applied' && (
                        <span className="pill up" data-testid={`chat-action-status-${index}`}>
                          {msg('已套用', 'Applied')}
                        </span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        {jobs.length > 0 && (
          <div className="chat-started" data-testid="chat-started-jobs">
            <p className="tiny">{msg('本回合啟動的研究：', 'Research started in this turn:')}</p>
            <ul>
              {jobs.map((job) => (
                <li key={job.job_id}>
                  <span className="pill amber" data-testid="chat-started-origin">
                    {job.origin === 'chat'
                      ? msg('由聊天發起', 'Started via Chat')
                      : msg('手動發起', 'Manual')}
                  </span>{' '}
                  <code data-testid="chat-started-job-id">{job.job_id.slice(0, 8)}</code>
                  {job.role
                    ? ` · ${RESEARCH_ROLE_LABELS[job.role] ? msg(RESEARCH_ROLE_LABELS[job.role][0], RESEARCH_ROLE_LABELS[job.role][1]) : job.role}`
                    : ''}
                </li>
              ))}
            </ul>
            <p className="tiny muted-copy">
              {msg(
                '研究工作會同步顯示於研究報告頁面，並受同一份月預算與佇列上限約束。',
                'Jobs sync to Research Reports under the same monthly budget and queue limits.',
              )}
            </p>
          </div>
        )}
        {reply?.mode === 'read_only' && reply.data != null && (
          <details className="chat-raw">
            <summary>{msg('原始資料', 'Raw data')}</summary>
            <pre className="chat-raw-data" data-testid="chat-raw-data">
              {JSON.stringify(reply.data, null, 2)}
            </pre>
          </details>
        )}
        {cited.length > 0 && (
          <p className="tiny muted-copy" data-testid="chat-cited">
            {msg('引用報告：', 'Cited reports: ')}{cited.join(msg('、', ', '))}
          </p>
        )}
    </section>
  );
}

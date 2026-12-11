import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const QUICK_PROMPTS = [
  {
    label: 'Low-stock & VIP policy',
    text: 'Which items are currently low on stock, which of them are top sellers, and what is our VIP stockout policy?',
  },
  {
    label: 'Restock NV-HUB-USBC9',
    text: 'Propose restocking NV-HUB-USBC9 by 25 units.',
  },
  {
    label: 'Create order (Elena)',
    text: 'Propose an order for Elena Vance (ID 1) for 2 units of NV-MOU-PRO.',
  },
  {
    label: 'At-risk & retention',
    text: 'Which customers are AT_RISK, what are their recent orders, and what retention policy applies?',
  },
];

export default function ChatPane({
  messages,
  sending,
  liveStatus,
  actionBusyId,
  activeTraceMsgId,
  onSend,
  onApprove,
  onReject,
  onSelectTrace,
}) {
  const [input, setInput] = useState('');
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  function handleSubmit(e) {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sending) return;
    setInput('');
    onSend(trimmed);
  }

  return (
    <main className="flex-1 bg-slate-50 flex flex-col justify-between min-w-0 min-h-0">
      <div className="px-6 py-6 flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto space-y-5">
        {messages.length === 0 ? (
          <div className="py-20 max-w-md mx-auto text-center space-y-2">
            <h1 className="text-sm font-semibold text-slate-900">
              Ask about inventory, customers, or policies
            </h1>
            <p className="text-xs text-slate-500 leading-relaxed">
              Requests are orchestrated live across Spring Boot gRPC microservices, Policy RAG, and Gemini with local Ollama fallback.
            </p>
          </div>
        ) : (
          messages.map((m) => {
            if (m.role === 'user') {
              return (
                <div key={m.id} className="flex justify-end fade-in">
                  <div className="max-w-[82%] rounded-lg bg-blue-700 text-white px-3.5 py-2.5 text-sm leading-relaxed shadow-sm">
                    {m.content}
                  </div>
                </div>
              );
            }

            const failoverUsed = m.llm?.failover_used;

            return (
              <div key={m.id} className="fade-in max-w-[92%] bg-white border border-slate-200/90 rounded-lg px-4 py-3.5 shadow-sm text-sm text-slate-800 leading-relaxed">
                {m.degraded && m.degradedServices?.length > 0 && (
                  <div className="mb-2.5 px-3 py-2 rounded-md bg-red-50 border border-red-200 text-xs text-red-700">
                    Partial answer — <span className="font-mono">{m.degradedServices.join(', ')}</span> unavailable.
                  </div>
                )}

                {failoverUsed && (
                  <div className="mb-2.5 px-3 py-2 rounded-md bg-amber-50 border border-amber-200 text-xs text-amber-800">
                    Cloud LLM unavailable — answered by local Ollama (<span className="font-mono">{m.llm.model}</span>).
                  </div>
                )}

                {m.error ? (
                  <div className="px-3 py-2 rounded-md bg-red-50 border border-red-200 text-xs text-red-700">
                    {m.error}
                  </div>
                ) : (
                  <div className="chat-markdown">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                  </div>
                )}

                {m.pendingActions?.length > 0 && (
                  <div className="mt-3 space-y-2.5">
                    {m.pendingActions.map((act) => {
                      const busy = actionBusyId === act.action_id;

                      if (act.status === 'PENDING') {
                        return (
                          <div
                            key={act.action_id}
                            className="p-3.5 rounded-md bg-slate-50 border border-slate-200 space-y-2"
                          >
                            <div className="text-xs font-medium text-slate-600">
                              Action requires approval
                            </div>
                            <div className="text-xs font-mono text-slate-900">{act.summary}</div>
                            <div className="flex items-center gap-2 pt-1">
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => onApprove(m.id, act.action_id)}
                                className="bg-blue-700 hover:bg-blue-800 disabled:opacity-50 text-white px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer"
                              >
                                {busy ? 'Executing...' : 'Approve'}
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => onReject(m.id, act.action_id)}
                                className="bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-50 px-3 py-1.5 rounded-md text-xs font-medium cursor-pointer"
                              >
                                Reject
                              </button>
                            </div>
                          </div>
                        );
                      }

                      if (act.status === 'APPROVED') {
                        return (
                          <div
                            key={act.action_id}
                            className="text-xs font-mono text-slate-700 border-l-2 border-blue-700 pl-3 py-0.5"
                          >
                            Approved and executed — {act.executionNote || act.summary}
                          </div>
                        );
                      }

                      if (act.status === 'FAILED') {
                        return (
                          <div
                            key={act.action_id}
                            className="px-3 py-2 rounded-md bg-red-50 border border-red-200 text-xs text-red-700"
                          >
                            Execution failed: {act.executionError}
                          </div>
                        );
                      }

                      return (
                        <div key={act.action_id} className="text-xs text-slate-400">
                          Proposal rejected. Database unchanged.
                        </div>
                      );
                    })}
                  </div>
                )}
                {m.traces?.length > 0 && (
                  <button
                    type="button"
                    onClick={() => onSelectTrace(m.id, m.traces)}
                    className={`mt-2 text-[11px] font-mono cursor-pointer ${
                      activeTraceMsgId === m.id
                        ? 'text-blue-700 font-semibold'
                        : 'text-slate-400 hover:text-slate-600'
                    }`}
                  >
                    {m.traces.length} calls ·{' '}
                    {Math.round(
                      m.traces.reduce((acc, t) => acc + (Number(t.latency_ms) || 0), 0)
                    )}
                    ms
                  </button>
                )}
              </div>
            );
          })
        )}

        {sending && (
          <div className="fade-in inline-flex items-center gap-2 bg-white border border-slate-200 rounded-lg px-3.5 py-2 shadow-sm text-xs text-slate-600 font-mono">
            <span className="w-2 h-2 rounded-full bg-blue-700 animate-pulse shrink-0" />
            <span>{liveStatus || 'Starting request...'}</span>
          </div>
        )}
        <div ref={bottomRef} />
        </div>
      </div>

      <div className="px-6 py-4 border-t border-slate-200 bg-white shrink-0">
        <div className="max-w-3xl mx-auto space-y-2.5">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
          <span className="text-slate-400">Try:</span>
          {QUICK_PROMPTS.map((p) => (
            <button
              key={p.label}
              type="button"
              disabled={sending}
              onClick={() => onSend(p.text)}
              className="hover:text-blue-700 disabled:opacity-40 underline decoration-slate-300 underline-offset-2 cursor-pointer"
            >
              {p.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={sending}
            placeholder="Ask about inventory, VIPs, top sellers, or propose an action..."
            className="flex-1 bg-slate-50 border border-slate-300 rounded-md px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:border-blue-600 focus:bg-white disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            className="bg-blue-700 hover:bg-blue-800 disabled:opacity-40 text-white px-4 py-2 rounded-md text-xs font-semibold cursor-pointer"
          >
            Send
          </button>
        </form>
        </div>
      </div>
    </main>
  );
}

import React from 'react';

export default function ActivityTab({ traces, sending, liveStatus }) {
  if ((!traces || traces.length === 0) && !sending) {
    return (
      <div className="text-xs text-slate-400 py-10 text-center">
        No activity yet.
      </div>
    );
  }

  const maxMs = Math.max(...(traces || []).map((t) => Number(t.latency_ms) || 0), 10);
  const maxLog = Math.log10(maxMs + 1);

  return (
    <div className="space-y-2">
      {(traces || []).map((t, idx) => {
        const ms = Number(t.latency_ms) || 0;
        // log10 scale keeps 2ms, 20ms, 200ms, and 9000ms visually distinct
        const pct = ms <= 0
          ? 2
          : Math.max(3, Math.min(100, Math.round((Math.log10(ms + 1) / maxLog) * 100)));
        const isWarn = t.status === 'FAILOVER' || t.status === 'SKIPPED';
        const isErr = t.status !== 'OK' && !isWarn;

        const barColor = isErr ? '#dc2626' : isWarn ? '#d97706' : '#1d4ed8';

        const shortMethod = (t.method || '').includes('/')
          ? t.method.split('/')[1]
          : t.method;
        const callLabel = t.params ? `${shortMethod}(${t.params})` : shortMethod;

        return (
          <div
            key={`${t.service}-${t.method}-${idx}`}
            className="fade-in bg-white border border-slate-200 rounded-md px-3 py-2.5"
          >
            <div className="flex items-center justify-between gap-2 text-xs">
              <div className="truncate" title={`${t.service} · ${t.method}${t.params ? `(${t.params})` : ''}`}>
                <span className="font-semibold text-slate-900">{t.service}</span>
                <span className="font-mono text-slate-500 ml-1.5">{callLabel}</span>
              </div>
              <div className="flex items-center gap-2 shrink-0 font-mono">
                {isErr && <span className="text-red-600 font-semibold">{t.status}</span>}
                {isWarn && <span className="text-amber-700 font-semibold">{t.status}</span>}
                <span className="text-slate-500">{ms}ms</span>
              </div>
            </div>

            {t.error && (
              <div className="mt-1 text-[11px] font-mono text-slate-500 truncate" title={t.error}>
                {t.error}
              </div>
            )}

            <div className="mt-2 h-1 w-full rounded-full bg-slate-100 overflow-hidden">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{ width: `${pct}%`, backgroundColor: barColor }}
              />
            </div>
          </div>
        );
      })}
      {sending && (
        <div className="fade-in bg-white border border-blue-200 rounded-md px-3 py-2.5 flex items-center gap-2 text-xs font-mono text-blue-700">
          <span className="w-2 h-2 rounded-full bg-blue-700 animate-pulse shrink-0" />
          <span className="truncate">{liveStatus || 'Running...'}</span>
        </div>
      )}
    </div>
  );
}

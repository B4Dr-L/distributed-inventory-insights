import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  approveAction,
  fetchCustomers,
  fetchInventoryItems,
  fetchSystemStatus,
  rejectAction,
  streamChatMessage,
} from './api';
import ActivityTab from './components/ActivityTab';
import ChatPane from './components/ChatPane';
import DataTab from './components/DataTab';

export default function App() {
  const [tab, setTab] = useState('activity');
  const [panelOpen, setPanelOpen] = useState(true);
  const [status, setStatus] = useState(null);
  const [browserOnline, setBrowserOnline] = useState(navigator.onLine);
  const [inventory, setInventory] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [inventoryError, setInventoryError] = useState(null);
  const [customersError, setCustomersError] = useState(null);

  const [messages, setMessages] = useState([]);
  const [traces, setTraces] = useState([]);
  const [activeTraceMsgId, setActiveTraceMsgId] = useState(null);
  const [sending, setSending] = useState(false);
  const [liveStatus, setLiveStatus] = useState('');
  const [actionBusyId, setActionBusyId] = useState(null);
  const prevHealthRef = useRef({ inv: null, ins: null });

  const refreshData = useCallback(async () => {
    const [invRes, cusRes] = await Promise.allSettled([
      fetchInventoryItems(),
      fetchCustomers(),
    ]);

    if (invRes.status === 'fulfilled') {
      setInventory(invRes.value.data || []);
      setInventoryError(null);
    } else {
      setInventoryError(invRes.reason?.message || 'Inventory service unavailable.');
    }

    if (cusRes.status === 'fulfilled') {
      setCustomers(cusRes.value.data || []);
      setCustomersError(null);
    } else {
      setCustomersError(cusRes.reason?.message || 'Insights service unavailable.');
    }
  }, []);

  const refreshSystem = useCallback(async () => {
    try {
      const s = await fetchSystemStatus();
      setStatus(s);

      // refresh data tables automatically whenever a service flips UP <-> DOWN
      const invState = s?.services?.['spring-inventory']?.status || null;
      const insState = s?.services?.['spring-insights']?.status || null;
      const prev = prevHealthRef.current;
      if (
        (prev.inv !== null && prev.inv !== invState) ||
        (prev.ins !== null && prev.ins !== insState)
      ) {
        refreshData();
      }
      prevHealthRef.current = { inv: invState, ins: insState };
    } catch {
      // keep last known status if orchestrator is restarting
    }
  }, [refreshData]);

  const refreshAll = useCallback(async () => {
    await Promise.all([refreshSystem(), refreshData()]);
  }, [refreshSystem, refreshData]);

  useEffect(() => {
    refreshAll();
    const timer = setInterval(refreshSystem, 5000);

    const onOnline = () => {
      setBrowserOnline(true);
      refreshSystem();
    };
    const onOffline = () => {
      setBrowserOnline(false);
      refreshSystem();
    };
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);

    return () => {
      clearInterval(timer);
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, [refreshAll, refreshSystem]);

  async function handleSend(text) {
    const userMsg = { id: `u_${Date.now()}`, role: 'user', content: text };
    const history = messages
      .filter((m) => !m.error && m.content)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [...prev, userMsg]);
    setTraces([]);
    setActiveTraceMsgId(null);
    setLiveStatus('Starting request...');
    setSending(true);
    setTab('activity');

    let finished = false;
    const streamedTraces = [];

    try {
      await streamChatMessage(text, history, {
        onStatus: (label) => {
          setLiveStatus(label);
        },
        onTrace: (entry) => {
          streamedTraces.push(entry);
          setTraces([...streamedTraces]);
        },
        onDone: (res) => {
          finished = true;
          const msgId = `a_${Date.now()}`;
          const finalTraces = res.trace || streamedTraces;
          const botMsg = {
            id: msgId,
            role: 'assistant',
            content: res.reply,
            llm: res.llm,
            degraded: res.degraded,
            degradedServices: res.degraded_services || [],
            pendingActions: res.pending_actions || [],
            traces: finalTraces,
          };
          setMessages((prev) => [...prev, botMsg]);
          setTraces(finalTraces);
          setActiveTraceMsgId(msgId);
          refreshSystem();
        },
        onError: (evt) => {
          finished = true;
          const errId = `e_${Date.now()}`;
          const errTraces = evt.trace?.length ? evt.trace : streamedTraces;
          setMessages((prev) => [
            ...prev,
            { id: errId, role: 'assistant', error: evt.detail || 'Request failed', traces: errTraces },
          ]);
          setTraces(errTraces);
          setActiveTraceMsgId(errId);
        },
      });

      if (!finished) {
        setMessages((prev) => [
          ...prev,
          { id: `e_${Date.now()}`, role: 'assistant', error: 'Stream closed unexpectedly.', traces: streamedTraces },
        ]);
      }
    } catch (err) {
      const errId = `e_${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        { id: errId, role: 'assistant', error: err.message, traces: streamedTraces },
      ]);
      if (streamedTraces.length) {
        setTraces(streamedTraces);
        setActiveTraceMsgId(errId);
      }
    } finally {
      setSending(false);
      setLiveStatus('');
    }
  }

  async function handleApprove(messageId, actionId) {
    setActionBusyId(actionId);
    try {
      const res = await approveAction(actionId);
      const d = res.data;
      const actionType = res.action?.action_type;
      const note =
        actionType === 'CREATE_ITEM' && d?.sku
          ? `Created ${d.sku} (${d.name}) with ${d.stock_quantity} units`
          : d?.sku
          ? `${d.sku} stock is now ${d.stock_quantity} units`
          : d?.id
          ? `Order #${d.id} created ($${d.total_amount})`
          : 'Completed';

      setMessages((prev) =>
        prev.map((m) =>
          m.id !== messageId
            ? m
            : {
                ...m,
                pendingActions: m.pendingActions.map((a) =>
                  a.action_id === actionId
                    ? { ...a, status: 'APPROVED', executionNote: note }
                    : a
                ),
              }
        )
      );
      if (res.trace?.length) {
        setTraces(res.trace);
        setActiveTraceMsgId(null);
      }
      await refreshAll();
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id !== messageId
            ? m
            : {
                ...m,
                pendingActions: m.pendingActions.map((a) =>
                  a.action_id === actionId
                    ? { ...a, status: 'FAILED', executionError: err.message }
                    : a
                ),
              }
        )
      );
      if (err.payload?.trace) {
        setTraces(err.payload.trace);
        setActiveTraceMsgId(null);
      }
    } finally {
      setActionBusyId(null);
    }
  }

  async function handleReject(messageId, actionId) {
    setActionBusyId(actionId);
    try {
      await rejectAction(actionId);
      setMessages((prev) =>
        prev.map((m) =>
          m.id !== messageId
            ? m
            : {
                ...m,
                pendingActions: m.pendingActions.map((a) =>
                  a.action_id === actionId ? { ...a, status: 'REJECTED' } : a
                ),
              }
        )
      );
    } finally {
      setActionBusyId(null);
    }
  }

  function handleSelectTrace(msgId, msgTraces) {
    setTraces(msgTraces);
    setActiveTraceMsgId(msgId);
    setTab('activity');
    setPanelOpen(true);
  }

  function handleNewChat() {
    setMessages([]);
    setTraces([]);
    setActiveTraceMsgId(null);
  }

  const invDown = status?.services?.['spring-inventory']?.status === 'DOWN';
  const insDown = status?.services?.['spring-insights']?.status === 'DOWN';

  const cloudConfigured = status?.llm?.cloud_configured !== false;
  const cloudReachable = status?.llm?.cloud_reachable !== false && browserOnline;
  const cloudChaos = Boolean(status?.llm?.cloud_chaos_outage);
  const usingOllama = !cloudConfigured || !cloudReachable || cloudChaos;

  const serviceAlert =
    invDown && insDown
      ? 'Inventory & Insights Down'
      : invDown
      ? 'Inventory Down'
      : insDown
      ? 'Insights Down'
      : null;

  const llmAlert = !cloudReachable
    ? 'No Internet · Ollama Fallback'
    : !cloudConfigured || cloudChaos
    ? 'Ollama Fallback'
    : null;

  const activeModel = usingOllama
    ? `ollama / ${status?.llm?.ollama_model || 'qwen2.5:3b'}`
    : status?.llm?.cloud_model || 'gemini-3.5-flash-lite';

  const totalTraceMs = Math.round(
    traces.reduce((acc, t) => acc + (Number(t.latency_ms) || 0), 0)
  );

  return (
    <div className="h-screen flex flex-col bg-white text-slate-900 overflow-hidden">
      <header className="h-12 px-5 border-b border-slate-200 bg-white flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <span className="w-2.5 h-2.5 rounded-sm bg-blue-700 inline-block shrink-0" />
          <span className="text-sm font-semibold tracking-tight text-slate-900">NovaTech</span>
          <span className="text-slate-300">/</span>
          <span className="text-xs text-slate-500 truncate">Inventory &amp; Customer Insights</span>
        </div>

        <div className="flex items-center gap-2.5 text-xs shrink-0">
          {serviceAlert && (
            <span className="px-2 py-0.5 rounded font-medium border bg-red-50 text-red-700 border-red-200">
              {serviceAlert}
            </span>
          )}
          {llmAlert && (
            <span className="px-2 py-0.5 rounded font-medium border bg-amber-50 text-amber-800 border-amber-200">
              {llmAlert}
            </span>
          )}
          <span className="font-mono text-slate-500 hidden sm:inline">{activeModel}</span>
          <button
            type="button"
            onClick={handleNewChat}
            className="px-2.5 py-1 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50 cursor-pointer font-medium"
          >
            New chat
          </button>
          <button
            type="button"
            onClick={() => setPanelOpen((v) => !v)}
            aria-label={panelOpen ? 'Hide inspector panel' : 'Show inspector panel'}
            title={panelOpen ? 'Hide panel' : 'Show panel'}
            className={`p-1.5 rounded-md border cursor-pointer transition-colors ${
              panelOpen
                ? 'border-slate-300 bg-slate-100 text-slate-800 hover:bg-slate-200/70'
                : 'border-slate-200 bg-white text-slate-500 hover:bg-slate-50 hover:text-slate-800'
            }`}
          >
            <svg
              className="w-4 h-4"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <rect x="1.5" y="2.5" width="13" height="11" rx="1.5" />
              <line x1="10" y1="2.5" x2="10" y2="13.5" />
              {panelOpen && <rect x="10.5" y="3" width="3.5" height="10" fill="currentColor" opacity="0.2" stroke="none" />}
            </svg>
          </button>
        </div>
      </header>

      <div className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden">
        <ChatPane
          messages={messages}
          sending={sending}
          liveStatus={liveStatus}
          actionBusyId={actionBusyId}
          activeTraceMsgId={activeTraceMsgId}
          onSend={handleSend}
          onApprove={handleApprove}
          onReject={handleReject}
          onSelectTrace={handleSelectTrace}
        />

        <aside
          className={`bg-slate-100/80 flex flex-col shrink-0 overflow-hidden transition-all duration-300 ease-in-out ${
            panelOpen
              ? 'h-[45vh] lg:h-auto lg:w-[42%] xl:w-[40%] border-t lg:border-t-0 lg:border-l border-slate-300 opacity-100'
              : 'h-0 lg:h-auto lg:w-0 border-0 opacity-0 pointer-events-none'
          }`}
        >
          <div className="px-5 bg-slate-100 border-b border-slate-200 flex items-center justify-between shrink-0 min-w-[300px]">
            <div className="flex items-center gap-5 text-xs">
              {['activity', 'data'].map((name) => {
                const active = tab === name;
                const label = name.charAt(0).toUpperCase() + name.slice(1);
                return (
                  <button
                    key={name}
                    type="button"
                    onClick={() => {
                      setTab(name);
                      if (name === 'data') refreshAll();
                    }}
                    className={`py-3 border-b-2 cursor-pointer ${
                      active
                        ? 'font-semibold text-blue-700 border-blue-700'
                        : 'font-medium text-slate-500 hover:text-slate-800 border-transparent'
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <span className="text-xs font-mono text-slate-400">
              {tab === 'activity' && traces.length > 0
                ? `${traces.length} calls · ${totalTraceMs}ms`
                : ''}
            </span>
          </div>

          <div className="p-5 flex-1 overflow-y-auto min-h-0 min-w-[300px]">
            {tab === 'activity' && (
              <ActivityTab traces={traces} sending={sending} liveStatus={liveStatus} />
            )}
            {tab === 'data' && (
              <DataTab
                kpis={status?.kpis}
                inventory={inventory}
                customers={customers}
                inventoryError={inventoryError}
                customersError={customersError}
                onRefresh={refreshAll}
              />
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

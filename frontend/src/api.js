async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.detail || `Request failed (${res.status})`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export function fetchSystemStatus() {
  return request('/api/system/status');
}

export function fetchInventoryItems() {
  return request('/api/inventory/items');
}

export function fetchStockMovements(sku) {
  return request(`/api/inventory/items/${encodeURIComponent(sku)}/movements`);
}

export function fetchCustomers() {
  return request('/api/insights/customers');
}

export function fetchCustomerOrders(customerId) {
  return request(`/api/insights/customers/${customerId}/orders`);
}

export function sendChatMessage(message, history = []) {
  return request('/api/chat', {
    method: 'POST',
    body: JSON.stringify({ message, history }),
  });
}

export async function streamChatMessage(message, history = [], handlers = {}) {
  const res = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history }),
  });

  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || `Request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // parse complete SSE frames separated by blank lines
    const parts = buffer.split('\n\n');
    buffer = parts.pop() || '';

    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith('data:')) continue;
      const evt = JSON.parse(line.slice(5).trim());
      if (evt.type === 'status') handlers.onStatus?.(evt.label);
      else if (evt.type === 'trace') handlers.onTrace?.(evt.entry);
      else if (evt.type === 'done') handlers.onDone?.(evt.payload);
      else if (evt.type === 'error') handlers.onError?.(evt);
    }
  }
}

export function approveAction(actionId) {
  return request(`/api/actions/${actionId}/approve`, { method: 'POST' });
}

export function rejectAction(actionId) {
  return request(`/api/actions/${actionId}/reject`, { method: 'POST' });
}

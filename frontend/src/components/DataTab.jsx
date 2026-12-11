import React, { useEffect, useState } from 'react';
import { fetchCustomerOrders, fetchStockMovements } from '../api';

export default function DataTab({
  kpis,
  inventory,
  customers,
  inventoryError,
  customersError,
  onRefresh,
}) {
  const [selectedSku, setSelectedSku] = useState(null);
  const [movements, setMovements] = useState([]);
  const [movementsLoading, setMovementsLoading] = useState(false);

  const [selectedCustomerId, setSelectedCustomerId] = useState(null);
  const [orders, setOrders] = useState([]);
  const [ordersLoading, setOrdersLoading] = useState(false);

  const fmt = (val) => (val === null || val === undefined ? '—' : val);

  // refresh expanded row details when parent inventory or customer data updates
  useEffect(() => {
    if (!selectedSku) return;
    setMovementsLoading(true);
    fetchStockMovements(selectedSku)
      .then((res) => setMovements(res.data || []))
      .catch(() => setMovements([]))
      .finally(() => setMovementsLoading(false));
  }, [selectedSku, inventory]);

  useEffect(() => {
    if (!selectedCustomerId) return;
    setOrdersLoading(true);
    fetchCustomerOrders(selectedCustomerId)
      .then((res) => setOrders(res.data || []))
      .catch(() => setOrders([]))
      .finally(() => setOrdersLoading(false));
  }, [selectedCustomerId, customers]);

  function toggleSku(sku) {
    setSelectedSku((prev) => (prev === sku ? null : sku));
  }

  function toggleCustomer(id) {
    setSelectedCustomerId((prev) => (prev === id ? null : id));
  }

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-4 gap-2">
        <div className="bg-white border border-slate-200 rounded-md px-3 py-2">
          <div className="text-xs text-slate-500">SKUs</div>
          <div className="text-base font-semibold font-mono tabular-nums text-slate-900 mt-0.5">
            {fmt(kpis?.total_skus)}
          </div>
        </div>
        <div className="bg-white border border-slate-200 rounded-md px-3 py-2">
          <div className="text-xs text-slate-500">Low</div>
          <div className="text-base font-semibold font-mono tabular-nums text-amber-700 mt-0.5">
            {fmt(kpis?.low_stock_alerts)}
          </div>
        </div>
        <div className="bg-white border border-slate-200 rounded-md px-3 py-2">
          <div className="text-xs text-slate-500">VIP</div>
          <div className="text-base font-semibold font-mono tabular-nums text-slate-900 mt-0.5">
            {fmt(kpis?.vip_customers)}
          </div>
        </div>
        <div className="bg-white border border-slate-200 rounded-md px-3 py-2">
          <div className="text-xs text-slate-500">At-Risk</div>
          <div className="text-base font-semibold font-mono tabular-nums text-slate-900 mt-0.5">
            {fmt(kpis?.at_risk_customers)}
          </div>
        </div>
      </div>

      <div>
        <div className="flex items-center justify-between mb-2">
          <span className="text-xs font-semibold text-slate-600">
            Inventory <span className="font-normal text-slate-400">(click row for movements)</span>
          </span>
          <button
            type="button"
            onClick={onRefresh}
            className="text-xs text-blue-700 hover:underline cursor-pointer"
          >
            Refresh
          </button>
        </div>

        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          {inventoryError ? (
            <div className="px-3.5 py-4 text-xs text-red-600 text-center">{inventoryError}</div>
          ) : (
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="px-3 py-2 font-medium">SKU</th>
                  <th className="px-3 py-2 font-medium">Product</th>
                  <th className="px-3 py-2 font-medium text-right">Stock</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {inventory.map((item) => {
                  const open = selectedSku === item.sku;
                  return (
                    <React.Fragment key={item.sku}>
                      <tr
                        onClick={() => toggleSku(item.sku)}
                        className={`cursor-pointer hover:bg-slate-50 ${open ? 'bg-blue-50/40' : ''}`}
                      >
                        <td className="px-3 py-2 font-mono text-slate-900">{item.sku}</td>
                        <td className="px-3 py-2 text-slate-600 truncate max-w-[165px]" title={item.name}>
                          {item.name}
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-mono ${
                            item.is_low_stock ? 'text-amber-700 font-semibold' : 'text-slate-600'
                          }`}
                        >
                          {item.stock_quantity}
                          {item.is_low_stock ? ' (low)' : ''}
                        </td>
                      </tr>
                      {open && (
                        <tr className="bg-slate-50/80">
                          <td colSpan={3} className="px-3 py-2.5 text-[11px] font-mono text-slate-600">
                            {movementsLoading ? (
                              <span className="text-slate-400">Loading stock history...</span>
                            ) : movements.length === 0 ? (
                              <span className="text-slate-400">No recorded stock movements.</span>
                            ) : (
                              <div className="space-y-1">
                                {movements.slice(0, 5).map((m) => (
                                  <div key={m.id} className="flex items-center justify-between gap-2">
                                    <span>
                                      <span className={m.delta > 0 ? 'text-blue-700 font-semibold' : 'text-slate-700'}>
                                        {m.delta > 0 ? `+${m.delta}` : m.delta}
                                      </span>{' '}
                                      {m.reason}
                                    </span>
                                    <span className="text-slate-400">{m.created_at?.slice(0, 10)}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div>
        <div className="text-xs font-semibold text-slate-600 mb-2">
          Customers <span className="font-normal text-slate-400">(click row for orders)</span>
        </div>
        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          {customersError ? (
            <div className="px-3.5 py-4 text-xs text-red-600 text-center">{customersError}</div>
          ) : (
            <div className="divide-y divide-slate-100 text-xs">
              {customers.map((c) => {
                const open = selectedCustomerId === c.id;
                return (
                  <div key={c.id}>
                    <button
                      type="button"
                      onClick={() => toggleCustomer(c.id)}
                      className={`w-full px-3 py-2 flex items-center justify-between gap-2 text-left cursor-pointer hover:bg-slate-50 ${
                        open ? 'bg-blue-50/40' : ''
                      }`}
                    >
                      <span className="truncate">
                        <span className="font-medium text-slate-900">{c.full_name}</span>
                        <span className="text-slate-400"> · {c.city}</span>
                      </span>
                      <span
                        className={`font-mono shrink-0 ${
                          c.segment === 'VIP'
                            ? 'text-blue-700'
                            : c.segment === 'AT_RISK'
                            ? 'text-amber-700'
                            : 'text-slate-400'
                        }`}
                      >
                        {c.segment}
                      </span>
                    </button>
                    {open && (
                      <div className="px-3 py-2.5 bg-slate-50/80 border-t border-slate-100 text-[11px] font-mono text-slate-600">
                        {ordersLoading ? (
                          <span className="text-slate-400">Loading orders...</span>
                        ) : orders.length === 0 ? (
                          <span className="text-slate-400">No orders found.</span>
                        ) : (
                          <div className="space-y-1.5">
                            {orders.slice(0, 4).map((o) => (
                              <div key={o.id} className="space-y-0.5">
                                <div className="flex items-center justify-between">
                                  <span className="text-slate-800 font-semibold">
                                    #{o.id} · {o.status}
                                  </span>
                                  <span>${Number(o.total_amount).toFixed(2)}</span>
                                </div>
                                <div className="text-slate-400 truncate">
                                  {(o.items || []).map((i) => `${i.quantity}x ${i.item_sku}`).join(', ')}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

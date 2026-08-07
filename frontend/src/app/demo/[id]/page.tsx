"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ApiError,
  DemoAccount,
  DemoWalletState,
  Order,
  Position,
  TradeJournalEntry,
  cancelDemoOrder,
  closeDemoPosition,
  evaluateOpenOrders,
  getDemoAccount,
  getDemoPortfolio,
  listDemoOrders,
  listDemoPositions,
  listDemoTrades,
  placeDemoOrder,
  resetDemoAccount,
} from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

type Tab = "portfolio" | "positions" | "orders" | "trades" | "settings";

const TABS: { id: Tab; label: string }[] = [
  { id: "portfolio", label: "Portfolio" },
  { id: "positions", label: "Positions" },
  { id: "orders", label: "Orders" },
  { id: "trades", label: "Trade History" },
  { id: "settings", label: "Settings" },
];

export default function DemoAccountPage() {
  const params = useParams<{ id: string }>();
  const accountId = params.id;

  const [tab, setTab] = useState<Tab>("portfolio");
  const [account, setAccount] = useState<DemoAccount | null>(null);
  const [portfolio, setPortfolio] = useState<DemoWalletState | null>(null);
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [trades, setTrades] = useState<TradeJournalEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [acc, pf, pos, ord, trd] = await Promise.all([
        getDemoAccount(accountId),
        getDemoPortfolio(accountId),
        listDemoPositions(accountId, false),
        listDemoOrders(accountId),
        listDemoTrades(accountId),
      ]);
      setAccount(acc);
      setPortfolio(pf);
      setPositions(pos.positions);
      setOrders(ord.orders);
      setTrades(trd.trades);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load account data.");
    }
  }, [accountId]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">{account?.name ?? "Demo Account"}</h1>
          <p className="text-sm text-slate-400 mt-1">
            {account && (
              <>
                {account.base_currency} · initial capital {account.initial_capital} · fully
                simulated
              </>
            )}
          </p>
        </div>
        <Link
          href={`/demo/${accountId}/replay`}
          className="rounded border border-slate-700 hover:bg-slate-800 px-3 py-2 text-sm"
        >
          Market Replay
        </Link>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded border border-emerald-800 bg-emerald-950/50 px-4 py-2 text-sm text-emerald-300">
          {notice}
        </div>
      )}

      <nav className="flex gap-2 border-b border-slate-800 text-sm">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-2 -mb-px border-b-2 ${
              tab === t.id ? "border-indigo-500 text-white" : "border-transparent text-slate-400"
            }`}
          >
            {t.label}
          </button>
        ))}
      </nav>

      {tab === "portfolio" && <PortfolioTab portfolio={portfolio} />}
      {tab === "positions" && (
        <PositionsTab
          accountId={accountId}
          positions={positions}
          onChanged={refreshAll}
          setNotice={setNotice}
          setError={setError}
        />
      )}
      {tab === "orders" && (
        <OrdersTab
          accountId={accountId}
          orders={orders}
          onChanged={refreshAll}
          setNotice={setNotice}
          setError={setError}
        />
      )}
      {tab === "trades" && <TradesTab trades={trades} />}
      {tab === "settings" && (
        <SettingsTab account={account} accountId={accountId} onChanged={refreshAll} setNotice={setNotice} />
      )}
    </div>
  );
}

const fmt = fmtNumber;

function PortfolioTab({ portfolio }: { portfolio: DemoWalletState | null }) {
  if (!portfolio) return <span className="text-slate-500 text-sm">Loading…</span>;
  const returnPositive = Number(portfolio.total_return) >= 0;
  return (
    <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <WidgetCard title="Portfolio Value">{fmt(portfolio.portfolio_value)} {portfolio.base_currency}</WidgetCard>
      <WidgetCard title="Cash Value">{fmt(portfolio.cash_value)}</WidgetCard>
      <WidgetCard title="Asset Value">{fmt(portfolio.asset_value)}</WidgetCard>
      <WidgetCard title="Available Balance">{fmt(portfolio.available_balance)}</WidgetCard>
      <WidgetCard title="Locked Balance">{fmt(portfolio.locked_balance)}</WidgetCard>
      <WidgetCard title="Unrealized P&L">{fmt(portfolio.unrealized_pnl)}</WidgetCard>
      <WidgetCard title="Realized P&L">{fmt(portfolio.realized_pnl)}</WidgetCard>
      <WidgetCard title="Fees Paid">{fmt(portfolio.fees_paid_total)}</WidgetCard>
      <WidgetCard title="Total Return">
        <span className={returnPositive ? "text-emerald-400" : "text-rose-400"}>
          {fmt(portfolio.total_return)} ({fmt(portfolio.return_pct)}%)
        </span>
      </WidgetCard>
    </section>
  );
}

function PositionsTab({
  accountId,
  positions,
  onChanged,
  setNotice,
  setError,
}: {
  accountId: string;
  positions: Position[] | null;
  onChanged: () => void;
  setNotice: (s: string | null) => void;
  setError: (s: string | null) => void;
}) {
  async function onClose(symbol: string) {
    setNotice(null);
    setError(null);
    try {
      await closeDemoPosition(accountId, symbol);
      setNotice(`Closed position in ${symbol}.`);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to close position.");
    }
  }

  const open = (positions ?? []).filter((p) => Number(p.quantity) > 0);

  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/60 overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-slate-400 text-xs uppercase">
          <tr>
            <th className="text-left px-4 py-2">Symbol</th>
            <th className="text-right px-4 py-2">Quantity</th>
            <th className="text-right px-4 py-2">Avg Entry</th>
            <th className="text-right px-4 py-2">Realized P&L</th>
            <th className="px-4 py-2"></th>
          </tr>
        </thead>
        <tbody>
          {open.length === 0 ? (
            <tr>
              <td colSpan={5} className="px-4 py-4 text-slate-500 text-center">
                No open positions.
              </td>
            </tr>
          ) : (
            open.map((p) => (
              <tr key={p.position_id} className="border-t border-slate-800">
                <td className="px-4 py-2">{p.symbol}</td>
                <td className="px-4 py-2 text-right">{fmt(p.quantity)}</td>
                <td className="px-4 py-2 text-right">{fmt(p.average_entry_price)}</td>
                <td className="px-4 py-2 text-right">{fmt(p.realized_pnl)}</td>
                <td className="px-4 py-2 text-right">
                  <button
                    onClick={() => onClose(p.symbol)}
                    className="rounded border border-rose-800 text-rose-300 hover:bg-rose-950/50 px-2 py-1 text-xs"
                  >
                    Close
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </section>
  );
}

function OrdersTab({
  accountId,
  orders,
  onChanged,
  setNotice,
  setError,
}: {
  accountId: string;
  orders: Order[] | null;
  onChanged: () => void;
  setNotice: (s: string | null) => void;
  setError: (s: string | null) => void;
}) {
  const [symbol, setSymbol] = useState("BTC-INR");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [orderType, setOrderType] = useState<Order["order_type"]>("market");
  const [quantity, setQuantity] = useState("0.001");
  const [price, setPrice] = useState("");
  const [stopPrice, setStopPrice] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const needsPrice = orderType === "limit" || orderType === "stop_limit";
  const needsStopPrice = orderType === "stop_loss" || orderType === "take_profit" || orderType === "stop_limit";

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const outcome = await placeDemoOrder(accountId, {
        symbol,
        side,
        order_type: orderType,
        quantity,
        price: needsPrice ? price : undefined,
        stop_price: needsStopPrice ? stopPrice : undefined,
      });
      setNotice(
        `Order ${outcome.order.status}` +
          (outcome.fills.length ? ` — ${outcome.fills.length} fill(s) at avg ${outcome.order.average_fill_price ?? "n/a"}` : "")
      );
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to place order.");
    } finally {
      setSubmitting(false);
    }
  }

  async function onCancel(orderId: string) {
    setError(null);
    try {
      await cancelDemoOrder(accountId, orderId);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to cancel order.");
    }
  }

  async function onEvaluate() {
    setError(null);
    try {
      await evaluateOpenOrders(accountId, symbol);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to re-evaluate orders.");
    }
  }

  const openOrders = (orders ?? []).filter((o) => o.status === "open" || o.status === "partially_filled");
  const historicalOrders = (orders ?? []).filter((o) => o.status !== "open" && o.status !== "partially_filled");

  return (
    <div className="space-y-6">
      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium mb-4">Place manual demo order</h2>
        <form onSubmit={onSubmit} className="grid grid-cols-2 sm:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Symbol</label>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Side</label>
            <select
              value={side}
              onChange={(e) => setSide(e.target.value as "buy" | "sell")}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            >
              <option value="buy">Buy</option>
              <option value="sell">Sell</option>
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Order type</label>
            <select
              value={orderType}
              onChange={(e) => setOrderType(e.target.value as Order["order_type"])}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            >
              <option value="market">Market</option>
              <option value="limit">Limit</option>
              <option value="stop_loss">Stop Loss</option>
              <option value="take_profit">Take Profit</option>
              <option value="stop_limit">Stop Limit</option>
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Quantity</label>
            <input
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              inputMode="decimal"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          {needsPrice && (
            <div>
              <label className="block text-xs text-slate-400 mb-1">Limit price</label>
              <input
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                inputMode="decimal"
                className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
              />
            </div>
          )}
          {needsStopPrice && (
            <div>
              <label className="block text-xs text-slate-400 mb-1">Stop price</label>
              <input
                value={stopPrice}
                onChange={(e) => setStopPrice(e.target.value)}
                inputMode="decimal"
                className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
              />
            </div>
          )}
          <div className="col-span-2 sm:col-span-3 flex gap-3">
            <button
              type="submit"
              disabled={submitting}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              Place order
            </button>
            <button
              type="button"
              onClick={onEvaluate}
              className="rounded border border-slate-700 hover:bg-slate-800 px-4 py-2 text-sm"
            >
              Re-check open orders for {symbol}
            </button>
          </div>
        </form>
      </section>

      <OrderTable title="Open Orders" orders={openOrders} onCancel={onCancel} />
      <OrderTable title="Order History" orders={historicalOrders} />
    </div>
  );
}

function OrderTable({
  title,
  orders,
  onCancel,
}: {
  title: string;
  orders: Order[];
  onCancel?: (orderId: string) => void;
}) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/60 overflow-x-auto">
      <h3 className="text-xs font-medium uppercase tracking-wide text-slate-400 px-4 pt-3">{title}</h3>
      <table className="w-full text-sm mt-2">
        <thead className="text-slate-400 text-xs uppercase">
          <tr>
            <th className="text-left px-4 py-2">Symbol</th>
            <th className="text-left px-4 py-2">Side</th>
            <th className="text-left px-4 py-2">Type</th>
            <th className="text-right px-4 py-2">Requested</th>
            <th className="text-right px-4 py-2">Filled</th>
            <th className="text-left px-4 py-2">Status</th>
            {onCancel && <th className="px-4 py-2"></th>}
          </tr>
        </thead>
        <tbody>
          {orders.length === 0 ? (
            <tr>
              <td colSpan={onCancel ? 7 : 6} className="px-4 py-4 text-slate-500 text-center">
                None.
              </td>
            </tr>
          ) : (
            orders.map((o) => (
              <tr key={o.order_id} className="border-t border-slate-800">
                <td className="px-4 py-2">{o.symbol}</td>
                <td className="px-4 py-2 capitalize">{o.side}</td>
                <td className="px-4 py-2">{o.order_type}</td>
                <td className="px-4 py-2 text-right">{fmt(o.requested_quantity)}</td>
                <td className="px-4 py-2 text-right">{fmt(o.filled_quantity)}</td>
                <td className="px-4 py-2">
                  <StatusBadge label={o.status} />
                </td>
                {onCancel && (
                  <td className="px-4 py-2 text-right">
                    {(o.status === "open" || o.status === "partially_filled") && (
                      <button
                        onClick={() => onCancel(o.order_id)}
                        className="rounded border border-rose-800 text-rose-300 hover:bg-rose-950/50 px-2 py-1 text-xs"
                      >
                        Cancel
                      </button>
                    )}
                  </td>
                )}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </section>
  );
}

function TradesTab({ trades }: { trades: TradeJournalEntry[] | null }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/60 overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-slate-400 text-xs uppercase">
          <tr>
            <th className="text-left px-4 py-2">Symbol</th>
            <th className="text-right px-4 py-2">Entry</th>
            <th className="text-right px-4 py-2">Exit</th>
            <th className="text-right px-4 py-2">Quantity</th>
            <th className="text-right px-4 py-2">Net P&L</th>
            <th className="text-left px-4 py-2">Closed</th>
          </tr>
        </thead>
        <tbody>
          {!trades || trades.length === 0 ? (
            <tr>
              <td colSpan={6} className="px-4 py-4 text-slate-500 text-center">
                No closed trades yet.
              </td>
            </tr>
          ) : (
            trades.map((t) => (
              <tr key={t.trade_id} className="border-t border-slate-800">
                <td className="px-4 py-2">{t.symbol}</td>
                <td className="px-4 py-2 text-right">{fmt(t.entry_price)}</td>
                <td className="px-4 py-2 text-right">{fmt(t.exit_price)}</td>
                <td className="px-4 py-2 text-right">{fmt(t.quantity)}</td>
                <td className={`px-4 py-2 text-right ${Number(t.net_pnl) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                  {fmt(t.net_pnl)}
                </td>
                <td className="px-4 py-2">{new Date(t.closed_at).toLocaleString()}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </section>
  );
}

function SettingsTab({
  account,
  accountId,
  onChanged,
  setNotice,
}: {
  account: DemoAccount | null;
  accountId: string;
  onChanged: () => void;
  setNotice: (s: string | null) => void;
}) {
  const [resetting, setResetting] = useState(false);

  async function onReset() {
    if (!confirm("Reset this demo account? All orders, positions, and trade history will be wiped.")) {
      return;
    }
    setResetting(true);
    try {
      await resetDemoAccount(accountId);
      setNotice("Demo account reset to initial capital.");
      onChanged();
    } finally {
      setResetting(false);
    }
  }

  if (!account) return <span className="text-slate-500 text-sm">Loading…</span>;

  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5 space-y-4">
      <div className="grid grid-cols-2 gap-4 text-sm">
        <div>
          <div className="text-slate-400 text-xs uppercase">Base currency</div>
          <div>{account.base_currency}</div>
        </div>
        <div>
          <div className="text-slate-400 text-xs uppercase">Initial capital</div>
          <div>{account.initial_capital}</div>
        </div>
        <div>
          <div className="text-slate-400 text-xs uppercase">Max position size</div>
          <div>{account.max_position_size_pct}%</div>
        </div>
        <div>
          <div className="text-slate-400 text-xs uppercase">Max open positions</div>
          <div>{account.max_open_positions}</div>
        </div>
        <div>
          <div className="text-slate-400 text-xs uppercase">Maker / Taker fee</div>
          <div>
            {account.maker_fee_bps} bps / {account.taker_fee_bps} bps
          </div>
        </div>
        <div>
          <div className="text-slate-400 text-xs uppercase">Slippage model</div>
          <div>{account.slippage_model}</div>
        </div>
      </div>
      <button
        onClick={onReset}
        disabled={resetting}
        className="rounded border border-rose-800 text-rose-300 hover:bg-rose-950/50 disabled:opacity-50 px-4 py-2 text-sm"
      >
        Reset demo account
      </button>
    </section>
  );
}

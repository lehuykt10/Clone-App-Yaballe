"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Loading, Pager, Tabs, Title } from "@/components/ui";
import { api, ApiError, money, useAction, useApi, when } from "@/lib/api";
import type { Connections, Order } from "@/lib/types";

export default function OrdersPage() {
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const { data, meta, error: loadError, reload } = useApi<Order[]>(`/orders?status=${status}&page=${page}`);
  const { data: conn } = useApi<Connections>("/connections");
  const { busy, error, notice, run } = useAction();
  const hasDemo = conn?.demo_mode && conn.ebay_accounts.some((a) => a.mode === "demo");

  /** Every action refreshes the list, also after a failure: the order may have changed state. */
  const act = (fn: () => Promise<string | void>) => run(async () => { try { return await fn(); } finally { await reload(); } });

  const place = (o: Order) => {
    if (!confirm(`Tạo đơn trên AliExpress cho "${o.title}" x${o.quantity}, gửi tới ${o.ship_to?.name}?\nBạn sẽ thanh toán trên AliExpress sau bước này.`)) return;
    void act(async () => {
      try {
        await api("POST", `/orders/${o.id}/place`, {});
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 422 || !confirm(`${e.message}\n\nVẫn đặt hàng?`)) throw e;
        await api("POST", `/orders/${o.id}/place`, { accept_loss: true });
      }
      return "Đã tạo đơn AliExpress. Hãy vào AliExpress để thanh toán.";
    });
  };

  const manual = (o: Order) => {
    const number = prompt("Mã đơn hàng AliExpress bạn đã đặt:")?.trim();
    if (!number) return;
    const cost = prompt(`Tổng tiền đã trả (${o.currency}):`)?.trim().replace(",", ".");
    if (!cost || Number.isNaN(Number(cost))) return;
    void act(async () => { await api("POST", `/orders/${o.id}/manual`, { source_order_id: number, source_cost: Number(cost) }); });
  };

  const tracking = (o: Order, ask: boolean) => {
    const number = ask ? prompt("Mã tracking:")?.trim() : "";
    if (ask && !number) return;
    void act(async () => { await api("POST", `/orders/${o.id}/tracking`, { number }); return "Đã cập nhật tracking lên eBay."; });
  };

  return (
    <>
      <Title actions={<>
        {hasDemo && <button className="btn" disabled={busy} onClick={() => act(async () => { await api("POST", "/orders/demo"); })}>Tạo đơn demo</button>}
        <button className="btn btn-primary" disabled={busy} onClick={() => act(async () => `Có ${(await api<{ new: number }>("POST", "/orders/sync")).data.new} đơn mới.`)}>Đồng bộ đơn eBay</button>
      </>}>Đơn hàng</Title>
      <Tabs value={status} options={["pending", "check", "ordered", "shipped", "cancelled"]} onChange={(s) => { setStatus(s); setPage(1); }} />
      {error && <Alert>{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      {!data ? <Loading error={loadError} /> : data.length === 0 ? <div className="card text-center text-sm text-slate-600">Chưa có đơn hàng nào.</div> : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr><th>Đơn eBay</th><th>Sản phẩm</th><th>Người nhận</th><th className="text-right">Tiền</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
            <tbody>
              {data.map((o) => (
                <tr key={o.id}>
                  <td className="whitespace-nowrap"><p className="font-medium">{o.ebay_order_id}</p><p className="text-xs text-slate-500">{when(o.created_at)}<br />{o.account}</p></td>
                  <td className="min-w-56">
                    {o.listing_id ? <Link className="hover:underline" href={`/listings/${o.listing_id}`}>{o.title}</Link> : o.title}
                    <p className="text-xs text-slate-500">{Object.values(o.options).join(" / ")} x{o.quantity} {o.source_url && <a className="underline" href={o.source_url} target="_blank" rel="noreferrer">AliExpress</a>}</p>
                  </td>
                  <td className="min-w-44 text-xs">{o.ship_to ? <>{o.ship_to.name}<br />{o.ship_to.line1} {o.ship_to.line2}<br />{o.ship_to.city}, {o.ship_to.state} {o.ship_to.zip}, {o.ship_to.country}<br />{o.ship_to.phone}</> : "Đã xoá theo yêu cầu của eBay"}</td>
                  <td className="text-right whitespace-nowrap tabular-nums">{money(o.sale_total, o.currency)}
                    {o.profit !== null && <p className={`text-xs ${o.profit < 0 ? "text-red-700" : "text-green-700"}`}>Lãi {money(o.profit, o.currency)}</p>}</td>
                  <td className="max-w-64"><Badge status={o.status} />
                    {o.source_order_id && <p className="mt-1 text-xs">AliExpress: {o.source_order_id}</p>}
                    {o.tracking_number && <p className="text-xs">Tracking: {o.tracking_number}</p>}
                    {o.error && <p className="mt-1 text-xs text-red-700">{o.error}</p>}</td>
                  <td>
                    <div className="flex flex-col gap-1">
                      {o.status === "pending" && o.listing_id && <button className="btn btn-primary" disabled={busy} onClick={() => place(o)}>Đặt trên AliExpress</button>}
                      {(o.status === "pending" || o.status === "check") && <button className="btn" disabled={busy} onClick={() => manual(o)}>Đã đặt thủ công</button>}
                      {(o.status === "check" || o.status === "ordering") && <button className="btn" disabled={busy} onClick={() => { if (confirm("Bạn đã kiểm tra trên AliExpress và chắc chắn CHƯA có đơn này?")) void act(async () => { await api("POST", `/orders/${o.id}/reset`); }); }}>Chưa có đơn, đặt lại</button>}
                      {o.status === "ordered" && <button className="btn" disabled={busy} onClick={() => tracking(o, false)}>Lấy tracking</button>}
                      {o.status === "ordered" && <button className="btn" disabled={busy} onClick={() => tracking(o, true)}>Nhập tracking</button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager page={page} pages={meta.pages} onPage={setPage} />
    </>
  );
}

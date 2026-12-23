"use client";

import Link from "next/link";
import { EventList } from "@/components/events";
import { Loading, Title } from "@/components/ui";
import { money, useApi } from "@/lib/api";
import type { AppEvent, Connections } from "@/lib/types";

type Dashboard = {
  listings: Record<string, number>; orders: Record<string, number>; events: AppEvent[];
  last_30_days: { currency: string; orders: number; revenue: number; profit: number; without_cost: number }[];
};

export default function DashboardPage() {
  const { data, error } = useApi<Dashboard>("/dashboard");
  const { data: conn } = useApi<Connections>("/connections");
  if (!data || !conn) return <Loading error={error} />;

  const account = conn.ebay_accounts[0];
  const total = Object.values(data.listings).reduce((a, b) => a + b, 0);
  const steps: [string, string, boolean][] = [
    ["Kết nối tài khoản eBay (hoặc tài khoản demo)", "/settings", !!account],
    ["Kết nối AliExpress (không cần nếu dùng demo)", "/settings", !!conn.aliexpress || account?.mode === "demo"],
    ["Chọn chính sách bán hàng eBay", "/settings", !!account?.config.location_key],
    ["Import sản phẩm đầu tiên", "/import", total > 0],
  ];
  const tiles: [string, number, string][] = [
    ["Đang bán", data.listings.active ?? 0, "/listings?status=active"],
    ["Hết hàng", data.listings.out_of_stock ?? 0, "/listings?status=out_of_stock"],
    ["Bản nháp", data.listings.draft ?? 0, "/listings?status=draft"],
    ["Lỗi", data.listings.error ?? 0, "/listings?status=error"],
    ["Đơn chờ đặt hàng", (data.orders.pending ?? 0) + (data.orders.check ?? 0), "/orders"],
  ];

  return (
    <>
      <Title actions={<Link className="btn btn-primary" href="/import">Import sản phẩm</Link>}>Tổng quan</Title>
      {steps.some(([, , done]) => !done) && (
        <section className="card">
          <h2 className="mb-2 font-medium">Bắt đầu</h2>
          <ol className="space-y-1 text-sm">
            {steps.map(([label, href, done]) => (
              <li key={label}>{done ? <span className="text-slate-500">✓ {label}</span> : <Link className="text-brand underline" href={href}>○ {label}</Link>}</li>
            ))}
          </ol>
        </section>
      )}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {tiles.map(([label, value, href]) => (
          <Link key={label} href={href} className="card hover:border-slate-400">
            <p className="text-sm text-slate-500">{label}</p>
            <p className="text-2xl font-semibold tabular-nums">{value}</p>
          </Link>
        ))}
      </section>
      <section className="card">
        <h2 className="mb-2 font-medium">30 ngày qua</h2>
        {data.last_30_days.length === 0 && <p className="text-sm text-slate-500">Chưa có đơn hàng nào.</p>}
        {data.last_30_days.map((t) => (
          <div key={t.currency} className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
            <p>Đơn hàng <b className="tabular-nums">{t.orders}</b></p>
            <p>Doanh thu <b className="tabular-nums">{money(t.revenue, t.currency)}</b></p>
            <p>Lợi nhuận ước tính <b className="tabular-nums">{money(t.profit, t.currency)}</b></p>
            {t.without_cost > 0 && <p className="text-slate-500">({t.without_cost} đơn chưa có giá vốn, chưa tính lợi nhuận)</p>}
          </div>
        ))}
      </section>
      <section className="card">
        <h2 className="mb-2 font-medium">Hoạt động gần đây</h2>
        <EventList events={data.events} />
      </section>
    </>
  );
}

"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Alert, Badge, Loading, Pager, Tabs, Title } from "@/components/ui";
import { api, download, money, useAction, useApi, when } from "@/lib/api";
import type { ListingSummary } from "@/lib/types";

const FILTERS = ["draft", "active", "out_of_stock", "error", "ended"];

function Listings() {
  const params = useSearchParams();
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const { busy, error, notice, run } = useAction();
  const { data, meta, error: loadError, reload } = useApi<ListingSummary[]>(
    `/listings?status=${status}&page=${page}&q=${encodeURIComponent(q)}`,
    (rows) => rows.some((r) => r.status === "importing" || r.status === "publishing"),
  );

  useEffect(() => {
    const timer = setTimeout(() => { setQ(typed.trim()); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [typed]);
  useEffect(() => setSelected(new Set()), [status, q, page]);

  const rows = data ?? [];
  const ids = [...selected];
  const all = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n; });

  const publish = () => run(async () => {
    const { data: d } = await api<{ started: number }>("POST", "/listings/publish", { ids });
    setSelected(new Set());
    await reload();
    return `Đang đăng ${d.started} sản phẩm lên eBay.`;
  });

  return (
    <>
      <Title actions={<>
        <button className="btn" disabled={busy || !ids.length} onClick={() => run(() => download("/listings/export", { ids }, "ebay-upload.csv"))}>Xuất CSV eBay</button>
        <button className="btn btn-primary" disabled={busy || !ids.length} onClick={publish}>Đăng lên eBay{ids.length ? ` (${ids.length})` : ""}</button>
      </>}>Sản phẩm</Title>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={status} options={FILTERS} onChange={(s) => { setStatus(s); setPage(1); }} />
        <input className="input max-w-xs" type="search" placeholder="Tìm tiêu đề, mã AliExpress, mã eBay" aria-label="Tìm sản phẩm"
          value={typed} onChange={(e) => setTyped(e.target.value)} />
      </div>
      {error && <Alert>{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      {!data ? <Loading error={loadError} /> : rows.length === 0 ? (
        <div className="card text-center text-sm text-slate-600">Không có sản phẩm nào. <Link className="text-brand underline" href="/import">Import sản phẩm</Link></div>
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr>
              <th className="w-8"><input type="checkbox" aria-label="Chọn tất cả" checked={all} onChange={() => setSelected(all ? new Set() : new Set(rows.map((r) => r.id)))} /></th>
              <th>Sản phẩm</th><th>Trạng thái</th><th className="text-right">Giá bán</th><th className="text-right">Lãi từ</th>
              <th className="text-right">Tồn eBay</th><th>Kiểm tra lần cuối</th>
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><input type="checkbox" aria-label={`Chọn ${r.title}`} checked={selected.has(r.id)} onChange={() => toggle(r.id)} /></td>
                  <td className="min-w-64">
                    <div className="flex gap-3">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      {r.image ? <img src={r.image} alt="" className="size-12 rounded object-cover" /> : <div className="size-12 shrink-0 rounded bg-slate-200" />}
                      <div className="min-w-0">
                        <Link className="font-medium hover:underline" href={`/listings/${r.id}`}>{r.title}</Link>
                        <p className="flex flex-wrap gap-x-3 text-xs text-slate-500">
                          <span>{r.account}</span>{r.variant_count > 1 && <span>{r.variant_count} phân loại</span>}
                          {r.is_demo ? <span>Dữ liệu demo</span> : <a className="underline" href={r.source_url} target="_blank" rel="noreferrer">AliExpress</a>}
                          {r.ebay_url && <a className="underline" href={r.ebay_url} target="_blank" rel="noreferrer">eBay</a>}
                          {r.vero_hits.length > 0 && <span className="font-medium text-red-700">VeRO: {r.vero_hits.join(", ")}</span>}
                        </p>
                        {r.error && <p className="mt-1 text-xs text-red-700">{r.error}</p>}
                      </div>
                    </div>
                  </td>
                  <td><Badge status={r.status} /></td>
                  <td className="text-right whitespace-nowrap tabular-nums">{money(r.price_min, r.currency)}{r.price_max !== r.price_min && <> – {money(r.price_max, r.currency)}</>}</td>
                  <td className={`text-right tabular-nums ${(r.profit_min ?? 0) < 0 ? "text-red-700" : ""}`}>{money(r.profit_min, r.currency)}</td>
                  <td className="text-right tabular-nums">{r.quantity}</td>
                  <td className="whitespace-nowrap text-slate-500">{when(r.last_checked_at)}{!r.monitor_enabled && <p className="text-xs">Tắt theo dõi</p>}</td>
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

export default function ListingsPage() {
  return <Suspense fallback={<Loading />}><Listings /></Suspense>;
}

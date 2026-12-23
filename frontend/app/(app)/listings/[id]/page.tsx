"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { EventList } from "@/components/events";
import { Alert, Badge, Field, Loading, Title } from "@/components/ui";
import { api, money, useAction, useApi, when } from "@/lib/api";
import type { ListingDetail, Variant } from "@/lib/types";

type Category = { id: string; name: string };

export default function ListingPage() {
  const { id } = useParams<{ id: string }>();
  const { data, error, reload } = useApi<ListingDetail>(`/listings/${id}`, (d) => d.status === "importing" || d.status === "publishing");
  if (!data) return <Loading error={error} />;
  // Remount the form whenever the server moves the listing on, so it never shows stale values.
  return <Editor key={`${data.status}:${data.last_checked_at}`} item={data} reload={reload} />;
}

function Editor({ item, reload }: { item: ListingDetail; reload: () => Promise<void> }) {
  const router = useRouter();
  const live = item.status === "active" || item.status === "out_of_stock";
  const working = item.status === "importing" || item.status === "publishing";
  const failedImport = item.variants.length === 0;

  const [title, setTitle] = useState(item.ebay_title);
  const [description, setDescription] = useState(item.description);
  const [images, setImages] = useState(item.images);
  const [aspects, setAspects] = useState(() => Object.entries(item.aspects).map(([k, v]) => ({ name: k, value: v.join(", ") })));
  const [category, setCategory] = useState<Category>({ id: item.category_id, name: item.category_name });
  const [ack, setAck] = useState(item.vero_ack);
  const [monitor, setMonitor] = useState(item.monitor_enabled);
  const [variants, setVariants] = useState<(Variant & { text: string })[]>(() => item.variants.map((v) => ({ ...v, text: v.price.toFixed(2) })));
  const [newImage, setNewImage] = useState("");
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Category[] | null>(null);
  const [required, setRequired] = useState<string[]>([]);
  const { busy, error, notice, run } = useAction();

  useEffect(() => {
    if (live || working || !category.id) return;
    let stale = false;
    api<string[]>("GET", `/listings/${item.id}/required-aspects?category_id=${category.id}`)
      .then(({ data }) => { if (!stale) setRequired(data); })
      .catch(() => { if (!stale) setRequired([]); }); // publishing checks this again
    return () => { stale = true; };
  }, [category.id, item.id, live, working]);

  const optionNames = new Set(variants.flatMap((v) => Object.keys(v.options)));
  const filled = new Set([...aspects.filter((a) => a.value.trim()).map((a) => a.name.toLowerCase()), ...[...optionNames].map((n) => n.toLowerCase())]);
  const missing = required.filter((r) => !filled.has(r.toLowerCase()));

  async function save() {
    const { data } = await api<ListingDetail>("PUT", `/listings/${item.id}`, {
      title, description, images, category_id: category.id, category_name: category.name, vero_ack: ack, monitor_enabled: monitor,
      aspects: Object.fromEntries(aspects.filter((a) => a.name.trim()).map((a) => [a.name, a.value.split(",").map((x) => x.trim()).filter(Boolean)])),
      variants: variants.map((v) => ({ id: v.id, enabled: v.enabled, price: v.text, price_locked: v.price_locked })),
    });
    setVariants(data.variants.map((v) => ({ ...v, text: v.price.toFixed(2) })));
    setAck(data.vero_ack);
    await reload();
  }

  const patch = (vid: string, change: Partial<Variant & { text: string }>) =>
    setVariants((vs) => vs.map((v) => (v.id === vid ? { ...v, ...change } : v)));

  if (working || failedImport) {
    return (
      <>
        <Title actions={<Badge status={item.status} />}>{item.title}</Title>
        {working ? <Loading /> : (
          <div className="card space-y-3">
            <Alert>{item.error}</Alert>
            {error && <Alert>{error}</Alert>}
            <div className="flex gap-2">
              <button className="btn btn-primary" disabled={busy} onClick={() => run(async () => { await api("POST", `/listings/${item.id}/retry-import`); await reload(); })}>Thử import lại</button>
              <button className="btn btn-danger" disabled={busy} onClick={() => run(async () => { await api("DELETE", `/listings/${item.id}`); router.push("/listings"); })}>Xoá</button>
            </div>
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <Title actions={<>
        {live && <button className="btn" disabled={busy} onClick={() => run(async () => { await api("POST", `/listings/${item.id}/check`).finally(reload); return "Đã kiểm tra nguồn và cập nhật eBay."; })}>Kiểm tra ngay</button>}
        {live && <button className="btn btn-danger" disabled={busy} onClick={() => { if (confirm("Gỡ sản phẩm này khỏi eBay?")) void run(async () => { await api("POST", `/listings/${item.id}/end`); await reload(); }); }}>Gỡ khỏi eBay</button>}
        {!live && <button className="btn btn-danger" disabled={busy} onClick={() => { if (confirm("Xoá sản phẩm này?")) void run(async () => { await api("DELETE", `/listings/${item.id}`); router.push("/listings"); }); }}>Xoá</button>}
        <button className={`btn ${live ? "btn-primary" : ""}`} disabled={busy} onClick={() => run(async () => { await save(); return "Đã lưu."; })}>Lưu</button>
        {!live && <button className="btn btn-primary" disabled={busy} onClick={() => run(async () => { await save(); await api("POST", "/listings/publish", { ids: [item.id] }); await reload(); })}>Lưu và đăng lên eBay</button>}
      </>}><span className="mr-2">Sửa sản phẩm</span><Badge status={item.status} /></Title>

      {error && <Alert>{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      {item.error && <Alert>{item.error}</Alert>}
      {live && <Alert tone="warn">Sản phẩm đang bán: ở đây chỉ sửa được giá và theo dõi. Muốn sửa nội dung, hãy gỡ khỏi eBay rồi đăng lại.</Alert>}
      {item.vero_hits.length > 0 && !live && (
        <Alert tone="warn">
          <p>Phát hiện từ khoá có rủi ro vi phạm thương hiệu (VeRO): <b>{item.vero_hits.join(", ")}</b>. Hàng nhái hoặc dùng tên thương hiệu có thể khiến tài khoản eBay bị khoá.</p>
          <label className="mt-2 flex items-center gap-2"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />Tôi đã kiểm tra và chịu trách nhiệm đăng sản phẩm này</label>
        </Alert>
      )}

      <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
        <div className="min-w-0 space-y-4">
          <section className="card space-y-4">
            <Field label={`Tiêu đề eBay (${title.length}/80)`} hint={`Gốc: ${item.source_title}`}>
              <input className="input" maxLength={80} value={title} disabled={live} onChange={(e) => setTitle(e.target.value)} />
            </Field>
            <div>
              <p className="mb-1 text-sm font-medium">Danh mục eBay</p>
              <p className="text-sm">{category.id ? `${category.name} (#${category.id})` : "Chưa chọn"}</p>
              {!live && (
                <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { setFound((await api<Category[]>("GET", `/listings/${item.id}/categories?q=${encodeURIComponent(query || title)}`)).data); }); }}>
                  <input className="input" aria-label="Tìm danh mục" placeholder="Từ khoá tiếng Anh, ví dụ: pet hair remover" value={query} onChange={(e) => setQuery(e.target.value)} />
                  <button className="btn" disabled={busy}>Tìm</button>
                </form>
              )}
              {found && (
                <ul className="mt-2 divide-y divide-slate-100 rounded-md border border-slate-200 text-sm">
                  {found.length === 0 && <li className="p-2 text-slate-500">Không có gợi ý.</li>}
                  {found.map((c) => <li key={c.id}><button className="w-full p-2 text-left hover:bg-slate-50" onClick={() => { setCategory(c); setFound(null); }}>{c.name}</button></li>)}
                </ul>
              )}
            </div>
          </section>

          <section className="card overflow-x-auto p-0">
            <h2 className="p-4 pb-1 font-medium">Phân loại và giá</h2>
            <p className="px-4 pb-2 text-xs text-slate-500">Giá tự tính theo công thức trong Cài đặt. Sửa giá sẽ khoá giá đó: hệ thống không tự đổi nữa nhưng vẫn cảnh báo khi lỗ.</p>
            <table className="table">
              <thead><tr><th>Bán</th><th>Phân loại</th><th className="text-right">Giá vốn + ship</th><th className="text-right">Kho nguồn</th><th className="text-right">Tồn eBay</th><th>Giá bán ({item.currency})</th><th>Khoá giá</th><th className="text-right">Lãi ước tính</th></tr></thead>
              <tbody>
                {variants.map((v) => {
                  const label = Object.values(v.options).join(" / ") || "Mặc định";
                  const dirty = v.text !== v.price.toFixed(2);
                  return (
                    <tr key={v.id} className={v.enabled ? "" : "opacity-50"}>
                      <td><input type="checkbox" aria-label={`Bán ${label}`} checked={v.enabled} disabled={live} onChange={(e) => patch(v.id, { enabled: e.target.checked })} /></td>
                      <td>{label}</td>
                      <td className="text-right tabular-nums">{money(v.source_price + item.shipping_cost, item.currency)}</td>
                      <td className="text-right tabular-nums">{v.source_stock}</td>
                      <td className="text-right tabular-nums">{v.quantity}</td>
                      <td><input className="input w-24" inputMode="decimal" aria-label={`Giá ${label}`} value={v.text} onChange={(e) => patch(v.id, { text: e.target.value.replace(",", "."), price_locked: true })} /></td>
                      <td><input type="checkbox" aria-label={`Khoá giá ${label}`} checked={v.price_locked} onChange={(e) => patch(v.id, { price_locked: e.target.checked })} /></td>
                      <td className={`text-right tabular-nums ${v.profit < 0 ? "text-red-700" : ""}`}>{dirty ? "Lưu để tính" : money(v.profit, item.currency)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>

          <section className="card space-y-2">
            <h2 className="font-medium">Thông số (item specifics)</h2>
            {missing.length > 0 && !live && (
              <Alert tone="warn">Danh mục này bắt buộc có: {missing.map((m) => (
                <button key={m} className="mr-2 font-medium underline" onClick={() => setAspects((a) => a.some((x) => x.name.toLowerCase() === m.toLowerCase()) ? a : [...a, { name: m, value: "" }])}>+ {m}</button>
              ))}</Alert>
            )}
            {aspects.map((a, i) => (
              <div key={i} className="flex gap-2">
                <input className="input" aria-label="Tên thông số" maxLength={40} value={a.name} disabled={live} onChange={(e) => setAspects((s) => s.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                <input className="input" aria-label={`Giá trị ${a.name}`} value={a.value} disabled={live} onChange={(e) => setAspects((s) => s.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
                {!live && <button className="btn" aria-label={`Xoá ${a.name}`} onClick={() => setAspects((s) => s.filter((_, j) => j !== i))}>Xoá</button>}
              </div>
            ))}
            {!live && <button className="btn" onClick={() => setAspects((s) => [...s, { name: "", value: "" }])}>Thêm thông số</button>}
          </section>

          <section className="card space-y-3">
            <Field label="Mô tả (HTML)">
              <textarea className="input font-mono text-xs" rows={8} value={description} disabled={live} onChange={(e) => setDescription(e.target.value)} />
            </Field>
            <p className="text-sm font-medium">Xem trước</p>
            {/* sandbox with no permissions: supplier or pasted HTML can never run scripts here */}
            <iframe title="Xem trước mô tả" sandbox="" srcDoc={description} className="h-72 w-full rounded-md border border-slate-200 bg-white" />
          </section>
        </div>

        <div className="min-w-0 space-y-4">
          <section className="card space-y-2 text-sm">
            <h2 className="font-medium">Nguồn hàng</h2>
            {item.is_demo ? <p>Dữ liệu demo (không phải sản phẩm thật)</p> : <p><a className="text-brand underline" href={item.source_url} target="_blank" rel="noreferrer">Mở trên AliExpress</a></p>}
            <p>Phí ship: {money(item.shipping_cost, item.currency)}{item.shipping_days ? `, tối đa ${item.shipping_days} ngày` : ""}</p>
            {item.ebay_url && <p><a className="text-brand underline" href={item.ebay_url} target="_blank" rel="noreferrer">Mở trên eBay</a></p>}
            <p className="text-slate-500">Kiểm tra lần cuối: {when(item.last_checked_at)}</p>
            <label className="flex items-center gap-2"><input type="checkbox" checked={monitor} onChange={(e) => setMonitor(e.target.checked)} />Tự theo dõi giá và tồn kho</label>
          </section>
          <section className="card space-y-3">
            <h2 className="font-medium">Ảnh ({images.length}/24)</h2>
            <p className="text-xs text-slate-500">Ảnh đầu tiên là ảnh chính. Bấm vào ảnh để đưa lên đầu.</p>
            <div className="grid grid-cols-3 gap-2">
              {images.map((src, i) => (
                <div key={src} className="space-y-1">
                  <button className="block w-full" disabled={live} aria-label={`Đặt ảnh ${i + 1} làm ảnh chính`} onClick={() => setImages((s) => [src, ...s.filter((x) => x !== src)])}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={src} alt="" className="aspect-square w-full rounded object-cover" />
                  </button>
                  {!live && <button className="text-xs text-red-700 underline" onClick={() => setImages((s) => s.filter((x) => x !== src))}>Xoá</button>}
                </div>
              ))}
            </div>
            {!live && (
              <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const u = newImage.trim(); if (u.startsWith("https://") && !images.includes(u) && images.length < 24) { setImages([...images, u]); setNewImage(""); } }}>
                <input className="input" type="url" pattern="https://.*" aria-label="Link ảnh" placeholder="https://… link ảnh" value={newImage} onChange={(e) => setNewImage(e.target.value)} />
                <button className="btn">Thêm</button>
              </form>
            )}
          </section>
          <section className="card">
            <h2 className="mb-2 font-medium">Lịch sử</h2>
            <EventList events={item.events} />
          </section>
          <Link className="text-sm text-brand underline" href="/listings">← Danh sách sản phẩm</Link>
        </div>
      </div>
    </>
  );
}

"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { Alert, Field, Loading, Title } from "@/components/ui";
import { api, money, useAction, useApi } from "@/lib/api";
import type { Connections, EbayAccount, Prefs, Tier } from "@/lib/types";

type Policies = Record<"payment" | "return" | "fulfillment", { id: string; name: string }[]>;
type SettingsData = { prefs: Prefs; preview: { cost: number; price: number; profit: number }[] };

function AccountCard({ account, reload }: { account: EbayAccount; reload: () => Promise<void> }) {
  const [policies, setPolicies] = useState<Policies | null>(null);
  const { busy, error, notice, run } = useAction();
  const ready = !!account.config.location_key;

  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.currentTarget));
    void run(async () => { await api("PUT", `/ebay/${account.id}/config`, body); await reload(); return "Đã lưu."; });
  }

  return (
    <div className="space-y-3 rounded-md border border-slate-200 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p><b>{account.username}</b> – {account.marketplace} {account.mode === "demo" ? "(demo)" : ready ? "✓ sẵn sàng" : ""}</p>
        <div className="flex gap-2">
          {account.mode === "api" && <button className="btn" disabled={busy} onClick={() => run(async () => setPolicies((await api<Policies>("GET", `/ebay/${account.id}/policies`)).data))}>{ready ? "Đổi chính sách" : "Chọn chính sách"}</button>}
          <button className="btn btn-danger" disabled={busy} onClick={() => { if (confirm(`Ngắt kết nối ${account.username}?`)) void run(async () => { await api("DELETE", `/ebay/${account.id}`); await reload(); }); }}>Ngắt</button>
        </div>
      </div>
      {account.mode === "api" && !ready && !policies && <Alert tone="warn">Cần chọn chính sách bán hàng trước khi đăng sản phẩm.</Alert>}
      {error && <Alert>{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      {policies && (
        <form onSubmit={save} className="grid gap-3 sm:grid-cols-3">
          {([["payment", "Thanh toán"], ["return", "Đổi trả"], ["fulfillment", "Vận chuyển"]] as const).map(([kind, label]) => (
            <Field key={kind} label={label} hint={policies[kind].length ? undefined : "Chưa có chính sách nào. Tạo trong eBay → Business policies."}>
              <select className="input" name={`${kind}_policy_id`} required defaultValue={account.config[`${kind}_policy_id`]}>
                {policies[kind].map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </Field>
          ))}
          <Field label="Thành phố gửi hàng"><input className="input" name="city" required defaultValue={account.config.city ?? "Shenzhen"} /></Field>
          <Field label="Tỉnh/Bang"><input className="input" name="state" required defaultValue={account.config.state ?? "Guangdong"} /></Field>
          <Field label="Mã nước" hint="Phải đúng nơi gửi thật, ví dụ CN"><input className="input" name="country" pattern="[A-Z]{2}" maxLength={2} required defaultValue={account.config.country ?? "CN"} /></Field>
          <button className="btn btn-primary sm:col-span-3 sm:justify-self-start" disabled={busy}>Lưu</button>
        </form>
      )}
    </div>
  );
}

function ConnectionsSection() {
  const params = useSearchParams();
  const { data: conn, error: loadError, reload } = useApi<Connections>("/connections");
  const [marketplace, setMarketplace] = useState("EBAY_US");
  const { busy, error, run } = useAction();
  if (!conn) return <Loading error={loadError} />;
  const connect = (path: string) => run(async () => { window.location.href = (await api<{ url: string }>("GET", path)).data.url; });

  return (
    <>
      {params.get("connected") && <Alert tone="ok">Kết nối thành công.</Alert>}
      {params.get("error") && <Alert>Kết nối {params.get("error") === "ebay" ? "eBay" : "AliExpress"} không thành công, hãy thử lại.</Alert>}
      {error && <Alert>{error}</Alert>}
      <section className="card space-y-3">
        <h2 className="font-medium">Tài khoản eBay {conn.ebay_sandbox && <span className="text-sm font-normal text-amber-800">(đang dùng Sandbox thử nghiệm)</span>}</h2>
        {conn.ebay_accounts.map((a) => <AccountCard key={a.id} account={a} reload={reload} />)}
        <div className="flex flex-wrap gap-2">
          <select aria-label="Site eBay" className="input w-auto" value={marketplace} onChange={(e) => setMarketplace(e.target.value)}>
            {conn.marketplaces.map((m) => <option key={m}>{m}</option>)}
          </select>
          <button className="btn btn-primary" disabled={busy || !conn.ebay_ready} onClick={() => connect(`/ebay/connect?marketplace=${marketplace}`)}>Kết nối eBay</button>
          {conn.demo_mode && !conn.ebay_accounts.some((a) => a.mode === "demo") && <button className="btn" disabled={busy} onClick={() => run(async () => { await api("POST", "/ebay/demo"); await reload(); })}>Dùng tài khoản demo</button>}
        </div>
        {!conn.ebay_ready && <p className="text-sm text-slate-600">Để kết nối thật, điền EBAY_APP_ID, EBAY_CERT_ID, EBAY_RUNAME trong backend/.env.</p>}
      </section>
      <section className="card space-y-3">
        <h2 className="font-medium">AliExpress</h2>
        {conn.aliexpress ? (
          <div className="flex items-center justify-between gap-2 text-sm"><p>✓ Đã kết nối {conn.aliexpress.account}</p>
            <button className="btn btn-danger" disabled={busy} onClick={() => { if (confirm("Ngắt AliExpress? Hệ thống sẽ ngừng theo dõi giá và tồn kho.")) void run(async () => { await api("DELETE", "/aliexpress"); await reload(); }); }}>Ngắt</button></div>
        ) : <button className="btn btn-primary" disabled={busy || !conn.aliexpress_ready} onClick={() => connect("/aliexpress/connect")}>Kết nối AliExpress</button>}
        {!conn.aliexpress_ready && <p className="text-sm text-slate-600">Để kết nối, điền ALIEXPRESS_APP_KEY và ALIEXPRESS_APP_SECRET trong backend/.env.</p>}
      </section>
    </>
  );
}

const NUMBERS: [keyof Prefs, string, string][] = [
  ["profit_percent", "Lợi nhuận (%)", "Tính trên giá vốn gồm ship"],
  ["profit_fixed", "Lợi nhuận cộng thêm", "Số tiền cố định mỗi sản phẩm"],
  ["fee_percent", "Phí eBay (%)", "Khoảng 13,6% cho đa số danh mục, hãy xem mức của shop bạn"],
  ["fee_fixed", "Phí cố định mỗi đơn", "eBay US: 0.40 (đơn từ 10 trở xuống: 0.30)"],
  ["ad_percent", "Quảng cáo Promoted Listings (%)", "0 nếu không chạy"],
  ["quantity", "Số lượng hiển thị trên eBay", "Mỗi phân loại"],
  ["min_source_stock", "Tồn kho nguồn tối thiểu", "Dưới mức này coi như hết hàng"],
  ["monitor_minutes", "Kiểm tra nguồn mỗi (phút)", "Từ 15 đến 1440"],
];

function PrefsSection() {
  const { data, error: loadError, reload } = useApi<SettingsData>("/settings");
  const [form, setForm] = useState<Record<string, string>>({});
  const [tiers, setTiers] = useState<Record<keyof Tier, string>[]>([]);
  const { busy, error, notice, run } = useAction();

  useEffect(() => {
    if (!data) return;
    const p = data.prefs;
    setForm({ ...Object.fromEntries(NUMBERS.map(([k]) => [k, String(p[k])])), price_ending: p.price_ending === null ? "" : String(p.price_ending), blocked_words: p.blocked_words.join("\n"), telegram_chat_id: p.telegram_chat_id });
    setTiers(p.price_tiers.map((t) => ({ min: String(t.min), max: String(t.max), profit_percent: String(t.profit_percent), profit_fixed: String(t.profit_fixed) })));
  }, [data]);
  if (!data) return <Loading error={loadError} />;

  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const num = (v: string) => (v.trim() === "" ? null : Number(v.replace(",", ".")));

  function save(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await api("PUT", "/settings", {
        ...Object.fromEntries(NUMBERS.map(([k]) => [k, num(form[k])])),
        price_ending: num(form.price_ending), telegram_chat_id: form.telegram_chat_id.trim(),
        blocked_words: form.blocked_words.split("\n").map((w) => w.trim()).filter(Boolean),
        price_tiers: tiers.map((t) => ({ min: num(t.min), max: num(t.max), profit_percent: num(t.profit_percent), profit_fixed: num(t.profit_fixed) })),
      });
      await reload();
      return "Đã lưu. Sản phẩm đang bán sẽ đổi giá ở lần kiểm tra tiếp theo.";
    });
  }

  return (
    <form onSubmit={save} className="space-y-4">
      <section className="card space-y-4">
        <h2 className="font-medium">Công thức giá và tồn kho</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {NUMBERS.map(([k, label, hint]) => (
            <Field key={k} label={label} hint={hint}><input className="input" inputMode="decimal" required value={form[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></Field>
          ))}
          <Field label="Làm tròn đuôi giá" hint="0.99 → 19.99. Để trống nếu không làm tròn"><input className="input" inputMode="decimal" value={form.price_ending ?? ""} onChange={(e) => set("price_ending", e.target.value)} /></Field>
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-medium">Lợi nhuận riêng theo khoảng giá vốn (không bắt buộc)</h3>
          {tiers.map((t, i) => (
            <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              {([["min", "Từ"], ["max", "Đến dưới"], ["profit_percent", "Lợi nhuận %"], ["profit_fixed", "Cộng thêm"]] as const).map(([k, label]) => (
                <label key={k} className="text-xs text-slate-500">{label}<input className="input text-slate-900" inputMode="decimal" required value={t[k]} onChange={(e) => setTiers((s) => s.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
              ))}
              <button type="button" className="btn self-end" onClick={() => setTiers((s) => s.filter((_, j) => j !== i))}>Xoá</button>
            </div>
          ))}
          <button type="button" className="btn" onClick={() => setTiers((s) => [...s, { min: "", max: "", profit_percent: "", profit_fixed: "" }])}>Thêm khoảng giá</button>
        </div>
        <div>
          <h3 className="text-sm font-medium">Ví dụ với cài đặt đã lưu</h3>
          <table className="table max-w-md"><thead><tr><th>Giá vốn</th><th>Giá bán</th><th>Lãi sau phí</th></tr></thead>
            <tbody>{data.preview.map((p) => <tr key={p.cost} className="tabular-nums"><td>{money(p.cost, "USD")}</td><td>{money(p.price, "USD")}</td><td>{money(p.profit, "USD")}</td></tr>)}</tbody></table>
        </div>
      </section>
      <section className="card grid gap-4 sm:grid-cols-2">
        <Field label="Từ khoá/thương hiệu cấm thêm (VeRO)" hint="Mỗi dòng một từ. Hệ thống đã có sẵn danh sách thương hiệu phổ biến.">
          <textarea className="input" rows={5} value={form.blocked_words ?? ""} onChange={(e) => set("blocked_words", e.target.value)} />
        </Field>
        <Field label="Telegram Chat ID" hint="Nhận cảnh báo hết hàng, đơn mới, giá lỗ. Cần TELEGRAM_BOT_TOKEN trong backend/.env.">
          <input className="input" inputMode="numeric" value={form.telegram_chat_id ?? ""} onChange={(e) => set("telegram_chat_id", e.target.value)} />
        </Field>
      </section>
      {error && <Alert>{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      <button className="btn btn-primary" disabled={busy}>Lưu cài đặt</button>
    </form>
  );
}

export default function SettingsPage() {
  return (
    <>
      <Title>Cài đặt</Title>
      <Suspense fallback={<Loading />}><ConnectionsSection /></Suspense>
      <PrefsSection />
    </>
  );
}

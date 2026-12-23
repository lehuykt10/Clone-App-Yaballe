import type { ReactNode } from "react";

const STATUS: Record<string, [string, string]> = {
  importing: ["Đang import", "bg-blue-100 text-blue-800"],
  draft: ["Bản nháp", "bg-slate-200 text-slate-800"],
  publishing: ["Đang đăng", "bg-blue-100 text-blue-800"],
  active: ["Đang bán", "bg-green-100 text-green-800"],
  out_of_stock: ["Hết hàng", "bg-amber-100 text-amber-900"],
  ended: ["Đã gỡ", "bg-slate-200 text-slate-600"],
  error: ["Lỗi", "bg-red-100 text-red-800"],
  pending: ["Chờ đặt hàng", "bg-amber-100 text-amber-900"],
  ordering: ["Đang đặt", "bg-blue-100 text-blue-800"],
  check: ["Cần kiểm tra", "bg-red-100 text-red-800"],
  ordered: ["Đã đặt", "bg-blue-100 text-blue-800"],
  shipped: ["Đã gửi", "bg-green-100 text-green-800"],
  cancelled: ["Đã huỷ", "bg-slate-200 text-slate-600"],
};

export const statusLabel = (status: string) => STATUS[status]?.[0] ?? status;

export function Badge({ status }: { status: string }) {
  return (
    <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap ${STATUS[status]?.[1] ?? "bg-slate-200"}`}>
      {statusLabel(status)}
    </span>
  );
}

export function Alert({ tone = "error", children }: { tone?: "error" | "ok" | "warn"; children: ReactNode }) {
  if (!children) return null;
  const style = { error: "border-red-300 bg-red-50 text-red-900", ok: "border-green-300 bg-green-50 text-green-900",
    warn: "border-amber-300 bg-amber-50 text-amber-950" }[tone];
  return <div role={tone === "error" ? "alert" : "status"} className={`rounded-md border px-3 py-2 text-sm ${style}`}>{children}</div>;
}

export function Title({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-xl font-semibold">{children}</h1>
      <div className="flex flex-wrap gap-2">{actions}</div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export const Loading = ({ error }: { error?: string }) =>
  error ? <Alert>{error}</Alert> : <p className="py-8 text-center text-sm text-slate-500">Đang tải…</p>;

export function Pager({ page = 1, pages = 1, onPage }: { page?: number; pages?: number; onPage: (p: number) => void }) {
  if (pages <= 1) return null;
  return (
    <div className="flex items-center justify-end gap-3 text-sm">
      <button className="btn" disabled={page <= 1} onClick={() => onPage(page - 1)}>Trước</button>
      <span>Trang {page}/{pages}</span>
      <button className="btn" disabled={page >= pages} onClick={() => onPage(page + 1)}>Sau</button>
    </div>
  );
}

export function Tabs({ value, options, onChange }: { value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <div className="flex gap-1 overflow-x-auto">
      {["", ...options].map((o) => (
        <button key={o} onClick={() => onChange(o)} aria-pressed={value === o}
          className={`rounded-md px-3 py-1.5 text-sm whitespace-nowrap ${value === o ? "bg-slate-900 text-white" : "hover:bg-slate-200"}`}>
          {o ? statusLabel(o) : "Tất cả"}
        </button>
      ))}
    </div>
  );
}

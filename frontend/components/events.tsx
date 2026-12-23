import Link from "next/link";
import { when } from "@/lib/api";
import type { AppEvent } from "@/lib/types";

export const EVENT_KINDS: Record<string, string> = {
  updated: "Cập nhật giá/tồn", active: "Có hàng lại", out_of_stock: "Hết hàng", published: "Đã đăng", ended: "Đã gỡ",
  suspicious_price: "Giá bất thường", loss: "Đang lỗ", monitor_error: "Lỗi kiểm tra", order: "Đơn mới",
  source_order: "Đặt AliExpress", tracking: "Tracking", order_cancelled: "Khách huỷ", source_cancelled: "Nguồn huỷ",
  order_sync_error: "Lỗi đồng bộ đơn",
};
const URGENT = new Set(["suspicious_price", "loss", "monitor_error", "order_cancelled", "source_cancelled", "order_sync_error"]);

export function EventList({ events }: { events: Omit<AppEvent, "id" | "listing_id">[] | AppEvent[] }) {
  if (events.length === 0) return <p className="text-sm text-slate-500">Chưa có hoạt động nào.</p>;
  return (
    <ul className="divide-y divide-slate-100 text-sm">
      {events.map((e, i) => {
        const id = "listing_id" in e ? e.listing_id : null;
        return (
          <li key={i} className="flex flex-col gap-x-3 py-2 sm:flex-row">
            <span className="w-32 shrink-0 text-slate-500">{when(e.created_at)}</span>
            <span className={`w-36 shrink-0 font-medium ${URGENT.has(e.kind) ? "text-red-700" : ""}`}>{EVENT_KINDS[e.kind] ?? e.kind}</span>
            <span className="min-w-0 break-words">{id ? <Link className="hover:underline" href={`/listings/${id}`}>{e.message}</Link> : e.message}</span>
          </li>
        );
      })}
    </ul>
  );
}

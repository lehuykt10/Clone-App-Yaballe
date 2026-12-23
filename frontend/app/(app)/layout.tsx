"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { api, useApi } from "@/lib/api";

const NAV = [
  ["/dashboard", "Tổng quan"], ["/import", "Import sản phẩm"], ["/listings", "Sản phẩm"],
  ["/orders", "Đơn hàng"], ["/events", "Nhật ký"], ["/settings", "Cài đặt"],
] as const;

export default function AppLayout({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { data: me } = useApi<{ email: string }>("/auth/me");

  async function logout() {
    await api("POST", "/auth/logout").catch(() => {});
    window.location.href = "/login";
  }

  return (
    <div className="min-h-screen md:grid md:grid-cols-[13rem_1fr]">
      <aside className="flex flex-col gap-1 bg-slate-900 p-3 text-slate-200 md:min-h-screen">
        <p className="px-2 py-1 font-semibold text-white">DropShip Pro</p>
        <nav className="flex gap-1 overflow-x-auto md:flex-col">
          {NAV.map(([href, label]) => (
            <Link key={href} href={href} aria-current={path.startsWith(href) ? "page" : undefined}
              className={`rounded-md px-2 py-2 text-sm whitespace-nowrap ${path.startsWith(href) ? "bg-slate-700 text-white" : "hover:bg-slate-800"}`}>
              {label}
            </Link>
          ))}
        </nav>
        <div className="flex items-center justify-between gap-2 px-2 pt-2 text-xs md:mt-auto md:block">
          <p className="truncate text-slate-400">{me?.email}</p>
          <button className="py-1 underline" onClick={logout}>Đăng xuất</button>
        </div>
      </aside>
      <main className="min-w-0 space-y-4 p-4 md:p-6">{children}</main>
    </div>
  );
}

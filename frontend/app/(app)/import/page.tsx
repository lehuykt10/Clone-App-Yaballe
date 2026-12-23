"use client";

import Link from "next/link";
import { useState, type ChangeEvent } from "react";
import { Alert, Field, Loading, Title } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import type { Connections } from "@/lib/types";

type Result = { created: string[]; duplicates: string[]; invalid: string[] };

export default function ImportPage() {
  const { data: conn, error: loadError } = useApi<Connections>("/connections");
  const [picked, setPicked] = useState("");
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const { busy, error, run } = useAction();
  if (!conn) return <Loading error={loadError} />;

  const account = conn.ebay_accounts.find((a) => a.id === picked) ?? conn.ebay_accounts[0];
  const usesFakeProducts = account?.mode === "demo" && !conn.aliexpress;

  async function readFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    // A CSV may hold other columns; keep only what looks like a product link or id.
    const found = content.match(/https?:\/\/[^\s",;]*aliexpress[^\s",;]*|\b\d{10,20}\b/g) ?? [];
    setText(found.join("\n"));
    e.target.value = "";
  }

  const submit = () => run(async () => {
    const { data } = await api<Result>("POST", "/listings/import", { account_id: account.id, text });
    setResult(data);
    setText("");
  });

  return (
    <>
      <Title>Import sản phẩm từ AliExpress</Title>
      {!account ? (
        <Alert tone="warn">Bạn cần <Link className="underline" href="/settings">kết nối tài khoản eBay</Link> (hoặc tài khoản demo) trước.</Alert>
      ) : (
        <div className="card max-w-3xl space-y-4">
          <Field label="Đăng lên tài khoản eBay">
            <select className="input" value={account.id} onChange={(e) => setPicked(e.target.value)}>
              {conn.ebay_accounts.map((a) => <option key={a.id} value={a.id}>{a.username} – {a.marketplace}{a.mode === "demo" ? " (demo)" : ""}</option>)}
            </select>
          </Field>
          {usesFakeProducts && <Alert tone="warn">Đang ở chế độ demo: sản phẩm sẽ là dữ liệu giả. Nhập số bất kỳ có 10 chữ số trở lên để thử.</Alert>}
          {account.mode === "api" && !conn.aliexpress && <Alert>Chưa kết nối AliExpress. Vào <Link className="underline" href="/settings">Cài đặt</Link> để kết nối.</Alert>}
          <Field label="Link hoặc mã sản phẩm (tối đa 100)" hint="Mỗi dòng một sản phẩm. Ví dụ: https://www.aliexpress.com/item/1005001234567890.html">
            <textarea className="input font-mono" rows={9} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {error && <Alert>{error}</Alert>}
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-primary" disabled={busy || !text.trim()} onClick={submit}>{busy ? "Đang gửi…" : "Import"}</button>
            <label className="btn">Tải file CSV/TXT<input type="file" accept=".csv,.txt" className="sr-only" onChange={readFile} /></label>
          </div>
        </div>
      )}
      {result && (
        <Alert tone={result.created.length ? "ok" : "warn"}>
          Đang import {result.created.length} sản phẩm.
          {result.duplicates.length > 0 && <> Bỏ qua {result.duplicates.length} sản phẩm đã có.</>}
          {result.invalid.length > 0 && <> Không nhận dạng được: {result.invalid.join(", ")}.</>}
          {" "}<Link className="font-medium underline" href="/listings">Xem danh sách sản phẩm</Link>
        </Alert>
      )}
    </>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Field } from "@/components/ui";
import { api, useAction } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const { busy, error, run } = useAction();

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    void run(async () => {
      await api("POST", `/auth/${mode}`, { email: form.get("email"), password: form.get("password") });
      router.push("/dashboard");
    });
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-4 p-4">
      <div>
        <h1 className="text-2xl font-semibold">DropShip Pro</h1>
        <p className="text-sm text-slate-600">Đăng hàng AliExpress lên eBay, tự cập nhật giá và tồn kho.</p>
      </div>
      <form onSubmit={submit} className="card space-y-4">
        <Field label="Email"><input className="input" name="email" type="email" autoComplete="email" required /></Field>
        <Field label="Mật khẩu" hint={mode === "register" ? "Ít nhất 8 ký tự" : undefined}>
          <input className="input" name="password" type="password" minLength={8} required
            autoComplete={mode === "login" ? "current-password" : "new-password"} />
        </Field>
        {error && <Alert>{error}</Alert>}
        <button className="btn btn-primary w-full" disabled={busy}>{mode === "login" ? "Đăng nhập" : "Tạo tài khoản"}</button>
      </form>
      <button className="text-sm text-brand underline" onClick={() => setMode(mode === "login" ? "register" : "login")}>
        {mode === "login" ? "Chưa có tài khoản? Đăng ký" : "Đã có tài khoản? Đăng nhập"}
      </button>
    </main>
  );
}

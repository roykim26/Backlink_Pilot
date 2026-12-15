"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { apiRequest } from "@/lib/client-api";

export default function LogoutButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  async function logout() {
    setBusy(true);
    try {
      await apiRequest("/api/v1/auth/logout", { method: "POST", csrf: true });
    } catch {
      // 会话可能已过期；无论结果如何都回到登录页
    } finally {
      router.replace("/login");
      router.refresh();
      setBusy(false);
    }
  }
  return (
    <button
      type="button"
      onClick={logout}
      disabled={busy}
      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
    >
      {busy ? "退出中…" : "退出登录"}
    </button>
  );
}
